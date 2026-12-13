# 端到端视频制作流程（6 阶段详解）

`manim-video-kit` 采用 **Audio-First（音频优先）** 架构：先锁定语音和每一个字的精确时间点，再让 Manim 动画严格对齐这些锚点，最后统一合片、烧录字幕、混音与验收。

```text
原始 .md 笔记
   │
   ▼  [阶段 1] 拆拍 & 字幕/念法分离 (script/narration.py → 口播文案.md)
   │
   ▼  [阶段 2] Qwen TTS 合成 + 字级时间戳对齐 + Qwen ASR 回听 (tts_build.py → asr_check.py)
   │           产出锁定资产: build/timing.json + full_narration_master.wav (-16 LUFS) + .srt
   │
   ▼  [阶段 3] ManimCE 锚点驱动分章渲染 (base.py + s00..s0N + run.sh)
   │           校验: SYNC (精确帧数) / DELAY (无超时) / LIMIT (不侵占字幕安全带)
   │
   ▼  [阶段 4] 合片 + BT.601→BT.709 + ASS 字体路由烧录 + 侧链 BGM 混音 (assemble.py)
   │           验收: check_master.py (全帧解码/字幕墨迹/R128) + check_audio.py (互相关/抽听)
   │
   ▼  [阶段 5] 标题/封面信息分工设计 + 1920x1080 矢量封面 + 168x94 小图检验 (cover.py)
   │
   ▼  [阶段 6] 离线预检 + 人工确认门禁投稿 (B 站 biliup / YouTube vidIQ MCP)
```

---

## 阶段 1：选题拆拍与字幕/念法分离

1. **保留原始笔记**：不改动来源 `.md` 文档。
2. **创建纯 ASCII 工程**：运行 `bash scripts/new_project.sh <ascii_slug> "<标题>" "topics/<topic_dir>"`（纯 ASCII 路径避免 `latex`/`dvisvgm` 编译报错）。
3. **编写 `script/narration.py`**：
   - 正向推进、简洁克制，禁止“不能说明… / 并不意味着…”等叠甲式否定套话；
   - `sub`（屏幕字幕）保留标准数学符号，用 `|` 切分短句；
   - `say`（TTS 念法）使用自然中文读法，用与 `sub` 等量的 `|` 对齐字幕，并在关键触发词前插入 `{c0}`、`{c1}` 等锚点；
   - 严禁在 `say` 中出现 `G l x l` 类“字母 x 字母”组合（详见 [pronunciation-guide.md](../.claude/skills/qwen-tts-voiceover/references/pronunciation-guide.md)）。
4. 运行 `python script/narration.py` 同步生成 `<topic_dir>/口播文案.md`。

---

## 阶段 2：Audio-First 配音与 ASR 发音回听

```bash
python src/tts_build.py
python src/asr_check.py
```

- **静态 Lint**：校验 `sub`/`say` 切分数一致、无禁语、无“字母 x 字母”陷阱、字幕逐字存在于 `口播文案.md`。
- **分拍合成与 MD5 缓存**：经 DashScope WebSocket 请求无损 48 kHz `pcm`（由 `wave` 封装标准 WAV，避开流式 WAV 2 GB 占位头问题）与原生 `words` 时间戳，缓存于 `audio/beats/<ch>_<beat>_<md5>.wav`。
- **字符级对齐 + 起音校准**：归一化文本后以 `difflib` 单调对齐（要求 100% 字符命中），并对带前导标点的 token 做 10 ms RMS 能量搜索，把锚点精准校准到真实发声起点。
- **帧网格对齐与人声母带**：每章静音尾部补齐至 30 fps 整帧（1600 samples/帧），整轨经 2-pass linear `loudnorm` 标准化为 `-16.0 LUFS`（`TP ≤ -1.5 dBTP`），产出 `build/timing.json`、`audio/full_narration_master.wav` 与 `audio/full_narration.srt`。
- **ASR 质检**：默认使用 `qwen-audio-3.1-asr-flash`（Base64 16 kHz WAV 直传、无提示词）回听，计算逐字 CER 并定位错/漏/多字，结合同音字白名单生成 `build/check/asr_report.md`。确认 `PASS` 后再渲染画面。

---

## 阶段 3：锚点驱动的 ManimCE 分章渲染

