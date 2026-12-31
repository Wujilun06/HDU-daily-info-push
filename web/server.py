#!/usr/bin/env python3
"""HDU 信息整合 —— Web 版后端（PWA 服务端）。

职责：
  1. 静态服务 ``web/``（index.html / app.js / styles.css / manifest / sw.js / icons）
  2. ``/api/*`` JSON 接口，供前端 ``bridge.js`` 调用：
       GET  /api/state      -> {articles, loggedIn, lastUpdate, debug, sources, notify}
       POST /api/refresh    -> 重新抓取一次，返回同 state
       GET  /api/sources    -> 自定义数据源列表
       POST /api/sources    -> 新增 {name, url, vpn}
       DELETE /api/sources  -> 按 ?url= 删除
       GET  /api/notify     -> {enabled, hour, minute}
       POST /api/notify     -> 保存通知设置（网页版只存配置，不做系统推送）
       GET  /api/health     -> 运行环境/连通状态
  3. ``/original?url=`` 正文代理：手机端没有 WebVPN 会话，由本机后端取正文后
     以纯文本页面返回，所以在 iPhone 上点「前往原文」也能读到内容。

抓取复用 ``daily_digest/`` 的 fetcher / classifier / summarizer / webvpn_backend，
本文件只负责 HTTP 与缓存。启动：

    python web/server.py --port 8088
"""
import argparse
import json
import mimetypes
import os
import re
import socket
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(ROOT, "web")
DD_DIR = os.path.join(ROOT, "daily_digest")
DATA_DIR = os.path.join(WEB_DIR, "data")
sys.path.insert(0, DD_DIR)

import yaml  # noqa: E402

import classifier  # noqa: E402
import fetcher  # noqa: E402
import summarizer  # noqa: E402
import webvpn_backend  # noqa: E402
from content_extract import extract_title, html_to_text  # noqa: E402

try:
    import push as push_mod
    PUSH_AVAILABLE = True
except Exception as _e:  # noqa: BLE001
    push_mod = None
    PUSH_AVAILABLE = False
    print(f"[warn] Web Push 不可用（pip install pywebpush）：{_e}")

import auth as auth_mod  # noqa: E402

try:
    import wechat_mp  # noqa: E402
    WECHAT_MP_AVAILABLE = True
except Exception as _e:  # noqa: BLE001
    wechat_mp = None
    WECHAT_MP_AVAILABLE = False
    print(f"[warn] 公众号源不可用：{_e}")

LOGIN_HTML = os.path.join(WEB_DIR, "login.html")

# 仅这些资源可在登录前加载。根路径图标是浏览器和 iOS 的探测地址。
PUBLIC_ASSETS = {
    "/sw.js": "sw.js",
    "/manifest.webmanifest": "manifest.webmanifest",
    "/favicon.ico": "icons/favicon.ico",
    "/apple-touch-icon.png": "icons/apple-touch-icon.png",
    "/apple-touch-icon-precomposed.png": "icons/apple-touch-icon.png",
    "/icons/favicon.ico": "icons/favicon.ico",
    "/icons/apple-touch-icon.png": "icons/apple-touch-icon.png",
    "/icons/icon-192.png": "icons/icon-192.png",
    "/icons/icon-512.png": "icons/icon-512.png",
    "/icons/icon-512-maskable.png": "icons/icon-512-maskable.png",
}
APP_ASSETS = {
    "/": "index.html",
    "/index.html": "index.html",
    "/app.js": "app.js",
    "/bridge.js": "bridge.js",
    "/styles.css": "styles.css",
}

CONFIG_PATH = os.path.join(DD_DIR, "config.yaml")
if not os.path.exists(CONFIG_PATH):
    CONFIG_PATH = os.path.join(DD_DIR, "config.example.yaml")
ARTICLES_CACHE = os.path.join(DATA_DIR, "articles.json")
DETAIL_CACHE = os.path.join(DATA_DIR, "details.json")
CUSTOM_SOURCES = os.path.join(DATA_DIR, "sources.json")
NOTIFY_FILE = os.path.join(DATA_DIR, "notify.json")
SCHED_STATE = os.path.join(DATA_DIR, "scheduler.json")

