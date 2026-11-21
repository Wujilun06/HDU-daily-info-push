#!/usr/bin/env python3
"""
微信公众号文章抓取库（个人微信会话 cookie 通道）

机制
----
走 `https://mp.weixin.qq.com/mp/profile_ext?action=getmsg&__biz=<目标号>`，
用**个人微信（聊天号）的会话 Cookie**（`pass_ticket` / `appmsg_token` / `wxuin` / `wxtokenkey`）
拉取某个公众号的历史文章列表。不需要拥有公众号，也不需要任何登录/扫码动作——
本脚本只消费一段已经存在的 cookie 字符串（由用户在微信客户端侧取得后填入 private_config.json）。

配置来源（按优先级）
------------------
1. 命令行 `--cookie` + `--biz`（调试用）
2. 项目根 `private_config.json` 的 `wechat_accounts` 列表，或 `wechat_cookie` + `wechat_biz`

⚠️ 本脚本**绝不执行任何形式的登录 / 扫码 / 打开浏览器抓凭证**；
   任何需要账号凭证的环节都由用户自行完成，脚本只读取已填好的 cookie。
"""
import json
import os
import sys
import time
import argparse
import urllib.request
import urllib.parse
from datetime import datetime

# 项目根 private_config.json（wechat_lite_test 的上一级）
PRIVATE_CONFIG_PATH = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "private_config.json")
)


def build_headers(cookie):
    """构建请求头（UA 伪装成 iOS 微信内置浏览器）"""
    return {
        "Cookie": cookie,
        "User-Agent": (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 26_3_1 like Mac OS X) "
            "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 "
            "MicroMessenger/8.0.70(0x18004624) NetType/WIFI Language/zh_CN"
        ),
        "Referer": "https://mp.weixin.qq.com/",
        "X-Requested-With": "XMLHttpRequest",
    }


def _cookie_params(cookie):
    """从 cookie 串里挑出 profile_ext 需要的几个参数（wxuin / wxtokenkey / pass_ticket）。

    注意：appmsg_token **不在** Cookie 里（只在 profile_ext 请求的 URL 查询串中），
    因此这里不期望从 cookie 取到它，真正的 appmsg_token 由显式参数传入。
    """
    params = {}
    for item in cookie.split(";"):
        item = item.strip()
        if "=" in item:
            key, val = item.split("=", 1)
            key = key.strip()
            val = val.strip()
            if key == "pass_ticket":
                params["pass_ticket"] = val
            elif key == "wxtokenkey":
                params["wxtoken"] = val
            elif key == "wxuin":
                params["wxuin"] = val
    return params


def fetch_articles(cookie, biz, offset=0, count=10, appmsg_token=None, pass_ticket=None):
    """获取单页文章。返回 (raw_list, msg_count, can_continue)；失败返回 (None, 0, 0)。

    注意：ret != 0 一律视为「本页失败」并优雅退出（不抛异常、不重试），
    由调用方决定是否继续——常见 ret 值：
      -3  无会话 / cookie 失效（需要用户重新提供新鲜 cookie）
      0   成功

    appmsg_token 仅存在于 URL（微信客户端当场签发，分钟级有效），pass_ticket 在
    URL 与 Cookie 中都有；显式传入的参数优先于从 Cookie 解析到的。
    """
    params = _cookie_params(cookie)
    if pass_ticket:
        params["pass_ticket"] = pass_ticket
    if appmsg_token:
        params["appmsg_token"] = appmsg_token
    base = (
        "https://mp.weixin.qq.com/mp/profile_ext?action=getmsg"
        f"&__biz={urllib.parse.quote(biz)}&f=json&offset={offset}&count={count}"
        f"&is_ok=1&scene=126&sessionid={int(time.time())}"
    )
    for k, v in params.items():
        base += f"&{k}={urllib.parse.quote(v)}"

    try:
        req = urllib.request.Request(base, headers=build_headers(cookie))
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"  [网络/解析错误] offset={offset}: {e}")
        return None, 0, 0

    if data.get("ret") != 0:
        print(f"  [接口拒绝] ret={data.get('ret')}, errmsg={data.get('errmsg')}")
        return None, 0, 0

    try:
        general = json.loads(data.get("general_msg_list", '{"list":[]}'))
    except Exception:
        general = {"list": []}
    raw = general.get("list", [])
    return raw, data.get("msg_count", 0), data.get("can_msg_continue", 0)


