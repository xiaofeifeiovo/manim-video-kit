# Audio-First ManimCE Project Template

本工程采用 **Audio-First（先配音取字级时间戳，再按锚点驱动动画）** 流程，默认渲染 **1920×1080 / 30 fps / BT.709** 科普成片。

## 0. 激活环境

```bash
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
export PATH="${MANIM_CONDA_PREFIX:-$REPO_ROOT/.conda}/bin:$HOME/.local/bin:$PATH"
```

## 1. 编写口播并生成音频 + 时间轴 + ASR 质检

编辑 `project.yaml` 与 `script/narration.py`（字幕层 `sub` 与念法层 `say` 分离，`|` 切分字幕，`{c0}` 等标定动画锚点），然后执行：

```bash
python script/narration.py     # 同步导出主题目录下的 口播文案.md
python src/tts_build.py        # 调百炼合成（带 MD5 缓存）→ build/timing.json + -16 LUFS 母带 + SRT
python src/asr_check.py        # Qwen ASR（qwen-audio-3.1-asr-flash）回听校验，输出 CER 与逐字定位，确认 0 误读
```

局部修改单拍后，只需重跑 `python src/tts_build.py`（其余拍自动命中 MD5 缓存）并对修改拍复查：
`python src/asr_check.py S01_Scene/b1`。

## 2. 渲染章节动画

```bash
bash src/run.sh 0 low          # 低清预览第 0 章
for n in 0 1; do bash src/run.sh "$n" high > "build/high${n}.log" 2>&1 || break; done
grep -E 'SYNC|LIMIT|DELAY' build/high*.log
```

## 3. 合片、字幕烧录、配乐与母带验收

```bash
python src/assemble.py         # 依次执行 film -> checks -> mix -> verify
python packaging/check_master.py
python packaging/check_audio.py
```

若当前 `bgm/` 曲库暂无音频文件、仅需先导出无人声配乐版，可只跑：
`python src/assemble.py film checks verify`。

## 4. 封面生成与双平台投稿预检

```bash
python packaging/cover.py      # 生成 1920x1080 cover.png 及 168x94 / 960x540 预览图
```

参考 `packaging/upload.yaml.example`（B 站）与 `packaging/youtube-upload.yaml.example`（YouTube）编写最终投稿配置并运行对应 Skill 的离线预检脚本。
