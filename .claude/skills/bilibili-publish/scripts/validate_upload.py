#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pre-flight validator for biliup upload.yaml.

Checks:
  - Valid YAML & biliup-cli v1.3.8 schema (`submit` PascalCase: App / Web / BCutAndroid)
  - Video file and cover image exist (and cover <= 2 MB)
  - Explicit `tid` != 171 (esports default trap)
  - `tag`: 1..10 comma-separated clean tags, no `#`, no whitespace padding, each <= 20 chars
  - `copyright` & `source` consistency (1 => empty source; 2 => non-empty source)
  - `desc`: <= 250 chars (biliup App/edit hard truncation limit), clean plain text
    (no Markdown/LaTeX/Obsidian links)
  - Optional `--chapters chapters.json`: verifies timestamps in `desc` match final MP4 chapters
  - Warns if `is_only_self != 1` (unless `--allow-public` is passed)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import List, Optional

import yaml

VALID_SUBMIT = {"App", "Web", "BCutAndroid"}
FORBIDDEN_DESC_TOKENS = ("$", "**", "[[", "]]", "```")


def validate(config_path: Path, chapters_path: Optional[Path], allow_public: bool) -> List[str]:
    errors: List[str] = []
    warnings: List[str] = []

    if not config_path.is_file():
        return [f"配置文件不存在: {config_path}"]

    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"YAML 解析失败: {exc}"]

    if not isinstance(data, dict):
        return ["YAML 顶层必须是映射对象"]

    submit = data.get("submit")
    if submit is not None and submit not in VALID_SUBMIT:
        errors.append(f"submit={submit!r} 无效，biliup-cli v1.3.8 要求 PascalCase: {sorted(VALID_SUBMIT)}")

    streamers = data.get("streamers")
    if not isinstance(streamers, dict) or not streamers:
        return errors + ["缺少非空 streamers 映射"]

    expected_ts: Optional[List[str]] = None
    if chapters_path is not None:
        if not chapters_path.is_file():
            errors.append(f"chapters.json 不存在: {chapters_path}")
        else:
            ch_data = json.loads(chapters_path.read_text(encoding="utf-8"))
            expected_ts = [c["start_mmss"] for c in ch_data.get("chapters", [])]

    base_dir = config_path.parent
    for video_key, cfg in streamers.items():
        prefix = f"[{Path(video_key).name}]"
        if not isinstance(cfg, dict):
            errors.append(f"{prefix} 配置项必须是映射")
            continue

        vpath = Path(video_key)
        if not vpath.is_absolute():
            vpath = (base_dir / vpath).resolve()
        if not vpath.is_file():
            errors.append(f"{prefix} 视频文件不存在: {vpath}")

        cover = cfg.get("cover")
        if not cover:
            warnings.append(f"{prefix} 未指定 cover（强烈建议提供 1920x1080 封面）")
        else:
            cpath = Path(cover)
            if not cpath.is_absolute():
                cpath = (base_dir / cpath).resolve()
            if not cpath.is_file():
                errors.append(f"{prefix} 封面文件不存在: {cpath}")
            else:
                sz_mb = cpath.stat().st_size / (1024 * 1024)
                if sz_mb > 2.0:
                    errors.append(f"{prefix} 封面过大 ({sz_mb:.2f} MB > 2.0 MB 上限)")

        title = str(cfg.get("title") or "").strip()
        if not title:
            errors.append(f"{prefix} 缺少 title")
        elif len(title) > 80:
            errors.append(f"{prefix} title 过长 ({len(title)} > 80 字)")

        tid = cfg.get("tid")
        if tid is None:
            errors.append(f"{prefix} 未指定 tid（biliup 默认 171 电子竞技，必须显式设置）")
        elif int(tid) == 171:
            errors.append(f"{prefix} tid=171（电子竞技），科普视频应设为 231/201/208 等")

        tag_raw = str(cfg.get("tag") or "").strip()
        if not tag_raw:
            errors.append(f"{prefix} 缺少 tag")
        else:
            if "，" in tag_raw:
                errors.append(f"{prefix} tag 包含中文逗号，请改用英文半角逗号 ','")
            tags = tag_raw.split(",")
            if not (1 <= len(tags) <= 10):
                errors.append(f"{prefix} tag 数量应为 1–10 个，当前 {len(tags)} 个")
            for t in tags:
                if not t or t.strip() != t:
                    errors.append(f"{prefix} tag 含空项或首尾空格: {t!r}")
                if "#" in t:
                    errors.append(f"{prefix} tag 不应包含 '#': {t!r}")
                if len(t) > 20:
                    errors.append(f"{prefix} 单个 tag 超过 20 字符: {t!r}")

        cr = cfg.get("copyright", 1)
        src = str(cfg.get("source") or "").strip()
        if cr == 1 and src:
            errors.append(f"{prefix} 自制稿件 (copyright=1) 不应填写 source")
        elif cr == 2 and not src:
            errors.append(f"{prefix} 转载稿件 (copyright=2) 必须填写 source")

        desc = str(cfg.get("desc") or "").rstrip("\n")
        if not desc.strip():
            warnings.append(f"{prefix} desc 为空")
        else:
            if len(desc) > 250:
                errors.append(
                    f"{prefix} desc 长度为 {len(desc)} 字，超过 biliup App/edit 接口 250 字硬截断上限！"
                )
            for tok in FORBIDDEN_DESC_TOKENS:
                if tok in desc:
                    errors.append(f"{prefix} desc 残留未清洗的 Markdown/LaTeX 标记: {tok!r}")
            if re.search(r"\[[^\]]+\]\(https?://", desc):
                errors.append(f"{prefix} desc 残留 Markdown 链接语法 [text](url)，请改为纯文本")
            if expected_ts is not None:
                found_ts = re.findall(r"^(\d\d:\d\d)\s+", desc, flags=re.M)
                if found_ts != expected_ts:
                    errors.append(
                        f"{prefix} desc 时间轴 {found_ts} 与 chapters.json {expected_ts} 不一致"
                    )

        is_only_self = cfg.get("is_only_self", 0)
        if is_only_self != 1 and not allow_public:
            warnings.append(f"{prefix} is_only_self={is_only_self}（首次测试投稿建议设为 1 仅自己可见）")

    for w in warnings:
        print(f"[WARN] {w}")
    return errors


def main() -> None:
    p = argparse.ArgumentParser(description="B 站 biliup upload.yaml 投稿前自动校验脚本")
    p.add_argument("-c", "--config", type=Path, required=True, help="upload.yaml 路径")
    p.add_argument("--chapters", type=Path, default=None, help="可选：chapters.json 路径，用于核对时间轴")
    p.add_argument("--allow-public", action="store_true", help="允许 is_only_self=0 不发出提醒")
    args = p.parse_args()

    errors = validate(args.config, args.chapters, args.allow_public)
    if errors:
        for e in errors:
            print(f"[FAIL] {e}", file=sys.stderr)
        sys.exit(1)
    print(f"[PASS] {args.config} 校验通过，可以安全执行 biliup upload。")


if __name__ == "__main__":
    main()
