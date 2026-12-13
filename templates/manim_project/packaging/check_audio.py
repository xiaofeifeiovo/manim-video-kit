# -*- coding: utf-8 -*-
"""Compare delivered mixed AAC to the voice master via cross-correlation and export a listening reel."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from scipy.signal import correlate, correlation_lags

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
from config import BGM_PRESET, FPS, OUT_DIR, PROJECT_ROOT, SAMPLE_RATE  # noqa: E402

REPORT = PROJECT_ROOT / "build" / "packaging"


def read_mono(path: str | Path, start: float, dur: float, sr: int) -> np.ndarray:
    pcm = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-i", str(path),
        "-t", str(dur), "-vn", "-ar", str(sr), "-ac", "1", "-f", "f32le", "-",
    ])
    return np.frombuffer(pcm, dtype="<f4").astype(float)


def level_db(x: np.ndarray):
    return np.round(10 * np.log10(np.mean(x * x, axis=-1) + 1e-15), 2)


def main():
    work = PROJECT_ROOT / "build" / "assemble"
    sr = SAMPLE_RATE
    mix = json.loads((work / "bgm_mix_report.json").read_text(encoding="utf-8"))
    master = PROJECT_ROOT / "audio" / "full_narration_master.wav"
    timing = json.loads((PROJECT_ROOT / "build" / "timing.json").read_text(encoding="utf-8"))
    manifest = json.loads((PROJECT_ROOT / "audio" / "manifest.json").read_text(encoding="utf-8"))
    asr_path = PROJECT_ROOT / "build" / "check" / "asr_report.json"
    if asr_path.is_file():
        asr = json.loads(asr_path.read_text(encoding="utf-8"))
        assert [b["audio"] for c in timing["chapters"] for b in c["beats"]] == [r["wav"] for r in asr]
        assert all(not r["flags"] and not r["unresolved"] for r in asr)

    if BGM_PRESET == "explainer":
        assert -24 <= mix["bgm_rel_voice_db"] <= -18, mix["bgm_rel_voice_db"]

    duration = manifest["total_frames"] / FPS
    REPORT.mkdir(exist_ok=True, parents=True)

    windows = mix["check_clips"][:]
    loop = mix["trim"]["end"] - mix["trim"]["start"] - mix["trim"]["xfade"]
    for i in range(2, mix["trim"]["loops"]):
        start = i * loop - 6
        if start + 6 >= duration:
            break
        windows.append(dict(file=None, start_sec=start, duration_sec=min(16, duration - start)))

    reel = []
    rows = []
    for w in sorted(windows, key=lambda x: x["start_sec"]):
        start, dur = w["start_sec"], w["duration_sec"]
        a = read_mono(mix["out"], start, dur, sr)
        voice = read_mono(master, start, dur, sr)
        check = read_mono(w["file"], 0, dur, sr) if w["file"] else a
        n = min(map(len, [a, voice, check]))
        a, voice, check = a[:n], voice[:n], check[:n]
        lag = int(correlation_lags(n, n)[np.argmax(correlate(a, voice, method="fft"))])
        ref = np.roll(voice, lag)
        gain = np.dot(ref, a) / (np.dot(ref, ref) + 1e-12)
        bed = a - ref * gain
        row = dict(
            start=start,
            clip=Path(w["file"]).name if w["file"] else "additional crossfade",
            voice_lag_ms=round(1000 * lag / sr, 3),
            voice_corr=round(float(np.corrcoef(ref, a)[0, 1]), 5),
            excerpt_corr=round(float(np.corrcoef(check, a)[0, 1]), 5),
            estimated_bed_dbfs_per_second=level_db(bed[: n // sr * sr].reshape((-1, sr))).tolist(),
            peak_dbfs=round(float(20 * np.log10(abs(a).max() + 1e-12)), 3),
        )
        rows.append(row)
        assert abs(lag) < sr * 0.05 and row["voice_corr"] > 0.95 and row["excerpt_corr"] > 0.97, row
        cut = 0 if start < 1 or dur > 20 else max(0, n - 9 * sr) if start + dur >= duration - 0.1 else 4 * sr
        sample = a[cut: cut + 9 * sr].copy()
        fade = min(1200, len(sample) // 4)
        if fade > 0:
            sample[:fade] *= np.linspace(0, 1, fade)
            sample[-fade:] *= np.linspace(1, 0, fade)
        reel.extend([sample, np.zeros(sr // 2)])
        print(row)

    track = np.concatenate(reel).astype("<f4")
    reel_path = OUT_DIR.parent / "mix_audition_reel.mp3"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "-",
         "-b:a", "160k", str(reel_path)],
        input=track.tobytes(), check=True,
    )
    (REPORT / "audio.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print(f"Exported audition reel -> {reel_path}")


if __name__ == "__main__":
    main()
