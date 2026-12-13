---
name: bilibili-publish
description: >-
  Prepare Bilibili video upload metadata (tid, tags, copyright, source, plain-text
  description with <=250-char biliup limit and chapter timestamps), validate upload.yaml,
  upload via biliup-cli (default self-only preview is_only_self=1), verify with biliup
  show, and publish/manage archives on Bilibili. Use whenever generating Bilibili
  metadata, upload configs, or uploading/editing videos.
---

# Bilibili Publish Skill

负责科普视频的 **B 站投稿全流程**：根据最终成片与来源 `.md` 文档填写投稿元信息（分区、标签、稿件类型、来源、纯文本简介）、生成并预检 `upload.yaml`、通过 `biliup` 安全上传（默认先仅自己可见）、回查线上字段完整性，并在用户明确确认后公开稿件。

> **职责边界**：本 Skill 不负责视频本体制作、标题创意与封面设计（标题与封面由 `youtube` Skill 单独设计）；但生成投稿信息时须与最终标题、封面、成片及精确章节时间轴完全对齐。

## 适用时机

- 视频成片与封面验收完成后，生成 B 站 `metadata.md` 与 `upload.yaml`；
- 使用 `biliup` 执行首次测试上传（仅自己可见）、改为公开、定时发布、修改元信息或查询/管理已上传稿件；
- 核对 B 站分区 `tid`、标签配比、自制/转载判定与简介纯文本清洗规则。

## 工具与登录凭证

- **可执行文件**：`~/.local/bin/biliup`（`biliup-cli v1.3.8`，可通过 `bash scripts/setup_env.sh --with-biliup` 安装，详见 [`references/biliup-cli-reference.md`](./references/biliup-cli-reference.md)）。
- **统一凭证路径**：`~/.config/biliup/cookies.json`（权限 `600`）。**每次调用 `biliup` 都必须显式传入 `-u ~/.config/biliup/cookies.json`**，严禁把凭证写入仓库或打印其内容。
- 若提示登录失效，先执行 `~/.local/bin/biliup -u ~/.config/biliup/cookies.json renew`；仍失败再引导用户扫码 `login`。

## 核心投稿规范速查

详细决策树、四层漏斗标签词库与 4 套实战案例见 [`references/metadata-guide.md`](./references/metadata-guide.md)；`biliup` 全部子命令与安装排障见 [`references/biliup-cli-reference.md`](./references/biliup-cli-reference.md)。

### 1. 常用分区（`--tid` / `tid`，必须显式指定！）

> `biliup` 默认 `tid` 是 `171`（电子竞技），**绝不能省略**！

| `tid` | B 站分区路径 | 适用方向 |
| :---: | :--- | :--- |
| **`231`** | 科技 → 计算机技术 | 机器学习、深度学习、大模型、Transformer / Attention、训练优化与推理机制 |
| **`201`** | 知识 → 科学科普 | 数学 / 物理 / 经典算法原理可视化、直觉猜想与反例科普动画 |
| **`208`** | 知识 → 校园学习 | 偏高校课程大纲的系统定理证明精讲、板书推导与复习课 |
| `230` | 科技 → 软件应用 | 工具软件与工作流教程（如 Manim 工具教学） |
| `122` | 知识 → 野生技能协会 | 通用学习/科研方法论 |

### 2. 其余 4 项元信息硬约束

- **标签（`tag`）**：1–10 个（推荐 8–10 个，按「学科大类 → 核心主题 → 成片实讲细粒度概念 → 科普形态」四层漏斗选取），英文半角逗号 `,` 分隔、无 `#`、无空格、无 LaTeX/Obsidian 双链，**严禁蹭成片没讲的热词**。
- **稿件类型（`copyright`）与来源（`source`）**：
  - 原创科普动画 / 论文自制可视化解读 → `copyright: 1`、`no_reprint: 1`，**`source` 留空不填**（论文参考写在简介里）；
  - 搬运 / 翻译他人视频成品 → `copyright: 2`、`source` 必填，不设 `no_reprint`。
