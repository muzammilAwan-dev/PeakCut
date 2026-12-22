"""Getting video in: link download, probing, audio extraction, loudness."""
import contextlib
import functools
import os
import json
import re
import subprocess
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from . import applog, config, ctx, potoken, proc, ytaccess

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# ---------------------------------------------------------------- when YouTube refuses this server
# YouTube sometimes refuses a server's downloads altogether ("sign in to confirm you're not a bot"). It is a
# refusal of the server, not of one video, so once it happens YouTube links are turned away at once for a few
# minutes, with a clear message, instead of each one waiting to fail. Then the next link simply tries again.
YT_PAUSE = 600
_yt_refused_until = 0.0
YT_BLOCKED = ("YouTube isn't letting ViralCut download videos right now. Upload the video file instead, or use a "
              "Twitch or Kick link. YouTube links will be tried again in a few minutes. "
              "(Settings, YouTube access can let ViralCut use a browser you are signed in to, which usually fixes this.)")
_BOT_CHECK = re.compile(r"not a bot|confirm you.?re not|sign in to confirm(?! your age)", re.I)


class YouTubeBlocked(RuntimeError):
    pass


# Public videos for the "does YouTube answer us?" check. Any one of them can be removed or hidden in a country, which is not a
# bot check, so the next is tried; only a refusal to talk to us at all counts as a failure.
TEST_VIDEOS = ("BaW_jenozKc", "dQw4w9WgXcQ", "jNQXAC9IWRw")
_GONE = re.compile(r"unavailable|private video|has been removed|not available in your country|blocked it", re.I)


def reach_check():
    """(True, title) when YouTube answers about a public video; (False, why) otherwise. Raises YouTubeBlocked on the bot check."""
    last = ""
    for vid in TEST_VIDEOS:
        try:
            i = info("https://www.youtube.com/watch?v=" + vid)
            return True, i.get("title") or "a public video"
        except YouTubeBlocked:
            raise
        except Exception as e:  # noqa: BLE001
            last = str(e)
            if not _GONE.search(last):
                break
    return False, last


def is_youtube(url: str) -> bool:
    from urllib.parse import urlparse
    host = (urlparse((url or "").strip()).hostname or "").lower()
    return host in ("youtube.com", "youtu.be") or host.endswith((".youtube.com", ".youtu.be"))


def youtube_paused() -> bool:
    return time.time() < _yt_refused_until


def check_youtube(url: str):
    """Raise YouTubeBlocked straight away if YouTube is refusing this server right now."""
    if is_youtube(url) and youtube_paused():
        raise YouTubeBlocked(YT_BLOCKED)


def note_refusal(url: str, err) -> bool:
    """If this error is YouTube refusing the server, pause YouTube links for a while. True if it was."""
    global _yt_refused_until
    if is_youtube(url) and _BOT_CHECK.search(str(err)):
        _yt_refused_until = time.time() + YT_PAUSE
        return True
    return False


@contextlib.contextmanager
def _youtube_guard(url):
    check_youtube(url)
    try:
        yield
    except YouTubeBlocked:
        raise
    except Exception as e:  # noqa: BLE001
        if note_refusal(url, e):
            raise YouTubeBlocked(YT_BLOCKED) from None
        raise


def site_allowed(url: str) -> bool:
    """Links are fetched by the server, so only known video sites are accepted (never arbitrary addresses)."""
    from urllib.parse import urlparse
    try:
        u = urlparse(url.strip())
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return u.scheme in ("http", "https") and any(host == s or host.endswith("." + s) for s in config.ALLOWED_SITES)


def run(cmd, cwd=None, timeout=3600):
    try:
        p = proc.run(cmd, cwd=cwd, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{Path(str(cmd[0])).name} took too long and was stopped.")
    if p.returncode != 0:
        raise RuntimeError(f"{Path(str(cmd[0])).name} failed: {p.stderr[-1500:]}")
    return p.stdout


class _Quiet:
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): pass
    def error(self, m): pass


