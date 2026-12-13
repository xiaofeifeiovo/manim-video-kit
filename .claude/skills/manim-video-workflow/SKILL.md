---
name: manim-video-workflow
description: >-
  Orchestrate Audio-First ManimCE explainer video production from Markdown notes to
  rendered video, subtitle burn-in, BGM mixing, cover packaging, and optional
  Bilibili/YouTube publishing. Executes ONLY the stages matching the user's request
  rather than forcing the full pipeline. Use whenever creating, revising, assembling,
  or auditing a Manim explainer video.
---

# Manim Audio-First 视频制作工作流

负责统筹从 Markdown 知识笔记到硬核科普成片的 **6 阶段 Audio-First 流水线**（详细命令与原理亦见 [`docs/workflow.md`](../../../docs/workflow.md)）。

## 核心原则：按需执行，不越界推进

**切勿强制跑完整个 6 阶段流程。** 必须先根据用户提示词判定起点与终点，只执行用户实际要求的阶段，并在边界处自然停下：

| 用户需求示例 | 执行范围 | 停止边界 / 不做的事 |
| :--- | :--- | :--- |
| 「润色口播稿 / 拆拍写脚本」 | **阶段 1** | 不调 TTS、不渲染 |
| 「重新配音 / 查公式发音误读」 | **阶段 2** | 复用 MD5 缓存，不重渲视频 |
| 「改第 N 章动画 / 低清预览」 | **阶段 3** | 复用既有 `timing.json`，不自动合片投稿 |
| 「把这篇笔记做成视频」（未提封面或投稿） | **阶段 1 → 4** | 交付验收版 MP4、SRT、`chapters.json` 与抽听结果；**不自动上传 B 站或 YouTube** |
| 「给现有视频换配乐 / 复检母带」 | **阶段 4** | 不改动画，不自动投稿 |
| 「设计标题、封面与投稿文案」 | **阶段 5** | 仅本地产出包装与离线预检，**不执行线上上传** |
| 「上传到 B 站」或「同步到 YouTube」 | **阶段 6（仅指定平台）** | 仅操作用户点名的平台，绝不顺手操作另一平台或私自公开 |

---

## 环境与目录约定

- **激活 Conda 环境**（执行脚本或渲染前前置 `PATH`）：
  ```bash
  REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
  export PATH="${MANIM_CONDA_PREFIX:-$REPO_ROOT/.conda}/bin:$HOME/.local/bin:$PATH"
  ```
- **双目录隔离**：
  - Manim 工程统一建在纯 ASCII 路径 `projects/<ascii_slug>/`（可用 `bash scripts/new_project.sh <slug> "<标题>" "topics/<dir>"` 从 `templates/manim_project/` 初始化），避免中文或空格路径触发 `latex`/`dvisvgm` 异常；
  - 主题文档与交付物留在 `topics/<dir>/`：保留原始 `.md` 文档不修改，另存 `口播文案.md`，成片/字幕/封面/配置统一输出至 `topics/<dir>/output/`。

---

## 6 阶段流水线（按需组合）

### 阶段 1：口播润色、拆拍与分镜

- **原则**：精炼直接、正向推进；**禁止**「不能说明…」「更不能…」「不代表…」「不等于…」「并非…」「并不意味着…」等叠甲式否定套话，严谨范围用正向陈述限定。
- **双层文本分离**：在 `script/narration.py` 中逐章逐拍编写：
  - `sub`（屏幕字幕）：保留标准数学符号（如 `Gₗ(xₗ)`、`√dₖ`），用 `|` 切分短字幕条；
  - `say`（TTS 念法）：与 `sub` 等量的 `|` 切分，用 `{c0}`、`{c1}` 等标记动画锚点；公式改写为无歧义自然中文，**严禁**出现 `字母 x 字母`（会被误读为“乘/叉”）。
- **执行**：运行 `python script/narration.py` 导出 `口播文案.md`（需要完整分镜规划时调用 `manim-composer`）。

### 阶段 2：Audio-First 配音、时间轴锁定与 ASR 质检

- **调用 Skill**：[`qwen-tts-voiceover`](../qwen-tts-voiceover/SKILL.md)（正式成片统一用 `qwen-audio-3.1-tts-plus` / `xunanchuan_v3.1` / 48 kHz 无损 PCM→WAV；不用 `edge-tts` 替代正式配音）。
- **执行**：
  1. `python src/tts_build.py`：静态 Lint → MD5 缓存批量合成 → DashScope `words` 字符级对齐与 10 ms RMS 起音校准 → 每章补齐 30 fps 整帧 → 2-pass linear `loudnorm` 标准化至 **`-16.0 LUFS`（TP ≤ `-1.5 dBTP`）**；
  2. `python src/asr_check.py`：默认调用 `qwen-audio-3.1-asr-flash`（Base64 直传、无提示词）回听，输出逐字 CER 与错/漏/多字定位，排查公式与多音字误读（局部改词可用 `python src/asr_check.py S01_Scene/b1` 单独复检）。
