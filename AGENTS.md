# AGENTS.md — `manim-video-kit` 项目协作规范

本工作区用于将数学、数学物理与机器学习/深度学习 Markdown 文档制作成可直接投稿至 B 站或 YouTube 的硬核科普动画视频及配套投稿素材。所有在本仓库中工作的 Agent 请遵守以下约定。

> 完整的 6 阶段 Audio-First 视频制作流程与验收标准见 [`docs/workflow.md`](./docs/workflow.md)，制作视频时可先阅读参考；新建工程可使用 `bash scripts/new_project.sh`（基于 [`templates/manim_project/`](./templates/manim_project/)）。

---

## 1. 视频制作技术栈（优先 Manim 生态）

- **默认引擎**：优先使用 **ManimCE（0.22.x）** 制作 3Blue1Brown 风格的 1080p / 30fps 科普动画。
- **固定 Conda 环境**：默认位于仓库根目录 `.conda/`（或环境变量 `MANIM_CONDA_PREFIX` 指定目录，内含 ManimCE 0.22、`dashscope`、`pydub`、`sox`、`Pillow`、`rsvg-convert`、`ffmpeg`、`PyAV` 等）。
  - 执行渲染或脚本前请前置 PATH：
    ```bash
    REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
    export PATH="${MANIM_CONDA_PREFIX:-$REPO_ROOT/.conda}/bin:$HOME/.local/bin:$PATH"
    ```
  - **严禁移动或破坏**已创建的 `.conda/` 目录（内部脚本 shebang 绑定了绝对路径）。
- **LaTeX 路径注意**：Manim 构建工程目录统一放在纯 ASCII 路径下（`projects/<ascii_slug>/`，可用 `bash scripts/new_project.sh` 生成），避免中文或空格路径触发 `latex`/`dvisvgm` 异常；最终成片、字幕、封面和投稿配置文件导出到对应主题目录的 `output/`。
- **相关 Skills**：制作动画前查阅 `.claude/skills/` 下的 `manim`、`manim-3b1b`、`manim-composer`、`manimce-best-practices`（按需通过 `bash scripts/install_skills.sh` 安装）；TTS 配音统一使用 `qwen-tts-voiceover`，成片配乐使用 `video-bgm-mix`，B 站投稿使用 `bilibili-publish`，YouTube 投稿使用 `youtube-publish`。

---

## 2. 标准 TTS 配音规范（必须使用 `qwen-tts-voiceover` Skill）

本项目成片配音**默认统一使用本地 Skill [`qwen-tts-voiceover`](./.claude/skills/qwen-tts-voiceover/SKILL.md)**（底层调用阿里云百炼 `qwen-audio-3.1-tts-plus`），**不要使用 `edge-tts` 生成正式成片配音**（`edge-tts` 仅可在离线或无 API Key 调试时作为临时占位）。

- **脚本与参考**：[`scripts/qwen_tts.py`](./.claude/skills/qwen-tts-voiceover/scripts/qwen_tts.py) / [`scripts/asr_audit.py`](./.claude/skills/qwen-tts-voiceover/scripts/asr_audit.py) / [`references/pronunciation-guide.md`](./.claude/skills/qwen-tts-voiceover/references/pronunciation-guide.md)（同时在 `.agents/skills/qwen-tts-voiceover` 建有软链）。
- **项目默认配音参数**：
  - `model`：`qwen-audio-3.1-tts-plus`
  - `voice`：`xunanchuan_v3.1`（许南川，旗舰沉稳磁性男声；用户未另行指定时一律用此音色）
  - `rate`：`1.08`（可按视频节奏在 `1.0`–`1.2` 之间微调）
  - `sample_rate`：`48000`（经 WebSocket 请求无损 `pcm` 后由 `wave` 封装标准 WAV）
  - `word_timestamp_enabled`：`True`（原生输出字/词级时间戳，直接驱动 Audio-First 动画锚点与字幕切分）
  - `instruction`：`沉稳清晰的科技与数学科普男声讲解，语速平稳略明快，吐字清楚，逻辑转折与关键术语处自然停顿并轻度重读`
- **API 凭证安全**：
  - 脚本自动读取环境变量 `DASHSCOPE_API_KEY` 或本机文件 `~/.config/dashscope/api_key`（权限 `600`）。
  - **严禁**将 API Key 写入仓库文件、硬编码进脚本、或在终端日志/对话中明文输出。
- **念法、质检与母带要求**：
  - 严格分离**屏幕字幕（`sub`）**（标准数学符号）与**口播念法（`say`）**（自然中文读法），按 `references/pronunciation-guide.md` 规避「字母 x 字母」被误读成「乘/叉」等声学陷阱；含公式的视频须使用 `scripts/asr_audit.py` 做双 ASR 回听校验。
  - 批量分拍使用 MD5 缓存，避免修改局部时重复计费；合片时整轨人声统一标准化至 `-16.0 LUFS`（真峰值 ≤ `-1.5 dBTP`）。

