"""Job pipeline: get video -> audio -> transcript -> AI picks -> rendered clips. One heavy task at a time."""
import collections
import json
import os
import math
import queue
import shutil
import threading
import time
import traceback
import uuid
import weakref
from pathlib import Path

from . import applog, brain, config, creators, trace, ctx, load, media, render, roman, safe, subs, transcribe, usage

class _FairQueue:
    """Whose video is next. Each person has their own line and the lines take turns, so someone who adds ten
    videos does not make everyone else wait behind all ten. Small tasks (re-making one clip) go first."""

    def __init__(self):
        self.cv = threading.Condition()
        self.quick = collections.deque()
        self.lines = {}                       # user -> their waiting videos, oldest first
        self.turn = collections.deque()       # users with something waiting, in the order they will be served
        self.epoch = 0                        # goes up whenever the line moves
        self._pos = (0.0, {})
        self.running = 0                      # videos being worked on right now
        self.last_start = 0.0
        self.held = False                     # videos are waiting only because the machine is near full

    def _room(self) -> bool:
        """May one more video start? One always may. More only while the machine has room, and a few seconds
        after the last one started, so its weight is already showing in the measurements."""
        if self.running == 0:
            return True
        return self.running < config.JOB_WORKERS and time.time() - self.last_start > 6 and not load.busy()

    def done(self):
        with self.cv:
            self.running = max(0, self.running - 1)
            self.cv.notify_all()

    def put(self, item, user=None):
        with self.cv:
            if user is None:
                self.quick.append(item)
            else:
                if user not in self.lines:
                    self.lines[user] = collections.deque()
                    self.turn.append(user)
                self.lines[user].append(item)
            self.epoch += 1
            self.cv.notify()

    def get(self, quick_only=False):
        with self.cv:
            while True:
                if self.quick:
                    self.epoch += 1
                    return self.quick.popleft()
                if not quick_only and self.turn:
                    if self._room():
                        break
                    if not self.held:
                        self.held = True
                        self.epoch += 1
                elif self.held:
                    self.held = False
                    self.epoch += 1
                self.cv.wait(1.0)             # looked at again every second: the line moves the moment there is room
            self.epoch += 1
            self.held = False
            self.running += 1
            self.last_start = time.time()
            user = self.turn.popleft()
            item = self.lines[user].popleft()
            if self.lines[user]:
                self.turn.append(user)
            else:
                del self.lines[user]
            return item

    def ahead(self) -> dict:
        """job id -> how many videos will start before it. Worked out at most once a second."""
        with self.cv:
            if time.time() - self._pos[0] < 1:
                return self._pos[1]
            out, lines, order, n = {}, {u: list(q) for u, q in self.lines.items()}, list(self.turn), 0
            depth = 0
            while order:
                nxt = []
                for u in order:
                    if depth < len(lines[u]):
                        out[lines[u][depth][1]] = n
                        n += 1
                        if depth + 1 < len(lines[u]):
                            nxt.append(u)
                order, depth = nxt, depth + 1
            self._pos = (time.time(), out)
            return out


_q = _FairQueue()
_live_q: "queue.Queue" = queue.Queue()   # live clips never wait behind a long video
_jobs: dict = {}
_by_user: dict = {}                       # user -> {job id: job}: listing one person's videos never scans everyone's
_lock = threading.RLock()
on_clip_ready: list = []   # callbacks (job, clip), run once when a clip first finishes

DEFAULTS = {"max_clips": 6, "min_len": 15, "max_len": 60, "style": "bounce", "layout": "blur", "quality": 720,
            "mode": "stream", "captions": media.CAPTION_DEFAULT, "draft": True, "range_start": None, "range_end": None, "subs": None}
DRAFT_HEIGHT = 480      # the first look at a link-based video is downloaded this small; the clips you keep are fetched again at "quality"


LIMITS = {"max_clips": (1, 20), "min_len": (5, 120), "max_len": (10, 180), "quality": (360, 1080)}


def clean_options(options) -> dict:
    """Only known settings, each inside its allowed range. Raises ValueError on nonsense."""
    out = {}
    for k, v in (options if isinstance(options, dict) else {}).items():
        if k not in DEFAULTS or v in ("", None):
            continue
        if k in LIMITS:
            lo, hi = LIMITS[k]
            try:
                v = max(lo, min(hi, int(float(v))))
            except (OverflowError, ValueError):          # "inf", "nan", 1e999, "abc": a plain answer, not a server error
                raise ValueError(f"The setting \"{k}\" must be a number.") from None
        elif k == "mode":
            v = brain.mode_of(v)
        elif k == "captions":                    # which language to read: en, hi (Hindi or Urdu) or spoken
            v = media.caption_choice(v)
        elif k == "subs":                        # the id of subtitles the person added (studio/subs.py)
            if not (isinstance(v, str) and subs._ID.fullmatch(v)):
                continue
        elif k == "draft":
            v = v is True or str(v).strip().lower() in ("1", "true", "yes", "on")
        elif k == "style":
            v = v if v in render.STYLES else DEFAULTS["style"]
        elif k == "layout":
            v = v if v in render.layouts() else DEFAULTS["layout"]
        else:                                    # range_start, range_end: seconds into the video
            v = float(v)
            if not math.isfinite(v) or v < 0:
                raise ValueError("That part of the video isn't valid.")
        out[k] = v
    if out.get("range_end") is not None and out["range_end"] <= out.get("range_start", 0):
        raise ValueError("The end of the chosen part must be after its start.")
    return out


def job_dir(jid) -> Path:
    return Path(_jobs[jid]["dir"])


HIDDEN = ("dir", "user", "source_path", "recover")


def public(job) -> dict:
    """What the browser may see: no server paths, no owner id."""
    out = {k: v for k, v in job.items() if k not in HIDDEN}
    out["source"] = {k: v for k, v in job["source"].items() if k != "path"}
    out["clips"] = [{k: v for k, v in c.items() if k not in ("src", "fixed_words", "fixed_for", "prev")} | {"can_undo": bool(c.get("prev"))} for c in job["clips"]]
    ai = job.get("ai") or {}
    out["ai"] = {"tokens": ai.get("tokens", 0), "note": ai.get("note", ""), "used": bool(ai.get("model"))}   # never the model, never raw errors
    if job.get("status") == "queued":
        n = _q.ahead().get(job["id"])
        if n:
            out["stage"] = (f"High demand right now: {n} video{'s' if n != 1 else ''} ahead of yours" if _q.held else
                            f"Waiting in line: {n} video{'s' if n != 1 else ''} ahead of yours")
        elif n == 0 and _q.held:
            out["stage"] = "High demand right now: yours is next"
    return out


def save(job):
    ctx.bump(job.get("user"))
    with _lock:
        d = Path(job["dir"])
        for _ in range(5):
            try:
                text = json.dumps(job, indent=1)
                break
            except RuntimeError:  # changed mid-dump by another thread
                time.sleep(0.05)
        else:
            return
        tmp = d / "job.json.tmp"
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(d / "job.json")


