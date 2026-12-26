"""正文与标题提取：给定 URL 或 HTML，尽量取出干净的正文文本。

列表页与详情页统一走 ``webvpn_backend.fetch``：校内直连、校外经 WebVPN 代理，
上层的 ``fetcher`` / ``summarizer`` 不需要关心网络环境。
"""
import re

from bs4 import BeautifulSoup

from webvpn_backend import fetch as _fetch_via_webvpn

# 官网/公众号正文常见的容器，按优先级尝试
_BODY_SELECTORS = (
    "div.wp_articlecontent",
    "div.article-content",
    "div.article",
    "div#content",
    "div.content",
    "article",
    "main",
    "div.v_news_content",
    "div#js_content",          # 公众号
)


def fetch_html(url, timeout=15):
    """抓取页面 HTML，失败返回 None。"""
    html = _fetch_via_webvpn(url, timeout=timeout)
    if html is None:
        print(f"[warn] fetch_html failed: {url}")
    return html


def html_to_text(html):
    """从 HTML 中抽取正文纯文本（去掉脚本/样式/导航等噪声）。"""
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer",
                    "aside", "noscript", "svg", "iframe", "form"]):
        tag.decompose()
    main = None
    for sel in _BODY_SELECTORS:
        node = soup.select_one(sel)
        if node and len(node.get_text(strip=True)) > 40:
            main = node
            break
    main = main or soup.find(["article", "main"]) or soup.body or soup
    text = main.get_text(separator="\n")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:6000]


def extract_title(html, fallback=""):
    soup = BeautifulSoup(html or "", "html.parser")
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    h1 = soup.find("h1")
    if h1:
        return h1.get_text(strip=True)
    return fallback
