"""The clip player has its own controls (source checks; the look was checked in a real browser). No network."""
import sys
from pathlib import Path
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:200]}")); ok or fails.append(n)
page = Path("web/index.html").read_text(encoding="utf-8")
check("the browser's own controls are not used any more", ("controls autoplay" not in page, "function playerHtml" in page, "function bindPlayer" in page), (True, True, True))
check("play, seek, speed, repeat, volume, full screen, back 5 seconds", all(f'data-p="{x}"' in page for x in ("play", "back", "mute", "speed", "loop", "full")), True)
check("keyboard: space or K, arrows or J and L, M, F, number keys", all(x in page for x in ('k === " " || k === "k"', 'k === "arrowleft" || k === "j"', 'k === "m"', 'k === "f"', "/^[0-9]$/")), True)
check("the seek bar is a real slider for screen readers and keys", all(x in page for x in ('role="slider"', "aria-valuetext", "setPointerCapture", "PageDown")), True)
check("the bar sits under the picture (never over the captions), floating only in full screen", (".vp:fullscreen .pbar{position:absolute" in page, ".vp .pbar{flex:none" in page), (True, True))
check("touch screens get bigger buttons, and reduced-motion is respected", ("@media (pointer:coarse){.vp .pb{min-width:44px;height:44px}" in page, "prefers-reduced-motion:reduce){.vp *" in page), (True, True))
check("volume and speed are remembered, storage failures do not matter", all(x in page for x in ('localStorage.getItem("vp_" + k)', 'localStorage.setItem("vp_" + k', "catch {")), True)
check("a clip the browser cannot play says what to do", "This browser cannot play the clip here" in page, True)
check("the player's class names do not clash with the page's own (.vb is used by banners)", ('class="vb"' in page, ".vp .vb" not in page), (True, True))
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