---

## 3. 视频背景音乐（BGM）配乐规范

制作科普视频时（除非用户明确要求无配乐），在完成画面与人声合片后，统一从音乐文件夹 [`bgm/`](./bgm/) 中**任选一首背景音乐**（或按用户指定的曲目），使用本地 Skill [`video-bgm-mix`](./.claude/skills/video-bgm-mix/SKILL.md) 为成片配乐。

- **配乐脚本**：[`scripts/mix_bgm.py`](./.claude/skills/video-bgm-mix/scripts/mix_bgm.py)（同时在 `.agents/skills/video-bgm-mix` 建有软链）。
- **默认混音与验收标准**：
  - 优先传入无损标准化人声 WAV（`--voice`），通过 `-c:v copy` 无损直拷视频流重封装；
  - 除非用户另有指定，使用 `explainer` 预设，BGM 基准比人声低 **19 dB**，保留慢释放 RMS 侧链闪避（闪避后实测约比人声低 `18–24 dB`，以 `-22.6 dB` 为参考）。默认无需传 `--bgm-db`。
  - 自动裁去首尾静音并做 `5.0 s` 等功率交叉淡化循环、男声频段 EQ 避让（`HPF 65 Hz` + `200 Hz` / `2.2 kHz` 轻度衰减）。
  - 配乐完成后须校验成片仍满足 `-16.0 ± 0.5 LUFS`、真峰值 ≤ `-1.5 dBTP`、音画同步差 `|A-V| ≤ 50 ms`，并通过 `--check-dir` 抽检片头、正片、循环接缝与片尾淡出听感。

---

## 4. 口播文案风格要求

- **精炼直接、正向推进**：每节自然引出下一节的问题，删去无意义的寒暄、自我重复和与主线无关的旁枝类比。
- **禁止“叠甲式”否定套话**：不要写以「不能说明……」「更不能……」「不代表……」「不等于……」「并非……」「并不意味着……」开头或为主干的免责声明句子；需要保持严谨时，用准确的正向陈述自然限定范围即可。
- **不覆盖原始笔记**：润色后的口播稿另存为该主题文件夹下的 `口播文案.md`，保留原始 `.md` 文档不被改动。

---

## 5. 包装（标题 / 封面）与 B 站投稿规范

- **标题与封面**：在视频成片验收后，依据 `.claude/skills/youtube`（`seo.md`、`thumbnail.md`、`thumbnail-ctr-guide.md`）联合设计：
  - 标题与封面必须严格遵循**信息分工原则**，文字不重复；
  - 封面按 1920×1080（PNG < 2 MB）制作，与成片保持统一配色体系，并做 `168×94` 移动端小图可读性检查；
  - 封面右下角留出干净安全区，避开平台时长角标。
- **B 站投稿元信息与上传（必须使用 `bilibili-publish` Skill）**：
  - **Skill 与预检脚本**：[`.claude/skills/bilibili-publish/SKILL.md`](./.claude/skills/bilibili-publish/SKILL.md) / [`scripts/validate_upload.py`](./.claude/skills/bilibili-publish/scripts/validate_upload.py)。
  - 填写分区（`tid`）、标签（`tag`）、稿件类型（`copyright`）、来源（`source`）与简介（`desc`）时，严格遵守成片优先、文档溯源、纯文本清洗与 **`biliup` 简介 ≤ 250 字**限制（`upload.yaml` 须写 `submit: App`），上传前必须先跑 `scripts/validate_upload.py` 预检。
  - 使用 `biliup` 上传时，始终显式传入 `-u ~/.config/biliup/cookies.json` 与 `--tid`，且首次上传默认加 `--is-only-self 1`（仅自己可见），上传后立即执行 `biliup show <BV>` 回查确认无截断、无误后再经用户明确指令公开；未经用户明确指令不得直接公开投稿。

---

## 6. YouTube 投稿规范

- 涉及 YouTube 投稿资料、上传、定时、回查或改稿时使用 [`youtube-publish`](./.claude/skills/youtube-publish/SKILL.md)。单独请求标题和封面设计时仍使用 `youtube`。
- 在主题的 `output/youtube-upload.yaml` 准备配置，先运行[离线预检](./.claude/skills/youtube-publish/scripts/validate_upload.py)。保留 B 站文件，只操作用户要求的平台。
- 通过 **vidIQ MCP** 核对频道和可见性。首次推荐私享（`private`），定时会自动公开。展示实际草稿并获用户确认后再提交，按任务和视频 ID 回查，避免重复投稿。