- **简介（`desc`）与 250 字接口上限（关键避坑！）**：
  - 必须彻底清洗为**纯文本**（去除 `$...$`、`**`、`#`、`[text](url)`、`[[双链]]`、本地路径和脚本内部编号）；
  - **实测 `biliup`（`App` 投稿 / `edit` 接口）会将 `desc` 硬截断在 250 字以内**！因此通过 `biliup` 提交时，务必将 `desc` 精炼控制在 **≤ 245 字**，优先完整保留「1–2 句核心导语 + `00:00` 起步的精确章节时间轴 + 核心文献出处」，绝不能让时间轴被截断。
- **YAML 大小写坑**：`biliup-cli v1.3.8` 的 `upload.yaml` 中必须写 **`submit: App`**（或 `Web` / `BCutAndroid`），小写 `app` 会报格式错误。

## 标准投稿执行流程（5 步闭环）

### 第 1 步：编写 `upload.yaml`

在主题目录的 `output/upload.yaml` 生成配置（推荐全部使用绝对路径，默认开启 `is_only_self: 1`）：

```yaml
limit: 3
submit: App

streamers:
  "/abs/path/to/output/<video>.mp4":
    copyright: 1
    no_reprint: 1
    tid: 231
    title: "<由 youtube skill 确定的最终标题>"
    tag: "标签1,标签2,...,标签10"
    cover: "/abs/path/to/output/cover.png"
    dynamic: "<简洁的同步动态文案>"
    is_only_self: 1
    desc: |
      <1-2 句首屏导语，总简介严格 ≤ 245 字>

      时间轴：
      00:00 开场：...
      00:30 ...

      参考：...
```

### 第 2 步：运行上传前自动预检（必须执行）

```bash
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
PY="${MANIM_CONDA_PREFIX:-$REPO_ROOT/.conda}/bin/python"
VALIDATOR="$REPO_ROOT/.claude/skills/bilibili-publish/scripts/validate_upload.py"

"$PY" "$VALIDATOR" \
  --config "/path/to/output/upload.yaml" \
  --chapters "/path/to/output/chapters.json"
```

预检脚本会自动拦截：YAML 语法错误、`submit` 非法大小写、视频/封面缺失或封面超 2 MB、`tid == 171`、标签超 10 个或含 `#`、`copyright`/`source` 冲突、`desc` 超 250 字或含 Markdown/LaTeX 残留、以及简介时间轴与 `chapters.json` 不一致。

### 第 3 步：首次测试上传（默认「仅自己可见」）

> **安全红线**：未经用户明确指令要求“公开”，首次上传必须保持 `is_only_self: 1`（仅自己可见）。

```bash
~/.local/bin/biliup -u ~/.config/biliup/cookies.json upload -c "/path/to/output/upload.yaml"
```

### 第 4 步：线上回查校验（必须执行）

上传返回 `bvid` 后，立刻执行 `show` 核对线上实际落库字段，重点确认 **`desc` 完整无截断**、封面 URL 正常、分区/标签/可见状态无误：

```bash
~/.local/bin/biliup -u ~/.config/biliup/cookies.json show <BV号>
```

### 第 5 步：经用户确认后公开（或按需修改）

用户明确确认公开后，执行切换并再次 `show` 确认 `state: 0 开放浏览`、`is_only_self: 0`：

```bash
~/.local/bin/biliup -u ~/.config/biliup/cookies.json edit <BV号> --is-only-self 0
~/.local/bin/biliup -u ~/.config/biliup/cookies.json show <BV号>
```

## 常用稿件管理命令速查

```bash
# 查看已上传稿件列表（可选 --pubed / --is-pubing / --not-pubed）
~/.local/bin/biliup -u ~/.config/biliup/cookies.json list

# 单独修改已有稿件的标题 / 简介 / 封面 / 标签
~/.local/bin/biliup -u ~/.config/biliup/cookies.json edit <BV号> --title "新标题" --desc "新简介(<=250字)"

# 查看与管理合集
~/.local/bin/biliup -u ~/.config/biliup/cookies.json season list
```
