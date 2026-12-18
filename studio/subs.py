"""Subtitles the person brings themselves (a file made by any speech model, for example one run free in Google Colab).

Used instead of YouTube's captions and instead of our own speech model, for one video. Accepted: SRT, WebVTT, and the JSON that
Whisper-style tools write (with or without a time for every word). Everything in the file is untrusted text: it is cleaned, limited
and checked here, and stored as plain words with times, nothing else.
"""
import json
import math
import re
import time
import uuid
from pathlib import Path

from . import config

MAX_BYTES = 8 * 1024 * 1024
MAX_WORDS = 400_000
MAX_SECONDS = 24 * 3600
MIN_WORDS = 20
_ID = re.compile(r"[a-f0-9]{16}")
_TIME = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?")
_ARROW = re.compile(r"^\s*(\S+)\s*-->\s*(\S+)")
_TAGS = re.compile(r"<[^>]{0,80}>|\{\\[^}]{0,60}\}")
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f‪-‮⁦-⁩]")
KEEP_DAYS = 14


class SubsError(ValueError):
    """The file cannot be used. The message says why, in plain words."""


def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SubsError("This file is not saved as UTF-8, so Hindi, Urdu and other letters would be broken. Save or export it as UTF-8 and try again.")


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", _CTRL.sub("", _TAGS.sub(" ", str(s)))).strip()


def _secs(t: str) -> float | None:
    m = _TIME.fullmatch(t.strip().strip(","))
    if not m:
        return None
    h, mi, s, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(s) + int((ms or "0").ljust(3, "0")) / 1000


def _spread(text: str, a: float, b: float) -> list:
    """The words of one line of subtitles, spread over its time by their length (the file only says when the line starts and ends)."""
    ws = text.split()
    if not ws:
        return []
    b = max(b, a + 0.2 * len(ws) ** 0.5)
    weight = [len(w) + 1 for w in ws]
    total, at, out = sum(weight), a, []
    for w, k in zip(ws, weight):
        step = (b - a) * k / total
        out.append({"w": w[:60], "s": round(at, 2), "e": round(at + step * 0.92, 2)})
        at += step
    return out


def _cues_text(text: str) -> list:
    """SRT and WebVTT: [(start, end, text), ...]."""
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = [l for l in block.split("\n") if l.strip()]
        for i, l in enumerate(lines):
            m = _ARROW.match(l)
            if not m:
                continue
            a, b = _secs(m.group(1)), _secs(m.group(2))
            if a is None or b is None:
                break
            body = lines[i + 1:]
            cues.append((a, b, body))
            break
    out, prev = [], []
    for a, b, body in cues:           # captions that scroll (YouTube's own style) repeat the line before: keep only what is new
        fresh = [l for l in body if _clean(l) and _clean(l) not in prev]
        prev = [_clean(l) for l in body]
        t = _clean(" ".join(fresh))
        if t:
            out.append((a, b, t))
    return out


def _from_json(data) -> list:
    """Whisper-style JSON: {"segments": [{"start","end","text","words":[{"word","start","end"}]}]} or the list of segments itself."""
    segs = data.get("segments") if isinstance(data, dict) else data
    if not isinstance(segs, list):
        raise SubsError("This JSON file has no \"segments\" list. Use the .srt file, or the JSON from the Colab steps.")
    words = []
    for sg in segs:
        if not isinstance(sg, dict):
            continue
        try:
            a, b = float(sg.get("start", sg.get("s"))), float(sg.get("end", sg.get("e")))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(a) and math.isfinite(b)):      # NaN and Infinity are valid in Python's JSON reader but are not times
            continue
        timed = []
        for w in sg.get("words") or []:
            if not isinstance(w, dict):
                continue
            try:
                ws, we = float(w.get("start", w.get("s"))), float(w.get("end", w.get("e")))
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(ws) and math.isfinite(we)):
                continue
            t = _clean(w.get("word", w.get("w", "")))
            if t:
                timed.append({"w": t.split()[0][:60], "s": round(ws, 2), "e": round(max(we, ws + 0.05), 2)})
        words += timed if timed else _spread(_clean(sg.get("text", "")), a, b)
    return words


def _guess_language(words: list) -> str:
    sample = "".join(w["w"] for w in words[:600])
    dev = sum(1 for c in sample if "ऀ" <= c <= "ॿ")
    arab = sum(1 for c in sample if "؀" <= c <= "ۿ" or "ݐ" <= c <= "ݿ")
    if dev > len(sample) * 0.3:
        return "hi"
    if arab > len(sample) * 0.3:
        return "ur"
    return "en" if sample.isascii() else ""


def parse(raw: bytes, name: str = "") -> dict:
    """The file's bytes -> {"words": [...], "language": "hi"|"ur"|"en"|"", "minutes": n}. Raises SubsError."""
    if len(raw) > MAX_BYTES:
        raise SubsError("This file is too big for subtitles (the limit is 8 MB). Check it is a subtitle file.")
    if not raw.strip():
        raise SubsError("This file is empty.")
    text = _decode(raw)
    head = text.lstrip()[:1]
    if head and head in "{[":
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            raise SubsError("This file looks like JSON but cannot be read. Use the .srt file instead.")
        words = _from_json(data)
    else:
        words = []
        for a, b, t in _cues_text(text):
            words += _spread(t, a, b)
        if not words:
            raise SubsError("No subtitle lines found. A subtitle file (.srt or .vtt) has lines like \"00:00:01,000 --> 00:00:03,500\" followed by the text.")
    words = [w for w in words if w["w"] and 0 <= w["s"] <= MAX_SECONDS]
    words.sort(key=lambda w: w["s"])
    if len(words) > MAX_WORDS:
        raise SubsError("That is more text than any video has. Check it is the right file.")
    if len(words) < MIN_WORDS:
        raise SubsError(f"Only {len(words)} words found in this file, too few to find clips in. Check it is the right file.")
    last = 0.0
    for w in words:                      # times only move forward, and every word has some length
        w["s"] = max(w["s"], last)
        w["e"] = min(max(w["e"], w["s"] + 0.05), MAX_SECONDS + 1)
        last = w["s"]
    return {"words": words, "language": _guess_language(words), "minutes": round(words[-1]["e"] / 60, 1), "name": re.split(r"[\\/]", str(name))[-1][:80]}


# ---- stored per person, by a random id the page then hands back with the video's settings

def _dir(uid: str) -> Path:
    d = config.user_dir(uid) / "subs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(uid: str, parsed: dict) -> dict:
    sid = uuid.uuid4().hex[:16]
    (_dir(uid) / f"{sid}.json").write_text(json.dumps({**parsed, "created": time.time()}, ensure_ascii=False), encoding="utf-8")
    sweep(uid)
    return {"id": sid, "name": parsed["name"], "words": len(parsed["words"]), "minutes": parsed["minutes"], "language": parsed["language"]}


def load(uid: str, sid) -> dict | None:
    if not isinstance(sid, str) or not _ID.fullmatch(sid):
        return None
    try:
        return json.loads((_dir(uid) / f"{sid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def sweep(uid: str):
    """Files nobody used for two weeks are removed."""
    old = time.time() - KEEP_DAYS * 86400
    for f in _dir(uid).glob("*.json"):
        try:
            if f.stat().st_mtime < old:
                f.unlink()
        except OSError:
            pass
