# B 站命令行上传工具（biliup）说明与使用指南

> 最后更新：2026-12-10  
> 文档位置：`.claude/skills/bilibili-publish/references/biliup-cli-reference.md`

---

## 1. 安装了什么工具

* **工具名称**：`biliup`（实际可执行版本：`biliup-cli v1.3.8`）
* **开源项目**：[`biliup/biliup`](https://github.com/biliup/biliup)（原独立 Rust 仓库 `biliup/biliup-rs` 已归档并合并到主仓库）
* **工具性质**：基于 Rust 编写的单文件命令行工具，通过 B 站非官方/客户端接口实现自动化视频投稿与稿件管理。
  * 说明：B 站官方开放平台（`openhome.bilibili.com`）的视频投稿 API 目前仅面向企业/机构主体开放，暂不支持纯个人开发者申请，因此个人自动投稿采用社区成熟的 `biliup` 方案。
* **核心能力**：
  * 支持多种登录方式（扫码、短信、密码、浏览器、Cookie）及凭证刷新
  * 支持大文件分片上传、断点续传、多上传线路切换、多 P 投稿
  * 支持命令行传参或 YAML 配置文件投稿
  * 支持定时发布、仅自己可见测试、追加分 P、编辑已有稿件、管理合集、查看评论等

### 推荐安装与凭证路径

| 环境 | 推荐可执行文件路径 | 推荐登录凭证路径 |
| :--- | :--- | :--- |
| **Linux / macOS** | `~/.local/bin/biliup` | `~/.config/biliup/cookies.json`（权限 `600`） |

> 建议在渲染机器上就地安装 `biliup-cli` 并完成独立扫码登录，渲染完成后直接执行 `biliup -u ~/.config/biliup/cookies.json upload ...` 上传，无需跨机器拷贝大文件。

---

## 2. 账号登录与凭证管理

`biliup` 默认读写当前目录下的 `cookies.json`，**建议始终通过 `-u ~/.config/biliup/cookies.json` 指定统一的凭证路径**，避免凭证散落在项目目录中。

```bash
# 1. 登录（交互式菜单，推荐选「扫码登录」，用 B 站 App 扫码确认）
mkdir -p ~/.config/biliup && chmod 700 ~/.config/biliup
biliup -u ~/.config/biliup/cookies.json login
chmod 600 ~/.config/biliup/cookies.json

# 2. 验证并刷新已有凭证（长期未用或快过期时执行）
biliup -u ~/.config/biliup/cookies.json renew
```

**安全提醒**：`cookies.json` 包含账号登录 Cookie 与访问 Token，权限应保持 `600`（仅本人可读），**切勿提交到 Git 仓库或分享给他人**。

---

## 3. 投稿所需字段说明

### 3.1 核心字段（必填与强烈建议）

| 字段 | CLI 参数 | 是否必填 | 说明 |
| :--- | :--- | :--- | :--- |
| **视频文件** | 位置参数 `[VIDEO_PATH]...` | **必填** | 支持传入单个或多个视频文件（多个即多 P） |
| **视频标题** | `--title` | **必填** | 稿件标题（不填时默认取首个视频文件名） |
| **投稿分区** | `--tid` | **必填** | **注意：`biliup` 默认值为 `171`（电子竞技），发知识/科技内容务必显式修改** |
| **视频标签** | `--tag` | **必填** | 至少 1 个，多个标签用英文逗号 `,` 分隔（如 `"科普,数学,Transformer"`，最多 10 个） |
| **稿件类型** | `--copyright` | **必填** | `1` = 自制原创（默认）；`2` = 转载（选 `2` 时必须填 `--source`） |
| **转载来源** | `--source` | 转载时必填 | 当 `--copyright 2` 时填写原视频出处 |
| **视频封面** | `--cover` | 强烈建议 | 本地图片路径（不填则自动从视频截帧） |
| **视频简介** | `--desc` | 强烈建议 | 稿件简介文案 |

### 3.2 常用可选字段

| 字段 | CLI 参数 | 说明 |
| :--- | :--- | :--- |
| **仅自己可见** | `--is-only-self 1` | `1` = 仅自己可见，`0` = 公开；**首次测试推荐加 `--is-only-self 1`** |
| **定时发布** | `--dtime <时间戳>` | 10 位秒级 Unix 时间戳，必须晚于提交时间 **4 小时以上** |
| **禁止转载** | `--no-reprint 1` | `0` = 允许转载（默认），`1` = 未经作者授权禁止转载（仅原创生效） |
| **空间动态文案** | `--dynamic` | 投稿时同步发到 B 站动态页的附言 |
| **开启充电** | `--charging-pay 1` | `0` = 关闭（默认），`1` = 开启 |
| **杜比 / Hi-Res** | `--dolby 1` / `--hires 1` | 是否开启杜比音效 / Hi-Res 无损音频 |
| **评论与弹幕控制** | `--up-close-reply` / `--up-close-danmu` / `--up-selection-reply` | 关闭评论 / 关闭弹幕 / 开启精选评论（仅 `--submit app` 可用） |
| **活动 ID** | `--mission-id <ID>` | 参与 B 站官方投稿活动时填写 |
| **新版分区** | `--tid-v2 <ID>` | 新版投稿分区 ID（可选，不传则不提交该字段） |
| **传输控制** | `-l / --line`、`--limit`、`--chunk-size`、`--submit` | 上传线路、单文件并发数（默认 3）、分片大小、提交接口（`app` / `web` / `b-cut-android`） |

### 3.3 科普视频常用分区 `tid` 速查

| 分区 `tid` | 对应分区 | 适用内容 |
| :--- | :--- | :--- |
| **`201`** | 知识 → 科学科普 | 数学/物理/算法原理动画、科普讲解 |
| **`208`** | 知识 → 校园学习 | 高数/线性代数/推导教程、课程学习 |
| **`231`** | 科技 → 计算机技术 | Transformer / AI / Linux / 编程技术 |
| **`230`** | 科技 → 软件应用 | 工具软件教程、效率工作流 |
| **`122`** | 知识 → 野生技能协会 | 实用技能与方法分享 |

---

## 4. 上传视频使用示例

### 4.1 单视频命令行投稿（推荐先用 `--is-only-self 1` 测试）

```bash
biliup -u ~/.config/biliup/cookies.json upload \
  --title "从残差连接理解 Transformer 的前归一化" \
  --tid 231 \
  --copyright 1 \
  --no-reprint 1 \
  --tag "Transformer,深度学习,AI科普,机器学习" \
  --desc "用可视化动画直观理解残差连接与 Pre-LN 的梯度传播机制。" \
  --cover ./cover.png \
  --is-only-self 1 \
  ./final.mp4
```

### 4.2 多 P 投稿

直接依次传入多个视频文件即可：

```bash
biliup -u ~/.config/biliup/cookies.json upload \
  --title "微积分直观系列" \
  --tid 201 \
  --tag "数学,微积分,科普" \
  ./part1.mp4 ./part2.mp4
```

### 4.3 定时发布（macOS / Linux 生成时间戳示例）

```bash
# macOS：获取 5 小时后的 10 位时间戳
DTIME=$(date -v+5H +%s)

# Linux (GNU date)：获取 5 小时后的 10 位时间戳
# DTIME=$(date -d '+5 hours' +%s)

biliup -u ~/.config/biliup/cookies.json upload \
  --title "最速降线的时间泛函推导" \
  --tid 201 \
  --tag "数学,变分法,最速降线,科普" \
  --dtime "$DTIME" \
  ./brachistochrone.mp4
```

### 4.4 使用 YAML 配置文件投稿（适合固定模板或批量发布）

新建 `upload.yaml`（注意 YAML 中字段使用下划线命名）：

```yaml
# 可选：指定上传线路与并发数（不填则自动测速选择）
# line: bda2
limit: 3
submit: App

streamers:
  "./output/final.mp4":
    copyright: 1
    tid: 201
    title: "一致连续与导数有界：从一个关于斜率的猜想说起"
    desc: "通过几何直觉与反例，讲清一致连续和导数有界之间的关系。"
    dynamic: "新视频上线，欢迎三连支持！"
    tag: "数学,微积分,一致连续,科学科普"
    cover: "./output/cover.png"
    no_reprint: 1
    is_only_self: 1
    # dtime: 1796832000
    # charging_pay: 0
    # dolby: 0
    # lossless_music: 0
```

执行上传：

```bash
biliup -u ~/.config/biliup/cookies.json upload -c ./upload.yaml
```

### 4.5 跨机器同步视频再上传（仅当渲染机未安装 biliup 时）

```bash
# 在本地终端拉取远端成片并上传
scp <user>@<render-host>:/path/to/output/final.mp4 /tmp/final.mp4
biliup -u ~/.config/biliup/cookies.json upload \
  --title "视频标题" \
  --tid 201 \
  --tag "标签1,标签2" \
  /tmp/final.mp4
```

---

## 5. 其他常用稿件管理命令

```bash
# 查看已上传稿件列表（支持 --pubed 已通过 / --is-pubing 审核中 / --not-pubed 未通过）
biliup -u ~/.config/biliup/cookies.json list

# 查看单个稿件详情
biliup -u ~/.config/biliup/cookies.json show BV1xxxxxxxxx

# 编辑已有稿件（只修改显式传入的字段，例如把「仅自己可见」改为公开）
biliup -u ~/.config/biliup/cookies.json edit BV1xxxxxxxxx --is-only-self 0
biliup -u ~/.config/biliup/cookies.json edit BV1xxxxxxxxx --title "新标题" --cover ./new_cover.png

# 给已有稿件追加分 P
biliup -u ~/.config/biliup/cookies.json append -v BV1xxxxxxxxx ./extra_part.mp4

# 管理合集（列出合集、查看小节、将稿件加入合集等）
biliup -u ~/.config/biliup/cookies.json season list
biliup -u ~/.config/biliup/cookies.json season --help
```

---

## 6. Linux / macOS 安装与升级参考

```bash
# 1. 下载安装 v1.3.8（Linux x86_64 示例；macOS arm64 改用 aarch64-macos）
TMPDIR=$(mktemp -d)
curl -fL "https://github.com/biliup/biliup/releases/download/v1.3.8/biliupR-v1.3.8-x86_64-linux.tar.xz" -o "$TMPDIR/biliup.tar.xz"
tar -xf "$TMPDIR/biliup.tar.xz" -C "$TMPDIR"
install -m 755 "$TMPDIR"/biliupR-*/biliup ~/.local/bin/biliup
rm -rf "$TMPDIR"
biliup --version

# 2. 扫码登录并锁定权限
mkdir -p ~/.config/biliup && chmod 700 ~/.config/biliup
biliup -u ~/.config/biliup/cookies.json login
chmod 600 ~/.config/biliup/cookies.json
```

---

## 7. 常见问题与注意事项

1. **上传速度慢 / 卡住**：
   可通过 `-l` 手动指定上传线路（常见：`bda2`、`tx`、`alia`、`bldsa`），并按网络带宽调整并发数 `--limit`（默认 `3`）：
   ```bash
   biliup -u ~/.config/biliup/cookies.json upload -l bda2 --limit 5 --tid 201 --title "标题" --tag "标签" video.mp4
   ```
2. **提示登录失效 / Token 过期**：
   先尝试 `biliup -u ~/.config/biliup/cookies.json renew`；若仍失败，重新运行 `login` 扫码即可。
3. **提交后看不到视频**：
   视频通过工具上传后仍会进入 B 站正常审核队列，审核通过前不会公开显示；可用 `biliup -u ~/.config/biliup/cookies.json list --is-pubing` 查看状态。
4. **合规与风控提示**：
   `biliup` 使用非官方接口，若 B 站升级接口或风控策略，需升级至最新版 `biliup`；请仅用于正常的个人自用投稿，避免短时间高频批量操作触发账号风控。
