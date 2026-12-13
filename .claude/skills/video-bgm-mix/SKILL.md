---
name: video-bgm-mix
description: >-
  Add background music (BGM) from the workspace music library (bgm/) to a narrated
  video with seamless crossfade looping, vocal-clearance EQ, exact relative loudness
  alignment, gentle RMS sidechain ducking, lossless video remuxing, and loudness/audition
  verification. Use whenever finalizing or post-processing a narrated explainer video.
---

# Video BGM Mix Skill

为有人声旁白的科普/讲解视频配上来自工作区曲库（`bgm/`）的背景音乐，在保证人声主干绝对清晰、不改变 `-16.0 LUFS` 母带标准的前提下，提升成片氛围与观感。

## 适用时机

- Manim / Remotion 科普视频完成画面渲染与人声合片后，为成片统一配乐；
- 用户要求给现有视频添加、更换或微调背景音乐音量。

## 核心混音标准

除非用户另有指定，统一使用默认的 `explainer` 预设并省略 `--bgm-db`。复用旧工程时，移除旧脚本显式传入的音量覆盖参数。

| 参数 | 科普讲解默认（`explainer`） | 说明 |
| :--- | :--- | :--- |
| **人声基准** | `-16.0 LUFS`（TP ≤ `-1.5 dBTP`） | 与 B 站响度标准一致，混音时不破坏人声动态 |
| **BGM 基准响度** | 相对人声 **`-19 dB`**（约 `-35 LUFS`） | 停顿与片尾自然托底，不按原曲百分比盲调 |
| **侧链闪避（RMS）** | `threshold=0.05` / `ratio=1.65` / `attack=60ms` / `release=800ms` | 实测闪避后配乐通常约 `-38.6 LUFS`（比人声低约 `22.6 dB`），实际值随曲目和口播停顿略有变化 |
| **男声频段避让（EQ）** | `HPF 65 Hz` + `200 Hz (-2.0 dB)` + `2.2 kHz (-2.5 dB)` | 去除超低频浑浊，同时让出人声胸腔与清晰度核心频段 |
| **循环与首尾过渡** | 自动裁掉首尾静音 + `5.0 s` 等功率 `qsin` 交叉淡化 | 片头 `1.2 s` 淡入、片尾 `4.0 s` 淡出，杜绝循环断层 |
| **封装方式** | `-c:v copy` 无损复制视频流 + `48 kHz` 立体声 `192k AAC` | 几秒完成，画质零损失 |

另提供两档快捷预设：
- `--preset subtle`：更克制（基准 `-20 dB`，说话时约 `-23.5 dB`），适合极高密度公式推导；
- `--preset vlog`：氛围感更强（基准 `-13 dB`，说话时约 `-17 dB`），适合轻科普或叙事段落。

## 执行步骤

### 1. 环境准备

执行脚本前使用项目固定 Conda 环境（含 `ffmpeg` / `ffprobe` / Python 3）：

```bash
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
export PATH="${MANIM_CONDA_PREFIX:-$REPO_ROOT/.conda}/bin:$HOME/.local/bin:$PATH"
SCRIPT="$REPO_ROOT/.claude/skills/video-bgm-mix/scripts/mix_bgm.py"
```

### 2. 查看曲库并选曲

```bash
python3 "$SCRIPT" --list-bgm
```

- 默认不传 `--bgm` 时，脚本会从仓库根目录的 `bgm/`（或环境变量 `MANIM_VIDEO_BGM_DIR` 指定目录）中**随机任选一首**可用音频，并在控制台打印所选曲目名；
- 如需指定某首曲子，传 `--bgm ./bgm/<track>.mp3`；如需复现随机选择，可加 `--seed <整数>`。

### 3. 运行配乐混音

**场景 A（推荐）：在 Manim 合片流程中使用无损人声 WAV**（避免人声二次 AAC 编解码）

```bash
python3 "$SCRIPT" \
  --video "/path/to/output/<topic>.mp4" \
  --voice "/path/to/build/assemble/audio_norm.wav" \
  --out "/path/to/output/<topic>_bgm.mp4" \
  --check-dir "/path/to/build/assemble/bgm_checks"
```

**场景 B：直接给已有成片配乐并导出试听版**（自动提取片内音轨，默认输出 `<原名>_bgm.mp4`）

```bash
python3 "$SCRIPT" \
  --video "/path/to/output/<topic>.mp4" \
  --check-dir "/tmp/bgm_checks"
```

**场景 C：直接作为最终正式成片输出（原位原子替换）**

> 仅在新建视频的标准出片流程中，或用户确认试听满意后使用 `--in-place`；若原片已验收且用户只是想先看效果，先输出 `*_bgm.mp4` 保留原片。

```bash
python3 "$SCRIPT" \
  --video "/path/to/output/<topic>.mp4" \
  --voice "/path/to/build/assemble/audio_norm.wav" \
  --in-place
```

### 4. 常用微调参数

- **调整整体 BGM 大小**：直接覆写 `--bgm-db`（例如再大 2 dB 设 `--bgm-db -17`，再小 2 dB 设 `--bgm-db -21`）；
- **原视频人声尚未标准化到 `-16 LUFS`**：追加 `--norm-voice`；
- **手动指定循环裁剪点**（若某首曲子尾段很轻但不希望自动裁切）：设 `--trim-start 0 --trim-end 166` 或 `none`；
- **关闭闪避或 EQ**：追加 `--no-duck` 或 `--no-eq`。

### 5. 验收检查（必须执行）

运行完毕后必须确认两项检查：

1. **客观指标**（脚本自动打印，也可用 `--report-json` 落盘）：
   - 成片响度 `I` 落在 **`-16.0 ± 0.5 LUFS`**；
   - 真峰值 `True Peak` **`≤ -1.5 dBTP`**；
   - 音画时长差 **`|A-V| ≤ 50 ms`**；
   - 检查报告中的 `bgm_rel_voice_db`，以 **`-22.6 dB`** 为参考，科普类验收范围为比人声低 `18 ～ 24 dB`。该值已包含闪避效果，勿将它直接填入 `--bgm-db`。
2. **听感抽检**：
   - 使用 `--check-dir` 导出的 `01_intro.mp3`（片头淡入）、`02_main.mp3`（正片人声与主段伴奏）、`03_xfade.mp3`（循环接缝，若有循环）、`04_outro.mp3`（片尾淡出）进行抽听确认（如 Agent 环境支持读取音频文件，可直接读取抽听）；
   - 确认无循环跳音、无句间明显“抽吸感”、人声在所有段落都清晰不浑浊。