DEFAULT_NOTIFY = {"enabled": False, "hour": 12, "minute": 0}

APP_VERSION = "1.0"
SUMMARY_CACHE_DAYS = 7
PUSH_HISTORY_DAYS = 180
FETCH_WORKERS = 8

_fetch_lock = threading.Lock()


# ----------------------------- 小工具 -----------------------------

def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _date_str(pub):
    if isinstance(pub, datetime):
        return pub.strftime("%Y-%m-%d")
    if isinstance(pub, str):          # 公众号文章直接给的是字符串日期
        return pub.strip()[:10]
    return ""


# ----------------------------- 抓取流水线 -----------------------------

def builtin_sources(cfg):
    """config.yaml 里启用的官网列表页源（type=website_html）。"""
    out = []
    for s in cfg.get("sources", []):
        if not s.get("enabled", True):
            continue
        if s.get("type") != "website_html":
            continue
        out.append(s)
    return out


def custom_sources():
    return load_json(CUSTOM_SOURCES, [])


def source_defs(cfg):
    """内置源 + 自定义源，统一成 fetcher 认识的 dict。"""
    defs = list(builtin_sources(cfg))
    for i, s in enumerate(custom_sources()):
        name = (s.get("name") or "").strip()
        url = (s.get("url") or "").strip()
        if not name or not url:
            continue
        defs.append({
            "id": "custom_%d" % i,
            "name": name,
            "site": name,
            "type": "website_html",
            "url": url,
            "base": url,
            "category": name,
            "max_items": 15,
            "enabled": True,
        })
    return defs


def _summaries_for(articles, llm_cfg):
    """并发抓详情页做摘要；按链接缓存 7 天，避免每次刷新都重抓正文。"""
    cache = load_json(DETAIL_CACHE, {})
    now = datetime.now()
    todo = []
    for a in articles:
        c = cache.get(a["link"])
        if c and c.get("at"):
            try:
                age = (now - datetime.fromisoformat(c["at"])).days
            except ValueError:
                age = SUMMARY_CACHE_DAYS + 1
            if age <= SUMMARY_CACHE_DAYS and c.get("summary"):
                a["summary"] = c["summary"]
                a["title"] = c["title"] or a.get("title") or ""
                continue
        todo.append(a)

    if todo:
        def work(a):
            try:
                s = summarizer.summarize(a, llm_cfg)
            except Exception as e:  # noqa: BLE001
                print(f"[warn] summarize failed: {a.get('link')} -> {e}")
                s = {"title": a.get("title") or "(无标题)", "summary": ""}
            return a, s

        with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as ex:
            for a, s in ex.map(work, todo):
                a["title"] = s.get("title") or a.get("title") or "(无标题)"
                summary = (s.get("summary") or "").strip()
                if not summary:
                    # 详情页临时不可用时保留旧摘要，不延长详情缓存的有效期。
                    a["summary"] = a.get("summary") or cache.get(a["link"], {}).get("summary") or ""
                    continue
                a["summary"] = summary
                cache[a["link"]] = {
                    "title": a["title"],
                    "summary": a["summary"],
                    "at": now.isoformat(timespec="seconds"),
                }
        save_json(DETAIL_CACHE, cache)

    for a in articles:
        a.setdefault("summary", "")


