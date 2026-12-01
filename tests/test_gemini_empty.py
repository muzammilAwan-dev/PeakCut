"""Gemini now and then answers with no text at all (seen once in the owner's log as KeyError('parts')). It is asked once more, and if it
is still empty the message says why it stopped. No network."""
import os, sys, tempfile
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-gem-")
os.environ.update(GEMINI_API_KEY="k", DATABASE_URL="", PEAKCUT_BOOTSTRAP="0")
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:240]}")); ok or fails.append(n)
import httpx
from studio import ai
class R:
    status_code = 200
    def __init__(self, d): self.d = d
    def json(self): return self.d
GOOD = R({"candidates": [{"content": {"parts": [{"text": "[1]"}]}}], "usageMetadata": {"promptTokenCount": 3, "totalTokenCount": 5}})
EMPTY = lambda why: R({"candidates": [{"content": {"role": "model"}, "finishReason": why}]})
calls = []
def post(seq):
    def f(*a, **k): calls.append(1); return seq.pop(0)
    return f
httpx.post = post([EMPTY("MAX_TOKENS"), GOOD])
check("an empty answer is asked for once more and the second one is used", (ai._gemini("m", "p", {}), len(calls)), (([1], 3, 2), 2))
calls.clear(); httpx.post = post([EMPTY("SAFETY"), EMPTY("SAFETY")])
try: ai._gemini("m", "p", {}); r = "answered"
except RuntimeError as e: r = str(e)
check("two empty answers give a message that says why, not a KeyError", (r, len(calls)), ("m gave no answer (it stopped with: SAFETY)", 2))
calls.clear(); httpx.post = post([R({"promptFeedback": {"blockReason": "OTHER"}}), R({"promptFeedback": {"blockReason": "OTHER"}})])
try: ai._gemini("m", "p", {}); r = "answered"
except RuntimeError as e: r = str(e)
check("an answer with no candidates at all is handled too", r, "m gave no answer (it stopped with: OTHER)")
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
