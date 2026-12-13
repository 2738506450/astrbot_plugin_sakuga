"""作画搬运（Sakugabooru）——官方机器人核心能力移植到 AstrBot。

从 nonebot_plugin_sakuga_official / sakuga_relay 的「链接识别 → 取帖 → 下媒体 → 发送」
这条核心链路里抽出来的 AstrBot 版本：不依赖 nonebot，直接读 Sakugabooru 的 post.json，
媒体按平台能力交给 AstrBot 的 Image / Video 组件发送（qq_official 适配器会先上传再发
msg_type=7 的媒体消息）。
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import re
from urllib.parse import urlparse
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.message_components import Image, Plain, Video
from astrbot.api.star import Context, Star, StarTools, register
import sys as _sys

_PLUGIN_DIR = str(Path(__file__).resolve().parent)
if _PLUGIN_DIR not in _sys.path:
    _sys.path.insert(0, _PLUGIN_DIR)
try:
    import credits  # noqa: E402
    import importlib as _importlib

    credits = _importlib.reload(credits)  # 插件重载时同步刷新子模块
except Exception:  # noqa: BLE001
    credits = None

BASE = "https://www.sakugabooru.com"
POST_URL = BASE + "/post.json"
POST_PAGE = BASE + "/post/show/{}"
TZ = timezone(timedelta(hours=8))
LINK = re.compile(r"https?://(?:www\.)?sakugabooru\.com/post/show/([1-9][0-9]*)", re.I)
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
VIDEO_EXTS = {"mp4", "m4v", "mov"}
CONVERT_EXTS = {"webm"}  # gif 直接当图片发，不再转 mp4 视频
_LEGACY_NAMES_DB = r"C:\Users\tuger27\Documents\Codex\2026-10-16\q\outputs\sakuga-qq\data\shared-sakugabot-names.sqlite3"


def _default_names_db() -> str:
    """译名库默认位置：插件 data/names.sqlite3（存在旧搬运 bot 的共享库时沿用）。"""
    if Path(_LEGACY_NAMES_DB).exists():
        return _LEGACY_NAMES_DB
    try:
        base = Path(StarTools.get_data_dir("astrbot_plugin_sakuga"))
    except Exception:  # noqa: BLE001
        base = Path(__file__).resolve().parent / "data"
    return str(base / "names.sqlite3")

HELP = """作画搬运（Sakugabooru）用法：
 /作画 搜索 标签1 标签2      按标签找作画
 /作画 随机 [标签]           随机抽一条
 /作画 发送 234223           按编号取媒体
 /作画 查 234223             看帖子详情（分数/标签/译名）
 /作画 排行 [日|周] [日期]   看热门榜（默认昨天日榜）
 /作画 表记 <作品> [集数]    查制作人员表（中文名）
 /作画 表记 <x链接>         把推文里的英文表记逐条对照 KeyFrame 翻成汉字名
   ·群里直接贴 X 表记链接也会自动翻（无需命令）
 /作画 译名 阿部望           反查译名库
 /作画 译名来源 原画 nozomu_abe  看译名依据
 /作画 最近                  本群最近搬运
 /作画 停发 / 继续发          暂停/恢复本群搬运（群管）
 /作画 状态                  搬运运行状态
 /作画 推送 / 推送测试        每日推送配置 / 立刻测试
 /作画 帮助                  看这份说明