Cancelled = ctx.Stopped        # the owner stopped this video, or the supervisor found it stuck (also raised from media, transcribe and proc)

_scopes = weakref.WeakValueDictionary()      # video id -> its Stop button (lives while some work of that video runs)
_closing = False                             # the server is shutting down: running videos are left to be picked up again on the next start
FORCE_AFTER = 12                             # seconds after Stop before the page is told "Stopped" even if the worker has not noticed yet


def scope_for(jid) -> ctx.Scope:
    with _lock:
        sc = _scopes.get(jid)
        if sc is None or sc.event.is_set():
            sc = ctx.Scope()
            _scopes[jid] = sc
        return sc


def stop_all():
    """The server is closing: end every running program and wait, so closing does not wait for long cuts and downloads."""
    global _closing
    _closing = True
    for sc in list(_scopes.values()):
        sc.stop("The app was closed.")


def _check(job):
    if job.get("cancel"):
        raise Cancelled(job.get("cancel_reason") or "Stopped by you.")


def _set(job, **kw):
    with _lock:
        if job.get("cancel") and kw.get("status") != "error":
            raise Cancelled(job.get("cancel_reason") or "Stopped by you.")
        job.update(kw, beat=time.time())
    if "stage" in kw or "status" in kw:
        applog.log("job", job=str(job.get("id", ""))[:12], status=job.get("status"), stage=job.get("stage"), error=kw.get("error"))
    save(job)


BLOCK_LEAD = 60        # seconds of the previous part the AI also reads, so a moment that crosses the join is not lost


def with_lead(prior, bw, shift, lead):
    """The words the AI reads for one part: the last `lead` seconds of the part before, then this part. Times are
    counted from `base` (the start of that lead-in). Returns (words, base)."""
    lead = max(0.0, min(float(lead), shift)) if prior else 0.0
    base = shift - lead
    old = [dict(w, s=round(w["s"] - base, 2), e=round(w["e"] - base, 2)) for w in prior if base <= w["s"] < shift]
    if not old:
        return list(bw), shift
    return old + [dict(w, s=round(w["s"] + lead, 2), e=round(w["e"] + lead, 2)) for w in bw], base


def cancel(jid, uid=None, reason="Stopped by you.") -> bool:
    """Stops a video: a waiting one never starts, a running one stops at its next step (a clip being cut at that
    moment is finished first). What was already made stays. Returns False when there is nothing to stop."""
    with _lock:
        job = _jobs.get(jid)
        if not job or (uid is not None and job["user"] != uid) or job.get("status") not in ("queued", "running"):
            return False
        again = bool(job.get("cancel"))
        job["cancel"], job["cancel_reason"] = True, reason
        was_waiting = job["status"] == "queued"
    if was_waiting:
        job.update(status="error", error=reason, stage="Stopped")
        job.pop("resume", None)
        save(job)
    else:
        job["stage"] = "Stopping..."               # the page says so at once; the worker ends within a moment
        job["cancel_at"] = job.get("cancel_at") or time.time()
        save(job)
        sc = _scopes.get(jid)
        if sc:
            sc.stop(reason)                         # wakes every wait and kills the running ffmpeg
        applog.log("job.stop_asked", job=str(jid)[:12], worker_found=bool(sc), again=again)
        if again:
            _force_stopped(jid)                     # pressed twice: no more waiting for the worker
        else:
            t = threading.Timer(FORCE_AFTER, _force_stopped, (jid,))
            t.daemon = True
            t.start()
    return True


def _force_stopped(jid):
    """The worker did not end by itself in time (it may sit in a call that cannot be interrupted, like one slow AI answer).
    The page is told "Stopped" now so the person is not left waiting; the worker thread ends on its own a little later and
    its result is thrown away."""
    job = _jobs.get(jid)
    if not job or job.get("status") != "running" or not job.get("cancel"):
        return
    for c in job["clips"]:
        if c.get("status") in ("queued", "rendering"):
            c.update(status="error", error="The video stopped before this clip was made.")
    job.pop("cancel_at", None)
    job.update(status="error", error=job.get("cancel_reason") or "Stopped by you.", stage="Stopped", beat=time.time())
    applog.log("job.stop_forced", job=str(jid)[:12], after_s=FORCE_AFTER)
    save(job)


STALL = 20 * 60          # seconds without any sign of life before the supervisor stops a video


def supervise_once(now=None) -> list:
    """Stops videos that show no sign of life (no stage or progress change) for STALL seconds, so one stuck
    download or model never holds a worker for ever. Also clears half-written files. Returns the ids stopped."""
    now = time.time() if now is None else now
    stopped = []
    for j in all_jobs():
        if j.get("status") == "running" and not j.get("cancel") and now - float(j.get("beat") or j.get("created") or now) > STALL:
            if cancel(j["id"], None, "This video stopped responding and was stopped. Try it again."):
                stopped.append(j["id"])
    return stopped


def _supervisor():
    while True:
        time.sleep(60)
        try:
            supervise_once()
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def _remap(path, folder: Path):
    """Paths saved before data moved into per-user folders (or on another machine): find the file by name."""
    if path and not Path(path).exists():
        cand = folder / Path(str(path).replace("\\", "/")).name
        if cand.exists():
            return str(cand)
    return path


def _load_file(f: Path, uid: str):
    try:
        job = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    job.update(dir=str(f.parent), user=uid)
    job.setdefault("kind", "video")
    job.setdefault("creator", None)
    if job.get("source_path"):
        job["source_path"] = _remap(job["source_path"], f.parent)
    if job.get("source", {}).get("path"):
        job["source"]["path"] = _remap(job["source"]["path"], f.parent)
    if job.get("status") in ("queued", "running") and job.get("kind") != "live":
        # Picked up again as soon as the server is back (jobs.start), from the last finished part of the transcript.
        job.update(status="queued", stage="Picking up where it stopped", error=None, resume=True)
    if job.get("status") == "live":
        job.update(status="done", stage="Recording paused by a server update", was_live=True)
    buffered = job.get("kind") == "live" and any((f.parent / "buffer").glob("*.ts"))
    for c in job.get("clips", []):
        if c.get("src"):
            c["src"] = _remap(c["src"], f.parent / "clips")
        if c.get("status") in ("rendering", "queued"):
            if buffered and not c.get("src"):
                c["status"] = "queued"  # the stream is still on disk: live.recover() finishes these
                job["recover"] = True
            elif job.get("resume"):
                c["status"] = "queued"  # the video is being picked up again: this clip is made then
            elif job.get("kind") != "live" and (f.parent / "words.json").is_file():
                c["status"] = "queued"  # a single clip being re-made: jobs.start() makes it again
                job.setdefault("remake", []).append(c["id"])
            else:
                c.update(status="error", error="Interrupted by a restart. Open it and press Save and re-make.")
    _jobs[job["id"]] = job
    _by_user.setdefault(uid, {})[job["id"]] = job


