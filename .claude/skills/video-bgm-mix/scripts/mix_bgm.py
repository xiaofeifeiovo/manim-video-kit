#!/usr/bin/env python3
"""Mix background music (BGM) into a narrated video with broadcast-grade clarity.

Pipeline:
1. Pick a BGM track explicitly (--bgm) or randomly from the workspace music library (--bgm-dir).
2. Auto-detect leading/trailing silence and build a seamlessly crossfade-looped BGM bed
   covering the exact video duration, with smooth intro fade-in and outro fade-out.
3. Apply gentle vocal-clearance EQ (high-pass sub-rumble + mild low-mid & presence carve).
4. Align BGM integrated loudness relative to the actual narration loudness (explainer default: -19 dB base).
5. Apply smooth RMS sidechain ducking driven by narration so BGM dips gently during speech
   (-22.6 dB relative to voice on the reference episode) and breathes naturally on chapter pauses without pumping.
6. Mux with lossless video stream copy (-c:v copy) and verify A-V sync & EBU R128 loudness.

Examples:
    # Random BGM from workspace bgm/ folder, output <stem>_bgm.mp4 next to input video
    python mix_bgm.py --video /path/to/video.mp4

    # Use lossless narration WAV + specific BGM + export audition clips
    python mix_bgm.py --video video.mp4 --voice audio_norm.wav \
        --bgm ./bgm/ambient_track.mp3 \
        --out video_bgm.mp4 --check-dir ./bgm_checks

    # Replace video in-place (writes atomically after verification)
    python mix_bgm.py --video video.mp4 --voice audio_norm.wav --in-place
"""
import argparse
import array
import json
import math
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".opus"}

PRESETS = {
    "explainer": dict(
        bgm_db=-19.0,
        duck_threshold=0.05,
        duck_ratio=1.65,
        duck_attack=60.0,
        duck_release=800.0,
        highpass=65.0,
        eq_low_cut=-2.0,
        eq_mid_cut=-2.5,
    ),
    "subtle": dict(
        bgm_db=-20.0,
        duck_threshold=0.05,
        duck_ratio=1.55,
        duck_attack=60.0,
        duck_release=850.0,
        highpass=70.0,
        eq_low_cut=-2.5,
        eq_mid_cut=-3.0,
    ),
    "vlog": dict(
        bgm_db=-13.0,
        duck_threshold=0.05,
        duck_ratio=1.80,
        duck_attack=50.0,
        duck_release=700.0,
        highpass=55.0,
        eq_low_cut=-1.5,
        eq_mid_cut=-2.0,
    ),
}


def default_bgm_dir():
    env_dir = os.environ.get("MANIM_VIDEO_BGM_DIR")
    if env_dir:
        return env_dir
    here = Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "bgm"
        if cand.is_dir():
            return str(cand)
    return str(Path.cwd() / "bgm")


def run(cmd, binary=False):
    r = subprocess.run(cmd, capture_output=True, text=not binary)
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", errors="replace") if binary else r.stderr
        print("FAILED:", " ".join(str(c) for c in cmd), file=sys.stderr)
        print(err[-3000:], file=sys.stderr)
        sys.exit(1)
    return r


def probe_duration(path):
    r = run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "csv=p=0", str(path),
    ])
    return float(r.stdout.strip())


def measure_ebur128(path):
    r = run([
        "ffmpeg", "-hide_banner", "-nostats",
        "-i", str(path), "-map", "0:a:0",
        "-af", "ebur128=peak=true", "-f", "null", "-",
    ])
    idx = r.stderr.rfind("Summary:")
    if idx < 0:
        raise RuntimeError(f"Could not parse ebur128 summary for {path}")
    summ = r.stderr[idx:]
    i_val = float(re.search(r"I:\s+(-?[\d.]+) LUFS", summ).group(1))
    lra = float(re.search(r"LRA:\s+(-?[\d.]+) LU", summ).group(1))
    tp_s = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summ).group(1)
    tp = float("-inf") if tp_s == "-inf" else float(tp_s)
    return dict(integrated_lufs=i_val, lra_lu=lra, true_peak_dbtp=tp)