def fetch_once():
    """抓一次全部源，返回 [{title, link, source, site, category, published, summary}]。"""
    cfg = load_config()
    defs = source_defs(cfg)

    prev_cache = load_json(ARTICLES_CACHE, {}) or {}
    prev_articles = prev_cache.get("articles") or []
    summaries = {a["link"]: a["summary"] for a in prev_articles if a.get("link") and a.get("summary")}
    prev_by_source = {}
    for a in prev_articles:
        key = (a.get("site") or "", a.get("source") or "")
        prev_by_source.setdefault(key, []).append(a)

    # 各板块列表页互相独立，并发抓（8 个源串行要 8~10s，并发后 2~3s）
    def fetch_one(source):
        fn = fetcher.DISPATCH.get(source.get("type"))
        if not fn:
            print(f"[warn] unknown source type: {source.get('type')}")
            return []
        try:
            return fn(source) or []
        except Exception as e:  # noqa: BLE001
            print(f"[warn] source {source.get('id')} failed: {e}")
            return []

    raw = []
    issues = []
    if defs:
        with ThreadPoolExecutor(max_workers=min(FETCH_WORKERS, len(defs))) as ex:
            for source, items in zip(defs, ex.map(fetch_one, defs)):
                if items:
                    raw.extend(items)
                else:
                    # 列表为空也可能是网页结构变化。只回退本次仍启用的栏目。
                    issues.append({"site": source.get("site") or source["name"],
                                   "source": source["name"], "cachedCount": 0})

    # 公众号源暂时停用：目前只能收录「在微信里打开过」的文章，达不到自动化的要求。
    # 等找到稳定的自动获取方式（公众号后台 appmsg 冷却 / 其他方案）再把开关打开；
    # 读取逻辑在 web/wechat_mp.py，不影响其它源。
    WECHAT_MP_ENABLED = False
    if WECHAT_MP_ENABLED and WECHAT_MP_AVAILABLE:
        try:
            raw.extend(wechat_mp.fetch_recent())
        except Exception as e:  # noqa: BLE001
            print(f"[warn] 公众号文章读取失败：{e}")

    seen_links, seen_titles = set(), set()

    def accept(a):
        link = a.get("link") or ""
        title = (a.get("title") or "").strip()
        # 同一站点同标题只留一条：教务处「通知公告」和「考试管理」常各发一份同一通知，
        # 链接不同、link 去重拦不住，但内容是重复的。
        site_title = (a.get("site") or "", title)
        if not link or link in seen_links or site_title in seen_titles:
            return False
        seen_links.add(link)
        seen_titles.add(site_title)
        return True

    articles = []
    for a in raw:
        if not accept(a):
            continue
        a["category"] = classifier.classify(a, cfg.get("categories", []))
        articles.append(a)

    _summaries_for(articles, cfg.get("llm", {}) or {})
    for a in articles:
        if not a.get("summary"):
            a["summary"] = summaries.get(a["link"], "")
        # 详情页可能会补全列表中被截断的标题。
        seen_titles.add((a.get("site") or "", (a.get("title") or "").strip()))

    # 新抓的文章优先去重。回退项已带有摘要，不再请求详情页。
    for issue in issues:
        for old in prev_by_source.get((issue["site"], issue["source"]), []):
            if accept(old):
                articles.append(dict(old, cached=True))
                issue["cachedCount"] += 1

    # 学院里转发的教务处通知：标题归一化后和教务处站点的文章比对
    # （完全相同，或长标题互相包含，视为同一份通知被学院转载）
    _mark_jwc_related(articles)

    out = []
    for a in articles:
        out.append({
            "title": a.get("title") or "(无标题)",
            "link": a.get("link") or "",
            "source": a.get("source") or a.get("category") or "",
            "site": a.get("site") or a.get("source") or "",
            "category": a.get("category") or "",
            "published": _date_str(a.get("published")),
            "summary": a.get("summary") or "",
            "jwc_related": bool(a.get("jwc_related")),
            "cached": bool(a.get("cached")),
        })
    out.sort(key=lambda x: x.get("published") or "", reverse=True)

    updated = _now() if raw else prev_cache.get("lastUpdate", "")
    save_json(ARTICLES_CACHE, {"lastUpdate": updated, "articles": out, "sourceIssues": issues})
    print(f"[fetch] done: {len(out)} articles, jwc-related {sum(1 for x in out if x['jwc_related'])}")
    return out


_PUNCT_RE = re.compile(r"[\s\[\]【】()（）《》<>“”\"'、,，。.：:；;！!？?—\-·…]+")

# 学院站点里「教务业务」类通知的关键词（标题命中即可）
_JWC_KEYWORDS = (
    "教务", "选课", "四六级", "计算机等级", "学籍", "成绩", "毕业设计",
    "培养方案", "教学任务", "学分", "缓考", "补考", "重修", "学位", "论文",
    "答辩", "推免", "评教", "调课", "停课", "开课", "考试", "课程", "实习",
    "实验", "录取", "招生", "转专业", "辅修", "双学位", "学期",
)
# 只在通知类板块里挑，学院新闻/党建/科研/学生工作不算「教务通知」
_JWC_SOURCES = ("通知公告", "本科教学", "研究生教育", "招生就业")


