# manim-video-kit

一套面向**数学、数学物理与深度学习硬核科普**的 **Audio-First（音频驱动）ManimCE 视频制作与双平台投稿流水线**。

核心理念：以 Markdown 笔记为起点，**先合成播音级配音并提取字级时间戳 → Qwen ASR 回听排错 → 按词级锚点精准驱动 ManimCE 1080p/30fps 动画 → 自动完成色彩修正、硬字幕字体路由烧录与侧链 BGM 混音 → 离线预检并安全投稿至 B 站与 YouTube**。

---

## 核心特性

- **Audio-First 帧级对拍**：基于阿里云百炼 `qwen-audio-3.1-tts-plus` 获取 48 kHz 无损人声与原生字级时间戳，叠加 10 ms RMS 能量起音校准，输出锁定的 `timing.json`，Manim 场景通过 `self.at(beat, anchor, ...)` 精准对拍，并做全片精确帧数断言（`SYNC` / `DELAY` / `LIMIT`）。
- **字幕层与念法层分离 + Qwen ASR 质检**：屏幕字幕保留标准数学符号（`Gₗ(xₗ)`、`√dₖ`），TTS 念法写自然中文，规避「字母 `x` 字母」被误读成“乘/叉”等声学陷阱；使用 `qwen-audio-3.1-asr-flash`（Base64 直传、无提示词）回听复核，输出逐字 CER 与错/漏/多字定位。
- **广播级成片后处理**：
  - 自动修正 Manim/PyAV 未标注的 BT.601 → **BT.709** 色彩矩阵，杜绝色偏；
  - ASS 烧录字幕内置字符级字体路由（`Noto Sans CJK SC` + `Noto Sans` + `DejaVu Sans`），解决数学下标、`√`、`−` 缺字或全角变形，并逐帧校验字幕区与上方图形无重叠；
  - `video-bgm-mix` 自动裁静音、5 s `qsin` 交叉淡化循环、男声频段 EQ 避让、`explainer` 预设（基准 `-19 dB`，RMS 慢释放侧链闪避后参考 `-22.6 dB`），`-c:v copy` 无损重封装，全片验收满足 `-16.0 ± 0.5 LUFS`、真峰值 `≤ -1.5 dBTP`、`|A-V| ≤ 50 ms`。
- **双平台安全投稿闭环（含 AI Agent Skills）**：
  - **B 站**（`bilibili-publish` + `biliup-cli`）：离线预检（防默认 `tid=171`、防 250 字简介截断、纯文本清洗、章节时间轴对齐），默认首次 `is_only_self: 1` 仅自己可见，线上 `biliup show` 回查后经人工确认再公开；
  - **YouTube**（`youtube-publish` + **vidIQ MCP**）：离线预检并生成草稿参数，通过 vidIQ MCP 上传视频与封面、创建远端草稿、确认后再提交/定时并回查。

---

## 仓库结构

```text
manim-video-kit/
├── AGENTS.md                         # AI Agent 协作总规范（Claude Code / Codex / Antigravity 通用）
├── environment.yml                   # Conda / Micromamba 环境定义（Python 3.12 + ManimCE 0.22 + FFmpeg + SoX + librsvg）
├── requirements.txt                  # Python 依赖（dashscope、pydub、PyYAML、Pillow、srt 等）
├── skills-lock.json                  # 第三方上游 Skill 版本锁（Manim / YouTube 包装 / 可选 Remotion）
├── bgm/                              # 背景音乐曲库目录（请自行放入免版税纯器乐音频）
├── docs/
│   ├── workflow.md                   # 6 阶段端到端制作流程详解
│   ├── dependencies.md               # 系统依赖、TeX Live、字体、凭证配置指南
│   └── mcp-setup.md                  # vidIQ MCP（YouTube）与可选 MCP 接入指南
├── scripts/
│   ├── setup_env.sh                  # 一键创建本地 .conda 环境（可选安装 biliup-cli）
│   ├── install_skills.sh             # 按 skills-lock.json 拉取第三方 Skill 并维护 .agents/skills 软链
│   ├── new_project.sh                # 从模板脚手架新建纯 ASCII 路径的 Manim 工程
│   └── doctor.sh                     # 一键体检（Python/Manim/FFmpeg/TeX/rsvg/字体/凭证/Skill）
├── .claude/skills/                   # 5 个内置自研核心 Skill（软链至 .agents/skills/）
│   ├── manim-video-workflow/         # 按需编排 6 阶段工作流（只执行用户要求的阶段）
│   ├── qwen-tts-voiceover/           # 百炼 TTS + 字级时间戳 + Qwen ASR 回听
│   ├── video-bgm-mix/                # 侧链 BGM 混音与抽听验证
│   ├── bilibili-publish/             # B 站元信息规范、离线预检与 biliup 投稿
│   └── youtube-publish/              # YouTube 离线预检与 vidIQ MCP 发布
├── projects/                         # 实际视频构建工程目录（纯 ASCII 路径，防 LaTeX 中文路径故障）
└── templates/manim_project/          # 可复用 Audio-First ManimCE 工程模板（含完整 demo 与验收脚本）
```