def list_bgm_tracks(bgm_dir):
    root = Path(bgm_dir)
    if not root.is_dir():
        return []
    return sorted(
        p for p in root.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in AUDIO_EXTS
    )


def select_bgm(bgm_arg, bgm_dir, seed=None):
    if bgm_arg:
        p = Path(bgm_arg).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"BGM file not found: {p}")
        return p
    tracks = list_bgm_tracks(bgm_dir)
    if not tracks:
        raise FileNotFoundError(
            f"No BGM tracks ({', '.join(sorted(AUDIO_EXTS))}) found in: {bgm_dir}"
        )
    rng = random.Random(seed)
    chosen = rng.choice(tracks)
    print(f"BGM library ({len(tracks)} track(s) in {bgm_dir}) -> selected: {chosen.name}")
    return chosen


def detect_trim_bounds(bgm_path, trim_start_spec, trim_end_spec, xfade):
    """Detect non-silent start/end points (seconds) for clean crossfade looping."""
    src_dur = probe_duration(bgm_path)
    need_auto = (str(trim_start_spec).lower() == "auto" or str(trim_end_spec).lower() == "auto")

    auto_start = 0.0
    auto_end = src_dur

    if need_auto:
        sr = 16000
        r = run([
            "ffmpeg", "-v", "error", "-i", str(bgm_path),
            "-ac", "1", "-ar", str(sr), "-f", "s16le", "pipe:1",
        ], binary=True)
        samples = array.array("h")
        samples.frombytes(r.stdout)
        if sys.byteorder == "big":
            samples.byteswap()

        bin_sec = 0.25
        bin_n = int(sr * bin_sec)
        n_bins = len(samples) // bin_n
        if n_bins >= 4:
            dbs = []
            for b in range(n_bins):
                seg = samples[b * bin_n:(b + 1) * bin_n]
                mean_sq = sum(x * x for x in seg) / (len(seg) * (32768.0 ** 2))
                dbs.append(10.0 * math.log10(mean_sq + 1e-12))

            # Leading silence trim
            for i, val in enumerate(dbs):
                if val > -45.0:
                    auto_start = max(0.0, i * bin_sec - 0.05)
                    break

            # Trailing silence/outro-tail trim
            active = [val for val in dbs if val > -45.0]
            if active:
                med = statistics.median(active)
                tail_thresh = min(med - 16.0, -32.0)
                last_idx = n_bins - 1
                for i in range(n_bins - 1, -1, -1):
                    if dbs[i] >= tail_thresh:
                        last_idx = i
                        break
                cand_end = min(src_dur, (last_idx + 1) * bin_sec + 0.5)
                # Guard: never trim away > 20% of the track or break minimum crossfade length
                min_len = max(15.0, 2.0 * xfade + 5.0)
                if cand_end - auto_start >= min_len and (src_dur - cand_end) <= 0.20 * src_dur:
                    auto_end = cand_end

    if str(trim_start_spec).lower() == "auto":
        start_s = auto_start
    elif str(trim_start_spec).lower() == "none":
        start_s = 0.0
    else:
        start_s = max(0.0, float(trim_start_spec))

    if str(trim_end_spec).lower() == "auto":
        end_s = auto_end
    elif str(trim_end_spec).lower() == "none":
        end_s = src_dur
    else:
        end_s = min(src_dur, float(trim_end_spec))

    if end_s <= start_s + 2.0:
        start_s, end_s = 0.0, src_dur

    return src_dur, round(start_s, 3), round(end_s, 3)


