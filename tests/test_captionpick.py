"""A YouTube video can carry many caption tracks. The person chooses English, Hindi or Urdu, or "as spoken", and the right track is read:
a person's own captions first, then YouTube's speech-to-text for that language, and never a machine translation. No network."""
import contextlib, io, json, os, sys, tempfile
from pathlib import Path
DATA = Path(tempfile.mkdtemp(prefix="pc-pick-"))
os.environ["PEAKCUT_DATA"] = str(DATA)
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0")
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:240]}")); ok or fails.append(n)

from studio import creators, jobs, media

def trk(): return [{"ext": "json3", "url": "u"}]
def order(manual, auto, hint="", prefer="spoken"):
    spoken, langs, tries, skipped = media.pick_tracks({k: trk() for k in manual}, {k: trk() for k in auto}, hint, prefer)
    return [f"{t[0]}:{t[1]}" for t in tries]

# ---- which tracks, in which order
ENGLISH_AUTO = ["en-orig", "en", "hi", "ur", "ar", "es"]             # the original, then a machine translation into every other language
check("English chosen: a person's captions first, then the original speech-to-text, no translations",
      order(["en", "en-US", "hi"], ENGLISH_AUTO, "en", "en"), ["manual:en", "auto:en-orig"])
check("English chosen, only automatic captions", order([], ENGLISH_AUTO, "en", "en"), ["auto:en-orig"])
check("Hindi chosen on an English video: only a person's Hindi captions would count, the machine translation never does",
      order([], ENGLISH_AUTO, "en", "hi"), [])
check("Hindi chosen, a person uploaded Hindi captions to an English video: used", order(["hi"], ENGLISH_AUTO, "en", "hi"), ["manual:hi"])
HINDI_AUTO = ["hi-orig", "hi", "en", "ur", "ar"]
check("Hindi or Urdu chosen on a Hindi video: Hindi first, a person's Urdu after, never the automatic Urdu translation",
      order(["ur", "hi"], HINDI_AUTO, "hi", "hi"), ["manual:hi", "auto:hi-orig", "manual:ur"])
check("Urdu spoken: Urdu is tried before Hindi", order([], ["ur-orig", "ur", "hi", "en"], "ur", "hi"), ["auto:ur-orig"])
check("as spoken: the old behaviour (what YouTube says is spoken, nothing else)", order(["hi", "en"], HINDI_AUTO, "hi", "spoken"), ["manual:hi", "auto:hi-orig"])
check("as spoken, language unknown: a person's captions are not trusted (could be a translation)", order(["en"], ["en"], "", "spoken"), [])
check("the page says English but YouTube's speech-to-text says Arabic: English chosen skips the translation (the Arabic guess is wrong or the English track is not real)",
      order([], ["ar-orig", "ar", "en", "hi"], "ar", "en"), [])
check("no original marked, page says French, English chosen: the automatic English is a translation, skipped", order([], ["en", "fr"], "fr", "en"), [])
check("no original marked and no language known, English chosen: the choice is trusted", order([], ["en"], "", "en"), ["auto:en"])
check("no original marked, the page says English: its automatic English is used", order([], ["en", "hi"], "en", "en"), ["auto:en"])
sp, _, _, skipped = media.pick_tracks({}, {k: trk() for k in ["ar-orig", "en"]}, "ar", "en")
check("a skipped translation is explained for the log", (sp, "auto:en is a translation of ar" in skipped), ("ar", True))

# ---- the whole thing, with a pretend YouTube
WORDS = json.dumps({"events": [{"tStartMs": i * 1000, "segs": [{"utf8": "hello", "tOffsetMs": 0}, {"utf8": " world", "tOffsetMs": 400}]} for i in range(60)]}).encode()
asked, slept = [], []
media._sleep = lambda s: slept.append(s)
media.CAPTION_CLIENTS = ()          # the other ways have their own test (test_captionways.py)
class FakeYDL:
    answers = []
    def __init__(self, info): self.i = info
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def extract_info(self, url, download=False): return self.i
    def urlopen(self, u):
        asked.append(u)
        a = FakeYDL.answers.pop(0) if FakeYDL.answers else WORDS
        if isinstance(a, str): raise OSError(a)
        return io.BytesIO(a)
def setup(info): media._ydl = lambda opts: FakeYDL(info); media._youtube_guard = lambda url: contextlib.nullcontext()
def tr(k): return [{"ext": "json3", "url": "url-" + k}]
def video(vid, lang, manual=(), auto=()):
    return {"id": vid, "language": lang, "subtitles": {k: tr(k) for k in manual}, "automatic_captions": {k: tr(k) for k in auto}}
URL = lambda v: "https://youtu.be/" + v

setup(video("enpodcast01", "ar", [], ["ar-orig", "ar", "en", "hi"])); FakeYDL.answers = []; asked.clear()
check("the Arabic-guess podcast: English chosen goes straight to our own English speech model, no error, nothing downloaded",
      (media.youtube_words(URL("enpodcast01"), prefer="en"), asked), (None, []))
