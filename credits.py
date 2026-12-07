"""表记（staff credits）查询：KeyFrame Staff List 按集表记 + AniList 主创表记兜底。

KeyFrame 全站挂在 Cloudflare Managed Challenge 后面：
- httpx / curl / headless Chrome 一律拿到「请稍候…」；
- 真实窗口的 Chrome（离屏）能过，但 profile 中毒后会一直卡在挑战页，
  所以失败时删掉 profile 重来一次。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import quote

try:  # AstrBot 运行时统一使用框架 logger
    from astrbot.api import logger
except ImportError:  # pragma: no cover - 离线单测 / 命令行预览时没有 AstrBot
    class _OfflineLogger:
        """离线环境用的空 logger（不引入 logging 模块）。"""

        def debug(self, *args, **kwargs):
            return None

        info = warning = warn = error = exception = debug

    logger = _OfflineLogger()

import aiohttp
import httpx

KF_BASE = "https://keyframe-staff-list.com"
KF_SEARCH = KF_BASE + "/api/stafflists/all.v2.php?q={q}&page=1&includeFilters=1"
# 站内「查人名」专用接口（前端 SearchComponent / 人员页用的就是这两个）
KF_SEARCH_STAFF = KF_BASE + "/api/search/?q={q}&type=staff"
KF_PERSON = KF_BASE + "/api/person/show.php?id={id}&type=person"
ANILIST = "https://graphql.anilist.co"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36")
CHROME_CANDIDATES = [
    # Windows
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    # macOS
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    # Linux
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/microsoft-edge",
]
CHROME_NAMES = (
    "chrome", "chrome.exe", "google-chrome", "google-chrome-stable",
    "chromium", "chromium-browser", "msedge", "msedge.exe", "microsoft-edge",
)

ROLE_ZH = {
    "監督": "监督", "総監督": "总监督", "副監督": "副监督",
    "絵コンテ": "分镜", "絵コンテ協力": "分镜协力", "演出": "演出",
    "脚本": "脚本", "シリーズ構成": "系列构成", "文芸": "文艺",
    "キャラクターデザイン": "角色设计", "キャラクター原案": "角色原案",
    "メカニックデザイン": "机械设计", "プロップデザイン": "小物设计",
    "作画監督": "作监", "総作画監督": "总作监", "作画監督補佐": "作监补佐",
    "作画監督協力": "作监协力", "アクション作画監督": "动作作监",
    "原画": "原画", "第二原画": "二原", "動画": "动画", "動画チェック": "动画检查",
    "仕上げ": "上色", "デジタル彩色": "数码上色", "色指定・検査": "色指定·检查",
    "仕上げ検査": "上色检查", "色彩設計": "色彩设计",
    "美術監督": "美术监督", "美術": "美术", "背景": "背景", "背景美術": "背景美术",
    "撮影監督": "摄影监督", "撮影": "摄影", "デジタル撮影": "数码摄影",
    "CGエフェクト": "CG特效", "3DCG": "3DCG", "3DCGディレクター": "3DCG导演",
    "編集": "剪辑", "オフライン編集": "离线剪辑", "ビデオ編集": "视频剪辑",
    "音響監督": "音响监督", "音楽": "音乐", "音響効果": "音响效果", "選曲": "选曲",
    "制作進行": "制作进行", "制作デスク": "制作台", "設定制作": "设定制作",
    "アニメーション制作": "动画制作", "制作": "制作", "制作協力": "制作协力",
    "プロデューサー": "制片人", "アニメーションプロデューサー": "动画制片人",
    "原作": "原作", "番組宣伝": "节目宣传", "宣伝": "宣传", "広報": "公关",
    "アフレコ演出": "录音演出", "キャスティング": "选角", "協力": "协力",
    "スーパーバイザー": "监修", "アートディレクター": "美术总监",
    "背景スキャン": "背景扫描", "撮影監督補佐": "摄影监督补佐",
}
ROLE_ZH_EN = {
    "animation director": "作监",
    "opening animation director": "OP 作监",
    "ending animation director": "ED 作监",
    "episode director": "演出",
    "unit director": "演出",
    "2nd key animation": "二原",
    "second key animation": "二原",
    "in-between animation": "动画",
    "inbetween animation": "动画",
    "color design": "色彩设计",
    "character design": "角色设计",
    "mechanical design": "机械设计",
    "prop design": "道具设计",
    "background art": "美术背景",
    "art director": "美术监督",
    "photography director": "摄影监督",
    "sound director": "音响监督",
    "script": "脚本",
    "screenplay": "脚本", "key animation": "原画", "2nd key animation": "二原",
    "in-between animation": "动画", "in-between check": "动画检查",
    "storyboard": "分镜", "episode director": "演出", "unit director": "演出",
    "script": "脚本", "series composition": "系列构成",
    "character design": "角色设计", "mechanical design": "机械设计",
    "art director": "美术监督", "background art": "背景", "color design": "色彩设计",
    "director of photography": "摄影监督", "digital photography": "数码摄影",
    "editing": "剪辑", "offline editing": "离线剪辑", "video editing": "视频剪辑",
    "sound director": "音响监督", "music": "音乐", "production assistant": "制作进行",
    "animation production": "动画制作", "producer": "制片人", "original work": "原作",
    "cg effects": "CG特效", "background art scan": "背景扫描",
    "design manager": "设定制作", "literature": "文艺", "production desk": "制作台",
    "original creator": "原作", "director": "监督", "assistant director": "副监督",
    "chief animation director": "总作监", "animation work": "动画制作",
    "theme song performance": "主题曲演唱", "cast": "声优", "sound": "音响",
    "photography": "摄影", "art design": "美术设计", "prop design": "小物设计",
}
GROUP_ZH = {
    "Main Staff": "主创", "Key Animation": "原画", "2nd Key Animation": "二原",
    "In-Between Animation": "动画", "Finish Animation": "上色",
    "Background Art": "美术", "Photography": "摄影", "Editing": "剪辑",
    "Production": "制作", "Music": "音乐", "Sound": "音响", "Cast": "声优",
    "Theme Song": "主题曲", "Animation Production": "动画制作", "Overview": "总览",
}

_CACHE: dict[str, tuple[float, object]] = {}
_CACHE_TTL = 6 * 3600


def _norm(text: str) -> str:
    return re.sub(r"[^0-9a-z\u3040-\u30ff\u3400-\u9fff]+", "", (text or "").lower())


def find_chrome(explicit: str | None = None) -> str | None:
    if explicit and Path(explicit).exists():
        return explicit
    for path in CHROME_CANDIDATES:
        if Path(path).exists():
            return path
    for name in CHROME_NAMES:
        found = shutil.which(name)
        if found:
            return found
    return None


# ---------------------------------------------------------------- KeyFrame (浏览器)

class _Cdp:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0

    async def call(self, method: str, params: dict | None = None, timeout: float = 60):
        self._id += 1
        mid = self._id
        await self.ws.send_json({"id": mid, "method": method, "params": params or {}})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            msg = await asyncio.wait_for(self.ws.receive_json(), timeout=timeout)
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(str(msg["error"]))
                return msg.get("result", {})
        raise TimeoutError(method)

    async def js(self, expr: str, timeout: float = 60):
        res = await self.call(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True},
            timeout=timeout,
        )
        return res.get("result", {}).get("value")


class _Challenge(Exception):
    pass


class _Browser:
    def __init__(self, chrome: str, profile: str, port: int = 9225):
        self.chrome = chrome
        self.profile = profile
        self.port = port
        self.proc = None

    async def __aenter__(self):
        Path(self.profile).mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            [
                self.chrome,
                f"--remote-debugging-port={self.port}",
                f"--user-data-dir={self.profile}",
                "--no-first-run", "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled",
                "--mute-audio", "--window-position=-32000,-32000",
                "--window-size=1200,900", "about:blank",
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.session = aiohttp.ClientSession()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                async with self.session.get(f"http://127.0.0.1:{self.port}/json/version") as resp:
                    await resp.json()
                    break
            except Exception:  # noqa: BLE001
                await asyncio.sleep(0.3)
        else:
            raise RuntimeError("Chrome 没起来")
        target = await self._new_tab(KF_BASE + "/staff-lists")
        self.ws = await self.session.ws_connect(target["webSocketDebuggerUrl"], max_msg_size=0)
        self.page = _Cdp(self.ws)
        await self.page.call("Page.enable")
        await self.page.call("Runtime.enable")
        return self

    async def _new_tab(self, url: str) -> dict:
        api = f"http://127.0.0.1:{self.port}/json/new?{quote(url, safe='')}"
        async with self.session.put(api) as resp:
            return json.loads(await resp.text())

    async def wait_title(self, timeout: float) -> str:
        deadline = time.monotonic() + timeout
        title = ""
        while time.monotonic() < deadline:
            title = await self.page.js("document.title") or ""
            if title and "请稍候" not in title and "moment" not in title.lower():
                return title
            await asyncio.sleep(1.5)
        raise _Challenge(f"Cloudflare 没过（title={title!r}）")

    async def search(self, query: str) -> list[dict]:
        js = ("(async()=>{const r=await fetch(%s,{credentials:'include'});"
              "return await r.text();})()") % json.dumps(KF_SEARCH.format(q=quote(query)))
        raw = await self.page.js(js, timeout=60)
        if not isinstance(raw, str) or not raw.lstrip().startswith("{"):
            raise _Challenge("搜索接口被拦")
        return (json.loads(raw).get("data") or [])

    async def _json(self, url: str):
        js = ("(async()=>{const r=await fetch(%s,{credentials:'include'});"
              "if(!r.ok)return {__status:r.status};return await r.text();})()") % json.dumps(url)
        raw = await self.page.js(js, timeout=45)
        if isinstance(raw, str) and raw.lstrip().startswith(("{", "[")):
            return json.loads(raw)
        if isinstance(raw, dict) and "__status" in raw:
            return raw
        raise _Challenge("接口被拦")

    async def person(self, ident: str | int) -> dict | None:
        """查 KeyFrame 人员页。

        ident：数字 anilist_id 最稳（搜索接口的 anilist_id 直接传）；"ja:/en:<名字>" 也可以，
        站点会返回 {"redirect": "/person/<id>"}，这里自动跟到数字 id。
        返回 staff 对象，并补上 jobs / studios。
        """
        ident = str(ident or "").strip()
        if not ident:
            return None
        if not ident.isdigit():
            if not ident.startswith(("ja:", "en:")):
                return None
            lang, _, name = ident.partition(":")
            ident = f"{lang}:{name.strip().replace(' ', '+')}"
        data = await self._json(KF_PERSON.format(id=quote(ident, safe=":+%")))
        if isinstance(data, dict) and isinstance(data.get("redirect"), str):
            m = re.search(r"/person/(\d+)", data["redirect"])
            if m:
                data = await self._json(KF_PERSON.format(id=m.group(1)))
        if isinstance(data, dict) and isinstance(data.get("staff"), dict):
            st = dict(data["staff"])
            st["jobs"] = data.get("jobs") or st.get("jobs") or []
            st["studios"] = data.get("studios") or st.get("studios") or {}
            return st
        return None

    async def search_staff(self, query: str) -> list[dict]:
        """按人名搜（返回 {staff:[...], stafflists:[...]} 或纯数组）。"""
        data = await self._json(KF_SEARCH_STAFF.format(q=quote(query)))
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            rows = data.get("staff")
            if isinstance(rows, list):
                return rows
        return []

    async def preload(self, slug: str) -> dict:
        api = f"{KF_BASE}/api/stafflist/?name={quote(slug, safe='')}"
        try:
            raw = await self.page.js(
                "(async()=>{const r=await fetch(%s,{credentials:'include'});return await r.text();})()"
                % json.dumps(api), timeout=60)
            if isinstance(raw, str) and raw.lstrip().startswith("{"):
                data = json.loads(raw)
                if isinstance(data.get("menus"), list) and data["menus"]:
                    return data
        except Exception:  # noqa: BLE001
            pass
        await self.page.call("Page.navigate", {"url": f"{KF_BASE}/staff/{quote(slug)}"})
        await self.wait_title(45)
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            html = await self.page.js("document.documentElement.outerHTML", timeout=90) or ""
            data = parse_preload(html)
            if data is not None:
                return data
            await asyncio.sleep(1.0)
        raise RuntimeError("页面里没找到表记数据")

    async def __aexit__(self, *exc):
        for closer in (self.ws.close, self.session.close):
            try:
                await closer()
            except Exception:  # noqa: BLE001
                pass
        if self.proc is not None:
            self.proc.terminate()
            for _ in range(20):
                if self.proc.poll() is not None:
                    break
                await asyncio.sleep(0.1)
            if self.proc.poll() is None:
                self.proc.kill()


def parse_preload(html: str) -> dict | None:
    marker = "let preloadData = "
    pos = (html or "").find(marker)
    if pos < 0:
        return None
    raw = html[pos + len(marker):]
    depth = 0
    in_str = False
    esc = False
    for index, char in enumerate(raw):
        if in_str:
            if esc:
                esc = False
            elif char == "\\":
                esc = True
            elif char == '"':
                in_str = False
            continue
        if char == '"':
            in_str = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(raw[: index + 1])
                except ValueError:
                    return None
    return None


def pick_entry(rows: list[dict], query: str) -> dict | None:
    if not rows:
        return None
    q = _norm(query)
    best, best_score = None, 0
    for row in rows:
        names = [row.get("title") or "", row.get("native") or ""] + list(row.get("synonyms") or [])
        score = 0
        for name in names:
            n = _norm(name)
            if not n or not q:
                continue
            if n == q:
                score = max(score, 100)
            elif n.startswith(q) or q.startswith(n):
                score = max(score, 70)
            elif q in n:
                score = max(score, 50)
        if score > best_score:
            best, best_score = row, score
    return best if best_score >= 50 else None


def _role(role: dict) -> str:
    original = (role.get("original") or "").strip()
    english = (role.get("name") or "").strip()
    if original:
        for part in re.split(r"[・/／]", original):
            part = part.strip()
            if part in ROLE_ZH:
                return ROLE_ZH[part]
        return ROLE_ZH.get(original, original)
    low = re.sub(r"\s*\(.*?\)\s*$", "", english).lower()
    if low in ROLE_ZH_EN:
        return ROLE_ZH_EN[low]
    for key, value in ROLE_ZH_EN.items():
        if key and key in low:
            return value
    return english or "其他"


def _names(staff: list[dict], limit: int = 80) -> list[str]:
    out, seen = [], set()
    for item in staff or []:
        name = (item.get("ja") or "").strip() or (item.get("en") or "").strip()
        name = name.strip("、")
        if not name or name in seen:
            continue
        seen.add(name)
        out.append(name)
        if len(out) >= limit:
            break
    return out


def render_episode(data: dict, menu: dict) -> list[str]:
    title = data.get("title") or ""
    head = f"📋 表记 · {title} {menu.get('name') or ''}".strip()
    aired = (menu.get("airedDate") or "").strip()
    if aired:
        head += f"（{aired}）"
    lines = [head]
    for credit in menu.get("credits") or []:
        group = GROUP_ZH.get((credit.get("name") or "").strip(), (credit.get("name") or "").strip())
        roles = credit.get("roles") or []
        if not roles:
            continue
        lines.append(f"━━ {group} ━━" if group else "━━")
        for role in roles:
            names = _names(role.get("staff") or [])
            if names:
                lines.append(f"{_role(role)}：{'、'.join(names)}")
    note = (menu.get("note") or "").strip()
    if note:
        lines.append(f"备注：{note[:120]}")
    return lines


def render_overview(data: dict) -> list[str]:
    menus = data.get("menus") or []
    overview = next((m for m in menus if (m.get("name") or "") == "Overview"), None)
    lines = [f"📋 表记 · {data.get('title') or ''}"]
    meta = []
    if data.get("status"):
        meta.append(str(data.get("status")))
    if data.get("comment"):
        meta.append(str(data.get("comment"))[:60])
    if meta:
        lines.append(" · ".join(meta))
    if overview:
        for credit in overview.get("credits") or []:
            group = GROUP_ZH.get((credit.get("name") or "").strip(), (credit.get("name") or "").strip())
            roles = credit.get("roles") or []
            if not roles:
                continue
            lines.append(f"━━ {group} ━━" if group else "━━")
            for role in roles:
                names = _names(role.get("staff") or [], limit=12)
                if names:
                    lines.append(f"{_role(role)}：{'、'.join(names)}")
    episodes = [m.get("name") for m in menus if str(m.get("name") or "").startswith("#")]
    if episodes:
        lines.append(f"共 {len(episodes)} 集有表记（{episodes[0]}–{episodes[-1]}）。")
        lines.append("加集数看某一集，例：/作画 表记 naruto 133")
    return lines


def find_menu(data: dict, episode: str) -> dict | None:
    want = re.sub(r"\D", "", episode or "")
    if not want:
        return None
    want = str(int(want))
    for menu in data.get("menus") or []:
        name = str(menu.get("name") or "").strip()
        if not name.startswith("#"):
            continue
        got = re.sub(r"\D", "", name)
        if got and str(int(got)) == want:
            return menu
    return None


async def _keyframe(query: str, episode: str, profile: str, chrome: str | None,
                    port: int) -> list[str] | None:
    exe = find_chrome(chrome)
    if not exe:
        return None
    for attempt in range(2):
        logger.info("[credits] keyframe attempt %d", attempt)
        if attempt:
            shutil.rmtree(profile, ignore_errors=True)
        try:
            async with _Browser(exe, profile, port=port) as browser:
                await browser.wait_title(20 if attempt == 0 else 45)
                rows = await browser.search(query)
                if not rows:
                    return [f"KeyFrame 上没有找到「{query}」。"]
                entry = pick_entry(rows, query)
                if entry is None:
                    names = "、".join((r.get("title") or "")[:40] for r in rows[:5])
                    return [f"KeyFrame 上没有精确匹配「{query}」。\n接近的：{names}\n可用 /作画 表记 <更完整的标题> 再试。"]
                slug = entry.get("slug")
                if not slug:
                    return None
                key = f"kf:{slug}"
                hit = _CACHE.get(key)
                data = hit[1] if hit and time.monotonic() - hit[0] < _CACHE_TTL else None
                if data is None:
                    data = await browser.preload(slug)
                    _CACHE[key] = (time.monotonic(), data)
                if episode:
                    menu = find_menu(data, episode)
                    if menu is None:
                        eps = [m.get("name") for m in data.get("menus") or []
                               if str(m.get("name") or "").startswith("#")]
                        tail = f"可用 {eps[0]}–{eps[-1]}" if eps else "没有分集数据"
                        return [f"「{data.get('title')}」没有第 {episode} 集的表记（{tail}）。"]
                    return render_episode(data, menu)
                return render_overview(data)
        except _Challenge as exc:
            logger.warning("[credits] keyframe 挑战失败: %s", exc)
            continue
        except Exception as exc:  # noqa: BLE001
            logger.warning("[credits] keyframe 异常: %r", exc)
            if attempt:
                return None
    return None


# ---------------------------------------------------------------- AniList 兜底

QUERY = """
query($search: String) {
  Media(search: $search, type: ANIME) {
    id
    title { native romaji english }
    format seasonYear episodes
    studios(isMain: true) { nodes { name } }
    staff(perPage: 30, sort: RELEVANCE) { edges { role node { name { full native } } } }
  }
}
"""


async def _anilist(query: str) -> list[str] | None:
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0), trust_env=False,
                                 headers={"User-Agent": UA}) as client:
        resp = await client.post(ANILIST, json={"query": QUERY, "variables": {"search": query}})
        if resp.status_code != 200:
            return None
        media = (resp.json().get("data") or {}).get("Media")
    if not media:
        return None
    title = media.get("title") or {}
    name = title.get("native") or title.get("romaji") or title.get("english") or query
    meta = []
    if title.get("romaji") and title["romaji"] != name:
        meta.append(title["romaji"])
    if media.get("seasonYear"):
        meta.append(f"{media['seasonYear']} 年")
    if media.get("episodes"):
        meta.append(f"{media['episodes']} 话")
    studios = [n.get("name") for n in ((media.get("studios") or {}).get("nodes") or []) if n.get("name")]
    if studios:
        meta.append(" / ".join(studios))
    lines = [f"📋 表记 · {name}" + (f"（{' · '.join(meta)}）" if meta else "")]
    buckets: dict[str, list[str]] = {}
    for edge in ((media.get("staff") or {}).get("edges") or []):
        role = _role({"name": edge.get("role") or ""})
        person = (edge.get("node") or {}).get("name") or {}
        who = (person.get("native") or "").strip() or (person.get("full") or "").strip()
        if not who:
            continue
        bucket = buckets.setdefault(role, [])
        if who not in bucket:
            bucket.append(who)
    for role, people in buckets.items():
        lines.append(f"{role}：{'、'.join(people[:8])}")
    lines.append("（KeyFrame 被 Cloudflare 拦住，以上为 AniList 主创表记）")
    return lines


# ---------------------------------------------------------------- 对外

def chunk(lines: list[str], limit: int = 900) -> list[str]:
    chunks, buf = [], ""
    for line in lines:
        if buf and len(buf) + len(line) + 1 > limit:
            chunks.append(buf)
            buf = ""
        buf = (buf + "\n" + line) if buf else line
    if buf:
        chunks.append(buf)
    return chunks or [""]


async def staff_report(query: str, episode: str = "", *, profile: str | None = None,
                       chrome: str | None = None, port: int = 9225,
                       use_keyframe: bool = True) -> list[str]:
    if use_keyframe:
        profile_dir = profile or str(Path(os.environ.get("TEMP", ".")) / "sakuga-kf-profile")
        lines = await _keyframe(query, episode, profile_dir, chrome, port)
        if lines:
            return chunk(lines)
    lines = await _anilist(query)
    if lines:
        return chunk(lines)
    return [f"没有查到「{query}」的表记（KeyFrame 被拦、AniList 也没找到）。"]

# ---------------------------------------------------------------- X 推文表记
X_RE = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/[A-Za-z0-9_]+/status/(\d{6,25})", re.I)

ROLE_ZH_ABBR = {
    "sb": "分镜", "ed": "演出", "ud": "演出", "ad": "作监", "cad": "总作监", "ka": "原画",
    "2nd ka": "二原", "2nd kas": "二原", "in-between": "动画", "inbetween": "动画",
    "chief ad": "总作监", "effects ad": "特效作监", "effect ad": "特效作监", "ass. ed": "演出补佐",
    "ass ed": "演出补佐", "ass. ad": "作监补佐", "ass. cad": "总作监补佐",
    "ass. sb": "分镜补佐", "ass sb": "分镜补佐", "ass. ka": "原画补佐",
    "animation direction co-op": "作监协力", "animation direction co-op.": "作监协力",
    "direction co-op": "演出协力", "co-op": "协力", "cooperation": "协力",
    "animation director": "作监", "key animation": "原画", "episode director": "演出",
    "storyboard": "分镜", "script": "脚本", "series composition": "系列构成",
    "character design": "角色设计", "color design": "色彩设计", "color setting": "色指定",
    "art director": "美术监督", "art": "美术", "background": "背景", "bg": "背景",
    "photography": "摄影", "photography director": "摄影监督", "compositing": "合成",
    "cgi": "3DCG", "3dcg": "3DCG", "editing": "剪辑", "sound director": "音响监督",
    "sound": "音响", "music": "音乐", "director": "监督", "producer": "制片人",
    "production cooperation": "制作协力", "animation production": "动画制作",
    "studio": "动画制作", "layout": "构图", "finishing": "上色", "paint": "上色",
    "animator": "原画", "2nd key animation": "二原", "assistant": "助理",
    "ass": "助理", "props": "道具设计", "mecha": "机械设计", "design": "设计",
    "opening animation director": "OP 作监", "ending animation director": "ED 作监",
    "opening": "OP", "ending": "ED", "episode director": "演出", "unit director": "演出",
    "in-between animation": "动画", "inbetween animation": "动画",
    "in-between check": "动画检查", "character design": "角色设计",
    "mechanical design": "机械设计", "prop design": "道具设计",
    "color design": "色彩设计", "background art": "背景", "art director": "美术监督",
    "director of photography": "摄影监督", "series composition": "系列构成",
    "sound effects": "音响效果", "3dcg director": "3DCG导演", "cg director": "CG 监督",
    "animation director assistant": "作监补佐", "key animation assistant": "原画助理",
}

_NOTE_WORDS = ("note", "support", "follow", "thanks", "credit", "source")


_ROLE_PREFIX = {k: v for k, v in ROLE_ZH_ABBR.items() if len(k) >= 3 or k in {"sb", "ed", "ad", "ka", "ud"}}


def _zh_role(label: str) -> str:
    label = re.sub(r"\([^)]*\)", " ", label).strip()      # 去掉 (eps 1-3) 这类括注
    parts = [p.strip() for p in re.split(r"\s*(?:/|&|\+)\s*", label) if p.strip()]
    out = []
    for part in parts:
        low = part.lower().rstrip(".")
        zh = ROLE_ZH_ABBR.get(low) or ROLE_ZH_ABBR.get(low.replace(" ", ""))
        if not zh:
            for key, val in _ROLE_PREFIX.items():
                if re.match(r"^" + re.escape(key) + r"(?:$|[\s:/(\-])", low):
                    zh = val
                    break
        out.append(zh or part)
    return "/".join(out)


def _norm_name(name: str) -> str:
    name = re.sub(r"\([^)]*\)", " ", name)            # 去掉 (YSP) 这类
    name = re.sub(r"[^\w\s'\-]", " ", name, flags=re.U)
    return re.sub(r"\s+", " ", name).strip().lower()


def name_map(data: dict) -> dict[str, str]:
    """从 KeyFrame 数据里建 en(小写) -> ja 的映射。"""
    mp: dict[str, str] = {}
    for menu in data.get("menus") or []:
        for cr in menu.get("credits") or []:
            for ro in cr.get("roles") or []:
                for st in ro.get("staff") or []:
                    en = (st.get("en") or "").strip()
                    ja = (st.get("ja") or "").strip()
                    if en and ja:
                        key = _norm_name(en)
                        if key:
                            mp.setdefault(key, ja)
    return mp


def _lookup_name(mp: dict[str, str], raw: str) -> str | None:
    key = _norm_name(raw)
    if not key:
        return None
    if key in mp:
        return mp[key]
    words = key.split()
    if len(words) == 2:
        rev = f"{words[1]} {words[0]}"
        if rev in mp:
            return mp[rev]
    if len(words) >= 2:
        for cand, ja in mp.items():
            cw = cand.split()
            if len(cw) == len(words) and sorted(cw) == sorted(words):
                return ja
    return None


def _has_han(text: str) -> bool:
    """是否含汉字（CJK 统一表意文字）。"""
    return any("\u4e00" <= ch <= "\u9fff" for ch in (text or ""))


def _person_names(staff: dict) -> tuple[str, str]:
    """人员数据（搜索条目或人员页）-> (ja 汉字名, en 罗马字名)。"""
    pn = staff.get("pn") or {}
    ja = (pn.get("ja") or staff.get("main_ja") or staff.get("ja") or "").strip()
    en = (pn.get("en") or staff.get("main_en") or staff.get("en") or "").strip()
    return ja, en


def _pick_staff(rows: list[dict], raw: str) -> dict | None:
    """从搜索候选里挑出和 raw 最匹配的那个人（宁可漏，不可错配）。"""
    key = _norm_name(raw)
    if not key or not rows:
        return None
    people = [r for r in rows if isinstance(r, dict) and not r.get("is_studio")]
    for st in people:
        for cand in _person_names(st):
            if cand and _norm_name(cand) == key:
                return st
    words = key.split()
    for st in people:
        for cand in _person_names(st):
            cw = _norm_name(cand).split()
            if len(cw) >= 2 and len(cw) == len(words) and sorted(cw) == sorted(words):
                return st
    def _loose(x: str) -> str:
        x = re.sub(r"(.)\1+", r"\1", _norm_name(x))      # yuuko -> yuko
        return x.replace("ou", "o")

    lw = _loose(raw)
    for st in people:
        for cand in _person_names(st):
            cw = _loose(cand)
            if cw and (cw == lw or sorted(cw.split()) == sorted(lw.split())):
                return st
    if len(people) == 1:
        ja, en = _person_names(people[0])
        last = _norm_name(en).split()[-1] if en else ""
        if last and last in words:
            return people[0]
    return None


def _query_variants(raw: str) -> list[str]:
    """同一个名字的几种写法：原样、姓名倒序、去掉中间名缩写。"""
    raw = (raw or "").strip()
    out = [raw] if raw else []
    words = raw.split()
    if len(words) == 2 and words[0] != words[1]:
        out.append(f"{words[1]} {words[0]}")
    if len(words) >= 3:
        # 去掉像 "Q." / "J" 的中间名
        core = [w for w in words if not re.fullmatch(r"[A-Za-z]\.?", w)]
        if 2 <= len(core) < len(words):
            out.append(" ".join(core))
            if len(core) == 2:
                out.append(f"{core[1]} {core[0]}")
    seen, uniq = set(), []
    for q in out:
        k = _norm_name(q)
        if k and k not in seen:
            seen.add(k)
            uniq.append(q)
    return uniq


def _people_cache_path(profile: str | None) -> Path | None:
    try:
        base = Path(profile or "").parent
        return base / "people_cache.json"
    except Exception:  # noqa: BLE001
        return None


def _load_people_cache(path: Path | None) -> dict[str, str]:
    if not path or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}
    except Exception:  # noqa: BLE001
        return {}


def _save_people_cache(path: Path | None, cache: dict[str, str]) -> None:
    if not path:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


async def resolve_people(browser, names: list[str], mp: dict[str, str],
                         limit: int = 40, profile: str | None = None) -> int:
    """逐个用「查人名」接口把人名对成日文/汉字，写进 mp(en 小写 -> ja)。

    顺序查询（并发会被站点限流）；结果落 people_cache.json，重复查询直接命中。
    只收带汉字的结果（韩文/纯罗马字保留原文）。
    """
    cache_path = _people_cache_path(profile)
    cache = _load_people_cache(cache_path)

    todo: list[str] = []
    seen: set[str] = set()
    for raw in names:
        key = _norm_name(raw)
        if not key or key in seen or key in mp:
            continue
        seen.add(key)
        if key in cache:
            mp[key] = cache[key]
            continue
        todo.append(raw)
        if len(todo) >= limit:
            break

    done = 0
    for raw in todo:
        key = _norm_name(raw)
        try:
            staff = None
            for q in _query_variants(raw):
                staff = _pick_staff(await browser.search_staff(q), raw)
                if staff:
                    break
            if not staff:
                continue
            ja, _en = _person_names(staff)
            if not ja and staff.get("anilist_id"):
                try:
                    more = await browser.person(staff["anilist_id"])
                except _Challenge:
                    raise
                except Exception:  # noqa: BLE001
                    more = None
                if more:
                    ja = _person_names(more)[0] or ja
            if not ja or not _has_han(ja):
                continue
            mp[key] = ja
            cache[key] = ja
            done += 1
        except _Challenge:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.debug("[credits] 人名查询失败 %s: %r", raw, exc)

    if done:
        _save_people_cache(cache_path, cache)
    return done


def _nameish(line: str) -> bool:
    """判断一行是不是「一排人名」（允许带括注）。"""
    low = (line or "").strip()
    if not low or ":" in low or "：" in low:
        return False
    body = re.sub(r"\([^)]*\)", "", low).strip()
    parts = [p.strip() for p in body.split(",") if p.strip()]
    if len(parts) == 1 and not re.fullmatch(r"[A-Z][\w'\-]*\s+[A-Z][\w'\-]*", parts[0]):
        return False
    if not parts or not all(re.search(r"[A-Za-z]", p) for p in parts):
        return False
    return all(re.fullmatch(r"[A-Za-z][\w'\- .]*", p) for p in parts)


def parse_credit_lines(text: str) -> tuple[str, list[tuple[str, list[str]]], str]:
    """拆推文里的表记行，返回 (标题行, [(角色标签, 人名列表)], 其他备注)。"""
    lines = [ln.strip() for ln in text.replace("\r", "").split("\n")]
    title = ""
    pairs: list[tuple[str, list[str]]] = []
    leftover: list[str] = []
    for ln in lines:
        if not ln:
            continue
        m = re.match(r"^([A-Za-z][A-Za-z0-9 .&/+\-']{1,38}):\s*(.+)$", ln)
        if not m:
            head, _, tail = ln.partition(" ")
            if tail and head and _zh_role(head) != head:
                m = re.match(r"^(\S+)\s+(.+)$", ln)
            else:
                m = None
        if not m:
            if not title and ln:
                title = ln
            leftover.append(ln)
            continue
        label, body = m.group(1).strip(), m.group(2).strip()
        if re.fullmatch(r"(?i)(studio|animation studio|workshop)", label):
            leftover.append(ln)
            continue
        if label.lower().startswith(_NOTE_WORDS):
            leftover.append(ln)
            continue
        names = [n.strip(" .") for n in re.split(r",|、|;|\band\b", body) if n.strip(" .")]
        if not names:
            leftover.append(ln)
            continue
        pairs.append((label, names))
    return title, pairs, "\n".join(leftover)


def _looks_like_staff(text: str) -> bool:
    _, pairs, _ = parse_credit_lines(text)
    if len(pairs) < 2:
        return False
    hits = 0
    for label, _ in pairs:
        if _zh_role(label) != label:
            hits += 1
    return hits >= 2


def _fetch_tweet(url: str) -> dict | None:
    m = X_RE.search(url or "")
    if not m:
        return None
    api = f"https://api.fxtwitter.com/i/status/{m.group(1)}"
    last = None
    for attempt in range(5):
        try:
            with httpx.Client(timeout=20, trust_env=False, follow_redirects=True,
                              headers={"User-Agent": "Mozilla/5.0"}) as client:
                resp = client.get(api)
            if resp.status_code == 200 and resp.text.lstrip().startswith("{"):
                data = resp.json()
                return data.get("tweet")
            last = f"HTTP {resp.status_code}"
        except Exception as exc:  # noqa: BLE001
            last = str(exc)
        time.sleep(0.8 * (attempt + 1))
    logger.warning("[credits] fxtwitter 取推文失败: %s", last)
    return None


async def tweet_staff(url: str, *, profile: str | None = None, chrome: str | None = None,
                      port: int = 9225) -> list[str] | None:
    """X 推文里贴的英文表记 -> 逐行对应成日文/汉字人名。"""
    tw = await asyncio.to_thread(_fetch_tweet, url)
    if not tw:
        return None
    text = tw.get("text") or ""
    title, pairs, leftover = parse_credit_lines(text)
    if not pairs:
        return None
    title = re.sub(r"[:：]?\s*(?:full\s*)?staff\s*[:：]?\s*$", "", title, flags=re.I).strip()
    work = title
    work = re.sub(r"\((?:via|from)\s*@[\w]+[^)]*\)", " ", work, flags=re.I)
    work = re.sub(r"\b(?:via|from)\s*@[\w]+", " ", work, flags=re.I)
    work = re.sub(r"\b(?:full\s*staff|staff|credits?|episode\s*list)\b", " ", work, flags=re.I)
    work = re.sub(r"\b(?:openings?|endings?|ops?|eds?)\b\s*$", " ", work, flags=re.I)
    work = re.sub(r"\s+", " ", work).strip(" :：,，-–—·")
    ep = ""
    em = re.search(r"#\s*(\d{1,4})", work)
    if em:
        ep = em.group(1)
        work = work[: em.start()].strip(" -·#")
    name_candidates: list[str] = []
    for _label, _names in pairs:
        name_candidates.extend(_names)
    for _ln in (leftover or "").split("\n"):
        _ln = _ln.strip()
        if _nameish(_ln):
            name_candidates.extend(x.strip() for x in _ln.split(",") if x.strip())
    name_candidates = [n for n in name_candidates if _norm_name(n) and _zh_role(n) == n]
    mp: dict[str, str] = {}
    matched_work = None
    work_queries = [work]
    _words = work.split()
    for _n in (4, 3, 2):
        if len(_words) > _n:
            work_queries.append(" ".join(_words[:_n]))
    profile_dir = profile or str(Path(os.environ.get("TEMP", ".")) / "sakuga-kf-profile")
    exe = find_chrome(chrome)
    if exe and (work or name_candidates):
        for attempt in range(2):
            try:
                async with _Browser(exe, profile_dir, port=port) as browser:
                    await browser.wait_title(20 if attempt == 0 else 45)
                    entry = None
                    if work:
                        for cand in work_queries:
                            rows = await browser.search(cand)
                            entry = pick_entry(rows, cand) if rows else None
                            if entry and entry.get("slug"):
                                break
                    if entry and entry.get("slug"):
                        data = await browser.preload(entry["slug"])
                        mp = name_map(data)
                        matched_work = data.get("title") or entry.get("title")
                    # 没对上作品也照样用「查人名」接口逐个人查
                    hits = await resolve_people(browser, name_candidates, mp, profile=profile)
                    if hits:
                        logger.info("[credits] 人名接口补对 %d 个", hits)
                break
            except _Challenge:
                continue
            except Exception as exc:  # noqa: BLE001
                logger.warning("[credits] 推文表记取 KeyFrame 失败: %r", exc)
                break
    display = re.sub(r"\((?:via|from)\s*@[\w]+[^)]*\)", "", title or work, flags=re.I).strip(" :：")
    extra: list[str] = []
    kana: list[str] = []
    extra_pairs: list[tuple[str, list[str]]] = []
    studio_re = re.compile(r"(Inc\.|Ltd\.|\bStudio\b|\bAnimation Room\b|\bProductions?\b|\bWorks\b|\bCG\b|作画室)", re.I)
    rest_lines = [x.strip() for x in leftover.split("\n") if x.strip()]
    i = 0
    while i < len(rest_lines):
        low = rest_lines[i]
        i += 1
        if low == title or (title and low[:14] == title[:14]):
            continue
        short_heading = (len(low.split()) <= 3 and not _nameish(low)
                         and not re.search(r"[:：\[\]()]", low))
        if (studio_re.search(low) or short_heading) and i < len(rest_lines) and _nameish(rest_lines[i]):
            names = [n.strip() for n in rest_lines[i].split(",") if n.strip()]
            i += 1
            extra_pairs.append((f"原画（{low.rstrip('.')}）", names))
            continue
        if pairs and _nameish(low):
            extra.extend([n.strip() for n in low.split(",") if n.strip()])
        else:
            kana.append(low)

    orig: list[str] = []
    for label, names in pairs:
        orig.append(f"{label}: {', '.join(names)}")
    for label, names in extra_pairs:
        studio = label[len("原画（"):].rstrip("）") if label.startswith("原画（") else label
        orig.append(f"{studio}: {', '.join(names)}")
    if extra and pairs:
        orig.append(f"{pairs[-1][0]}: {', '.join(extra)}")

    lines = [f"📋 表记 · {display or work}"]
    if matched_work:
        lines.append(f"（人名对照 KeyFrame：{matched_work}，收录 {len(mp)} 人）")
    elif mp:
        lines.append(f"（人名逐个对照 KeyFrame，收录 {len(mp)} 人）")
    else:
        lines.append("（KeyFrame 没对上作品，人名保留原拼写）")

    def _render(label: str, names: list[str], prefix: str = "") -> str:
        shown = []
        for raw in names:
            ja = _lookup_name(mp, raw) if mp else None
            shown.append(f"{ja}（{raw}）" if ja and ja != raw else raw)
        return f"{prefix}{_zh_role(label)}：{'、'.join(shown)}"

    zh: list[str] = []
    for label, names in pairs:
        zh.append(_render(label, names))
    for label, names in extra_pairs:
        zh.append(_render(label, names))
    if extra and pairs:
        zh.append(_render(pairs[-1][0], extra, prefix="（续）"))

    lines.append("")
    lines.append("【原文】")
    lines.extend(orig)
    if kana:
        lines.extend(kana)
    lines.append("")
    lines.append("【中文】")
    lines.extend(zh)
    lines.append(f"原推：https://x.com/i/status/{str(tw.get('id') or '')}")
    return chunk(lines, limit=1500)
