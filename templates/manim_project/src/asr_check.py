# -*- coding: utf-8 -*-
"""Qwen ASR listen-back audit of every narration beat (pronunciation QA).

Each beat WAV that tts_build.py actually uses (the exact MD5-cached file recorded in
build/timing.json) is resampled to 16 kHz mono WAV and transcribed by DashScope
``qwen-audio-3.1-asr-flash`` (inline Base64, no system/text prompt) through the skill's
``asr_audit.py`` (``audit_item``, which also raises hard acoustic flags: empty transcript,
extra spoken 乘 / 乘以 / ×, or an ``x`` read as 叉).

On top of that, each transcript is normalized (stripping punctuation, case, cue tags,
Arabic vs Chinese numerals, math symbols, and domain spelling variants in ``TERMS``) and
compared against the ``say`` text via exact character-level Levenshtein alignment
(``asr_audit.diff_texts``), yielding CER, substitution/deletion/insertion counts, and
localized contextual diff spans.

A diff span whose recognized characters are an exact homophone of the ``say`` text
(same syllables and tones, e.g. 源/原, 它/他, 杭/行) carries no information about
mispronunciation; such cases are listed in ``HOMOPHONES`` (or ``BEAT_ACCEPT``) with the
evidence that cleared them and reported as ``accepted`` (``OK*``). Everything else counts
as ``unresolved`` (``REVIEW``) and must be fixed in ``script/narration.py`` (then
re-synthesized and re-checked) before rendering.

usage: python src/asr_check.py [CHAPTER/BEAT ...]     (default: all beats)
       python src/asr_check.py --rescore              (re-classify stored transcripts, no API calls)
writes build/check/asr_report.json and build/check/asr_report.md
"""
from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from config import PROJECT_ROOT, TTS_SKILL_SCRIPTS

ROOT = PROJECT_ROOT
sys.path.insert(0, str(TTS_SKILL_SCRIPTS))
from qwen_tts import _create_client  # noqa: E402
from asr_audit import (  # noqa: E402
    DEFAULT_MODELS,
    QWEN_ASR_MODEL,
    audit_item,
    diff_texts,
    normalize_for_diff,
)

MODEL = DEFAULT_MODELS[0] if DEFAULT_MODELS else QWEN_ASR_MODEL
TIMING = ROOT / "build" / "timing.json"
OUT_JSON = ROOT / "build" / "check" / "asr_report.json"
OUT_MD = ROOT / "build" / "check" / "asr_report.md"

# Domain spelling variants of one spoken term -> canonical form (applied on normalized text)
TERMS = [
    (r"阿尔法|阿法|alpha", "阿尔法"),
    (r"西塔|希塔|theta", "西塔"),
    (r"ρ|rho|row|rou|肉", "柔"),
    (r"他们", "它们"),
    (r"两(?=[千百万])", "二"),
]

# (say span, characters the recognizer may print instead, why it is not a misreading)
HOMOPHONES = [
    ("划", {"画"}, "划出边界与画出边界均读 huà chū"),
    ("作", {"做"}, "叫作和叫做同音 jiào zuò"),
    ("它", {"他", "她"}, "它/他 同音 tā，只是用字不同"),
    ("源", {"原"}, "源/原 同音 yuán，只是用字不同"),
    ("值", {"直"}, "值向量/直向量 同音 zhí，只是用字不同"),
    ("积", {"击"}, "点积/点击 同音 diǎn jī，只是用字不同"),
    ("地", {"的"}, "结构助词“地/的”同读轻声 de"),
    ("各", {"个"}, "各头/个头 同音 gè，只是用字不同"),
    ("杭", {"行"}, "合成用同音字“杭”固定矩阵“行”的读音 háng；ASR 按语义写回“行”"),
    ("异", {"抑"}, "异或/抑或 同音 yìhuò（抑或是常用词），只是用字不同"),
    ("异或", {"易货", "驿货"}, "异或/易货/驿货 同音 yìhuò，只是用字不同"),
    ("搭", {"答"}, "搭/答 同读 dā，只是用字不同"),
    ("式", {"示"}, "显式/显示 同音 xiǎnshì，只是用字不同"),
]