setup(video("enpodcast02", "ar", [], ["ar-orig", "ar", "en"])); FakeYDL.answers = ["HTTP Error 429: Too Many Requests"] * 4
try: media.youtube_words(URL("enpodcast02")); r = "went on"
except media.CaptionsUnavailable as e: r = (e.chosen, "This video is in Arabic" in str(e))
check("the same video with no choice made keeps the old stop (as spoken: the Arabic track is refused, so it stops with the old message)", r, (False, True))

setup(video("enpodcast03", "en", ["en"], ["en-orig", "en", "hi"])); FakeYDL.answers = []; asked.clear()
r = media.youtube_words(URL("enpodcast03"), prefer="en")
check("English chosen: a person's English captions are downloaded and used", (r[1:], asked), (("en", "manual"), ["url-en"]))
setup(video("enpodcast04", "en", [], ["en-orig", "en", "hi"])); asked.clear()
r = media.youtube_words(URL("enpodcast04"), prefer="en")
check("English chosen, automatic only: the original track, never the Hindi translation", (r[1:], asked), (("en", "auto"), ["url-en-orig"]))
setup(video("enpodcast05", "en", ["en"], ["en-orig"])); FakeYDL.answers = ["HTTP Error 429: Too Many Requests"] * 4 + [WORDS]; asked.clear(); slept.clear()
r = media.youtube_words(URL("enpodcast05"), prefer="en")
check("English chosen and the person's track is refused: the automatic original is used next", (r[1:], len(asked)), (("en", "auto"), 5))
setup(video("enpodcast06", "en", [], ["en-orig"])); FakeYDL.answers = ["HTTP Error 429: Too Many Requests"] * 4; asked.clear()
check("English chosen and YouTube keeps refusing: our own English speech model takes over (no stop)", media.youtube_words(URL("enpodcast06"), prefer="en"), None)

setup(video("hindivid101", "hi", ["hi"], ["hi-orig", "hi", "en"])); FakeYDL.answers = []; asked.clear()
r = media.youtube_words(URL("hindivid101"), prefer="hi")
check("Hindi chosen: the person's Hindi captions", (r[1:], asked), (("hi", "manual"), ["url-hi"]))
setup(video("hindivid102", "hi", [], ["hi-orig", "hi", "en"])); asked.clear()
r = media.youtube_words(URL("hindivid102"), prefer="hi")
check("Hindi chosen: YouTube's Hindi speech-to-text (the original)", (r[1:], asked), (("hi", "auto"), ["url-hi-orig"]))
setup(video("urduvid1001", "ur", [], ["ur-orig", "ur", "hi", "en"])); asked.clear()
r = media.youtube_words(URL("urduvid1001"), prefer="hi")
check("Hindi or Urdu chosen on an Urdu video: the Urdu original", (r[1:], asked), (("ur", "auto"), ["url-ur-orig"]))
setup(video("hindivid103", "hi", [], ["hi-orig"])); FakeYDL.answers = ["HTTP Error 429: Too Many Requests"] * 4
try: media.youtube_words(URL("hindivid103"), prefer="hi"); r = "went on"
except media.CaptionsUnavailable as e: r = (e.blocked, e.chosen, "You chose Hindi or Urdu captions" in str(e), "Try again" in str(e))
check("Hindi chosen and YouTube refuses: stops, says it was the choice, says to try again", r, (True, True, True, True))
setup(video("engvid00001", "en", [], ["en-orig", "en", "hi"])); FakeYDL.answers = []; asked.clear()
try: media.youtube_words(URL("engvid00001"), prefer="hi"); r = "went on"
except media.CaptionsUnavailable as e: r = (e.blocked, "no captions in Hindi or Urdu" in str(e), asked)
check("Hindi chosen but the video has none (only a machine translation): says so, downloads nothing", r, (False, True, []))
check("a cached copy is per track: English and Hindi do not mix", (media._caption_cache("v", "auto", "en-orig") != media._caption_cache("v", "auto", "hi-orig")), True)

# ---- the option travels: jobs, creators
check("the default is English", (jobs.DEFAULTS["captions"], media.CAPTION_DEFAULT, creators.DEFAULTS["captions"]), ("en", "en", "en"))
check("a job takes English, Hindi or Urdu, or as spoken", [jobs.clean_options({"captions": v}).get("captions") for v in ("en", "hi", "spoken")], ["en", "hi", "spoken"])
check("anything else becomes English; an empty value is left out", (jobs.clean_options({"captions": "klingon"}), jobs.clean_options({"captions": ""})), ({"captions": "en"}, {}))
check("a creator keeps the choice and cleans nonsense", (creators._clean({"captions": "hi"})["captions"], creators._clean({"captions": "x"})["captions"]), ("hi", "en"))
src = Path("studio/jobs.py").read_text(encoding="utf-8")
check("the job passes the choice to the caption lookup", 'media.caption_choice(o.get("captions"))' in src and "youtube_words_patiently(job, src" in src, True)
check("a creator's choice is the starting point of its videos", '"mode", "captions") if k in c' in src, True)
page = Path("web/index.html").read_text(encoding="utf-8")
check("the page has the switch in the composer, in each video's settings, and in a creator's settings",
      ('id="o_captions"' in page, 'data-f="captions"' in page, 'data-k="captions"' in page, "captions:$(\"#o_captions\").value" in page), (True, True, True, True))
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
