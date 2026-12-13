# Changelog

## 1.0.7 — 2026-12-13

- 没有微博现成 GIF 时，把原片用 ffmpeg 转成 GIF 再发（palettegen / paletteuse 两遍），文字说明和 GIF 还是同一条消息
- 按原片体积选起步档位（360 / 320 / 280 / 240 宽），转出来超过 `gif_max_mb` 自动降档重转，仍超才回落发原视频
- 转码失败（没装 ffmpeg 等）自动回落原视频，不再中断整条消息

## 1.0.6 — 2026-12-13

- 说明里的作品 / 原画改用 sakugabot 记录的中文标签名，不再依赖本地译名库（第一次搬运也能出正确中文名）
- 集数认 `#35 (CAD: …)`、`#09 (BD)` 这类来源写法
- QQ 官方通道视频消息不显示 content：改为「说明一条 + 视频一条」，并先回一句「正在搬原片（30–60 秒）」占位
- 开箱默认值修正：`proxy` 默认留空直连（原来写死 127.0.0.1:7897，新用户没代理会全挂）；`admin_users`、`daily_push_platform` 默认留空
- 定时推送平台留空时自动挑第一个 qq_official 实例，找不到就不启动并提示
- 没装 ffmpeg 时不再发坏图，改成发说明 + 原链接
## 1.0.4 — 2026-12-07

- 与 twitter 插件协同：表记推文不再被 twitter 插件重复翻译（twitter 侧调用 `credits._looks_like_staff` 判定后跳过），群里只发一条
- 表记仍保持单段中文格式（中文职位 + 汉字人名，罗马字名括号内附英文），不拆成「原文/中文」两段

## 1.0.3 — 2026-12-07

表记：X 推文里的人名真正对上号（不再靠「先搜作品条目再翻人」）。

- **改走 KeyFrame 的「查人名」接口**：`/api/search/?q=&type=staff` 拿规范 `anilist_id`，再调
  `/api/person/show.php?id=<id>&type=person` 取人员详情；前缀 id 的坑（`Invalid ID format`）绕开了。
- **名字匹配四级**：精确 → 词序无关 → 单候选按姓 → 宽松拼写（Yuuko/Yuko）；结果落
  `people_cache.json`，重复查询不再联网。
- **只替换带汉字的名字**：韩文、纯罗马字（Dae-Yeol Park、Allen Lin、Chris）保留原文，避免中英混排更难读。
- **职位词表扩充**：OP 作监 / ED 作监 / 演出 / 二原 / 色彩设计 / 美术监督 等英文写法。
- 表记推文里没命中作品时，也会逐个查人名（页脚标注收录人数）。


## 1.0.2 — 2026-12-07

按群里实测反馈修的两处问题，外加「怎么让机器人一直在」的落地说明：

- **修**：群白名单没命中时插件完全静默（连日志都没有），排查时像是「插件没装」。现在会打一条日志，直接告诉你当前群的 id、以及该把它填进 `groups`（或留空=所有群）。
- **修**：文字说明和媒体原来分成两条消息发。现在统一**一条消息**（官方机器人 `msg_type=7` 的 `content` 就是说明，会显示在媒体上方），和以前的搬运机器人观感一致。
- **改**：说明改用「作品 / 集数 / 原画 / 来源 / 编号」五行排版，优先查本地译名库（`work:` / `artist:`）；来源只显示短站点名，不再贴长网址。
- **新增**：`scripts/astrbot-autostart.ps1`（Windows 登录自启计划任务，支持 `-Status` / `-Remove` / `-StartNow`）与 `scripts/astrbot.service`（Linux systemd 模板）。
- **文档**：README 增加「让机器人 24 小时在线」一节，说明关机/注销/关掉 AstrBot 会同时停掉所有插件，以及自启与常驻主机的做法。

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
