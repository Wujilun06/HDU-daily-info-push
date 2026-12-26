"""Web Push：VAPID 密钥、订阅存储与发送。

iOS 要求：iOS 16.4+、Safari「添加到主屏幕」、从主屏图标打开、HTTPS 证书有效。
订阅本身由浏览器生成（endpoint + p256dh + auth），这里只负责保存和发送。

密钥与订阅都放在 ``web/data/``（已被 .gitignore 忽略）。
"""
import base64
import json
import os
import threading

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from pywebpush import WebPushException, webpush

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
PRIV_PATH = os.path.join(DATA, "vapid_private.pem")
SUBS_PATH = os.path.join(DATA, "subscriptions.json")

VAPID_SUBJECT = os.environ.get("HDU_VAPID_SUBJECT") or "mailto:admin@example.com"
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


def load_subs():
    try:
        with open(SUBS_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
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


def send_one(sub, payload):
    """返回 (ok, status_code)。订阅失效（404/410）时自动删除。"""
    try:
        resp = webpush(
            subscription_info=sub,
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=vapid(),
            vapid_claims={"sub": VAPID_SUBJECT},
            ttl=3600,
            timeout=10,
        )
        return True, getattr(resp, "status_code", 0)
    except WebPushException as e:
        status = getattr(getattr(e, "response", None), "status_code", 0) or 0
        print(f"[push] failed: {status} {e}")
        if status in (404, 410):
            remove_sub(sub.get("endpoint"))
        return False, status
    except Exception as e:  # noqa: BLE001
        print(f"[push] error: {e}")
        return False, 0


def send_all(payload):
    """向所有订阅推送，返回 (成功数, 失败数)。"""
    subs = load_subs()
    ok = fail = 0
    for s in subs:
        good, _ = send_one(s, payload)
        if good:
            ok += 1
        else:
            fail += 1
    return ok, fail
