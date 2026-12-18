"""Videos sent from the browser extension that wait for you to choose the options.

The extension's "Add and choose options" puts the link here, not into the job queue. The app picks them up the next
time its page asks, puts them in the Home box (with the settings you can still change) and removes them here.
One small file per person in the data folder, newest last, at most 20 links."""
import json
import os
import threading
import time
import uuid
from pathlib import Path

from . import config

MAX = 20
_lock = threading.Lock()


def _file() -> Path:
    return Path(config.DATA_DIR) / "ext_inbox.json"


def _read() -> dict:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(d: dict):
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    os.replace(tmp, f)


def add(uid: str, url: str, title: str = "") -> dict:
    with _lock:
        d = _read()
        items = [i for i in d.get(uid, []) if i["url"] != url]
        item = {"id": uuid.uuid4().hex[:12], "url": url[:500], "title": str(title or "")[:200], "at": int(time.time())}
        items.append(item)
        d[uid] = items[-MAX:]
        _write(d)
    return item


def items(uid: str) -> list:
    return list(_read().get(uid, []))


def remove(uid: str, ids) -> int:
    ids = set(ids)
    with _lock:
        d = _read()
        keep = [i for i in d.get(uid, []) if i["id"] not in ids]
        gone = len(d.get(uid, [])) - len(keep)
        d[uid] = keep
        _write(d)
    return gone
