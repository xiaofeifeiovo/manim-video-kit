# MCP 配置指南

本工作流仅在 **YouTube 发布**环节强依赖 MCP；配音/ASR 走 Python SDK（`dashscope`），B 站投稿走本地 CLI（`biliup`）。

---

## 1. 必选（若需投稿 YouTube）：vidIQ MCP

[`youtube-publish`](../.claude/skills/youtube-publish/SKILL.md) 通过 **vidIQ 官方远程 MCP**（`https://mcp.vidiq.com/mcp`，OAuth 认证）完成频道校验、本地视频/封面导入、创建草稿、确认后提交/定时与线上回查。完整调用规范见 [vidiq-mcp-reference.md](../.claude/skills/youtube-publish/references/vidiq-mcp-reference.md)。

### 常见 AI 编码客户端接入命令

- **Claude Code**：
  ```bash
  claude mcp add --transport http vidiq https://mcp.vidiq.com/mcp
  claude mcp login vidiq
  claude mcp get vidiq
  ```
- **OpenAI Codex CLI**：
  ```bash
  codex mcp add vidiq --url https://mcp.vidiq.com/mcp
  codex mcp login vidiq
  codex mcp list
  ```
- **Antigravity CLI (`agy`)**：
  在交互界面通过 `/mcp` 添加 `https://mcp.vidiq.com/mcp` 并完成 `vidiq → Authenticate`，用 `agy mcp list` 验证状态。

> 远程无浏览器服务器上登录时，各客户端支持 `--no-browser`（或展示一次性 OAuth URL），在本地浏览器授权后再把回调地址交回原客户端即可。切勿跨客户端拷贝或泄露 OAuth 凭证文件。

### 工作流中用到的主要 vidIQ MCP 工具

| 阶段 | 工具名 | 用途 |
| :--- | :--- | :--- |
| 频道核验 | `vidiq_social_account_list` / `vidiq_user_channels` | 核对目标 YouTube `platformAccountId` 与发布权限 |
| 素材导入 | `vidiq_video_upload` / `vidiq_upload_image` | 获取签名上传地址并将本地 MP4/PNG 导入素材库 |
| 草稿管理 | `vidiq_social_post_draft_create` / `_update` / `_get` | 组装标题、简介（含章节）、标签、分类、封面与可见性 |
| 发布与回查 | `vidiq_social_post_publish` / `_status` / `vidiq_user_videos` | 人工确认后提交并追踪异步状态、核对落库字段 |
| 已有视频修改 | `vidiq_update_video` / `vidiq_update_video_thumbnail` | 私享转公开、改标题/简介/标签或换封面 |

---

## 2. 可选扩展 MCP（供 `youtube` 策划与包装 Skill 使用）

通过 `bash scripts/install_skills.sh` 安装第三方 `youtube` Skill 后，以下两项 MCP 为**可选增强**（未配置时自动降级，不影响主流程）：

1. **DataForSEO MCP**：用于 YouTube SERP 竞品检索、关键词搜索量与趋势分析；未配置时自动降级为 Web Search 或人工调研。
2. **NanoBanana MCP**：用于 AI 生成封面图备选方案；本流水线默认更推荐使用 `packaging/cover.py`（SVG + `rsvg-convert`）或 `manim -s` 精准渲染数学公式与图表封面，以保证符号零错乱。