def _ydl(opts):
    import yt_dlp
    # a channel or playlist link is answered as "a list" straight away, never walked video by video
    return yt_dlp.YoutubeDL({"noplaylist": True, "quiet": True, "no_warnings": True, "logger": _Quiet(),
                             "extract_flat": "in_playlist", "playlistend": 1, "socket_timeout": 20,
                             "concurrent_fragment_downloads": 4,
                             # Windows can briefly lock a just-finished file (antivirus, OneDrive): "[WinError 5] Access is
                             # denied" on the rename. yt-dlp waits and tries again, up to this many times (default 3).
                             "file_access_retries": 10, **ytaccess.opts(), **potoken.opts(), **opts})


def _stop_hook(_d=None):
    """Handed to yt-dlp as a progress hook: when the video was stopped, raising this ends the download within a moment."""
    if ctx.stopped():
        from yt_dlp.utils import DownloadCancelled
        raise DownloadCancelled("Stopped")


@contextlib.contextmanager
def _stop_aware():
    """Around a yt-dlp call: whatever yt-dlp made of the cancel (it may wrap it in its own error), the caller gets ctx.Stopped."""
    try:
        yield
    except Exception:
        ctx.check()
        raise


def _retry_with_sign_in(fn):
    """If YouTube refuses (the bot check) and the owner allowed it, find a signed-in browser and do the same thing once more."""
    @functools.wraps(fn)
    def wrapper(url, *a, **k):
        global _yt_refused_until
        try:
            return fn(url, *a, **k)
        except YouTubeBlocked:
            if not (is_youtube(url) and ytaccess.configured() and not ytaccess.state()["in_use"] and ytaccess.activate()):
                raise
            _yt_refused_until = 0.0
            applog.log("youtube.retry", "info", how=ytaccess.state()["using"], function=fn.__name__)
            return fn(url, *a, **k)
    return wrapper


def _video_format(height):
    return f"bv*[height<={height}][vcodec^=avc1]+ba[ext=m4a]/bv*[height<={height}]+ba/b[height<={height}]/b"


def _biggest(job_dir: Path, stem: str) -> Path:
    files = sorted((p for p in job_dir.glob(stem + ".*") if p.suffix not in (".part", ".ytdl")),
                   key=lambda p: p.stat().st_size, reverse=True)
    if not files:
        raise RuntimeError("Download finished but no file was produced.")
    return files[0]


@_retry_with_sign_in
def info(url: str) -> dict:
    """Title, channel and length, without downloading anything."""
    with _youtube_guard(url), _ydl({}) as ydl:
        i = ydl.extract_info(url, download=False)
    return {"title": i.get("title") or "", "uploader": i.get("uploader") or i.get("channel") or "",
            "duration": float(i.get("duration") or 0), "is_live": bool(i.get("is_live")),
            "thumbnail": i.get("thumbnail") or "", "kind": i.get("_type") or "video"}


class CaptionsUnavailable(RuntimeError):
    """The language to read is one ViralCut's own speech model cannot write, and YouTube's captions could not be had.
    `chosen` is True when the person picked the language (Settings: spoken language), False when YouTube said it."""

    def __init__(self, spoken: str, blocked: bool, chosen: bool = False):
        self.spoken, self.blocked, self.chosen = spoken, blocked, chosen
        name = "Hindi or Urdu" if (chosen and spoken == "hi") else LANGUAGE_NAMES.get(spoken.split("-")[0].lower(), spoken)
        what = f"You chose {name} captions" if chosen else f"This video is in {name}"
        super().__init__(
            (f"YouTube is limiting caption downloads right now. {what}, and ViralCut's own speech model cannot read {name} yet, "
             "so it stops here instead of making clips from wrong words. Try again in a few minutes, or add subtitles yourself.") if blocked else
            (f"{what}, but this video has no captions in {name} on YouTube, and ViralCut's own speech model reads English only for now, "
             "so it cannot make clips from it."))


