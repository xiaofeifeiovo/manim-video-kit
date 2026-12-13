# -*- coding: utf-8 -*-
"""Narration script definition (Audio-First single source of truth).

Conventions:
- Each beat defines:
    * id:  unique beat id within the chapter (e.g. "b1")
    * sub: on-screen subtitle text; use '|' to split sequential caption cues
           (keep clean math notation like √dₖ, xₗ)
    * say: text sent to Qwen TTS; must have the exact same number of '|' splits
           as `sub`; use {c0}, {c1}, ... to mark word-level animation anchors;
           spell out formulas in natural spoken Chinese (never write 'letter x letter').
    * gap: pause in seconds after this beat
- Running `python script/narration.py` exports `<topic_dir>/口播文案.md` so the
  verbatim check in `src/tts_build.py` stays in sync.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from config import CH_LEAD, CH_TAIL, MODEL, RATE, SAMPLE_RATE, SCRIPT_MD, TITLE, VOICE  # noqa: E402

CHAPTERS = [
    {
        "key": "S00_Scene",
        "title": "开场：为什么要按语音节拍做动画",
        "hud": "开场与问题",
        "beats": [
            {
                "id": "b1",
                "sub": "做数学科普动画时，|最容易出问题的环节，往往是画面和解说对不上拍。",
                "say": "{c0}做数学科普动画时，|{c1}最容易出问题的环节，往往是画面和解说对不上拍。",
                "gap": 0.35,
            },
            {
                "id": "b2",
                "sub": "如果我们先生成播音级配音，|直接读取每个字的起止时间，|就能让每一条曲线和公式，刚好落在说出口的那一帧。",
                "say": "{c0}如果我们先生成播音级配音，|{c1}直接读取每个字的起止时间，|{c2}就能让每一条曲线和公式，刚好落在说出口的那一帧。",
                "gap": 0.40,
            },
        ],
    },
    {
        "key": "S01_Scene",
        "title": "示例：公式推导与锚点同步",
        "hud": "公式与锚点",
        "beats": [
            {
                "id": "b1",
                "sub": "来看一个经典例子：|把点积除以 √dₖ，可以让方差保持在常数尺度。",
                "say": "{c0}来看一个经典例子：|{c1}把点积除以根号 d k，可以让方差保持在常数尺度。",
                "gap": 0.35,
            },
            {
                "id": "b2",
                "sub": "在脚本里把字幕层和念法层分开，|屏幕保留标准符号，口播采用自然中文读法，|再经过双模型语音回听检查，就可以稳定出片。",
                "say": "{c0}在脚本里把字幕层和念法层分开，|{c1}屏幕保留标准符号，口播采用自然中文读法，|{c2}再经过双模型语音回听检查，就可以稳定出片。",
                "gap": 0.40,
            },
        ],
    },
]


def export_script_md() -> Path:
    lines = [f"# {TITLE}", ""]
    for idx, ch in enumerate(CHAPTERS):
        lines.append(f"## {idx:02d}. {ch['title']}")
        lines.append("")
        for beat in ch["beats"]:
            lines.append(beat["sub"].replace("|", ""))
        lines.append("")
    SCRIPT_MD.parent.mkdir(parents=True, exist_ok=True)
    SCRIPT_MD.write_text("\n".join(lines), encoding="utf-8")
    return SCRIPT_MD


if __name__ == "__main__":
    out = export_script_md()
    print(f"Exported narration document -> {out}")
