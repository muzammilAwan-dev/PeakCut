"""Hindi and Urdu captions are modern Hinglish: Hindi words in Roman letters, English words as English. No network."""
import os, sys, tempfile
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-hing-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0")
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:200]}")); ok or fails.append(n)
from studio import roman, brain
r = roman.to_roman
check("English words said in Hindi come out as English without any AI", [r(x) for x in ("इंटरव्यू", "पॉडकास्ट", "कंज्यूमर बिहेवियर", "मार्केटिंग", "यूट्यूब")], ["interview", "podcast", "consumer behavior", "marketing", "YouTube"])
check("Hindi words are still spelled by sound", [r(x) for x in ("नहीं", "पैसे", "चूना", "है")], ["nahi", "paise", "chuna", "hai"])
check("a full stop glued to a word is kept", r("प्रोजेक्ट। है।"), "project. hai.")
check("Urdu script English words too", [r(x) for x in ("ٹائم", "ویڈیو", "یوٹیوب")], ["time", "video", "YouTube"])
check("Urdu words are still Urdu", [r(x) for x in ("بھائی", "نہیں")], ["bhai", "nahi"])
check("no Devanagari or Urdu script is left", [bool(roman.needs_roman(r(x))) for x in ("कंपनी का मालिक", "ٹائم نہیں ہے")], [False, False])
S = brain._same_word
check("the real English spelling of a word said in Hindi is accepted", [S("laiph", "life"), S("kanpani", "company"), S("intaravyu", "interview")], [True, True, True])
check("a translation is still refused", [S("paise", "money"), S("chuna", "lime"), S("pata", "know")], [False, False, False])
import inspect
src = inspect.getsource(brain._fix_caption_words)
check("the prompt asks for English spelling of English words and Roman letters for Hindi", all(x in src for x in ("ENGLISH word", "'इंटरव्यू' -> 'interview'", "Never leave Devanagari")), True)
# a busy service: asked again once, then the AI's version is used
calls = []
def fake(prompt, schema, purpose=""):
    calls.append(1)
    if len(calls) == 1: raise RuntimeError("HTTP 503 high demand")
    return (["Interview", "kya", "hai"], "m", 0)
brain.ask_ai = fake; brain.time.sleep = lambda s: None
out = brain._fix_caption_words([{"w": "इंटरव्यू", "s": 0, "e": 1}, {"w": "क्या", "s": 1, "e": 2}, {"w": "है", "s": 2, "e": 3}])
check("a busy AI is asked once more", (len(calls), [w["w"] for w in out]), (2, ["Interview", "kya", "hai"]))
calls.clear()
def always(prompt, schema, purpose=""): calls.append(1); raise RuntimeError("down")
brain.ask_ai = always
out = brain.fix_caption_words([{"w": "इंटरव्यू", "s": 0, "e": 1}, {"w": "क्या", "s": 1, "e": 2}, {"w": "है", "s": 2, "e": 3}])
check("AI down for good: still Hinglish with proper English words", ([w["w"] for w in out], len(calls)), (["interview", "kya", "hai"], 2))
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
