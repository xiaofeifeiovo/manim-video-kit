---
name: qwen-tts-voiceover
description: >-
  Generate broadcast-grade Chinese/bilingual voiceover audio and native word-level
  timestamps using Alibaba Cloud DashScope qwen-audio-3.1-tts-plus (default calm male
  voice xunanchuan_v3.1), with lossless 48 kHz PCM-to-WAV packaging, MD5 beat caching,
  silence trimming, -16 LUFS loudnorm, and Qwen ASR pronunciation auditing. Use whenever
  generating, replacing, or auditing TTS narration for explainer videos.
---

# Qwen TTS Voiceover Skill

基于阿里云百炼（DashScope）**`qwen-audio-3.1-tts-plus`** 旗舰语音合成模型，为科普动画视频提供播音级中文/中英混读配音、原生字级时间戳（驱动 Audio-First 动画与字幕精确对拍），以及基于 `qwen-audio-3.1-asr-flash` 的 ASR 回听发音质检。

## 适用时机

- 为 Manim / Remotion 科普视频生成正式口播配音与字级时间戳；
- 将已有视频从 `edge-tts` 或其他配音切换为 `qwen-audio-3.1-tts-plus`；
- 核查公式与中英术语口播是否出现误读（如 `G l x l` 被读成「G l 乘 l」）。

## 标准配置与音色

| 参数 | 默认值 | 说明 |
| :--- | :--- | :--- |
| **`model`** | `qwen-audio-3.1-tts-plus` | 阿里云百炼旗舰内容创作档 TTS，中英术语与韵律表现稳定 |
| **`voice`** | **`xunanchuan_v3.1`**（许南川） | 官方旗舰沉稳磁性男声（用户未另指定时一律使用此音色） |
| **`rate`** | `1.08` | 略快于原速，沉稳不拖沓（可按题材在 `1.0`–`1.2` 间微调） |
| **`sample_rate`** | `48000` | 48 kHz 16-bit 单声道无损 PCM，本地通过 `wave` 封装标准 WAV |
| **时间戳** | `word_timestamp_enabled=True` | 经 WebSocket 流式接口原生返回逐字/词起止时间 |
| **`instruction`** | `沉稳清晰的科技与数学科普男声讲解，语速平稳略明快，吐字清楚，逻辑转折与关键术语处自然停顿并轻度重读` | 自然语言风格指令，可按章节覆盖 |
| **母带目标** | `-16.0 LUFS`（TP ≤ `-1.5 dBTP`） | 合片时经 `ffmpeg loudnorm` 标准化，适配 B 站响度标准 |

全部 4 款系统音色：`xunanchuan_v3.1`（许南川，男，**默认**）、`longanhuan_v3.1`（龙安欢，女）、`longanlingxin_v3.1`（龙安玲心，女）、`longanfengyue_v3.1`（龙安风悦，女）。可使用下方 `test` 命令生成本地试听音频。

## 环境与凭证安全

- **Python 环境**：仓库 Conda 环境 `.conda/bin/python`（或环境变量 `MANIM_CONDA_PREFIX`，需已安装 `dashscope >= 2.1.5`、`numpy`、`pydub`）。
- **API Key 读取顺序**：`--api-key` → 环境变量 `DASHSCOPE_API_KEY` → 本机权限 `600` 文件 `~/.config/dashscope/api_key`。
- **严禁**将 API Key 写入代码、配置文件、终端日志或对话输出中。

```bash
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
export PATH="${MANIM_CONDA_PREFIX:-$REPO_ROOT/.conda}/bin:$HOME/.local/bin:$PATH"
TTS_SCRIPT="$REPO_ROOT/.claude/skills/qwen-tts-voiceover/scripts/qwen_tts.py"
ASR_SCRIPT="$REPO_ROOT/.claude/skills/qwen-tts-voiceover/scripts/asr_audit.py"
```

## 执行方式

### 1. 快速试听测试（`test`）

```bash
python3 "$TTS_SCRIPT" test --trim --loudnorm -o /tmp/voice_test.wav
```

### 2. 单段文本合成 + 字级时间戳（`synth`）

```bash
python3 "$TTS_SCRIPT" synth \
  --text "把残差块拆开就会发现，真正改变的其实是跨层直连的那条跳跃路径。" \
  --trim --loudnorm \
  -o ./clip.wav \
  --timestamps ./clip.json
```

支持 `--text-file <path>`；输出格式由 `-o` 后缀决定（`.wav` / `.mp3` / `.m4a`）。

### 3. 批量分拍合成（`batch`，带 MD5 缓存与整轨/SRT 导出）

