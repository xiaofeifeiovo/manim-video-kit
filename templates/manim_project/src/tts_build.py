# -*- coding: utf-8 -*-
"""Audio-first voiceover build with Qwen-Audio-3.1-TTS-Plus.

Pipeline (one command: `python src/tts_build.py`)
  0. lint script/narration.py: cue counts, anchor names/positions, banned hedge phrases,
     "letter x letter" readings, unintended "乘以", sub ↔ 口播文案.md verbatim check
  1. per beat: DashScope WebSocket synthesis (48 kHz PCM -> WAV, native word timestamps,
     MD5 cache in audio/beats/<chapter>_<beat>_<md5>.wav + .json)
  2. silence trim -> robust char-level alignment of the TTS tokens against the clean `say`
     text -> energy-onset refinement -> animation anchors / subtitle cues
  3. chapter assembly (lead + beats + gaps + tail), padded to a whole number of 30 fps
     frames (1600 samples) so each Manim scene can match its audio exactly
  4. deliverables
       audio/<chapter>.wav              raw chapter narration (scene audio)
       audio/full_narration.wav         all chapters back to back (raw level)
       audio/full_narration_master.wav  -16 LUFS / TP <= -1.5 dBTP voice master (BGM input)
       audio/full_narration.srt         subtitle cues on the film timeline
       audio/words.json                 word timestamps (chapter-relative and film time)
       audio/manifest.json              audio time inventory (chapters / beats / files / loudness)
       build/timing.json                anchors + cues per beat (Manim input; asr_audit --timing)
       build/align_report.json          per-beat alignment diagnostics

Alignment (map_words)
  DashScope tokens do not match the source text 1:1: punctuation is glued to the next
  token ("，越"), spaces lead English pieces (" x"), words are split ("s" "ine") and the
  service normalises spellings ("sin" -> "sine", "tan" -> "tangent"). Both sides are reduced
  to a normalised character stream (NFKC, lower-case, no whitespace / punctuation /
  symbols) and aligned monotonically with difflib. Every clean character must land on an
  equal opcode, except whitelisted service normalisations (sin/sine, tan/tangent,
  cos/cosine) that only extend a token; anything else fails the build.

Onset refinement
  A token that carries leading punctuation spans the pause before it. Each anchor / cue time
  that falls into silence is moved forward to the first voiced 10 ms frame inside the same
  token, so animations and captions start with the voice, not with the pause.
"""
import difflib
import json
import re
import subprocess
import sys
import unicodedata
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from config import (
    CH_LEAD,
    CH_TAIL,
    FPS,
    MODEL,
    PROJECT_ROOT,
    RATE,
    SAMPLE_RATE,
    SCRIPT_MD,
    TITLE,
    TTS_SKILL_SCRIPTS,
    VOICE,
)

ROOT = PROJECT_ROOT
sys.path.insert(0, str(ROOT / "script"))
sys.path.insert(0, str(TTS_SKILL_SCRIPTS))
from narration import CHAPTERS  # noqa: E402
from qwen_tts import DEFAULT_INSTRUCTION, _create_client, cache_key, synthesize_beat  # noqa: E402

AUD = ROOT / "audio"
BEATS = AUD / "beats"
BUILD = ROOT / "build"
SR = SAMPLE_RATE
FRAME = SR // FPS            # samples per video frame (1600 @ 48 kHz / 30 fps)
INSTRUCTION = DEFAULT_INSTRUCTION
WORKERS = 3
ENV_HOP = 0.01               # 10 ms energy frames
LOUD_TARGET = dict(I=-16.0, TP=-1.5, LRA=11.0)

# AGENTS.md §4: no hedge-style negative disclaimers in the narration
BANNED = ("不能说明", "更不能", "不代表", "不等于", "并非", "并不意味着", "不意味着")
# service-side text normalisations that may extend a token without being a misreading
NORMALISATIONS = {}


