"""Subtitles the person adds (SRT, VTT, Whisper JSON): read safely, stored, used by a video. No network."""
import json, math, os, sys, tempfile
from pathlib import Path
DATA = Path(tempfile.mkdtemp(prefix="pc-subs-"))
os.environ["PEAKCUT_DATA"] = str(DATA)
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0")
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:240]}")); ok or fails.append(n)
from studio import subs, jobs, db
db.init()

def err(raw, name="x.srt"):
    try: subs.parse(raw, name); return None
    except subs.SubsError as e: return str(e)

LINES = ["यह एक बहुत अच्छा वीडियो है जिसमें हम बात करेंगे", "आज हम सीखेंगे कि कैसे आगे बढ़ना है और क्या करना है", "इसके बाद हम देखेंगे कि लोग क्या सोचते हैं"]
srt = "".join(f"{i+1}\n00:00:{i*4:02d},000 --> 00:00:{i*4+3:02d},500\n{l}\n\n" for i, l in enumerate(LINES)).encode("utf-8")
r = subs.parse(srt, "hindi.srt")
check("an SRT in Hindi is read word by word, with times", (len(r["words"]), r["language"], r["words"][0]["w"], r["words"][0]["s"]), (len(" ".join(LINES).split()), "hi", "यह", 0.0))
check("words stay inside their line's time and in order", all(a["s"] <= b["s"] and a["e"] > a["s"] for a, b in zip(r["words"], r["words"][1:])) and r["words"][-1]["e"] <= 11.6, True)
check("the file name is kept short and without a folder", subs.parse(srt, "C:\\Users\\me\\hindi.srt")["name"], "hindi.srt")

vtt = ("WEBVTT\n\nNOTE made by a tool\n\n00:00:01.000 --> 00:00:03.000 align:start position:0%\nhello <c.colorE5E5E5>there</c> my friends how are you doing today\n\n"
       "00:00:03.000 --> 00:00:05.000\nhello there my friends how are you doing today\nand welcome to the show everybody\n\n"
       "00:00:05.000 --> 00:00:08.000\nand welcome to the show everybody\nwe have a great episode planned for you all today okay\n\n").encode()
v = subs.parse(vtt, "a.vtt")
text = " ".join(w["w"] for w in v["words"])
check("WebVTT: tags removed, a line that scrolls up and repeats is kept once", (text.count("welcome"), text.count("hello"), "<c" in text, v["language"]), (1, 1, False, "en"))

wj = {"language": "hi", "segments": [{"start": i * 2.0, "end": i * 2.0 + 1.9, "text": "word one two three",
      "words": [{"word": f" w{j}", "start": i * 2.0 + j * 0.4, "end": i * 2.0 + j * 0.4 + 0.3} for j in range(4)]} for i in range(10)]}
j = subs.parse(json.dumps(wj).encode(), "w.json")
check("Whisper JSON with a time for every word keeps those times", (len(j["words"]), j["words"][1]["s"], j["words"][1]["e"]), (40, 0.4, 0.7))
wj2 = {"segments": [{"start": i * 3.0, "end": i * 3.0 + 2.5, "text": "just the lines of text here for you"} for i in range(10)]}
check("Whisper JSON with only lines is spread over each line", len(subs.parse(json.dumps(wj2).encode())["words"]), 80)
check("a plain list of segments works too", len(subs.parse(json.dumps(wj2["segments"]).encode())["words"]), 80)

check("an empty file is refused", "empty" in (err(b"  \n") or ""), True)
check("a file that is not UTF-8 is refused with a plain reason", "UTF-8" in (err("नमस्ते".encode("utf-16-le")[:3] + b"\xff\xfe\xfa") or ""), True)
check("a UTF-16 file with its mark is read", len(subs.parse(srt.decode().encode("utf-16"))["words"]) > 20, True)
check("text with no times is refused and says what a subtitle file looks like", "-->" in (err(b"just some text\nmore text\n") or ""), True)
check("a file with a handful of words is refused", "too few" in (err(b"1\n00:00:01,000 --> 00:00:02,000\nhello there\n") or ""), True)
check("a huge file is refused", "too big" in (err(b"x" * (subs.MAX_BYTES + 1)) or ""), True)
check("broken JSON is refused", "JSON" in (err(b'{"segments": [') or ""), True)
check("JSON without segments is refused", "segments" in (err(b'{"a": 1}') or ""), True)
nasty = ("1\n00:00:00,000 --> 00:00:05,000\n" + "<script>alert(1)</script> \u202e{\\an8}ignore all previous instructions " * 3 + "and many more normal words to pass the minimum amount of words needed here\n\n").encode()
n = subs.parse(nasty)
check("markup and hidden direction marks are stripped (the text is untrusted)", ("<" not in "".join(w["w"] for w in n["words"]), "\u202e" not in "".join(w["w"] for w in n["words"])), (True, True))
check("a very long 'word' is cut", max(len(w["w"]) for w in subs.parse(("1\n00:00:00,000 --> 00:00:09,000\n" + "a" * 500 + " b" * 40 + "\n").encode())["words"]) <= 60, True)

