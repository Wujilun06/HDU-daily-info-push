#!/usr/bin/env python3
"""
capture_helper.py —— 公众号抓包导出文件 → private_config.json 自动落盘

用途
----
你在 Fiddler / Charles 里抓到了 PC 微信浏览公众号时发出的
`mp.weixin.qq.com/mp/profile_ext?action=getmsg` 请求后，把会话**导出**成文件，
本脚本自动解析并抽出抓取所需全部字段，直接写进项目根的 `private_config.json`：

  - `wechat_cookie`      ：请求头里的 Cookie 整段（含 pass_ticket / wxuin / wxtokenkey）
  - `wechat_biz`         ：URL 里的 __biz（目标公众号）
  - `wechat_appmsg_token`：URL 里的 appmsg_token（⚠️ 只存在于 URL，不在 Cookie 里）
  - `wechat_pass_ticket` ：URL 里的 pass_ticket（Cookie 里也有，URL 优先）

支持的导入格式
--------------
  1. HAR（`.har`）           —— Fiddler「Export → HTTPArchive v1.2」/ Charles「Export → HAR」
  2. Fiddler 原生（`.saz`）   —— Fiddler 直接 Save 的会话包（ZIP 内 raw/*_c.txt）
  3. 纯文本（`.txt`）         —— 手工粘贴的单个请求（首行 `GET <URL> HTTP/1.1` + 头部）

⚠️ 本脚本**只解析你提供的导出文件**，不联网、不登录、不扫码、不抓任何凭证。
   所有微信会话数据都来自你本人在微信客户端侧抓到的流量。

用法
----
  python capture_helper.py                      # 扫描脚本目录下的 *.har / *.saz / *.txt
  python capture_helper.py path/to/session.har  # 指定单个文件
  python capture_helper.py path/to/exports/     # 指定目录
  python capture_helper.py --dry-run session.har# 只打印将要写入的内容，不修改文件
"""
import os
import sys
import json
import zipfile
import argparse
from urllib.parse import urlparse, parse_qs

# 项目根 private_config.json（wechat_lite_test 的上一级）
PRIVATE_CONFIG_PATH = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "private_config.json")
)

MP_HOST = "mp.weixin.qq.com"
PROFILE_MARK = "profile_ext"


def _cookie_val(cookie, key):
    """从 Cookie 串里取某个字段的值"""
    for item in (cookie or "").split(";"):
        item = item.strip()
        if "=" in item:
            k, v = item.split("=", 1)
            if k.strip() == key:
                return v.strip()
    return ""


def _parse_request_text(text):
    """解析 `GET <url> HTTP/1.1` + 头部 形式的纯文本请求，返回 (url, cookie)。"""
    url, cookie = "", ""
    lines = text.splitlines()
    if not lines:
        return url, cookie
    # 首行可能是「GET https://... HTTP/1.1」或「GET /mp/... HTTP/1.1」
    first = lines[0].strip()
    parts = first.split()
    if len(parts) >= 2:
        url = parts[1]
    for line in lines[1:]:
        if line.lower().startswith("cookie:"):
            cookie = line.split(":", 1)[1].strip()
    return url, cookie


def _extract_from_url(url):
    """从 profile_ext 的 URL 里取出 __biz / appmsg_token / pass_ticket。"""
    q = parse_qs(urlparse(url).query)
    return {
        "biz": q.get("__biz", [""])[0],
        "appmsg_token": q.get("appmsg_token", [""])[0],
        "pass_ticket": q.get("pass_ticket", [""])[0],
    }


def _name_from_response(body_text):
    """从 profile_ext 响应体里尝试解析 nick_name 作为友好名。"""
    if not body_text:
        return ""
    try:
        data = json.loads(body_text)
        return data.get("nick_name", "") or ""
    except Exception:
        return ""


