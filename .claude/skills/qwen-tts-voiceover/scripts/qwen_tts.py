#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reusable Qwen-Audio-3.1-TTS-Plus voiceover generator for Audio-First video pipelines.

Supports both CLI usage and Python library imports for Manim Audio-First
video pipelines. Uses DashScope SDK v2 WebSocket streaming with:
  - model: qwen-audio-3.1-tts-plus
  - default voice: xunanchuan_v3.1 (许南川, calm magnetic male narrator)
  - lossless 48 kHz PCM wrapped into spec-compliant WAV headers
  - native word/character-level timestamps (word_timestamp_enabled=True)
  - MD5 caching, automatic retries, optional silence trimming & loudnorm

Credential resolution (never printed or logged):
  1. explicit --api-key / api_key argument
  2. DASHSCOPE_API_KEY environment variable
  3. ~/.config/dashscope/api_key (chmod 600)
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import warnings
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

DEFAULT_MODEL = "qwen-audio-3.1-tts-plus"
DEFAULT_VOICE = "xunanchuan_v3.1"
DEFAULT_RATE = 1.08
DEFAULT_SAMPLE_RATE = 48000
DEFAULT_REGION = "cn-beijing"
DEFAULT_INSTRUCTION = (
    "沉稳清晰的科技与数学科普男声讲解，语速平稳略明快，吐字清楚，逻辑转折与关键术语处自然停顿并轻度重读"
)
DEFAULT_KEY_FILE = Path.home() / ".config" / "dashscope" / "api_key"


def load_api_key(explicit: Optional[str] = None) -> str:
    """Resolve DashScope API key without ever echoing it."""
    if explicit and explicit.strip():
        return explicit.strip()
    env_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    if env_key:
        return env_key
    if DEFAULT_KEY_FILE.is_file():
        key = DEFAULT_KEY_FILE.read_text(encoding="utf-8").strip()
        if key:
            return key
    raise RuntimeError(
        "未找到阿里云百炼 API Key。请设置环境变量 DASHSCOPE_API_KEY，"
        f"或将 Key 写入 {DEFAULT_KEY_FILE}（权限 600）。"
    )


def _create_client(
    api_key: Optional[str] = None,
    region: Optional[str] = None,
    workspace: Optional[str] = None,
):
    import dashscope

    resolved_key = load_api_key(api_key)
    resolved_region = region or os.getenv("DASHSCOPE_REGION", DEFAULT_REGION)
    resolved_ws = workspace or os.getenv("DASHSCOPE_WORKSPACE") or None
    kwargs: Dict[str, Any] = {"api_key": resolved_key, "region": resolved_region}
    if resolved_ws:
        kwargs["workspace"] = resolved_ws
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="no workspace configured.*")
        return dashscope.Client(**kwargs)


