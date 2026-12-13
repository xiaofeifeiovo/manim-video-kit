#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PREFIX="${MANIM_CONDA_PREFIX:-$REPO_ROOT/.conda}"
WITH_BILIUP=0
BILIUP_VERSION="1.3.8"

usage() {
  cat <<'EOF'
Usage: bash scripts/setup_env.sh [options]

Options:
  --prefix <dir>        Target Conda environment prefix (default: <repo>/.conda)
  --with-biliup         Also download and install biliup-cli into ~/.local/bin/biliup
  -h, --help            Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2 ;;
    --with-biliup) WITH_BILIUP=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage; exit 1 ;;
  esac
done

CONDA_BIN=""
for cand in micromamba mamba conda; do
  if command -v "$cand" >/dev/null 2>&1; then
    CONDA_BIN="$cand"
    break
  fi
done

if [[ -z "$CONDA_BIN" ]]; then
  cat >&2 <<'EOF'
ERROR: Neither micromamba, mamba, nor conda was found in PATH.
Install micromamba first (fast, single binary):
  curl -Ls https://micro.mamba.pm/api/micromamba/linux-64/latest | tar -xvj -C ~/.local bin/micromamba
Then re-run: bash scripts/setup_env.sh
EOF
  exit 1
fi

echo "==> Using $CONDA_BIN to create environment at: $PREFIX"
if [[ -d "$PREFIX" ]]; then
  echo "    Environment directory already exists; updating packages..."
  "$CONDA_BIN" install -y -p "$PREFIX" -c conda-forge python=3.12 "manim=0.22.*" ffmpeg sox librsvg pip
else
  "$CONDA_BIN" create -y -p "$PREFIX" -c conda-forge python=3.12 "manim=0.22.*" ffmpeg sox librsvg pip
fi

echo "==> Installing Python packages from requirements.txt"
"$PREFIX/bin/pip" install --upgrade -r "$REPO_ROOT/requirements.txt"

if [[ "$WITH_BILIUP" -eq 1 ]]; then
  OS="$(uname -s)"
  ARCH="$(uname -m)"
  ASSET=""
  if [[ "$OS" == "Linux" && "$ARCH" == "x86_64" ]]; then
    ASSET="biliupR-v${BILIUP_VERSION}-x86_64-linux.tar.xz"
  elif [[ "$OS" == "Linux" && ("$ARCH" == "aarch64" || "$ARCH" == "arm64") ]]; then
    ASSET="biliupR-v${BILIUP_VERSION}-aarch64-linux.tar.xz"
  elif [[ "$OS" == "Darwin" && "$ARCH" == "arm64" ]]; then
    ASSET="biliupR-v${BILIUP_VERSION}-aarch64-macos.tar.xz"
  elif [[ "$OS" == "Darwin" && "$ARCH" == "x86_64" ]]; then
    ASSET="biliupR-v${BILIUP_VERSION}-x86_64-macos.tar.xz"
  else
    echo "WARN: Unsupported OS/arch for automatic biliup install: ${OS}/${ARCH}" >&2
  fi
  if [[ -n "$ASSET" ]]; then
    echo "==> Installing biliup-cli v${BILIUP_VERSION} (${ASSET})"
    TMPDIR="$(mktemp -d)"
    trap 'rm -rf "$TMPDIR"' EXIT
    mkdir -p "$HOME/.local/bin"
    curl -fL "https://github.com/biliup/biliup/releases/download/v${BILIUP_VERSION}/${ASSET}" -o "$TMPDIR/biliup.tar.xz"
    tar -xf "$TMPDIR/biliup.tar.xz" -C "$TMPDIR"
    install -m 755 "$TMPDIR"/biliupR-*/biliup "$HOME/.local/bin/biliup"
  fi
fi

cat <<EOF

==> Environment setup complete!
Add the environment to your shell before running pipeline scripts:

  export PATH="$PREFIX/bin:\$HOME/.local/bin:\$PATH"

Next recommended steps:
  1. Run health check:      bash scripts/doctor.sh
  2. Install 3rd-party skills: bash scripts/install_skills.sh --profile manim
  3. Configure credentials: see docs/dependencies.md & docs/mcp-setup.md
EOF
