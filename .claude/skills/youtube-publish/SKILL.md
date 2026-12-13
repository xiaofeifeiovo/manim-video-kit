---
name: youtube-publish
description: >-
  为科普成片准备 YouTube 投稿资料，生成和预检 youtube-upload.yaml，
  通过 vidIQ MCP 导入本地视频、封面，创建草稿，经确认后上传、定时发布、回查或修改已有视频。
  用于“上传到 YouTube / 油管”“同步到 YouTube”“私享转公开”“YouTube 投稿预检”等请求。
  仅做标题创意、封面设计或 B 站投稿时，分别使用 youtube 或 bilibili-publish。
---

# YouTube 投稿

按用户要求停在本地准备、远端草稿、提交或已发布视频修改对应的阶段。**只要求写文案、准备配置或预检时，全程离线，不导入素材。** 首投推荐私享。明确区分 vidIQ 素材库、vidIQ 草稿、YouTube 私享视频和公开发布。

## 1. 确认成片与目标

- 优先使用用户指定的最终 MP4、对应 SRT、封面和 `chapters.json`。同名缓存、旧版、无配乐预览不能替代验收版。多个候选无法区分时先问清。系列按集准备，避免重复投递。
- 遵循[投稿资料指南](references/metadata-guide.md)，用成片和口播核对内容，用原笔记核对术语、推导范围及出处。沿用验收过的包装；需要重新设计时使用同级 `youtube` 技能。
- 线上操作先调用 `vidiq_social_account_list({"platform":"YOUTUBE"})`，以 `platformAccountId`（形如 `UC...` 的 24 位频道 ID）对齐用户指定的目标频道。仅操作用户指定的频道；发现不匹配或多个候选且目标不明确时停止并确认。已有视频按 `videoId` 修改，跳到第 5 步。
- 用户未选择可见性时，可先做私享的本地预案。创建远端草稿前请用户选择私享、非公开（知道链接即可看）或公开。沿用已明确的选择。定时代表到点公开，须明确日期、时区和公开意图。

## 2. 编写配置并离线预检

每集在主题的 `output/` 单独创建 `youtube-upload.yaml`，相对路径以配置所在目录为准。保留 B 站的 `upload.yaml`、`metadata.md` 和原始笔记。下为配置示例（将 `channel_id` 替换为你自己的 YouTube 频道 ID），章节自动附在简介末尾。

```yaml
channel_id: UCxxxxxxxxxxxxxxxxxxxxxx
video: demo_explainer.mp4
cover: cover.png
subtitles: demo_explainer.srt
chapters: chapters.json
privacy: private
category_id: 27
title: "示例科普视频标题"
tags: [数学科普, 深度学习, Transformer, 可视化]
description: |-
  用 1–2 句具体问题说明观众能学到什么，并列出核心推导边界与参考文献。

  参考文献
  Vaswani 等（2017），Attention Is All You Need
  https://arxiv.org/abs/1706.03762
```

从仓库根目录执行[预检脚本](scripts/validate_upload.py)。示例中的配置需先按上文创建。

```bash
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
export PATH="${MANIM_CONDA_PREFIX:-$REPO_ROOT/.conda}/bin:$HOME/.local/bin:$PATH"
CHECK="$REPO_ROOT/.agents/skills/youtube-publish/scripts/validate_upload.py"
CFG="topics/<topic_slug>/output/youtube-upload.yaml"
python "$CHECK" -c "$CFG"
python "$CHECK" -c "$CFG" --emit preview
```

`--emit preview` 可在导入前查看完整简介、自动拼接的章节及目标频道，无需远端素材 ID。默认只通过 `private` 且不定时的配置。用户选择其他可见性时，每次调用都加对应的 `--visibility unlisted` 或 `--visibility public`。定时另见指南。预检失败先修复。脚本只读本地文件，不授予发布权限，不代替内容审核和频道核验。

## 3. 导入素材并创建草稿

按[vidIQ 工具参考](references/vidiq-mcp-reference.md)执行。先核对 `connectionActive`、`canPublish`、历史投稿和本地记录。用户已要求上传或创建远端草稿才向 vidIQ 传输文件。客户端工具名可能带前缀，调用前以当前工具定义为准。

1. `python "$CHECK" -c "$CFG" --emit local` 输出 `vidiq_video_upload` 参数。按参考完成本地文件传输，取得状态为 `ready` 的 `uploadId`。封面另用 `vidiq_upload_image` 获取 `imageId`。
2. 用实际返回值生成 `vidiq_social_post_draft_create` 的 JSON 参数。无封面时去掉 `--image-id`。这是本地参数生成，仍需调用 MCP。已有草稿用 `vidiq_social_post_draft_update`，复用原 `postId`。

```bash
python "$CHECK" -c "$CFG" --emit draft \
  --channel-id "$PLATFORM_ACCOUNT_ID" --upload-id "$UPLOAD_ID" --image-id "$IMAGE_ID"
```

3. 核对唯一目的地为目标 YouTube 频道、`ready=true`、草稿版本、素材与费用。展示最终标题、完整简介含章节、封面、标签、分类、频道、可见性、时间及未能同步的项目。**等待用户看过此版本并确认后再提交，私享也一样。** 用户已确认同一版本时可继续。修改后展示新版本再确认。

## 4. 提交与回查

- 提交前重读 `vidiq_social_post_draft_get`。仅向 `vidiq_social_post_publish` 传入已确认的 `postId`、`revision` 及限定单个 YouTube 目标的 `publicationIds`。版本变化、拒绝、意外排期或费用变化时停止。
- 用 `vidiq_social_post_status` 跟进异步状态。仅在目标完成后报告已上传，定时任务报告预约时间。按工具参考回查实际频道、视频 ID、可见性、标题、标签、封面及可核验字段。说明草稿与线上结果的差异，特别是字幕、封面和简介。
- 可在 `output/youtube-status.json` 记录频道、视频文件摘要、`uploadId`、`imageId`、`postId`、`revision`、`publicationId`、状态、`videoId` 及正式视频链接，供其他 Agent 续接。绝不保存签名链接、授权码、令牌或整份工具响应。状态不明时先回查，避免重复上传。

## 5. 已有视频

用户要求私享转公开、定时、改标题或换封面时，先核实视频归属和当前值。按[工具参考的修改流程](references/vidiq-mcp-reference.md#修改已有视频)只提交用户明确选定的变更，保留原链接并回查。未获公开指令时保持现有可见性。
