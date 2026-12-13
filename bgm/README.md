# `bgm/` — 视频背景音乐曲库

本目录用于存放可复用的背景音乐（BGM），供 [`video-bgm-mix`](../.claude/skills/video-bgm-mix/SKILL.md) 混音使用。

> 仓库默认不包含任何音频二进制文件，请自行将合法授权或免版税的纯器乐音频放入本目录（推荐使用纯 ASCII 英文文件名，例如 `ambient_pad.mp3`）。

## 支持格式

`.mp3`、`.wav`、`.flac`、`.m4a`、`.ogg`、`.aac`、`.opus`

## 选曲建议（面向数学 / 物理 / AI 科普视频）

- 优先选择**纯器乐、氛围电子（Ambient）、Lo-fi、极简钢琴/合成器**等无人声歌词的曲目；
- 避免高频鼓点过密、动态反差过于剧烈或含有人声念白/演唱的曲目；
- 混音时无需手动提前调音量，[`mix_bgm.py`](../.claude/skills/video-bgm-mix/scripts/mix_bgm.py) 会自动裁掉首尾静音、做 5 s 等功率交叉淡化循环、男声频段 EQ 避让，并按相对人声响度与 RMS 侧链闪避对齐。

## 查看当前可用曲目

```bash
python3 .claude/skills/video-bgm-mix/scripts/mix_bgm.py --list-bgm
```
