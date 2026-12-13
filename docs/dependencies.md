# 依赖、字体与凭证配置指南

本文档汇总 `manim-video-kit` 所需的全部本地依赖、系统软件、字体及外部凭证，并给出 Linux（Ubuntu/Debian）与 macOS 安装方式。

---

## 1. Conda / Python 环境（一键脚本管理）

运行 `bash scripts/setup_env.sh` 会自动创建仓库内独立的 `.conda/` 环境（Python 3.12），包含：

- **Conda (`conda-forge`)**：`manim 0.22.*`（含 `cairo`、`manimpango`、`PyAV`）、`ffmpeg`、`sox`、`librsvg`（提供 `rsvg-convert`）、`pip`
- **Pip (`requirements.txt`)**：`dashscope >= 2.1.5`、`pydub`、`PyYAML`、`Pillow`、`numpy`、`scipy`、`srt`、`requests`、`edge-tts`（离线占位）

如果本机尚未安装 `micromamba`：

```bash
# Linux x86_64
mkdir -p ~/.local/bin
curl -Ls https://micro.mamba.pm/api/micromamba/linux-64/latest | tar -xvj -C ~/.local --strip-components=1 bin/micromamba

# macOS arm64 (Apple Silicon)
brew install micromamba
```

---

## 2. TeX Live（`xelatex` / `dvisvgm`）

Manim 的 `MathTex` / `Tex` 需要本地 LaTeX 与 `dvisvgm`。

### Ubuntu / Debian
```bash
sudo apt-get update
sudo apt-get install -y texlive-xetex texlive-latex-extra texlive-fonts-recommended dvisvgm
```

### Linux 无 root 权限（安装到用户目录）
使用官方 `install-tl` 或 TinyTeX 安装到 `~/.local/bin` 并确保 `xelatex`、`pdflatex`、`dvisvgm` 以及常用宏包（`amsmath`、`amssymb`、`standalone`、`preview`、`babel-english`、`ctex`）可用。

### macOS
```bash
brew install --cask mactex-no-gui
# 或轻量化：brew install --cask basictex && sudo tlmgr install standalone preview amsmath dvisvgm
```

---

## 3. 字体（中文显示与字幕符号路由）

模板与合片脚本依赖以下 3 套字体：
- **`Noto Sans CJK SC`**：Manim 中文文本、封面中文与烧录字幕主字体
- **`Noto Sans`**：ASS 字幕中数学下标与希腊字母（`ᵢ ⱼ ₖ ₜ ₋ ₁ ₂ × · ² σ`）路由字体
- **`DejaVu Sans`**：ASS 字幕与封面中 `−`（U+2212）、`√` 路由字体

### Ubuntu / Debian
```bash
sudo apt-get install -y fonts-noto-cjk fonts-noto-core fonts-dejavu-core fontconfig
fc-cache -fv
```

### macOS
```bash
brew install --cask font-noto-sans-cjk-sc font-noto-sans font-dejavu
```

验证安装：
```bash
fc-list : family | grep -E "^(Noto Sans CJK SC|Noto Sans|DejaVu Sans)$" | sort -u
```

---

## 4. B 站上传 CLI（`biliup-cli`）

`bash scripts/setup_env.sh --with-biliup` 会自动下载 `biliup-cli v1.3.8` 到 `~/.local/bin/biliup`。首次使用前扫码登录：

```bash
mkdir -p ~/.config/biliup && chmod 700 ~/.config/biliup
biliup -u ~/.config/biliup/cookies.json login
chmod 600 ~/.config/biliup/cookies.json
```

---

## 5. 阿里云百炼 DashScope API Key（TTS + 双 ASR）

`qwen-tts-voiceover` 调用阿里云百炼的 `qwen-audio-3.1-tts-plus`、`fun-asr-realtime`、`paraformer-realtime-v2`。

凭证读取优先级：
1. CLI 显式 `--api-key`
2. 环境变量 `DASHSCOPE_API_KEY`
3. 权限为 `600` 的本机文件 `~/.config/dashscope/api_key`（推荐，避免跨终端重复 export）

```bash
mkdir -p ~/.config/dashscope && chmod 700 ~/.config/dashscope
printf '%s\n' '<YOUR_DASHSCOPE_API_KEY>' > ~/.config/dashscope/api_key
chmod 600 ~/.config/dashscope/api_key
```

> **安全红线**：切勿将 API Key 或 `cookies.json` 提交进 Git 仓库或在日志/对话中打印。

---

## 6. 环境体检

完成以上配置后运行：

```bash
bash scripts/doctor.sh
```