- 所有场景继承 `src/base.py` 中的 `Film(Scene)`：
  - `self.at(beat, anchor_idx, *anims, d=0.65)`：自动等待至 `build/timing.json` 记录的词级时间戳再播放动画；
  - 画布底部 `y < -2.98`（像素 `y >= 945 px`）为字幕留白区；
  - 每拍自动检测 `LIMIT`（是否出界或侵入字幕带）、`DELAY`（动画耗时是否挤压下一拍），章尾强制断言 `SYNC`（渲染总帧数 == 音频总帧数）。
- 通过 `src/run.sh` 为每章隔离独立的 `Tex/` 与 `texts/` 缓存目录，避免并发或反复编译串扰：
  ```bash
  bash src/run.sh 0 low                              # 快速低清预览
  bash src/run.sh 0 high > build/high0.log 2>&1      # 1080p30 高画质渲染
  grep -E 'SYNC|LIMIT|DELAY' build/high*.log         # 确认 0 警告
  ```

---

## 阶段 4：合片、色彩修正、字幕烧录、配乐与母带验收

```bash
python src/assemble.py           # film -> checks -> mix -> verify
python packaging/check_master.py # 全帧解码 + 字幕带墨迹检验 + 联系表 + R128 + SHA-256
python packaging/check_audio.py  # 互相关验证延迟 + 导出混音抽听集锦
```

关键工程细节：
1. **BT.601 → BT.709 色彩修正**：Manim/PyAV 导出流未写色彩矩阵标签，播放器按 BT.709 解码会导致青绿色等偏色；`assemble.py` 在烧录阶段一步转换并显式写入 BT.709 元数据。
2. **ASS 字符级字体路由**：`Noto Sans CJK SC` 缺失数学下标并将 `× · ²` 绘成全角，CJK `√` 横线错位、`Noto Sans` 缺 `U+2212` 减号；`assemble.py` 自动路由至 `Noto Sans` 与 `DejaVu Sans`，并加隐形 Strut 统一基线。
3. **字幕遮挡像素扫描**：逐帧扫描未烧录字幕的拼接视频，确保每条字幕的包围盒（外扩 10 px）内 0 像素图形遮挡。
4. **BGM 侧链混音**：调用 `video-bgm-mix`（`explainer` 预设：基准 `-19 dB`，男声频段 EQ 避让，慢释放 RMS 侧链闪避后参考 `-22.6 dB`，5 s `qsin` 循环接缝，`-c:v copy` 无损重封装）。
5. **硬性验收红线**：`-16.0 ± 0.5 LUFS`、真峰值 `≤ -1.5 dBTP`、`|A-V| ≤ 50 ms`、全帧无坏帧、所有字幕中点墨迹有效。

---

## 阶段 5：标题与封面包装

- 遵循 `.claude/skills/youtube` 的信息分工原则（标题负责信息完整与搜索词，封面只放 2–4 个核心大字 + 直观视觉母题，不重复标题；右下角避开时长角标）。
- 使用 `packaging/cover.py`（SVG + `rsvg-convert`）或 `manim -s` 生成 1920×1080（< 2 MB）PNG 封面，并检查 `preview168.png`（168×94 移动端小图可读性）。

---

## 阶段 6：双平台安全投稿

- **B 站**（[`bilibili-publish`](../.claude/skills/bilibili-publish/SKILL.md)）：
  1. 编写 `output/upload.yaml`（显式 `tid`，`submit: App`，纯文本 `desc ≤ 245` 字，`is_only_self: 1`）；
  2. 运行 `validate_upload.py --config output/upload.yaml --chapters output/chapters.json`；
  3. 执行 `biliup -u ~/.config/biliup/cookies.json upload -c output/upload.yaml`；
  4. 立即 `biliup -u ~/.config/biliup/cookies.json show <BV号>` 回查无截断、无误；
  5. 人工确认后 `biliup -u ~/.config/biliup/cookies.json edit <BV号> --is-only-self 0` 公开。
- **YouTube**（[`youtube-publish`](../.claude/skills/youtube-publish/SKILL.md)）：
  1. 编写 `output/youtube-upload.yaml`；
  2. 运行 `validate_upload.py -c output/youtube-upload.yaml --emit preview` 离线预检；
  3. 经 **vidIQ MCP** 导入视频与封面、创建远端草稿并核对展示；
  4. 人工确认具体草稿版本后再提交发布（首投推荐 `private`），按任务与视频 ID 回查并记录 `output/youtube-status.json`。
