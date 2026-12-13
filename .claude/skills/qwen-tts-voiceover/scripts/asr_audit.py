#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reusable ASR listen-back auditor for Qwen TTS beats.

Transcribes WAV/audio beats by default with DashScope ``qwen-audio-3.1-asr-flash``
(multimodal sync HTTP endpoint with inline Base64 16 kHz mono WAV, ``format="wav"``,
``sample_rate=16000``, ``asr_options={"enable_itn": False}``, and no system/text
prompt so the Audio-LLM cannot auto-correct misreads). Additional models can still
be supplied via ``--models`` (e.g. ``fun-asr-realtime``) for multi-model consensus.

In addition to explicit multiplication / ``x``->「叉」 checks, computes exact
character-level Levenshtein CER and localized substitution/deletion/insertion
diffs against the expected ``say`` text (plus cross-model ``common_diffs`` when
multiple models are passed).

Examples:
  python asr_audit.py --timing ./audio_out/beats_timing.json --out ./asr_audit.json
  python asr_audit.py --wav ./beat1.wav --say "把残差块拆开就会发现"
  python asr_audit.py --timing ./build/timing.json --cer-threshold 0.05
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qwen_tts import _create_client  # noqa: E402

QWEN_ASR_MODEL = "qwen-audio-3.1-asr-flash"
DEFAULT_MODELS = (QWEN_ASR_MODEL,)
DEFAULT_CER_THRESHOLD = 0.08
MAX_INLINE_WAV_BYTES = 7_300_000  # ~9.7 MB Base64 (< 10 MB DashScope inline limit)

_ZH_DIGITS = "零一二三四五六七八九"
_DIGIT_TRANSLATION = str.maketrans("0123456789", _ZH_DIGITS)

# Applied before NFKC so superscripts/math symbols map to spoken Chinese cleanly.
_SPOKEN_SYMBOLS: Tuple[Tuple[str, str], ...] = (
    ("+∞", "正无穷"),
    ("−∞", "负无穷"),
    ("-∞", "负无穷"),
    ("→", "趋于"),
    ("²", "平方"),
    ("³", "立方"),
    ("√", "根号"),
    ("∞", "无穷"),
    ("÷", "除以"),
    ("×", "乘"),
    ("·", "乘"),
    ("≥", "大于等于"),
    ("≤", "小于等于"),
    (">", "大于"),
    ("<", "小于"),
    ("=", "等于"),
    ("+", "加"),
    ("π", "派"),
    ("Δ", "德尔塔"),
    ("δ", "德尔塔"),
    ("ε", "艾普西隆"),
    ("ξ", "克西"),
    ("α", "阿尔法"),
    ("β", "贝塔"),
    ("γ", "伽马"),
    ("θ", "西塔"),
    ("λ", "拉姆达"),
    ("σ", "西格玛"),
    ("ω", "欧米伽"),
)


def _find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    candidate = Path.home() / ".local" / "bin" / "ffmpeg"
    if candidate.is_file():
        return str(candidate)
    raise RuntimeError("未找到 ffmpeg，请确认 ~/.local/bin 或 PATH 中已安装 ffmpeg。")


def _is_multimodal_asr_model(model: str) -> bool:
    """Return True for DashScope Qwen sync multimodal ASR models (e.g. qwen-audio-3.1-asr-flash)."""
    m = model.strip().lower()
    return m.startswith("qwen") and not m.endswith(("-realtime", "-filetrans", "-streaming"))


def _extract_multimodal_text(resp: Any) -> str:
    """Extract plain transcript text from a DashScope ChatCompletion or raw dict response."""
    content: Any = None
    if isinstance(resp, dict):
        choices = (resp.get("output") or {}).get("choices") or resp.get("choices") or []
        if choices:
            content = (choices[0].get("message") or {}).get("content")
    else:
        choices = getattr(resp, "choices", None) or []
        if choices:
            msg = getattr(choices[0], "message", None)
            content = getattr(msg, "content", None)

    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
            elif isinstance(item, str):
                parts.append(item)
            else:
                text_val = getattr(item, "text", None)
                if text_val:
                    parts.append(str(text_val))
        return "".join(parts).strip()
    return str(content).strip()


