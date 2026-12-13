#!/usr/bin/env python3
"""Offline checks and vidIQ MCP argument generation. Never sends a request."""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import yaml
from PIL import Image


class ConfigLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        data = super().construct_mapping(node, deep)
        if len(data) != len(node.value):
            raise ValueError("YAML 含重复键，请逐项核对")
        return data


def check(condition, message):
    if not condition:
        raise ValueError(message)


def clean(value, field):
    check(isinstance(value, str) and value.strip(), f"{field} 必须是非空文本")
    check(not re.search(r"[<>\x00-\x08\x0b-\x1f]|\[\[|\]\]|\*\*|\x60\x60\x60|\$[^$\n]+\$|"
                        r"\[[^\n]+?\]\([^)]+\)|file://|(?:^|\s)(?:/home/|/Users/|~/|[A-Za-z]:\\)",
                        value), f"{field} 含尖括号、控制字符、标记语法或本机路径")
    if field != "description":
        check("\n" not in value and value.strip() == value, f"{field} 含换行或首尾空格")
    return value


def file_at(base, value, field):
    check(isinstance(value, str) and value.strip(), f"{field} 缺少文件路径")
    p = (base / value).resolve()
    check(p.is_file() and p.stat().st_size > 0, f"{field} 文件不存在或为空：{p}")
    return p


def probe(video):
    check(video.suffix.lower() in (".mp4", ".mov"), "vidIQ 本地导入使用 MP4 或 MOV")
    check(video.stat().st_size <= 4_000_000_000, "视频超过本地导入的 4000 MB 保守限制")
    proc = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                           "-show_entries", "stream=codec_type,width,height,duration:format=format_name",
                           "-of", "json", str(video)], capture_output=True, timeout=45, check=True)
    data = json.loads(proc.stdout)
    check("mov" in data["format"]["format_name"].split(","), "需真实的 MP4/MOV 容器")
    streams = data["streams"]
    v = next((x for x in streams if x["codec_type"] == "video"), None)
    a = next((x for x in streams if x["codec_type"] == "audio"), None)
    check(v and a, "成片必须有视频与音频轨")
    duration = float(v["duration"])
    check(math.isfinite(duration) and duration > 0, "无效视频时长")
    check(abs(duration - float(a["duration"])) <= 0.050001, "音视频时长差超过 50 ms")
    return duration


def clock(stamp):
    check(isinstance(stamp, str) and re.fullmatch(r"(?:\d+:)?\d{1,2}:[0-5]\d", stamp),
          "章节时间应为 MM:SS 或 H:MM:SS")
    parts = list(map(int, stamp.split(":")))
    check(parts[-2] < 60 or len(parts) == 2, "章节分钟值越界")
    return sum(x * 60**i for i, x in enumerate(reversed(parts)))


def description(cfg, base, video, duration):
    text = clean(cfg.get("description"), "description").rstrip()
    lines = [s.strip() for s in text.splitlines() if re.match(r"^\s*\d+:\d\d", s)]
    check(all(re.fullmatch(r"(?:\d+:)?\d{1,2}:[0-5]\d\s+\S.*", s) for s in lines),
          "每个时间戳后须用空格分隔章节标题")
    if "chapters" in cfg:
        path = file_at(base, cfg["chapters"], "chapters")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        check(isinstance(data, dict) and isinstance(data.get("chapters"), list)
              and data["chapters"], "chapters.json 缺少章节")
        if "video" in data:
            check(Path(data["video"]).name == video.name, "章节对应的成片文件名不一致")
        if "total_duration_sec" in data:
            check(abs(float(data["total_duration_sec"]) - duration) <= 0.1, "章节总时长与成片不一致")
        rows = data["chapters"]
        stamps = [row["start_mmss"] for row in rows]
        for row in rows:
            if "start_sec" in row:
                check(abs(clock(row["start_mmss"]) - float(row["start_sec"])) < 1,
                      "章节时间戳与 start_sec 不符")
        if lines:
            check([s.split()[0] for s in lines] == stamps, "简介时间轴与 chapters.json 不一致")
        else:
            lines = [f"{row['start_mmss']} {clean(row['title'], '章节标题')}" for row in rows]
            text += "\n\n章节\n" + "\n".join(lines)
    if lines:
        check(len(lines) >= 3 and lines[0].split()[0] == "00:00", "手动章节须从 00:00 开始且至少 3 段")
        times = [clock(s.split()[0]) for s in lines] + [duration]
        check(all(b - a >= 10 for a, b in zip(times, times[1:])),
              "章节须递增且每段至少 10 秒（含片尾），可合并短章节")
    check(len(text) <= 5000, "含章节的简介超过 5000 字符")
    return text


def check_subtitles(path, duration):
    check(path.suffix.lower() == ".srt", "字幕应为 UTF-8 SRT")
    blocks = re.split(r"\n[ \t]*\n+", path.read_text(encoding="utf-8-sig").strip())
    stamp = r"(\d+:[0-5]\d:[0-5]\d),(\d{3})"
    previous = -1
    for i, block in enumerate(blocks, 1):
        lines = block.splitlines()
        check(len(lines) >= 3 and lines[0].isdigit() and any(t.strip() for t in lines[2:]),
              f"SRT 第 {i} 段缺少序号、时间或正文")
        m = re.fullmatch(stamp + r"\s+-->\s+" + stamp, lines[1])
        check(m, f"SRT 第 {i} 段时间格式不正确")
        start, end = (clock(m[j]) + int(m[j+1])/1000 for j in (1, 3))
        check(previous <= start < end <= duration + 0.05, f"SRT 第 {i} 段倒序或越界")
        previous = start