OWN_LANGS = ("en",)                     # languages ViralCut's own speech model can write
LANGUAGE_NAMES = {"hi": "Hindi", "ur": "Urdu", "pa": "Punjabi", "bn": "Bengali", "ta": "Tamil", "te": "Telugu", "ar": "Arabic", "es": "Spanish",
                  "fr": "French", "de": "German", "pt": "Portuguese", "ru": "Russian", "id": "Indonesian", "tr": "Turkish", "ja": "Japanese", "ko": "Korean"}
SUBS_WAITS = (3, 8)                     # seconds to wait before each new try when YouTube answers "too many requests" for subtitles (short: if it is a refusal and not a rush, waiting does not help; the other ways below are tried next)
CAPTION_CLIENTS = ("web", "mweb", "tv", "android_vr", "web_embedded")     # the ways YouTube is asked for the same subtitle track when the first refuses (each client gets its own signed address; only "web" is known to ask for a PO token for subtitles)
_REFUSAL = re.compile(r"429|too many|403|forbidden|timed out|timeout|50[234]|connection", re.I)
_sleep = ctx.sleep                      # a stop ends the wait at once
CAPTION_KEEP_DAYS = 30


def _caption_cache(vid: str, kind: str, lang: str):
    return config.DATA_DIR / "captions" / re.sub(r"[^\w.\-]", "_", f"{vid}.{kind}.{lang}.json")


def _caption_get(vid, kind, lang):
    f = _caption_cache(vid, kind, lang)
    try:
        if time.time() - f.stat().st_mtime < CAPTION_KEEP_DAYS * 86400:
            import json
            w = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(w, list) and w and all(isinstance(x, dict) and "w" in x and "s" in x for x in w[:5]):
                return w
    except (OSError, ValueError):
        pass
    return None


def _caption_put(vid, kind, lang, words):
    import json
    f = _caption_cache(vid, kind, lang)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(words), encoding="utf-8")
        os.replace(tmp, f)
        for old in f.parent.glob("*.json"):               # nothing stays longer than it is trusted
            if time.time() - old.stat().st_mtime > 2 * CAPTION_KEEP_DAYS * 86400:
                old.unlink(missing_ok=True)
    except OSError:
        pass


def _chrome_like(ydl):
    """Browser impersonation for the caption request, when curl_cffi is installed and yt-dlp can use it (YouTube answers 429 more
    often to a client that does not look like a browser). None when it is not available: the plain request is used then."""
    try:
        from yt_dlp.networking.impersonate import ImpersonateTarget
        t = ImpersonateTarget("chrome")
        return t if ydl._impersonate_target_available(t) else None
    except Exception:  # noqa: BLE001 - never a reason to lose the captions
        return None


def _open_track(ydl, track_url: str, as_browser):
    if not as_browser:
        return ydl.urlopen(track_url)
    from yt_dlp.networking import Request
    return ydl.urlopen(Request(track_url, extensions={"impersonate": as_browser}))


def _download_track(ydl, track_url: str, waits=None) -> bytes:
    """One subtitle file. YouTube often answers 429 ("too many requests") for subtitles, which passes if we wait: try again after
    a few seconds, a little longer each time, then give up and let the caller move on."""
    waits = SUBS_WAITS if waits is None else waits
    last, as_browser = None, _chrome_like(ydl)
    for n, wait in enumerate((0,) + tuple(waits)):
        if wait:
            _sleep(wait)
        try:
            try:
                return _open_track(ydl, track_url, as_browser).read(40_000_000)
            except Exception as e:  # noqa: BLE001
                if not as_browser or re.search(r"429|too many", str(e), re.I):
                    raise
                as_browser = None           # the browser-like request itself failed (not a 429): the plain one is tried at once
                return _open_track(ydl, track_url, None).read(40_000_000)
        except Exception as e:  # noqa: BLE001
            last = e
            if not _REFUSAL.search(str(e)) or n >= len(waits):
                break
            applog.log("youtube.captions.retry", "warning", attempt=n + 1, why=str(e)[:120], next_wait_s=waits[n])
    raise last