def parse_articles(raw_list):
    """把原始报文解析成扁平文章列表（主图文 + 多图文子文章）"""
    articles = []
    for item in raw_list:
        comm = item.get("comm_msg_info", {})
        app = item.get("app_msg_ext_info", {})
        ts = comm.get("datetime", 0)
        if not ts:
            continue
        try:
            dt = datetime.fromtimestamp(ts)
        except Exception:
            continue

        def make(sub, is_multi):
            title = sub.get("title", "")
            if not title:
                return None
            return {
                "title": title,
                "date": dt.strftime("%Y-%m-%d"),
                "datetime": dt.isoformat(),
                "year": dt.year,
                "month": dt.month,
                "url": (sub.get("content_url") or "").replace("&amp;", "&"),
                "cover": sub.get("cover", ""),
                "author": sub.get("author", ""),
                "digest": sub.get("digest", ""),
                "type": "multi" if is_multi else "single",
            }

        m = make(app, app.get("is_multi", 0))
        if m:
            articles.append(m)
        for sub in app.get("multi_app_msg_item_list", []):
            s = make(sub, True)
            if s:
                articles.append(s)
    return articles


def deduplicate(articles):
    seen = set()
    out = []
    for a in articles:
        key = (a["title"], a["date"])
        if key not in seen:
            seen.add(key)
            out.append(a)
    return out


def scrape(cookie, biz, name="公众号", count=10, delay=0.5, max_pages=100,
           appmsg_token=None, pass_ticket=None):
    """抓取某个账号的全部历史文章，返回扁平文章列表（已解析、去重、按时间倒序）。"""
    all_raw = []
    offset = 0
    pages = 0
    while offset < max_pages * count and pages < max_pages:
        raw, msg_count, can_continue = fetch_articles(
            cookie, biz, offset, count, appmsg_token=appmsg_token, pass_ticket=pass_ticket
        )
        if raw is None:
            print(f"  [{name}] 第 {pages+1} 页失败，停止翻页")
            break
        if not raw and offset > 0:
            break
        all_raw.extend(raw)
        print(f"  [{name}] offset={offset} 取到 {len(raw)} 条（累计 {len(all_raw)}）")
        if not can_continue or msg_count == 0:
            break
        offset += count
        pages += 1
        time.sleep(delay)

    articles = deduplicate(parse_articles(all_raw))
    articles.sort(key=lambda x: x["datetime"], reverse=True)
    return articles


# ------------------------- 配置加载 -------------------------

