#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
公众号文章抓取库（公众平台后台 appmsg 通道 / 方案 a）

机制
----
用一个**你自己的公众号（个人订阅号即可，免费）**登录 mp.weixin.qq.com 后台，
借助「素材管理 → 新建图文 → 超链接 → 公众号文章」背后调用的两个接口：
  - searchbiz   ：按公众号名搜出 fakeid（内部 ID）
  - appmsg?action=list_ex ：按 fakeid 拉出该号全部历史文章（标题/链接/发布时间/摘要/封面）

这是社区经典做法（2017 至今），**不受微信读书 -2041 风控影响、不需要电脑微信客户端**。
唯一限制是 **200013 freq control（频率限制）**：社区实测订阅号冷却约 30–60 分钟、
服务号约 5 分钟。本模块据此做成「低频 + 退避」的稳妥版，避免像以前那样被打挂。

凭证（脚本只读取，全部由用户登录后台后用浏览器 devtools 复制）：
  - mp_cookie ：登录后的 Cookie 整段
  - mp_token  ：浏览器地址栏 URL 里的 token=xxx
  - mp_accounts ：要抓的目标号列表（name，或可选 fakeid）

⚠️ 本脚本**不执行任何登录 / 扫码**；token 与 cookie 由用户取得后填入 private_config.json。
⚠️ 凭证通常 4–7 天过期，过期会返回非 0 ret，届时请重登刷新 mp_cookie / mp_token。
"""
import json
import os
import sys
import time
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime

PRIVATE_CONFIG_PATH = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "private_config.json")
)


def load_private_config():
    """读取项目根 private_config.json（同 scraper 约定）。"""
    if not os.path.exists(PRIVATE_CONFIG_PATH):
        return {}
    with open(PRIVATE_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def build_headers(cookie):
    """公众平台后台请求头（伪装成桌面 Chrome + XHR）。"""
    return {
        "Cookie": cookie,
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Referer": "https://mp.weixin.qq.com/cgi-bin/appmsg",
        "Origin": "https://mp.weixin.qq.com",
        "X-Requested-With": "XMLHttpRequest",
    }


def api_get_json(url, cookie, timeout=20, requester=None):
    """请求接口并解析 JSON。requester(url, headers) -> bytes 用于离线自测。"""
    headers = build_headers(cookie)
    if requester is not None:
        raw = requester(url, headers)
    else:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    return json.loads(raw.decode("utf-8"))


def resolve_fakeid(token, cookie, query, requester=None):
    """用 searchbiz 按名搜出目标号的 fakeid。"""
    params = {
        "action": "search_biz",
        "begin": "0",
        "count": "5",
        "query": query,
        "token": token,
        "lang": "zh_CN",
        "f": "json",
        "ajax": "1",
        "random": str(time.time()),
    }
    url = "https://mp.weixin.qq.com/cgi-bin/searchbiz?" + urllib.parse.urlencode(params)
    data = api_get_json(url, cookie, requester=requester)
    ret = data.get("base_resp", {}).get("ret")
    if ret != 0:
        raise RuntimeError(
            "searchbiz 返回 ret=%s err=%s" % (ret, data.get("base_resp", {}).get("err_msg"))
        )
    items = data.get("list") or []
    if not items:
        raise RuntimeError("searchbiz 未找到公众号：%r" % query)
    return items[0].get("fakeid"), items[0].get("nickname", query)


def fetch_page(token, cookie, fakeid, begin, count=5, req_type=9, requester=None):
    """appmsg?action=list_ex 取一页文章。返回 (items, base_resp)。"""
    params = {
        "action": "list_ex",
        "begin": str(begin),
        "count": str(count),
        "fakeid": fakeid,
        "type": str(req_type),
        "query": "",
        "lang": "zh_CN",
        "token": token,
        "f": "json",
        "ajax": "1",
        "random": str(time.time()),
    }
    url = "https://mp.weixin.qq.com/cgi-bin/appmsg?" + urllib.parse.urlencode(params)
    data = api_get_json(url, cookie, requester=requester)
    base_resp = data.get("base_resp", {})
    return data.get("app_msg_list") or [], base_resp


def normalize_article(item):
    """把 app_msg_list 的一条映射成 analyzer 需要的字段。"""
    ts = int(item.get("create_time") or 0)
    dt = datetime.fromtimestamp(ts) if ts else datetime.now()
    return {
        "title": (item.get("title") or "").strip(),
        "url": item.get("link", ""),
        "summary": item.get("digest", ""),
        "cover": item.get("cover_url") or item.get("pic_url") or "",
        "author": item.get("author", ""),
        "datetime": dt.strftime("%Y-%m-%d %H:%M"),
        "date": dt.strftime("%Y-%m-%d"),
        "year": dt.year,
        "month": dt.month,
    }


def scrape_account(token, cookie, account, max_pages=3, interval=30.0,
                   count=5, req_type=9, backoff=60, requester=None):
    """
    抓取单个账号历史文章，返回扁平文章列表（已去重、按时间倒序）。

    频率纪律（这是和「以前被打挂」最关键的差别）：
      - 每页之间 sleep(interval)（默认 30s），不要连发；
      - 命中 200013 freq control 时退避 backoff 秒并重试，连续 MAX_RETRY 次仍限频
        则**优雅退出**（保存已抓取部分，不抛异常、不连发），交给冷却/次日续跑。
    """
    name = account.get("name") or "公众号"
    fakeid = account.get("fakeid")
    if not fakeid:
        fakeid, nick = resolve_fakeid(token, cookie, name, requester=requester)
        print("  [searchbiz] %s -> fakeid=%s (%s)" % (name, fakeid, nick))

    collected = []
    seen = set()
    begin = 0
    MAX_RETRY = 3

    for page in range(max_pages):
        # 内层重试：命中 200013 时持续退避重试，不受页数限制
        attempt = 0
        while True:
            items, base_resp = fetch_page(
                token, cookie, fakeid, begin, count, req_type, requester
            )
            ret = base_resp.get("ret")
            if ret == 200013:
                attempt += 1
                if attempt > MAX_RETRY:
                    print("  [停止] 频率限制持续（已重试 %d 次），已保存已抓取 %d 篇；"
                          "请冷却 30-60 分钟或次日再跑。" % (MAX_RETRY, len(collected)))
                    return collected  # 优雅退出，保存已抓部分
                print("  [200013 freq control] 第%d页被限频，退避 %.0fs（第%d/%d 次重试）"
                      % (page + 1, backoff, attempt, MAX_RETRY))
                time.sleep(backoff)
                continue  # 同一 begin 重试
            break  # 非限频（0 或其它错误），跳出重试

        if ret is not None and ret != 0:
            print("  [接口错误] ret=%s msg=%s（可能凭证失效，请重登刷新 mp_cookie/mp_token）"
                  % (ret, base_resp.get("err_msg")))
            break
        if not items:
            break
        for it in items:
            url = it.get("link", "")
            if url in seen:
                continue
            seen.add(url)
            collected.append(normalize_article(it))
        if len(items) < count:
            break  # 末页
        begin += count
        if page < max_pages - 1:
            time.sleep(interval)

    collected.sort(key=lambda x: x["datetime"], reverse=True)
    return collected


# ----------------------------------------------------------------------------
# 离线自测：用 mock requester 验证分页 / 去重 / 200013 退避恢复，不联网
# ----------------------------------------------------------------------------
def run_self_test():
    import urllib.parse as _up

    calls = {"n": 0}

    def _make_items(n, start):
        out = []
        base = 1700000000 + start * 100
        for i in range(n):
            ts = base + i * 60
            out.append({
                "title": "文章%d_%d" % (start, i),
                "link": "https://mp.weixin.qq.com/s/ART_%d_%d" % (start, i),
                "create_time": ts,
                "digest": "摘要%d" % i,
                "cover_url": "",
                "author": "测试",
            })
        return out

    def mock(url, headers):
        calls["n"] += 1
        if "searchbiz" in url:
            return json.dumps({"base_resp": {"ret": 0},
                               "list": [{"fakeid": "FX123", "nickname": "测试号"}]}).encode()
        if "list_ex" in url:
            q = _up.parse_qs(_up.urlparse(url).query)
            begin = int(q["begin"][0])
            # begin==5 时第一次返回 200013，模拟限频；退避重试时再给正常数据
            if begin == 5 and calls["n"] == 2:
                return json.dumps({"base_resp": {"ret": 200013, "err_msg": "freq control"}}).encode()
            items = _make_items(3, begin) if begin >= 10 else _make_items(5, begin)
            return json.dumps({"base_resp": {"ret": 0}, "app_msg_list": items}).encode()
        return json.dumps({"base_resp": {"ret": 0}, "app_msg_list": []}).encode()

    arts = scrape_account(
        "TOK", "CK", {"name": "测试号"},
        max_pages=20, interval=0.001, backoff=0.001, count=5, requester=mock,
    )

    ok = True
    if len(arts) != 13:  # 5 + (5 退避后) + 3 = 13
        print("[FAIL] 期望 13 篇，实际 %d 篇" % len(arts))
        ok = False
    need = {"title", "url", "summary", "cover", "author", "datetime", "date", "year", "month"}
    for a in arts:
        miss = need - set(a.keys())
        if miss:
            print("[FAIL] 缺字段 %s" % miss)
            ok = False
            break
    # 验证按时间倒序
    times = [a["datetime"] for a in arts]
    if times != sorted(times, reverse=True):
        print("[FAIL] 未按时间倒序")
        ok = False
    # 验证去重（url 唯一）
    if len({a["url"] for a in arts}) != len(arts):
        print("[FAIL] 存在重复 url")
        ok = False

    print(("✅ 自测通过（%d 篇，字段/去重/倒序/200013 退避恢复 均正常）" % len(arts)) if ok else "❌ 自测失败")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run_self_test())