def build_looped_bgm(bgm_path, target_dur, work_dir, trim_start, trim_end,
                     xfade, fade_in, fade_out):
    """Trim silence, crossfade-loop to target_dur, and apply intro/outro fades."""
    seg_dur = trim_end - trim_start
    eff_xfade = min(xfade, max(0.5, seg_dur / 4.0))

    if seg_dur >= target_dur:
        n_loops = 1
        step = seg_dur
    else:
        step = seg_dur - eff_xfade
        n_loops = max(2, math.ceil((target_dur - seg_dur) / step) + 1)

    looped_wav = os.path.join(work_dir, "bgm_looped.wav")
    inputs = []
    for _ in range(n_loops):
        if trim_start > 0:
            inputs += ["-ss", f"{trim_start:.3f}"]
        inputs += ["-t", f"{seg_dur:.3f}", "-i", str(bgm_path)]

    fade_out_d = min(fade_out, max(0.5, target_dur * 0.25))
    fade_in_d = min(fade_in, max(0.2, target_dur * 0.15))
    fade_out_st = max(0.0, target_dur - fade_out_d)

    if n_loops == 1:
        fc = (
            f"[0:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"atrim=0:{target_dur:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d={fade_in_d:.2f}:curve=qsin,"
            f"afade=t=out:st={fade_out_st:.3f}:d={fade_out_d:.2f}:curve=qsin[out]"
        )
    else:
        parts = []
        for idx in range(n_loops):
            parts.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo[s{idx}]")
        prev = "s0"
        for idx in range(1, n_loops):
            nxt = f"x{idx}"
            parts.append(f"[{prev}][s{idx}]acrossfade=d={eff_xfade:.2f}:c1=qsin:c2=qsin[{nxt}]")
            prev = nxt
        parts.append(
            f"[{prev}]atrim=0:{target_dur:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d={fade_in_d:.2f}:curve=qsin,"
            f"afade=t=out:st={fade_out_st:.3f}:d={fade_out_d:.2f}:curve=qsin[out]"
        )
        fc = ";".join(parts)

    run([
        "ffmpeg", "-y", "-v", "error",
        *inputs,
        "-filter_complex", fc,
        "-map", "[out]", "-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le",
        looped_wav,
    ])
    first_seam = (seg_dur - eff_xfade) if n_loops >= 2 else None
    return looped_wav, n_loops, seg_dur, eff_xfade, first_seam


def prepare_voice(video_path, voice_arg, work_dir, norm_voice=False):
    """Load lossless voice WAV or extract from video; optionally normalize to -16 LUFS."""
    if voice_arg:
        voice_src = str(Path(voice_arg).expanduser().resolve())
        if not os.path.isfile(voice_src):
            raise FileNotFoundError(f"Voice audio not found: {voice_src}")
    else:
        voice_src = os.path.join(work_dir, "voice_extracted.wav")
        run([
            "ffmpeg", "-y", "-v", "error",
            "-i", str(video_path), "-vn",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le",
            voice_src,
        ])

    if not norm_voice:
        # Ensure stereo 48kHz PCM for consistent sidechain & amix behavior
        voice_ready = os.path.join(work_dir, "voice_ready.wav")
        run([
            "ffmpeg", "-y", "-v", "error", "-i", voice_src,
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le",
            voice_ready,
        ])
        return voice_ready

    ln = "loudnorm=I=-16:TP=-1.5:LRA=11"
    r = run(["ffmpeg", "-hide_banner", "-i", voice_src, "-af", ln + ":print_format=json", "-f", "null", "-"])
    meas = json.loads(re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S).group(0))
    af = (
        f"{ln}:measured_I={meas['input_i']}:measured_TP={meas['input_tp']}"
        f":measured_LRA={meas['input_lra']}:measured_thresh={meas['input_thresh']}"
        f":offset={meas['target_offset']}:linear=true"
    )
    voice_norm = os.path.join(work_dir, "voice_norm.wav")
    run([
        "ffmpeg", "-y", "-v", "error", "-i", voice_src,
        "-af", af, "-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le",
        voice_norm,
    ])
    return voice_norm


