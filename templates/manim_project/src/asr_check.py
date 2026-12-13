# -*- coding: utf-8 -*-
"""Dual-ASR listen-back audit of every narration beat (pronunciation QA).

Each beat WAV that tts_build.py actually uses (the exact MD5-cached file recorded in
build/timing.json) is resampled to 16 kHz and transcribed by two independent DashScope
recognisers, fun-asr-realtime and paraformer-realtime-v2, through the skill's
asr_audit.py (`audit_item`, which also raises its standard flags: a spoken 乘 that the
`say` text does not contain, any 乘以 / ×, or an x read as 叉).

On top of that, each transcript is compared with the `say` text after a normalisation that
removes what is *not* a pronunciation problem: punctuation, case, Arabic vs Chinese numerals,
math symbols the recogniser prints (², √, ÷, =, >, π, Δ, ...) and spelling variants of the
same spoken term (艾普西隆/爱普西龙/epsilon, 德尔塔/德塔/delta, 克西/可西, sin/sine,
tan/tangent, 利普希茨/利普西茨, ...). What remains is diffed:
  * `common`  — stretches of the `say` text that BOTH recognisers render differently
                (deleted or replaced at overlapping positions). Two independent models
                hearing the same thing differently is the signature of a real misreading,
                omission or odd break, so these are flagged for review / re-synthesis.
  * per-model similarity and diff, for the manual read-through.
A common deviation whose recognised characters are an exact homophone of the `say` text
(same syllables and tones, e.g. 振荡/震荡, 它/他, 闭区间/“B 区间”) carries no information
about pronunciation; such cases are listed in HOMOPHONES with the evidence that cleared them
and reported as `accepted`. Everything else counts as `unresolved` and must be fixed in
script/narration.py (then re-synthesised and re-checked) before the audio is used.

usage: python src/asr_check.py [CHAPTER/BEAT ...]     (default: all beats)
       python src/asr_check.py --rescore              (re-classify stored transcripts, no API calls)
writes build/check/asr_report.json and build/check/asr_report.md
"""
import difflib
import json
import re
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from config import PROJECT_ROOT, TTS_SKILL_SCRIPTS

ROOT = PROJECT_ROOT
sys.path.insert(0, str(TTS_SKILL_SCRIPTS))
from qwen_tts import _create_client  # noqa: E402
from asr_audit import DEFAULT_MODELS, audit_item  # noqa: E402

TIMING = ROOT / "build" / "timing.json"
OUT_JSON = ROOT / "build" / "check" / "asr_report.json"
OUT_MD = ROOT / "build" / "check" / "asr_report.md"

# symbol -> spoken form (applied before NFKC so ² / ³ are not folded into digits)
SYMBOLS = [("+∞", "正无穷"), ("−∞", "负无穷"), ("-∞", "负无穷"), ("→", "趋于"),
           ("²", "平方"), ("³", "立方"), ("√", "根号"), ("∞", "无穷"), ("÷", "除以"), ("×", "乘"),
           ("·", "乘"), ("≥", "大于等于"), ("≤", "小于等于"), (">", "大于"), ("<", "小于"), ("=", "等于"),
           ("+", "加"), ("π", "派"), ("Δ", "德尔塔"), ("δ", "德尔塔"), ("ε", "艾普西隆"), ("ξ", "克西")]
