#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ $# -lt 1 ]]; then
  cat <<'EOF'
Usage: bash scripts/new_project.sh <ascii_slug> [video_title] [topic_dir]

Creates a new Audio-First ManimCE project under projects/<ascii_slug>/ from
templates/manim_project/ and prepares its topic output directory.

Example:
  bash scripts/new_project.sh residual_pre_norm "从残差连接理解 Pre-LN" "topics/residual_pre_norm"
EOF
  exit 1
fi

SLUG="$1"
TITLE="${2:-$SLUG}"
TOPIC_DIR="${3:-topics/$SLUG}"

if [[ ! "$SLUG" =~ ^[a-z0-9][a-z0-9_-]*$ ]]; then
  echo "ERROR: Project slug must be pure ASCII lowercase (^[a-z0-9][a-z0-9_-]*$), got: '$SLUG'" >&2
  echo "       (Non-ASCII or space paths break latex/dvisvgm during Manim rendering.)" >&2
  exit 1
fi

PROJ_DIR="$REPO_ROOT/projects/$SLUG"
if [[ -e "$PROJ_DIR" ]]; then
  echo "ERROR: Project directory already exists: $PROJ_DIR" >&2
  exit 1
fi

mkdir -p "$REPO_ROOT/projects" "$REPO_ROOT/$TOPIC_DIR/output"
cp -r "$REPO_ROOT/templates/manim_project" "$PROJ_DIR"

python3 - "$PROJ_DIR/project.yaml" "$SLUG" "$TITLE" "$TOPIC_DIR" <<'PY'
import sys
from pathlib import Path

cfg = Path(sys.argv[1])
slug, title, topic_dir = sys.argv[2], sys.argv[3], sys.argv[4]
text = cfg.read_text(encoding="utf-8")
text = text.replace("slug: demo_explainer", f"slug: {slug}")
text = text.replace('title: "示例科普视频：Audio-First Manim 模板"', f'title: "{title}"')
text = text.replace('topic_dir: "topics/demo_explainer"', f'topic_dir: "{topic_dir}"')
cfg.write_text(text, encoding="utf-8")
PY

chmod +x "$PROJ_DIR/src/run.sh"

cat <<EOF
==> Created new Manim project:
    Project (ASCII): $PROJ_DIR
    Topic / Output:  $REPO_ROOT/$TOPIC_DIR/output

Next steps:
  1. Edit $PROJ_DIR/project.yaml and $PROJ_DIR/script/narration.py
  2. Build voiceover & timing:
       cd "$PROJ_DIR"
       python script/narration.py
       python src/tts_build.py
       python src/asr_check.py
  3. Render scenes & assemble:
       bash src/run.sh 0 low
       bash src/run.sh 0 high && bash src/run.sh 1 high
       python src/assemble.py
EOF
