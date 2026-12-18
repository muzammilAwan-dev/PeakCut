"""The Stop button really stops: programs are killed, downloads and waits end, the page is told at once, a worker that does not
notice is bypassed, closing the app does not hang. No network (a slow local file stands in for YouTube)."""
import http.server, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
DATA = Path(tempfile.mkdtemp(prefix="pc-stop-"))
os.environ["PEAKCUT_DATA"] = str(DATA)
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0", NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:240]}")); ok or fails.append(n)

from studio import ctx, jobs, media, proc

def in_thread(fn, scope):
    out = {}
    def go():
        with ctx.in_scope(scope):
            t0 = time.time()
            try: out["value"] = fn()
            except ctx.Stopped as e: out["stopped"] = str(e)
            except BaseException as e: out["error"] = repr(e)
            out["took"] = time.time() - t0
    th = threading.Thread(target=go); th.start()
    return th, out

# 1. the basics
check("Stopped is not an Exception: the many 'except Exception' fallbacks cannot swallow a Stop", (issubclass(ctx.Stopped, Exception), issubclass(ctx.Stopped, BaseException)), (False, True))
check("jobs.Cancelled is the same thing", jobs.Cancelled is ctx.Stopped, True)
check("with no stop scope nothing changes: sleep sleeps, check passes", (ctx.stopped(), ctx.check(), ctx.sleep(0.01)), (False, None, None))
sc = ctx.Scope()
got = {}
def other_thread():
    got["seen"] = ctx.scope() is sc
with ctx.in_scope(sc):
    bound = ctx.bind(other_thread)
threading.Thread(target=bound).start(); time.sleep(0.2)
check("the scope follows work handed to another thread through ctx.bind", got, {"seen": True})
check("...and is gone again outside", ctx.scope(), None)

# 2. a running program is killed
r = proc.run([sys.executable, "-c", "print('hello')"])
check("proc.run is a normal run when nothing is stopped", (r.returncode, r.stdout.strip()), (0, "hello"))
r = proc.run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(bytes([1,2,3]))"], text=False)
check("bytes come back as bytes", r.stdout, b"\x01\x02\x03")
try: proc.run([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.5); r = "went on"
except subprocess.TimeoutExpired: r = "timed out"
check("a program that runs too long is killed at the time limit", r, "timed out")
sc = ctx.Scope()
th, out = in_thread(lambda: proc.run([sys.executable, "-c", "import time; time.sleep(60)"]), sc)
time.sleep(0.8); t0 = time.time(); sc.stop(); th.join(10)
check("Stop kills a running program and the caller gets Stopped within about a second", ("stopped" in out, time.time() - t0 < 3), (True, True))
check("it did not wait for the program to end by itself", out["took"] < 5, True)
sc = ctx.Scope(); sc.stop()
th, out = in_thread(lambda: proc.run([sys.executable, "-c", "print(1)"]), sc); th.join(5)
check("a program is not even started for a video that is already stopped", "stopped" in out, True)

# 3. a download ends: a slow local file, 5 MB a second, 400 MB long
class Slow(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "video/mp4"); self.send_header("Content-Length", str(400 * 2 ** 20)); self.end_headers()
        try:
            for _ in range(400):
                self.wfile.write(b"\0" * 2 ** 20); time.sleep(0.2)
        except OSError:
            pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow); threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_address[1]}/big.mp4"
d = DATA / "dl"; d.mkdir()
sc = ctx.Scope()
seen = []
th, out = in_thread(lambda: media.download(url, d, 720, lambda p: seen.append(p)), sc)
time.sleep(2.5); started = bool(list(d.glob("source.*"))); t0 = time.time(); sc.stop(); th.join(15)
check("the download was really running", started, True)
check("Stop ends the download within a few seconds (it would take a minute and a half)", ("stopped" in out, time.time() - t0 < 6), (True, True))
check("the caller gets Stopped, not a download error", ("stopped" in out, "error" in out), (True, False))
sc = ctx.Scope()
th, out = in_thread(lambda: media.download_audio(url, d), sc)
time.sleep(2.0); sc.stop(); th.join(15)
check("the audio download stops the same way", "stopped" in out, True)
srv.shutdown()

# 3b. writing the transcript ends (the log of 2026-12-06: Stop was pressed during this and nothing happened)
import numpy as np
from studio import transcribe
calls = []
def slow_pieces(pieces, rec=None): calls.append(1); time.sleep(0.3); return [([], [])] * len(pieces)
transcribe.decode_pieces, transcribe._words, transcribe._remote_ok = slow_pieces, (lambda tok, ts, a, b: []), (lambda: False)
transcribe._take_now, transcribe._take = (lambda: object()), (lambda: object())
transcribe.COPIES = 2
audio = (np.random.default_rng(1).standard_normal(16000 * 600) * 3000).astype(np.int16)
sc = ctx.Scope()
th, out = in_thread(lambda: transcribe.transcribe(audio), sc)
time.sleep(1.0); n0 = len(calls); t0 = time.time(); sc.stop(); th.join(15)
check("Stop ends the speech-to-text of a long video within a moment", ("stopped" in out, time.time() - t0 < 3), (True, True))
time.sleep(0.5)
check("...and the pieces left over are not decoded", len(calls) - n0 <= 4, True)