# spelling variants of one spoken term -> canonical form
TERMS = [
    (r"阿尔法|阿法|alpha|α", "阿尔法"), (r"西塔|希塔|theta|θ", "西塔"), (r"ρ|rho|row|rou|肉", "柔"),
    (r"b\s*\.?\s*o\s*\.?\s*s", "bos"), (r"e\s*\.?\s*o\s*\.?\s*s", "eos"),
    (r"他们", "它们"),
    (r"两(?=[千百万])", "二"),
]
DIGITS = str.maketrans("0123456789", "零一二三四五六七八九")
# (say span, characters both recognisers may print instead, why it is not a misreading)
HOMOPHONES = [
    ("划", {"画"}, "划出边界与画出边界均读 huà chū"),
    ("作", {"做"}, "叫作和叫做同音 jiào zuò"),
    ("它", {"他", "她"}, "它/他 同音 tā，只是用字不同"),
    ("源", {"原"}, "源/原 同音 yuán，只是用字不同"),
    ("值", {"直"}, "值向量/直向量 同音 zhí，只是用字不同"),
    ("积", {"击"}, "点积/点击 同音 diǎn jī，只是用字不同"),
    ("地", {"的"}, "结构助词“地/的”同读轻声 de"),
    ("各", {"个"}, "各头/个头 同音 gè，只是用字不同"),
    ("杭", {"行"}, "合成用同音字“杭”固定矩阵“行”的读音 háng；ASR 按语义写回“行”"),
    ("异", {"抑"}, "异或/抑或 同音 yìhuò（抑或是常用词），只是用字不同"),
    ("异或", {"易货", "驿货"}, "异或/易货/驿货 同音 yìhuò，只是用字不同"),
    ("搭", {"答"}, "搭/答 同读 dā，只是用字不同"),
    ("式", {"示"}, "显式/显示 同音 xiǎnshì，只是用字不同"),
]
# beat-specific acceptances: (beat id, say span, characters both recognisers print, evidence)
BEAT_ACCEPT = []


ZH_D = "零一二三四五六七八九"


def int_zh(n):
    """Spoken Chinese for 0 <= n < 10000 (64 -> 六十四, 12 -> 十二, 20 -> 二十, 105 -> 一百零五)."""
    if n < 10:
        return ZH_D[n]
    out, zero = "", False
    for val, unit in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
        d = n // val % 10
        if d:
            if zero:
                out += "零"
            out += ("" if (unit == "十" and d == 1 and n < 20) else ZH_D[d]) + unit
            zero = False
        elif out:
            zero = True
    return out


def num_zh(m):
    """Arabic number as read aloud: years digit by digit, integers in units, decimals digit by digit."""
    txt, after = m.group(1), m.group(2) or ""
    if after == "年" or (len(txt) == 4 and txt.isdigit() and 1900 <= int(txt) <= 2039):
        return "".join(ZH_D[int(c)] for c in txt) + after
    ip, _, fp = txt.partition(".")
    s = int_zh(int(ip)) if len(ip) < 5 and not (len(ip) > 1 and ip[0] == "0") else "".join(ZH_D[int(c)] for c in ip)
    if fp:
        s += "点" + "".join(ZH_D[int(c)] for c in fp)
    return s + after


def canon(s):
    s = re.sub(r"(\d+(?:\.\d+)?)\s*[%％]", r"百分之\1", s)
    s = re.sub(r"(\d+(?:\.\d+)?)(年)?", num_zh, s)      # numbers -> spoken form (say uses 汉字数字)
    for a, b in SYMBOLS:
        s = s.replace(a, b)
    s = unicodedata.normalize("NFKC", s).lower()
    for pat, rep in TERMS:
        s = re.sub(pat, rep, s)
    s = s.translate(DIGITS)
    return "".join(c for c in s if not (c.isspace() or unicodedata.category(c)[0] in "PSZC"))


def diff(say_c, asr_c):
    sm = difflib.SequenceMatcher(None, say_c, asr_c, autojunk=False)
    ops = [(t, i1, i2, asr_c[j1:j2]) for t, i1, i2, j1, j2 in sm.get_opcodes() if t != "equal"]
    return round(sm.ratio(), 4), ops


def common_deviation(say_c, ops_a, ops_b):
    """Ranges of the canonical say text that both recognisers changed (overlapping spans)."""
    span = lambda ops: [(i1, max(i2, i1 + 1), t, rep) for t, i1, i2, rep in ops]  # noqa: E731
    out = []
    for a1, a2, ta, ra in span(ops_a):
        for b1, b2, tb, rb in span(ops_b):
            if a1 < b2 and b1 < a2:
                lo, hi = min(a1, b1), max(a2, b2)
                out.append(dict(say=say_c[lo:hi] or "∅", fun=f"{ta}:{ra or '∅'}", para=f"{tb}:{rb or '∅'}"))
    return out


