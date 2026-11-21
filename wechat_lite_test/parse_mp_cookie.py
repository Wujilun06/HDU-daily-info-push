#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
从「Copy as cURL」文本 / 纯 Cookie 串 中提取 mp.weixin.qq.com 后台 Cookie，
写入项目根 private_config.json 的 mp_cookie（保留其它已有键）。

为什么用 cURL：Application 面板里 Value 列是**截断显示**的（带 ...），
手动复制会漏字符；而请求头里的 Cookie 是完整的，Copy as cURL 一次带走全部。

支持两种 cURL 格式：
  - bash：行尾用 \ 续行，-H 'Cookie: ...' 或 -b 'cookie'
  - Windows cmd (cmd.exe)：行尾用 ^ 续行，引号写成 ^"，如 -b ^"cookie^"

用法
----
  python parse_mp_cookie.py                      # 读同目录 cookie_curl.txt
  python parse_mp_cookie.py some.txt             # 读指定文件
  python parse_mp_cookie.py --text "slave_sid=..; bizuin=.."   # 直接给串
  python parse_mp_cookie.py --dry-run            # 只预览，不写文件

注意：脚本只做本地解析/落盘，不联网、不登录。
"""
import json
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.normpath(os.path.join(SCRIPT_DIR, "..", "private_config.json"))

# cURL 里 Cookie 头：-H 'Cookie: xxx' / -H "Cookie: xxx" / --header 'Cookie: xxx'
COOKIE_HDR_RE = re.compile(
    r"""(?:-H|--header)\s+['"]Cookie:\s*(.*?)['"]""",
    re.IGNORECASE | re.DOTALL,
)
# cURL 的 -b/--cookie 参数：-b 'cookie' / --cookie "cookie"
COOKIE_B_RE = re.compile(
    r"""(?:-b|--cookie)\s+['"](.*?)['"]""",
    re.IGNORECASE | re.DOTALL,
)
# cURL 的 URL 里 token=xxx（mp 后台 token 通常是纯数字）
TOKEN_URL_RE = re.compile(r"[?&]token=(\d+)")

# 判断 mp 后台关键字段（只报告有无，不打印值）
KEY_FIELDS = ["slave_sid", "slave_user", "data_ticket", "bizuin", "wuin", "xid"]


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def extract_cookie(raw):
    """从 cURL（bash 或 Windows cmd）或纯 cookie 串里取出 cookie 字符串。返回 (cookie, token)。"""
    text = raw

    # 1) 合并 Windows cmd 行尾续行：行尾 " ^" + 换行 -> 空格
    text = re.sub(r"[ \t]*\^[ \t]*\r?\n", " ", text)
    # 2) 还原 cmd 转义：^" -> "  ^| -> |  ^& -> & ...（^ 后跟非字母数字）
    text = re.sub(r"\^([^A-Za-z0-9\s])", r"\1", text)
    # 3) 合并 bash 续行（行尾反斜杠 + 换行），再压缩空白
    text = text.replace("\\\n", " ").replace("\\\r\n", " ")
    text = re.sub(r"\s+", " ", text).strip()

    token = None
    m_tok = TOKEN_URL_RE.search(text)
    if m_tok:
        token = m_tok.group(1)

    # 4) 优先按 curl 的 -b/--cookie 提取
    m = COOKIE_B_RE.search(text)
    if not m:
        # 5) 退回 -H 'Cookie: ...'
        m = COOKIE_HDR_RE.search(text)
    if m:
        cookie = m.group(1).strip()
    else:
        # 6) 若不是 cURL，则把整段当纯 cookie 串
        if "=" in text and (";" in text or text.count("=") == 1):
            cookie = text
        else:
            cookie = ""

    # 规范化：去掉可能的首尾引号、压缩多余空白
    cookie = cookie.strip().strip('"').strip("'")
    cookie = re.sub(r"\s*;\s*", "; ", cookie)
    return cookie, token


def parse_cookie_names(cookie):
    names = []
    for part in cookie.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        names.append(part.split("=", 1)[0].strip())
    return names


def main():
    args = sys.argv[1:]
    dry_run = "--dry-run" in args
    text_arg = None
    if "--text" in args:
        i = args.index("--text")
        if i + 1 < len(args):
            text_arg = args[i + 1]
        args = args[:i] + args[i + 2:]

    if text_arg is not None:
        raw = text_arg
        src = "<--text>"
    else:
        files = [a for a in args if not a.startswith("--")]
        path = files[0] if files else os.path.join(SCRIPT_DIR, "cookie_curl.txt")
        if not os.path.exists(path):
            print("⚠️ 找不到输入文件：%s" % path)
            print("   请在 Network 面板右键请求 → Copy → Copy as cURL，")
            print("   粘贴保存为 %s 后再运行本脚本。" % os.path.join(SCRIPT_DIR, "cookie_curl.txt"))
            return 2
        raw = read_text(path)
        src = path

    cookie, token = extract_cookie(raw)
    if not cookie:
        print("❌ 未能从输入中解析出 Cookie。请确认粘贴的是 Copy as cURL 的内容（含 -H 'Cookie: ...' 或 -b '...'）。")
        return 1

    names = parse_cookie_names(cookie)
    print("来源：%s" % src)
    print("Cookie 长度：%d 字符 ｜ 键数：%d" % (len(cookie), len(names)))
    print("包含字段：%s" % ", ".join(names))
    miss = [k for k in KEY_FIELDS if k not in names]
    if miss:
        print("⚠️ 缺少关键字段：%s" % ", ".join(miss))
        print("   若缺 slave_sid/slave_user，请确认是在**已登录后台**状态下、从真实请求头复制的。")
    else:
        print("✅ 关键字段齐全（%s）" % "/".join(KEY_FIELDS))
    if token:
        print("从 URL 解析到 token=%s" % token)

    if dry_run:
        print("\n[dry-run] 预览完毕，未写文件。")
        return 0

    cfg = {}
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception as e:
            print("⚠️ 现有 private_config.json 解析失败（%s），将新建。" % e)
            cfg = {}

    cfg["mp_cookie"] = cookie
    if token:
        old = cfg.get("mp_token")
        cfg["mp_token"] = token
        if old and old != token:
            print("已用新 token=%s 覆盖旧 token=%s（与本次 cookie 同属新会话，必须配套）" % (token, old))
        else:
            print("已写入 mp_token=%s" % token)

    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print("\n✅ 已写入 %s 的 mp_cookie" % CONFIG_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