def _norm_title(t):
    return _PUNCT_RE.sub("", t or "")


def _mark_jwc_related(articles, threshold=10):
    """给「学院站点里和教务处相关的通知」打 jwc_related 标记。

    两条依据（任一命中）：
      1. 标题和教务处站点某篇文章相同 / 长标题互相包含（学院转发了原文）；
      2. 标题命中教务业务关键词，且属于通知类板块（教务处的活，学院转一遍）。
    学院新闻、党建、科研、学生工作板块不参与，避免把喜报/论文奖误判成教务通知。
    """
    jwc_titles = [
        _norm_title(a.get("title"))
        for a in articles
        if a.get("site") == "教务处" and a.get("title")
    ]
    jwc_titles = [t for t in jwc_titles if t]

    for a in articles:
        if a.get("site") != "计算机学院":
            continue
        title = a.get("title") or ""
        nt = _norm_title(title)
        source = a.get("source") or a.get("category") or ""

        # 1) 和教务处原文同标题
        if nt:
            for t in jwc_titles:
                if nt == t or (len(nt) >= threshold and len(t) >= threshold and (nt in t or t in nt)):
                    a["jwc_related"] = True
                    break
        # 2) 通知类板块 + 教务业务关键词
        if not a.get("jwc_related") and source in _JWC_SOURCES:
            if any(k in title for k in _JWC_KEYWORDS):
                a["jwc_related"] = True




def refresh(force=True):
    """抓取一次（带锁，避免并发刷新把官网打过热）。"""
    with _fetch_lock:
        return fetch_once()


def state_payload(with_fetch=False):
    cache = load_json(ARTICLES_CACHE, {})
    if with_fetch or not cache.get("articles"):
        try:
            refresh()
            cache = load_json(ARTICLES_CACHE, cache)
        except Exception as e:  # noqa: BLE001
            print(f"[error] refresh failed: {e}")
            traceback.print_exc()
            cache["refreshFailed"] = True
    notify = load_json(NOTIFY_FILE, DEFAULT_NOTIFY)
    return {
        "articles": cache.get("articles") or [],
        "sourceIssues": cache.get("sourceIssues") or [],
        "refreshFailed": cache.get("refreshFailed", False),
        "loggedIn": True,          # 网页版由后端持有会话，前端不需要登录态
        "lastUpdate": cache.get("lastUpdate") or "",
        "debug": False,
        "sources": custom_sources(),
        "notify": notify,
    }


# ----------------------------- 每日调度 -----------------------------

# 推送时间之后多久内算「准点」；超过这个窗口就等下一个整点补推
ON_TIME_WINDOW_MIN = 30


def _next_hour(now):
    return now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def _sched_plan(state, now, hour, minute, enabled, push_ok):
    """决定这一轮要做什么（纯函数，方便用假时间测）。

    返回 (actions, state)，actions 里可能有：
      - fetch        ：到点抓取
      - push         ：立即推送
      - arm_pending  ：今天还没推过、启动已晚于推送时间 → 挂到下一个整点补推
    """
    today = now.strftime("%Y-%m-%d")
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    last_run = state.get("lastRunDate") or ""
    last_push = state.get("lastPushDate") or ""
    pending = state.get("pendingPushAt") or ""

    # 1) 今天的定时抓取还没跑，且已过点
    if last_run != today and now >= target:
        actions = ["fetch"]
        on_time = (now - target).total_seconds() <= ON_TIME_WINDOW_MIN * 60
        if enabled and push_ok and last_push != today and on_time:
            actions.append("push")
        return actions, state

    # 2) 服务启动晚于推送时间、今天没推过 → 挂到下一个整点
    if enabled and push_ok and last_push != today and now > target and not pending:
        nxt = _next_hour(now)
        if nxt.date() == now.date():          # 只在当天内补，23 点后启动不补到次日
            state = dict(state, pendingPushAt=nxt.isoformat(timespec="minutes"))
            return ["arm_pending"], state
        return [], state

    # 3) 到了补推的整点
    if pending and enabled and push_ok and last_push != today:
        try:
            at = datetime.fromisoformat(pending)
        except ValueError:
            return [], dict(state, pendingPushAt="")
        if now >= at:
            return ["push"], state
    return [], state