def classify(common, beat=None):
    """Mark each common deviation that is an exact homophone as accepted (with the reason)."""
    for c in common:
        reps = {c[k].split(":", 1)[1] for k in ("fun", "para")}
        ops = {c[k].split(":", 1)[0] for k in ("fun", "para")}
        for bid, span, allowed, why in BEAT_ACCEPT:
            if beat == bid and c["say"] == span and ops == {"replace"} and reps <= allowed:
                c["accepted"] = why
        if c.get("accepted"):
            continue
        reps = {c[k].split(":", 1)[1] for k in ("fun", "para")}
        ops = {c[k].split(":", 1)[0] for k in ("fun", "para")}
        for span, allowed, why in HOMOPHONES:
            if c["say"] == span and ops == {"replace"} and reps <= allowed:
                c["accepted"] = why
                break
    return common


def score(row, say):
    """(Re)compute canonical diffs, common deviations and their classification for one row."""
    say_c = canon(say)
    ops = {}
    for m in DEFAULT_MODELS:
        if m in row:
            row[f"{m}_sim"], ops[m] = diff(say_c, canon(row[m]))
            row[f"{m}_diff"] = [f"{t}[{say_c[i1:i2] or '∅'}→{rep or '∅'}]" for t, i1, i2, rep in ops[m]]
    row["common"] = classify(common_deviation(say_c, *[ops[m] for m in DEFAULT_MODELS]), row.get("id")) if len(ops) == 2 else []
    row["unresolved"] = sum(1 for c in row["common"] if not c.get("accepted"))
    return row


def mark(r):
    if r.get("flags"):
        return "FLAG"
    if r.get("unresolved"):
        return "REVIEW"
    return "OK*" if r.get("common") else "OK"


def load_items():
    timing = json.loads(TIMING.read_text(encoding="utf-8"))
    return [dict(id=f"{c['key']}/{b['id']}", wav=Path(b["audio"]), say=b["say"], sub=b["sub"])
            for c in timing["chapters"] for b in c["beats"]]


def itn_times(row, say):
    """Drop the asr_audit 乘号 flag when the recogniser's inverse text normalisation merely printed a spoken 乘
    as ×: allowed only if 乘 + × in the transcript does not exceed the 乘 count of the say text and no 乘以 / 叉
    appears. The cleared flag is kept in row["itn"] for the report."""
    exp = say.count("乘")
    keep, cleared = [], []
    for f in row.get("flags") or []:
        m = f.split(":", 1)[0]
        txt = row.get(m, "")
        if "乘号" in f and "乘以" not in txt and "叉" not in txt and txt.count("乘") + txt.count("×") <= exp:
            cleared.append(f + f" -> ITN 把口播的“乘”写成 ×（乘 {txt.count('乘')} + × {txt.count('×')} ≤ say {exp}）")
        else:
            keep.append(f)
    row["flags"] = keep
    if cleared:
        row["itn"] = cleared
    return row


def check(item, client):
    row = audit_item(item["id"], item["wav"], item["say"], client, list(DEFAULT_MODELS))
    row["sub"] = item["sub"]
    return score(itn_times(row, item["say"]), item["say"])


