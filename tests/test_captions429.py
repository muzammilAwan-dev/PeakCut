"""YouTube's subtitle files often answer 429 (too many requests). Wait and retry, remember what was fetched, and never make clips
from a language our own speech model cannot read. No network."""
import contextlib, io, json, os, re, sys, tempfile
from pathlib import Path
DATA = Path(tempfile.mkdtemp(prefix="pc-cap-"))
os.environ["PEAKCUT_DATA"] = str(DATA)
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0")
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:200]}")); ok or fails.append(n)

from studio import media
AUTO = json.dumps({"events": [{"tStartMs": i * 1000, "segs": [{"utf8": "hello", "tOffsetMs": 0}, {"utf8": " world", "tOffsetMs": 400}]} for i in range(60)]}).encode()
slept, asked = [], []
media._sleep = lambda s: slept.append(s)
media.CAPTION_CLIENTS = ()          # this file is about waiting and trying again; the other ways are in test_captionways.py
class FakeYDL:
    answers = []                       # what each download does, in order: bytes or an error text
    def __init__(self, info): self.i = info
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def extract_info(self, url, download=False): return self.i
    def urlopen(self, u):
        asked.append(u)
        a = FakeYDL.answers.pop(0) if FakeYDL.answers else AUTO
        if isinstance(a, str): raise OSError(a)
        return io.BytesIO(a)
def setup(info): media._ydl = lambda opts: FakeYDL(info); media._youtube_guard = lambda url: contextlib.nullcontext()
def info(lang, vid="abcdefghijk", manual=None):
    return {"id": vid, "language": lang, "subtitles": manual or {}, "automatic_captions": {f"{lang}-orig": [{"ext": "json3", "url": "a"}]}}
URL = "https://youtu.be/abcdefghijk"

# waiting and trying again
setup(info("en")); FakeYDL.answers = ["HTTP Error 429: Too Many Requests", "HTTP Error 429: Too Many Requests", AUTO]
r = media.youtube_words(URL)
check("429 twice, then it works: the captions are used", (r[2], len(r[0])), ("auto", 120))
check("it waited a little longer each time", slept, [3, 8])
setup(info("en", vid="refusedvid1")); slept.clear(); asked.clear(); FakeYDL.answers = ["HTTP Error 429: Too Many Requests"] * 3
check("always refused: gives up after a few tries (English: our own model takes over)", (media.youtube_words(URL), slept, len(asked)), (None, [3, 8], 3))
setup(info("en", vid="notfoundvid")); slept.clear(); FakeYDL.answers = ["HTTP Error 404: Not Found"]
check("a real 'not found' is not waited for", (media.youtube_words(URL), slept), (None, []))

# remembered per video
setup(info("en", vid="cachedvid01")); asked.clear(); FakeYDL.answers = [AUTO]
media.youtube_words("https://youtu.be/cachedvid01")
FakeYDL.answers = ["HTTP Error 429: Too Many Requests"] * 4; asked.clear()
r = media.youtube_words("https://youtu.be/cachedvid01")
check("the second time nothing is downloaded (and a 429 cannot hurt)", (r[2], len(r[0]), asked), ("auto", 120, []))
check("a different video is not mixed up with it", (_ := (setup(info("en", vid="othervid002")), setattr(FakeYDL, "answers", ["HTTP Error 429: Too Many Requests"] * 4), media.youtube_words("https://youtu.be/othervid002"))[2]), None)
f = media._caption_cache("cachedvid01", "auto", "en-orig")
os.utime(f, (1, 1))
check("a copy older than a month is not trusted", media._caption_get("cachedvid01", "auto", "en-orig"), None)
check("the cache is plain words in the data folder", f.parent == DATA / "captions", True)

# a language our own speech model cannot read
setup(info("hi", vid="hindivid001")); FakeYDL.answers = ["HTTP Error 429: Too Many Requests"] * 4
try: media.youtube_words("https://youtu.be/hindivid001"); r = "went on"
except media.CaptionsUnavailable as e: r = (e.blocked, "Hindi" in str(e), "Try again" in str(e))
check("Hindi with captions refused: stops and says to try again", r, (True, True, True))
setup({"id": "hindivid002", "language": "hi", "subtitles": {}, "automatic_captions": {}})
try: media.youtube_words("https://youtu.be/hindivid002"); r = "went on"
except media.CaptionsUnavailable as e: r = (e.blocked, "no captions" in str(e))
check("Hindi with no captions: says so, not 'try again'", r, (False, True))
setup({"id": "unknownvid1", "subtitles": {}, "automatic_captions": {}})
check("language unknown: our own model tries as before", media.youtube_words("https://youtu.be/unknownvid1"), None)
setup({"id": "englishvid1", "language": "en", "subtitles": {}, "automatic_captions": {}})
check("English with no captions: our own model", media.youtube_words("https://youtu.be/englishvid1"), None)

# the job stops with that message instead of making clips from wrong words
from studio import jobs
src = inspect_src = Path("studio/jobs.py").read_text(encoding="utf-8")
check("the job lets that error through and the others fall back", re.search(r"except media.CaptionsUnavailable:\n\s+raise", src) is not None, True)
# how a long video is taken in
from studio import jobs
hr = 3600 * 16000
check("our own speech model: 10-minute parts, so clips can start early", len(jobs.plan_blocks(0, hr, 3600, False)), 6)
check("with YouTube's captions the AI reads the whole video as one, then keeps the best of all of it", jobs.plan_blocks(0, 5 * hr, 5 * 3600, True), [(0, 5 * hr)])
check("a short video is one part either way", (len(jobs.plan_blocks(0, 10 * 960000, 600, False)), len(jobs.plan_blocks(0, 10 * 960000, 600, True))), (1, 1))
print("ALL PASSED" if not fails else f"{len(fails)} failed: {fails}")
sys.exit(1 if fails else 0)
