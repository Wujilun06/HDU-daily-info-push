"""Web Push：VAPID 密钥、订阅存储与发送。

iOS 要求：iOS 16.4+、Safari「添加到主屏幕」、从主屏图标打开、HTTPS 证书有效。
订阅本身由浏览器生成（endpoint + p256dh + auth），这里只负责保存和发送。

密钥与订阅都放在 ``web/data/``（已被 .gitignore 忽略）。
"""
import base64
import json
import os
import threading
from collections import Counter
from datetime import datetime

from requests import exceptions as net

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
PRIV_PATH = os.path.join(DATA, "vapid_private.pem")
SUBS_PATH = os.path.join(DATA, "subscriptions.json")

VAPID_SUBJECT = os.environ.get("HDU_VAPID_SUBJECT") or "mailto:admin@example.com"
HISTORY_PATH = os.path.join(DATA, "push-history.jsonl")
_history_lock = threading.Lock()
_lock = threading.Lock()
_vapid = None


def _load_or_create_vapid():
    os.makedirs(DATA, exist_ok=True)
    if os.path.exists(PRIV_PATH):
        return Vapid.from_file(PRIV_PATH)
    v = Vapid()
    v.generate_keys()
    v.save_key(PRIV_PATH)
    return v


def vapid():
    global _vapid
    with _lock:
        if _vapid is None:
            _vapid = _load_or_create_vapid()
        return _vapid


def public_key_b64():
    """前端 PushManager.subscribe 用的 applicationServerKey（base64url，无 padding）。"""
    pub = vapid().public_key.public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    return base64.urlsafe_b64encode(pub).decode("ascii").rstrip("=")


def _read_subs():
    try:
        with open(SUBS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            raise ValueError("invalid subscription list")
        return data
    except FileNotFoundError:
        return []


def load_subs():
    try:
        return _read_subs()
    except (OSError, ValueError):
        return []


def save_subs(subs):
    os.makedirs(DATA, exist_ok=True)
    tmp = SUBS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(subs, f, ensure_ascii=False, indent=2)
    os.replace(tmp, SUBS_PATH)


def add_sub(sub):
    """保存订阅（同 endpoint 只留最新一份）。返回保存后的完整列表。"""
    endpoint = (sub or {}).get("endpoint") or ""
    if not endpoint:
        return load_subs()
    with _lock:
        subs = [s for s in load_subs() if s.get("endpoint") != endpoint]
        keep = {
            "endpoint": endpoint,
            "keys": {
                "p256dh": (sub.get("keys") or {}).get("p256dh", ""),
                "auth": (sub.get("keys") or {}).get("auth", ""),
            },
            "ua": sub.get("ua") or "",
        }
        subs.append(keep)
        save_subs(subs)
        return subs


def remove_sub(endpoint):
    with _lock:
        subs = [s for s in load_subs() if s.get("endpoint") != endpoint]
        save_subs(subs)
        return subs


def _log_warning(message):
    # A background task may have no usable stdout. A log failure cannot undo a send.
    try:
        print("[push] " + message, flush=True)
    except (OSError, ValueError):
        pass


def _failure_reason(error, status):
    # Only return fixed categories or a validated HTTP code. Exception text may
    # contain the endpoint, headers or a response body.
    if status in (404, 410):
        return "expired_subscription"
    if status in (401, 403):
        return "authorization"
    if status == 429:
        return "rate_limited"
    if type(status) is int and 400 <= status <= 599:
        return f"http_{status}"
    if isinstance(error, net.Timeout):
        return "timeout"
    if isinstance(error, net.SSLError):
        return "tls"
    if isinstance(error, net.ConnectionError):
        return "connection"
    if isinstance(error, WebPushException):
        return "webpush_error"
    if isinstance(error, (KeyError, TypeError, ValueError)):
        return "invalid_input"
    return "send_error"


def send_one(sub, payload, failures=None):
    """Return (accepted, status_code). Remove expired subscriptions as before."""
    try:
        resp = webpush(
            subscription_info=sub,
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=vapid(),
            vapid_claims={"sub": VAPID_SUBJECT},
            ttl=3600,
            timeout=10,
        )
        status = getattr(resp, "status_code", 0)
        if 200 <= status < 300:
            return True, status
        reason = _failure_reason(None, status)
    except Exception as exc:
        status = getattr(getattr(exc, "response", None), "status_code", 0) or 0
        reason = _failure_reason(exc, status)

    if status in (404, 410):
        try:
            remove_sub(sub.get("endpoint"))
        except Exception:
            # A local cleanup error must not interrupt delivery to other devices.
            _log_warning("expired subscription cleanup failed")
    if failures is not None:
        failures[reason] += 1
    return False, status


def _record_batch(event):
    line = json.dumps(event, separators=(",", ":"))
    try:
        with _history_lock:
            os.makedirs(DATA, exist_ok=True)
            with open(HISTORY_PATH, "a", encoding="utf-8") as history:
                history.write(line + "\n")
    except OSError:
        # Never retry a completed batch because its log could not be saved.
        _log_warning("history write failed: " + line)


def send_all(payload):
    """Log one batch and preserve the (success, failure) API."""
    event = {
        "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": {"hdu-daily": "daily", "hdu-test": "test"}.get(payload.get("tag"), "other"),
    }
    failures = Counter()
    ok = fail = 0
    try:
        subs = _read_subs()
    except (OSError, ValueError):
        event["batch_error"] = "subscriptions_unreadable"
        subs = []
    for sub in subs:
        good, _ = send_one(sub, payload, failures)
        if good:
            ok += 1
        else:
            fail += 1
    event.update(
        finished_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        success=ok,
        failed=fail,
        reasons=dict(failures),
    )
    _record_batch(event)
    return ok, fail
