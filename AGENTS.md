# AGENTS.md — `manim-video-kit` 项目协作规范

本工作区用于将数学、数学物理与机器学习/深度学习 Markdown 文档制作成科普动画视频及配套投稿素材。所有 Agent 请遵守以下全局约定，具体执行步骤按任务路由到对应 Skill。

---

## 1. 环境与目录约定

- **默认引擎**：优先使用 **ManimCE（0.22.x）** 制作 3Blue1Brown 风格的 1080p / 30fps 科普动画。
- **固定 Conda 环境**：默认位于仓库根目录 `.conda/`（或环境变量 `MANIM_CONDA_PREFIX` 指定目录；执行脚本前请前置 PATH，**严禁移动或破坏**已创建的 `.conda/`）：
  ```bash
  REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
  export PATH="${MANIM_CONDA_PREFIX:-$REPO_ROOT/.conda}/bin:$HOME/.local/bin:$PATH"
  ```
- **双目录隔离**：
  - Manim 构建工程统一放在纯 ASCII 路径 `projects/<ascii_slug>/`（可用 `bash scripts/new_project.sh` 从 `templates/manim_project/` 创建），避免中文或空格路径触发 `latex`/`dvisvgm` 异常；
  - 主题文档与交付物放 `topics/<topic_dir>/`：保留原始 `.md` 文档不被改动，润色口播另存 `口播文案.md`，最终成片/字幕/封面/投稿配置输出到 `output/`。
- **BGM 曲库**：统一存放于 [`bgm/`](./bgm/)。

---

## 2. Skill 路由（按需调用，不越界执行）

- **端到端或跨阶段制作**：使用 [`manim-video-workflow`](./.claude/skills/manim-video-workflow/SKILL.md)——**严格按用户提示词执行对应阶段，不强制跑完全流程**（例如用户只要求生成视频、未提投稿时，交付验收版成片即止；完整参考亦见 [`docs/workflow.md`](./docs/workflow.md)）。
- **单环节专用 Skills**（内置 5 个核心 Skill 均在 `.agents/skills/` 建有软链）：
  - **动画策划与实现**：`.claude/skills/` 下的 `manim-composer`、`manim-3b1b`、`manim`、`manimce-best-practices`（按需通过 `bash scripts/install_skills.sh` 安装）
  - **TTS 配音与双 ASR 回听**：[`qwen-tts-voiceover`](./.claude/skills/qwen-tts-voiceover/SKILL.md)
  - **背景音乐混音**：[`video-bgm-mix`](./.claude/skills/video-bgm-mix/SKILL.md)
  - **标题与封面包装**：`.claude/skills/youtube`（`seo.md`、`thumbnail.md`、`thumbnail-ctr-guide.md`）
  - **B 站投稿**：[`bilibili-publish`](./.claude/skills/bilibili-publish/SKILL.md)
  - **YouTube 投稿**：[`youtube-publish`](./.claude/skills/youtube-publish/SKILL.md)

---

## 3. 全局硬性规则与安全红线

- **口播文案风格**：精炼直接、正向推进；**禁止**「不能说明…」「更不能…」「不代表…」「不等于…」「并非…」「并不意味着…」等叠甲式否定套话，严谨范围用准确正向陈述限定。
- **正式配音与配乐默认项**：
  - 正式成片配音统一使用 `qwen-tts-voiceover`（`qwen-audio-3.1-tts-plus` / `xunanchuan_v3.1`），不用 `edge-tts` 生成正式配音；
  - 除非用户明确要求无配乐，成片统一从 `bgm/` 选曲并按 `video-bgm-mix` 的 `explainer` 预设混音。
- **凭证安全**：DashScope API Key（`~/.config/dashscope/api_key`）、B 站 Cookie（`~/.config/biliup/cookies.json`）与 vidIQ OAuth 均须隔离在仓库外，**严禁**写入仓库文件、硬编码进脚本或在日志/对话中明文输出。
- **发布门禁**：只操作用户明确指定的平台；首次投稿前须完成离线预检，B 站默认 `is_only_self: 1`、YouTube 首投推荐 `private` 且须展示草稿获确认；**未经用户明确指令不得直接公开发布**。