def _same_track_names(key: str):
    """The names one subtitle track can have in another client's list: "hi-orig" is also listed as plain "hi" (the same address)."""
    return [key] + ([key[:-5]] if key.endswith("-orig") else [])


def _other_ways(url: str, kind: str, key: str):
    """The subtitle track that would not download, asked for again through the other ways YouTube offers it: each client gets its own
    signed address, and the old "web" one is the one that needs a PO token for subtitles. If that fails too and the owner allowed the
    browser sign-in, everything is tried once more signed in. Returns the words, or None."""
    import json
    for turn in (0, 1):
        for client in CAPTION_CLIENTS:
            ctx.check()
            try:
                args = {"extractor_args": {"youtube": {"player_client": [client]}}}
                with _stop_aware(), _youtube_guard(url), _ydl(args) as y2:
                    i2 = y2.extract_info(url, download=False)
                    group = (i2.get("subtitles") if kind == "manual" else i2.get("automatic_captions")) or {}
                    track = None
                    for name in _same_track_names(key):
                        track = next((f for f in group.get(name) or [] if f.get("ext") == "json3" and f.get("url")
                                      and (name == key or "tlang=" not in f["url"])), None)     # the plain name only when it is not a machine translation
                        if track:
                            break
                    if not track:
                        applog.log("youtube.captions.other_way", "info", client=client, signed_in=bool(turn), result="no such track")
                        continue
                    words = _caption_words(json.loads(_download_track(y2, track["url"], waits=())))
                if words:
                    applog.log("youtube.captions.other_way", client=client, signed_in=bool(turn), result="ok", words=len(words))
                    return words
                applog.log("youtube.captions.other_way", "info", client=client, signed_in=bool(turn), result="empty")
            except Exception as e:  # noqa: BLE001 - this way did not work: the next
                applog.log("youtube.captions.other_way", "warning", client=client, signed_in=bool(turn), result=str(e)[:160])
        if turn or not (ytaccess.configured() and not ytaccess.state()["in_use"] and ytaccess.activate()):
            break
        applog.log("youtube.retry", "info", how=ytaccess.state()["using"], function="captions")
    return None


CAPTION_CHOICES = ("en", "hi", "spoken")        # which language to read: English, Hindi or Urdu, or whatever YouTube says is spoken
CAPTION_DEFAULT = "en"
_FAMILY = {"en": ("en",), "hi": ("hi", "ur")}   # Hindi and Urdu are one choice: the same speech, two scripts


def caption_choice(v) -> str:
    return v if v in CAPTION_CHOICES else CAPTION_DEFAULT


def _lang_base(k: str) -> str:
    return str(k).split("-")[0].lower()