---

## 快速开始

### 1. 创建运行环境

需要提前安装 `micromamba`（或 `mamba`/`conda`）以及系统级 **TeX Live（含 `xelatex`、`dvisvgm`）** 与 **Noto Sans CJK SC** 字体（详见 [docs/dependencies.md](./docs/dependencies.md)）。

```bash
git clone https://github.com/xiaofeifeiovo/manim-video-kit.git
cd manim-video-kit

# 创建本地 .conda 环境（若需要 B 站投稿，追加 --with-biliup）
bash scripts/setup_env.sh --with-biliup

# 激活环境（建议写入本次会话）
export PATH="$PWD/.conda/bin:$HOME/.local/bin:$PATH"

# 拉取第三方 Manim & 标题/封面包装 Skill（如还需 Remotion 生态可改用 --profile all）
bash scripts/install_skills.sh --profile manim

# 运行环境体检
bash scripts/doctor.sh
```

### 2. 配置凭证与曲库（均保存在仓库之外）

- **阿里云百炼 DashScope API Key**（用于 Qwen TTS 与 ASR）：
  ```bash
  mkdir -p ~/.config/dashscope && chmod 700 ~/.config/dashscope
  # 将 API Key 写入 ~/.config/dashscope/api_key 并锁定权限 600，或导出环境变量 DASHSCOPE_API_KEY
  ```
- **背景音乐**：将 1 首或多首免版税纯器乐音频放入 [`bgm/`](./bgm/README.md)。
- **B 站投稿登录**（可选）：`biliup -u ~/.config/biliup/cookies.json login`。
- **YouTube 投稿 MCP**（可选）：在 Agent 客户端接入 `vidiq` MCP，详见 [docs/mcp-setup.md](./docs/mcp-setup.md)。

### 3. 创建并运行你的第一个视频工程

```bash
# 1. 新建纯 ASCII 工程目录（如 projects/my_first_video/）
bash scripts/new_project.sh my_first_video "我的第一个科普视频" "topics/my_first_video"

# 2. 编辑口播脚本并生成配音、时间轴与 ASR 报告
cd projects/my_first_video
python script/narration.py
python src/tts_build.py
python src/asr_check.py

# 3. 预览与渲染各章 ManimCE 动画
bash src/run.sh 0 low
bash src/run.sh 0 high && bash src/run.sh 1 high
grep -E 'SYNC|LIMIT|DELAY' build/high*.log || true

# 4. 合片、烧录字幕、BGM 混音与母带体检
python src/assemble.py
python packaging/check_master.py
python packaging/check_audio.py
python packaging/cover.py
```

---

## 延伸阅读

- [AI Agent 协作规范 (`AGENTS.md`)](./AGENTS.md)
- [6 阶段端到端视频制作流程](./docs/workflow.md)
- [系统依赖、TeX Live 与字体安装指南](./docs/dependencies.md)
- [MCP 配置指南（vidIQ / 可选扩展）](./docs/mcp-setup.md)

## License

[MIT](./LICENSE)