def _make_record(url, cookie, resp_body=""):
    u = _extract_from_url(url)
    # pass_ticket 不在 URL 时退而从 Cookie 抠
    pass_ticket = u["pass_ticket"] or _cookie_val(cookie, "pass_ticket")
    return {
        "url": url,
        "cookie": cookie,
        "biz": u["biz"],
        "appmsg_token": u["appmsg_token"],
        "pass_ticket": pass_ticket,
        "name": _name_from_response(resp_body),
    }


# ------------------------- 各格式解析器 -------------------------

def parse_har(path):
    """解析 HAR（HTTP Archive），返回 record 列表。"""
    recs = []
    with open(path, "r", encoding="utf-8") as f:
        har = json.load(f)
    for entry in har.get("log", {}).get("entries", []):
        req = entry.get("request", {})
        url = req.get("url", "")
        if MP_HOST not in url:
            continue
        cookie = ""
        for h in req.get("headers", []):
            if h.get("name", "").lower() == "cookie":
                cookie = h.get("value", "")
        resp_body = ""
        try:
            resp_body = entry.get("response", {}).get("content", {}).get("text", "") or ""
        except Exception:
            resp_body = ""
        recs.append(_make_record(url, cookie, resp_body))
    return recs


def parse_saz(path):
    """解析 Fiddler .saz（ZIP，请求头在 raw/NN_c.txt）。"""
    recs = []
    with zipfile.ZipFile(path) as z:
        names = sorted(n for n in z.namelist() if n.lower().endswith("_c.txt"))
        for n in names:
            text = z.read(n).decode("utf-8", "replace")
            url, cookie = _parse_request_text(text)
            if MP_HOST not in url:
                continue
            recs.append(_make_record(url, cookie))
    return recs


def parse_txt(path):
    """解析纯文本（手工粘贴的单个请求）。"""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()
    url, cookie = _parse_request_text(text)
    if MP_HOST not in url:
        return []
    return [_make_record(url, cookie)]


def parse_any(path):
    low = path.lower()
    if low.endswith(".har"):
        return parse_har(path)
    if low.endswith(".saz"):
        return parse_saz(path)
    if low.endswith(".txt"):
        return parse_txt(path)
    # 不知扩展名：先试 HAR（JSON），再试 saz（ZIP），最后 txt
    try:
        return parse_har(path)
    except Exception:
        pass
    try:
        return parse_saz(path)
    except Exception:
        pass
    return parse_txt(path)


# ------------------------- 聚合 + 落盘 -------------------------

def pick_best(records):
    """选「最像有效 profile_ext」的记录：biz 与 appmsg_token 都非空优先。"""
    cand = [r for r in records if r["biz"]]
    if not cand:
        return None
    cand.sort(key=lambda r: (bool(r["appmsg_token"]), bool(r["pass_ticket"])), reverse=True)
    return cand[0]


def build_config(existing, records):
    """把抓到的记录合并成 private_config.json 片段，返回 (new_config, accounts)。"""
    by_biz = {}
    for r in records:
        if r["biz"]:
            by_biz.setdefault(r["biz"], r)  # 同一 biz 取先遇到的一条
    accounts = []
    for biz, r in by_biz.items():
        accounts.append({
            "name": r["name"] or f"biz_{biz[:8]}",
            "biz": biz,
            "cookie": r["cookie"],
            "appmsg_token": r["appmsg_token"],
            "pass_ticket": r["pass_ticket"],
        })

    out = dict(existing)
    if accounts:
        a0 = accounts[0]
        out["wechat_cookie"] = a0["cookie"]
        out["wechat_biz"] = a0["biz"]
        out["wechat_name"] = a0["name"]
        if a0["appmsg_token"]:
            out["wechat_appmsg_token"] = a0["appmsg_token"]
        else:
            out.pop("wechat_appmsg_token", None)
        if a0["pass_ticket"]:
            out["wechat_pass_ticket"] = a0["pass_ticket"]
        else:
            out.pop("wechat_pass_ticket", None)
        # 账号列表（每条自带 appmsg_token / pass_ticket，scraper 优先读它）
        out["wechat_accounts"] = accounts
    return out, accounts