def pick_tracks(manual: dict, auto: dict, hint: str = "", prefer: str = "spoken"):
    """Which caption tracks to try, best first, for the language the person chose. Returns (spoken, languages, tries, skipped):
    `tries` is [(kind, key, formats)], `skipped` says why a track was not trusted (shown in the log).
    A video can carry many tracks. YouTube's "automatic" list holds the real speech-to-text track (its key ends in "-orig") AND a
    machine translation into every other language, so an automatic track is used only when it is the original; a track a person
    uploaded (manual) is used as is. `hint` is the language YouTube's page says is spoken, which is sometimes wrong, so when the
    person chose a language (prefer "en" or "hi") the choice wins and the hint only orders the tracks."""
    manual, auto = manual or {}, auto or {}
    orig = next((k for k in sorted(auto) if k.endswith("-orig")), None)
    spoken = (orig[:-5] if orig else (hint or "")) or ""
    sbase = _lang_base(spoken) if spoken else ""
    if prefer in _FAMILY:
        langs = list(_FAMILY[prefer])
        if sbase in langs:
            langs.remove(sbase)
            langs.insert(0, sbase)
    else:                                        # "spoken": only what YouTube says is spoken (a person's captions could be a translation if unknown)
        langs = [sbase] if sbase else []
    tries, skipped = [], []
    for lang in langs:
        for k in sorted((k for k in manual if _lang_base(k) == lang), key=lambda k: (k.lower() != spoken.lower(), len(k), k)):
            tries.append(("manual", k, manual[k]))
            break                                # the best person-made track of this language is enough
        if f"{lang}-orig" in auto:
            tries.append(("auto", f"{lang}-orig", auto[f"{lang}-orig"]))
            continue
        genuine = (_lang_base(orig) == lang) if orig else (not sbase or sbase == lang)
        key = hint if (hint and hint in auto and _lang_base(hint) == lang) else lang
        if key in auto and genuine:
            tries.append(("auto", key, auto[key]))
        elif key in auto:
            skipped.append(f"auto:{key} is a translation of {spoken}")
    return spoken, langs, tries, skipped


@_retry_with_sign_in
def youtube_words(url: str, covers=None, prefer: str = "spoken"):
    """YouTube's own transcript of a video, word by word: ([{'w', 's', 'e'}, ...], language, kind), or None.
    `prefer` is the language to read: "en" (English), "hi" (Hindi or Urdu) or "spoken" (what YouTube says is spoken).
    For that language, in this order (see pick_tracks; never a machine translation):
      1. captions a person uploaded ("manual": best spelling and punctuation; timed per line, so the words in a line are spread evenly)
      2. YouTube's own speech-to-text captions ("auto": timed per word)
    `covers(words)` says whether a candidate is good enough (reaches the end, enough talking); a weak one is skipped and the
    next is tried. None means: write the transcript ourselves (only for English). `kind` is "manual" or "auto"."""
    if not is_youtube(url):
        return None
    import json
    prefer = prefer if prefer in CAPTION_CHOICES else "spoken"
    with _youtube_guard(url), _ydl({}) as ydl:
        i = ydl.extract_info(url, download=False)
        auto = i.get("automatic_captions") or {}
        manual = i.get("subtitles") or {}
        spoken, langs, tries, skipped = pick_tracks(manual, auto, i.get("language") or "", prefer)
        base = _lang_base(spoken) if spoken else ""
        applog.log("youtube.captions.found", spoken=spoken or "unknown", chose=prefer, manual=",".join(sorted(manual)[:12]), auto=",".join(sorted(auto)[:6]),
                   will_try=",".join(f"{t[0]}:{t[1]}" for t in tries), not_trusted="; ".join(skipped)[:200])
        if prefer in _FAMILY and base and base not in _FAMILY[prefer]:
            applog.log("youtube.captions.language_note", "warning", youtube_says=spoken, you_chose=prefer)
        vid = str(i.get("id") or "")
        failed = False
        for kind, k, formats in tries:
            words = _caption_get(vid, kind, k) if vid else None
            if words:
                applog.log("youtube.captions.cached", kind=kind, lang=k, words=len(words))
            else:
                track = next((f for f in formats or [] if f.get("ext") == "json3" and f.get("url")), None)
                if not track:
                    applog.log("youtube.captions.skip", "warning", kind=kind, lang=k, why="no json3 version offered")
                    continue
                try:
                    words = _caption_words(json.loads(_download_track(ydl, track["url"])))
                except Exception as e:  # noqa: BLE001 - this kind would not download (often a 429 for subtitles): the other ways, then the next kind
                    words = None
                    applog.log("youtube.captions.skip", "warning", kind=kind, lang=k, why=str(e)[:200], client=track.get("__yt_dlp_client", ""))
                    if _REFUSAL.search(str(e)):
                        words = _other_ways(url, kind, k)
                    if not words:
                        failed = True
                        continue
                if words and vid:
                    _caption_put(vid, kind, k, words)
            if words and (covers is None or covers(words)):
                applog.log("youtube.captions.used", kind=kind, lang=k, words=len(words))
                return words, k.replace("-orig", ""), kind
            applog.log("youtube.captions.skip", "info", kind=kind, lang=k, why="empty" if not words else "does not cover the video")
        need = {"en": "en", "hi": "hi"}.get(prefer, base)       # the language our own speech model would have to write
        if need and need not in OWN_LANGS:          # our own speech model would only make nonsense of this language
            applog.log("youtube.captions.unavailable", "warning", spoken=spoken, chose=prefer, blocked=failed)
            raise CaptionsUnavailable(need if prefer in _FAMILY else spoken, failed, chosen=prefer in _FAMILY)
    return None