def write_wav_from_pcm(pcm: bytes, path: Path, sample_rate: int = DEFAULT_SAMPLE_RATE) -> None:
    """Write a spec-compliant 16-bit mono WAV file from raw PCM bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)


def trim_pcm_silence(
    pcm: bytes,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    threshold_db: float = -46.0,
    lead_sec: float = 0.035,
    tail_sec: float = 0.11,
    fade_sec: float = 0.006,
) -> Tuple[bytes, float]:
    """Trim dead air at start/end of 16-bit mono PCM; returns (trimmed_pcm, cut_start_sec)."""
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    win = max(1, int(0.01 * sample_rate))
    n = len(x) // win
    if n == 0:
        return pcm, 0.0
    rms = np.sqrt(np.mean(x[: n * win].reshape(n, win) ** 2, axis=1) + 1e-12)
    db = 20.0 * np.log10(rms)
    loud = np.where(db > threshold_db)[0]
    if len(loud) == 0:
        return pcm, 0.0
    on = int(loud[0]) * win
    off = int(loud[-1] + 1) * win
    s0 = max(0, on - int(lead_sec * sample_rate))
    s1 = min(len(x), off + int(tail_sec * sample_rate))
    y = x[s0:s1].copy()
    f = min(int(fade_sec * sample_rate), len(y) // 4)
    if f > 0:
        y[:f] *= np.linspace(0.0, 1.0, f, dtype=np.float32)
        y[-f:] *= np.linspace(1.0, 0.0, f, dtype=np.float32)
    out_i16 = np.clip(np.round(y * 32767.0), -32768, 32767).astype(np.int16)
    return out_i16.tobytes(), s0 / float(sample_rate)


def _extract_words(sentence_ends: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Convert DashScope sentence-end payloads into monotonic seconds-based word list."""
    words: List[Dict[str, Any]] = []
    time_offset_ms = 0.0
    last_end_ms = 0.0
    for idx, sent in enumerate(sentence_ends):
        raw_words = sent.get("words") or []
        if not raw_words:
            continue
        first_begin = float(raw_words[0].get("begin_time", 0))
        if idx > 0 and first_begin + time_offset_ms < last_end_ms - 50.0:
            time_offset_ms = last_end_ms
        for w in raw_words:
            txt = str(w.get("text", ""))
            bt = float(w.get("begin_time", 0)) + time_offset_ms
            et = float(w.get("end_time", bt)) + time_offset_ms
            last_end_ms = max(last_end_ms, et)
            words.append(
                {
                    "text": txt,
                    "start": round(bt / 1000.0, 4),
                    "end": round(et / 1000.0, 4),
                }
            )
    return words


def synthesize_pcm(
    text: str,
    *,
    model: str = DEFAULT_MODEL,
    voice: str = DEFAULT_VOICE,
    rate: float = DEFAULT_RATE,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    instruction: Optional[str] = DEFAULT_INSTRUCTION,
    pitch: Optional[float] = None,
    volume: Optional[int] = None,
    enable_ssml: Optional[bool] = None,
    word_timestamps: bool = True,
    api_key: Optional[str] = None,
    region: Optional[str] = None,
    workspace: Optional[str] = None,
    retries: int = 5,
    client: Any = None,
) -> Tuple[bytes, List[Dict[str, Any]], Dict[str, Any]]:
    """Synthesize text via DashScope WebSocket and return (pcm_bytes, words, meta)."""
    if not text or not text.strip():
        raise ValueError("text 不能为空")

    cli = client or _create_client(api_key=api_key, region=region, workspace=workspace)
    params: Dict[str, Any] = {}
    if word_timestamps:
        params["word_timestamp_enabled"] = True
    if instruction:
        params["instruction"] = instruction

    last_err: Optional[Exception] = None
    for attempt in range(retries):
        try:
            pcm = bytearray()
            sentence_ends: List[Dict[str, Any]] = []
            last_nonempty_sentence: Optional[Dict[str, Any]] = None
            usage: Dict[str, Any] = {}

            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", message="no workspace configured.*")
                with cli.audio.tts.connect(
                    model=model,
                    voice=voice,
                    format="pcm",
                    sample_rate=sample_rate,
                    rate=rate,
                    pitch=pitch,
                    volume=volume,
                    enable_ssml=enable_ssml,
                    parameters=params,
                ) as sess:
                    sess.send_text(text)
                    sess.stop()
                    for frame in sess.events():
                        if isinstance(frame, bytes):
                            pcm.extend(frame)
                        elif isinstance(frame, dict):
                            payload = frame.get("payload") or {}
                            if payload.get("usage"):
                                usage = payload["usage"]
                            out = payload.get("output") or {}
                            sent = out.get("sentence")
                            if isinstance(sent, dict) and sent.get("words"):
                                last_nonempty_sentence = sent
                            if out.get("type") == "sentence-end" and isinstance(sent, dict):
                                sentence_ends.append(sent)

            if not pcm:
                raise RuntimeError("DashScope TTS 返回空音频")
            if word_timestamps and not sentence_ends and last_nonempty_sentence:
                sentence_ends.append(last_nonempty_sentence)

            words = _extract_words(sentence_ends) if word_timestamps else []
            meta = {
                "model": model,
                "voice": voice,
                "rate": rate,
                "sample_rate": sample_rate,
                "instruction": instruction or "",
                "duration_sec": round(len(pcm) / (sample_rate * 2.0), 4),
                "word_count": len(words),
                "usage": usage,
            }
            return bytes(pcm), words, meta
        except Exception as exc:
            last_err = exc
            if attempt + 1 < retries:
                wait_s = min(12.0, 1.5 * (2**attempt))
                print(
                    f"[qwen_tts] retry {attempt + 1}/{retries} after {wait_s:.1f}s "
                    f"({type(exc).__name__}: {exc})",
                    file=sys.stderr,
                )
                time.sleep(wait_s)
    raise RuntimeError(f"Qwen TTS 合成失败（已重试 {retries} 次）: {last_err}") from last_err


