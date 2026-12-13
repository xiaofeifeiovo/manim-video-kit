# 数学与 AI 科普口播念法与对齐参考

> 配套技能：`qwen-tts-voiceover`

## 1. 高危数学符号念法对照（避免声学误读）

实测 `qwen-audio-3.1-tts-plus`（`xunanchuan_v3.1`）在声学解码阶段会把夹在字母之间的 `x` 误读为「乘」或「叉」，**且 DashScope 返回的 `normalized_text` 不会暴露这一问题**。编写 `say`（朗读层）时请遵守下表：

| 屏幕字幕（`sub`） | ❌ 错误/高危念法 | ✅ 推荐自然念法（`say`） |
| :--- | :--- | :--- |
| `Gₗ(xₗ)` | `G l x l`（实测读成「gl 乘 l」） | `G l 作用于 x l` |
| `Fₗ(xₗ)` | `F l x l`（实测高危「fl 叉 l」） | `F l 作用于 x l` |
| `αxₗ + Gₗ(xₗ)` | `阿尔法 x l 加 G l x l` | `阿尔法倍的 x l，加上 G l 作用于 x l` |
| `LNₗ(xₗ + Fₗ(xₗ))` | `LN l 套住 x l 加 F l x l` | `LN l 套住 x l 与 F l 作用于 x l 之和` |
| `Δxₗ` | `德尔塔x l`（无空格易黏连） | `德尔塔 x l` |
| `‖Δxₗ‖ / ‖xₗ‖` | `双竖线 Δxₗ 除以 双竖线 xₗ` | `相对改动比例，德尔塔 x l 比 x l` |
| `B_{L−1} ⋯ B₀` | `B_{L-1} 省略号 B_0` | `B L 减一，一直乘到 B 零` |
| `J_LN(x)·𝟏 = 0` | `J 下划线 LN x 乘 1 等于 0` | `LN 的雅可比乘全一向量等于零` |
| `Post-LN` / `Pre-LN` | 易受连字符影响停顿 | 如遇误读可改写为空格 `Post LN` / `Pre LN` |

### 原则
1. **绝不在 `say` 中写「字母 + 空格 + x + 空格 + 字母」**；
2. 画面已清晰展示的复杂公式，口播直接说数学含义或核心项名，不逐个朗读括号、转置符和下划线；
3. 改完 `say` 后务必运行 `scripts/asr_audit.py` 双模型回听确认 0 误读。

## 2. 字级时间戳与 Audio-First 对拍要点

1. **为什么请求 `format="pcm"` 而非 `format="wav"`**：
   - DashScope WebSocket 流式返回的 `wav` 头会写入占位长度 `0x7FFFFFFF`（~2 GB），导致标准 `wave` 读取或部分播放器出错。`scripts/qwen_tts.py` 统一走 `format="pcm"` + `wave.open(..., "wb")` 写精确 RIFF 头。
2. **DashScope `words` token 特性与对齐算法**：
   - 返回的 token 可能把前导标点或空格黏在词上（如 `"，叫"`、`" Norm"`），连字符会被丢弃（`"Post-LN"` → `"Post"`, `" L"`, `" N"`）。
   - 下游 `tts_build.py` 应对 `clean` 文本和 `words` 均做 `NFKC + lowercase + 去空白/标点/符号` 归一化，再用 `difflib.SequenceMatcher` 做单调字符级对齐，要求 100% 字符命中。
3. **10 ms 能量起音修正（Onset Refinement）**：
   - 当 token 携带前导标点时，`begin_time` 可能落在逗号停顿的静音段里。对该 token 内部按 10 ms RMS 能量向前搜索第一个真正发声的帧，可避免动画和字幕提前在停顿处弹出。
4. **静音裁剪偏移**：
   - 若裁剪了句首 `cut` 秒静音，所有 `words` 的 `start`/`end` 必须同步减去 `cut`（`qwen_tts.py` 开启 `--trim` 时已自动完成）。