@_retry_with_sign_in
def youtube_english_words(url: str):
    """YouTube's English captions of a video spoken in another language: ones a person wrote if there are any,
    otherwise YouTube's own translation of its transcript. Word list like youtube_words, or None."""
    if not is_youtube(url):
        return None
    import json
    with _youtube_guard(url), _ydl({}) as ydl:
        i = ydl.extract_info(url, download=False)
        tracks = []
        for group in (i.get("subtitles") or {}, i.get("automatic_captions") or {}):
            for k in ("en", "en-US", "en-GB"):
                tracks.append(next((f for f in group.get(k) or [] if f.get("ext") == "json3" and f.get("url")), None))
        track = next((t for t in tracks if t), None)
        if not track:
            return None
        raw = ydl.urlopen(track["url"]).read(40_000_000)
    words = _caption_words(json.loads(raw))
    return words or None


def _caption_words(data: dict) -> list:
    out = []
    for ev in data.get("events") or []:
        segs = [x for x in ev.get("segs") or [] if (x.get("utf8") or "").strip()]
        if not segs:
            continue
        t0, dur = float(ev.get("tStartMs") or 0), float(ev.get("dDurationMs") or 0)
        timed = len(segs) > 1 or "tOffsetMs" in segs[0]
        for x in segs:
            parts = x["utf8"].split()
            for n, w in enumerate(parts):
                if re.fullmatch(r"[\[(].*[\])]", w) or w in ("[", "]", "__"):
                    continue                      # [Music], [Applause], and words YouTube blanked out
                # a line with no word timings: its words are spread evenly over the time the line was on screen
                at = t0 + float(x.get("tOffsetMs") or 0) if timed else t0 + dur * n / max(1, len(parts))
                out.append({"w": w, "s": round(at / 1000, 2)})
    out.sort(key=lambda w: w["s"])
    for n, w in enumerate(out):
        nxt = out[n + 1]["s"] if n + 1 < len(out) else w["s"] + 0.4
        w["e"] = round(max(w["s"] + 0.08, min(nxt, w["s"] + 0.6)), 2)
    return out


_PREVIEWS: dict = {}


@_retry_with_sign_in
def preview(url: str) -> dict:
    """What the user will get from a link, checked before any work starts. The thumbnail comes back inline
    (the page may only load images from this site). Cached, so retyping a link costs nothing."""
    url = url.strip()
    if url in _PREVIEWS:
        return _PREVIEWS[url]
    i = info(url)
    if i["kind"] != "video" or not i["title"]:
        raise ValueError("That link is a channel or playlist, not a single video.")
    thumb = ""
    t = i.get("thumbnail") or ""
    if t.startswith("https://"):
        import base64
        import urllib.request
        try:
            req = urllib.request.Request(t, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=6) as r:
                ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip()
                data = r.read(600_000 + 1)
            if ctype in ("image/jpeg", "image/png", "image/webp") and len(data) <= 600_000:
                thumb = f"data:{ctype};base64," + base64.b64encode(data).decode()
        except Exception:
            thumb = ""
    out = {"title": i["title"][:200], "uploader": i["uploader"][:120], "duration": i["duration"],
           "is_live": i["is_live"], "thumb": thumb}
    if len(_PREVIEWS) > 300:
        _PREVIEWS.pop(next(iter(_PREVIEWS)))
    _PREVIEWS[url] = out
    return out


