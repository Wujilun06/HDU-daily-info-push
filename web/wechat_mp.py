"""公众号文章：从微信内置浏览器 History 拿「打开过」的文章链接，再抓文章页。

为什么走这条路：
  微信 4.2 的公众号消息正文/链接**不落** `biz_message_0.db`（那里只有关注时的欢迎语），
  但用户在微信里点开的文章会出现在内置浏览器（Radium/xweb）的 Chromium History 里，
  标题和 URL 都在。拿 URL 去抓文章页，还能拿到公众号名和发布时间。

局限：只能拿到**打开过**的文章；没点开的推文只有会话摘要里的标题，没有链接。

数据流：
  History(multitab_<hash>/History) -> url -> 抓 mp.weixin.qq.com/s/... -> 标题/公众号/时间/摘要
"""
import glob
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
from datetime import datetime

import requests
from bs4 import BeautifulSoup

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_PATH = os.path.join(HERE, "data", "wechat_articles.json")

UA = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )
}
# Chromium 时间戳：1601-01-01 起的微秒
CHROME_EPOCH_OFFSET = 11644473600


def _history_dirs():
    base = os.path.join(os.environ.get("APPDATA", ""),
                        "Tencent", "xwechat", "radium", "web", "profiles")
    return glob.glob(os.path.join(base, "**", "History"), recursive=True)


def _read_history(days=30, per_db=50):
    """返回 [{'url','title','visit_time'}]，按访问时间倒序。

    History 可能被微信占用，先复制到临时目录再读。
    """
    cutoff = int((time.time() + CHROME_EPOCH_OFFSET) * 1_000_000) - days * 86400 * 1_000_000
    found = {}
    for src in _history_dirs():
        tmpdir = tempfile.mkdtemp(prefix="hdu_hist_")
        dst = os.path.join(tmpdir, "History")
        try:
            shutil.copy2(src, dst)
            for suffix in ("-wal", "-journal"):
                if os.path.exists(src + suffix):
                    shutil.copy2(src + suffix, dst + suffix)
        except OSError:
            continue
        try:
            con = sqlite3.connect(dst)
            rows = con.execute(
                "select url, title, last_visit_time from urls "
                "where url like 'https://mp.weixin.qq.com/s%' "
                "and last_visit_time >= ? order by last_visit_time desc limit ?",
                (cutoff, per_db),
            ).fetchall()
            con.close()
        except sqlite3.Error:
            continue
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
        for url, title, ts in rows:
            url = (url or "").split("#")[0]
            if not url:
                continue
            if url not in found or ts > found[url]["visit_time"]:
                found[url] = {"url": url, "title": title or "", "visit_time": ts}
    return sorted(found.values(), key=lambda x: x["visit_time"], reverse=True)


def _clean_text(s):
    return re.sub(r"\s+", " ", s or "").strip()


def _fetch_article(url, timeout=25):
    """抓文章页，返回 {title, account, published, summary}；失败返回 None。"""
    try:
        r = requests.get(url, headers=UA, timeout=timeout)
        if not r.ok:
            return None
        r.encoding = "utf-8"
        html = r.text
    except requests.RequestException as e:  # noqa: BLE001
        print(f"[warn] 公众号文章抓取失败 {url} -> {e}")
        return None

    soup = BeautifulSoup(html, "html.parser")
    og = soup.find("meta", property="og:title")
    title = _clean_text(og["content"]) if og and og.get("content") else ""

    account = ""
    m = re.search(r"user_name:\s*'([^']+)'[^}]*nick_name:\s*'([^']+)'", html)
    if m:
        account = _clean_text(m.group(2))
    if not account:
        node = soup.find(id="js_name")
        if node:
            account = _clean_text(node.get_text())

    ct = 0
    m = re.search(r"var\s+ct\s*=\s*['\"]?(\d{9,12})", html)
    if m:
        ct = int(m.group(1))
    published = datetime.fromtimestamp(ct).strftime("%Y-%m-%d") if ct else ""

    summary = ""
    desc = soup.find("meta", property="og:description")
    if desc and desc.get("content"):
        summary = _clean_text(desc["content"])
    if not summary:
        body = soup.find(id="js_content")
        if body:
            summary = _clean_text(body.get_text(" "))[:180]

    if not title:
        return None
    return {
        "title": title,
        "account": account or "公众号",
        "published": published,
        "summary": summary,
    }


def _load_cache():
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache):
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    tmp = CACHE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CACHE_PATH)


def fetch_recent(days=30, max_new=8):
    """读取最近打开过的公众号文章，返回统一文章结构。

    抓过的页面结果缓存在 data/wechat_articles.json（标题/公众号/时间/摘要），
    只有缓存里没有的 URL 才去抓，避免每次刷新都打微信。
    """
    cache = _load_cache()
    out, new_count = [], 0
    for item in _read_history(days=days):
        url = item["url"]
        meta = cache.get(url)
        if not meta:
            if new_count >= max_new:
                continue
            fetched = _fetch_article(url)
            if not fetched:
                continue
            meta = fetched
            cache[url] = meta
            new_count += 1
        out.append({
            "title": meta.get("title") or item["title"] or "(无标题)",
            "link": url,
            "source": meta.get("account") or "公众号",
            "site": "公众号",
            "category": "公众号",
            "published": meta.get("published") or "",
            "summary": meta.get("summary") or "",
            "jwc_related": False,
        })
    if new_count:
        _save_cache(cache)
    out.sort(key=lambda x: x.get("published") or "", reverse=True)
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    arts = fetch_recent()
    if args.json:
        print(json.dumps(arts, ensure_ascii=False, indent=2))
    else:
        print(f"共 {len(arts)} 篇公众号文章")
        for a in arts:
            print(" ", a["published"], "|", a["source"], "|", a["title"][:46])


if __name__ == "__main__":
    main()