def _prune_push_history(state, today):
    """迁移旧版快照，并按最后一次实际抓到链接的日期清理。today 为本机日期。"""
    cutoff = (today - timedelta(days=PUSH_HISTORY_DAYS - 1)).isoformat()
    stamp = today.isoformat()
    legacy = state.pop("lastPushedLinks", None)
    history = state.get("linkLastSeen", {})
    if legacy:
        last = state.get("lastPushDate") or stamp
        for link in legacy:
            if link:
                history.setdefault(link, last)
    recent = {link: seen for link, seen in history.items()
              if isinstance(seen, str) and cutoff <= seen <= stamp}
    if legacy or len(recent) != len(history):
        state["linkLastSeen"] = recent
        return True
    return legacy is not None


def _send_daily(state, articles, today):
    """与保留期内的链接比较。首次建立基线时只报告当天发布的文章。"""
    history = state.get("linkLastSeen", {})
    current = {a["link"]: a.get("published") for a in articles
               if a.get("link") and not a.get("cached")}
    if "linkLastSeen" in state:
        count = len(current.keys() - history.keys())
    else:
        count = sum(published == today for published in current.values())
    body = f"新增 {count} 篇文章，点开查看" if count else "今日无新增文章"
    ok, fail = push_mod.send_all({
        "title": "HDU 信息整合",
        "body": body,
        "url": "/?all=1",
        "tag": "hdu-daily",
    })
    print(f"[sched] 推送（{body}）成功 {ok} / 失败 {fail}")
    if current:
        history.update(dict.fromkeys(current, today))
        state["linkLastSeen"] = history
    state.update(lastPushDate=today, pendingPushAt="")


def scheduler_loop():
    """每天在设定时刻抓一次；推送开启时报告新增篇数。

    `data/scheduler.json` 记录：
      - lastRunDate   ：今天是否已经抓过
      - lastPushDate  ：今天是否已经推过（每天最多推一次）
      - pendingPushAt ：服务启动晚于推送时间时，挂到下一个整点补推
    """
    state = load_json(SCHED_STATE, {}) or {}
    last_cleanup = None
    while True:
        try:
            nd = load_json(NOTIFY_FILE, DEFAULT_NOTIFY)
            hour = max(0, min(23, int(nd.get("hour", 12))))
            minute = max(0, min(59, int(nd.get("minute", 0))))
            enabled = bool(nd.get("enabled"))
            now = datetime.now()
            today = now.strftime("%Y-%m-%d")

            # 即使关闭推送，也在启动和跨日后清理过期记录。
            if last_cleanup != today:
                if _prune_push_history(state, now.date()):
                    save_json(SCHED_STATE, state)
                last_cleanup = today

            actions, state = _sched_plan(state, now, hour, minute, enabled, PUSH_AVAILABLE)
            for act in actions:
                if act == "fetch":
                    late_min = (now - now.replace(hour=hour, minute=minute, second=0,
                                                  microsecond=0)).total_seconds() / 60
                    print(f"[sched] {_now()} 开始每日抓取（{'准点' if late_min <= ON_TIME_WINDOW_MIN else f'晚了 {late_min:.0f} 分钟'}）")
                    articles = refresh()
                    fresh = [a for a in articles if a.get("published") == today]
                    state["lastRunDate"] = today
                    state["at"] = _now()
                    state["todayCount"] = len(fresh)
                    print(f"[sched] 共 {len(articles)} 篇，今日发布 {len(fresh)} 篇")
                elif act == "arm_pending":
                    print(f"[sched] 今天还没推过，安排到 {state.get('pendingPushAt')} 补推")
                elif act == "push":
                    articles = load_json(ARTICLES_CACHE, {}).get("articles") or []
                    _send_daily(state, articles, today)
            if actions:
                save_json(SCHED_STATE, state)
        except Exception as e:  # noqa: BLE001
            print(f"[sched] error: {e}")
        time.sleep(30)