def load_user(uid: str):
    d = config.USERS_DIR / uid
    for f in list((d / "jobs").glob("*/job.json")) + list((d / "creators").glob("*/*/*/job.json")):
        _load_file(f, uid)


def load_all():
    for d in config.USERS_DIR.iterdir():
        if d.is_dir():
            load_user(d.name)


def all_jobs() -> list:
    """Every user's jobs. Only for background work; never send this to a browser."""
    with _lock:
        return list(_jobs.values())


def list_jobs():
    u = ctx.uid()
    with _lock:
        return sorted((dict(j) for j in _by_user.get(u, {}).values()), key=lambda j: -j["created"])


def get(jid):
    """The job, only if it belongs to whoever this code is running for."""
    job = _jobs.get(jid)
    return job if job and job["user"] == ctx.uid() else None


def busy_count() -> int:
    u = ctx.uid()
    return sum(1 for j in list(_by_user.get(u, {}).values()) if j["kind"] == "video" and j["status"] in ("queued", "running"))


def waiting_total() -> int:
    return sum(1 for j in list(_jobs.values()) if j["kind"] == "video" and j["status"] == "queued")


def queue_epoch() -> int:
    return _q.epoch


def running_now() -> int:
    return _q.running


def create(source: dict, options: dict, enqueue=True, creator=None, kind="video") -> dict:
    jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:10]
    c = creators.get(creator) if creator else None
    if c:
        d = creators.root(c["id"]) / ("live" if kind == "live" else "videos") / jid
        base = {**DEFAULTS, **{k: c[k] for k in ("max_clips", "min_len", "max_len", "style", "layout", "mode", "captions") if k in c}}
    else:
        d, base, creator = config.user_dir(ctx.uid()) / "jobs" / jid, dict(DEFAULTS), None
    d.mkdir(parents=True)
    opts = {**base, **clean_options(options)}
    if opts["min_len"] >= opts["max_len"]:
        opts["min_len"] = max(5, opts["max_len"] - 5)
    job = {"id": jid, "user": ctx.uid(), "kind": kind, "creator": creator, "dir": str(d), "created": time.time(), "source": source,
           "options": opts, "status": "queued", "stage": "Waiting", "progress": 0.0,
           "title": source.get("name", ""), "uploader": "", "duration": 0, "clips": [], "error": None, "ai": {}}
    with _lock:
        _jobs[jid] = job
        _by_user.setdefault(job["user"], {})[jid] = job
    save(job)
    if enqueue:
        _q.put(("job", jid, None), user=job["user"])
    return job


def enqueue(job):
    save(job)
    _q.put(("job", job["id"], None), user=job["user"])


def submit(fn):
    """Run any heavy task (a render, a cleanup) on the single worker, in order."""
    _q.put(("fn", ctx.bind(fn), None))


def submit_live(fn):
    """Live-stream renders and cleanups: their own worker, so a long video can never hold them up."""
    _live_q.put(ctx.bind(fn))


def _live_worker():
    while True:
        fn = _live_q.get()
        try:
            fn()
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def delete(jid):
    with _lock:
        job = _jobs.pop(jid, None)
        if job:
            _by_user.get(job["user"], {}).pop(jid, None)
    if job:
        ctx.bump(job["user"])
        shutil.rmtree(job["dir"], ignore_errors=True)
    return bool(job)


PREV_KEYS = ("start", "end", "hook", "title", "description", "style", "layout", "rev")


def _keep_previous(job, clip):
    """Before an edit is made: set aside the clip as it is now (its settings and its files), so one step can be undone."""
    d = Path(job["dir"]) / "clips"
    mp4, jpg = d / f"{clip['id']}.mp4", d / f"{clip['id']}.jpg"
    if clip.get("status") != "done" or not (mp4.is_file() and jpg.is_file()):
        return
    keep = d / "_prev"
    keep.mkdir(exist_ok=True)
    shutil.copyfile(mp4, keep / mp4.name)
    shutil.copyfile(jpg, keep / jpg.name)
    clip["prev"] = {k: clip.get(k) for k in PREV_KEYS}


def undo_clip(jid, cid) -> bool:
    """Brings back the version before the last edit. Doing it again brings the edit back (the two swap places)."""
    job = _jobs[jid]
    clip = next(c for c in job["clips"] if c["id"] == cid)
    prev = clip.get("prev")
    d = Path(job["dir"]) / "clips"
    keep = d / "_prev"
    if clip.get("status") != "done" or not prev or not all((keep / f"{cid}.{e}").is_file() for e in ("mp4", "jpg")):
        return False
    now = {k: clip.get(k) for k in PREV_KEYS}
    for e in ("mp4", "jpg"):
        a, b, tmp = d / f"{cid}.{e}", keep / f"{cid}.{e}", keep / f"{cid}.{e}.swap"
        os.replace(a, tmp)
        os.replace(b, a)
        os.replace(tmp, b)
    clip.update(prev, version=clip.get("version", 0) + 1, prev=now)
    save(job)
    return True


def _changed(clip, changes: dict) -> dict:
    """The clip as it would be after these edits (checked, nothing saved)."""
    new = dict(clip)
    for k in ("start", "end"):
        if k in changes:
            new[k] = round(float(changes[k]), 2)
    if "src_offset" in clip:  # live clip: can only move inside the saved piece of stream
        new["start"] = max(new["start"], clip["src_offset"])
        new["end"] = min(new["end"], clip["src_end"])
    if not (math.isfinite(new["start"]) and math.isfinite(new["end"])) or new["start"] < 0:
        raise ValueError("Those times aren't valid.")
    if not 3 <= new["end"] - new["start"] <= 180:
        raise ValueError("A clip can be 3 to 180 seconds long.")
    for k in ("hook", "title", "description", "style", "layout"):
        if k in changes:
            new[k] = str(changes[k])[:{"hook": 60, "title": 100, "description": 2000}.get(k, 20)]
    if new.get("style") not in render.STYLES:
        new["style"] = DEFAULTS["style"]
    if new.get("layout") not in render.layouts():
        new["layout"] = DEFAULTS["layout"]
    return new


def request_render(jid, cid, changes: dict):
    job = _jobs[jid]
    clip = next(c for c in job["clips"] if c["id"] == cid)
    new = _changed(clip, changes)
    _keep_previous(job, clip)
    clip.update(new, status="queued")
    save(job)
    _q.put(("clip", jid, cid))


def request_restyle(jid, style, layout, except_cid=None):
    """The same caption style and layout on every clip of this video that is not busy. Returns how many were queued."""
    job = _jobs[jid]
    n = 0
    for c in list(job["clips"]):
        if c["id"] == except_cid or c.get("status") not in ("done", "error"):
            continue
        if (c.get("style"), c.get("layout")) == (style, layout):
            continue
        request_render(jid, c["id"], {"style": style, "layout": layout})
        n += 1
    return n


