#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONDA_PREFIX="${MANIM_CONDA_PREFIX:-$REPO_ROOT/.conda}"
if [[ -d "$CONDA_PREFIX/bin" ]]; then
  export PATH="$CONDA_PREFIX/bin:$HOME/.local/bin:$PATH"
else
  export PATH="$HOME/.local/bin:$PATH"
fi

PASS=0
WARN=0
FAIL=0

ok()   { echo "  [PASS] $*"; PASS=$((PASS + 1)); }
warn() { echo "  [WARN] $*"; WARN=$((WARN + 1)); }
fail() { echo "  [FAIL] $*"; FAIL=$((FAIL + 1)); }

echo "=== manim-video-kit Environment Doctor ==="
echo "Repo root: $REPO_ROOT"
echo

echo "1. Python & Core Packages"
if command -v python3 >/dev/null 2>&1; then
  ok "python3 -> $(command -v python3) ($(python3 --version 2>&1))"
  while IFS='|' read -r status msg; do
    case "$status" in
      PASS) ok "$msg" ;;
      WARN) warn "$msg" ;;
      FAIL) fail "$msg" ;;
    esac
  done < <(python3 - <<'PY'
required = [
    ("manim", "ManimCE"),
    ("dashscope", "Alibaba DashScope SDK"),
    ("pydub", "pydub"),
    ("numpy", "NumPy"),
    ("scipy", "SciPy"),
    ("PIL", "Pillow"),
    ("yaml", "PyYAML"),
    ("av", "PyAV"),
    ("srt", "srt"),
]
for mod, label in required:
    try:
        m = __import__(mod)
        ver = getattr(m, "__version__", "installed")
        print(f"PASS|{label} ({mod} {ver})")
    except Exception as e:
        print(f"FAIL|{label} ({mod} missing: {e})")
PY
  )
else
  fail "python3 not found in PATH"
fi

echo
echo "2. System & CLI Tools"
check_cmd() {
  local cmd="$1" req="$2" desc="$3"
  if command -v "$cmd" >/dev/null 2>&1; then
    ok "$cmd -> $(command -v "$cmd") ($desc)"
  elif [[ "$req" == "required" ]]; then
    fail "$cmd missing ($desc)"
  else
    warn "$cmd missing ($desc; optional)"
  fi
}
check_cmd ffmpeg required "video/audio assembly, loudnorm, BGM mix"
check_cmd ffprobe required "media stream inspection"
check_cmd xelatex required "LaTeX formula compilation for Manim MathTex"
check_cmd dvisvgm required "DVI-to-SVG conversion for Manim MathTex"
check_cmd rsvg-convert required "SVG-to-PNG cover generation"
check_cmd sox optional "audio utility"
check_cmd biliup optional "Bilibili CLI upload (required for bilibili-publish)"
check_cmd node optional "Node.js (only needed if using optional Remotion skills)"

echo
echo "3. Fonts (for CJK Manim text & ASS subtitle font routing)"
if command -v fc-list >/dev/null 2>&1; then
  FONTS_LIST="$(fc-list : family 2>/dev/null | tr ',' '\n' | sed 's/^ *//;s/ *$//' || true)"
  for fam in "Noto Sans CJK SC" "Noto Sans" "DejaVu Sans"; do
    if printf '%s\n' "$FONTS_LIST" | grep -Fqx "$fam"; then
      ok "Font installed: $fam"
    else
      warn "Font not found: $fam (see docs/dependencies.md)"
    fi
  done
else
  warn "fc-list not found; cannot verify installed fonts"
fi

echo
echo "4. Credentials & Local Assets (existence check only; secrets are never printed)"
if [[ -n "${DASHSCOPE_API_KEY:-}" ]]; then
  ok "DashScope API key found in env DASHSCOPE_API_KEY"
elif [[ -s "$HOME/.config/dashscope/api_key" ]]; then
  ok "DashScope API key file present: ~/.config/dashscope/api_key"
else
  warn "DashScope API key missing (set DASHSCOPE_API_KEY or ~/.config/dashscope/api_key for Qwen TTS/ASR)"
fi

if [[ -s "$HOME/.config/biliup/cookies.json" ]]; then
  ok "Bilibili cookies present: ~/.config/biliup/cookies.json"
else
  warn "Bilibili cookies missing (~/.config/biliup/cookies.json; run 'biliup -u ~/.config/biliup/cookies.json login')"
fi

BGM_COUNT=$(find "$REPO_ROOT/bgm" -maxdepth 1 -type f \( -iname '*.mp3' -o -iname '*.wav' -o -iname '*.flac' -o -iname '*.m4a' -o -iname '*.ogg' -o -iname '*.aac' -o -iname '*.opus' \) | wc -l | tr -d ' ')
if [[ "$BGM_COUNT" -gt 0 ]]; then
  ok "BGM library has $BGM_COUNT track(s) in bgm/"
else
  warn "bgm/ currently has 0 audio tracks (drop royalty-free instrumental tracks into bgm/ before mixing)"
fi

echo
echo "5. Skills"
for s in manim-video-workflow qwen-tts-voiceover video-bgm-mix bilibili-publish youtube-publish; do
  if [[ -f "$REPO_ROOT/.claude/skills/$s/SKILL.md" ]]; then
    ok "Core skill present: $s"
  else
    fail "Core skill missing: $s"
  fi
done
for s in manim manim-3b1b manim-composer manimce-best-practices youtube; do
  if [[ -f "$REPO_ROOT/.claude/skills/$s/SKILL.md" ]]; then
    ok "Third-party skill installed: $s"
  else
    warn "Third-party skill not installed yet: $s (run: bash scripts/install_skills.sh --profile manim)"
  fi
done

echo
echo "Summary: PASS=$PASS WARN=$WARN FAIL=$FAIL"
if [[ "$FAIL" -gt 0 ]]; then
  exit 1
fi
