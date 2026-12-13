#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reusable dual-ASR listen-back auditor for Qwen TTS beats.

Resamples WAV beats to 16 kHz PCM and transcribes them with two independent
DashScope recognizers (fun-asr-realtime and paraformer-realtime-v2) to catch
acoustic-level mispronunciations that text normalization cannot detect (such as
reading a variable `x` between letters as "乘" / "×").

Examples:
  python asr_audit.py --timing ./audio_out/beats_timing.json --out ./asr_audit.json
  python asr_audit.py --wav ./beat1.wav ./beat2.wav
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qwen_tts import _create_client  # noqa: E402

DEFAULT_MODELS = ("fun-asr-realtime", "paraformer-realtime-v2")


def _find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    candidate = Path.home() / ".local" / "bin" / "ffmpeg"
    if candidate.is_file():
        return str(candidate)
    raise RuntimeError("未找到 ffmpeg，请确认 ~/.local/bin 或 PATH 中已安装 ffmpeg。")


def transcribe_wav(client: Any, wav_path: Path, model: str) -> str:
    ffmpeg = _find_ffmpeg()
    with tempfile.NamedTemporaryFile(suffix=".pcm") as tmp:
        subprocess.run(
            [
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
                "-f",
                "s16le",
                tmp.name,
            ],
            check=True,
        )
        finals: List[str] = []
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore")
            for ev in client.audio.asr.recognize_file(
                tmp.name, model=model, format="pcm", sample_rate=16000
            ):
                sent = ((ev.get("payload") or {}).get("output") or {}).get("sentence") or {}
                if sent.get("sentence_end"):
                    finals.append(sent.get("text") or "")
        return "".join(finals)


def audit_item(
    item_id: str,
    wav_path: Path,
    expected_text: str,
    client: Any,
    models: List[str],
) -> Dict[str, Any]:
    if not wav_path.is_file():
        return {"id": item_id, "wav": str(wav_path), "error": "file_not_found", "flags": ["missing_wav"]}
    row: Dict[str, Any] = {
        "id": item_id,
        "wav": str(wav_path),
        "say": expected_text,
    }
    expected_mul = expected_text.count("乘")
    flags: List[str] = []
    for m in models:
        txt = transcribe_wav(client, wav_path, m)
        row[m] = txt
        if expected_text:
            if txt.count("乘") > expected_mul or "乘以" in txt or "×" in txt:
                flags.append(f"{m}: 疑似误读乘号 (ASR={txt.count('乘')}, say={expected_mul})")
            if "叉" in txt and "叉" not in expected_text:
                flags.append(f"{m}: 疑似把 x 读成「叉」")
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


def main() -> None:
    parser = argparse.ArgumentParser(description="双 ASR 回听检查 Qwen TTS 配音是否存在公式/字母 x 误读")
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument("--timing", type=Path, help="beats_timing.json 或 Manim build/timing.json 路径")
    grp.add_argument("--wav", type=Path, nargs="+", help="直接检查一个或多个 WAV 文件")
    parser.add_argument("--say", default="", help="配合单个 --wav 使用的预期朗读文本")
    parser.add_argument("--filter", nargs="*", default=None, help="仅检查指定 id 子串（如 S01_Anatomy/b2）")
    parser.add_argument("--models", nargs="+", default=list(DEFAULT_MODELS), help="ASR 模型列表")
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

    client = _create_client()
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        rows = list(
            pool.map(
                lambda it: audit_item(it["id"], it["wav"], it["say"], client, args.models),
                items,
            )
        )

    flagged = [r for r in rows if r.get("flags")]
    for r in rows:
        mark = "FLAG" if r.get("flags") else "OK  "
        print(f"[{mark}] {r['id']}")
        if r.get("say"):
            print(f"       say : {r['say']}")
        for m in args.models:
            if m in r:
                print(f"       {m[:10]:10s}: {r[m]}")
        for f in r.get("flags") or []:
            print(f"       !! {f}")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n总计检查 {len(rows)} 条，标记异常 {len(flagged)} 条。")
    if flagged:
        sys.exit(2)


if __name__ == "__main__":
    main()