def validate(args):
    cfg = yaml.load(args.config.read_text(encoding="utf-8-sig"), Loader=ConfigLoader)
    keys = {"video", "cover", "subtitles", "chapters", "channel_id", "title", "description",
            "tags", "category_id", "privacy", "publish_at"}
    check(isinstance(cfg, dict) and all(isinstance(k, str) for k in cfg), "YAML 顶层应为字符串键的映射")
    check(not cfg.keys() - keys, f"未知字段：{cfg.keys() - keys}")
    channel = cfg.get("channel_id")
    check(isinstance(channel, str) and re.fullmatch(r"UC[\w-]{22}", channel, re.ASCII),
          "channel_id 应为 UC 开头的 24 位频道 ID")
    check(cfg.get("privacy") == args.visibility, "privacy 缺失或与 --visibility 不一致（默认 private）")
    cat = cfg.get("category_id")
    check(type(cat) is int and cat > 0, "category_id 应为正整数，如教育 27、科技 28")
    title = clean(cfg.get("title"), "title")
    check(len(title) <= 100, "标题超过 100 字符")
    tags = cfg.get("tags", [])
    check(isinstance(tags, list) and len(tags) <= 30, "tags 应为最多 30 项的列表")
    for tag in tags:
        clean(tag, "标签")
        check(len(tag) <= 100 and not (len(tag) == 1 and ord(tag) <= 255), "标签可能被 YouTube 丢弃")
    check(len(set(t.casefold() for t in tags)) == len(tags), "标签重复")
    check(len(",".join(tags)) + 2*sum(" " in t for t in tags) <= 500, "标签总长度超过 500 字符")
    dest = dict(platform="YOUTUBE", platformAccountId=channel, title=title,
                privacyStatus=args.visibility, categoryId=cat, tags=tags)
    if "publish_at" in cfg:
        check(args.allow_schedule and args.visibility == "private",
              "定时将自动公开，须明确授权后指定 --allow-schedule，且 privacy 为 private")
        when = cfg["publish_at"]
        check(isinstance(when, str) and "T" in when, "publish_at 要使用带引号的 ISO 8601 时间")
        dt = datetime.fromisoformat(when.replace("Z", "+00:00"))
        check(dt.tzinfo is not None, "定时须含时区")
        now = datetime.now(timezone.utc)
        check(now < dt <= now + timedelta(days=365), "定时须在未来 365 天内")
        dest["publishAt"] = dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    base = args.config.parent
    video = file_at(base, cfg.get("video"), "video")
    duration = probe(video)
    if "cover" in cfg:
        cover = file_at(base, cfg["cover"], "cover")
        check(cover.stat().st_size < 2_000_000, "封面须小于 2 MB")
        with Image.open(cover) as im:
            check(im.format in {"PNG", "JPEG"} and im.size == (1920, 1080), "项目封面须为 1920×1080 PNG/JPEG")
            im.verify()
    if "subtitles" in cfg:
        check_subtitles(file_at(base, cfg["subtitles"], "subtitles"), duration)
    text = description(cfg, base, video, duration)
    if args.emit == "preview":
        return {"video": video.name, "durationSeconds": duration,
                "cover": cover.name if "cover" in cfg else None,
                "subtitlesLocalOnly": cfg.get("subtitles"), "description": text, **dest}
    if args.emit == "local":
        return {"localFile": {"path": str(video), "sizeBytes": video.stat().st_size,
                              "contentType": "video/mp4" if video.suffix.lower() == ".mp4" else "video/quicktime"}}
    if args.emit == "draft":
        check(args.channel_id == channel, "--channel-id 必须提供回查所得的匹配频道 ID")
        check(args.upload_id, "缺少已就绪的 --upload-id")
        check(bool(args.image_id) == ("cover" in cfg), "--image-id 与 cover 须配套")
        if args.image_id:
            dest["thumbnailImageId"] = str(args.image_id)
        return {"text": text, "media": [{"type": "video", "id": str(args.upload_id)}], "destinations": [dest]}
    return (f"[PASS] {video.name} | {duration:.3f}s | {channel} | {args.visibility}"
            f" | 简介 {len(text)} 字符 | {title}"
            + (f" | 定时公开 {dest['publishAt']}" if "publishAt" in dest else "")
            + (" | SRT 仅本地校验" if "subtitles" in cfg else "") + " | 未联网")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("-c", "--config", type=Path, required=True)
    p.add_argument("--visibility", choices=("private", "unlisted", "public"), default="private")
    p.add_argument("--allow-schedule", action="store_true")
    p.add_argument("--emit", choices=("check", "preview", "local", "draft"), default="check",
                   help="预检、本地预览、视频导入参数或草稿参数，均不联网")
    p.add_argument("--channel-id")
    p.add_argument("--upload-id", type=UUID)
    p.add_argument("--image-id", type=UUID)
    try:
        result = validate(p.parse_args())
    except (OSError, ValueError, TypeError, KeyError, OverflowError, yaml.YAMLError,
            subprocess.SubprocessError, Image.DecompressionBombError, SyntaxError) as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
