"""When YouTube refuses a subtitle file (HTTP 429), the same track is asked for through other ways before giving up, the video waits
and asks again instead of failing at once, and a Stop ends the waiting. No network: YouTube is a stand-in."""
import contextlib, io, json, os, sys, tempfile, threading, time
from pathlib import Path
DATA = Path(tempfile.mkdtemp(prefix="pc-ways-"))
os.environ["PEAKCUT_DATA"] = str(DATA)
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0")
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:240]}")); ok or fails.append(n)

from studio import applog, ctx, jobs, media, ytaccess
WORDS = json.dumps({"events": [{"tStartMs": i * 1000, "segs": [{"utf8": "namaste", "tOffsetMs": 0}, {"utf8": " dosto", "tOffsetMs": 400}]} for i in range(60)]}).encode()
RATE = "HTTP Error 429: Too Many Requests"
media._sleep = lambda s: None
logged = []
_real_log = applog.log
applog.log = lambda event, *a, **k: (logged.append((event, k)), _real_log(event, *a, **k))[1]

class Fake:
    """YouTube. `plan` maps a client name (None = the first, default way) to what that way gives: its track list, and what the file does."""
    plan = {}
    opened = []                                      # (client, address) in the order asked
    def __init__(self, opts):
        self.client = ((opts.get("extractor_args") or {}).get("youtube") or {}).get("player_client", [None])[0]
        self.started = None
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def extract_info(self, url, download=False):
        p = Fake.plan[self.client]
        if isinstance(p, Exception): raise p
        return {"id": "hindivideo1", "language": "hi", "subtitles": {}, "automatic_captions": p["tracks"]}
    def urlopen(self, u):
        Fake.opened.append((self.client, u))
        a = Fake.plan[self.client]["file"]
        if isinstance(a, str): raise OSError(a)
        return io.BytesIO(a)
def track(url): return [{"ext": "json3", "url": url, "__yt_dlp_client": "x"}]
def setup(plan, vid="hindivideo1"):
    Fake.plan, Fake.opened = plan, []; logged.clear()
    media._ydl = lambda opts: Fake(opts); media._youtube_guard = lambda url: contextlib.nullcontext()
    for f in (DATA / "captions").glob("*"): f.unlink()
URL = "https://youtu.be/hindivideo1"
media.CAPTION_CLIENTS = ("web", "mweb", "tv")
ytaccess.configured = lambda: False

# 1. the first way is refused for good, the second client serves it
setup({None: {"tracks": {"hi-orig": track("https://yt/first")}, "file": RATE},
       "web": {"tracks": {"hi-orig": track("https://yt/web")}, "file": RATE},
       "mweb": {"tracks": {"hi-orig": track("https://yt/mweb")}, "file": WORDS},
       "tv": {"tracks": {"hi-orig": track("https://yt/tv")}, "file": WORDS}})
r = media.youtube_words(URL, prefer="hi")
check("refused on the first way, another client delivers the Hindi captions", (r[2], r[1], len(r[0])), ("auto", "hi", 120))
check("each way was asked in order and the search stopped at the first that worked", [c for c, _ in Fake.opened if c != None][-2:], ["web", "mweb"])
check("the log says which way worked", any(e == "youtube.captions.other_way" and k.get("client") == "mweb" and k.get("result") == "ok" for e, k in logged), True)
check("the log names the client that was refused (to learn from the next log)", any(e == "youtube.captions.skip" and k.get("client") == "x" for e, k in logged), True)
media.youtube_words(URL, prefer="hi"); n = len(Fake.opened)
media.youtube_words(URL, prefer="hi")
check("what was fetched is remembered: the next time nothing is asked", len(Fake.opened), n)

# 2. a way that has no such track, or breaks, does not stop the search
setup({None: {"tracks": {"hi-orig": track("https://yt/first")}, "file": RATE},
       "web": {"tracks": {}, "file": WORDS}, "mweb": RuntimeError("player sign-in needed"), "tv": {"tracks": {"hi-orig": track("https://yt/tv")}, "file": WORDS}})
check("a client without the track or one that errors is passed over", media.youtube_words(URL, prefer="hi")[2], "auto")
check("both reasons are in the log", {k.get("result") for e, k in logged if e == "youtube.captions.other_way"} >= {"no such track", "player sign-in needed", "ok"}, True)

# 3. the plain name of a track is accepted only when it is not a machine translation
setup({None: {"tracks": {"hi-orig": track("https://yt/first")}, "file": RATE},
       "web": {"tracks": {"hi": track("https://yt/web?lang=hi")}, "file": WORDS}, "mweb": {"tracks": {}, "file": WORDS}, "tv": {"tracks": {}, "file": WORDS}})
check("the same track under its plain name (no translation) is used", media.youtube_words(URL, prefer="hi")[2], "auto")
setup({None: {"tracks": {"hi-orig": track("https://yt/first")}, "file": RATE},
       "web": {"tracks": {"hi": track("https://yt/web?lang=en&tlang=hi")}, "file": WORDS}, "mweb": {"tracks": {}, "file": WORDS}, "tv": {"tracks": {}, "file": WORDS}})
try: media.youtube_words(URL, prefer="hi"); r = "went on"
except media.CaptionsUnavailable as e: r = e.blocked
check("a machine translation is never taken as the real captions", r, True)