def save_thumb(job_dir: Path, url: str = "", video: Path = None) -> bool:
    """A small picture for the video list: the link's own thumbnail, or a frame from an uploaded file."""
    import base64
    out = Path(job_dir) / "clips" / "thumb.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        if url:
            p = _PREVIEWS.get(url.strip()) or preview(url)
            if not p.get("thumb"):
                return False
            out.write_bytes(base64.b64decode(p["thumb"].split(",", 1)[1]))
            return True
        if video:
            d = probe(video).get("duration") or 0
            run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{min(3.0, d / 3):.2f}", "-i", str(video),
                 "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "4", str(out)])
            return out.is_file()
    except Exception:
        return False
    return False


@_retry_with_sign_in
def download_audio(url: str, job_dir: Path, on_progress=None) -> Path:
    """Audio only: a few seconds even for long videos, and all the AI needs to pick clips."""
    def hook(d):
        _stop_hook()
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if on_progress and d.get("status") == "downloading" and total:
            on_progress(d.get("downloaded_bytes", 0) / total)

    with _stop_aware(), _youtube_guard(url), _ydl({"format": "ba[ext=m4a]/ba/worst", "outtmpl": str(job_dir / "audio_src.%(ext)s"),
               "progress_hooks": [hook]}) as ydl:
        ydl.download([url])
    return _biggest(job_dir, "audio_src")


@_retry_with_sign_in
def progress_fraction(d: dict, best: float = 0.0) -> float:
    """yt-dlp's progress report -> how much of the download is done (0..1). Never goes backwards (video and sound come as two files)."""
    try:
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        got = d.get("downloaded_bytes") or 0
        if d.get("status") == "finished" or not total:
            return best
        return max(best, min(0.99, got / total))
    except (TypeError, ValueError):
        return best


def download(url: str, job_dir: Path, height=720, on_progress=None) -> Path:
    """The whole video. Used for shorter videos, where this is quicker than fetching pieces. on_progress(0..1) is called as it arrives."""
    best = [0.0]

    def hook(d):
        _stop_hook()
        best[0] = progress_fraction(d, best[0])
        if on_progress:
            on_progress(best[0])
    with _stop_aware(), _youtube_guard(url), _ydl({"format": _video_format(height), "merge_output_format": "mp4", "progress_hooks": [hook],
                                    "outtmpl": str(job_dir / "source.%(ext)s")}) as ydl:
        t0 = time.time()
        ydl.download([url])
    out = _biggest(job_dir, "source")
    _note_download("whole", out, t0)
    return out


@_retry_with_sign_in
def download_section(url: str, out_dir: Path, stem: str, start: float, end: float, height=720) -> Path:
    """Just one stretch of the video. The cut lands on a keyframe, so find_offset() pins the true start."""
    from yt_dlp.utils import download_range_func
    out_dir.mkdir(parents=True, exist_ok=True)
    with _stop_aware(), _youtube_guard(url), _ydl({"format": _video_format(height), "merge_output_format": "mp4", "progress_hooks": [_stop_hook],
               "outtmpl": str(out_dir / (stem + ".%(ext)s")),
               "download_ranges": download_range_func(None, [(max(0.0, start), end)])}) as ydl:
        t0 = time.time()
        ydl.download([url])
    out = _biggest(out_dir, stem)
    _note_download("piece", out, t0, seconds=max(0.0, end - start))
    return out


WHOLE_MBPS = 1.5        # megabytes a second a whole-video download reaches; measured 1.4 to 2.2 on the owner's line (log 2026-12-05)


def whole_speed() -> float:
    """What the last whole-video downloads reached (half old, half new), so the choice between a whole video and pieces follows this connection."""
    return WHOLE_MBPS