# 4. the video's own state
jid = "20261209-120000-bbbbbbbbbb"
dd = DATA / "j1"; dd.mkdir()
job = {"id": jid, "user": "u1", "dir": str(dd), "status": "running", "stage": "Writing the transcript", "progress": 0.3, "clips": [{"id": "c1", "status": "rendering"}, {"id": "c2", "status": "queued"}, {"id": "c3", "status": "done"}], "source": {"type": "url"}, "created": time.time()}
jobs._jobs[jid] = job
sc = jobs.scope_for(jid)
check("the video has one Stop button for all its work", jobs.scope_for(jid) is sc, True)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]); sc.add(child)
jobs.FORCE_AFTER = 0.5
check("Stop on a running video answers yes", jobs.cancel(jid, "u1"), True)
check("the page is told 'Stopping...' at once (not after the worker notices)", (job["stage"], job["cancel"], bool(job.get("cancel_at"))), ("Stopping...", True, True))
check("the page gets the flag so it can show 'Stop now'", jobs.public(job)["cancel"], True)
time.sleep(0.3)
check("the running program was killed", child.poll() is not None, True)
check("its scope is stopped, so every wait and download of the video ends", sc.event.is_set(), True)
check("a worker that never reacts is bypassed: after a few seconds the video shows Stopped", (time.sleep(0.9), job["status"], job["stage"], job["error"])[1:], ("error", "Stopped", "Stopped by you."))
check("clips not made yet show why; the finished one is kept", [c["status"] for c in job["clips"]], ["error", "error", "done"])
check("a stopped video cannot be stopped again", jobs.cancel(jid, "u1"), False)
check("someone else cannot stop it", (jobs.cancel(jid, "someone-else")), False)

# pressed twice: no waiting
jid2 = "20261209-120001-cccccccccc"; dd2 = DATA / "j2"; dd2.mkdir()
job2 = dict(job, id=jid2, dir=str(dd2), status="running", stage="Finding the best moments", clips=[], cancel=None)
job2.pop("cancel"); job2.pop("cancel_at", None); job2.pop("cancel_reason", None)
jobs._jobs[jid2] = job2
jobs.FORCE_AFTER = 60
jobs.cancel(jid2, "u1")
check("first press: still stopping", (job2["status"], job2["stage"]), ("running", "Stopping..."))
jobs.cancel(jid2, "u1")
check("second press ('Stop now'): stopped immediately", (job2["status"], job2["stage"]), ("error", "Stopped"))

# a waiting video never starts
jid3 = "20261209-120002-dddddddddd"; dd3 = DATA / "j3"; dd3.mkdir()
job3 = dict(job, id=jid3, dir=str(dd3), status="queued", stage="Waiting in line", clips=[])
for k in ("cancel", "cancel_at", "cancel_reason"): job3.pop(k, None)
jobs._jobs[jid3] = job3
check("a video waiting in line is stopped on the spot", (jobs.cancel(jid3, "u1"), job3["status"], job3["stage"]), (True, "error", "Stopped"))

# closing the app
jid4 = "20261209-120003-eeeeeeeeee"; dd4 = DATA / "j4"; dd4.mkdir()
job4 = dict(job, id=jid4, dir=str(dd4), status="running", clips=[])
for k in ("cancel", "cancel_at", "cancel_reason", "error"): job4.pop(k, None)
jobs._jobs[jid4] = job4
sc4 = jobs.scope_for(jid4); child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]); sc4.add(child)
jobs.stop_all(); time.sleep(0.3)
check("closing the app ends running programs and waits at once", (child.poll() is not None, sc4.event.is_set(), sc4.reason), (True, True, "The app was closed."))
check("closing does not mark the video as failed (it is picked up again next start)", (job4["status"], job4.get("error")), ("running", None))
jobs._closing = False

# 5. the page and the shutdown hook
page = Path("web/index.html").read_text(encoding="utf-8")
check("the page shows 'Stop now' while a video is stopping and says what stops", ('data-act="stopnow"' in page, "stopped too" in page, "finished first" in page), (True, True, False))
srv_src = Path("studio/server.py").read_text(encoding="utf-8")
check("the server stops everything when it closes", '@app.on_event("shutdown")' in srv_src and "jobs.stop_all()" in srv_src, True)
for name in ("media.py", "render.py", "reframe.py"):
    check(f"{name}: ffmpeg runs through proc.run, so Stop can kill it", "subprocess.run(" not in Path("studio", name).read_text(encoding="utf-8"), True)
print("ALL PASSED" if not fails else f"{len(fails)} failed: {fails}")
sys.exit(1 if fails else 0)