def _find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    candidate = Path.home() / ".local" / "bin" / "ffmpeg"
    if candidate.is_file():
        return str(candidate)
    raise RuntimeError("未找到 ffmpeg，请确认 ~/.local/bin 或 PATH 中已安装 ffmpeg。")


def _encode_output(
    wav_tmp: Path,
    out_path: Path,
    sample_rate: int,
    loudnorm: bool = False,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ext = out_path.suffix.lower()
    if ext == ".wav" and not loudnorm:
        if wav_tmp != out_path:
            shutil.move(str(wav_tmp), str(out_path))
        return

    ffmpeg = _find_ffmpeg()
    cmd = [ffmpeg, "-y", "-v", "error", "-i", str(wav_tmp)]
    if loudnorm:
        cmd += ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11"]
    cmd += ["-ar", str(sample_rate), "-ac", "1"]
    if ext == ".mp3":
        cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
    elif ext == ".m4a" or ext == ".aac":
        cmd += ["-c:a", "aac", "-b:a", "192k"]
    elif ext == ".wav":
        cmd += ["-c:a", "pcm_s16le"]
    cmd.append(str(out_path))
    subprocess.run(cmd, check=True)
    if wav_tmp != out_path and wav_tmp.exists():
        wav_tmp.unlink()


def cache_key(
    text: str,
    model: str,
    voice: str,
    rate: float,
    sample_rate: int,
    instruction: Optional[str],
    trim: bool,
) -> str:
    payload = json.dumps(
        {
            "text": text,
            "model": model,
            "voice": voice,
            "rate": round(rate, 4),
            "sample_rate": sample_rate,
            "instruction": instruction or "",
            "trim": bool(trim),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.md5(payload.encode("utf-8")).hexdigest()[:10]


def synthesize_beat(
    text: str,
    out_audio: Path,
    out_words_json: Optional[Path] = None,
    *,
    model: str = DEFAULT_MODEL,
    voice: str = DEFAULT_VOICE,
    rate: float = DEFAULT_RATE,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    instruction: Optional[str] = DEFAULT_INSTRUCTION,
    trim: bool = False,
    loudnorm: bool = False,
    use_cache: bool = True,
    api_key: Optional[str] = None,
    region: Optional[str] = None,
    workspace: Optional[str] = None,
    client: Any = None,
) -> Dict[str, Any]:
    """Synthesize one beat to WAV/MP3 + optional word-timestamp JSON (with cache)."""
    out_audio = Path(out_audio)
    if use_cache and out_audio.is_file() and (out_words_json is None or Path(out_words_json).is_file()):
        words = json.loads(Path(out_words_json).read_text(encoding="utf-8")) if out_words_json else []
        return {
            "audio": str(out_audio),
            "timestamps": str(out_words_json) if out_words_json else None,
            "cached": True,
            "word_count": len(words),
        }

    pcm, words, meta = synthesize_pcm(
        text,
        model=model,
        voice=voice,
        rate=rate,
        sample_rate=sample_rate,
        instruction=instruction,
        word_timestamps=(out_words_json is not None),
        api_key=api_key,
        region=region,
        workspace=workspace,
        client=client,
    )

    cut_sec = 0.0
    if trim:
        pcm, cut_sec = trim_pcm_silence(pcm, sample_rate=sample_rate)
        if cut_sec > 0.0 and words:
            for w in words:
                w["start"] = round(max(0.0, w["start"] - cut_sec), 4)
                w["end"] = round(max(w["start"], w["end"] - cut_sec), 4)
        meta["duration_sec"] = round(len(pcm) / (sample_rate * 2.0), 4)
        meta["trimmed_lead_sec"] = round(cut_sec, 4)

    wav_tmp = out_audio if (out_audio.suffix.lower() == ".wav" and not loudnorm) else out_audio.with_suffix(".tmp.wav")
    write_wav_from_pcm(pcm, wav_tmp, sample_rate=sample_rate)
    _encode_output(wav_tmp, out_audio, sample_rate=sample_rate, loudnorm=loudnorm)

    if out_words_json is not None:
        wp = Path(out_words_json)
        wp.parent.mkdir(parents=True, exist_ok=True)
        wp.write_text(json.dumps(words, ensure_ascii=False, indent=2), encoding="utf-8")

    meta["audio"] = str(out_audio)
    meta["timestamps"] = str(out_words_json) if out_words_json else None
    meta["cached"] = False
    return meta


def _format_srt_ts(sec: float) -> str:
    ms = max(0, int(round(sec * 1000.0)))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def run_batch(
    manifest_path: Path,
    out_dir: Path,
    *,
    model: str,
    voice: str,
    rate: float,
    sample_rate: int,
    instruction: Optional[str],
    trim: bool,
    workers: int,
    merge_wav: Optional[Path],
    merge_srt: Optional[Path],
    loudnorm: bool,
    no_cache: bool,
) -> Dict[str, Any]:
    """Batch-synthesize beats from a JSON list of {id, text, sub?, gap?} items."""
    items = json.loads(manifest_path.read_text(encoding="utf-8"))
    if isinstance(items, dict) and "beats" in items:
        items = items["beats"]
    if not isinstance(items, list) or not items:
        raise ValueError("manifest 必须是非空 JSON 数组或包含 beats 数组的对象")

    beats_dir = out_dir / "beats"
    beats_dir.mkdir(parents=True, exist_ok=True)
    client = _create_client()

    tasks = []
    for i, item in enumerate(items):
        bid = str(item.get("id") or f"b{i + 1:02d}")
        text = str(item.get("text") or item.get("say") or "").strip()
        if not text:
            raise ValueError(f"第 {i + 1} 条 beat ({bid}) 缺少 text/say")
        b_voice = str(item.get("voice") or voice)
        b_rate = float(item.get("rate") or rate)
        b_inst = item.get("instruction", instruction)
        h = cache_key(text, model, b_voice, b_rate, sample_rate, b_inst, trim)
        wav_path = beats_dir / f"{bid}_{h}.wav"
        ts_path = beats_dir / f"{bid}_{h}.json"
        tasks.append((i, bid, text, str(item.get("sub") or text), float(item.get("gap", 0.35)), b_voice, b_rate, b_inst, wav_path, ts_path))

    results: Dict[int, Dict[str, Any]] = {}

    def _worker(t):
        i, bid, text, _sub, _gap, b_voice, b_rate, b_inst, wav_path, ts_path = t
        meta = synthesize_beat(
            text,
            wav_path,
            ts_path,
            model=model,
            voice=b_voice,
            rate=b_rate,
            sample_rate=sample_rate,
            instruction=b_inst,
            trim=trim,
            loudnorm=False,
            use_cache=(not no_cache),
            client=client,
        )
        return i, meta

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for i, meta in pool.map(_worker, tasks):
            results[i] = meta
            bid = tasks[i][1]
            flag = "CACHED" if meta.get("cached") else "SYNTH"
            print(f"[{flag}] {bid}: {meta['audio']}")

    summary_beats = []
    merged_pcm = bytearray()
    srt_lines = []
    cursor = 0.0

    for idx_pos, t in enumerate(tasks):
        i, bid, text, sub, gap, b_voice, b_rate, _b_inst, wav_path, ts_path = t
        with wave.open(str(wav_path), "rb") as wf:
            nframes = wf.getnframes()
            sr = wf.getframerate()
            raw = wf.readframes(nframes)
        dur = nframes / float(sr)
        words = json.loads(ts_path.read_text(encoding="utf-8"))
        shifted_words = [
            {
                "text": w["text"],
                "start": round(cursor + float(w["start"]), 4),
                "end": round(cursor + float(w["end"]), 4),
            }
            for w in words
        ]
        summary_beats.append(
            {
                "id": bid,
                "text": text,
                "sub": sub,
                "voice": b_voice,
                "rate": b_rate,
                "start": round(cursor, 4),
                "end": round(cursor + dur, 4),
                "duration": round(dur, 4),
                "gap": gap,
                "audio": str(wav_path),
                "timestamps": str(ts_path),
                "words": shifted_words,
            }
        )
        srt_lines.append(
            f"{idx_pos + 1}\n{_format_srt_ts(cursor)} --> {_format_srt_ts(cursor + dur)}\n{sub}\n"
        )
        merged_pcm.extend(raw)
        cursor += dur
        if idx_pos < len(tasks) - 1 and gap > 0:
            gap_samples = int(round(gap * sample_rate))
            merged_pcm.extend(b"\x00\x00" * gap_samples)
            cursor += gap_samples / float(sample_rate)

    manifest_out = {
        "model": model,
        "voice": voice,
        "rate": rate,
        "sample_rate": sample_rate,
        "total_duration_sec": round(cursor, 4),
        "beats": summary_beats,
    }
    manifest_out_path = out_dir / "beats_timing.json"
    manifest_out_path.write_text(json.dumps(manifest_out, ensure_ascii=False, indent=2), encoding="utf-8")

    if merge_wav is not None:
        wav_tmp = merge_wav if (merge_wav.suffix.lower() == ".wav" and not loudnorm) else merge_wav.with_suffix(".tmp.wav")
        write_wav_from_pcm(bytes(merged_pcm), wav_tmp, sample_rate=sample_rate)
        _encode_output(wav_tmp, merge_wav, sample_rate=sample_rate, loudnorm=loudnorm)
        manifest_out["merged_audio"] = str(merge_wav)

    if merge_srt is not None:
        merge_srt.parent.mkdir(parents=True, exist_ok=True)
        merge_srt.write_text("\n".join(srt_lines), encoding="utf-8")
        manifest_out["merged_srt"] = str(merge_srt)

    return manifest_out


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Qwen-Audio-3.1-TTS-Plus 通用视频配音脚本（阿里云百炼 DashScope）"
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    def add_common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--model", default=DEFAULT_MODEL, help=f"模型名（默认 {DEFAULT_MODEL}）")
        sp.add_argument("--voice", default=DEFAULT_VOICE, help=f"音色 ID（默认 {DEFAULT_VOICE} 许南川沉稳男声）")
        sp.add_argument("--rate", type=float, default=DEFAULT_RATE, help=f"语速倍率（默认 {DEFAULT_RATE}）")
        sp.add_argument("--sample-rate", type=int, default=DEFAULT_SAMPLE_RATE, help=f"采样率（默认 {DEFAULT_SAMPLE_RATE}）")
        sp.add_argument("--instruction", default=DEFAULT_INSTRUCTION, help="自然语言语气/风格指令（传空串禁用）")
        sp.add_argument("--trim", action="store_true", help="裁剪首尾冗余静音并同步平移时间戳")
        sp.add_argument("--loudnorm", action="store_true", help="通过 ffmpeg 标准化响度至 -16 LUFS")
        sp.add_argument("--no-cache", action="store_true", help="忽略已有缓存强制重新合成")

    sp_s = sub.add_parser("synth", help="合成单段文本为音频 + 字级时间戳 JSON")
    add_common(sp_s)
    grp = sp_s.add_mutually_exclusive_group(required=True)
    grp.add_argument("--text", help="待合成文本")
    grp.add_argument("--text-file", type=Path, help="包含待合成文本的文件路径")
    sp_s.add_argument("-o", "--out", type=Path, required=True, help="输出音频路径（支持 .wav / .mp3 / .m4a）")
    sp_s.add_argument("--timestamps", type=Path, default=None, help="输出字级时间戳 JSON 路径")

    sp_b = sub.add_parser("batch", help="批量分拍合成（带 MD5 缓存与可选整轨拼接）")
    add_common(sp_b)
    sp_b.add_argument("--manifest", type=Path, required=True, help="输入分拍 JSON 清单")
    sp_b.add_argument("--out-dir", type=Path, required=True, help="输出目录（含 beats/ 与 beats_timing.json）")
    sp_b.add_argument("--workers", type=int, default=3, help="并发数（默认 3）")
    sp_b.add_argument("--merge-audio", type=Path, default=None, help="可选：拼接整轨音频输出路径")
    sp_b.add_argument("--merge-srt", type=Path, default=None, help="可选：导出简易分拍 SRT 字幕路径")

    sp_t = sub.add_parser("test", help="生成一段沉稳男声测试试听音频")
    add_common(sp_t)
    sp_t.add_argument("-o", "--out", type=Path, required=True, help="试听输出路径（.wav 或 .mp3）")
    sp_t.add_argument(
        "--text",
        default="原始 Transformer 把 LayerNorm 放在残差相加之后，叫后归一化；今天几乎所有大模型却都把它挪到了子层前面，叫前归一化。",
        help="测试文本",
    )
    return p


def main() -> None:
    args = build_parser().parse_args()
    inst = args.instruction if args.instruction else None

    if args.cmd == "synth":
        text = args.text if args.text is not None else args.text_file.read_text(encoding="utf-8").strip()
        meta = synthesize_beat(
            text,
            args.out,
            args.timestamps,
            model=args.model,
            voice=args.voice,
            rate=args.rate,
            sample_rate=args.sample_rate,
            instruction=inst,
            trim=args.trim,
            loudnorm=args.loudnorm,
            use_cache=(not args.no_cache),
        )
        print(json.dumps(meta, ensure_ascii=False, indent=2))
    elif args.cmd == "batch":
        summary = run_batch(
            args.manifest,
            args.out_dir,
            model=args.model,
            voice=args.voice,
            rate=args.rate,
            sample_rate=args.sample_rate,
            instruction=inst,
            trim=args.trim,
            workers=args.workers,
            merge_wav=args.merge_audio,
            merge_srt=args.merge_srt,
            loudnorm=args.loudnorm,
            no_cache=args.no_cache,
        )
        print(
            f"完成：共 {len(summary['beats'])} 拍，总时长 {summary['total_duration_sec']:.2f}s，"
            f"时间轴写入 {args.out_dir / 'beats_timing.json'}"
        )
    elif args.cmd == "test":
        ts_path = args.out.with_suffix(".json")
        meta = synthesize_beat(
            args.text,
            args.out,
            ts_path,
            model=args.model,
            voice=args.voice,
            rate=args.rate,
            sample_rate=args.sample_rate,
            instruction=inst,
            trim=args.trim,
            loudnorm=args.loudnorm,
            use_cache=False,
        )
        print(json.dumps(meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
