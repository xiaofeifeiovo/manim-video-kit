# -*- coding: utf-8 -*-
"""Check final delivered episode against broadcast & subtitle specs, plus contact sheet."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
from config import FPS, OUT_DIR, PROJECT_ROOT, SAMPLE_RATE  # noqa: E402

REPORT = PROJECT_ROOT / "build" / "packaging"


def read_srt(path: Path, seconds: float):
    def timestamp(t: str) -> float:
        h, m, s, ms = map(int, re.split("[:,]", t))
        assert m < 60 and s < 60 and ms < 1000
        return h * 3600 + m * 60 + s + ms / 1000

    last = 0.0
    entries = []
    for i, block in enumerate(re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()), 1):
        number, timing, caption = block.split("\n", 2)
        assert int(number) == i and caption.strip() and "\ufffd" not in caption, block
        start, end = map(timestamp, timing.split(" --> "))
        assert last <= start < end <= seconds + 0.001, (last, block)
        last = end
        entries.append((start, end, caption))
    return entries


def check(out: Path, folder: Path):
    folder.mkdir(exist_ok=True, parents=True)
    meta = json.loads((out / "chapters.json").read_text(encoding="utf-8"))
    path = out / meta["video"]
    if not path.is_file():
        fallback = PROJECT_ROOT / "build" / "assemble" / f"{path.stem}_nobgm.mp4"
        if fallback.is_file():
            path = fallback
    info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]))
    video, audio = [next(s for s in info["streams"] if s["codec_type"] == kind) for kind in ("video", "audio")]
    assert video["codec_name"] == "h264" and video["pix_fmt"] == "yuv420p"
    assert (video["width"], video["height"]) == (1920, 1080) and Fraction(video["avg_frame_rate"]) == FPS
    assert audio["codec_name"] == "aac" and int(audio["sample_rate"]) == SAMPLE_RATE and audio["channels"] == 2

    duration = float(video["duration"])
    delta = round(1000 * (float(audio["duration"]) - duration), 2)
    assert abs(delta) <= 50 and abs(float(audio["start_time"]) - float(video["start_time"])) < 0.05

    srt_path = out / Path(meta["video"]).with_suffix(".srt").name
    subs = read_srt(srt_path, duration)
    targets = {}
    chapters = meta["chapters"]
    frame = 0
    for ch in chapters:
        assert frame == ch["start_frame"] and ch["frames"] > 0 and abs(ch["start_sec"] - frame / FPS) < 0.001
        mm, ss = map(int, ch["start_mmss"].split(":"))
        assert abs(mm * 60 + ss - frame / FPS) < 1
        for fraction in (0.18, 0.53, 0.88):
            targets[frame + int(ch["frames"] * fraction)] = len(targets)
        frame += ch["frames"]
    assert frame == meta["total_frames"] == int(video["nb_frames"])

    midpoints = {round((a + b) * (FPS / 2)): i for i, (a, b, _) in enumerate(subs, 1)}
    blank = []
    sheet = Image.new("RGB", (3 * 480, len(chapters) * 292), "#090d12")
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 16)
    except OSError:
        font = ImageFont.load_default()

    with av.open(str(path)) as container:
        container.streams.video[0].thread_type = "AUTO"
        last_i = -1
        for i, f in enumerate(container.decode(video=0)):
            last_i = i
            assert not f.is_corrupt and abs(f.time - i / FPS) < 0.001, (i, f.time)
            if i in midpoints:
                y = np.frombuffer(f.planes[0], dtype=np.uint8).reshape(-1, f.planes[0].line_size)
                if (y[950:1070, :1920] > 170).sum() < 60:
                    blank.append(midpoints[i])
            if i in targets:
                j = targets[i]
                xy = (j % 3 * 480, j // 3 * 292)
                sheet.paste(f.to_image().resize((480, 270), Image.Resampling.LANCZOS), xy)
                draw.text((xy[0] + 6, xy[1] + 270), f"{i // (FPS * 60):02}:{i // FPS % 60:02}.{i % FPS:02} f",
                          font=font, fill="white")
        assert last_i + 1 == frame

    assert not blank, f"Inspect subtitle band for cues {blank}"
    sheet.save(folder / "frames.jpg", quality=93)

    run = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-xerror", "-i", str(path), "-vn",
         "-af", "ebur128=peak=true:framelog=verbose", "-f", "null", "-"],
        check=True, capture_output=True, text=True,
    )
    summary = run.stderr.split("Summary:")[-1]
    loudness = float(re.search(r"I:\s+([-\d.]+) LUFS", summary)[1])
    peak = float(re.search(r"Peak:\s+([-\d.]+) dBFS", summary)[1])
    assert abs(loudness + 16) <= 0.5 and peak <= -1.5, summary

    result = dict(
        video=path.name, frames=frame, duration=duration, chapters=len(chapters), cues=len(subs),
        lufs=loudness, true_peak_dbtp=peak, av_ms=delta, samples=len(targets),
        sha256=hashlib.file_digest(path.open("rb"), "sha256").hexdigest(),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    (folder / "master.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        check(Path(sys.argv[1]), Path(sys.argv[2]))
    else:
        check(OUT_DIR, REPORT)