直接贴帖子链接即可自动转投媒体。
"""


class SakugaClient:
    def __init__(self, proxy: str | None, max_mb: int, timeout: float = 30.0,
                 names_db: str | None = None):
        self.max_bytes = max(1, max_mb) * 1024 * 1024
        self.timeout = timeout
        self.proxy = proxy or None
        self.names_db = names_db or None
        self._names: dict[str, str] | None = None
        self._client: httpx.AsyncClient | None = None

    async def client(self) -> httpx.AsyncClient:
        if self._client is None:
            kwargs: dict = {
                "timeout": httpx.Timeout(self.timeout),
                "follow_redirects": True,
                "trust_env": False,
                "headers": {"User-Agent": USER_AGENT, "Referer": BASE + "/"},
            }
            if self.proxy:
                kwargs["proxy"] = self.proxy
            self._client = httpx.AsyncClient(**kwargs)
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def post(self, post_id: int) -> dict | None:
        rows = await self.search(f"id:{post_id}", 1)
        return rows[0] if rows else None

    @staticmethod
    def _fix_name(text: str) -> str:
        for enc in ("gbk", "shift_jis"):
            try:
                return text.encode("latin-1").decode(enc)
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
        return text

    def _load_names(self) -> dict[str, str]:
        """把 sakugabot 的译名库读成 {中文名: sakugabooru 标签}。"""
        if self._names is not None:
            return self._names
        table: dict[str, str] = {}
        if self.names_db and Path(self.names_db).exists():
            try:
                import sqlite3

                con = sqlite3.connect(self.names_db)
                for key, _checked, payload in con.execute("SELECT key, checked, payload FROM curated_names"):
                    if ":" not in key:
                        continue
                    kind, tag = key.split(":", 1)
                    if kind not in ("artist", "work"):
                        continue
                    try:
                        names = json.loads(payload).get("names") or []
                    except (ValueError, AttributeError):
                        continue
                    for name in names:
                        name = self._fix_name(str(name)).strip()
                        if name:
                            table.setdefault(name, tag.replace(" ", "_"))
                con.close()
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[sakuga] 译名库读取失败: {exc}")
        self._names = table
        return table

    def resolve(self, query: str) -> str:
        """中文名先查译名库，英文（含空格）先当单个标签试。"""
        text = query.strip()
        if not text:
            return text
        if any(ord(ch) > 127 for ch in text):
            table = self._load_names()
            for name, tag in table.items():
                if text == name or text in name:
                    return tag
            return text
        return text.replace(" ", "_")

    async def search(self, tags: str, limit: int = 5) -> list[dict]:
        client = await self.client()
        tag_text = self.resolve(tags)
        resp = await client.get(POST_URL, params={"tags": tag_text, "limit": max(1, limit)})
        resp.raise_for_status()
        data = resp.json()
        rows = [row for row in data if isinstance(row, dict)][: max(1, limit)]
        if not rows and " " in tags.strip():
            resp = await client.get(POST_URL, params={"tags": tags.strip(), "limit": max(1, limit)})
            resp.raise_for_status()
            rows = [row for row in resp.json() if isinstance(row, dict)][: max(1, limit)]
        return rows

    async def random(self, tags: str = "") -> dict | None:
        client = await self.client()
        query = ((self.resolve(tags) + " order:random") if tags.strip() else "order:random")
        resp = await client.get(POST_URL, params={"tags": query, "limit": 1})
        resp.raise_for_status()
        rows = [row for row in resp.json() if isinstance(row, dict)][:1]
        return rows[0] if rows else None

    async def ranking(self, kind: str, when: datetime) -> list[dict]:
        """按日/周抓 Sakugabooru 热门榜（网站页面里的 Post.register JSON）。"""
        client = await self.client()
        path = "/post/popular_by_" + ("week" if kind == "week" else "day")
        resp = await client.get(
            BASE + path,
            params={"day": when.day, "month": when.month, "year": when.year},
        )
        resp.raise_for_status()
        rows: dict[int, dict] = {}
        decoder = json.JSONDecoder()
        for match in re.finditer(r"Post\.register\(\s*", resp.text):
            try:
                row, _ = decoder.raw_decode(resp.text[match.end():])
            except ValueError:
                continue
            if isinstance(row, dict) and isinstance(row.get("id"), int) and isinstance(row.get("score"), int):
                rows.setdefault(row["id"], {"id": row["id"], "score": row["score"]})
        return sorted(rows.values(), key=lambda r: r["score"], reverse=True)

    async def download(self, url: str, suffix: str) -> Path:
        client = await self.client()
        fd, name = tempfile.mkstemp(prefix="sakuga-", suffix="." + (suffix or "bin"))
        path = Path(name)
        total = 0
        with open(fd, "wb") as fh:
            async with client.stream("GET", url) as resp:
                resp.raise_for_status()
                async for chunk in resp.aiter_bytes(1 << 16):
                    total += len(chunk)
                    if total > self.max_bytes:
                        raise ValueError(f"媒体超过 {self.max_bytes // 1024 // 1024}MB 上限")
                    fh.write(chunk)
        return path


_GIF_PRESETS = ((360, 10), (320, 8), (280, 6), (240, 5))


def _gif_presets_for(size: float) -> tuple[tuple[int, int], ...]:
    """原片越大，起步档位越低，省掉「先转一版超限再降档」的等待。"""
    if size <= 10 * 1024 * 1024:
        return _GIF_PRESETS
    if size <= 30 * 1024 * 1024:
        return _GIF_PRESETS[1:]
    return _GIF_PRESETS[2:]


def _ffmpeg_to_gif(src: Path, dst: Path, width: int, fps: int, ffmpeg: str) -> Path | None:
    """把视频转成 GIF：palettegen/paletteuse 两遍，按 (宽, fps) 档位压缩。"""
    exe = shutil.which(ffmpeg) or ffmpeg
    if not exe:
        return None
    palette = dst.with_suffix(".palette.png")
    vf = f"fps={fps},scale={width}:-1:flags=lanczos"
    try:
        subprocess.run(
            [exe, "-y", "-loglevel", "error", "-i", str(src),
             "-vf", vf + ",palettegen=stats_mode=diff", str(palette)],
            check=True, timeout=180, capture_output=True,
        )
        subprocess.run(
            [exe, "-y", "-loglevel", "error", "-i", str(src), "-i", str(palette),
             "-lavfi", vf + "[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=3",
             "-loop", "0", str(dst)],
            check=True, timeout=180, capture_output=True,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[sakuga] 视频转 GIF 失败: {exc}")
        return None
    finally:
        try:
            palette.unlink(missing_ok=True)
        except OSError:
            pass
    return dst if dst.exists() and dst.stat().st_size > 0 else None


def _ffmpeg_to_mp4(src: Path, ffmpeg: str) -> Path | None:
    exe = shutil.which(ffmpeg) or ffmpeg
    if not exe:
        return None
    dst = src.with_suffix(".mp4")
    try:
        subprocess.run(
            [exe, "-y", "-loglevel", "error", "-i", str(src),
             "-movflags", "faststart", "-pix_fmt", "yuv420p",
             "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", str(dst)],
            check=True, timeout=120, capture_output=True,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[sakuga] ffmpeg 转码失败: {exc}")
        return None
    return dst if dst.exists() and dst.stat().st_size > 0 else None



_SB_CACHE: dict[int, tuple[float, dict]] = {}


async def _sb_fetch(pid, proxy: str | None = None) -> dict | None:
    """取 sakugabot.pw 的稿件记录（含中文标签名）；同一条帖子 5 分钟内只请求一次。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    cached = _SB_CACHE.get(pid)
    if cached and time.time() - cached[0] < 300:
        return cached[1]
    headers = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
        "Accept": "application/json, */*",
    }
    try:
        async with httpx.AsyncClient(trust_env=False, headers=headers, timeout=12,
                                     proxy=proxy, follow_redirects=True) as client:
            resp = await client.get(f"https://sakugabot.pw/api/posts/{pid}/")
            if resp.status_code != 200 or len(resp.content) > 2 * 1024 * 1024:
                return None
            meta = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.info(f"[sakuga] #{pid} 取 sakugabot 记录失败: {exc}")
        return None
    if not isinstance(meta, dict) or meta.get("id") != pid:
        return None
    if len(_SB_CACHE) > 200:
        _SB_CACHE.clear()
    _SB_CACHE[pid] = (time.time(), meta)
    return meta


async def _weibo_gif(post: dict, limit: float, proxy: str | None = None,
                     meta: dict | None = None) -> bytes | None:
    """取这条稿子在微博上已经发过的 GIF（sakugabot.pw 记录），不发原视频转码。"""
    pid = post.get("id")
    if not pid:
        return None
    headers = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
        "Accept": "application/json, */*",
    }
    if meta is None:
        meta = await _sb_fetch(pid, proxy)
    if not meta:
        return None
    try:
        async with httpx.AsyncClient(trust_env=False, headers=headers, timeout=12,
                                     proxy=proxy, follow_redirects=True) as client:
            url = str((meta.get("weibo") or {}).get("img_url") or "")
            parsed = urlparse(url)
            if (parsed.scheme not in ("http", "https")
                    or not re.fullmatch(r"wx[1-4]\.sinaimg\.cn", parsed.hostname or "")
                    or not re.fullmatch(r"/large/[A-Za-z0-9]+\.gif", parsed.path)
                    or parsed.query):
                return None
            async with client.stream("GET", "https://" + parsed.hostname + parsed.path,
                                     headers={"Referer": "https://weibo.com/"},
                                     timeout=25) as stream:
                if stream.status_code != 200:
                    return None
                data = bytearray()
                async for block in stream.aiter_bytes(65536):
                    data.extend(block)
                    if len(data) > limit:
                        return None
    except Exception as exc:  # noqa: BLE001
        logger.info(f"[sakuga] #{pid} 微博 GIF 获取失败: {exc}")
        return None
    if len(data) < 10 or bytes(data[:4]) != b"GIF8":
        return None
    return bytes(data)