- **门禁**：对齐 100% 命中、ASR 报告 0 未解决误读后，再进入阶段 3。
- **产物**：`build/timing.json`、`audio/full_narration_master.wav`、`audio/full_narration.srt`、`audio/manifest.json`、`build/check/asr_report.md`。

### 阶段 3：锚点驱动的 ManimCE 1080p/30fps 分章渲染

- **调用 Skill**：`manim-3b1b`、`manim`、`manimce-best-practices`（按需查阅设计模式与 API 避坑）。
- **核心规范**：
  - 所有章节继承 `src/base.py` 中的 `Film(Scene)`，从 `build/timing.json` 读取锚点时间，用 `self.at(beat, anchor, ...)` 精确对拍；
  - 画布底部 `y < -2.98`（像素 `y ≥ 945 px`）固定留白供烧录字幕；
  - 通过 `bash src/run.sh <章节号> low|high` 按章隔离 `Tex/` 与 `texts/` 缓存；先低清预览排错，再 1080p30（`crf=12`）高画质渲染。
- **门禁**：日志中确认各章 `SYNC` 帧数与音频完全一致，且无 `DELAY`（超时挤占）与 `LIMIT`（越界或侵入字幕带）告警。

### 阶段 4：合片、色彩修正、烧录字幕、BGM 混音与母带验收

- **调用 Skill**：除非用户明确要求无配乐，混音统一使用 [`video-bgm-mix`](../video-bgm-mix/SKILL.md)（默认 `explainer` 预设，从 `bgm/` 选曲，`-c:v copy` 无损重封装）。
- **核心处理**（`python src/assemble.py`）：
  1. 逐章校验帧数并拼接；
  2. FFmpeg 将 Manim 未标注的 BT.601 矩阵转为 **BT.709** 并写入色彩标签，防止偏色；
  3. 生成 ASS 硬字幕并做字符级字体路由（主字体 `Noto Sans CJK SC`，数学下标/希腊字母路由 `Noto Sans`，`−`/`√` 路由 `DejaVu Sans`），逐帧扫描确认字幕区与上方图形 0 重叠；
  4. 导出外挂 `.srt`、`chapters.json`，合入无损人声母带并执行 BGM 侧链混音（若用户要求无配乐，仅跑 `python src/assemble.py film checks verify`）。
- **门禁**（`python packaging/check_master.py` 与 `python packaging/check_audio.py`）：
  - 综合响度 **`-16.0 ± 0.5 LUFS`**，真峰值 **`≤ -1.5 dBTP`**；
  - 音画时长差 **`|A-V| ≤ 50 ms`**，全帧解码无坏帧，每条字幕中点墨迹有效；
  - 若含 BGM：闪避后 `bgm_rel_voice_db` 落在 `-18 ～ -24 dB`（参考 `-22.6 dB`），并导出抽听文件复核。

### 阶段 5：标题、封面与投稿资料包装（仅当用户要求时执行）

- **调用 Skill**：`youtube`（`seo.md`、`thumbnail.md`、`thumbnail-ctr-guide.md`）。
- **要求**：
  - 标题与封面严格**信息分工**、文字不重复；
  - 封面为 **1920×1080 PNG（< 2 MB）**，优先用 `packaging/cover.py`（SVG + `rsvg-convert`）或 `manim -s` 渲染，右下角避开时长角标，并检查 `preview168.png`（`168×94` 移动端小图可读性）；
  - 按需参考 `packaging/upload.yaml.example` / `youtube-upload.yaml.example` 准备对应平台配置并跑离线预检。

### 阶段 6：双平台安全投稿（仅在用户明确指定平台时执行）

- **B 站**：调用 [`bilibili-publish`](../bilibili-publish/SKILL.md)——先跑离线 `validate_upload.py`（显式 `tid`、`submit: App`、`desc ≤ 245` 字纯文本），首次上传默认 `is_only_self: 1`（仅自己可见），上传后立即 `biliup show <BV>` 回查无截断，**经用户明确指令后再公开**。
- **YouTube**：调用 [`youtube-publish`](../youtube-publish/SKILL.md)——先跑离线 `validate_upload.py`，再经 **vidIQ MCP** 导入视频与封面、创建远端草稿并展示完整参数，**获用户明确确认后再提交**（首投推荐 `private`）并回查线上结果。
