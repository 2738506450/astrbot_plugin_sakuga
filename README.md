# 作画搬运 · Sakugabooru（AstrBot 插件）

[![AstrBot](https://img.shields.io/badge/AstrBot-%E2%89%A54.10-5B8DEF)](https://astrbot.app)
[![version](https://img.shields.io/badge/version-1.0.0-2EA043)](CHANGELOG.md)
[![license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

在 QQ 群里丢一个 [Sakugabooru](https://www.sakugabooru.com) 链接，机器人直接把那段作画搬过来（优先发微博上已发布的 GIF，拿不到再发原片），配上作品 / 集数 / 原画 / 标签的中文说明。

还可以查热门榜、按标签搜索、随机抽卡，甚至把一张英文「制作人员表记」推文**逐条对照 KeyFrame 翻成汉字人名**。

> 本项目是把自制搬运机器人（nano / sakuga official，基于 NoneBot）的核心能力重写并移植到 AstrBot 的版本：不再依赖 NoneBot，不需要反向 WS，直接用 AstrBot 的平台适配器发消息。

---

## 功能

| 功能 | 说明 |
| --- | --- |
| 🔗 链接自动转投 | 群里出现 `sakugabooru.com/post/show/<编号>` 链接，自动取帖并发送媒体 |
| 🎞️ 微博 GIF 优先 | 认得的稿件先取微博上已发布的 GIF（体积小、加载快），拿不到才发 Sakugabooru 原片 |
| 🔍 标签搜索 / 随机 | `/作画 搜索 阿部望`、`/作画 随机 fate/grand_order` |
| 🏆 排行榜 | `/作画 排行`（日榜 / 周榜 / 指定日期） |
| 📋 表记查询 | `/作画 表记 naruto 133`：KeyFrame Staff List 的逐集表记，职位与名字都翻成中文 |
| 🧾 推文表记翻译 | 群里直接贴一张英文表记的 X 推文，自动按 KeyFrame 数据逐条对照翻成汉字人名 |
| 🈶 译名反查 | `/作画 译名 阿部望`、`/作画 译名来源 原画 nozomu_abe` |
| 🛡️ 群白名单 | 只允许指定群响应，其它群完全静默 |
| 🔇 停发 / 恢复 | 群主或管理员可临时关掉本群的自动搬运 |
| ⏰ 每日推送（可选） | 定时随机搬一条；QQ 官方机器人主动消息受限，默认关闭 |
| ♻️ 标签自动搬运（可选） | 每隔 N 分钟检查指定标签的新稿并自动转发 |

## 命令

```
/作画 搜索 标签1 标签2      按标签找作画（支持中文译名自动转标签）
/作画 随机 [标签]           随机抽一条
/作画 发送 234223           按编号取媒体
/作画 查 234223             看帖子详情（分数/标签/译名）
/作画 排行 [日|周] [日期]   看热门榜（默认昨天日榜）
/作画 表记 <作品> [集数]    查制作人员表（中文名）
/作画 表记 <x链接>          把推文里的英文表记逐条对照 KeyFrame 翻成汉字名
/作画 译名 阿部望           反查译名库
/作画 译名来源 原画 nozomu_abe  看译名依据
/作画 最近                  本群最近搬运
/作画 停发 / 继续发          暂停 / 恢复本群搬运（群管）
/作画 状态                  搬运运行状态
/作画 推送 / 推送测试        每日推送配置 / 立刻测试
/作画 帮助                  看这份说明
```

- **不需要命令也能用**：直接贴 Sakugabooru 帖子链接即可自动转投；直接贴 X 表记推文链接会自动翻译。
- 命令前缀跟随 AstrBot 的 `wake_prefix`（默认 `/`，群里可以先 @ 机器人再发命令）。

## 安装

### 从插件市场

AstrBot WebUI → 插件 → 插件市场，搜索「作画」或「Sakugabooru」安装即可。

### 手动

```bash
cd <AstrBot>/data/plugins
git clone https://github.com/2738506450/astrbot_plugin_sakuga.git
```

装完在 WebUI 里重载插件（或重启 AstrBot）。

### 依赖

- **ffmpeg**（可选）：把 webm 原片转成 mp4 发送，没有时只发图片 / GIF。
- **Chrome 或 Edge**（表记功能需要）：KeyFrame 站点有 Cloudflare 人机验证，只有真实浏览器窗口能过；插件会自动探测路径，也可在配置里手动指定。
- 网络：Sakugabooru 在部分网络环境需要代理，配置项 `proxy` 支持 `http://127.0.0.1:7890` 这种写法，留空=直连。

## 配置

在 AstrBot WebUI → 插件 → 作画搬运 · Sakugabooru → 设置 里修改。

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `proxy` | `http://127.0.0.1:7897` | 访问 Sakugabooru / 下载媒体用的代理，留空直连 |
| `groups` | `[]` | 群白名单（群号或官方机器人 group_openid），留空=所有群都响应 |
| `max_mb` | `25` | 单个媒体大小上限（MB） |
| `result_limit` | `5` | 搜索默认返回条数 |
| `gif_enabled` | `true` | 优先发微博上已发布的 GIF |
| `gif_max_mb` | `10` | 微博 GIF 体积上限（MB），超过改发原片 |
| `ffmpeg` | `ffmpeg` | ffmpeg 可执行文件路径 |
| `daily_push_time` | `""` | 每日推送时间 `HH:MM`，留空关闭 |
| `daily_push_groups` | `[]` | 每日推送目标群（官方机器人填 group_openid） |
| `daily_push_platform` | `official_1905991828` | 每日推送使用的平台 ID |
| `daily_push_media` | `true` | 每日推送是否带媒体 |
| `daily_push_tags` | `""` | 每日推送的随机标签过滤 |
| `daily_push_retries` / `daily_push_retry_seconds` | `6` / `300` | 推送失败后的重试次数与间隔（等群里有人说话再补发） |
| `auto_tags` | `[]` | 自动搬运的标签，留空关闭 |
| `auto_interval` | `30` | 自动搬运检查间隔（分钟） |
| `auto_groups` | `[]` | 自动搬运目标群，留空用 `groups` |
| `auto_per_run` | `2` | 每次最多搬几条 |
| `names_db` | `""` | 译名库路径，留空用插件 `data/names.sqlite3` |
| `admin_users` | `["31B0FC…"]` | 允许停发/恢复的用户 ID（官方机器人填 member_openid） |

## 表记功能（重点）

`/作画 表记 naruto 133` 会：

1. 在 [KeyFrame Staff List](https://keyframe-staff-list.com) 搜索作品，取对应集数的表记（脚本 / 分镜 / 演出 / 总作监 / 作监 / 原画 / 二原 / 动画检查 / 摄影 / 3DCG …）；
2. 日文职位翻成中文（総作画監督→总作监，第二原画→二原，色指定・検査→色指定·检查 …）；
3. 人名统一成汉字（KeyFrame 本身给的就是汉字名），工作室分组单独列出，例如 `原画（Andraft Inc）：…`；
4. 拿不到 KeyFrame 数据时退回 [AniList](https://anilist.co) 的**主创**表记，并明确标注数据源。

群里直接贴一张英文表记推文（形如 `CAD Robert Satou` 一行一个职位），插件会把推文里每一行逐条对照 KeyFrame 已收录的人名翻成汉字，输出“中文职位：汉字名（English）”的对照表，不会让大模型自由发挥。

**注意**：KeyFrame 有 Cloudflare 人机验证，第一次查询需要启动一个离屏 Chrome 过验证（10–40 秒），之后会复用同一份浏览器 profile 里的 cookie，秒出结果。跑在没有图形界面的服务器上时，表记功能会退化到 AniList 主创表。

## 让机器人 24 小时在线（重要）

AstrBot 就是跑在这台电脑上的一个进程：**关掉 AstrBot、注销、关机，机器人立刻离线**，群里再怎么 @ 也不会有任何插件响应（包括本插件）。这不是插件的问题，任何 AstrBot 插件都一样。

想让它在群里「一直在」，实际上要解决两件事：

**1）开机后自动启动**（免得每次手动点图标）

Windows 直接用仓库里的脚本给你建一个「登录时自启」的计划任务：

```powershell
# 装自启（会自动探测 AstrBot 安装路径，也可以 -Exe 指定）
powershell -ExecutionPolicy Bypass -File .\scripts\astrbot-autostart.ps1 -StartNow

# 看状态 / 卸载
powershell -ExecutionPolicy Bypass -File .\scripts\astrbot-autostart.ps1 -Status
powershell -ExecutionPolicy Bypass -File .\scripts\astrbot-autostart.ps1 -Remove
```

Linux / 服务器用 `scripts/astrbot.service`（systemd 模板，`Restart=always`，`systemctl enable` 后开机自启）。

**2）机器别关机**

计划任务只解决「开机后自动拉起」。真要 7x24，得有一台不关机的机器：

- 旧笔记本 / 迷你主机装 Windows 或 Linux，电源设置里关掉睡眠；
- 或者云服务器（1 核 2G 即可，注意官方机器人要求公网可达的网络环境）；
- 笔记本长期插电时，把「合盖不休眠」也一并设好。

顺带提醒：如果用的是 **QQ 官方机器人**，即使 AstrBot 一直在线，它的**群主动消息**也有额度限制（见「已知限制」），本插件的每日推送默认就是关的。

## 平台支持

- **qq_official**（QQ 官方机器人）：已验证。媒体走上传 + `msg_type=7`，文字走 markdown；群主动推送受官方额度限制。
- **aiocqhttp**（OneBot / NapCat 等）：支持，媒体直发。

## 已知限制

- QQ 官方机器人的**群主动消息**只在群刚活跃的窗口内发得出去，静默几分钟后会被拒绝，所以「每日定时推送」默认关闭；打开后请配合 `daily_push_retries` 等群里有人说话再补发。
- 官方机器人的 `user_id` 是每个群独立的 `member_openid`，群管权限配置需要按群填写（或把机器人设为群管理员）。
- 表记功能依赖真实浏览器与 Cloudflare 放行，属于“尽力而为”，失败会明确告诉你失败了而不是瞎编。
- 微博 GIF 数据来自第三方聚合接口，部分老稿件没有对应 GIF，会自动退回原片。

## 数据来源与致谢

- 作画数据：[Sakugabooru](https://www.sakugabooru.com)（`post.json`）
- 表记：[KeyFrame Staff List](https://keyframe-staff-list.com)、[AniList](https://anilist.co)
- 微博 GIF：[sakugabot](https://sakugabot.pw)
- 译名库：自建 sakugabot 译名表（romaji ↔ 汉字）
- 推文：FxTwitter API

## License

[MIT](LICENSE)