def load_existing_config():
    if os.path.exists(PRIVATE_CONFIG_PATH):
        try:
            with open(PRIVATE_CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[警告] 读取现有 {PRIVATE_CONFIG_PATH} 失败：{e}，将新建")
    return {}


def main():
    ap = argparse.ArgumentParser(description="抓包导出文件 → private_config.json 自动落盘")
    ap.add_argument("path", nargs="?", help="导出文件路径或目录（缺省扫描脚本目录）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将要写入的内容，不修改文件")
    args = ap.parse_args()

    targets = []
    if args.path:
        if os.path.isdir(args.path):
            for fn in sorted(os.listdir(args.path)):
                if fn.lower().endswith((".har", ".saz", ".txt")):
                    targets.append(os.path.join(args.path, fn))
        else:
            targets.append(args.path)
    else:
        here = os.path.dirname(os.path.abspath(__file__))
        for fn in sorted(os.listdir(here)):
            if fn.lower().endswith((".har", ".saz", ".txt")):
                targets.append(os.path.join(here, fn))

    if not targets:
        print("未找到任何 .har / .saz / .txt 导出文件。")
        print("请把 Fiddler/Charles 导出的文件放到脚本目录，或用 `python capture_helper.py <文件>` 指定。")
        sys.exit(2)

    records = []
    for t in targets:
        try:
            recs = parse_any(t)
            if recs:
                print(f"  ✓ 解析 {os.path.basename(t)} → {len(recs)} 条 mp.weixin.qq.com 请求")
                records.extend(recs)
        except Exception as e:
            print(f"  ✗ 解析 {os.path.basename(t)} 失败：{e}")

    records = [r for r in records if r["biz"] or MP_HOST in r["url"]]
    if not records:
        print("\n在这些文件里没找到指向 mp.weixin.qq.com 的请求。")
        print("请确认导出的是包含「浏览公众号历史文章」时段流量的会话。")
        sys.exit(2)

    existing = load_existing_config()
    new_cfg, accounts = build_config(existing, records)

    # ---- 报告 ----
    print("\n==================== 解析结果 ====================")
    best = pick_best(records)
    print(f"发现 mp.weixin.qq.com 请求：{len(records)} 条")
    print(f"涉及不同公众号(__biz)：{len({r['biz'] for r in records if r['biz']})}")
    for i, a in enumerate(accounts, 1):
        print(f"  [{i}] {a['name']}  biz={a['biz'][:20]}...")
        print(f"      appmsg_token={'有' if a['appmsg_token'] else '❌缺失'}"
              f"  pass_ticket={'有' if a['pass_ticket'] else '❌缺失'}"
              f"  cookie长度={len(a['cookie'])}")
    if best and not best["appmsg_token"]:
        print("\n⚠️ 警告：未从 URL 中解析到 appmsg_token！")
        print("   appmsg_token 仅存在于 profile_ext 请求的 URL 查询串里（不在 Cookie）。")
        print("   请确认抓到的是带 ?action=getmsg&appmsg_token=... 的请求，否则抓取会失败。")
    print("===================================================")

    if args.dry_run:
        print("\n[DRY-RUN] 下列内容将被写入 private_config.json（未实际修改）：")
        print(json.dumps(new_cfg, ensure_ascii=False, indent=2))
        return

    with open(PRIVATE_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(new_cfg, f, ensure_ascii=False, indent=2)
    print(f"\n✅ 已写入 {PRIVATE_CONFIG_PATH}")
    print("   接下来运行 `python run.py`（或双击 run_wechat.bat）即可抓取。")
    print("   注意 appmsg_token 分钟级有效，请抓到后尽快运行。")


if __name__ == "__main__":
    main()
