"""Exercise only a stub transport, temporary subscriptions and a temporary log."""
import json
import secrets
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from requests import exceptions as net

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web"))
import push


class PushHistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.history = self.data / "push-history.jsonl"
        self.subs = self.data / "subscriptions.json"
        self.marker = secrets.token_hex(20)
        paths = patch.multiple(push, DATA=tmp.name, HISTORY_PATH=str(self.history),
                               SUBS_PATH=str(self.subs), vapid=lambda: None)
        paths.start()
        self.addCleanup(paths.stop)
        sender = patch.object(push, "webpush", return_value=SimpleNamespace(status_code=201))
        self.stub = sender.start()
        self.addCleanup(sender.stop)

    def subscribe(self, count):
        push.save_subs([{"endpoint": f"https://example.invalid/{self.marker}/{i}",
                         "keys": {"auth": self.marker}} for i in range(count)])

    def events(self):
        raw = self.history.read_text("utf-8")
        self.assertNotIn(self.marker, raw)
        return [json.loads(line) for line in raw.splitlines()]

    def test_partial_failure_and_expiry(self):
        self.subscribe(6)
        self.stub.side_effect = [
            push.WebPushException(self.marker, response=SimpleNamespace(status_code=410)),
            net.Timeout(self.marker), net.ConnectionError(self.marker),
            SimpleNamespace(status_code=429), net.SSLError(self.marker),
            SimpleNamespace(status_code=201),
        ]
        with patch("builtins.print") as console:
            self.assertEqual(push.send_all({"tag": "hdu-daily", "body": self.marker}), (1, 5))
            self.assertNotIn(self.marker, str(console.call_args_list))
        event, = self.events()
        self.assertEqual(event["source"], "daily")
        self.assertEqual((event["success"], event["failed"]), (1, 5))
        self.assertEqual(event["reasons"], {"expired_subscription": 1, "timeout": 1,
                         "connection": 1, "rate_limited": 1, "tls": 1})
        self.assertEqual(len(push.load_subs()), 5)
        for key in ("started_at", "finished_at"):
            self.assertIsNotNone(datetime.fromisoformat(event[key]).tzinfo)

    def test_no_subscriptions_and_unreadable_store(self):
        self.assertEqual(push.send_all({"tag": "hdu-test"}), (0, 0))
        self.subs.write_text("invalid", encoding="utf-8")
        self.assertEqual(push.send_all({"tag": self.marker}), (0, 0))
        empty, bad = self.events()
        self.assertEqual(empty["source"], "test")
        self.assertNotIn("batch_error", empty)
        self.assertEqual(bad["batch_error"], "subscriptions_unreadable")
        self.assertEqual(bad["source"], "other")
        self.stub.assert_not_called()

    def test_aggregated_errors_and_cleanup_failure(self):
        self.subscribe(4)
        self.stub.side_effect = [SimpleNamespace(status_code=503), SimpleNamespace(status_code=503),
                                 SimpleNamespace(status_code=404), RuntimeError(self.marker)]
        with patch.object(push, "remove_sub", side_effect=OSError(self.marker)):
            self.assertEqual(push.send_all({}), (0, 4))
        event, = self.events()
        self.assertEqual(event["reasons"], {"http_503": 2, "expired_subscription": 1, "send_error": 1})

    def test_concurrent_batches_have_separate_lines(self):
        self.subscribe(1)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(push.send_all, [{} for _ in range(12)]))
        self.assertEqual(results, [(1, 0)] * 12)
        self.assertEqual(len(self.events()), 12)

    def test_unavailable_disk_and_stdout_preserve_result(self):
        self.subscribe(1)
        with patch.object(push, "HISTORY_PATH", str(self.data)), patch("builtins.print", side_effect=BrokenPipeError):
            self.assertEqual(push.send_all({"tag": "hdu-daily"}), (1, 0))
        self.stub.assert_called_once()

    def test_write_failure_does_not_resend(self):
        self.subscribe(1)
        with patch.object(push, "HISTORY_PATH", str(self.data)), patch("builtins.print") as console:
            self.assertEqual(push.send_all({"body": self.marker}), (1, 0))
        self.stub.assert_called_once()
        self.assertIn("history write failed", str(console.call_args_list))
        self.assertNotIn(self.marker, str(console.call_args_list))