# Beat-specific acceptances: (beat id, say span, allowed recognized strings, evidence)
BEAT_ACCEPT: list[tuple[str, str, set[str], str]] = []


def canon(s: str) -> str:
    """Normalize text via asr_audit.normalize_for_diff plus domain-specific TERMS."""
    out = normalize_for_diff(s)
    for pat, rep in TERMS:
        out = re.sub(pat, rep, out)
    return out


def classify(diffs: list[dict], beat: str | None = None) -> list[dict]:
    """Mark each diff span that is an exact homophone as accepted (with the reason)."""
    for d in diffs:
        d.pop("accepted", None)
        if d.get("op") != "sub":
            continue
        ref_span = d.get("ref", "")
        hyp_span = d.get("hyp", "")
        for bid, span, allowed, why in BEAT_ACCEPT:
            if beat == bid and ref_span == span and hyp_span in allowed:
                d["accepted"] = why
                break
        if d.get("accepted"):
            continue
        for span, allowed, why in HOMOPHONES:
            if ref_span == span and hyp_span in allowed:
                d["accepted"] = why
                break
    return diffs


def _row_model(row: dict) -> str:
    m = row.get("model")
    if m and m in row:
        return m
    if MODEL in row:
        return MODEL
    for key in DEFAULT_MODELS:
        if key in row:
            return key
    return MODEL


def score(row: dict, say: str) -> dict:
    """(Re)compute canonical Levenshtein CER, localized diffs, and homophone classification."""
    model = _row_model(row)
    row["model"] = model
    transcript = row.get(model, "")
    metric = diff_texts(canon(say), canon(transcript))
    diffs = classify(metric["diffs"], row.get("id"))
    row["cer"] = metric["cer"]
    row["ref_len"] = metric["ref_len"]
    row["edits"] = metric["edits"]
    row["subs"] = metric["subs"]
    row["dels"] = metric["dels"]
    row["ins"] = metric["ins"]
    row["diffs"] = diffs
    row["unresolved"] = sum(1 for d in diffs if not d.get("accepted"))
    return row


def mark(r: dict) -> str:
    if r.get("flags"):
        return "FLAG"
    if r.get("unresolved"):
        return "REVIEW"
    return "OK*" if r.get("diffs") else "OK"


def load_items() -> list[dict]:
    timing = json.loads(TIMING.read_text(encoding="utf-8"))
    return [
        dict(id=f"{c['key']}/{b['id']}", wav=Path(b["audio"]), say=b["say"], sub=b["sub"])
        for c in timing["chapters"]
        for b in c["beats"]
    ]


def check(item: dict, client) -> dict:
    # Let asr_audit check hard acoustic issues (empty ASR, extra 乘/乘以/×/叉),
    # while leaving CER/diff classification to score() after TERMS & HOMOPHONES filtering.
    row = audit_item(
        item["id"],
        item["wav"],
        item["say"],
        client,
        [MODEL],
        cer_threshold=None,
    )
    row["sub"] = item["sub"]
    return score(row, item["say"])