def _note_download(kind, path, t0, seconds=0.0):
    """How fast a download really was, so the choice between a whole video and pieces can be checked from the log."""
    global WHOLE_MBPS
    try:
        took = max(0.01, time.time() - t0)
        mb = path.stat().st_size / 1e6
        if kind == "whole" and mb >= 20 and took >= 5:
            WHOLE_MBPS = round(0.5 * WHOLE_MBPS + 0.5 * min(20.0, mb / took), 2)
        applog.log("media.download", kind=kind, mb=round(mb, 1), seconds=round(took), mb_per_s=round(mb / took, 2),
                   video_s=round(seconds) if seconds else "", x_realtime=round(seconds / took, 2) if seconds else "")
    except OSError:
        pass


def find_offset(full: np.ndarray, part: np.ndarray, expected: float, search=20.0) -> float:
    """Where in the full audio (seconds) a downloaded piece really begins, by matching the sound itself."""
    n = min(len(part), 30 * 16000)
    a0 = max(0, int((expected - search) * 16000))
    hay = full[a0: int((expected + search) * 16000) + n].astype(np.float32)
    needle = part[:n].astype(np.float32)
    if n < 16000 or len(hay) < n or float(np.abs(needle).mean()) < 20:
        return expected  # too short or silent to match: trust the requested time
    size = 1 << (len(hay) + n).bit_length()
    corr = np.fft.irfft(np.fft.rfft(hay, size) * np.conj(np.fft.rfft(needle, size)), size)[: len(hay) - n + 1]
    return (a0 + int(np.argmax(corr))) / 16000


def probe(path: Path) -> dict:
    out = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    data = json.loads(out)
    v = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    if not v:
        raise RuntimeError("This file has no video track.")
    if not any(s["codec_type"] == "audio" for s in data["streams"]):
        raise RuntimeError("This file has no audio track, so there is nothing to transcribe.")
    w, h = int(v["width"]), int(v["height"])
    if w * h > 3840 * 2160 or w < 16 or h < 16:
        raise RuntimeError("This video's resolution isn't supported (4K is the largest).")
    rot = str((v.get("side_data_list") or [{}])[0].get("rotation", "0"))
    if rot.lstrip("-") in ("90", "270"):
        w, h = h, w
    return {"width": w, "height": h, "duration": float(data["format"]["duration"])}


def extract_audio(src: Path, wav: Path):
    # first_pts=0 pads any gap before the audio starts, so second 0 of the wav is second 0 of the file
    # -t: never more audio than the longest video allowed, whatever the file claims about itself
    run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-t", str(int(config.MAX_VIDEO_HOURS * 3600) + 60),
         "-af", "aresample=async=1:first_pts=0", "-c:a", "pcm_s16le", str(wav)])


def audio_window(path: Path, start: float, dur: float) -> np.ndarray:
    """Just `dur` seconds of the sound of a file, from `start` seconds in (16 kHz, mono)."""
    p = proc.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, start):.2f}", "-t", f"{max(1.0, dur):.2f}", "-i", str(path), "-vn", "-ac", "1",
                  "-ar", "16000", "-f", "s16le", "-"], timeout=600, text=False)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {p.stderr[-800:].decode('utf-8', 'replace')}")
    return np.frombuffer(p.stdout, dtype=np.int16)


def load_audio(wav: Path) -> np.ndarray:
    data, sr = sf.read(str(wav), dtype="int16")
    assert sr == 16000
    return data


def loudness_per_second(audio: np.ndarray) -> np.ndarray:
    """RMS level in dB for each second of audio."""
    n = len(audio) // 16000
    if n == 0:
        return np.zeros(1, dtype=np.float32)
    x = audio[: n * 16000].reshape(n, 16000).astype(np.float32) / 32768.0
    rms = np.sqrt((x ** 2).mean(axis=1) + 1e-10)
    return (20 * np.log10(rms)).astype(np.float32)
