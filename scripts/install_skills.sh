#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCK_FILE="$REPO_ROOT/skills-lock.json"
PROFILE="manim"
FORCE=0

usage() {
  cat <<'EOF'
Usage: bash scripts/install_skills.sh [options]

Install pinned third-party AI agent skills listed in skills-lock.json into .claude/skills/.
Bundled first-party skills (manim-video-workflow, qwen-tts-voiceover, video-bgm-mix,
bilibili-publish, youtube-publish) are preserved and symlinked into .agents/skills/.

Options:
  --profile manim       Install Manim + YouTube packaging skills (default, lightweight)
  --profile all         Install all locked skills (adds ManimGL + Remotion ecosystem)
  --force               Overwrite existing third-party skill directories
  -h, --help            Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --profile) PROFILE="$2"; shift 2 ;;
    --force) FORCE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage; exit 1 ;;
  esac
done

if [[ "$PROFILE" != "manim" && "$PROFILE" != "all" ]]; then
  echo "ERROR: --profile must be 'manim' or 'all'" >&2
  exit 1
fi

if ! command -v git >/dev/null 2>&1; then
  echo "ERROR: git is required to install third-party skills." >&2
  exit 1
fi

python3 - "$REPO_ROOT" "$LOCK_FILE" "$PROFILE" "$FORCE" <<'PY'
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

repo_root = Path(sys.argv[1])
lock_path = Path(sys.argv[2])
profile = sys.argv[3]
force = bool(int(sys.argv[4]))

MANIM_PROFILE = {
    "manim",
    "manim-3b1b",
    "manim-composer",
    "manimce-best-practices",
    "youtube",
}

data = json.loads(lock_path.read_text(encoding="utf-8"))
skills = data.get("skills", {})
target_root = repo_root / ".claude" / "skills"
target_root.mkdir(parents=True, exist_ok=True)

selected = {
    name: meta for name, meta in skills.items()
    if profile == "all" or name in MANIM_PROFILE
}

# Group by (source, commit) so each upstream repo is fetched only once.
by_repo = defaultdict(list)
for name, meta in selected.items():
    dest = target_root / name
    if dest.exists() and not force:
        print(f"[skip] {name} already exists (use --force to reinstall)")
        continue
    by_repo[(meta["source"], meta["commit"])].append((name, meta["skillPath"]))

with tempfile.TemporaryDirectory(prefix="manim-kit-skills-") as tmp:
    tmp_path = Path(tmp)
    for idx, ((source, commit), items) in enumerate(by_repo.items()):
        url = f"https://github.com/{source}.git"
        checkout = tmp_path / f"repo_{idx}"
        print(f"==> Fetching {source} @ {commit[:10]} ...")
        subprocess.run(["git", "init", "-q", str(checkout)], check=True)
        subprocess.run(["git", "-C", str(checkout), "remote", "add", "origin", url], check=True)
        subprocess.run(
            ["git", "-C", str(checkout), "fetch", "--depth", "1", "origin", commit],
            check=True,
        )
        subprocess.run(["git", "-C", str(checkout), "checkout", "-q", "FETCH_HEAD"], check=True)

        for name, skill_path in items:
            skill_file = checkout / skill_path
            if not skill_file.is_file():
                raise FileNotFoundError(f"Expected {skill_path} inside {source}")
            src_dir = skill_file.parent
            dest = target_root / name
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(
                src_dir,
                dest,
                ignore=shutil.ignore_patterns(".git", ".github", "node_modules", "__pycache__"),
            )
            print(f"[ok]   Installed .claude/skills/{name}")

# Ensure symlinks for first-party core skills exist in .agents/skills/
agents_skills = repo_root / ".agents" / "skills"
agents_skills.mkdir(parents=True, exist_ok=True)
for core in ("manim-video-workflow", "qwen-tts-voiceover", "video-bgm-mix", "bilibili-publish", "youtube-publish"):
    link = agents_skills / core
    rel_target = Path("../../.claude/skills") / core
    if link.is_symlink() or link.exists():
        if link.is_symlink() and os.readlink(link) == str(rel_target):
            continue
        link.unlink()
    link.symlink_to(rel_target)

print("==> Skill installation complete.")
PY
