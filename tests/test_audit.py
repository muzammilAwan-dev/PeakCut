"""Bugs found by the rev31 audit, each reproduced first and kept here so it cannot come back. No network."""
import os, sys, tempfile
from pathlib import Path
DATA = Path(tempfile.mkdtemp(prefix="pc-audit-"))
os.environ["PEAKCUT_DATA"] = str(DATA)
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0")
sys.path.insert(0, ".")
fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:240]}")); ok or fails.append(n)


from fastapi.testclient import TestClient
from studio import server, db, media, jobs, creators
db.init()
media.check_youtube = lambda u: None
H = {"Origin": "http://127.0.0.1:8765", "Content-Type": "application/json"}
c = TestClient(server.app, base_url="http://127.0.0.1:8765", follow_redirects=False, raise_server_exceptions=False)
URL = "https://www.youtube.com/watch?v=abcdefghijk"

# ---- a number setting that is not a finite number is a 400 with a plain message, never a 500
for lit in ("1e999", '"inf"', '"nan"', '"abc"', "-1e999"):
    r = c.post("/api/jobs", content='{"url":"%s","options":{"max_clips":%s}}' % (URL, lit), headers=H)
    check(f"new video with max_clips {lit} answers 400", r.status_code, 400)
    check(f"  ...and the message is plain ({lit})", "Traceback" not in r.text and "convert" not in r.text and "must be a number" in r.text, True)
for lit in ("1e999", '"nan"'):
    r = c.post("/api/creators", content='{"name":"A","channel":"https://www.youtube.com/@a","max_clips":%s}' % lit, headers=H)
    check(f"new creator with max_clips {lit} answers 400 or 422, never 500", r.status_code in (400, 422), True)
for fn, arg in ((jobs.clean_options, {"quality": float("inf")}), (creators._clean, {"min_len": float("inf")})):
    try:
        fn(arg); got = "no error"
    except ValueError:
        got = "ValueError"
    except Exception as e:  # noqa: BLE001
        got = type(e).__name__
    check(f"{fn.__module__}.{fn.__name__} turns infinity into ValueError", got, "ValueError")
check("normal numbers still work (and are clamped)", (jobs.clean_options({"max_clips": "7.9", "quality": 9999})["max_clips"], jobs.clean_options({"quality": 9999})["quality"]), (7, 1080))

from studio import accounts, auth, ctx
_u = auth.local_user(); _uid = _u.id if hasattr(_u, "id") else _u["id"]
for bad in (float("inf"), "nan"):
    try:
        with ctx.as_user(_uid):
            accounts.save_settings({"digest_hour": bad}); got = "no error"
    except ValueError:
        got = "ValueError"
    except Exception as e:  # noqa: BLE001
        got = type(e).__name__
    check(f"digest hour {bad} is a ValueError (the route turns that into 400)", got, "ValueError")


# ---- a chosen part that starts after the video ends: a plain message, not "range() arg 3 must not be zero" or an empty run
import subprocess, shutil
work = Path(tempfile.mkdtemp(prefix="pc-audit-v-")); vid = work / "in.mp4"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=10:duration=6", "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(vid)], check=True)
from studio import transcribe, ctx as _ctx, auth as _auth
transcribe.transcribe = lambda a, progress=None: []
_dur = None
for start in (7.0, 600.0):
    with _ctx.as_user(_uid):
        job = jobs.create({"type": "file", "path": str(vid), "name": "in.mp4"}, {"range_start": start, "range_end": start + 60}, enqueue=False)
        try:
            jobs._run_job(job); msg = "ran"
        except Exception as e:  # noqa: BLE001
            msg = str(e)
    check(f"a part starting at {start:g} s of a 6 s video is refused with a plain message", msg, jobs.OUTSIDE)
check("plan_blocks gives one block (and does not raise) for an empty window", (jobs.plan_blocks(5, 5, 0, True), jobs.plan_blocks(5, 5, 0, False)), ([(5, 5)], [(5, 5)]))

# ---- the extension's "remove from waiting list" with something that is not a list of ids: nothing removed, never a 500
for body in ('{"ids":5}', '{"ids":null}', '{"ids":"abc"}', '{"ids":{"a":1}}', '{"ids":[1,null,"x"]}'):
    r = c.post("/api/ext/inbox/clear", content=body, headers=H)
    check(f"inbox/clear with {body} answers 200", r.status_code, 200)

print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
