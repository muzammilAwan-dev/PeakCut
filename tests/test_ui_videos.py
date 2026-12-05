"""The videos page: each video's clips can be shown or hidden, one clean row of buttons per clip, a short card for a clip that failed,
HD buttons that say what they do, one settings place for one video. Checks the page source (no browser needed)."""
import re, sys
from pathlib import Path
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:200]}")); ok or fails.append(n)
page = Path("web/index.html").read_text(encoding="utf-8")
job = page[page.index("function jobHtml("):page.index("/* ---- selecting several videos and clips")]
clip = page[page.index("function clipHtml("):page.index("function spark(")]

check("a video has a show/hide button with aria-expanded, remembered in the browser", ('data-act="jtoggle"' in job, "aria-expanded=" in job, 'localStorage.setItem("jopen"' in page), (True, True, True))
check("the newest video starts open, the others closed, a busy one is always open", "idx === 0 || j.status === \"queued\" || j.status === \"running\"" in page, True)
check("the clips are only drawn when the video is open", "hasClips && open" in job, True)
check("the HD buttons say 720p and 1080p, never the same twice (they do not use the job's quality for the label)", ("All 720p" in job, "All 1080p" in job, "options.quality}p" in job), (True, True, False))
check("a 720p button appears only for clips below 720p, a 1080p button only below 1080p", ("h < 700" in clip, "h < 1000" in clip), (True, True))
check("a clip's buttons sit in their own row so they are never cut off", ('class="clip-act"' in clip, ".clip-act .btn{flex:1 1 0;min-width:0" in page), (True, True))
check("a failed clip gets a short card with the reason, Edit and Try again", ('clip failed' in clip, 'data-act="retryclip"' in clip, "Could not make this clip" in clip), (True, True, True))
check("Try again asks the server to make the clip again", re.search(r'a === "retryclip".*?/clips/\$\{d\.c\}/render', page, re.S) is not None, True)
check("the failed card does not stretch to the height of its neighbours", ".clip.failed{" in page and "align-self:start" in page.split(".clip.failed{", 1)[1][:120], True)
check("cards have a standard size: never wider than 224 px, not taller than 9:14", ("minmax(188px,224px)" in page, "aspect-ratio:9/14" in page), (True, True))
check("the selection bar does not wrap at half the screen", "width:max-content" in page.split("#selbar{", 1)[1][:200], True)
check("every pasted video has its own Options button, the shared one says 'for all'", ("Options for all" in page, "several || mine || it.open" not in page, 'data-act="rowopts"' in page), (True, True, True))
check("the clip dialog keeps its close button in view and does not scroll as a whole", ("#clipdlg{overflow:clip}" in page, ".editor>[data-act=closedlg]" in page, "grid-template-rows:minmax(0,1fr)" in page), (True, True, True))
check("a long checkbox label wraps inside its box", "min-height:36px;padding:6px 13px" in page, True)
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