def export_check_clips(mp4_path, check_dir, total_dur, first_seam):
    os.makedirs(check_dir, exist_ok=True)
    clips = []
    specs = [("01_intro.mp3", 0.0, min(25.0, total_dur))]
    if total_dur > 45.0:
        specs.append(("02_main.mp3", round(total_dur * 0.25, 1), 25.0))
    if first_seam is not None and first_seam + 6.0 < total_dur:
        specs.append(("03_xfade.mp3", max(0.0, round(first_seam - 6.0, 1)), 16.0))
    if total_dur > 20.0:
        specs.append(("04_outro.mp3", max(0.0, round(total_dur - 16.0, 1)), 16.5))

    for name, start, dur in specs:
        out_p = os.path.join(check_dir, name)
        run([
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{start:.2f}", "-t", f"{dur:.2f}",
            "-i", str(mp4_path), "-vn",
            "-c:a", "libmp3lame", "-b:a", "128k",
            out_p,
        ])
        clips.append(dict(file=out_p, start_sec=start, duration_sec=dur))
    return clips


def main():
    ap = argparse.ArgumentParser(description="Mix background music into a narrated video.")
    ap.add_argument("--video", help="Input video MP4 path")
    ap.add_argument("--voice", default=None,
                    help="Optional lossless narration WAV; if omitted, uses audio from --video")
    ap.add_argument("--bgm", default=None,
                    help="Explicit BGM audio path; if omitted, picks randomly from --bgm-dir")
    ap.add_argument("--bgm-dir", default=default_bgm_dir(),
                    help="BGM music folder (default: <workspace>/bgm)")
    ap.add_argument("--list-bgm", action="store_true",
                    help="List available tracks in --bgm-dir and exit")
    ap.add_argument("--seed", type=int, default=None,
                    help="Optional RNG seed for reproducible BGM selection")
    ap.add_argument("--out", default=None,
                    help="Output MP4 path (default: <video_stem>_bgm.mp4 beside --video)")
    ap.add_argument("--in-place", action="store_true",
                    help="Replace --video atomically after verification")
    ap.add_argument("--preset", choices=sorted(PRESETS.keys()), default="explainer",
                    help="Mixing preset: explainer (default), subtle, or vlog")
    ap.add_argument("--bgm-db", type=float, default=None,
                    help=f"Override base BGM offset in dB relative to voice (explainer: {PRESETS['explainer']['bgm_db']:g} dB)")
    ap.add_argument("--duck-threshold", type=float, default=None,
                    help="Override sidechain RMS threshold (linear, default 0.05 = -26 dBFS)")
    ap.add_argument("--duck-ratio", type=float, default=None,
                    help="Override sidechain compression ratio (default 1.65)")
    ap.add_argument("--duck-attack", type=float, default=None, help="Sidechain attack ms")
    ap.add_argument("--duck-release", type=float, default=None, help="Sidechain release ms")
    ap.add_argument("--no-duck", action="store_true", help="Disable sidechain ducking")
    ap.add_argument("--no-eq", action="store_true", help="Disable vocal-clearance EQ on BGM")
    ap.add_argument("--highpass", type=float, default=None, help="BGM high-pass cutoff Hz")
    ap.add_argument("--eq-low-cut", type=float, default=None, help="BGM 200 Hz cut dB")
    ap.add_argument("--eq-mid-cut", type=float, default=None, help="BGM 2.2 kHz cut dB")
    ap.add_argument("--trim-start", default="auto",
                    help="Trim BGM start: 'auto', 'none', or seconds")
    ap.add_argument("--trim-end", default="auto",
                    help="Trim BGM trailing silence: 'auto', 'none', or seconds")
    ap.add_argument("--xfade", type=float, default=5.0, help="Loop crossfade seconds")
    ap.add_argument("--fade-in", type=float, default=1.2, help="Video start BGM fade-in seconds")
    ap.add_argument("--fade-out", type=float, default=4.0, help="Video end BGM fade-out seconds")
    ap.add_argument("--norm-voice", action="store_true",
                    help="Normalize voice track to -16 LUFS before mixing")
    ap.add_argument("--audio-bitrate", default="192k", help="Output AAC bitrate (default 192k)")
    ap.add_argument("--check-dir", default=None,
                    help="If set, export short MP3 clips (intro/main/xfade/outro) for audition")
    ap.add_argument("--report-json", default=None, help="Optional path to save JSON mix report")
    args = ap.parse_args()

    if args.list_bgm:
        tracks = list_bgm_tracks(args.bgm_dir)
        print(f"BGM directory: {args.bgm_dir} ({len(tracks)} track(s))")
        for p in tracks:
            dur = probe_duration(p)
            print(f"  - {p.name:36s} {int(dur // 60):02d}:{dur % 60:04.1f}  ({p})")
        return

    if not args.video:
        ap.error("--video is required (unless --list-bgm is set)")

    video_path = Path(args.video).expanduser().resolve()
    if not video_path.is_file():
        raise FileNotFoundError(f"Video not found: {video_path}")

    if args.in_place:
        out_path = video_path
    elif args.out:
        out_path = Path(args.out).expanduser().resolve()
    else:
        out_path = video_path.with_name(f"{video_path.stem}_bgm{video_path.suffix}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    same_file = (out_path == video_path)

    cfg = dict(PRESETS[args.preset])
    for key in ("bgm_db", "duck_threshold", "duck_ratio", "duck_attack", "duck_release",
                "highpass", "eq_low_cut", "eq_mid_cut"):
        val = getattr(args, key)
        if val is not None:
            cfg[key] = val

    bgm_path = select_bgm(args.bgm, args.bgm_dir, seed=args.seed)
    target_dur = probe_duration(video_path)

    work_dir = tempfile.mkdtemp(prefix="video_bgm_mix_")
    try:
        voice_wav = prepare_voice(video_path, args.voice, work_dir, norm_voice=args.norm_voice)
        voice_meas = measure_ebur128(voice_wav)
        print(
            f"Video: {video_path.name} ({target_dur:.3f}s) | "
            f"Voice: I={voice_meas['integrated_lufs']:.2f} LUFS, TP={voice_meas['true_peak_dbtp']:.2f} dBTP"
        )

        # 1. Detect trim bounds & loop seamlessly
        src_dur, t_start, t_end = detect_trim_bounds(bgm_path, args.trim_start, args.trim_end, args.xfade)
        looped_wav, n_loops, seg_dur, eff_xfade, first_seam = build_looped_bgm(
            bgm_path, target_dur, work_dir,
            trim_start=t_start, trim_end=t_end,
            xfade=args.xfade, fade_in=args.fade_in, fade_out=args.fade_out,
        )
        print(
            f"BGM: {bgm_path.name} (src={src_dur:.2f}s, trim={t_start:.2f}..{t_end:.2f}s, "
            f"loops={n_loops}x, xfade={eff_xfade:.1f}s)"
        )

        # 2. Gentle vocal-clearance EQ
        if args.no_eq:
            bgm_eq_wav = looped_wav
        else:
            bgm_eq_wav = os.path.join(work_dir, "bgm_eq.wav")
            eq_chain = (
                f"highpass=f={cfg['highpass']:.1f}:poles=2,"
                f"equalizer=f=200:t=q:w=1.0:g={cfg['eq_low_cut']:.2f},"
                f"equalizer=f=2200:t=q:w=1.0:g={cfg['eq_mid_cut']:.2f}"
            )
            run([
                "ffmpeg", "-y", "-v", "error", "-i", looped_wav,
                "-af", eq_chain, "-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le",
                bgm_eq_wav,
            ])

        # 3. Exact relative loudness alignment + optional sidechain ducking
        bgm_meas = measure_ebur128(bgm_eq_wav)
        target_bgm_base = voice_meas["integrated_lufs"] + cfg["bgm_db"]
        linear_gain_db = target_bgm_base - bgm_meas["integrated_lufs"]

        bgm_final_wav = os.path.join(work_dir, "bgm_final.wav")
        if args.no_duck:
            run([
                "ffmpeg", "-y", "-v", "error", "-i", bgm_eq_wav,
                "-af", f"volume={linear_gain_db:.2f}dB",
                "-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le",
                bgm_final_wav,
            ])
        else:
            sc_filter = (
                f"[0:a]volume={linear_gain_db:.2f}dB[bgm_lvl];"
                f"[bgm_lvl][1:a]sidechaincompress="
                f"threshold={cfg['duck_threshold']}:ratio={cfg['duck_ratio']}:knee=6:"
                f"attack={cfg['duck_attack']}:release={cfg['duck_release']}:"
                f"detection=rms:makeup=1[bgm_out]"
            )
            run([
                "ffmpeg", "-y", "-v", "error",
                "-i", bgm_eq_wav, "-i", voice_wav,
                "-filter_complex", sc_filter,
                "-map", "[bgm_out]", "-ar", "48000", "-ac", "2", "-c:a", "pcm_f32le",
                bgm_final_wav,
            ])

        bgm_out_meas = measure_ebur128(bgm_final_wav)
        rel_db = bgm_out_meas["integrated_lufs"] - voice_meas["integrated_lufs"]
        print(
            f"BGM level: src_eq={bgm_meas['integrated_lufs']:.2f} LUFS, gain={linear_gain_db:+.2f} dB, "
            f"base={target_bgm_base:.2f} LUFS -> final={bgm_out_meas['integrated_lufs']:.2f} LUFS "
            f"(rel voice {rel_db:+.2f} dB)"
        )

        # 4. Sum voice + BGM with normalize=0 and true-peak safety ceiling (-1.5 dBFS)
        mixed_wav = os.path.join(work_dir, "audio_mixed.wav")
        nsamp = int(round(target_dur * 48000))
        run([
            "ffmpeg", "-y", "-v", "error",
            "-i", voice_wav, "-i", bgm_final_wav,
            "-filter_complex",
            f"[0:a][1:a]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
            f"alimiter=limit=0.841:attack=2:release=60:level=false,"
            f"apad=whole_len={nsamp},atrim=end_sample={nsamp}[mix]",
            "-map", "[mix]", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
            mixed_wav,
        ])

        # 5. Mux losslessly into MP4 (atomic if writing in-place)
        mux_target = (
            out_path.with_name(f".{out_path.stem}.tmp{out_path.suffix}")
            if same_file else out_path
        )
        run([
            "ffmpeg", "-y", "-v", "error",
            "-i", str(video_path), "-i", mixed_wav,
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", args.audio_bitrate, "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart",
            "-shortest",
            str(mux_target),
        ])

        # 6. Verify delivered MP4
        final_meas = measure_ebur128(mux_target)
        r = run([
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_type,codec_name,duration,sample_rate,channels",
            "-of", "json", str(mux_target),
        ])
        probe = json.loads(r.stdout)
        vs = next(s for s in probe["streams"] if s["codec_type"] == "video")
        as_ = next(s for s in probe["streams"] if s["codec_type"] == "audio")
        v_dur = float(vs["duration"])
        a_dur = float(as_["duration"])
        av_ms = 1000.0 * (a_dur - v_dur)

        if same_file:
            os.replace(mux_target, out_path)

        print(
            f"Delivered: {out_path}\n"
            f"  preset={args.preset} | video={v_dur:.3f}s audio={a_dur:.3f}s A-V={av_ms:+.1f}ms\n"
            f"  ebur128: I={final_meas['integrated_lufs']:.2f} LUFS  "
            f"LRA={final_meas['lra_lu']:.2f} LU  TP={final_meas['true_peak_dbtp']:.2f} dBTP"
        )

        check_clips = []
        if args.check_dir:
            check_clips = export_check_clips(out_path, args.check_dir, v_dur, first_seam)
            print(f"Check clips ({len(check_clips)}): {args.check_dir}")

        if args.report_json:
            report = dict(
                video=str(video_path),
                out=str(out_path),
                bgm=str(bgm_path),
                preset=args.preset,
                config=cfg,
                trim=dict(src_dur=src_dur, start=t_start, end=t_end, loops=n_loops, xfade=eff_xfade),
                voice_loudness=voice_meas,
                bgm_loudness=bgm_out_meas,
                bgm_rel_voice_db=round(rel_db, 2),
                final_loudness=final_meas,
                av_sync_ms=round(av_ms, 1),
                check_clips=check_clips,
            )
            Path(args.report_json).parent.mkdir(parents=True, exist_ok=True)
            with open(args.report_json, "w", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
