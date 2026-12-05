"""What a clip waits for is shown honestly (video download, words check, line), not "its turn". No network."""
import sys
from pathlib import Path
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:240]}")); ok or fails.append(n)
from studio import media
f = media.progress_fraction
check("progress: bytes over total", round(f({"downloaded_bytes": 50, "total_bytes": 200}), 2), 0.25)
check("progress: uses the estimate when the total is unknown", round(f({"downloaded_bytes": 30, "total_bytes_estimate": 100}), 2), 0.3)
check("progress: never goes backwards (sound comes after video)", f({"downloaded_bytes": 10, "total_bytes": 100}, 0.6), 0.6)
check("progress: never reaches 100 until the file is finished", f({"downloaded_bytes": 100, "total_bytes": 100}) < 1, True)
check("progress: no total, no change", f({"downloaded_bytes": 5}, 0.4), 0.4)
check("progress: odd values do not crash", f({"downloaded_bytes": "x", "total_bytes": 5}, 0.1), 0.1)
src = Path("studio/jobs.py").read_text(encoding="utf-8")
check("a clip is marked waiting for the line, the video, then the words check", all(x in src for x in ('wait="line"', '_wait(job, clip, "video")', '_wait(job, clip, "words")')), True)
check("the wait mark is removed when the clip is made", 'clip.pop("wait", None)' in src, True)
page = Path("web/index.html").read_text(encoding="utf-8")
check("the page says what a clip waits for", all(x in page for x in ("function waitText", "Getting the video", "Checking the spoken words", "Next in line")), True)
check("the old vague label is gone", "Waiting its turn" not in page, True)
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