# ------------------------------------------------------------------ markup
def parse(s):
    clean, cues, anchors = "", [0], {}
    i = 0
    while i < len(s):
        c = s[i]
        if c == "|":
            cues.append(len(clean))
            i += 1
        elif c == "{":
            j = s.index("}", i)
            name = s[i + 1:j]
            if name in anchors:
                raise ValueError(f"duplicate anchor {name!r} in: {s}")
            anchors[name] = len(clean)
            i = j + 1
        else:
            clean += c
            i += 1
    return clean, cues, anchors


def cjk_only(s):
    return "".join(c for c in s if "\u4e00" <= c <= "\u9fff")


def lint():
    """Static checks on the narration script; returns a list of problems (empty = OK)."""
    errs = []
    doc = cjk_only(SCRIPT_MD.read_text(encoding="utf-8")) if SCRIPT_MD.is_file() else None
    if doc is None:
        errs.append(f"missing narration document {SCRIPT_MD}")
    keys = set()
    for ch in CHAPTERS:
        if ch["key"] in keys:
            errs.append(f"duplicate chapter key {ch['key']}")
        keys.add(ch["key"])
        ids = set()
        for b in ch["beats"]:
            tag = f"{ch['key']}/{b['id']}"
            if b["id"] in ids:
                errs.append(f"{tag}: duplicate beat id")
            ids.add(b["id"])
            try:
                clean, cues, anchors = parse(b["say"])
            except ValueError as e:
                errs.append(f"{tag}: {e}")
                continue
            if b["sub"].count("|") != b["say"].count("|"):
                errs.append(f"{tag}: cue count sub={b['sub'].count('|') + 1} say={b['say'].count('|') + 1}")
            if "{" in b["sub"] or "}" in b["sub"]:
                errs.append(f"{tag}: anchor markup inside sub")
            for k, p in anchors.items():
                if p >= len(clean.rstrip("。，；：？！、 ")):
                    errs.append(f"{tag}: anchor {k} sits at the end of the text")
            for w in BANNED:
                if w in b["sub"] or w in clean:
                    errs.append(f"{tag}: banned hedge phrase {w!r}")
            if re.search(r"[A-Za-z]\s+[xX]\s+[A-Za-z]", clean):
                errs.append(f"{tag}: 'letter x letter' pattern in say (read as 乘/叉)")
            if "乘以" in clean:
                errs.append(f"{tag}: '乘以' in say (asr_audit flags it unconditionally; use 乘上)")
            if "\u2223" in clean or "|" in clean:
                errs.append(f"{tag}: absolute-value bar inside say")
            if doc is not None:
                for cue in b["sub"].split("|"):
                    c = cjk_only(cue)
                    if c and c not in doc:
                        errs.append(f"{tag}: subtitle cue not verbatim in 口播文案.md: {cue.strip()}")
    return errs


# ------------------------------------------------------------------ synthesis
def synth(text, wav, wjson, client):
    meta = synthesize_beat(text, wav, wjson, model=MODEL, voice=VOICE, rate=RATE, sample_rate=SR,
                           instruction=INSTRUCTION, trim=False, loudnorm=False, use_cache=True, client=client)
    return meta.get("cached", False)


def read_wav(path):
    with wave.open(str(path), "rb") as wf:
        assert wf.getframerate() == SR and wf.getnchannels() == 1 and wf.getsampwidth() == 2, path
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def write_wav(path, y):
    pcm = (np.clip(y, -1.0, 1.0) * 32767.0).round().astype(np.int16).tobytes()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm)