def load_private_config():
    if not os.path.exists(PRIVATE_CONFIG_PATH):
        return {}
    try:
        with open(PRIVATE_CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[警告] 读取 {PRIVATE_CONFIG_PATH} 失败：{e}")
        return {}


def resolve_accounts(cfg, cli_cookie=None, cli_biz=None, cli_name=None,
                     cli_appmsg_token=None, cli_pass_ticket=None):
    """返回账号列表 [{name, biz, cookie, appmsg_token, pass_ticket}]。

    优先级：命令行 > wechat_accounts 列表 > (wechat_cookie + wechat_biz)。
    任一账号缺 cookie 或 biz 都会被跳过并提示。
    appmsg_token / pass_ticket 优先用显式传入或账号自身的，否则回退全局
    wechat_appmsg_token / wechat_pass_ticket。
    """
    accounts = []
    if cli_cookie and cli_biz:
        accounts.append({
            "name": cli_name or "公众号", "biz": cli_biz, "cookie": cli_cookie,
            "appmsg_token": cli_appmsg_token, "pass_ticket": cli_pass_ticket,
        })
        return accounts

    if isinstance(cfg.get("wechat_accounts"), list):
        for a in cfg["wechat_accounts"]:
            if not isinstance(a, dict):
                continue
            cookie = a.get("cookie") or cfg.get("wechat_cookie")
            biz = a.get("biz")
            name = a.get("name") or "公众号"
            if not cookie or not biz:
                print(f"[跳过] 账号「{name}」缺少 cookie 或 biz，请补全")
                continue
            accounts.append({
                "name": name, "biz": biz, "cookie": cookie,
                "appmsg_token": a.get("appmsg_token") or cfg.get("wechat_appmsg_token"),
                "pass_ticket": a.get("pass_ticket") or cfg.get("wechat_pass_ticket"),
            })
        return accounts

    cookie = cfg.get("wechat_cookie")
    biz = cfg.get("wechat_biz")
    if cookie and biz:
        accounts.append({
            "name": cfg.get("wechat_name") or "公众号", "biz": biz, "cookie": cookie,
            "appmsg_token": cfg.get("wechat_appmsg_token"),
            "pass_ticket": cfg.get("wechat_pass_ticket"),
        })
    return accounts


# ------------------------- CLI 入口 -------------------------

def main():
    ap = argparse.ArgumentParser(description="微信公众号文章抓取（个人微信 cookie 通道）")
    ap.add_argument("--cookie", help="微信 Cookie 字符串（调试用，优先于配置文件）")
    ap.add_argument("--biz", help="公众号 __biz 参数（调试用）")
    ap.add_argument("--name", help="公众号名称（调试用 / 输出文件名）")
    ap.add_argument("--appmsg-token", help="appmsg_token（调试用，优先于配置文件）")
    ap.add_argument("--pass-ticket", help="pass_ticket（调试用，优先于配置文件）")
    ap.add_argument("--output-dir", default=os.path.dirname(os.path.abspath(__file__)),
                    help="输出目录（默认脚本所在目录）")
    ap.add_argument("--count", type=int, default=10)
    ap.add_argument("--delay", type=float, default=0.5)
    args = ap.parse_args()

    cfg = load_private_config()
    accounts = resolve_accounts(
        cfg, args.cookie, args.biz, args.name,
        cli_appmsg_token=args.appmsg_token, cli_pass_ticket=args.pass_ticket,
    )

    if not accounts:
        print(
            "未在 private_config.json 找到可用的微信账号配置。\n"
            "请在项目根 private_config.json 中填好以下任一种：\n"
            "  方式 A（单账号）：\n"
            '    "wechat_cookie": "<你的微信会话 cookie>",\n'
            '    "wechat_biz": "<目标号 __biz>",\n'
            '    "wechat_name": "公众号显示名（可选）"\n'
            "  方式 B（多账号）：\n"
            '    "wechat_accounts": [{"name":"...","biz":"...","cookie":"..."}]\n'
            "详细取 cookie / __biz 的方法见 wechat_lite_test/README.md。\n"
            "（脚本不会执行任何登录；cookie 需由你本人在微信客户端侧取得后粘贴。）"
        )
        sys.exit(2)

    os.makedirs(args.output_dir, exist_ok=True)
    for acc in accounts:
        print(f"\n▶ 开始抓取：{acc['name']}  (__biz={acc['biz'][:16]}...)")
        arts = scrape(
            acc["cookie"], acc["biz"], acc["name"], args.count, args.delay,
            appmsg_token=acc.get("appmsg_token"), pass_ticket=acc.get("pass_ticket"),
        )
        out_path = os.path.join(args.output_dir, f"{acc['name']}_articles.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(arts, f, ensure_ascii=False, indent=2)
        print(f"✅ {acc['name']} 共 {len(arts)} 篇 → {out_path}")


if __name__ == "__main__":
    main()
