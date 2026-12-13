# -*- coding: utf-8 -*-
"""Central path & configuration loader for a manim-video-kit project."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def find_repo_root(start: Path) -> Path:
    env_root = os.environ.get("MANIM_VIDEO_KIT_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    for p in (start, *start.parents):
        if (p / ".claude" / "skills" / "qwen-tts-voiceover").is_dir():
            return p
    return start.parents[1]


REPO_ROOT = find_repo_root(PROJECT_ROOT)
CFG_PATH = PROJECT_ROOT / "project.yaml"
CFG = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))

SLUG: str = CFG["slug"]
TITLE: str = CFG["title"]
HUD_PREFIX: str = CFG.get("hud_prefix", SLUG)
FPS: int = int(CFG.get("fps", 30))
SAMPLE_RATE: int = int(CFG.get("sample_rate", 48000))

_tts = CFG.get("tts", {})
MODEL: str = _tts.get("model", "qwen-audio-3.1-tts-plus")
VOICE: str = _tts.get("voice", "xunanchuan_v3.1")
RATE: float = float(_tts.get("rate", 1.08))
CH_LEAD: float = float(_tts.get("ch_lead", 0.40))
CH_TAIL: float = float(_tts.get("ch_tail", 0.72))

_topic_raw = Path(CFG.get("topic_dir", f"topics/{SLUG}"))
TOPIC_DIR: Path = _topic_raw if _topic_raw.is_absolute() else (REPO_ROOT / _topic_raw)
OUT_DIR: Path = TOPIC_DIR / "output"
SCRIPT_MD: Path = TOPIC_DIR / "口播文案.md"

TTS_SKILL_SCRIPTS: Path = REPO_ROOT / ".claude" / "skills" / "qwen-tts-voiceover" / "scripts"
MIX_SCRIPT: Path = REPO_ROOT / ".claude" / "skills" / "video-bgm-mix" / "scripts" / "mix_bgm.py"
BGM_DIR: Path = Path(os.environ.get("MANIM_VIDEO_BGM_DIR", str(REPO_ROOT / "bgm"))).expanduser()

_bgm = CFG.get("bgm", {})
BGM_PRESET: str = _bgm.get("preset", "explainer")


def resolve_bgm_track() -> Optional[Path]:
    raw = str(_bgm.get("track") or "").strip()
    if not raw:
        return None
    p = Path(raw).expanduser()
    if p.is_absolute() or p.exists():
        return p.resolve()
    cand = BGM_DIR / raw
    if cand.is_file():
        return cand.resolve()
    return p
