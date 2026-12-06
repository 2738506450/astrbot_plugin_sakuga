# Changelog


## 1.0.1 — 2026-12-06

按插件市场审核意见修订（1.0.0 未通过审核）：

- 日志统一改用 `from astrbot.api import logger`，不再自建 `logging.getLogger`
- `tweet_staff` 的同步推文抓取改走 `asyncio.to_thread`，不再阻塞事件循环
- 运行状态 `state.json` 改存 `data/plugin_data/astrbot_plugin_sakuga/`（`StarTools.get_data_dir`）

## 1.0.0 — 2026-12-06

首个公开版本：把自制搬运机器人（nano / sakuga official）的核心能力移植到 AstrBot。

### 新增
- **链接自动转投**：识别 `sakugabooru.com/post/show/<id>`，取帖、下载媒体、发送（含 180s 去重，避免命令与链接两条规则重复发送）。
- **微博 GIF 优先**：先从 sakugabot 取该稿在微博上已发布的 GIF，体积超限或没有时回落 Sakugabooru 原片；webm 用 ffmpeg 转 mp4。
- **命令**：`搜索 / 随机 / 发送 / 查 / 排行 / 表记 / 译名 / 译名来源 / 最近 / 停发 / 继续发 / 状态 / 推送 / 推送测试 / 帮助`。
- **排行榜**：`/作画 排行 [日|周] [日期]`，解析 Sakugabooru 的 popular_by_day/week 页面。
- **表记查询**：KeyFrame Staff List 逐集表记（职位中文 + 汉字人名 + 工作室分组），失败回落 AniList 主创表。
- **推文表记翻译**：群里贴英文表记推文，逐条对照 KeyFrame 译成汉字，不让大模型自由发挥。
- **译名库反查**：本地 sakugabot 译名表（romaji ↔ 汉字），搜索时自动把中文名换成标签。
- **群白名单 / 群管停发 / 最近搬运 / 状态**。
- **可选项**：每日定时推送（官方机器人群主动消息受限，默认关闭）、标签自动搬运、推送失败重试补发。

### 适配
- `qq_official`：媒体先上传再以 `msg_type=7` 发送，文字走 markdown；`user_id` 为每群独立的 `member_openid`。
- `aiocqhttp`：媒体直发。
- 表记功能通过离屏真实 Chrome（CDP）过 Cloudflare 挑战，profile 会持久化复用 cookie；跨平台探测 Chrome/Edge 路径。

### 已知限制
- QQ 官方机器人的群主动消息只在群刚活跃的窗口内可用。
- KeyFrame 表记受 Cloudflare 保护，首次查询较慢，无图形环境时退化为 AniList 主创表。