def _convert_audio_to_16k(wav_path: Path, out_path: Path, *, fmt: str) -> None:
    """Resample any audio file via ffmpeg to 16 kHz 16-bit mono WAV or raw s16le PCM."""
    ffmpeg = _find_ffmpeg()
    cmd = [
        ffmpeg,
        "-v",
        "error",
        "-y",
        "-i",
        str(wav_path),
        "-ar",
        "16000",
        "-ac",
        "1",
    ]
    if fmt == "wav":
        cmd += ["-c:a", "pcm_s16le", "-f", "wav", str(out_path)]
    elif fmt == "pcm":
        cmd += ["-f", "s16le", str(out_path)]
    else:
        raise ValueError(f"不支持的音频输出格式: {fmt}")
    subprocess.run(cmd, check=True)


def _transcribe_qwen_multimodal(
    client: Any,
    wav_path: Path,
    model: str,
    *,
    language: Optional[str] = None,
    timeout: float = 120.0,
) -> str:
    """Transcribe a local audio clip using Qwen multimodal sync ASR via inline Base64 WAV.

    Always sets ``asr_options.enable_itn = False`` and omits any system/text prompt
    so the model transcribes what was acoustically spoken without LLM auto-correction.
    """
    with tempfile.NamedTemporaryFile(suffix=".wav") as tmp:
        tmp_path = Path(tmp.name)
        _convert_audio_to_16k(wav_path, tmp_path, fmt="wav")
        raw_bytes = tmp_path.read_bytes()

    if not raw_bytes:
        return ""
    if len(raw_bytes) > MAX_INLINE_WAV_BYTES:
        raise ValueError(
            f"音频 {wav_path} 转为 16kHz 单声道 WAV 后大小为 {len(raw_bytes) / 1e6:.2f} MB，"
            f"超过 Base64 直传上限（约 {MAX_INLINE_WAV_BYTES / 1e6:.1f} MB / 3.8 分钟），"
            "请按拍切分后再核验。"
        )

    b64 = base64.b64encode(raw_bytes).decode("ascii")
    data_uri = f"data:audio/wav;base64,{b64}"
    asr_options: Dict[str, Any] = {"enable_itn": False}
    if language:
        asr_options["language"] = language

    params: Dict[str, Any] = {
        "format": "wav",
        "sample_rate": 16000,
        "asr_options": asr_options,
    }
    messages = [{"role": "user", "content": [{"audio": data_uri}]}]
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore")
        resp = client.multimodal.chat.create(
            model=model,
            messages=messages,
            parameters=params,
            timeout=timeout,
            max_retries=3,
        )
    return _extract_multimodal_text(resp)


def _transcribe_realtime_file(client: Any, wav_path: Path, model: str) -> str:
    """Transcribe a local audio clip via DashScope WebSocket ``recognize_file`` (16 kHz PCM)."""
    with tempfile.NamedTemporaryFile(suffix=".pcm") as tmp:
        _convert_audio_to_16k(wav_path, Path(tmp.name), fmt="pcm")
        finals: List[str] = []
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore")
            for ev in client.audio.asr.recognize_file(
                tmp.name, model=model, format="pcm", sample_rate=16000
            ):
                sent = ((ev.get("payload") or {}).get("output") or {}).get("sentence") or {}
                if sent.get("sentence_end"):
                    finals.append(sent.get("text") or "")
        return "".join(finals).strip()


def transcribe_wav(
    client: Any,
    wav_path: Path,
    model: str,
    *,
    language: Optional[str] = None,
    timeout: float = 120.0,
) -> str:
    """Transcribe a local audio file with the appropriate DashScope ASR route."""
    m_lower = model.strip().lower()
    if m_lower.endswith("-filetrans"):
        raise ValueError(
            f"模型 {model} 为异步公网 URL 文件转写接口，不支持本地 WAV 直传；"
            f"请使用同步模型 {QWEN_ASR_MODEL} 或实时模型 paraformer-realtime-v2 / fun-asr-realtime。"
        )
    if m_lower.startswith("qwen") and m_lower.endswith("-realtime"):
        raise ValueError(
            f"模型 {model} 需走 client.audio.realtime 会话协议，不支持 recognize_file；"
            f"请使用同步直传模型 {QWEN_ASR_MODEL} 或 paraformer-realtime-v2 / fun-asr-realtime。"
        )
    if _is_multimodal_asr_model(model):
        return _transcribe_qwen_multimodal(
            client, wav_path, model, language=language, timeout=timeout
        )
    return _transcribe_realtime_file(client, wav_path, model)