输入 JSON 为 `[{"id": "b01", "text": "念法", "sub": "字幕", "gap": 0.35}, ...]`（也接受 `{"beats": [...]}`）：

```bash
python3 "$TTS_SCRIPT" batch \
  --manifest ./beats_manifest.json \
  --out-dir ./audio_out \
  --workers 3 --trim --loudnorm \
  --merge-audio ./audio_out/full_narration.wav \
  --merge-srt ./audio_out/full_narration.srt
```

### 4. 在 Manim 工程 `tts_build.py` 中直接 `import`（推荐）

```python
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]  # 按实际工程深度调整
sys.path.insert(0, str(REPO_ROOT / ".claude/skills/qwen-tts-voiceover/scripts"))
from qwen_tts import (
    DEFAULT_INSTRUCTION,
    DEFAULT_MODEL,
    DEFAULT_RATE,
    DEFAULT_VOICE,
    cache_key,
    synthesize_beat,
)

key = cache_key(clean_text, DEFAULT_MODEL, DEFAULT_VOICE, DEFAULT_RATE, 48000, DEFAULT_INSTRUCTION, trim=False)
wav_path = BEATS / f"{ch_key}_{beat_id}_{key}.wav"
wjson_path = wav_path.with_suffix(".json")

synthesize_beat(
    clean_text,
    wav_path,
    wjson_path,
    model=DEFAULT_MODEL,
    voice=DEFAULT_VOICE,
    rate=DEFAULT_RATE,
    sample_rate=48000,
    instruction=DEFAULT_INSTRUCTION,
    trim=False,  # 下游若自行做静音裁剪与 cut 偏移传 False；否则传 True
)
```

## 强制避坑与质量验收

动手写念法文本与对拍代码前，务必查阅 [`references/pronunciation-guide.md`](./references/pronunciation-guide.md)，并执行以下 4 项硬性检查：

1. **字幕与念法分离，杜绝「字母 x 字母」误读**：
   - 屏幕字幕保留标准数学符号（如 `Gₗ(xₗ)`、`Fₗ(xₗ)`、`αxₗ`）；
   - 送入 TTS 的 `say`/`text` 层**严禁出现 `G l x l`、`F l x l` 这类 `字母 x 字母` 组合**——模型会在声学阶段把中间的 `x` 读成「乘」或「叉」（且 `normalized_text` 查不出来）。必须写成 `G l 作用于 x l`、`F l 作用于 x l`、`阿尔法倍的 x l` 等明确中文函数读法。
2. **禁止直接保存流式 `format="wav"`**：
   - DashScope WebSocket 流式 `wav` 头部会写入约 2 GB 的占位长度，导致标准 WAV 解析异常；本技能脚本已统一请求无损 `format="pcm"` 并通过 `wave` 写标准 RIFF 头，切勿绕过。
3. **字级时间戳健壮对齐 + 能量起音校准**：
   - DashScope 返回的 `words` token 会黏连标点（`"，叫"`）、吞连字符（`"Post-LN"`）或拆英文词；在 `tts_build.py` 中应把 `clean` 与 `words` 均做 NFKC 去空白去标点归一化后单调对齐（确保 100% 字符命中），并对带前导停顿的锚点用 10 ms RMS 能量阈值向前校准到实际发声起点。
4. **ASR 发音回听质检（含公式视频必跑）**：
   - 使用 `scripts/asr_audit.py` 默认调用 **`qwen-audio-3.1-asr-flash`**（本地 WAV 转为 16 kHz 单声道后 Base64 直传，携带 `format="wav"`、`sample_rate=16000` 及 `asr_options={"enable_itn": False}` 且不传上下文提示以防 LLM 脑补纠错；数字/符号书写差异由本地归一化消除）：除拦截多余的「乘 / 乘以 / × / 叉」外，还输出逐字 Levenshtein **CER（错/漏/多字定位 + 上下文片段）**；如需多模型交叉核验可自行传 `--models`：
   ```bash
   # 检查 batch 产出的 beats_timing.json（或 Manim 的 build/timing.json）
   python3 "$ASR_SCRIPT" --timing ./audio_out/beats_timing.json --out ./asr_audit.json

   # 直接抽检单个 WAV 并对比预期文本（可调 --cer-threshold）
   python3 "$ASR_SCRIPT" --wav ./beat1.wav --say "把残差块拆开就会发现"
   ```
5. **整轨响度与并发控制**：
   - 批量并发保持 `--workers 3`（不超过 4），充分利用 MD5 缓存避免重复计费；
   - 最终成片整轨人声经 `ffmpeg loudnorm` 压至 **`-16.0 ± 0.5 LUFS`**、真峰值 **`≤ -1.5 dBTP`**。