# 4. nothing works: the message says what to do
setup({None: {"tracks": {"hi-orig": track("https://yt/first")}, "file": RATE}, **{c: {"tracks": {"hi-orig": track("https://yt/" + c)}, "file": RATE} for c in media.CAPTION_CLIENTS}})
try: media.youtube_words(URL, prefer="hi"); r = "went on"
except media.CaptionsUnavailable as e: r = (e.blocked, "Try again" in str(e), "add subtitles yourself" in str(e))
check("every way refused: blocked, 'try again' and 'add subtitles yourself'", r, (True, True, True))
check("English with every way refused: our own speech model takes over (no stop)", (setup({None: {"tracks": {"en-orig": track("https://yt/first")}, "file": RATE}, **{c: {"tracks": {"en-orig": track("https://yt/" + c)}, "file": RATE} for c in media.CAPTION_CLIENTS}}), media.youtube_words(URL, prefer="en"))[1], None)
setup({None: {"tracks": {"hi-orig": track("https://yt/first")}, "file": "HTTP Error 404: Not Found"}})
try: media.youtube_words(URL, prefer="hi")
except media.CaptionsUnavailable: pass
check("a plain 404 does not start the other ways: asked once and stopped", [c for c, _ in Fake.opened], [None])

# 5. signed in, as a last way (only when the owner allowed it)
state = {"in_use": False, "activated": 0}
ytaccess.configured = lambda: True
ytaccess.state = lambda: {"in_use": state["in_use"], "using": "extension"}
def activate(): state["in_use"] = True; state["activated"] += 1; return True
ytaccess.activate = activate
class Signed(Fake):
    def urlopen(self, u):
        Fake.opened.append((self.client, u))
        if not state["in_use"]: raise OSError(RATE)
        return io.BytesIO(WORDS)
tracks = {"hi-orig": track("https://yt/x")}
setup({None: {"tracks": tracks, "file": RATE}, **{c: {"tracks": tracks, "file": RATE} for c in media.CAPTION_CLIENTS}})
media._ydl = lambda opts: Signed(opts)
r = media.youtube_words(URL, prefer="hi")
check("all ways refused signed out, the sign-in is switched on once and then it works", (r[2], state["activated"], any(k.get("signed_in") for e, k in logged if e == "youtube.captions.other_way")), ("auto", 1, True))
ytaccess.configured = lambda: False

# 6. a Stop ends the waiting at once (the waits are ctx.sleep)
media._sleep = ctx.sleep
setup({None: {"tracks": {"hi-orig": track("https://yt/first")}, "file": RATE}})
media.CAPTION_CLIENTS = ()
sc = ctx.Scope(); out = {}
def work():
    with ctx.in_scope(sc):
        t0 = time.time()
        try: media._download_track(Fake({}), "https://yt/x", waits=(30, 30))
        except ctx.Stopped: out["stopped"] = time.time() - t0
        except Exception as e: out["other"] = str(e)
th = threading.Thread(target=work); th.start(); time.sleep(0.4); sc.stop(); th.join(5)
check("a 30 second wait ends within a moment of Stop", ("stopped" in out and out["stopped"] < 3, "other" in out), (True, False))
media._sleep = lambda s: None

# 7. the video waits and asks again (the page shows a countdown), but only when YouTube is refusing
calls = []
def fake_words(url, covers=None, prefer="spoken"):
    calls.append(1)
    if len(calls) < 3: raise media.CaptionsUnavailable("hi", True, chosen=True)
    return ([{"w": "a", "s": 0, "e": 1}], "hi", "auto")
media.youtube_words = fake_words
jobs.CAPTION_PARKS = (0.05, 0.05)
d = DATA / "j"; d.mkdir()
job = {"id": "20261209-000000-aaaaaaaaaa", "user": "u1", "dir": str(d), "status": "running", "stage": "", "clips": [], "source": {"type": "url"}}
stages = []
_set = jobs._set
jobs._set = lambda j, **kw: (stages.append(kw.get("stage")), _set(j, **kw))[1]
r = jobs.youtube_words_patiently(job, URL, None, "hi")
check("refused twice, then it works: 3 asks and a countdown shown", (r[2], len(calls), any(s and "Trying again in" in s for s in stages)), ("auto", 3, True))
calls.clear()
def always(url, covers=None, prefer="spoken"): calls.append(1); raise media.CaptionsUnavailable("hi", True, chosen=True)
media.youtube_words = always
try: jobs.youtube_words_patiently(job, URL, None, "hi"); r = "went on"
except media.CaptionsUnavailable as e: r = (e.blocked, len(calls))
check("refused every time: after the last wait the error goes through (and the video offers 'Add subtitles')", r, (True, 3))
calls.clear()
def none(url, covers=None, prefer="spoken"): calls.append(1); raise media.CaptionsUnavailable("hi", False, chosen=True)
media.youtube_words = none
try: jobs.youtube_words_patiently(job, URL, None, "hi")
except media.CaptionsUnavailable: pass
check("'no captions in that language' is not waited for", len(calls), 1)
jobs.CAPTION_PARKS = (30, 30)
media.youtube_words = always
sc = ctx.Scope(); out = {}
def wait_job():
    with ctx.in_scope(sc):
        try: jobs.youtube_words_patiently(job, URL, None, "hi")
        except ctx.Stopped: out["stopped"] = True
        except BaseException as e: out["other"] = repr(e)
th = threading.Thread(target=wait_job); th.start(); time.sleep(0.5); sc.stop(); th.join(8)
check("Stop during the countdown ends it at once", out, {"stopped": True})
print("ALL PASSED" if not fails else f"{len(fails)} failed: {fails}")
sys.exit(1 if fails else 0)