def write_md(rows: list[dict]) -> None:
    n_rows = len(rows)
    n_flag = sum(1 for r in rows if r.get("flags"))
    n_diff = sum(1 for r in rows if r.get("diffs"))
    n_acc = sum(1 for r in rows for d in r.get("diffs") or [] if d.get("accepted"))
    n_open = sum(r.get("unresolved", 0) for r in rows)
    avg_cer = (sum(r.get("cer", 0.0) for r in rows) / n_rows) if n_rows else 0.0
    verdict = "全部通过" if not (n_flag or n_open) else "存在未解决问题"

    L = [
        "# ASR 发音回听报告",
        "",
        f"- 结论：**{verdict}**（检查 {n_rows} 拍；硬标记 {n_flag} 拍；未解决偏离 {n_open} 处）",
        f"- ASR 模型：`{MODEL}`（Base64 16 kHz 单声道 WAV 直传，无提示词）",
        f"- 平均 CER（规范化后）：{avg_cer:.2%}",
        f"- 硬标记（空转写 / 乘 / 乘以 / × / 叉）：{n_flag} 拍；逐字偏离：{n_diff} 拍"
        f"（其中 {n_acc} 处为已核验同音字 `OK*`，{n_open} 处未解决）",
        "",
    ]
    for r in rows:
        m = _row_model(r)
        L += [
            f"## [{mark(r)}] {r['id']}",
            "",
            f"- say：{r['say']}",
            f"- {m}（CER {r.get('cer', 0.0):.1%}，错{r.get('subs', 0)}/漏{r.get('dels', 0)}/多{r.get('ins', 0)}）：{r.get(m, '')}",
        ]
        for f in r.get("flags") or []:
            L.append(f"- **标记**：{f}")
        for d in r.get("diffs") or []:
            tag = f"同音字，接受：{d['accepted']}" if d.get("accepted") else "**未解决**"
            L.append(f"- 偏离：`{d['label']}` @{d['pos'][0]} `{d['context']}`（{tag}）")
        L.append("")
    OUT_MD.write_text("\n".join(L), encoding="utf-8")


def summary(rows: list[dict], rows_all: list[dict]) -> None:
    for r in rows:
        m = _row_model(r)
        print(
            f"[{mark(r):6s}] {r['id']}  CER={r.get('cer', 0.0):5.1%} "
            f"(错{r.get('subs', 0)}/漏{r.get('dels', 0)}/多{r.get('ins', 0)})"
        )
        print(f"        say : {r['say']}")
        print(f"        asr : {r.get(m, '')}")
        for f in r.get("flags") or []:
            print(f"        !! {f}")
        for d in r.get("diffs") or []:
            tag = f"accepted homophone: {d['accepted']}" if d.get("accepted") else "UNRESOLVED"
            print(f"        ~~ {d['label']} @{d['pos'][0]} ({d['context']})  [{tag}]")
    n_open = sum(r.get("unresolved", 0) for r in rows_all)
    n_flag = sum(1 for r in rows_all if r.get("flags"))
    avg_cer = (sum(r.get("cer", 0.0) for r in rows_all) / len(rows_all)) if rows_all else 0.0
    print(
        f"checked {len(rows)} beats now; report covers {len(rows_all)} beats: "
        f"avg CER={avg_cer:.2%}, {n_flag} asr_audit flags, "
        f"{sum(1 for r in rows_all if r.get('diffs'))} beats with diffs, "
        f"{n_open} unresolved -> {'PASS' if not (n_flag or n_open) else 'FAIL'}"
    )


def main() -> None:
    if sys.argv[1:] == ["--rescore"]:
        rows = json.loads(OUT_JSON.read_text(encoding="utf-8"))
        for r in rows:
            score(r, r["say"])
        OUT_JSON.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        write_md(rows)
        summary(rows, rows)
        return

    items = load_items()
    if sys.argv[1:]:
        items = [
            it
            for it in items
            if any(it["id"] == a or it["id"].startswith(a) for a in sys.argv[1:])
        ]
    client = _create_client()
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(lambda it: check(it, client), items))

    if OUT_JSON.is_file() and sys.argv[1:]:  # partial re-check: merge into the full report
        old = {r["id"]: r for r in json.loads(OUT_JSON.read_text(encoding="utf-8"))}
        old.update({r["id"]: r for r in rows})
        order = [it["id"] for it in load_items()]
        rows_all = [old[i] for i in order if i in old]
    else:
        rows_all = rows

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(rows_all, ensure_ascii=False, indent=1), encoding="utf-8")
    write_md(rows_all)
    summary(rows, rows_all)


if __name__ == "__main__":
    main()
