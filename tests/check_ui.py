"""Offline UI regression check. Run with Python Playwright and Chromium or Edge."""
import argparse
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ROWS = [
    ("计算机学院", "通知公告", "关于开展春季学期课程选课工作的通知", "2026-03-09"),
    ("教务处", "本科教学", "本科教学开放周活动安排", "2026-03-09"),
    ("计算机学院", "学院新闻", "我院举办人工智能与未来教育学术论坛", "2026-03-09"),
    ("教务处", "通知公告", "关于调整期末考试安排的通知", "2026-3-3"),
    ("计算机学院", "研究生教育", "研究生学位申请时间安排", "2026-03-02"),
    ("计算机学院", "学生工作", "学生工作办公室联系方式", ""),
]
ARTICLES = [
    dict(site=site, source=source, title=title, published=date, jwc_related=i == 0,
         link=f"https://example.invalid/{i}", summary="请在教学系统确认课表。" if i == 0 else title)
    for i, (site, source, title, date) in enumerate(ROWS)
]


def respond(route, root):
    path = urlsplit(route.request.url).path.lstrip("/") or "index.html"
    if path == "login":
        route.fulfill(path=root / "login.html")
    elif path == "api/auth/login":
        route.fulfill(json={"ok": True})
    elif path in {"index.html", "app.js", "styles.css", "bridge.js", "icons/icon-512.png"}:
        route.fulfill(path=root / path)
    elif path in {"api/state", "api/refresh"}:
        route.fulfill(json={"articles": ARTICLES, "lastUpdate": "2026-03-09 09:00"})
    elif path == "articles.json":
        route.fulfill(json=ARTICLES)
    elif path in {"api/sources", "api/notify"}:
        route.fulfill(json=[] if path == "api/sources" else {"enabled": True})
    else:
        route.abort()


def check(browser, web, shots):
    root = ROOT / ("web" if web else "android_app/www")
    page = browser.new_page(viewport={"width": 390, "height": 844}, service_workers="block",
                            timezone_id="Asia/Shanghai", locale="zh-CN")
    page.clock.set_fixed_time("2026-03-09T09:00:00+08:00")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", lambda route: respond(route, root))
    page.goto("https://example.invalid/")
    cards = page.locator(".card")
    status = page.locator("#queryStatus")
    expect(cards).to_have_count(3)

    def capture(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
        if shots:
            page.mouse.move(0, 0)
            page.screenshot(path=shots / f"{root.name}-{name}.png", animations="disabled")

    capture("today")
    cards.first.locator(".chead").click()
    expect(cards.first.locator(".orig")).to_be_visible()
    page.click("#dateAll")
    if web:
        page.select_option("#siteFilters", "计算机学院")
        page.select_option("#filters", "__jwc__")
    else:
        page.select_option("#filters", "通知公告")
    page.fill("#search", "课表")
    expect(status).to_have_text("待查询")
    expect(cards).to_have_count(3)
    expect(cards.first.locator(".orig")).to_be_visible()
    capture("pending")
    page.click("#refresh")
    expect(page.locator("#meta")).to_contain_text("已是最新")
    expect(status).to_have_text("待查询")
    expect(cards).to_have_count(3)
    page.press("#search", "Enter")
    expect(cards).to_have_count(1)
    expect(status).to_have_text("已查询")
    expect(page.locator("#appliedFilters")).to_contain_text("课表")
    expect(page.locator("#resultTitle")).to_have_text("查询结果")
    capture("result")
    page.click("#clearSearch")
    expect(status).to_have_text("待查询")
    if web:
        page.select_option("#siteFilters", "教务处")
        expect(page.locator("#filters")).to_have_value("all")
        expect(page.locator('#filters option[value="__jwc__"]')).to_have_count(0)
    page.click("#query")
    expect(cards).to_have_count(2)
    page.fill("#search", "无匹配")
    page.click("#query")
    expect(cards).to_have_count(0)
    capture("empty")
    page.click("#showAll")
    expect(cards).to_have_count(len(ARTICLES))
    page.click("#dateWeek")
    expect(cards).to_have_count(len(ARTICLES))
    page.click("#dateAll")
    expect(status).to_have_text("已查询")
    page.click("#dateWeek")
    page.click("#query")
    expect(cards).to_have_count(4)
    page.emulate_media(color_scheme="dark")
    capture("dark")
    page.click("#dateCustom")
    page.fill("#dateFrom", "2026-03-04")
    page.fill("#dateTo", "2026-03-03")
    page.click("#query")
    expect(cards).to_have_count(4)
    expect(status).to_have_text("待查询")
    page.fill("#dateFrom", "2026-03-03")
    page.click("#query")
    expect(cards).to_have_count(1)
    page.set_viewport_size({"width": 320, "height": 640})
    capture("small")
    page.click("#settings")
    expect(page.locator("#settingsPanel")).to_be_visible()
    capture("settings")
    page.click("#panelClose")
    page.clock.set_fixed_time("2026-03-10T09:00:00+08:00")
    page.reload()
    expect(page.locator(".empty h3")).to_have_text("今天暂无新文章")
    page.click("#showAll")
    expect(cards).to_have_count(len(ARTICLES))
    expect(page.locator("#resultTitle")).to_have_text("全部资讯")
    expect(page.locator("#dateAll")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#search")).to_have_value("")
    if web:
        page.emulate_media(color_scheme="light")
        page.set_viewport_size({"width": 1280, "height": 900})
        page.goto("https://example.invalid/?all=1")
        expect(cards).to_have_count(len(ARTICLES))
        capture("desktop")
        page.set_viewport_size({"width": 390, "height": 844})
        page.route("**/api/state", lambda r: r.fulfill(status=401, json={}), times=1)
        page.goto("https://example.invalid/?all=1")
        expect(page).to_have_url("https://example.invalid/login?all=1")
        expect(page.locator("#btn")).to_be_disabled()
        page.fill("#pwd", "fixture")
        expect(page.locator("#btn")).to_be_enabled()
        capture("login")
        page.click("#btn")
        expect(page).to_have_url("https://example.invalid/?all=1")
        expect(cards).to_have_count(len(ARTICLES))
        expect(page.locator("#dateAll")).to_have_attribute("aria-pressed", "true")
        page.route("**/api/refresh", lambda r: r.fulfill(json={
            "articles": [dict(ARTICLES[0], cached=True), *ARTICLES[1:]],
            "sourceIssues": [dict(site="计算机学院", source="通知公告", cachedCount=1)],
        }), times=1)
        page.click("#refresh")
        expect(page.locator("#meta")).to_contain_text("已保留缓存")
        expect(cards.first).to_contain_text("缓存")
        page.click("#settings")
        expect(page.locator("#srcList")).to_contain_text("通知公告（缓存 1 篇）")
        page.click("#panelClose")
        page.click("#refresh")
        expect(page.locator("#meta")).to_contain_text("已是最新")
        expect(cards.first).not_to_contain_text("缓存")
        page.goto("https://example.invalid/login?next=https://example.org/")
        page.fill("#pwd", "fixture")
        page.click("#btn")
        expect(page).to_have_url("https://example.invalid/")
        expect(page.locator("#dateToday")).to_have_attribute("aria-pressed", "true")
    assert not errors, errors
    page.close()
    print(root.name, "OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--channel", help="Use msedge or chrome instead of bundled Chromium")
    parser.add_argument("--shots", type=Path)
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=args.channel)
        for web in (True, False):
            check(browser, web, args.shots)
        browser.close()
