"""Offline tests for the web entry point and its daily update."""
import json
import secrets
import sys
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import server
import auth


class WebTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        def replace(module, **fields):
            change = patch.multiple(module, **fields)
            change.start()
            self.addCleanup(change.stop)

        replace(server, DATA_DIR=tmp.name, ARTICLES_CACHE=str(self.data / "articles.json"),
                DETAIL_CACHE=str(self.data / "details.json"), CUSTOM_SOURCES=str(self.data / "sources.json"),
                NOTIFY_FILE=str(self.data / "notify.json"), SCHED_STATE=str(self.data / "scheduler.json"),
                CONFIG_PATH=str(ROOT / "daily_digest/config.example.yaml"))
        replace(auth, DATA=tmp.name, SESSIONS_PATH=str(self.data / "sessions.json"), _sessions=None,
                _fails={}, _password_cache=secrets.token_hex(16))

    def test_login_and_public_assets(self):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(httpd.server_close)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(httpd.shutdown)
        base = "http://127.0.0.1:%d" % httpd.server_port
        with requests.Session() as client:
            client.trust_env = False
            def get(path):
                return client.get(base + path, timeout=4, allow_redirects=False)

            self.assertTrue(get("/api/health").json()["ok"])
            for path in ("/", "/index.html", "/app.js", "/bridge.js", "/styles.css"):
                response = get(path)
                self.assertEqual(response.status_code, 302, path)
                self.assertEqual(response.headers["Location"], "/login")
            self.assertEqual(get("/login").status_code, 200)
            self.assertEqual(get("/api/state").status_code, 401)
            for path in ("/sw.js", "/manifest.webmanifest", "/favicon.ico",
                         "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"):
                self.assertEqual(get(path).status_code, 200, path)
            for icon in get("/manifest.webmanifest").json()["icons"]:
                self.assertEqual(get("/" + icon["src"].lstrip("/")).status_code, 200)
            # 文件确实存在时，未登记的图标也不能被公开。
            icons = self.data / "icons"
            icons.mkdir()
            (icons / "unknown.png").write_bytes(b"private fixture")
            with patch.object(server, "WEB_DIR", str(self.data)):
                self.assertEqual(get("/icons/unknown.png").status_code, 404)
            login = base + "/api/auth/login"
            self.assertEqual(client.post(login, json={"password": "invalid"}, timeout=4).status_code, 401)
            self.assertEqual(client.post(login, json={"password": auth.password()}, timeout=4).status_code, 200)
            for url in ("/", "/?all=1", "/index.html", "/bridge.js", "/app.js", "/styles.css", "/sw.js"):
                self.assertEqual(get(url).status_code, 200, url)
            for path in ("/server.py", "/data/sessions.json", "/start_hidden.ps1", "/auth.py",
                         "/README.md", "/login.html", "/push.py", "/requirements.txt"):
                self.assertEqual(get(path).status_code, 404, path)
            with patch.object(server, "WEB_DIR", str(self.data)):
                self.assertEqual(get("/icons/unknown.png").status_code, 404)
            with patch.object(server, "refresh", return_value=[]) as refresh:
                self.assertEqual(get("/api/state").json()["articles"], [])
                refresh.assert_called_once()
            client.post(base + "/api/auth/logout", json={}, timeout=4)
            self.assertEqual(get("/api/state").status_code, 401)
            self.assertEqual(get("/app.js").status_code, 302)

    def test_fetch_filters_duplicates_and_updates_cache(self):
        sources = server.builtin_sources(server.load_config())
        self.assertEqual(len(sources), 14)
        def sample(source):
            if source is sources[1]:
                raise ValueError("offline fixture")
            return [dict(title="示例通知", site="示例学院", link="https://example.org/" + source["id"],
                         published="2026-03-02", snippet="测试" * 40)]
        with patch.object(server, "source_defs", return_value=sources[:3]), \
                patch.dict(server.fetcher.DISPATCH, website_html=sample), \
                patch.object(server, "_summaries_for") as summarize:
            articles = server.fetch_once()
            summarize.assert_called_once()
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["published"], "2026-03-02")
        self.assertEqual(server.state_payload()["articles"], articles)

    def test_list_parser_and_direct_cookie_isolation(self):
        source = dict(id="example", name="公告", url="https://example.org/list.htm",
                      item_selector="li", date_selector="span.date")
        html = ('<li><a href="/notice/page.htm">公告</a><span class="date">2026-03-02</span></li>'
                '<li><a href="/other.pdf">附件</a></li>')
        with patch.object(server.fetcher, "fetch_html", return_value=html):
            rows = server.fetcher.fetch_website_html(source)
        self.assertEqual([row["link"] for row in rows], ["https://example.org/notice/page.htm"])
        vpn = server.webvpn_backend
        with patch.object(vpn, "webvpn_cookie", return_value="synthetic"), \
                patch.object(vpn.requests, "get", side_effect=requests.ConnectionError) as call:
            vpn.fetch("https://hdu.edu.cn.example.org/list.htm")
            self.assertEqual(call.call_count, 1)
            self.assertNotIn("Cookie", call.call_args.kwargs["headers"])

    def test_daily_schedule_and_catch_up(self):
        def plan(hour, minute, state, enabled=True):
            return server._sched_plan(state, datetime(2026, 12, 25, hour, minute), 12, 0, enabled, True)
        self.assertEqual(plan(11, 59, {})[0], [])
        self.assertEqual(plan(12, 0, {})[0], ["fetch", "push"])
        self.assertEqual(plan(12, 0, {}, False)[0], ["fetch"])
        self.assertEqual(plan(15, 30, {})[0], ["fetch"])
        actions, pending = plan(15, 31, {"lastRunDate": "2026-12-25"})
        self.assertEqual(actions, ["arm_pending"])
        self.assertEqual(plan(16, 0, pending)[0], ["push"])
        self.assertEqual(plan(16, 1, dict(pending, lastPushDate="2026-12-25"))[0], [])


if __name__ == "__main__":
    unittest.main()