_NAMES_DB_PATH: str | None = None        # 由插件实例注入，供模块级 _caption 读译名库
_CN_CACHE: dict[str, dict[str, dict[str, str]]] = {}

# 这些标签是「画法/属性」，不当作作品名
_TAG_NOISE = {
    "animated", "animation", "character_acting", "effects", "effect", "smears", "hair",
    "performance", "layout", "production_materials", "cgi", "creatures", "fighting",
    "running", "impact_frames", "background_animation", "sakuga", "web", "illustration",
    "3d_background", "debris", "explosions", "lighting", "camera", "mixed_media",
}


def _fix_text(text: str) -> str:
    for enc in ("gbk", "shift_jis"):
        try:
            return text.encode("latin-1").decode(enc)
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return text


def _cn_map() -> dict[str, dict[str, str]]:
    """读 sakugabot 译名库，返回 {kind: {标签: 中文名}}（kind 为 work / artist）。"""
    path = _NAMES_DB_PATH or ""
    if path in _CN_CACHE:
        return _CN_CACHE[path]
    out: dict[str, dict[str, str]] = {"work": {}, "artist": {}}
    try:
        if path and Path(path).exists():
            import sqlite3

            con = sqlite3.connect(path)
            for key, _checked, payload in con.execute("SELECT key, checked, payload FROM curated_names"):
                kind, _, tag = key.partition(":")
                if kind not in out or not tag:
                    continue
                try:
                    names = json.loads(payload).get("names") or []
                except (ValueError, AttributeError):
                    continue
                cn = ""
                for name in names:
                    name = _fix_text(str(name)).strip()
                    if name:
                        cn = cn or name
                if cn:
                    out[kind].setdefault(_norm_tag(tag), cn)
            con.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[sakuga] 译名库读取失败: {exc}")
    _CN_CACHE[path] = out
    return out


def _norm_tag(tag: str) -> str:
    """标签比对键：小写、非字母数字一律压成单个下划线（ranma_1/2 与 ranma 1 2 视为同一个）。"""
    return re.sub(r"[^a-z0-9]+", "_", str(tag).lower()).strip("_")


def _pretty(tag: str) -> str:
    return tag.replace("_", " ").strip()


def _pick_work(tags: list[str], cn: dict[str, dict[str, str]]) -> str:
    works = cn.get("work") or {}
    artists = cn.get("artist") or {}
    for tag in tags:                                   # 1) 译名库直接命中（含 ranma_1/2 这类写法）
        if _norm_tag(tag) in works:
            return works[_norm_tag(tag)]
    for tag in tags:                                   # 2) 去掉 (2024) 这类年份再查
        base = _norm_tag(re.sub(r"_?\(\d{4}\)$", "", tag))
        if base and base in works:
            return works[base]
    for tag in tags:                                   # 3) 版面里最像作品名的标签（排除画师/画法）
        base = re.sub(r"_?\(\d{4}\)$", "", tag).strip("_")
        if base and base not in _TAG_NOISE and len(base) > 2 and _norm_tag(tag) not in artists:
            return _pretty(base)
    return ""


def _pick_artists(tags: list[str], cn: dict[str, dict[str, str]]) -> list[str]:
    artists = cn.get("artist") or {}
    return [artists[_norm_tag(tag)] for tag in tags if _norm_tag(tag) in artists]


_EP_TAG = re.compile(r"(?:^|_)ep(?:isode)?_?(\d{1,4})(?:_|$)", re.I)


def _episode(tags: list[str], source: str) -> str:
    """集数：优先标签里的 ep/episode_XX，其次纯数字来源（如 #09）。"""
    for tag in tags:
        hit = _EP_TAG.search(tag)
        if hit:
            return str(int(hit.group(1)))
    head = re.match(r"^#?\s*(\d{1,4})(?:\D|$)", source.strip())
    if head:
        return str(int(head.group(1)))
    plain = source.lstrip("#").strip()
    if re.fullmatch(r"\d{1,4}", plain):
        return str(int(plain))
    return ""


def _source_label(source: str) -> str:
    """来源栏目只放短标签，网址只保留站点名，避免刷屏。"""
    text = source.strip()
    if not text:
        return ""
    if "://" in text:
        host = re.sub(r"^https?://", "", text).split("/")[0].lower()
        if "bilibili" in host:
            return "B站"
        if "weibo" in host:
            return "微博"
        if "youtube" in host or "youtu.be" in host:
            return "YouTube"
        if "twitter" in host or "x.com" in host:
            return "X"
        return host.removeprefix("www.")
    return text if len(text) <= 24 else text[:24] + "…"


def _sb_names(meta: dict | None) -> tuple[str, list[str]]:
    """从 sakugabot 记录里拿（作品, 画师）中文名：type=3 作品、type=1 画师。"""
    work = ""
    artists: list[str] = []
    for tag in (meta or {}).get("tags") or []:
        if not isinstance(tag, dict):
            continue
        name = str(tag.get("main_name") or "").strip()
        if not name:
            continue
        if tag.get("type") == 3 and not work and "(2024)" not in name:
            work = name
        elif tag.get("type") == 1:
            artists.append(name)
    return work, artists


def _caption(post: dict, note: str = "", meta: dict | None = None) -> str:
    """按「作品 / 集数 / 原画 / 来源 / 编号」排版，和搬运机器人的老样式一致。"""
    tags = str(post.get("tags") or "").split()
    cn = _cn_map()
    source = str(post.get("source") or "").strip()
    lines = []
    sb_work, sb_artists = _sb_names(meta)
    work = sb_work or _pick_work(tags, cn)
    if work:
        lines.append(f"作品：{work}")
    episode = _episode(tags, source)
    if episode:
        lines.append(f"集数：{episode}")
    artists = sb_artists or _pick_artists(tags, cn)
    if artists:
        lines.append("原画：" + "、".join(dict.fromkeys(artists)))
    label = _source_label(source)
    if label:
        lines.append(f"来源：{label}")
    lines.append(f"编号：#{post.get('id')}")
    return "\n".join(lines)