# ----------------------------- HTTP 层 -----------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "HDUWeb/1.0"
    protocol_version = "HTTP/1.1"

    # ---- 基础 ----
    def log_message(self, fmt, *args):  # 精简日志
        sys.stderr.write("[web] %s %s\n" % (self.address_string(), fmt % args))

    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError):
            # 手机端切走/刷新太慢被浏览器中止：正常现象，不用打堆栈
            pass

    def send_text(self, text, status=200, ctype="text/html; charset=utf-8"):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except (ValueError, json.JSONDecodeError):
            return {}

    def _query(self):
        return parse_qs(urlsplit(self.path).query)

    # ---- 鉴权 ----
    def _session_token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            part = part.strip()
            if part.startswith(auth_mod.COOKIE_NAME + "="):
                return part.split("=", 1)[1]
        return None

    def _authed(self):
        return auth_mod.verify_session(self._session_token()) is not None

    def _client_key(self):
        xff = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        return xff or (self.client_address[0] if self.client_address else "")

    def _is_https(self):
        return (self.headers.get("X-Forwarded-Proto") or "").lower() == "https"

    def _cookie_header(self, token):
        parts = [
            "%s=%s" % (auth_mod.COOKIE_NAME, token),
            "Path=/",
            "Max-Age=%d" % (auth_mod.SESSION_DAYS * 86400),
            "HttpOnly",
            "SameSite=Lax",
        ]
        if self._is_https():
            parts.append("Secure")
        return "; ".join(parts)

    def _clear_cookie(self):
        return "%s=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax" % auth_mod.COOKIE_NAME

    def _redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _deny(self):
        if urlsplit(self.path).path.startswith("/api/"):
            self.send_json({"error": "未登录", "code": "unauthorized"}, 401)
        else:
            from_push = urlsplit(self.path).path in ("/", "/index.html") and self._query().get("all") == ["1"]
            self._redirect("/login?all=1" if from_push else "/login")

    def _send_json_with_cookie(self, obj, cookie, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, BrokenPipeError, ConnectionResetError):
            pass

    def serve_login(self):
        if self._authed():
            self._redirect("/?all=1" if self._query().get("all") == ["1"] else "/")
            return
        try:
            with open(LOGIN_HTML, "rb") as f:
                data = f.read()
        except OSError:
            self.send_text("登录页缺失：web/login.html", 500)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def handle_login(self, body):
        if not auth_mod.configured():
            self.send_json({
                "error": "请在服务主机上配置 HDU_WEB_PASSWORD、HDU_CHAT_CONFIG 或本地 web_password。",
            }, 500)
            return
        key = self._client_key()
        wait = auth_mod.retry_after(key)
        if wait:
            self.send_json({"error": "试太多次了，等 %d 秒再来" % wait}, 429)
            return
        if not auth_mod.check_password(str(body.get("password") or "")):
            locked = auth_mod.record_fail(key)
            if locked:
                self.send_json({"error": "错太多次了，等 %d 秒再来" % locked}, 429)
            else:
                self.send_json({"error": "密码不对"}, 401)
            return
        auth_mod.record_success(key)
        token = auth_mod.create_session(self.headers.get("User-Agent", ""), key)
        print("[auth] login successful")
        self._send_json_with_cookie({"ok": True}, self._cookie_header(token))

    # ---- 路由 ----
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/login":
            self.serve_login()
            return
        if path in PUBLIC_ASSETS or path.startswith("/icons/"):
            self.serve_static(path)
            return
        if path == "/api/health":
            self.send_json({
                "ok": True,
                "mode": "web",
                "version": APP_VERSION,
                "auth": auth_mod.configured(),
            })
            return
        if not self._authed():
            self._deny()
            return
        if path == "/api/state":
            self.send_json(state_payload())
        elif path == "/api/sources":
            self.send_json({"sources": custom_sources()})
        elif path == "/api/notify":
            self.send_json(load_json(NOTIFY_FILE, DEFAULT_NOTIFY))
        elif path == "/api/push/key":
            if not PUSH_AVAILABLE:
                self.send_json({"error": "push unavailable"}, 503)
            else:
                self.send_json({
                    "publicKey": push_mod.public_key_b64(),
                    "subscribers": len(push_mod.load_subs()),
                })
        elif path == "/original":
            self.serve_original()
        elif path.startswith("/api/"):
            self.send_json({"error": "unknown api"}, 404)
        else:
            self.serve_static(path)

    def do_POST(self):
        path = urlsplit(self.path).path
        body = self.read_json()
        if path == "/api/auth/login":
            self.handle_login(body)
            return
        if path == "/api/auth/logout":
            auth_mod.revoke_session(self._session_token())
            self._send_json_with_cookie({"ok": True}, self._clear_cookie())
            return
        if not self._authed():
            self._deny()
            return
        try:
            if path == "/api/refresh":
                self.send_json(state_payload(with_fetch=True))
            elif path == "/api/sources":
                self.send_json(self.add_source(body))
            elif path == "/api/notify":
                nd = {
                    "enabled": bool(body.get("enabled", False)),
                    "hour": max(0, min(23, int(body.get("hour", 9)))),
                    "minute": max(0, min(59, int(body.get("minute", 0)))),
                }
                save_json(NOTIFY_FILE, nd)
                self.send_json(nd)
            elif path == "/api/push/subscribe":
                if not PUSH_AVAILABLE:
                    self.send_json({"error": "push unavailable"}, 503)
                else:
                    subs = push_mod.add_sub(body)
                    self.send_json({"ok": True, "subscribers": len(subs)})
            elif path == "/api/push/unsubscribe":
                if not PUSH_AVAILABLE:
                    self.send_json({"error": "push unavailable"}, 503)
                else:
                    subs = push_mod.remove_sub((body.get("endpoint") or "").strip())
                    self.send_json({"ok": True, "subscribers": len(subs)})
            elif path == "/api/push/test":
                if not PUSH_AVAILABLE:
                    self.send_json({"error": "push unavailable"}, 503)
                else:
                    ok, fail = push_mod.send_all({
                        "title": "HDU 信息整合",
                        "body": "测试推送：通知已接通",
                        "url": "/",
                        "tag": "hdu-test",
                    })
                    self.send_json({"ok": ok, "failed": fail, "subscribers": ok + fail})
            else:
                self.send_json({"error": "unknown api"}, 404)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self.send_json({"error": str(e)}, 500)

    def do_DELETE(self):
        path = urlsplit(self.path).path
        if not self._authed():
            self._deny()
            return
        if path != "/api/sources":
            self.send_json({"error": "unknown api"}, 404)
            return
        url = (self._query().get("url") or [""])[0]
        items = [s for s in custom_sources() if s.get("url") != url]
        save_json(CUSTOM_SOURCES, items)
        self.send_json({"sources": items})

    # ---- 自定义数据源 ----
    def add_source(self, body):
        name = (body.get("name") or "").strip()
        url = (body.get("url") or "").strip()
        if not name:
            return {"error": "name is required"}
        if not re.match(r"^https?://", url, re.IGNORECASE):
            return {"error": "url must start with http(s)://"}
        items = custom_sources()
        if any(s.get("name") == name for s in items):
            return {"error": "duplicated name"}
        if any(s.get("url") == url for s in items):
            return {"error": "duplicated url"}
        items.append({"name": name, "url": url, "vpn": bool(body.get("vpn", True))})
        save_json(CUSTOM_SOURCES, items)
        return {"sources": items}

    # ---- 静态文件 ----
    def serve_static(self, path):
        # 不把请求路径拼进文件名。即使登录后也不能读取源码、配置或运行数据。
        rel = PUBLIC_ASSETS.get(path) or APP_ASSETS.get(path)
        if rel is None:
            self.send_text("404 not found", 404)
            return
        target = os.path.normpath(os.path.join(os.path.realpath(WEB_DIR), rel))
        # 资源文件或图标目录指向其他位置时也拒绝提供。
        if os.path.realpath(target) != target or not os.path.isfile(target):
            self.send_text("404 not found", 404)
            return
        ctype = mimetypes.guess_type(target)[0] or "application/octet-stream"
        if target.endswith(".webmanifest"):
            ctype = "application/manifest+json"
        elif target.endswith(".js"):
            ctype = "text/javascript; charset=utf-8"
        elif ctype.startswith("text/") or target.endswith((".html", ".css", ".json")):
            ctype += "; charset=utf-8"
        with open(target, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        # 静态资源一律每次向服务器确认：改完代码，手机下次打开就是新版
        # （配合 sw.js 的网络优先策略；文件都很小，不值得为它冒「看到旧版」的风险）
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # ---- 正文代理 ----
    def serve_original(self):
        raw = (self._query().get("url") or [""])[0]
        url = webvpn_backend.unwrap(raw)
        if not re.match(r"^https?://", url, re.IGNORECASE):
            self.send_text("bad url", 400)
            return
        host = urlsplit(url).hostname or ""
        # 禁止借这个接口探内网
        if host in ("localhost", "127.0.0.1", "0.0.0.0") or host.startswith(("10.", "192.168.", "169.254.")):
            self.send_text("forbidden host", 403)
            return
        html = webvpn_backend.fetch(url, timeout=20)
        if not html:
            self.send_text(_original_page("打开失败", "抓不到这个页面。可能需要在电脑端重新配置 WebVPN 会话，或该链接已失效。", url), 502)
            return
        title = extract_title(html, "") or host
        text = html_to_text(html)
        self.send_text(_original_page(title, text, url))


def _original_page(title, body, url):
    import html as _html
    t = _html.escape(title or "")
    b = _html.escape(body or "")
    u = _html.escape(url or "")
    return """<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>%s</title>
<style>
  :root { color-scheme: light; }
  body { margin:0; padding:calc(16px + env(safe-area-inset-top)) 18px calc(32px + env(safe-area-inset-bottom));
         font:16px/1.75 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
         color:#111827; background:#fff; max-width:720px; margin:0 auto; -webkit-text-size-adjust:100%%; }
  h1 { font-size:20px; line-height:1.45; margin:8px 0 16px; }
  pre { white-space:pre-wrap; word-break:break-word; font:inherit; margin:0; }
  .bar { display:flex; justify-content:space-between; align-items:center; gap:12px;
         padding-bottom:12px; border-bottom:1px solid #e5e7eb; margin-bottom:18px; }
  .bar a { color:#2563eb; text-decoration:none; font-size:15px; }
  .src { color:#6b7280; font-size:12px; word-break:break-all; }
</style></head><body>
<div class="bar"><a href="/">← 返回列表</a><a href="%s" target="_blank" rel="noopener">原始链接</a></div>
<h1>%s</h1><pre>%s</pre>
<div class="src">%s</div>
</body></html>""" % (t, u, t, b, u)


# ----------------------------- 启动 -----------------------------

def lan_ips():
    ips = []
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        for info in infos:
            ip = info[4][0]
            if ip and not ip.startswith(("127.", "169.254.")) and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips


def main():
    ap = argparse.ArgumentParser(description="HDU 信息整合 Web 版服务")
    ap.add_argument("--port", type=int, default=8088)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    os.makedirs(DATA_DIR, exist_ok=True)
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print("HDU 信息整合 · Web 版")
    print("  本机访问 : http://127.0.0.1:%d" % args.port)
    for ip in lan_ips():
        print("  局域网   : http://%s:%d" % (ip, args.port))
    print("  WebVPN   : %s" % ("已配置 cookie" if webvpn_backend.has_webvpn_cookie() else "未配置（校内直连可省略）"))
    print("  Web Push : %s" % ("可用" if PUSH_AVAILABLE else "不可用（缺 pywebpush）"))
    print("  登录密码 : %s" % (
        "已配置（更改后重启服务生效）"
        if auth_mod.configured() else "未配置！请设置 private_config.json 的 web_password"))
    nd = load_json(NOTIFY_FILE, DEFAULT_NOTIFY)
    print("  每日抓取 : %02d:%02d（推送 %s）" % (
        int(nd.get("hour", 9)), int(nd.get("minute", 0)),
        "开" if nd.get("enabled") else "关"))
    threading.Thread(target=scheduler_loop, daemon=True).start()
    print("  Ctrl+C 停止")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
