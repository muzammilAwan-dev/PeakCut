"""Caption downloads look like a browser when curl_cffi is installed, and fall back to a plain request when that fails. No network."""
import io, os, sys, tempfile
from pathlib import Path
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-imp-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0")
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:200]}")); ok or fails.append(n)
from studio import media
media._sleep = lambda s: None
seen = []
class Y:
    can = True
    def __init__(self, fail_browser=None): self.fail_browser = fail_browser
    def _impersonate_target_available(self, t): return self.can
    def urlopen(self, r):
        seen.append("browser" if hasattr(r, "extensions") and r.extensions.get("impersonate") else "plain")
        if seen[-1] == "browser" and self.fail_browser: raise OSError(self.fail_browser)
        return io.BytesIO(b"data")
class Plain:
    def urlopen(self, r): seen.append("plain"); return io.BytesIO(b"data")

try:
    import curl_cffi; have = True
except ImportError:
    have = False
if have:
    import yt_dlp
    check("with curl_cffi installed, yt-dlp offers a Chrome-like request", media._chrome_like(yt_dlp.YoutubeDL({"quiet": True})) is not None, True)
check("a tool without that support: no impersonation, no crash", media._chrome_like(Plain()), None)
seen.clear(); media._download_track(Y(), "https://x/y")
check("available: the caption request is browser-like", seen, ["browser"])
seen.clear(); Y.can = False; media._download_track(Y(), "https://x/y"); Y.can = True
check("not available: plain request", seen, ["plain"])
seen.clear(); media._download_track(Y(fail_browser="handshake failed"), "https://x/y")
check("the browser-like request itself fails: the plain one is tried, nothing is lost", seen, ["browser", "plain"])
seen.clear()
try: media._download_track(Y(fail_browser="HTTP Error 429: Too Many Requests"), "https://x/y")
except OSError: pass
check("429 on the browser-like request: waited and tried the same way again, never gave up early", seen, ["browser"] * (1 + len(media.SUBS_WAITS)))
req = Path("requirements.txt").read_text(encoding="utf-8")
check("curl-cffi is pinned to what yt-dlp 2026.10.21 allows", ("curl-cffi==0.16.3" in req, "yt-dlp==2026.10.21" in req), (True, True))
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