def preview_clip(jid, cid, changes: dict) -> bytes:
    """A still picture of one clip with edits that have not been saved: for the preview beside the dropdowns."""
    job = _jobs[jid]
    clip = next(c for c in job["clips"] if c["id"] == cid)
    new = _changed(clip, changes)
    d = Path(job["dir"])
    off = clip.get("src_offset", 0.0)
    src = Path(clip["src"]) if clip.get("src") else Path(job["source_path"])
    if not src.is_file():
        raise ValueError("The video file for this clip is not there any more.")
    pool_words = clip.get("fixed_words") or []
    if not any(new["start"] - 1 <= w["s"] <= new["end"] + 1 for w in pool_words):
        f = d / "words.json"
        pool_words = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else []
    raw = [w for w in pool_words if new["start"] - 1 <= w["s"] <= new["end"] + 1]
    local = dict(new, start=new["start"] - off, end=new["end"] - off, hook=roman.to_roman(new.get("hook") or ""))
    near = [dict(w, s=w["s"] - off, e=w["e"] - off) for w in roman.words(raw)]
    cw, ch = clip.get("w") or job["width"], clip.get("h") or job["height"]
    return render.preview_frame(src, local, near, cw, ch)


def _height(job) -> int:
    """How tall to download: small for the first look (draft), the chosen quality otherwise."""
    return DRAFT_HEIGHT if job.get("draft") else int(job["options"]["quality"])


FINAL_QUALITIES = (720, 1080)


def _clip_height(job, clip) -> int:
    """How tall the clip's own video is now (a draft is DRAFT_HEIGHT)."""
    return int(clip.get("quality") or (DRAFT_HEIGHT if clip.get("draft") else job["options"].get("quality") or 720))


def request_final(jid, cids=None, quality=None):
    """Make clips again from a full-quality download. `cids` None means every clip that qualifies.
    Without `quality`: the draft clips, at the video's chosen quality. With `quality` (720 or 1080): the video's quality becomes that,
    and every clip (draft or already finished) that is smaller than it is made again, so a 720p clip can be made 1080p later."""
    job = _jobs[jid]
    if job["status"] in ("queued", "running"):
        raise ValueError("Wait until the video has finished.")
    if quality is not None:
        quality = int(quality)
        if quality not in FINAL_QUALITIES:
            raise ValueError("Choose 720p or 1080p.")
        if not (job.get("source") or {}).get("url"):
            raise ValueError("Only a video made from a link can be fetched again in another quality (an uploaded file is already as sharp as it gets).")
        job["options"]["quality"] = quality
    q = int(job["options"]["quality"])
    todo = [c for c in job["clips"] if c.get("status") == "done" and (cids is None or c["id"] in cids)
            and (c.get("draft") or (quality is not None and _clip_height(job, c) < q * 0.9))]
    if not todo:
        raise ValueError("There is nothing to make in full quality." if quality is None else f"Those clips are already {q}p or sharper.")
    for c in todo:
        c["status"] = "queued"
    save(job)
    for c in todo:
        _q.put(("final", jid, c["id"]))
    applog.log("job.final", job=jid[:12], clips=len(todo), quality=int(job["options"]["quality"]))
    return todo


def finalize_clip(job, clip):
    """Fetch just this clip's stretch of the video at the chosen quality and find exactly where it starts, by matching its sound
    against the draft we already have. If it fails, the draft stays as it was and the clip says why."""
    d = Path(job["dir"])
    trace.use(d)
    clip["status"] = "rendering"
    save(job)
    q = int(job["options"]["quality"])
    try:
        draft_src = Path(clip["src"]) if clip.get("src") else Path(job["source_path"])
        off = float(clip.get("src_offset", 0.0))
        want = max(0.0, clip["start"] - PAD)
        end = min(job["duration"], clip["end"] + PAD) if job.get("duration") else clip["end"] + PAD
        piece = media.download_section(job["source"]["url"], d / "clips", f"{clip['id']}.hd", want, end, q)
        part = media.audio_window(piece, 0, min(120.0, end - want + 5))
        ref_start = max(0.0, want - off - 25.0)
        ref = media.audio_window(draft_src, ref_start, (end - want) + 70.0)
        found = media.find_offset(ref, part, want - off - ref_start)
        meta = media.probe(piece)
        start_abs = off + ref_start + found
        old = Path(clip["src"]) if clip.get("src") else None
        clip.update(src=str(piece), src_offset=round(start_abs, 2), src_end=round(start_abs + meta["duration"], 2),
                    w=meta["width"], h=meta["height"], draft=False, quality=meta["height"])
        clip["start"], clip["end"] = max(clip["start"], clip["src_offset"]), min(clip["end"], clip["src_end"])
        if old and old != piece:
            old.unlink(missing_ok=True)
        applog.log("job.final.piece", job=str(job["id"])[:12], clip=clip["id"], height=meta["height"], offset=round(start_abs - want, 2))
    except Exception as e:  # noqa: BLE001
        clip.update(status="done", error=f"Could not fetch the full-quality video for this clip: {safe.friendly(e, 250)}")
        applog.error("job.final.failed", e, job=str(job["id"])[:12], clip=clip["id"])
    save(job)


def _video_progress(job, p):
    """The page shows how much of the video has arrived (only when it moved by 2 points: every change is a save)."""
    pct = int(p * 100)
    if pct - job.get("video_pct", -5) >= 2:
        _set(job, video_pct=pct)


def _wait(job, clip, what):
    """What a clip that is not being cut yet is waiting for: "line" (a free worker), "video" (the download), "words" (our own check of what is said)."""
    clip["wait"] = what
    save(job)


