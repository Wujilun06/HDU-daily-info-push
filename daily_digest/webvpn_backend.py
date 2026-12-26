"""WebVPN（深信服 Sangfor）主机改写代理通道：URL 改写 + 会话注入。

杭电内网域名（``*.hdu.edu.cn``）在校外/家宽会被 WebVPN 网关重定向到登录壳，
直接请求只能拿到登录页。本模块参照安卓端 ``HduFetcher.toWebvpn()`` 的算法，
把目标 URL 改写成

    https://<host>/<path>
        -> https://https-<host-with-dashes>-<port>.webvpn.hdu.edu.cn/<path>

并带上 ``private_config.json`` 里的 ``webvpn_cookie``（``webvpn-token`` + ``JSESSIONID``）。

使用约定：
  - 校内网络直连可用时**优先直连**（先试直连，拿不到再看是否被拦）；
  - 配置了 cookie 且直连被拦时才走代理，避免无谓地绕一圈；
  - 非 hdu 域名原样直连。
"""
import re
from urllib.parse import urlsplit

import requests

from private_config import load_private_config

UA = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )
}

# 网关登录壳的特征（命中说明请求被 WebVPN 拦到登录页）
_LOGIN_HINT_RE = re.compile(r"(webvpn|iSpring|login)", re.IGNORECASE)


def webvpn_cookie():
    """返回 private_config.json 里的 webvpn_cookie（缺省空串）。"""
    return (load_private_config().get("webvpn_cookie") or "").strip()


def has_webvpn_cookie():
    return bool(webvpn_cookie())


def is_hdu_host(host):
    host = (host or "").lower().rstrip(".")
    return host == "hdu.edu.cn" or host.endswith(".hdu.edu.cn")


def to_webvpn(url):
    """把 hdu 域 URL 改写成 WebVPN 主机改写形式；非 hdu 域原样返回。"""
    try:
        u = urlsplit(url)
    except ValueError:
        return url
    if not is_hdu_host(u.hostname or ""):
        return url
    host = u.hostname
    port = str(u.port) if u.port else "443"
    proxy_host = "https-" + host.replace(".", "-") + "-" + port + ".webvpn.hdu.edu.cn"
    path = u.path or "/"
    query = ("?" + u.query) if u.query else ""
    return "https://" + proxy_host + path + query


def unwrap(url):
    """把 WebVPN 改写地址还原成原始 hdu 地址；不是改写形式就原样返回。"""
    try:
        u = urlsplit(url)
    except ValueError:
        return url
    host = (u.hostname or "").lower()
    m = re.match(r"^https-(.+)-(\d+)\.webvpn\.hdu\.edu\.cn$", host)
    if not m:
        return url
    original_host = m.group(1).replace("-", ".")
    port = m.group(2)
    netloc = original_host + ("" if port == "443" else ":" + port)
    path = u.path or "/"
    query = ("?" + u.query) if u.query else ""
    return "https://" + netloc + path + query


def _decode(resp):
    """解码：官网是 UTF-8，先按 UTF-8 严解，失败再看响应头 charset，
    最后才用 apparent_encoding（charset_normalizer 对中文页常误判成 GBK）。"""
    try:
        return resp.content.decode("utf-8")
    except UnicodeDecodeError:
        pass
    ctype = resp.headers.get("Content-Type", "")
    m = re.search(r"charset=([\w-]+)", ctype, re.IGNORECASE)
    if m:
        try:
            return resp.content.decode(m.group(1), "replace")
        except LookupError:
            pass
    enc = resp.apparent_encoding or resp.encoding or "utf-8"
    return resp.content.decode(enc, "replace")


def _looks_like_login_shell(html, final_url):
    """判断拿到的是不是 WebVPN 登录页。"""
    if "webvpn.hdu.edu.cn" in (final_url or ""):
        # 改写主机本身是正常的；这里只在被重定向到网关首页时判为拦截
        if urlsplit(final_url).path in ("", "/"):
            return True
    if not html:
        return True
    head = html[:4000]
    if "webvpn" in head.lower() and ("login" in head.lower() or "登录" in head):
        return True
    return False


def fetch(url, timeout=20, use_webvpn=True):
    """抓取页面并返回 HTML 文本；失败或拿到登录壳时返回 None。

    顺序：hdu 域且配置了 cookie -> 先直连，被拦再走 WebVPN；
    否则直连；非 hdu 域直连。
    """
    headers = dict(UA)
    cookie = webvpn_cookie() if use_webvpn else ""
    hdu = is_hdu_host(urlsplit(url).hostname or "")

    attempts = []
    if hdu and cookie:
        # 校内直连通常更快；校外直连拿到的会是登录壳，再回退代理
        attempts.append((url, None))
        attempts.append((to_webvpn(url), cookie))
    elif hdu:
        attempts.append((url, None))
    else:
        attempts.append((url, None))

    for target, ck in attempts:
        h = dict(headers)
        if ck:
            h["Cookie"] = ck
        try:
            r = requests.get(target, headers=h, timeout=timeout, allow_redirects=True)
            if not r.ok:
                continue
            html = _decode(r)
            if _looks_like_login_shell(html, r.url):
                continue
            return html
        except requests.RequestException as e:  # noqa: BLE001
            print(f"[warn] webvpn fetch failed: {target} -> {e}")
            continue
    return None


def cookie_header_for(url):
    """按域名返回该请求应带的 Cookie（供外部代理/调试使用）。"""
    if is_hdu_host(urlsplit(url).hostname or ""):
        return webvpn_cookie() or None
    return None
