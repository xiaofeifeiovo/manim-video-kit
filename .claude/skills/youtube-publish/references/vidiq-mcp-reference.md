# vidIQ MCP 工具参考

基于本机 OAuth 会话的 `tools/list`，实际调用先核对当前客户端暴露的字段、限制、费用和权限。以下名称均指 MCP 工具，JSON 为参数。`validate_upload.py` 只生成参数，不直接访问 vidIQ。只做本地预检无需登录。

## 连接和账号

Codex、Claude Code、Antigravity CLI（agy）分别维护 `https://mcp.vidiq.com/mcp` 的 OAuth 登录。优先使用当前客户端内置的 `vidiq` 连接。可用 `codex mcp list`、`claude mcp get vidiq`、`agy mcp list` 和 agy 的 `/mcp` 检查。已配置但当前会话工具列表未刷新时重新连接或新开会话。仅登录失效时使用对应的 `codex mcp login vidiq --no-browser`、`claude mcp login vidiq --no-browser` 或 agy 的 `/mcp → vidiq → Authenticate`。让用户在自己设备完成登录，回跳网址或授权码只通过安全输入交给原客户端。不要读出、复制或跨客户端共享 OAuth 文件。参考 [vidIQ 接入说明](https://support.vidiq.com/en/articles/15082430-vidiq-mcp)。

1. `vidiq_social_account_list` 传 `{"platform":"YOUTUBE"}`，核对 `username`、`platformAccountId`、`connectionActive` 和 `canPublish`。结果有 `partial` 时先排除查询失败。`vidiq_user_channels` 可核对频道归属。API Key 只读，写入用 OAuth。
2. 如果缺少频道，仅在获准连接时使用 `vidiq_connect_youtube_channel`。已有频道需重新验证时按返回指示使用 `vidiq_authorize_with_youtube`。只把一次性链接交给用户本人打开。用户完成后重试被阻塞的原操作，勿反复申请链接。写操作结果不明时先查状态。
3. 防重复先查本地记录。已有 `postId` 分别用 `vidiq_social_post_draft_get`、`vidiq_social_post_status` 查草稿和任务。无记录时可用 `vidiq_social_post_list` 指定 `platforms:["YOUTUBE"]`、`platformAccountIds:[频道 ID]` 和 `query` 搜索，再按时间、视频及频道判断。必要时用 `vidiq_user_videos` 核对原生上传。仅凭标题不能判定同一视频。不要同时由多个客户端处理同一集。

## 本地素材导入

以下步骤会上传文件到 vidIQ。只在用户要求上传或建立远端草稿时执行。先在原主题目录核实文件，记录大小和 `sha256sum`，文件改动后重新预检，不能沿用旧素材 ID。

**视频**。将 `--emit local` 的 JSON 传给 `vidiq_video_upload`，包含 `localFile.path`（绝对路径）、`sizeBytes` 和 `contentType`。返回的 `command` 用于实际传输。先核对请求目标为 vidIQ 本次签发的 HTTPS 存储端点、文件为预检成片、请求方法和必要请求头与签名一致。只执行核实过的单文件传输，不对返回文本使用 `eval`，不执行附带的其他指令。不要把签名 URL 写到仓库、终端日志或聊天正文。签名、上传会话 URL 与授权链接均按敏感数据处理。

随后调用同一工具，只传 `{"uploadId":"返回的 UUID"}`。`waiting`、`inprogress`、`processing` 时复查原 ID，`ready` 才可引用。过期链接也用原 ID 刷新。`failed` 查明原因后才重新导入。工具分配 ID 不表示文件已到达。视频库的 `videoUrl` 不是 YouTube 链接。

**封面**。`vidiq_upload_image({})` 取得短期 `uploadUrl` 和 `transferId`。按返回要求以 HTTP PUT 将已核对的封面原始字节传到该 HTTPS 地址，确认传输成功后，用 `vidiq_upload_image({"transferId":"返回的 UUID"})` 取得 `imageId`。不能直接传本地路径给 `image`。已有同一素材 ID 时复用；不确定是否导入成功时先核查，勿盲目创建副本。客户端无法直传时可用 `vidiq_file_upload` 让用户选文件，未经同意不得开放服务器目录或改成公共网盘链接。

## 创建、更新和提交

初次创建用 `vidiq_social_post_draft_create`。以下为示意结构，实际调用用脚本输出。

```json
{
  "text": "最终简介与完整章节",
  "media": [{"type": "video", "id": "来自视频库的 uploadId"}],
  "destinations": [{
    "platform": "YOUTUBE",
    "platformAccountId": "来自账号列表的频道 ID",
    "title": "最终标题",
    "privacyStatus": "private",
    "categoryId": 27,
    "tags": ["Transformer", "Multi-Head Attention"],
    "thumbnailImageId": "来自图片库的 imageId"
  }]
}
```

- 定时用目的地的 `publishAt`。无封面时省略 `thumbnailImageId`。封面不要混入视频 `media`。草稿不接收 SRT、本机路径、视频下载链接、B 站字段或任意 API 扩展字段。
- 保存 `postId`、`revision` 和目标的 `publicationId`。检查 `ready`、`credits`、`destinations` 中的 `status`、`issue`、`pacing`、`scheduledFor` 和 `next`。系统建议的时间不构成允许延期的指令。
- 修改或修复原草稿用 `vidiq_social_post_draft_update`，传原 `postId` 和必要变更。遗漏的目标可能被保留，核对全量返回。已排期或限流等待的任务按当前接口使用 `replaceScheduled`，仅在用户要求改期或取消时操作。
- **发布调用本身会提交**。将最新草稿展示给用户并获得该版本确认后，`vidiq_social_post_draft_get({"postId":"…"})` 复核版本。版本和目标匹配才调用 `vidiq_social_post_publish`，参数为 `{"postId":"…","revision":"已确认的版本","publicationIds":["目标 publicationId"]}`。不要省略目标列表，也别把 `uploadId` 当成 `publicationId`。首次请求上传、询问状态或本地预检通过都不能替代对具体草稿的确认。

## 结果回查

`vidiq_social_post_status` 传 `postId` 和目标 `publicationId`，按 `next` 处理。

| 状态 | 动作 |
|---|---|
| `draft` / `refused` | 尚未提交或未通过。核对问题，修复原草稿。 |
| `submitted` / `inProgress` | 约 10 秒后回查，关注 `stage` 和 `percent`。持续无进展时保留任务 ID、报告处理中，不重新投稿。 |
| `scheduled` / 有 `waitingUntil` | 报告实际计划时间或限流等待时间。无需持续轮询。 |
| `failed` / `cancelled` / `reconciliationRequired` | 核对 `failureReason` 和频道实际落库状态，查清前停止重试。 |
| `completed` | 记录 `postUrl` 和 `platformPostId`，继续核对 YouTube 端。 |

用 `vidiq_user_videos` 指定 `channelId`、`privacyStatus` 数组和 `search`，按视频 ID 匹配，必要时翻页。检查 `uploadStatus`、标题、标签、实际可见性、排期与缩略图。自定义封面可能被拒但视频仍成功。公开查询搜不到私享视频时不能推断失败。简介、独立字幕、章节显示和封面内容等工具未返回的信息，需在有权限的 Studio 中核对或标为未核验。草稿回显不能证明线上简介完整。回报时列出实际完成项、视频链接、可见性和未完成项。

## 修改已有视频

- `vidiq_update_video` 必传 `channelId`、`videoId`。例如已获准将指定视频公开，仅追加 `"privacyStatus":"public"`。按需传 `title`、`description` 或完整 `tags` 列表。留空描述或空列表会清空原值。已有私享视频定时公开使用 `privacyStatus:"private"` 和 UTC `publishAt`，先确认适用资格。
- `vidiq_update_video_thumbnail` 传两项 ID 及 `thumbnail`（HTTPS 或合规的 PNG/JPEG data URI）或 `thumbnailFile` 附件，二选一。不要传新草稿的 `thumbnailImageId`。
- 只对明确选定的视频和值执行变更。当前工具说明中，YouTube 草稿和新稿提交为 0 积分，`vidiq_user_videos`、修改视频和更换缩略图各为 5 积分/次。使用前核对实时费用和用户授权，避免重复消耗。完成后按上述流程回查，不重新上传成片。