def _int_to_zh_under_10k(n: int, *, leading_one_ten: bool = False) -> str:
    """Spoken Chinese for 0 <= n < 10000."""
    if n < 10:
        return _ZH_DIGITS[n]
    out = ""
    zero = False
    for val, unit in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
        d = (n // val) % 10
        if d:
            if zero:
                out += "零"
            omit_one = unit == "十" and d == 1 and n < 20 and not leading_one_ten
            out += ("" if omit_one else _ZH_DIGITS[d]) + unit
            zero = False
        elif out:
            zero = True
    return out


def _int_to_zh(n: int) -> str:
    """Spoken Chinese for 0 <= n < 100_000_000."""
    if n < 10000:
        return _int_to_zh_under_10k(n)
    wan, rem = divmod(n, 10000)
    prefix = _int_to_zh_under_10k(wan) + "万"
    if rem == 0:
        return prefix
    sep = "零" if rem < 1000 else ""
    return prefix + sep + _int_to_zh_under_10k(rem, leading_one_ten=True)


def _num_match_to_zh(m: re.Match[str]) -> str:
    txt, after = m.group(1), m.group(2) or ""
    if after == "年" or (len(txt) == 4 and txt.isdigit() and 1900 <= int(txt) <= 2039):
        return "".join(_ZH_DIGITS[int(c)] for c in txt) + after
    ip, _, fp = txt.partition(".")
    if len(ip) <= 8 and not (len(ip) > 1 and ip[0] == "0"):
        s = _int_to_zh(int(ip))
    else:
        s = "".join(_ZH_DIGITS[int(c)] for c in ip)
    if fp:
        s += "点" + "".join(_ZH_DIGITS[int(c)] for c in fp)
    return s + after


def normalize_for_diff(text: str) -> str:
    """Normalize expected ``say`` or ASR text for pronunciation-focused character diffing.

    Strips cue tags (``{c0}``), maps spoken symbols and Arabic numerals to Chinese
    spoken form, folds fullwidth/case via NFKC, and removes punctuation/whitespace.
    """
    s = re.sub(r"\{c\d+\}", "", text)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*[%％]", r"百分之\1", s)
    s = re.sub(r"(\d+(?:\.\d+)?)(年)?", _num_match_to_zh, s)
    for sym, spoken in _SPOKEN_SYMBOLS:
        s = s.replace(sym, spoken)
    s = unicodedata.normalize("NFKC", s).lower()
    s = s.translate(_DIGIT_TRANSLATION)
    return "".join(
        ch for ch in s if not (ch.isspace() or unicodedata.category(ch)[0] in "PSZC")
    )


def _format_context(ref: str, start: int, end: int, marker: str, window: int = 3) -> str:
    left = ref[max(0, start - window) : start]
    right = ref[end : min(len(ref), end + window)]
    return f"{left}[{marker}]{right}"


def diff_texts(
    expected_text: str,
    asr_text: str,
    *,
    context_window: int = 3,
) -> Dict[str, Any]:
    """Compute exact character-level Levenshtein CER and localized edit spans.

    Returns a dict with ``ref_norm``, ``hyp_norm``, ``ref_len``, ``hyp_len``,
    ``cer``, ``edits``, ``subs``, ``dels``, ``ins``, and ``diffs``.
    """
    ref = normalize_for_diff(expected_text)
    hyp = normalize_for_diff(asr_text)
    n, m = len(ref), len(hyp)

    # Levenshtein DP with deterministic tie-breaking: eq > sub > del > ins.
    dp: List[List[int]] = [[0] * (m + 1) for _ in range(n + 1)]
    bt: List[List[str]] = [[""] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        dp[i][0] = i
        bt[i][0] = "del"
    for j in range(1, m + 1):
        dp[0][j] = j
        bt[0][j] = "ins"

    for i in range(1, n + 1):
        ri = ref[i - 1]
        dp_i = dp[i]
        dp_prev = dp[i - 1]
        bt_i = bt[i]
        for j in range(1, m + 1):
            if ri == hyp[j - 1]:
                best = dp_prev[j - 1]
                op = "eq"
            else:
                best = dp_prev[j - 1] + 1
                op = "sub"
            del_cost = dp_prev[j] + 1
            if del_cost < best:
                best = del_cost
                op = "del"
            ins_cost = dp_i[j - 1] + 1
            if ins_cost < best:
                best = ins_cost
                op = "ins"
            dp_i[j] = best
            bt_i[j] = op

    # Backtrack optimal alignment.
    steps: List[Tuple[str, int, int]] = []
    i, j = n, m
    subs = dels = ins = 0
    while i > 0 or j > 0:
        op = bt[i][j]
        if op == "eq":
            steps.append(("eq", i - 1, j - 1))
            i -= 1
            j -= 1
        elif op == "sub":
            subs += 1
            steps.append(("sub", i - 1, j - 1))
            i -= 1
            j -= 1
        elif op == "del":
            dels += 1
            steps.append(("del", i - 1, j))
            i -= 1
        else:
            ins += 1
            steps.append(("ins", i, j - 1))
            j -= 1
    steps.reverse()

    # Group contiguous non-equal steps into readable localized spans.
    diffs: List[Dict[str, Any]] = []
    idx = 0
    while idx < len(steps):
        if steps[idx][0] == "eq":
            idx += 1
            continue
        r_start: Optional[int] = None
        r_end: Optional[int] = None
        ref_chars: List[str] = []
        hyp_chars: List[str] = []
        ins_anchor = steps[idx][1]
        while idx < len(steps) and steps[idx][0] != "eq":
            op, ri, hj = steps[idx]
            if op in ("sub", "del"):
                if r_start is None:
                    r_start = ri
                r_end = ri + 1
                ref_chars.append(ref[ri])
            if op in ("sub", "ins"):
                hyp_chars.append(hyp[hj])
            idx += 1
        if r_start is None or r_end is None:
            r_start = r_end = ins_anchor
        ref_span = "".join(ref_chars)
        hyp_span = "".join(hyp_chars)
        if ref_span and hyp_span:
            span_op = "sub"
            marker = f"{ref_span}→{hyp_span}"
            label = f"错[{ref_span}→{hyp_span}]"
        elif ref_span:
            span_op = "del"
            marker = f"-{ref_span}"
            label = f"漏[{ref_span}]"
        else:
            span_op = "ins"
            marker = f"+{hyp_span}"
            label = f"多[{hyp_span}]"
        diffs.append(
            {
                "op": span_op,
                "pos": [r_start, r_end],
                "ref": ref_span,
                "hyp": hyp_span,
                "context": _format_context(ref, r_start, r_end, marker, context_window),
                "label": label,
            }
        )

    edits = subs + dels + ins
    if n == 0:
        cer = 0.0 if m == 0 else 1.0
    else:
        cer = round(edits / n, 4)

    return {
        "ref_norm": ref,
        "hyp_norm": hyp,
        "ref_len": n,
        "hyp_len": m,
        "cer": cer,
        "edits": edits,
        "subs": subs,
        "dels": dels,
        "ins": ins,
        "diffs": diffs,
    }


def find_common_diffs(
    ref_norm: str,
    per_model_metrics: Dict[str, Dict[str, Any]],
    *,
    context_window: int = 3,
) -> List[Dict[str, Any]]:
    """Find ``ref_norm`` spans where >= 2 models have overlapping deviations."""
    events: List[Tuple[int, int, int, int, str, Dict[str, Any]]] = []
    for model_name, metric in per_model_metrics.items():
        for d in metric.get("diffs") or []:
            r0, r1 = int(d["pos"][0]), int(d["pos"][1])
            eff_hi = max(r1, r0 + 1)
            events.append((r0, eff_hi, r0, r1, model_name, d))
    if len(events) < 2:
        return []

    events.sort(key=lambda item: (item[0], item[1]))
    clusters: List[List[Tuple[int, int, int, int, str, Dict[str, Any]]]] = []
    cur_cluster = [events[0]]
    cur_eff_hi = events[0][1]
    for ev in events[1:]:
        if ev[0] < cur_eff_hi:
            cur_cluster.append(ev)
            cur_eff_hi = max(cur_eff_hi, ev[1])
        else:
            clusters.append(cur_cluster)
            cur_cluster = [ev]
            cur_eff_hi = ev[1]
    clusters.append(cur_cluster)

    common: List[Dict[str, Any]] = []
    for cl in clusters:
        by_model: Dict[str, List[str]] = {}
        raw_lo = min(ev[2] for ev in cl)
        raw_hi = max(ev[3] for ev in cl)
        for _, _, _, _, m_name, d in cl:
            by_model.setdefault(m_name, []).append(d["label"])
        if len(by_model) < 2:
            continue
        ref_span = ref_norm[raw_lo:raw_hi]
        marker = ref_span if ref_span else "∅"
        common.append(
            {
                "pos": [raw_lo, raw_hi],
                "ref": ref_span,
                "context": _format_context(ref_norm, raw_lo, raw_hi, marker, context_window),
                "models": {m: " / ".join(labels) for m, labels in by_model.items()},
            }
        )
    return common


def audit_item(
    item_id: str,
    wav_path: Path,
    expected_text: str,
    client: Any,
    models: Sequence[str],
    *,
    cer_threshold: Optional[float] = DEFAULT_CER_THRESHOLD,
    flag_common: bool = False,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    if not wav_path.is_file():
        return {
            "id": item_id,
            "wav": str(wav_path),
            "error": "file_not_found",
            "flags": ["missing_wav"],
        }

    row: Dict[str, Any] = {
        "id": item_id,
        "wav": str(wav_path),
        "say": expected_text,
    }
    expected_mul = expected_text.count("乘") + expected_text.count("×")
    expected_chengyi = expected_text.count("乘以")
    flags: List[str] = []
    metrics: Dict[str, Dict[str, Any]] = {}
    ref_norm = normalize_for_diff(expected_text) if expected_text else ""

    for m in models:
        txt = transcribe_wav(client, wav_path, m, language=language)
        row[m] = txt
        if expected_text:
            if not txt.strip():
                flags.append(f"{m}: ASR 返回空文本")
            asr_mul = txt.count("乘") + txt.count("×")
            if asr_mul > expected_mul or txt.count("乘以") > expected_chengyi:
                flags.append(
                    f"{m}: 疑似误读乘号 (ASR 乘/×={asr_mul}, 乘以={txt.count('乘以')}, say={expected_mul})"
                )
            if "叉" in txt and "叉" not in expected_text:
                flags.append(f"{m}: 疑似把 x 读成「叉」")

            metric = diff_texts(expected_text, txt)
            metrics[m] = metric
            if cer_threshold is not None and cer_threshold >= 0 and metric["cer"] > cer_threshold:
                flags.append(
                    f"{m}: CER={metric['cer']:.1%} 超过阈值 {cer_threshold:.1%} "
                    f"(错{metric['subs']}/漏{metric['dels']}/多{metric['ins']})"
                )

    if expected_text:
        row["metrics"] = metrics
        common_diffs = (
            find_common_diffs(ref_norm, metrics) if len(models) >= 2 else []
        )
        row["common_diffs"] = common_diffs
        if flag_common and common_diffs:
            spans = "、".join(c["context"] for c in common_diffs)
            flags.append(f"consensus: 多模型共同偏离 {len(common_diffs)} 处 ({spans})")

    row["flags"] = flags
    return row


def _load_items_from_timing(timing_path: Path) -> List[Dict[str, Any]]:
    data = json.loads(timing_path.read_text(encoding="utf-8"))
    items: List[Dict[str, Any]] = []
    if isinstance(data, dict) and "beats" in data:
        for b in data["beats"]:
            items.append(
                {
                    "id": str(b.get("id", "")),
                    "wav": Path(b["audio"]),
                    "say": str(b.get("text") or b.get("say") or ""),
                }
            )
    elif isinstance(data, dict) and "chapters" in data:
        # Manim timing.json layout: resolve audio/beats/<ch>_<bid>_*.wav if audio path absent
        base_dir = timing_path.parent.parent
        beats_dir = base_dir / "audio" / "beats"
        for ch in data["chapters"]:
            ckey = ch.get("key", "")
            for b in ch.get("beats", []):
                bid = b.get("id", "")
                audio_p = Path(b["audio"]) if b.get("audio") else None
                if audio_p is None and beats_dir.is_dir():
                    cands = sorted(beats_dir.glob(f"{ckey}_{bid}_*.wav"))
                    audio_p = cands[-1] if cands else beats_dir / f"{ckey}_{bid}.wav"
                items.append(
                    {
                        "id": f"{ckey}/{bid}",
                        "wav": audio_p or Path(""),
                        "say": str(b.get("say") or b.get("text") or ""),
                    }
                )
    else:
        raise ValueError("无法识别的 timing JSON 格式，需包含 beats 或 chapters 字段。")
    return items


def _row_status(row: Dict[str, Any], models: Sequence[str]) -> str:
    if row.get("flags"):
        return "FLAG"
    if row.get("common_diffs"):
        return "DIFF"
    if len(models) == 1:
        m = models[0]
        metric = (row.get("metrics") or {}).get(m)
        if metric and metric.get("edits", 0) > 0:
            return "DIFF"
    return "OK  "


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            f"ASR 回听质检工具（默认 {QWEN_ASR_MODEL}），"
            "支持乘/叉误读拦截、CER 计算与错/漏/多字定位（传入多个 --models 时额外输出共同偏离）"
        )
    )
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument("--timing", type=Path, help="beats_timing.json 或 Manim build/timing.json 路径")
    grp.add_argument("--wav", type=Path, nargs="+", help="直接检查一个或多个 WAV/音频文件")
    parser.add_argument("--say", default="", help="配合单个 --wav 使用的预期朗读文本")
    parser.add_argument("--filter", nargs="*", default=None, help="仅检查指定 id 子串（如 S01_Anatomy/b2）")
    parser.add_argument(
        "--models",
        nargs="+",
        default=list(DEFAULT_MODELS),
        help=f"ASR 模型列表（默认: {' '.join(DEFAULT_MODELS)}）",
    )
    parser.add_argument(
        "--cer-threshold",
        type=float,
        default=DEFAULT_CER_THRESHOLD,
        help=f"单模型 CER 告警阈值（默认 {DEFAULT_CER_THRESHOLD}；传负数如 -1 关闭 CER 告警）",
    )
    parser.add_argument(
        "--flag-common",
        action="store_true",
        help="将多模型共同偏离也计入 FLAG（触发非零退出码）",
    )
    parser.add_argument(
        "--language",
        default=None,
        help="可选：传给 Qwen ASR 的语种提示（如 zh / en；默认不指定以支持中英混读自动识别）",
    )
    parser.add_argument("--workers", type=int, default=3, help="并发数（默认 3）")
    parser.add_argument("--out", type=Path, default=None, help="可选：保存完整 JSON 质检报告")
    args = parser.parse_args()

    if args.timing:
        items = _load_items_from_timing(args.timing)
        if args.filter:
            items = [it for it in items if any(f in it["id"] for f in args.filter)]
    else:
        items = [
            {"id": p.name, "wav": p, "say": args.say if len(args.wav) == 1 else ""}
            for p in args.wav
        ]

    cer_threshold = None if args.cer_threshold < 0 else args.cer_threshold
    client = _create_client()
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        rows = list(
            pool.map(
                lambda it: audit_item(
                    it["id"],
                    it["wav"],
                    it["say"],
                    client,
                    args.models,
                    cer_threshold=cer_threshold,
                    flag_common=args.flag_common,
                    language=args.language,
                ),
                items,
            )
        )

    flagged = [r for r in rows if r.get("flags")]
    diff_only = [r for r in rows if _row_status(r, args.models) == "DIFF"]

    model_width = max((len(m) for m in args.models), default=0)
    for r in rows:
        mark = _row_status(r, args.models)
        print(f"[{mark}] {r['id']}")
        if r.get("say"):
            print(f"       say : {r['say']}")
        metrics = r.get("metrics") or {}
        for m in args.models:
            if m not in r:
                continue
            met = metrics.get(m)
            if met is not None:
                print(
                    f"       {m:{model_width}s} (CER {met['cer']:5.1%} 错{met['subs']}/漏{met['dels']}/多{met['ins']}): {r[m]}"
                )
                if met["diffs"]:
                    diff_summary = "  ".join(
                        f"{d['label']}@{d['pos'][0]}({d['context']})" for d in met["diffs"]
                    )
                    print(f"         diff: {diff_summary}")
            else:
                print(f"       {m:{model_width}s}: {r[m]}")
        for c in r.get("common_diffs") or []:
            detail = " | ".join(f"{m[:12]}:{lbl}" for m, lbl in c["models"].items())
            print(f"       ~~ 共同偏离 @{c['pos'][0]}({c['context']}): {detail}")
        for f in r.get("flags") or []:
            print(f"       !! {f}")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    # Summary statistics across beats with expected text.
    cer_parts: List[str] = []
    for m in args.models:
        vals = [r["metrics"][m]["cer"] for r in rows if m in (r.get("metrics") or {})]
        if vals:
            cer_parts.append(f"{m} avg CER={sum(vals) / len(vals):.2%}")
    cer_line = f"（{'，'.join(cer_parts)}）" if cer_parts else ""
    print(
        f"\n总计检查 {len(rows)} 条，FLAG {len(flagged)} 条，DIFF 提示 {len(diff_only)} 条。{cer_line}"
    )
    if flagged:
        sys.exit(2)


if __name__ == "__main__":
    main()