def render_one(job, clip, words):
    d = Path(job["dir"])
    trace.use(d)
    clip["status"] = "rendering"
    save(job)
    try:
        off = clip.get("src_offset", 0.0)
        src = Path(clip["src"]) if clip.get("src") else Path(job["source_path"])
        if not clip.get("src"):
            clip["end"] = min(clip["end"], job["duration"])
        local = dict(clip, start=clip["start"] - off, end=clip["end"] - off, hook=roman.to_roman(clip.get("hook") or ""))
        cw, ch = clip.get("w") or job["width"], clip.get("h") or job["height"]       # a clip made in full quality can be bigger than the draft
        span = [round(clip["start"], 2), round(clip["end"], 2), "en2"]      # "en2": captions made always-English
        if clip.get("fixed_for") == span and clip.get("fixed_words") and not any(
                roman.needs_roman(w.get("w", "")) for w in clip["fixed_words"]):
            raw = clip["fixed_words"]          # already tidied for this exact span: no second AI call
        else:
            raw = [w for w in words if clip["start"] - 1 <= w["s"] <= clip["end"] + 1]
            try:
                usage.set_context(job.get("creator"), job.get("title") or "")
                raw = brain.english_captions(raw, job.get("lang") or "", job.get("title") or "",
                                             youtube_english=lambda: _english_part(job, clip))
                clip.update(fixed_words=raw, fixed_for=span)
            except Exception:  # noqa: BLE001 - captions still render with the words as heard
                pass
        # the last word on it: whatever was said, nothing is drawn in Hindi or Urdu script
        near = [dict(w, s=w["s"] - off, e=w["e"] - off) for w in roman.words(raw)]
        rev = render.revision(src, local, near, cw, ch)
        made = d / "clips" / f"{clip['id']}.mp4"
        if clip.get("rev") == rev and made.is_file() and (d / "clips" / f"{clip['id']}.jpg").is_file():
            clip.update(status="done", error=None)            # nothing that shapes this clip changed: the file is already right
            save(job)
            return
        _check(job)
        out = render.render_clip(src, d / "clips", clip["id"], local, near, cw, ch)
        clip.update(out, status="done", version=clip.get("version", 0) + 1, error=None, rev=rev)
        post = {k: clip[k] for k in ("title", "description", "hashtags", "hook", "start", "end", "score")}
        (d / "clips" / f"{clip['id']}.json").write_text(json.dumps(post, indent=1), encoding="utf-8")
        if clip["version"] == 1:
            clip.setdefault("made_at", time.time())
        if clip["version"] == 1 and not clip.get("draft"):          # a draft is not posted anywhere until it is made in full quality
            creators.log(job["creator"], f"Clip ready (score {clip['score']}): {clip['title'] or clip['hook']}")
            save(job)
            for fn in on_clip_ready:
                try:
                    fn(job, clip)
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
    except Exception as e:  # noqa: BLE001
        clip.update(status="error", error=safe.friendly(e, 400))
        creators.log(job["creator"], f"Clip failed: {safe.friendly(e, 200)}")
    save(job)


def _english_part(job, clip):
    """YouTube's English captions for just this clip, for a video in another language. Fetched once per video."""
    if (job.get("source") or {}).get("type") != "url":
        return None
    f = Path(job["dir"]) / "words_en.json"
    if f.is_file():
        en = json.loads(f.read_text(encoding="utf-8"))
    else:
        try:
            en = media.youtube_english_words(job["source"]["url"]) or []
        except Exception:  # noqa: BLE001 - YouTube often refuses its translations: the AI translates instead
            en = []
        f.write_text(json.dumps(en), encoding="utf-8")       # asked once per video, refused or not
    return [w for w in en if clip["start"] - 0.5 <= w["s"] <= clip["end"] + 0.5]


def plan_blocks(lo, hi, span, instant: bool):
    """How the video is taken in. Our own speech model writes a long video 10 minutes at a time, so the first clips can start
    while the rest is still being written. When the whole transcript is there at once (YouTube's captions) there is nothing to wait
    for: it is one block, and the AI reads it in overlapping 15-minute windows and the best moments of the WHOLE video are kept,
    instead of the best one or two of every 10 minutes."""
    step = max(1, BLOCK * 16000 if span > PROGRESSIVE_FROM and not instant else hi - lo)      # never 0: range() refuses a step of 0
    return [(x, min(hi, x + step)) for x in range(lo, hi, step)] or [(lo, hi)]


# Whole video or pieces is decided by whole_is_faster() (below), from the measured speeds; there is no fixed length any more.
PAD = 8                # seconds kept either side of a fetched piece, so clips can be re-trimmed


CAPTION_PARKS = (45, 120)       # seconds the video waits, twice, when YouTube keeps refusing its captions (a rush often passes); then it stops and offers "Add subtitles"


def youtube_words_patiently(job, url, covers, prefer):
    """media.youtube_words, and when YouTube is refusing the captions (not when there are none) wait and ask again: the page shows the
    countdown, Stop works at any moment. After the last try the error goes through as before (the video offers "Add subtitles and try again")."""
    for n in range(len(CAPTION_PARKS) + 1):
        try:
            return media.youtube_words(url, covers, prefer=prefer)
        except media.CaptionsUnavailable as e:
            if not e.blocked or n >= len(CAPTION_PARKS):
                raise
            left = float(CAPTION_PARKS[n])
            applog.log("job.captions_wait", job=str(job.get("id", ""))[:12], seconds=round(left), attempt=n + 1)
            while left > 0:
                _set(job, stage=f"YouTube is limiting captions. Trying again in {int(math.ceil(left))} s")
                step = min(left, 5.0)
                ctx.sleep(step)
                left -= step
            _set(job, stage="Asking YouTube for the captions again")


PIECE_PARALLEL = 4         # pieces fetched at once: each runs at about its own length in time, so several together cost little more than one
PIECE_SECONDS = 90         # one piece takes about this long (measured 45-94 s for 64-91 s of video, 480p and 1080p, owner's log 2026-12-05)
WHOLE_MAX_SECONDS = 6 * 3600     # a whole video is never fetched past this (disk space)
MB_PER_VIDEO_SECOND = {480: 0.045, 720: 0.11, 1080: 0.22}     # 480 and 1080 measured (254 MB for 89 min; 14-20 MB for 64-87 s); 720 in between: UNVERIFIED