def write_md(rows):
    fa, pa = DEFAULT_MODELS
    n_flag = sum(1 for r in rows if r.get("flags"))
    n_common = sum(1 for r in rows if r.get("common"))
    n_acc = sum(1 for r in rows for c in r.get("common") or [] if c.get("accepted"))
    n_open = sum(r.get("unresolved", 0) for r in rows)
    verdict = "全部通过" if not (n_flag or n_open) else "存在未解决问题"
    L = ["# 双 ASR 发音回听报告", "",
         f"- 结论：**{verdict}**（检查 {len(rows)} 拍；标准标记 {n_flag} 拍；未解决的共同偏离 {n_open} 处）",
         f"- ASR 模型：{fa}、{pa}",
         f"- asr_audit 标准标记（乘/乘以/×/叉）：{n_flag} 拍；两模型共同偏离 `say` 的片段：{n_common} 拍，"
         f"其中 {n_acc} 处为已核验的同音字（OK*），{n_open} 处未解决",
         f"- 平均相似度（规范化后）：{fa} {sum(r.get(fa + '_sim', 0) for r in rows) / len(rows):.3f}，"
         f"{pa} {sum(r.get(pa + '_sim', 0) for r in rows) / len(rows):.3f}", ""]
    for r in rows:
        L += [f"## [{mark(r)}] {r['id']}", "", f"- say：{r['say']}",
              f"- {fa}（{r.get(fa + '_sim', 0):.3f}）：{r.get(fa, '')}",
              f"- {pa}（{r.get(pa + '_sim', 0):.3f}）：{r.get(pa, '')}"]
        for f in r.get("flags") or []:
            L.append(f"- **标记**：{f}")
        for f in r.get("itn") or []:
            L.append(f"- ITN 说明（非误读）：{f}")
        for c in r.get("common") or []:
            tag = f"同音字，接受：{c['accepted']}" if c.get("accepted") else "**未解决**"
            L.append(f"- 共同偏离：`{c['say']}` → fun `{c['fun']}` / para `{c['para']}`（{tag}）")
        L.append("")
    OUT_MD.write_text("\n".join(L), encoding="utf-8")


def main():
    if sys.argv[1:] == ["--rescore"]:
        rows = json.loads(OUT_JSON.read_text(encoding="utf-8"))
        for r in rows:
            score(r, r["say"])
        OUT_JSON.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        write_md(rows)
        summary(rows, rows)
        return
    items = load_items()
    if sys.argv[1:]:
        items = [it for it in items if any(it["id"] == a or it["id"].startswith(a) for a in sys.argv[1:])]
    client = _create_client()
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(lambda it: check(it, client), items))
    if OUT_JSON.is_file() and sys.argv[1:]:          # partial re-check: merge into the full report
        old = {r["id"]: r for r in json.loads(OUT_JSON.read_text(encoding="utf-8"))}
        old.update({r["id"]: r for r in rows})
        order = [it["id"] for it in load_items()]
        rows_all = [old[i] for i in order if i in old]
    else:
        rows_all = rows
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(rows_all, ensure_ascii=False, indent=1), encoding="utf-8")
    write_md(rows_all)
    summary(rows, rows_all)


def summary(rows, rows_all):
    for r in rows:
        for f in r.get("itn") or []:
            print(f"        (itn) {f}")
        print(f"[{mark(r):6s}] {r['id']}  sim fun={r.get(DEFAULT_MODELS[0] + '_sim', 0):.3f} "
              f"para={r.get(DEFAULT_MODELS[1] + '_sim', 0):.3f}")
        print(f"        say : {r['say']}")
        for m in DEFAULT_MODELS:
            print(f"        {m[:9]}: {r.get(m, '')}")
        for f in r.get("flags") or []:
            print(f"        !! {f}")
        for c in r.get("common") or []:
            tag = f"accepted homophone: {c['accepted']}" if c.get("accepted") else "UNRESOLVED"
            print(f"        ~~ both differ at `{c['say']}`: fun {c['fun']} | para {c['para']}  [{tag}]")
    n_open = sum(r.get("unresolved", 0) for r in rows_all)
    n_flag = sum(1 for r in rows_all if r.get("flags"))
    print(f"checked {len(rows)} beats now; report covers {len(rows_all)} beats: {n_flag} asr_audit flags, "
          f"{sum(1 for r in rows_all if r.get('common'))} beats with common deviations, "
          f"{n_open} unresolved -> {'PASS' if not (n_flag or n_open) else 'FAIL'}")


if __name__ == "__main__":
    main()
