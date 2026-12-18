"""The pairing key between the browser extension and this app.

The extension has no sign-in of its own, so it carries one long random key that only the owner can read (on the
"Browser extension" settings tab) and paste into the extension once. The key opens exactly one door: adding a video link.
It is kept in the data folder, made once, and can be replaced at any time (the old one stops working at once)."""
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

from . import config


def _file() -> Path:
    return Path(config.DATA_DIR) / "ext_token.json"


def _read() -> dict:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("token") and d.get("uid") else {}
    except (OSError, ValueError):
        return {}


def _write(d: dict):
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, f)


def token_for(uid: str) -> str:
    """The owner's key (made on first use). It belongs to whoever first asked: videos it adds are theirs."""
    d = _read()
    if not d:
        d = {"token": secrets.token_urlsafe(32), "uid": uid}
        _write(d)
    return d["token"]


def reset(uid: str) -> str:
    _write({"token": secrets.token_urlsafe(32), "uid": uid})
    return _read()["token"]


def owner_of(candidate: str):
    """The user id this key belongs to, or None. Constant-time comparison, so timing reveals nothing."""
    d = _read()
    cand = str(candidate or "")
    if not d or not cand or not hmac.compare_digest(cand.encode("utf-8"), d["token"].encode("utf-8")):
        return None
    return d["uid"]


# ---- pairing by a short code: the owner presses "Connect" in the app, the extension asks for the 6 digits once.
CODE_FOR = 120                      # seconds a code works
_codes: dict = {}                   # code -> (expires, uid)
_codes_lock = threading.Lock()


def new_code(uid: str) -> dict:
    """A one-time 6 digit code (replaces any earlier one). Works once, for two minutes."""
    with _codes_lock:
        _codes.clear()
        code = f"{secrets.randbelow(1_000_000):06d}"
        _codes[code] = (time.time() + CODE_FOR, uid)
    return {"code": code, "seconds": CODE_FOR}


def redeem(code: str):
    """The key for a valid code (and the code is used up), or None."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    with _codes_lock:
        got = _codes.pop(code, None) if len(code) == 6 else None
        for k in [k for k, v in _codes.items() if v[0] < time.time()]:
            _codes.pop(k, None)
    if not got or got[0] < time.time():
        return None
    return token_for(got[1])