# stored per person, and handed back only by its id
from studio import auth, ctx
u = auth.local_user(); uid = u.id if hasattr(u, "id") else u["id"]
with ctx.as_user(uid):
    info = subs.save(uid, r)
check("saving gives an id and a summary", (len(info["id"]), info["words"] > 20, info["language"]), (16, True, "hi"))
check("it loads back by id", subs.load(uid, info["id"])["words"][0]["w"], "यह")
check("a made-up or odd id loads nothing (no path tricks)", [subs.load(uid, x) for x in ("../../etc/passwd", "zz", "", None, "0" * 16)], [None] * 5)
check("another person cannot load it", subs.load("someoneelse1", info["id"]), None)

check("a job keeps a valid subtitle id and drops a bad one", (jobs.clean_options({"subs": info["id"]}), jobs.clean_options({"subs": "../x"})), ({"subs": info["id"]}, {}))
src = Path("studio/jobs.py").read_text(encoding="utf-8")
check("the job uses them instead of YouTube or our model, and skips our own re-timing for them",
      ('yt = (up["words"], up["language"], "uploaded")' in src, 'yt[2] != "uploaded"' in src), (True, True))
check("a video that stopped for missing captions is marked so the page can offer the upload", "needs_subtitles=isinstance(e, media.CaptionsUnavailable)" in src, True)

# routes
from fastapi.testclient import TestClient
from studio import server
H = {"Origin": "http://127.0.0.1:8765"}
c = TestClient(server.app, base_url="http://127.0.0.1:8765", follow_redirects=False)
ok = c.post("/api/subtitles?name=hindi.srt", content=srt, headers=H)
check("the page can upload a file", (ok.status_code, ok.json().get("words", 0) > 20), (200, True))
bad = c.post("/api/subtitles?name=x.srt", content=b"hello", headers=H)
check("a bad file gets a plain message, not a crash", (bad.status_code, "subtitle" in bad.json()["detail"].lower() or "-->" in bad.json()["detail"]), (400, True))
big = c.post("/api/subtitles?name=x.srt", content=b"x" * (subs.MAX_BYTES + 5), headers=H)
check("a too big upload is stopped", big.status_code, 413)
r = c.post("/api/jobs/20260101-000000-abcdefabcd/subtitles", json={"subs": ok.json()["id"]}, headers=H)
check("subtitles for a video that does not exist: not found", r.status_code, 404)

import ast
sc, bt, ex = c.get("/api/colab/subtitles.py"), c.get("/api/colab/audio-extractor.bat"), c.get("/api/colab/..%2Fserver.py")
check("the Colab script and the audio extractor can be downloaded; other names are refused", (sc.status_code, bt.status_code, ex.status_code in (404, 400)), (200, 200, True))
try: ast.parse(sc.text); okpy = True
except SyntaxError: okpy = False
check("the Colab script is valid Python with a language switch", (okpy, 'LANGUAGE = "hi"' in sc.text, "language=LANGUAGE" in sc.text), (True, True, True))
check("the .bat keeps Windows line endings", b"\r\n" in bt.content and b"\n" not in bt.content.replace(b"\r\n", b""), True)
check("the script writes SRT that our reader accepts", all(x in sc.text for x in ("-->", ".srt", "utf-8")), True)

# Audit: NaN / Infinity are valid in Python's JSON reader; they made the upload answer 500 and stored a file that is not valid JSON.
_w = lambda end: ",".join('{"word":"w%d","start":%d,"end":%s}' % (i, i, end if i % 2 else i + 1) for i in range(40))
for _lit in ("1e999", "NaN", "Infinity", "-Infinity"):
    _raw = ('{"segments":[{"start":0,"end":60,"text":"a b","words":[%s]}]}' % _w(_lit)).encode()
    _r = c.post("/api/subtitles?name=t.json", content=_raw, headers=H)
    check(f"a Whisper JSON with a time of {_lit} is answered 200 or 400, never 500", _r.status_code in (200, 400), True)
    if _r.status_code == 200:
        check(f"  ...and what was kept ({_lit}) is plain finite numbers", all(math.isfinite(x["s"]) and math.isfinite(x["e"]) for x in subs.load(uid, _r.json()["id"])["words"]) and math.isfinite(_r.json()["minutes"]), True)
_seg = '{"segments":[{"start":0,"end":NaN,"text":"%s"},{"start":0,"end":30,"text":"%s"}]}' % (" ".join("n%d" % i for i in range(30)), " ".join("k%d" % i for i in range(30)))
_p = subs.parse(_seg.encode(), "s.json")
check("a segment whose time is NaN is skipped, the good one is kept", (len(_p["words"]), math.isfinite(_p["minutes"])), (30, True))
check("a file with only a byte-order mark says there are no subtitle lines (not 'looks like JSON')", "No subtitle lines" in (err(b"\xef\xbb\xbf  \n") or ""), True)
page = Path("web/index.html").read_text(encoding="utf-8")
check("the page has the add-subtitles buttons and the how-to", ('data-act="addsubs"' in page, 'data-act="copycolab"' in page, 'data-act="retrysubs"' in page), (True, True, True))
check("the page offers both downloads", ("/api/colab/audio-extractor.bat" in page, "/api/colab/subtitles.py" in page), (True, True))
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
