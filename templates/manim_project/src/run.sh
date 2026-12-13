#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJ_DIR="$(cd "$SRC_DIR/.." && pwd)"
REPO_ROOT="$(cd "$PROJ_DIR/../.." && pwd)"

CONDA_PREFIX="${MANIM_CONDA_PREFIX:-$REPO_ROOT/.conda}"
if [[ -d "$CONDA_PREFIX/bin" ]]; then
  export PATH="$CONDA_PREFIX/bin:$HOME/.local/bin:$PATH"
else
  export PATH="$HOME/.local/bin:$PATH"
fi

if [[ $# -lt 1 ]]; then
  echo "Usage: bash src/run.sh <chapter_index> [low|high]" >&2
  exit 1
fi

n="$1"
mode="${2:-high}"
nn=$(printf "%02d" "$n")
d="$PROJ_DIR/build/cache${nn}"
mkdir -p "$d"

cd "$SRC_DIR"
sed -e "/^media_dir/a tex_dir = $d/Tex\ntext_dir = $d/texts" manim.cfg > "$d/manim.cfg"

arg=()
if [[ "$mode" == "low" ]]; then
  arg=(-ql)
fi

manim --config_file "$d/manim.cfg" "${arg[@]}" "s${nn}_scene.py" "S${nn}_Scene"
