"""Whole video or pieces: chosen from measured speeds, and pieces are fetched several at once. No network."""
import sys
from pathlib import Path
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:200]}")); ok or fails.append(n)
from studio import jobs, media
w = jobs.whole_is_faster
check("a 17 minute video, 6 clips, 480p: whole", w(17 * 60, 6, 480, 1.5), True)
check("owner's 1h29 video, 2 clips: pieces (about 90 s against about 160 s)", w(5346, 2, 480, 1.5), False)
check("owner's 1h29 video, 7 clips: whole (160 s against 180 s)", w(5346, 7, 480, 1.5), True)
check("a 3 hour video, 7 clips: pieces", w(3 * 3600, 7, 480, 1.5), False)
check("1080p of one hour, 3 clips: pieces (800 MB for 3 short clips)", w(3600, 3, 1080, 1.5), False)
check("a fast line makes whole win more often", w(5346, 2, 480, 6.0), True)
check("past 6 hours never whole", w(7 * 3600, 20, 480, 50.0), False)
check("no length known: pieces", w(0, 3, 480, 1.5), False)
check("a slow line: pieces", w(1200, 2, 480, 0.2), False)
check("720p sits between", jobs.MB_PER_VIDEO_SECOND[480] < jobs.MB_PER_VIDEO_SECOND[720] < jobs.MB_PER_VIDEO_SECOND[1080], True)
# the speed follows what whole downloads really reached
import tempfile
f = Path(tempfile.mkdtemp()) / "x.mp4"; f.write_bytes(b"0" * 60_000_000)
media.WHOLE_MBPS = 1.5
import time
media._note_download("whole", f, time.time() - 10)      # 60 MB in 10 s = 6 MB/s
check("the measured speed moves toward what was reached", media.whole_speed(), 3.75)
media._note_download("piece", f, time.time() - 10, seconds=60)
check("a piece does not change the whole-video speed", media.whole_speed(), 3.75)
src = Path("studio/jobs.py").read_text(encoding="utf-8")
check("pieces are fetched in their own slots, started when a clip is found", all(x in src for x in ("PIECE_PARALLEL = 4", "fetchers.submit(ctx.bind(one))", "start_fetch(c)")), True)
check("the plan is written to the log", "job.fetch_plan" in src, True)
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