def whole_is_faster(span: float, clips: int, height: int, speed: float) -> bool:
    """Whole video or just the pieces? A whole download reaches the line's speed; a piece only about its own length in time, but a few can
    run together. So: time to get everything vs the time for the pieces in rounds of PIECE_PARALLEL."""
    if span <= 0 or span > WHOLE_MAX_SECONDS:
        return False
    per_s = MB_PER_VIDEO_SECOND[min(MB_PER_VIDEO_SECOND, key=lambda k: abs(k - int(height or 720)))]
    whole = span * per_s / max(0.3, speed)
    pieces = -(-max(1, int(clips)) // PIECE_PARALLEL) * PIECE_SECONDS
    return whole <= pieces


def _fetch_piece(job, clip, full_audio):
    """Long videos: download just this clip's stretch and pin down exactly where it starts."""
    d = Path(job["dir"])
    o = job["options"]
    try:
        want = max(0.0, clip["start"] - PAD)
        piece = media.download_section(job["source"]["url"], d / "clips", f"{clip['id']}.src", want,
                                       min(job["duration"], clip["end"] + PAD), _height(job))
        wav = d / "clips" / f"{clip['id']}.wav"
        media.extract_audio(piece, wav)
        part = media.load_audio(wav)
        wav.unlink(missing_ok=True)
        meta = media.probe(piece)
        off = media.find_offset(full_audio, part, want)
        clip.update(src=str(piece), src_offset=round(off, 2), src_end=round(off + meta["duration"], 2))
        clip["start"], clip["end"] = max(clip["start"], clip["src_offset"]), min(clip["end"], clip["src_end"])
        job.setdefault("width", meta["width"])
        job.setdefault("height", meta["height"])
    except Exception as e:  # noqa: BLE001
        clip.update(status="error", error=f"Could not fetch this part of the video: {safe.friendly(e, 250)}")


BLOCK = 10 * 60         # long videos are transcribed and clipped one block at a time
PROGRESSIVE_FROM = 20 * 60


def _covers(words: list, start: float, end: float) -> bool:
    """Is a borrowed transcript good enough to find clips with? It has to reach the end of the part being clipped
    and have a normal amount of talking in it; otherwise our own model writes the transcript."""
    inside = [w for w in words if start <= w["s"] <= end]
    minutes = max(0.5, (end - start) / 60)
    return len(inside) >= 25 * minutes and inside[-1]["s"] >= start + 0.85 * (end - start)


OUTSIDE = "The part of the video you chose starts after the video ends. Choose a part inside the video under Options."


def _run_job(job):
    import math
    from concurrent.futures import ThreadPoolExecutor
    d = Path(job["dir"])
    o = job["options"]
    src = job["source"]
    t0 = time.time()
    notes = []
    usage.set_context(job["creator"], job["title"] or src.get("name"))
    trace.use(d)
    if "draft" not in job:      # decided once, so a restart carries on the same way
        job["draft"] = bool(o.get("draft")) and src["type"] == "url" and int(o["quality"]) > DRAFT_HEIGHT
    resuming = bool(job.pop("resume", False)) and (d / "words.json").is_file()
    if resuming:   # after a restart: keep the transcript parts, clips and AI answers already made, and carry on
        _set(job, status="running", stage="Picking up where it stopped", error=None)
    else:
        _set(job, status="running", stage="Getting the audio", progress=0.03, error=None, clips=[], ai={}, done_blocks=0)
    fetch = ThreadPoolExecutor(1)
    fetchers, fetched = ThreadPoolExecutor(PIECE_PARALLEL), {}      # pieces of the video, several at once, started as soon as a clip is found
    video = None
    if src["type"] == "url":
        meta = media.info(src["url"])
        if meta["kind"] != "video":
            raise RuntimeError("That link is a channel or playlist, not a single video. Paste the link of one video.")
        if ((o["range_end"] or meta["duration"]) - (o["range_start"] or 0)) > config.MAX_VIDEO_HOURS * 3600:
            raise RuntimeError(f"That is longer than {config.MAX_VIDEO_HOURS:g} hours. Choose a shorter part of it under Options.")
        if meta["is_live"]:
            raise RuntimeError("This link is a live stream, so it would never finish downloading. Open the creator, "
                               "put this link under Setup, and press Start recording instead.")
        if meta["duration"] and (o["range_start"] or 0) >= meta["duration"]:       # said before anything is downloaded
            raise RuntimeError(OUTSIDE)
        _set(job, title=meta["title"], uploader=meta["uploader"], duration=meta["duration"])
        if not job.get("thumb") and media.save_thumb(d, url=src["url"]):
            _set(job, thumb=True)
        usage.set_context(job["creator"], meta["title"])
        span = (o["range_end"] or meta["duration"]) - (o["range_start"] or 0)
        pieces = meta["duration"] <= 0 or not whole_is_faster(span, int(o.get("max_clips") or 6), _height(job), media.whole_speed())
        applog.log("job.fetch_plan", job=str(job.get("id", ""))[:12], span_s=round(span), clips=int(o.get("max_clips") or 6), height=_height(job),
                   whole_mbps=media.whole_speed(), plan="pieces" if pieces else "whole")
        if not pieces:  # shorter video: fetch all of it in the background while the audio is worked on
            video = fetch.submit(ctx.bind(media.download), src["url"], d, _height(job), lambda p: _video_progress(job, p))
        audio_file = media.download_audio(src["url"], d, lambda p: _set(job, progress=0.03 + 0.1 * p))
    else:
        pieces, audio_file = False, Path(src["path"])
        info = media.probe(audio_file)
        if info["duration"] > config.MAX_VIDEO_HOURS * 3600:
            raise RuntimeError(f"That video is longer than {config.MAX_VIDEO_HOURS:g} hours, which is the limit.")
        _set(job, source_path=str(audio_file), width=info["width"], height=info["height"], duration=info["duration"])
        if not job.get("thumb") and media.save_thumb(d, video=audio_file):
            _set(job, thumb=True)
    wav = d / "audio.wav"
    media.extract_audio(audio_file, wav)
    audio = media.load_audio(wav)
    wav.unlink(missing_ok=True)
    if src["type"] == "url":
        audio_file.unlink(missing_ok=True)
    if not job["duration"]:
        job["duration"] = len(audio) / 16000
    lo = int((o["range_start"] or 0) * 16000)
    hi = min(len(audio), int(o["range_end"] * 16000)) if o["range_end"] else len(audio)
    span = (hi - lo) / 16000
    if lo >= len(audio):                      # the chosen part starts at or after the end of the video: nothing to read
        raise RuntimeError(OUTSIDE)
    db = media.loudness_per_second(audio[lo:hi])

    vlock, vstate = threading.Lock(), {}

    def whole_video():
        """Wait for the background download once; retry it, or give up and use pieces."""
        with vlock:
            if "path" not in vstate:
                path = None
                try:
                    path = video.result()
                except Exception as e:  # noqa: BLE001 - sites sometimes refuse a download
                    notes.append(f"Video download refused once ({str(e)[-80:]}), retrying")
                    try:
                        path = media.download(src["url"], d, _height(job), lambda p: _video_progress(job, p))
                    except Exception as e2:  # noqa: BLE001
                        notes.append(f"Whole-video download failed ({str(e2)[-80:]}), fetching clip parts instead")
                if path:
                    info = media.probe(path)
                    job.update(source_path=str(path), width=info["width"], height=info["height"])
                vstate["path"] = path
                job.pop("video_pct", None)
            return vstate["path"]

    def start_fetch(clip):
        """Pieces mode: this clip's stretch starts downloading now, in its own slot, whatever the cutting is busy with."""
        if clip["id"] not in fetched:
            def one():
                _wait(job, clip, "video")
                _fetch_piece(job, clip, audio)
                if clip.get("status") == "queued":
                    _wait(job, clip, "line")
            fetched[clip["id"]] = fetchers.submit(ctx.bind(one))
        return fetched[clip["id"]]

    exact = {}      # clip id -> (from, to, words): our own model's words for just that clip

    def make(clip, words_now):
        tm, parts = applog.Timer(), {}
        if src["type"] == "url":
            _wait(job, clip, "video")
        if src["type"] == "url" and pieces:
            start_fetch(clip).result()                   # already running (or done) since the clip was found
        elif src["type"] == "url" and not whole_video():
            _fetch_piece(job, clip, audio)
        parts["wait_for_video_ms"] = tm.ms()
        if clip["status"] != "error" and yt and yt[2] != "uploaded" and yt[1].lower().startswith("en"):
            # The clip was found with YouTube's transcript. What is shown on screen comes from our own model,
            # run on just this clip: full punctuation, nothing blanked out, timings to the word.
            a0, b0 = max(lo, int((clip["start"] - 1.5) * 16000)), min(hi, int((clip["end"] + 1.5) * 16000))
            _wait(job, clip, "words")
            try:
                tw = [dict(w, s=round(w["s"] + a0 / 16000, 2), e=round(w["e"] + a0 / 16000, 2)) for w in transcribe.transcribe(audio[a0:b0])]
            except Exception:  # noqa: BLE001 - the clip is still made, with YouTube's words
                tw = []
            if len(tw) >= 3:
                exact[clip["id"]] = (a0 / 16000, b0 / 16000, tw)
                words_now = tw
            parts["own_words_ms"] = tm.ms() - parts["wait_for_video_ms"]
        before = tm.ms()
        if clip["status"] != "error":
            render_one(job, clip, words_now)
        clip.pop("wait", None)
        applog.log("clip.made", job=str(job.get("id", ""))[:12], clip=clip.get("id"), status=clip.get("status"), seconds=round(clip["end"] - clip["start"]),
                   render_ms=tm.ms() - before, total_ms=tm.ms(), **parts)

    cpus = os.cpu_count() or 4
    renders = ThreadPoolExecutor(max(2, min(6, cpus // 4)))  # more clips made at once on a bigger machine (8 cores: 2)
    futures = []
    blocks = plan_blocks(lo, hi, span, instant=False)
    words, tokens, model = [], 0, None
    done_blocks = 0
    yt = None
    up = subs.load(job["user"], o.get("subs")) if o.get("subs") else None
    if o.get("subs") and not up:
        raise RuntimeError("The subtitle file you added is no longer here (they are kept for two weeks). Add it again.")
    if up:                                         # the person's own subtitles: used instead of YouTube's and instead of our speech model
        reach, need = up["words"][-1]["e"], hi / 16000 * 0.5
        if reach < need:
            raise RuntimeError(f"The subtitles end at minute {round(reach / 60)} but this video is {round(hi / 16000 / 60)} minutes long. "
                               "Check that the file belongs to this video.")
        yt = (up["words"], up["language"], "uploaded")
    if up or (src["type"] == "url" and config.YT_TRANSCRIPT and media.is_youtube(src["url"])):
        if not up:
            try:
                yt = youtube_words_patiently(job, src["url"], lambda w: _covers(w, lo / 16000, hi / 16000), media.caption_choice(o.get("captions")))
            except media.CaptionsUnavailable:
                raise                                  # a language our own speech model cannot read: say so, do not make clips from nonsense
            except Exception:  # noqa: BLE001 - no transcript to borrow: ours is written as usual
                yt = None
        if yt:
            blocks = plan_blocks(lo, hi, span, instant=True)     # the whole transcript is here: the AI reads all of it, 15 minutes at a time
        job["transcript_from"] = ("uploaded" if up else f"youtube-{yt[2]}") if yt else "own"
        applog.log("job.transcript", job=str(job.get("id", ""))[:12], source=job["transcript_from"], language=yt[1] if yt else "", chose=o.get("captions", "en"), words=len(yt[0]) if yt else 0)
        job["lang"] = yt[1] if yt else ""          # the language spoken, when YouTube says (decides the captions)
    if resuming:
        try:
            words = json.loads((d / "words.json").read_text(encoding="utf-8"))
        except ValueError:
            words = []
        done_blocks = min(int(job.get("done_blocks", 0)), len(blocks)) if words else 0
        tokens, model = int((job.get("ai") or {}).get("tokens", 0)), (job.get("ai") or {}).get("model")
        if done_blocks < len(blocks):     # words past the last finished part are transcribed again
            cut = blocks[done_blocks][0] / 16000
            words = [w for w in words if w["s"] < cut]
        for c in job["clips"]:            # clips found before the restart that were not finished yet
            if c.get("status") not in ("done", "error"):
                c.update(status="queued", wait="line")
                if src["type"] == "url" and pieces:
                    start_fetch(c)
                futures.append(renders.submit(ctx.bind(make), c, list(words)))
        save(job)
    # The transcript of the next part is written while the AI is still reading this one (the AI is a wait on the
    # network, the transcript is work on this machine), so neither waits for the other.
    ahead = ThreadPoolExecutor(2, thread_name_prefix="ahead")
    heard, now_on = {}, [done_blocks]

    def hear(i):
        if i < len(blocks) and i >= done_blocks and i not in heard:
            a_, b_ = blocks[i]
            last = [0.0]

            def tp(p, i=i, a_=a_, b_=b_):
                if now_on[0] == i and p - last[0] > 0.05:      # only the part being shown moves the bar
                    last[0] = p
                    _set(job, progress=max(job["progress"], 0.14 + 0.78 * ((a_ - lo) + p * (b_ - a_)) / max(1, hi - lo)))
            heard[i] = ahead.submit(ctx.bind(transcribe.transcribe), audio[a_:b_], tp)

    for bi, (a, b) in enumerate(blocks):
        if bi < done_blocks:
            continue                      # transcribed and checked by the AI before the restart
        _check(job)
        shift = a / 16000
        where = f" (minute {round((a - lo) / 16000 / 60)} of {round(span / 60)})" if len(blocks) > 1 else ""
        if yt:
            _set(job, stage="Reading the transcript" + where)
            bw = [dict(w, s=round(w["s"] - shift, 2), e=round(w["e"] - shift, 2)) for w in yt[0] if a / 16000 <= w["s"] < b / 16000]
        else:
            _set(job, stage="Writing the transcript" + where)
            now_on[0] = bi
            hear(bi)
            hear(bi + 1)
            bw = heard.pop(bi).result()
        _set(job, progress=max(job["progress"], 0.14 + 0.78 * (b - lo) / max(1, hi - lo)))
        prior = [w for w in words if shift - BLOCK_LEAD <= w["s"] < shift] if bi > 0 else []
        words += [dict(w, s=round(w["s"] + shift, 2), e=round(w["e"] + shift, 2)) for w in bw]
        (d / "words.json").write_text(json.dumps(words), encoding="utf-8")
        trace.transcript(words, {"video": job.get("title"), "link": src.get("url") or src.get("name"), "length_seconds": round(job.get("duration") or 0),
                                 "words_from": {"youtube-manual": "captions uploaded by the video's owner (YouTube)", "youtube-auto": "YouTube's automatic captions", "uploaded": "subtitles added by the person"}.get(job.get("transcript_from"), "ViralCut's speech model"), "language": job.get("lang") or "",
                                 "heard_up_to_seconds": round((b) / 16000)})
        _set(job, stage="Finding the best moments" + where, word_count=len(words))
        left = int(o["max_clips"]) - len(job["clips"])
        if left <= 0 or len(bw) < 8:
            job["done_blocks"] = bi + 1
            save(job)
            continue
        quota = max(1, math.ceil(left / (len(blocks) - bi)))
        s0 = int((a - lo) / 16000)
        read, base = with_lead(prior, bw, shift, min(BLOCK_LEAD, s0))
        back = int(shift - base)
        found, ai = brain.find_clips(read, db[max(0, s0 - back): s0 + int((b - a) / 16000) + 1], (b - a) / 16000 + back, job["title"],
                                     job["uploader"], quota, int(o["min_len"]), int(o["max_len"]), notes.append, mode=o.get("mode", "stream"))
        tokens += ai.get("tokens", 0)
        model = ai.get("model") or model
        trace.picks(ai.get("picks"), base, f"part {bi + 1} of {len(blocks)}")
        if ai.get("note"):
            notes.append(ai["note"])
        for c in found:
            c.update(start=round(c["start"] + base, 2), end=round(c["end"] + base, 2))
            if brain._overlaps(c["start"], c["end"], job["clips"]):
                continue                  # the lead-in found a moment the part before already has
            c.update(id=f"clip{len(job['clips']) + 1:02d}", style=o["style"], layout=o["layout"], status="queued", wait="line", version=0, draft=bool(job.get("draft")))
            job["clips"].append(c)
            if src["type"] == "url" and pieces:
                start_fetch(c)
            futures.append(renders.submit(ctx.bind(make), c, list(words)))
        job["ai"] = {"model": model, "tokens": tokens, "note": "", "log": notes[-5:]}
        job["done_blocks"] = bi + 1       # a restart from here on carries on with the next part
        save(job)
    if futures:
        _set(job, stage="Finishing the clips", progress=max(job["progress"], 0.92))
    for f in futures:
        f.result()
    if exact:           # keep our own words for the clips in the saved transcript, so editing a clip later uses them
        for a_s, b_s, tw in exact.values():
            words = [w for w in words if not a_s <= w["s"] < b_s] + tw
        words.sort(key=lambda w: w["s"])
        (d / "words.json").write_text(json.dumps(words), encoding="utf-8")
    renders.shutdown()
    ahead.shutdown(wait=False)
    fetch.shutdown(wait=False)
    fetchers.shutdown(wait=False)
    del audio
    clips = job["clips"]
    job["ai"] = {"model": model, "tokens": tokens, "log": notes[-5:],
                 "note": "The AI was unavailable, so clips were picked by loudness only." if clips and not model else ""}
    stage = "Done" if clips else "Done, but nothing clip-worthy was found"
    _set(job, status="done", stage=stage, progress=1.0, took=round(time.time() - t0))
    try:
        from . import notices
        name = job.get("title") or job["source"].get("name") or "your video"
        notices.add(job.get("user"), "clips", f"{len(clips)} clip{'s' if len(clips) != 1 else ''} ready" if clips else "Nothing clip-worthy found",
                    name, f"/app/creators/{job['creator']}" if job.get("creator") else "/app/videos")
    except Exception:  # noqa: BLE001
        pass
    creators.log(job["creator"], f"Video finished with {len(clips)} clips in {round(time.time() - t0)}s: {job['title']}")
    applog.log("job.finished", job=str(job.get("id", ""))[:12], clips=len(clips), seconds=round(time.time() - t0), title=job.get("title"))


def _worker(quick_only=False):
    while True:
        kind, a, cid = _q.get(quick_only)
        if kind == "fn":
            try:
                a()
            except (Exception, ctx.Stopped):  # noqa: BLE001
                traceback.print_exc()
            continue
        job = _jobs.get(a)
        if not job:
            if kind == "job":
                _q.done()
            continue
        if kind == "job" and job.get("cancel"):           # stopped while waiting in line
            job.pop("cancel", None)
            _q.done()
            continue
        token = ctx._uid.set(job["user"])  # everything this job does runs as its owner
        sc = scope_for(job["id"])
        stoken = ctx._scope.set(sc)        # ...and for its Stop button (cancel() reaches it through _scopes)
        try:
            if kind == "job":
                _run_job(job)
            else:
                words = json.loads((Path(job["dir"]) / "words.json").read_text(encoding="utf-8"))
                clip = next(c for c in job["clips"] if c["id"] == cid)
                if kind == "final":
                    finalize_clip(job, clip)
                if kind == "final" and (clip.get("draft") or clip.get("error")):
                    pass                                     # the full-quality fetch failed: the clip stays as it was, with the reason on it
                elif clip.get("status") != "error":
                    render_one(job, clip, words)
                    if kind == "final" and clip.get("status") == "done" and not clip.get("draft"):
                        for fn in on_clip_ready:         # now it is the real clip: let posting and the like see it
                            try:
                                fn(job, clip)
                            except Exception:  # noqa: BLE001
                                traceback.print_exc()
        except (Exception, ctx.Stopped) as e:  # noqa: BLE001
            stopped = isinstance(e, Cancelled)
            if kind == "job":
                sc.stop(job.get("cancel_reason"))                 # whatever the video still has running (a whole-video download, a cut) ends with it
            if stopped and _closing:                               # the server is closing: the video is picked up again on the next start
                continue
            if not stopped:
                (Path(job["dir"]) / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
                applog.error("job.failed", e, job=str(job.get("id", ""))[:12], title=job.get("title"))
            else:
                applog.log("job.stopped", job=str(job.get("id", ""))[:12], reason=str(e))
            if kind == "job":
                for c in job["clips"]:
                    if c.get("status") in ("queued", "rendering"):
                        c.update(status="error", error="The video stopped before this clip was made.")
                job.pop("cancel", None)
                job.pop("cancel_at", None)
                _set(job, status="error", error=str(e) if stopped else safe.friendly(e), stage="Stopped",
                     needs_subtitles=isinstance(e, media.CaptionsUnavailable))
                creators.log(job["creator"], f"Video failed: {safe.friendly(e)[:200]}")
        finally:
            ctx._scope.reset(stoken)
            ctx._uid.reset(token)
            if kind == "job":
                _q.done()


def _pick_up_after_restart():
    """Videos and single clips that were being made when the server stopped: queued again, oldest first."""
    waiting = sorted((j for j in all_jobs() if j.get("status") == "queued" and j.get("resume")), key=lambda j: j["created"])
    for j in waiting:
        _q.put(("job", j["id"], None), user=j["user"])
    for j in all_jobs():
        for cid in j.pop("remake", []):
            _q.put(("clip", j["id"], cid))
        if j.get("status") == "done":
            save(j)


def start():
    load.start()
    load_all()
    _pick_up_after_restart()
    for _ in range(max(1, config.JOB_WORKERS)):
        threading.Thread(target=_worker, daemon=True).start()
    threading.Thread(target=_worker, args=(True,), daemon=True).start()   # re-making a single clip never waits behind whole videos
    threading.Thread(target=_live_worker, daemon=True).start()
    threading.Thread(target=_supervisor, daemon=True).start()
    for j in all_jobs():
        render.clean_leftovers(Path(j["dir"]) / "clips")
