"""登录鉴权。优先使用 HDU_WEB_PASSWORD，再检查 HDU_CHAT_CONFIG 指定的本地文件和项目私密配置。未配置时拒绝登录。"""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(HERE, "data")
SESSIONS_PATH = os.path.join(DATA, "sessions.json")

COOKIE_NAME = "hdu_session"
SESSION_DAYS = 30

FAIL_WINDOW = 10 * 60
MAX_FAILS = 5
LOCK_SECONDS = 15 * 60

_lock = threading.Lock()
_sessions = None          # {token_hash: {expiresAt, lastSeen, ua, ip}}
_fails = {}               # {key: {fails, firstAt, lockedUntil}}
_password_cache = None


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def password():
    """当前生效的登录密码；没有配置时返回空串。"""
    global _password_cache
    if _password_cache is not None:
        return _password_cache
    pw = (os.environ.get("HDU_WEB_PASSWORD") or "").strip()
    if not pw:
        chat_cfg = os.environ.get("HDU_CHAT_CONFIG")
        if chat_cfg:
            pw = str(_read_json(chat_cfg).get("password") or "").strip()
    if not pw:
        pw = str(_read_json(os.path.join(ROOT, "private_config.json")).get("web_password") or "").strip()
    _password_cache = pw
    return pw


def configured():
    return bool(password())


def check_password(given, expected=None):
    """常数时间比对（先各自 sha256，长度差也压平）。"""
    expected = password() if expected is None else expected
    if not given or not expected:
        return False
    a = hashlib.sha256(given.encode("utf-8")).digest()
    b = hashlib.sha256(expected.encode("utf-8")).digest()
    return hmac.compare_digest(a, b)


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ----------------------------- 失败门禁 -----------------------------

def retry_after(key):
    """可以试返回 None；被锁返回剩余秒数。"""
    now = time.time()
    rec = _fails.get(key)
    if not rec:
        return None
    if rec["lockedUntil"] > now:
        return int(rec["lockedUntil"] - now) + 1
    if rec["lockedUntil"] > 0 or now - rec["firstAt"] > FAIL_WINDOW:
        _fails.pop(key, None)
    return None


def record_fail(key):
    now = time.time()
    rec = _fails.get(key)
    if not rec or now - rec["firstAt"] > FAIL_WINDOW:
        _fails[key] = {"fails": 1, "firstAt": now, "lockedUntil": 0}
        return None
    rec["fails"] += 1
    if rec["fails"] >= MAX_FAILS:
        rec["lockedUntil"] = now + LOCK_SECONDS
        return LOCK_SECONDS
    return None


def record_success(key):
    _fails.pop(key, None)


# ----------------------------- 会话 -----------------------------

def _load_sessions():
    global _sessions
    if _sessions is not None:
        return _sessions
    raw = _read_json(SESSIONS_PATH) if os.path.exists(SESSIONS_PATH) else {}
    now = time.time()
    _sessions = {
        k: v for k, v in (raw or {}).items()
        if isinstance(v, dict) and v.get("expiresAt", 0) > now
    }
    return _sessions


def _save_sessions():
    os.makedirs(DATA, exist_ok=True)
    tmp = SESSIONS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_sessions or {}, f, ensure_ascii=False)
    os.replace(tmp, SESSIONS_PATH)


def create_session(ua="", ip=""):
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _lock:
        sess = _load_sessions()
        sess[hash_token(token)] = {
            "expiresAt": now + SESSION_DAYS * 86400,
            "lastSeen": now,
            "ua": (ua or "")[:200],
            "ip": (ip or "")[:60],
        }
        _save_sessions()
    return token


def verify_session(token):
    if not token:
        return None
    now = time.time()
    with _lock:
        sess = _load_sessions()
        rec = sess.get(hash_token(token))
        if not rec:
            return None
        if rec["expiresAt"] <= now:
            sess.pop(hash_token(token), None)
            _save_sessions()
            return None
        if now - rec.get("lastSeen", 0) > 60:
            rec["lastSeen"] = now
            _save_sessions()
        return rec


def revoke_session(token):
    if not token:
        return
    with _lock:
        sess = _load_sessions()
        sess.pop(hash_token(token), None)
        _save_sessions()


def session_count():
    with _lock:
        return len(_load_sessions())