def load_trim(wav):
    """Trim dead air (−46 dB, 35 ms lead / 110 ms tail, 6 ms fades). Returns (audio, cut_sec)."""
    x = read_wav(wav)
    win = int(0.01 * SR)
    n = len(x) // win
    rms = np.sqrt(np.mean(x[: n * win].reshape(n, win) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    loud = np.where(db > -46)[0]
    on, off = loud[0] * win, (loud[-1] + 1) * win
    s0 = max(0, on - int(0.035 * SR))
    s1 = min(len(x), off + int(0.11 * SR))
    y = x[s0:s1].copy()
    f = int(0.006 * SR)
    y[:f] *= np.linspace(0, 1, f)
    y[-f:] *= np.linspace(1, 0, f)
    return y, s0 / SR


def envelope_db(y):
    win = int(ENV_HOP * SR)
    n = int(np.ceil(len(y) / win))
    pad = np.zeros(n * win, np.float32)
    pad[: len(y)] = y
    rms = np.sqrt(np.mean(pad.reshape(n, win) ** 2, axis=1) + 1e-12)
    return 20 * np.log10(rms)


# ------------------------------------------------------------------ alignment
def norm_chars(s):
    """[(normalised_char, index_in_s)] skipping whitespace / punctuation / symbols."""
    out = []
    for i, c in enumerate(s):
        for nc in unicodedata.normalize("NFKC", c).lower():
            if nc.isspace() or unicodedata.category(nc)[0] in "PSZC":
                continue
            out.append((nc, i))
    return out


def map_words(clean, words):
    """Monotonic char-level alignment of TTS tokens against `clean`.

    Returns dict(chars=[[clean_pos, start, end, token_idx, matched]], stats=...).
    """
    a = norm_chars(clean)
    b = []  # (char, start, end, token_idx)
    for wi, w in enumerate(words):
        nc = [c for c, _ in norm_chars(str(w["text"]))]
        if not nc:
            continue
        ts, te = float(w["start"]), float(w["end"])
        k = len(nc)
        for j, c in enumerate(nc):
            b.append((c, ts + (te - ts) * j / k, ts + (te - ts) * (j + 1) / k, wi))
    sm = difflib.SequenceMatcher(None, [c for c, _ in a], [c for c, *_ in b], autojunk=False)
    amap = [None] * len(a)
    stats = dict(clean_chars=len(a), tts_chars=len(b), equal=0, replaced=[], missing=[], extra=[],
                 normalised=[])
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for d in range(i2 - i1):
                amap[i1 + d] = j1 + d
            stats["equal"] += i2 - i1
        elif tag == "replace":
            stats["replaced"].append(("".join(c for c, _ in a[i1:i2]), "".join(c for c, *_ in b[j1:j2])))
            if i2 - i1 == j2 - j1:
                for d in range(i2 - i1):
                    amap[i1 + d] = j1 + d
        elif tag == "delete":
            stats["missing"].append("".join(c for c, _ in a[i1:i2]))
        elif tag == "insert":
            ins = "".join(c for c, *_ in b[j1:j2])
            if ("", ins) in NORMALISATIONS:
                stats["normalised"].append(NORMALISATIONS[("", ins)])
            else:
                stats["extra"].append(ins)
    chars = []
    for k, (c, pos) in enumerate(a):
        j = amap[k]
        if j is not None:
            _, ts, te, wi = b[j]
            chars.append([pos, ts, te, wi, True])
        else:
            chars.append([pos, None, None, None, False])
    for k, ch in enumerate(chars):  # interpolate unmatched chars (only used if the build is forced)
        if ch[1] is None:
            prv = next((chars[q][2] for q in range(k - 1, -1, -1) if chars[q][1] is not None), 0.0)
            nxt = next((chars[q][1] for q in range(k + 1, len(chars)) if chars[q][1] is not None), prv)
            ch[1] = ch[2] = 0.5 * (prv + nxt)
    stats["matched"] = sum(1 for ch in chars if ch[4])
    return dict(chars=chars, stats=stats)


def char_time(p, mapped, words, env, thr, fallback):
    """Time when the first spoken character at/after clean position p is voiced."""
    for pos, ts, te, wi, exact in mapped["chars"]:
        if pos >= p:
            if not exact:
                return ts, dict(exact=False, raw=ts, snap=0.0, tok=None)
            t = ts
            tok_end = float(words[wi]["end"])
            i = int(np.floor(t / ENV_HOP))
            snap = 0.0
            if 0 <= i < len(env) and env[i] < thr:
                k = i
                lim = min(len(env), int(np.floor((tok_end - 0.02) / ENV_HOP)))
                while k < lim and env[k] < thr:
                    k += 1
                if k < lim:
                    t = max(t, k * ENV_HOP)
                    snap = t - ts
            return t, dict(exact=True, raw=round(ts, 3), snap=round(snap, 3), tok=str(words[wi]["text"]))
    return fallback, dict(exact=True, raw=fallback, snap=0.0, tok="<end>")


# ------------------------------------------------------------------ loudness
def ffmpeg(args):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin"] + args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-2000:])
    return r.stderr


def loudnorm_json(stderr):
    return json.loads(re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, re.S).group(0))


def ebur128(path):
    err = ffmpeg(["-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"])
    tail = err[err.rfind("Summary:"):]
    get = lambda pat: float(re.search(pat, tail, re.S).group(1))  # noqa: E731
    return dict(I=get(r"I:\s*(-?[\d.]+) LUFS"), LRA=get(r"LRA:\s*(-?[\d.]+) LU"),
                TP=get(r"True peak:\s*Peak:\s*(-?[\d.]+) dBFS"))


def master(raw_wav, out_wav):
    """-16 LUFS voice master: gain + oversampled −3 dBFS limiter, then 2-pass linear loudnorm."""
    ln = f"loudnorm=I={LOUD_TARGET['I']}:TP={LOUD_TARGET['TP']}:LRA={LOUD_TARGET['LRA']}"
    m0 = loudnorm_json(ffmpeg(["-i", str(raw_wav), "-af", ln + ":print_format=json", "-f", "null", "-"]))
    gain = LOUD_TARGET["I"] - float(m0["input_i"]) + 0.6
    lim = out_wav.with_suffix(".lim.wav")
    ffmpeg(["-y", "-v", "error", "-i", str(raw_wav), "-af",
            f"aresample=192000,volume={gain:.2f}dB,alimiter=limit=0.708:attack=2:release=60:level=false,"
            "aresample=48000", "-c:a", "pcm_f32le", str(lim)])
    m1 = loudnorm_json(ffmpeg(["-i", str(lim), "-af", ln + ":print_format=json", "-f", "null", "-"]))
    af = (f"{ln}:measured_I={m1['input_i']}:measured_TP={m1['input_tp']}:measured_LRA={m1['input_lra']}"
          f":measured_thresh={m1['input_thresh']}:offset={m1['target_offset']}:linear=true:print_format=json")
    m2 = loudnorm_json(ffmpeg(["-y", "-i", str(lim), "-af", af, "-ar", str(SR), "-ac", "1",
                               "-c:a", "pcm_s16le", str(out_wav)]))
    lim.unlink()
    # keep the master sample-exact with the raw track
    n_raw = wave.open(str(raw_wav), "rb").getnframes()
    y = read_wav(out_wav)
    if len(y) != n_raw:
        y = np.pad(y, (0, max(0, n_raw - len(y))))[:n_raw]
        write_wav(out_wav, y)
    meas = ebur128(out_wav)
    return dict(raw_input_I=float(m0["input_i"]), raw_input_TP=float(m0["input_tp"]), pre_gain_db=round(gain, 2),
                normalization_type=m2.get("normalization_type"), I=meas["I"], TP=meas["TP"], LRA=meas["LRA"])


# ------------------------------------------------------------------ helpers
def srt_ts(t):
    ms = max(0, int(round(t * 1000)))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def rel(p):
    return str(Path(p).relative_to(ROOT))


# ------------------------------------------------------------------ build
def main(force=False):
    errs = lint()
    if errs:
        print("NARRATION LINT FAILED:")
        for e in errs:
            print("  !!", e)
        if not force:
            sys.exit(2)
    else:
        print("lint OK: cues/anchors consistent, 0 banned phrases, 0 letter-x-letter, subs verbatim in 口播文案.md")

    BEATS.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)
    plan = []
    for ch in CHAPTERS:
        for b in ch["beats"]:
            clean, cues, anchors = parse(b["say"])
            subs = b["sub"].split("|")
            h = cache_key(clean, MODEL, VOICE, RATE, SR, INSTRUCTION, trim=False)
            wav = BEATS / f"{ch['key']}_{b['id']}_{h}.wav"
            plan.append((ch, b, clean, cues, anchors, subs, wav, wav.with_suffix(".json"), h))

    client = _create_client()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        res = list(pool.map(lambda p: synth(p[2], p[6], p[7], client), plan))
    print(f"TTS {MODEL} voice={VOICE} rate={RATE} sr={SR}: {len(plan)} beats, "
          f"{sum(res)} cached, {len(plan) - sum(res)} synthesized")

    timing = dict(title=TITLE, engine="qwen-tts", model=MODEL, voice=VOICE, rate=RATE, sr=SR, fps=FPS,
                  instruction=INSTRUCTION, chapters=[])
    report, problems, words_out, chapter_audio = [], [], [], []
    film_t, idx = 0.0, 0
    for ch in CHAPTERS:
        t = ch.get("lead", CH_LEAD)
        pieces = [np.zeros(int(round(t * SR)), np.float32)]
        beats_out, ch_words = [], []
        nb = len(ch["beats"])
        for bi in range(nb):
            _, b, clean, cues, anchors, subs, wav, wj, h = plan[idx]
            idx += 1
            y, cut = load_trim(wav)
            words = json.loads(wj.read_text(encoding="utf-8"))
            for w in words:
                w["start"] = float(w["start"]) - cut
                w["end"] = float(w["end"]) - cut
            dur = len(y) / SR
            env = envelope_db(y)
            thr = max(-50.0, float(np.percentile(env, 95)) - 32.0)
            mapped = map_words(clean, words)
            st = mapped["stats"]
            tag = f"{ch['key']}/{b['id']}"
            mono = all(words[i + 1]["start"] >= words[i]["start"] - 1e-6 for i in range(len(words) - 1))
            last_tok_end = max(w["end"] for w in words) if words else dur
            last_end = min(last_tok_end, dur)
            voiced = np.where(env > thr)[0]
            voiced_end = (voiced[-1] + 1) * ENV_HOP if len(voiced) else dur
            if st["matched"] != st["clean_chars"] or st["missing"] or st["replaced"] or st["extra"]:
                problems.append(f"{tag}: alignment {st['matched']}/{st['clean_chars']} missing={st['missing']} "
                                f"replaced={st['replaced']} extra={st['extra']}")
            if not mono:
                problems.append(f"{tag}: token timestamps not monotonic")
            if last_tok_end > voiced_end + 0.25:
                problems.append(f"{tag}: last token end {last_tok_end:.3f} far past voiced end {voiced_end:.3f}")
            bstart = t
            anc, anc_info = {}, {}
            for k, p in anchors.items():
                at, info = char_time(p, mapped, words, env, thr, last_end)
                if not info["exact"]:
                    problems.append(f"{tag}: anchor {k} fell back to interpolation")
                anc[k] = round(bstart + max(0.0, at), 3)
                anc_info[k] = dict(rel=round(max(0.0, at), 3), **info)
            order = sorted(anchors, key=lambda k: anchors[k])
            for k1, k2 in zip(order, order[1:]):
                if anc[k2] < anc[k1] - 1e-6:
                    problems.append(f"{tag}: anchors {k1}->{k2} out of order")
            cue_raw = []
            for p in cues:
                ct, info = char_time(p, mapped, words, env, thr, last_end)
                if not info["exact"]:
                    problems.append(f"{tag}: cue @{p} fell back to interpolation")
                cue_raw.append((ct, info))
            cue_t = [bstart + max(0.0, ct - 0.06) for ct, _ in cue_raw]
            cue_list = []
            for ci, txt in enumerate(subs):
                cst = cue_t[ci]
                cen = cue_t[ci + 1] - 0.02 if ci + 1 < len(subs) else bstart + last_end + 0.22
                cue_list.append(dict(text=txt.strip(), start=round(cst, 3), end=round(cen, 3)))
            for w in words:
                ch_words.append(dict(text=w["text"], start=round(bstart + max(0.0, w["start"]), 3),
                                     end=round(bstart + max(0.0, w["end"]), 3), beat=b["id"]))
            beats_out.append(dict(id=b["id"], start=round(bstart, 3), end=round(bstart + dur, 3),
                                  speech_end=round(bstart + last_end, 3), anchors=anc, cues=cue_list,
                                  say=clean, sub=b["sub"].replace("|", ""), gap=b["gap"],
                                  audio=str(wav), hash=h))
            report.append(dict(beat=tag, clean_chars=st["clean_chars"], matched=st["matched"],
                               tts_tokens=len(words), extra=st["extra"], replaced=st["replaced"],
                               missing=st["missing"], normalised=st["normalised"], clip=round(dur, 3),
                               trimmed_lead=round(cut, 3), last_token_end=round(last_tok_end, 3),
                               voiced_end=round(voiced_end, 3), thr_db=round(thr, 1), anchors=anc_info,
                               cues=[dict(rel=round(c, 3), **i) for c, i in cue_raw],
                               tokens=[w["text"] for w in words]))
            pieces.append(y)
            t += dur
            if bi < nb - 1:
                g = b["gap"]
                pieces.append(np.zeros(int(round(g * SR)), np.float32))
                t += g
        tail = ch.get("tail", CH_TAIL)
        pieces.append(np.zeros(int(round(tail * SR)), np.float32))
        audio = np.concatenate(pieces)
        pad = (-len(audio)) % FRAME                 # whole number of video frames
        audio = np.pad(audio, (0, pad))
        total = len(audio) / SR
        # stitch subtitle cue ends across short gaps so captions do not flicker
        for i in range(len(beats_out) - 1):
            last = beats_out[i]["cues"][-1]
            nxt = beats_out[i + 1]["cues"][0]["start"]
            if nxt - last["end"] < 0.75:
                last["end"] = round(nxt - 0.03, 3)
            else:
                last["end"] = round(min(last["end"] + 0.35, nxt - 0.03), 3)
        lastc = beats_out[-1]["cues"][-1]
        lastc["end"] = round(min(lastc["end"] + 0.3, total), 3)
        write_wav(AUD / f"{ch['key']}.wav", audio)
        chapter_audio.append(audio)
        timing["chapters"].append(dict(key=ch["key"], title=ch["title"], hud=ch["hud"], duration=round(total, 3),
                                       frames=len(audio) // FRAME, film_start=round(film_t, 3),
                                       lead=ch.get("lead", CH_LEAD), tail=round(tail + pad / SR, 3),
                                       beats=beats_out))
        words_out.append(dict(key=ch["key"], film_start=round(film_t, 3), words=ch_words))
        film_t += total
        print(f"{ch['key']:14s} {total:7.3f}s  frames={len(audio) // FRAME:5d}  beats={nb}")

    (BUILD / "timing.json").write_text(json.dumps(timing, ensure_ascii=False, indent=1), encoding="utf-8")
    (BUILD / "align_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- full narration, voice master, SRT, words, manifest
    full = np.concatenate(chapter_audio)
    full_wav, master_wav, srt_path = AUD / "full_narration.wav", AUD / "full_narration_master.wav", \
        AUD / "full_narration.srt"
    write_wav(full_wav, full)
    loud = master(full_wav, master_wav)
    cues_abs = []
    for c in timing["chapters"]:
        for b in c["beats"]:
            for q in b["cues"]:
                cues_abs.append([c["film_start"] + q["start"], min(c["film_start"] + q["end"],
                                                                   c["film_start"] + c["duration"]), q["text"]])
    for i in range(len(cues_abs) - 1):
        if cues_abs[i][1] > cues_abs[i + 1][0] - 0.02:
            cues_abs[i][1] = cues_abs[i + 1][0] - 0.02
    srt_path.write_text("\n".join(f"{i}\n{srt_ts(s)} --> {srt_ts(e)}\n{tx}\n"
                                  for i, (s, e, tx) in enumerate(cues_abs, 1)), encoding="utf-8")
    for wc in words_out:
        for w in wc["words"]:
            w["film_start"] = round(wc["film_start"] + w["start"], 3)
            w["film_end"] = round(wc["film_start"] + w["end"], 3)
    (AUD / "words.json").write_text(json.dumps(dict(title=TITLE, time_base="seconds; start/end are chapter-"
                                                    "relative, film_start/film_end are on the full timeline",
                                                    chapters=words_out), ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    speech_total = sum(r["clip"] for r in report)
    manifest = dict(
        title=TITLE, engine="qwen-tts", model=MODEL, voice=VOICE, rate=RATE, sample_rate=SR, fps=FPS,
        instruction=INSTRUCTION, word_timestamps=True, cache="audio/beats/<chapter>_<beat>_<md5[:10]>.wav (+ .json)",
        total_duration=round(len(full) / SR, 3), total_frames=len(full) // FRAME,
        speech_duration=round(speech_total, 3), n_chapters=len(timing["chapters"]), n_beats=len(report),
        files=dict(chapters=[f"audio/{c['key']}.wav" for c in timing["chapters"]],
                   full_raw=rel(full_wav), voice_master=rel(master_wav), srt=rel(srt_path),
                   words="audio/words.json", timing="build/timing.json", align_report="build/align_report.json"),
        loudness=loud,
        chapters=[dict(key=c["key"], title=c["title"], hud=c["hud"], wav=f"audio/{c['key']}.wav",
                       duration=c["duration"], frames=c["frames"], film_start=c["film_start"],
                       film_end=round((round(c["film_start"] * FPS) + c["frames"]) / FPS, 3),  # exact frame grid
                       speech=round(sum(b["end"] - b["start"] for b in c["beats"]), 3),
                       beats=[dict(id=b["id"], start=b["start"], end=b["end"], speech_end=b["speech_end"],
                                   duration=round(b["end"] - b["start"], 3),
                                   film_start=round(c["film_start"] + b["start"], 3),
                                   film_end=round(c["film_start"] + b["end"], 3), gap_after=b["gap"],
                                   md5=b["hash"], wav=rel(b["audio"]), words=rel(Path(b["audio"]).with_suffix(".json")),
                                   n_cues=len(b["cues"]), n_anchors=len(b["anchors"]))
                              for b in c["beats"]])
                  for c in timing["chapters"]])
    (AUD / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- summary
    tot_c = sum(r["clean_chars"] for r in report)
    tot_m = sum(r["matched"] for r in report)
    n_anc = sum(len(r["anchors"]) for r in report)
    n_cue = sum(len(r["cues"]) for r in report)
    snaps = [a["snap"] for r in report for a in r["anchors"].values()] + [c["snap"] for r in report for c in r["cues"]]
    total = len(full) / SR
    print(f"map_words: {tot_m}/{tot_c} chars matched ({100.0 * tot_m / max(1, tot_c):.2f}%), "
          f"{sum(1 for r in report if r['matched'] == r['clean_chars'])}/{len(report)} beats 100%")
    print(f"anchors: {n_anc}, subtitle cues: {n_cue}, onset snaps applied: {sum(1 for s in snaps if s > 0)} "
          f"(max {max(snaps):.3f}s)")
    print(f"speech {speech_total:.2f}s, total {total:.3f}s = {int(total // 60)}:{total % 60:06.3f}, "
          f"frames {len(full) // FRAME}")
    print(f"voice master: I={loud['I']:.1f} LUFS  TP={loud['TP']:.1f} dBTP  LRA={loud['LRA']:.1f} LU  "
          f"({loud['normalization_type']})")
    if problems:
        print("ALIGNMENT PROBLEMS:")
        for p in problems:
            print("  !!", p)
        if not force:
            sys.exit(2)
    else:
        print("alignment OK: 0 word-not-found, 0 fallback anchors/cues")


if __name__ == "__main__":
    if "--lint" in sys.argv:
        e = lint()
        print("\n".join(e) if e else "lint OK")
        sys.exit(2 if e else 0)
    main(force="--force" in sys.argv)