@register("astrbot_plugin_sakuga", "辽阔", "Sakugabooru 作画搬运（核心移植版）", "1.0.7",
          "https://github.com/2738506450/astrbot_plugin_sakuga")
class SakugaPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.client = SakugaClient(
            str(config.get("proxy") or "") or None,
            int(config.get("max_mb", 25) or 25),
            names_db=str(config.get("names_db") or "")
            or (_default_names_db() if Path(_default_names_db()).exists() else None),
        )
        global _NAMES_DB_PATH
        _NAMES_DB_PATH = self.client.names_db
        # (群, 帖子号) -> 最近一次发送时间，防止「命令 + 链接」两条规则重复发同一帖
        self._recent: dict[tuple[str, int], float] = {}
        self._warned_groups: set[str] = set()
        self._daily_task: asyncio.Task | None = None
        self._auto_task: asyncio.Task | None = None
        try:
            self._ensure_daily()
            self._ensure_auto()
        except RuntimeError:
            pass  # 没有运行中的事件循环，等第一条消息时再起

    async def terminate(self) -> None:
        await self.client.close()

    def _allowed(self, event: AstrMessageEvent) -> bool:
        return self._group_allowed(event)

    def _group_allowed(self, event: AstrMessageEvent) -> bool:
        """群白名单：配置了 groups 就只在这些群里干活（私聊放行）。"""
        allowed = [str(g) for g in (self.config.get("groups") or [])]
        if not allowed:
            return True
        if event.is_private_chat():
            return True
        gid = str(event.get_group_id() or "")
        if gid in allowed:
            return True
        if gid not in self._warned_groups:
            self._warned_groups.add(gid)
            logger.info(
                f"[sakuga] 群 {gid} 不在白名单 groups 里，已忽略（umo={event.unified_msg_origin}）。"
                f"要在本群启用，把 {gid} 加进插件配置的 groups；留空则所有群生效。"
            )
        return False

    async def _send_with_caption(self, event: AstrMessageEvent, caption: str, component) -> None:
        """文字说明在上、媒体在下。QQ 官方通道的视频消息不显示 content，视频拆成「文字 + 视频」两条。"""
        if isinstance(component, Video):
            await event.send(MessageChain([Plain(caption)]))
            await event.send(MessageChain([component]))
            return
        await event.send(MessageChain([Plain(caption), component]))

    async def _deliver(self, event: AstrMessageEvent, post: dict, note: str = "") -> bool:
        key = (str(event.get_group_id() or event.unified_msg_origin), int(post.get("id") or 0))
        now = time.monotonic()
        if key in self._recent and now - self._recent[key] < 180:
            logger.info(f"[sakuga] 跳过重复的 #{key[1]}")
            return True
        self._recent = {k: v for k, v in self._recent.items() if now - v < 600}
        self._recent[key] = now
        ext = str(post.get("file_ext") or "").lower()
        url = post.get("file_url") or post.get("sample_url") or post.get("preview_url")
        pid = post.get("id")
        if not url:
            await event.send(MessageChain([Plain("这条帖子没有可发送的媒体：\n" + _caption(post))]))
            return True
        limit = float(self.config.get("gif_max_mb", 10) or 10) * 1024 * 1024
        proxy = self.config.get("proxy") or None
        ffmpeg = str(self.config.get("ffmpeg") or "ffmpeg")
        meta = await _sb_fetch(pid, proxy)

        # 1) 微博已经发过 GIF：直接搬
        gif = await _weibo_gif(post, limit, proxy, meta)
        if gif:
            try:
                await self._send_with_caption(event, _caption(post, note, meta), Image.fromBytes(gif))
                self._remember_recent(str(event.get_group_id() or ""), post)
                logger.info(f"[sakuga] #{pid} 已发微博 GIF ({len(gif) / 1048576:.1f}MB)")
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[sakuga] #{pid} 微博 GIF 发送失败，改发原片: {exc}")

        # 2) 没有现成 GIF：把原片转成 GIF（超过 gif_max_mb 就降档，再不行才发视频）
        path = None
        made: list[Path] = []
        is_video = ext in VIDEO_EXTS or ext in CONVERT_EXTS
        if is_video:
            hint = "正在把原片转成 GIF（约 20–90 秒，超过限额会自动降清晰度）…" if bool(self.config.get("gif_enabled", True)) \
                else "正在搬原片（约 30–60 秒）…"
            try:
                await event.send(MessageChain([Plain(f"#{pid} 没有现成的 GIF，{hint}")]))
            except Exception:  # noqa: BLE001
                pass
        try:
            path = await self.client.download(url, ext)
            component = None
            if is_video:
                source = path
                if ext in CONVERT_EXTS:
                    converted = await asyncio.to_thread(_ffmpeg_to_mp4, path, ffmpeg)
                    if converted is not None:
                        made.append(converted)
                        source = converted
                if bool(self.config.get("gif_enabled", True)):
                    for width, fps in _gif_presets_for(source.stat().st_size):
                        out = await asyncio.to_thread(
                            _ffmpeg_to_gif, source, path.with_suffix(f".w{width}.gif"), width, fps, ffmpeg)
                        if out is None:
                            continue
                        made.append(out)
                        if out.stat().st_size <= limit:
                            await self._send_with_caption(
                                event, _caption(post, note, meta), Image.fromFileSystem(str(out)))
                            self._remember_recent(str(event.get_group_id() or ""), post)
                            logger.info(
                                f"[sakuga] #{pid} 已发转码 GIF {width}px/{fps}fps "
                                f"({out.stat().st_size / 1048576:.1f}MB)")
                            return True
                        logger.info(f"[sakuga] #{pid} GIF {width}px 有 {out.stat().st_size / 1048576:.1f}MB，降档重试")
                component = Video.fromFileSystem(str(source))
                try:
                    await event.send(MessageChain([Plain("GIF 转出来超过限额，下面发原片：")]))
                except Exception:  # noqa: BLE001
                    pass
            if component is None:
                component = Image.fromFileSystem(str(path))
            await self._send_with_caption(event, _caption(post, note, meta), component)
            self._remember_recent(str(event.get_group_id() or ""), post)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[sakuga] 发送 #{pid} 失败: {exc}")
            await event.send(MessageChain([Plain(f"#{pid} 发送失败：{exc}")]))
            return True
        finally:
            for p in [path, *made]:
                try:
                    if p and p.exists():
                        p.unlink()
                except OSError:
                    pass

    @filter.command("作画")
    async def sakuga(self, event: AstrMessageEvent):
        if not self._group_allowed(event):
            return
        if not self._allowed(event):
            return
        try:
            self._ensure_daily()
            self._ensure_auto()
        except RuntimeError:
            pass
        text = event.get_message_str().strip().lstrip("/").strip()
        parts = text.split(maxsplit=2)
        sub = parts[1].strip() if len(parts) > 1 else ""
        arg = parts[2].strip() if len(parts) > 2 else ""
        if sub in ("", "帮助", "help", "说明"):
            yield event.plain_result(HELP)
            return
        if sub in ("搜索", "搜", "search", "找"):
            if not arg:
                yield event.plain_result("用法：/作画 搜索 标签1 标签2")
                return
            try:
                rows = await self.client.search(arg, int(self.config.get("result_limit", 5) or 5))
            except Exception as exc:  # noqa: BLE001
                yield event.plain_result(f"搜索失败：{exc}")
                return
            if not rows:
                yield event.plain_result(f"没有找到「{arg}」相关的作画。")
                return
            lines = [f"「{arg}」找到 {len(rows)} 条："]
            for row in rows:
                lines.append(f"#{row.get('id')}  {str(row.get('tags') or '')[:60]}…")
            lines.append("用 /作画 发送 编号 取媒体")
            yield event.plain_result("\n".join(lines))
            return
        if sub in ("随机", "random"):
            try:
                post = await self.client.random(arg)
            except Exception as exc:  # noqa: BLE001
                yield event.plain_result(f"随机失败：{exc}")
                return
            if not post:
                yield event.plain_result("没抽到内容，换个标签试试。")
                return
            await self._deliver(event, post, note="随机抽取")
            return
        if sub in ("排行", "排行榜", "热榜", "ranking"):
            kind = "week" if ("周" in arg or arg.lower().startswith("week")) else "day"
            target = None
            match = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", arg)
            if match:
                target = datetime(
                    int(match.group(1)), int(match.group(2)), int(match.group(3)), tzinfo=TZ
                )
            if target is None:
                today = datetime.now(TZ)
                target = (today - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            try:
                rows = await self.client.ranking(kind, target)
            except Exception as exc:  # noqa: BLE001
                yield event.plain_result(f"排行榜获取失败：{exc}")
                return
            if not rows:
                yield event.plain_result("这个时间段没有上榜数据。")
                return
            label = "周榜" if kind == "week" else "日榜"
            lines = [f"🏆 Sakugabooru {target:%Y-%m-%d} {label} Top {min(10, len(rows))}"]
            for index, row in enumerate(rows[:10], 1):
                lines.append(f"{index}. #{row['id']}  {row['score']} 分  {POST_PAGE.format(row['id'])}")
            lines.append("用 /作画 发送 编号 取媒体")
            yield event.plain_result("\n".join(lines))
            return
        if sub in ("表记", "staff", "credit", "制作人员"):
            if not arg:
                yield event.plain_result("用法：/作画 表记 naruto        看主创表记\n/作画 表记 naruto 133    指定集数（AniList 只有主创，按集需 KeyFrame）")
                return
            episode = ""
            match = re.search(r"(?:#|第)?\s*(\d{1,4})\s*(?:集|话|話)?\s*$", arg)
            if match and match.start() > 0:
                episode = match.group(1)
                arg = arg[: match.start()].strip(" #·,，")
            if not arg:
                yield event.plain_result("用法：/作画 表记 naruto [集数]")
                return
            yield event.plain_result("📋 正在查表记…（首次要过 Cloudflare 挑战，约 10–40 秒）")
            try:
                if credits is None:
                    raise RuntimeError("表记模块没加载起来")
                if credits.X_RE.search(arg):
                    blocks = await credits.tweet_staff(arg, profile=str(self._kf_profile()))
                    if not blocks:
                        raise RuntimeError("这条推文里没找到可翻译的表记")
                else:
                    blocks = await credits.staff_report(arg, episode, profile=str(self._kf_profile()))
            except Exception as exc:  # noqa: BLE001
                yield event.plain_result(f"表记查询失败：{exc}")
                return
            for block in blocks:
                yield event.plain_result(block)
            return
        if sub in ("发送", "编号", "send", "发"):
            match = re.fullmatch(r"#?(\d{1,10})", arg)
            if not match:
                yield event.plain_result("用法：/作画 发送 234223")
                return
            try:
                post = await self.client.post(int(match.group(1)))
            except Exception as exc:  # noqa: BLE001
                yield event.plain_result(f"查询失败：{exc}")
                return
            if not post:
                yield event.plain_result(f"找不到编号 {match.group(1)} 的帖子。")
                return
            await self._deliver(event, post)
            return
        if sub in ("推送", "推送状态", "定时推送"):
            match, groups, platform = self._daily_cfg()
            if not match:
                yield event.plain_result("定时推送未开启。在插件配置里把「每日推送时间」设成 HH:MM（如 09:00）即可。")
                return
            yield event.plain_result(
                f"⏰ 每日推送 {match.group(1).zfill(2)}:{match.group(2)}\n"
                f"平台：{platform}\n目标群：{', '.join(groups) or '（未配置）'}\n"
                f"标签：{str(self.config.get('daily_push_tags') or '').strip() or '（不限，随机高赞）'}"
            )
            return
        if sub in ("推送测试", "testpush"):
            await self._daily_push(only_umo=event.unified_msg_origin,
                                   only_gid=str(event.get_group_id() or ""))
            return
        if sub in ("查", "详情", "info"):
            match = re.fullmatch(r"#?(\d{1,10})", arg)
            if not match:
                yield event.plain_result("用法：/作画 查 234223")
                return
            try:
                post = await self.client.post(int(match.group(1)))
            except Exception as exc:  # noqa: BLE001
                yield event.plain_result(f"查询失败：{exc}")
                return
            if not post:
                yield event.plain_result(f"找不到编号 {match.group(1)} 的帖子。")
                return
            lines = [f"#{post.get('id')}　分数 {post.get('score')}",
                     f"标签：{post.get('tags') or '（无）'}",
                     f"链接：{POST_PAGE.format(post.get('id'))}"]
            names = self._names_for_tags(str(post.get("tags") or ""))
            if names:
                lines.insert(1, "译名：" + "；".join(names[:6]))
            yield event.plain_result("\n".join(lines))
            return
        if sub in ("译名", "trans"):
            if not arg:
                yield event.plain_result("用法：/作画 译名 阿部望  或  /作画 译名 nozomu_abe")
                return
            rows = self._names_search(arg)
            if not rows:
                yield event.plain_result(f"译名库里没有「{arg}」的记录。")
                return
            lines = [f"「{arg}」相关译名 {len(rows)} 条："]
            for kind, tag, name in rows[:12]:
                lines.append(f"{'作品' if kind == 'work' else '原画'}　{tag} → {name}")
            yield event.plain_result("\n".join(lines))
            return
        if sub in ("译名来源", "来源"):
            match = re.fullmatch(r"(作品|原画)\s+(.{1,120})", arg)
            if not match:
                yield event.plain_result("用法：/作画 译名来源 原画 nozomu_abe")
                return
            kind = "work" if match.group(1) == "作品" else "artist"
            tag = match.group(2).strip()
            row = self._names_record(kind, tag)
            if not row:
                yield event.plain_result(f"暂无「{tag}」的已核实译名。")
                return
            names = "、".join(row.get("names") or []) or row.get("selected") or "（无）"
            yield event.plain_result(f"{tag} → {names}\n依据：{row.get('source') or '译名库'}")
            return
        if sub in ("最近", "最近搬运"):
            rows = self._recent_list(str(event.get_group_id() or ""))
            if not rows:
                yield event.plain_result("这个群还没有搬运记录。")
                return
            lines = ["最近搬运："]
            for row in rows[-10:]:
                lines.append(f"#{row['id']}　{time.strftime('%m-%d %H:%M', time.localtime(row['t']))}")
            yield event.plain_result("\n".join(lines))
            return
        if sub in ("状态", "status"):
            state = self._state()
            gid = str(event.get_group_id() or "")
            muted = bool((state.get("muted") or {}).get(gid))
            tags = [str(t) for t in (self.config.get("auto_tags") or [])]
            yield event.plain_result(
                f"作画搬运状态\n本群停发：{'是' if muted else '否'}\n"
                f"自动搬运标签：{', '.join(tags) or '（未开启）'}\n"
                f"自动搬运间隔：{int(self.config.get('auto_interval', 30) or 30)} 分钟\n"
                f"本群最近搬运：{len(self._recent_list(gid))} 条\n"
                f"累计去重：{len(state.get('seen') or [])} 帖")
            return
        if sub in ("停发", "暂停"):
            if not self._group_admin(event):
                yield event.plain_result("只有群主/管理员能停发。")
                return
            state = self._state()
            state.setdefault("muted", {})[str(event.get_group_id() or "")] = True
            self._save_state(state)
            yield event.plain_result("本群已停发：自动搬运和链接转投都会暂停，/作画 继续发 恢复。")
            return
        if sub in ("继续发", "恢复"):
            if not self._group_admin(event):
                yield event.plain_result("只有群主/管理员能恢复。")
                return
            state = self._state()
            (state.get("muted") or {}).pop(str(event.get_group_id() or ""), None)
            self._save_state(state)
            yield event.plain_result("本群已恢复搬运。")
            return
        if sub in ("重试", "retry"):
            match = re.fullmatch(r"#?(\d{1,10})", arg)
            if not match:
                yield event.plain_result("用法：/作画 重试 234223")
                return
            try:
                post = await self.client.post(int(match.group(1)))
            except Exception as exc:  # noqa: BLE001
                yield event.plain_result(f"查询失败：{exc}")
                return
            if not post:
                yield event.plain_result("找不到这个编号。")
                return
            self._recent.pop((str(event.get_group_id() or ""), int(post.get("id") or 0)), None)
            await self._deliver(event, post, note="重试补发")
            return
        yield event.plain_result(f"不认识的子命令「{sub}」。\n\n" + HELP)

    @filter.regex(LINK)
    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_link(self, event: AstrMessageEvent):
        if not self._group_allowed(event):
            return
        if self._is_muted(str(event.get_group_id() or "")):
            return
        text = event.get_message_str()
        # 命令消息、帮助文本里的示例链接、以及别的机器人贴的说明都不要触发
        if "/作画" in text or len(text) > 300:
            return
        match = LINK.search(text)
        rest = LINK.sub("", text).strip()
        if len(rest) > 12:  # 只接受「基本只发了一个链接」的消息，避免对别人的说明文字重复搬运
            return
        if not match:
            return
        post_id = int(match.group(1))
        started = time.monotonic()
        try:
            post = await self.client.post(post_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[sakuga] 取帖 #{post_id} 失败: {exc}")
            return
        if not post:
            return
        logger.info(f"[sakuga] 链接 #{post_id} 取帖 {time.monotonic() - started:.1f}s")
        await self._deliver(event, post, note="链接转投")

    # ---------------- X 推文表记自动翻译 ----------------

    @filter.regex(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/[A-Za-z0-9_]+/status/\d{6,25}")
    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_x_staff(self, event: AstrMessageEvent):
        """群里出现 X 链接且推文正文是英文表记时，逐条对照 KeyFrame 翻成人名。"""
        if credits is None or credits is None:
            return
        if not self._allowed(event) or not self._group_allowed(event):
            return
        text = event.get_message_str() or ""
        if "/作画" in text:
            return
        match = credits.X_RE.search(text)
        if not match:
            return
        try:
            tweet = await asyncio.to_thread(credits._fetch_tweet, match.group(0))
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[sakuga] 取推文失败: {exc}")
            return
        body = (tweet or {}).get("text") or ""
        if not body or not credits._looks_like_staff(body):
            return
        yield event.plain_result("🧾 这是表记推文，正在逐条对照 KeyFrame 翻译…")
        try:
            blocks = await credits.tweet_staff(match.group(0), profile=str(self._kf_profile()))
        except Exception as exc:  # noqa: BLE001
            yield event.plain_result(f"表记翻译失败：{exc}")
            return
        if not blocks:
            return
        for block in blocks:
            yield event.plain_result(block)
        event.stop_event()

    # ---------------- 每日定时推送（qq_official 群主动消息） ----------------

    @staticmethod
    def _kf_profile() -> Path:
        """KeyFrame 专用的持久化 Chrome profile（保留 Cloudflare 通过后的 cookie）。"""
        try:
            base = StarTools.get_data_dir("astrbot_plugin_sakuga")
        except Exception:  # noqa: BLE001
            base = Path(os.environ.get("TEMP", ".")) / "sakuga-kf"
        return Path(base) / "kf-chrome"

    def _push_platform(self) -> str:
        """定时推送用哪个平台实例：配置优先；留空就自动挑第一个 qq_official。"""
        configured = str(self.config.get("daily_push_platform") or "").strip()
        if configured:
            return configured
        try:
            for inst in self.context.platform_manager.get_insts():
                meta = inst.meta()
                if getattr(meta, "name", "") == "qq_official":
                    return str(meta.id)
        except Exception:  # noqa: BLE001
            pass
        return ""

    def _daily_cfg(self):
        import re as _re
        raw = str(self.config.get("daily_push_time") or "").strip()
        match = _re.fullmatch(r"(\d{1,2}):(\d{2})", raw)
        groups = [str(g) for g in (self.config.get("daily_push_groups") or [])]
        if not groups:
            groups = [str(g) for g in (self.config.get("groups") or [])]
        platform = self._push_platform()
        return match, groups, platform

    def _ensure_daily(self) -> None:
        match, groups, platform = self._daily_cfg()
        if not match or not groups:
            return
        if not platform:
            logger.warning("[sakuga] 定时推送没找到可用的 qq_official 平台实例，先不启动")
            return
        if self._daily_task is None or self._daily_task.done():
            self._daily_task = asyncio.create_task(self._daily_loop())

    async def _daily_loop(self) -> None:
        while True:
            match, groups, _platform = self._daily_cfg()
            if not match or not groups:
                logger.info("[sakuga] 定时推送未配置，任务结束")
                return
            hour, minute = int(match.group(1)), int(match.group(2))
            now = datetime.now(TZ)
            target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            wait = (target - now).total_seconds()
            logger.info(f"[sakuga] 下次定时推送 {target:%Y-%m-%d %H:%M}（{wait / 60:.0f} 分钟后）")
            try:
                await asyncio.sleep(wait)
            except asyncio.CancelledError:
                return
            try:
                await self._daily_push()
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[sakuga] 定时推送失败: {exc}")

    async def _daily_push(self, only_umo: str | None = None, only_gid: str | None = None) -> None:
        match, groups, platform = self._daily_cfg()
        if only_umo is None and (not match or not groups):
            logger.info("[sakuga] 定时推送未配置，跳过")
            return
        tags = str(self.config.get("daily_push_tags") or "").strip()
        try:
            post = await self.client.random(tags)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[sakuga] 定时推送抽帖失败: {exc}")
            return
        if not post:
            logger.warning("[sakuga] 定时推送没抽到帖子")
            return
        inst = self.context.get_platform_inst(platform)
        if only_umo is not None:
            targets = [(only_umo, only_gid or "")]
        else:
            targets = [(f"{platform}:GroupMessage:{gid}", gid) for gid in groups]
        for umo, gid in targets:
            try:
                if inst is not None and gid and hasattr(inst, "remember_session_scene"):
                    inst.remember_session_scene(gid, "group")
            except Exception:  # noqa: BLE001
                pass

            async def sender(chain, _umo=umo):
                await self.context.send_message(_umo, chain)

            # QQ 官方机器人只有在群里刚有互动时才能主动发消息，失败就等下一句
            retries = max(1, int(self.config.get("daily_push_retries", 6) or 6))
            interval = max(30, int(self.config.get("daily_push_retry_seconds", 300) or 300))
            for attempt in range(1, retries + 1):
                ok = await self._daily_deliver(f"daily:{umo}:{post.get('id')}:{attempt}", post, "每日推送", sender)
                if ok:
                    break
                if attempt < retries:
                    logger.info(f"[sakuga] 定时推送第 {attempt}/{retries} 次未送达，{interval}s 后重试（等群里有人说话）")
                    await asyncio.sleep(interval)
            await asyncio.sleep(2)

    async def _daily_deliver(self, key, post, note, sender) -> bool:
        now = time.monotonic()
        if key in self._recent and now - self._recent[key] < 180:
            return True
        self._recent = {k: v for k, v in self._recent.items() if now - v < 600}
        self._recent[key] = now
        ext = str(post.get("file_ext") or "").lower()
        url = post.get("file_url") or post.get("sample_url") or post.get("preview_url")
        if not url or not bool(self.config.get("daily_push_media", True)):
            # 文字模式：官方机器人群主动消息带媒体时上传会被拒
            caption = _caption(post, note)
            if url:
                caption += "\n（点链接看原片）"
            await sender(MessageChain([Plain(caption)]))
            return True
        limit = float(self.config.get("gif_max_mb", 10) or 10) * 1024 * 1024
        gif = await _weibo_gif(post, limit, self.config.get("proxy") or None)
        if gif:
            try:
                await sender(MessageChain([Plain(_caption(post, note)), Image.fromBytes(gif)]))
                logger.info(f"[sakuga] 定时推送 #{post.get('id')} 微博 GIF "
                            f"({len(gif) / 1048576:.1f}MB)")
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[sakuga] 定时推送 #{post.get('id')} 微博 GIF 失败，改发原片: {exc}")
        path = None
        try:
            path = await self.client.download(url, ext)
            component = None
            if ext in VIDEO_EXTS:
                component = Video.fromFileSystem(str(path))
            elif ext in CONVERT_EXTS:
                converted = await asyncio.to_thread(
                    _ffmpeg_to_mp4, path, str(self.config.get("ffmpeg") or "ffmpeg"))
                if converted is not None:
                    component = Video.fromFileSystem(str(converted))
            if component is None:
                if ext in CONVERT_EXTS:
                    await event.send(MessageChain([Plain(
                        _caption(post, note, meta)
                        + "\n（这段原片是 webm，本机没装 ffmpeg 转不了 mp4，先给原链接）\n"
                        + str(post.get("file_url") or ""))]))
                    self._remember_recent(str(event.get_group_id() or ""), post)
                    return True
                component = Image.fromFileSystem(str(path))
            await sender(MessageChain([Plain(_caption(post, note)), component]))
            logger.info(f"[sakuga] 定时推送 #{post.get('id')} 完成")
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[sakuga] 定时推送 #{post.get('id')} 失败: {exc}")
            return False
        finally:
            for item in (path, path.with_suffix(".mp4") if path else None):
                try:
                    if item and item.exists():
                        item.unlink()
                except OSError:
                    pass

    # ---------------- 状态 / 译名 / 自动搬运 ----------------

    def _state_path(self) -> Path:
        """状态文件放在 AstrBot 的 data/plugin_data/<plugin_name>/ 下。"""
        try:
            base = Path(StarTools.get_data_dir("astrbot_plugin_sakuga"))
        except Exception:  # noqa: BLE001
            base = Path(__file__).resolve().parent / "data"
        base.mkdir(parents=True, exist_ok=True)
        return base / "state.json"

    def _state(self) -> dict:
        try:
            return json.loads(self._state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_state(self, state: dict) -> None:
        try:
            state["seen"] = list(state.get("seen") or [])[-1500:]
            self._state_path().write_text(
                json.dumps(state, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            logger.warning(f"[sakuga] 状态保存失败: {exc}")

    def _is_muted(self, group_id: str) -> bool:
        return bool((self._state().get("muted") or {}).get(str(group_id)))

    def _group_admin(self, event: AstrMessageEvent) -> bool:
        try:
            if event.is_admin():
                return True
        except Exception:  # noqa: BLE001
            pass
        role = str(getattr(event, "role", "") or "")
        if role in ("admin", "owner"):
            return True
        admins = [str(u) for u in (self.config.get("admin_users") or [])]
        return str(event.get_sender_id()) in admins

    def _names_conn(self):
        db = str(self.config.get("names_db") or "") or _default_names_db()
        if not Path(db).exists():
            return None
        try:
            return sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=3)
        except sqlite3.Error:
            return None

    def _names_search(self, text: str) -> list[tuple[str, str, str]]:
        con = self._names_conn()
        if con is None:
            return []
        key = text.strip().lower().replace(" ", "_")
        out: list[tuple[str, str, str]] = []
        try:
            rows = con.execute(
                "SELECT key, payload FROM curated_names WHERE key LIKE ? OR payload LIKE ? LIMIT 40",
                (f"%{text.strip().lower()}%", f"%{text.strip()}%"),
            ).fetchall()
            for keyname, payload in rows:
                kind, _, tag = str(keyname).partition(":")
                try:
                    data = json.loads(payload)
                except ValueError:
                    continue
                if tag.replace("_", " ") == text.strip().lower():
                    out.insert(0, (kind, tag, data.get("selected") or "、".join(data.get("names") or [])))
                else:
                    out.append((kind, tag, data.get("selected") or "、".join(data.get("names") or [])))
        except sqlite3.Error:
            pass
        finally:
            con.close()
        return out

    def _names_record(self, kind: str, tag: str) -> dict | None:
        con = self._names_conn()
        if con is None:
            return None
        try:
            row = con.execute(
                "SELECT payload FROM curated_names WHERE key = ?",
                (f"{kind}:{tag.strip().lower().replace('_', ' ')}",),
            ).fetchone()
            return json.loads(row[0]) if row else None
        except (sqlite3.Error, ValueError):
            return None
        finally:
            con.close()

    def _names_for_tags(self, tags: str) -> list[str]:
        out = []
        for tag in tags.split():
            if not tag.isascii():
                continue
            record = self._names_record("artist", tag)
            if record:
                name = record.get("selected") or "、".join(record.get("names") or [])
                if name:
                    out.append(f"{tag} → {name}")
        return out

    def _recent_list(self, group_id: str) -> list[dict]:
        return list((self._state().get("recent") or {}).get(str(group_id)) or [])

    def _remember_recent(self, group_id: str, post: dict) -> None:
        if not group_id:
            return
        state = self._state()
        rows = list((state.get("recent") or {}).get(str(group_id)) or [])
        rows.append({"id": int(post.get("id") or 0), "t": int(time.time()),
                     "score": post.get("score")})
        state.setdefault("recent", {})[str(group_id)] = rows[-30:]
        self._save_state(state)

    def _ensure_auto(self) -> None:
        if getattr(self, "_auto_task", None) is None or self._auto_task.done():
            self._auto_task = asyncio.create_task(self._auto_loop())

    async def _auto_loop(self) -> None:
        while True:
            interval = max(5, int(self.config.get("auto_interval", 30) or 30))
            try:
                await asyncio.sleep(interval * 60)
            except asyncio.CancelledError:
                return
            try:
                await self._auto_run()
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[sakuga] 自动搬运失败: {exc}")

    async def _auto_run(self) -> None:
        tags = [str(t).strip() for t in (self.config.get("auto_tags") or []) if str(t).strip()]
        if not tags:
            return
        groups = [str(g) for g in (self.config.get("auto_groups") or [])] or [
            str(g) for g in (self.config.get("groups") or [])]
        if not groups:
            return
        platform = self._push_platform()
        per_run = max(1, int(self.config.get("auto_per_run", 2) or 2))
        posts = await self.client.search(" ".join(tags), limit=max(8, per_run * 3))
        if not posts:
            return
        state = self._state()
        seen = set(state.get("seen") or [])
        fresh = [p for p in posts if int(p.get("id") or 0) not in seen]
        if not fresh:
            return
        fresh = sorted(fresh, key=lambda p: int(p.get("id") or 0))[:per_run]
        inst = self.context.get_platform_inst(platform)
        for post in fresh:
            for gid in groups:
                if self._is_muted(gid):
                    continue
                umo = f"{platform}:GroupMessage:{gid}"
                try:
                    if inst is not None and hasattr(inst, "remember_session_scene"):
                        inst.remember_session_scene(gid, "group")
                except Exception:  # noqa: BLE001
                    pass

                async def sender(chain, _umo=umo):
                    await self.context.send_message(_umo, chain)

                for attempt in range(1, 4):
                    ok = await self._daily_deliver(
                        f"auto:{umo}:{post.get('id')}:{attempt}", post, "自动搬运", sender)
                    if ok:
                        break
                    await asyncio.sleep(180)
            seen.add(int(post.get("id") or 0))
        state = self._state()
        state["seen"] = list(seen)
        self._save_state(state)
        logger.info(f"[sakuga] 自动搬运完成，新增 {len(fresh)} 帖")

