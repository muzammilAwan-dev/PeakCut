"""The extension popup in a real browser against the real app, and the app picking up what the extension sends.
Page detection is checked by node (tests/test_extension_urls.js). Needs Chromium (Playwright); skipped if it is missing."""
import json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
DATA = Path(tempfile.mkdtemp(prefix="pc-extui-"))
os.environ.update(PEAKCUT_DATA=str(DATA), DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0", NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)

r = subprocess.run(["node", "tests/test_extension_urls.js"], capture_output=True, text=True)
check("page detection: video pages yes; channel, search, playlist, look-alike sites, odd schemes no", r.stdout.strip().endswith("ALL PASSED"), True)
if r.returncode: print(r.stdout)
if os.environ.get("PW_PATH"):        # where Playwright lives, if it is not in this Python (added last, so this Python's packages win)
    sys.path.append(os.environ["PW_PATH"])
try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("SKIP browser checks (Playwright not installed)"); print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)

import httpx, uvicorn
from studio import ctx, db, exttoken, extinbox, jobs, media, server
db.init()
media.check_youtube = lambda url: None
media.preview = lambda url: {"title": "A long talk about money", "uploader": "Some Channel", "duration": 5400, "is_live": False, "thumb": ""}
media.info = lambda url, *a, **k: {"kind": "video", "title": "A long talk about money", "uploader": "Some Channel", "duration": 5400, "is_live": False, "thumbnail": ""}
jobs.create = (lambda real: lambda *a, **k: real(*a, **{**k, "enqueue": False}))(jobs.create)      # no real download in a test
PORT = 8798; BASE = f"http://127.0.0.1:{PORT}"
srv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=srv.run, daemon=True).start()
for _ in range(60):
    try: httpx.get(BASE + "/healthz", timeout=1); break
    except Exception: time.sleep(0.25)
H = {"Origin": BASE}
VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1&t=90"
STUB = """
(() => {
  const mem = {}; window.__log = [];
  const get = k => Array.isArray(k) ? Object.fromEntries(k.filter(x => x in mem).map(x => [x, mem[x]])) : typeof k === "string" ? (k in mem ? {[k]: mem[k]} : {}) : {...mem};
  window.chrome = { storage: { local: { get: async k => get(k), set: async o => { Object.assign(mem, o); }, remove: async k => { delete mem[k]; } } },
    tabs: { query: async q => q.url ? [] : [{ id: 7, url: window.__tabUrl, title: window.__tabTitle }], create: async o => { window.__log.push(["create", o.url]); }, update: async () => {} },
    windows: { update: async () => {} }, scripting: { executeScript: async () => [{ result: window.__at }] },
    permissions: { request: async () => true, remove: async () => true, contains: async () => false }, cookies: { getAll: async () => [] },
    alarms: { create() {} } };
  window.close = () => window.__log.push(["close"]);
})();"""
POPUP = (Path("extension") / "popup.html").resolve().as_uri()
SHOTS = os.environ.get("SHOTS")

with sync_playwright() as p:
    b = p.chromium.launch(args=["--no-proxy-server", "--disable-web-security"])
    def popup(tab_url, tab_title="A long talk about money - YouTube", srv_url=BASE, token=None, at=95, opts=None):
        pg = b.new_page(viewport={"width": 372, "height": 640}, device_scale_factor=2)
        errs = []; pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
        pg.add_init_script(STUB + f"window.__tabUrl={json.dumps(tab_url)};window.__tabTitle={json.dumps(tab_title)};window.__at={at};")
        pg.add_init_script(f"chrome.storage.local.set({json.dumps(dict(server=srv_url, **({'token': token} if token else {}), **({'opts': opts} if opts else {})))});")
        pg.goto(POPUP); pg.wait_for_timeout(1200)
        pg._errs = errs
        return pg
    vis = lambda pg: [i for i in ("v-connect", "v-off", "v-novideo", "v-video") if pg.is_visible("#" + i)]

    # 1. not connected: type the 6 digits
    pg = popup(VIDEO)
    check("not connected: asks for the 6 digits, says so in the corner", (vis(pg), pg.inner_text("#status")), (["v-connect"], "Not connected"))
    if SHOTS: pg.screenshot(path=f"{SHOTS}/ext-connect.png")
    pg.fill("#code", "123456"); pg.wait_for_timeout(900)
    check("a wrong code: plain-words message, still on the connect screen", ("wrong" in pg.inner_text("#msg"), vis(pg)), (True, ["v-connect"]))
    code = httpx.post(BASE + "/api/ext/pair/new", json={}, headers=H).json()["code"]
    pg.fill("#code", ""); pg.type("#code", code, delay=40); pg.wait_for_timeout(2000)
    check("the right code connects at once (no button press needed) and shows the video", (vis(pg), pg.inner_text("#status")), (["v-video"], "Connected"))
    check("the video card shows the real title, channel and length", (pg.inner_text("#vtitle"), pg.inner_text("#vsub")), ("A long talk about money", "Some Channel · 1:30:00"))
    check("options start from the app's defaults", (pg.input_value("#o_max"), pg.input_value("#o_len"), pg.input_value("#o_quality"), pg.input_value("#o_captions")), ("6", "15-60", "720", "en"))
    check("'only from here on' is offered when you are well into the video", (pg.is_visible("#fromrow"), pg.inner_text("#fromat")), (True, "1:35"))
    if SHOTS: pg.screenshot(path=f"{SHOTS}/ext-video.png")
    token = pg.evaluate("chrome.storage.local.get('token').then(x => x.token)")
    uid = exttoken.owner_of(token)
    check("the key was stored in the extension and is the real one", bool(uid), True)

    # 2. choose options, make clips now
    pg.select_option("#o_max", "3"); pg.select_option("#o_len", "15-30"); pg.select_option("#o_captions", "hi"); pg.select_option("#o_quality", "480"); pg.select_option("#o_mode", "podcast"); pg.check("#from")
    pg.click("#go"); pg.wait_for_timeout(1500)
    check("make clips: says it started", "Started" in pg.inner_text("#msg"), True)
    js = [j for j in jobs.all_jobs() if j["user"] == uid]
    o = js[0]["options"] if js else {}
    check("one video started, with the video address cleaned (no list or time) and exactly the chosen options",
          (len(js), js[0]["source"]["url"] if js else "", o.get("max_clips"), o.get("max_len"), o.get("captions"), o.get("quality"), o.get("mode"), o.get("range_start")),
          (1, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", 3, 30, "hi", 480, "podcast", 95))
    check("the list of latest videos shows it", pg.is_visible("#recent") and pg.locator("#rlist li").count() >= 1, True)
    if SHOTS: pg.screenshot(path=f"{SHOTS}/ext-started.png")
    pg.close()

    # 3. the options are remembered next time
    pg = popup(VIDEO, token=token, opts={"max": "10", "len": "30-90", "captions": "hi", "quality": "1080", "mode": "podcast"})
    check("remembered options come back", (pg.input_value("#o_max"), pg.input_value("#o_len"), pg.input_value("#o_quality")), ("10", "30-90", "1080"))
    # 4. choose more options in the app: the link waits, nothing starts, the app opens
    before = len(jobs.all_jobs())
    pg.click("#later"); pg.wait_for_timeout(1000)
    check("choose more options: waits in the app's list, no job started, the app is opened", (len(extinbox.items(uid)), len(jobs.all_jobs()) - before, ["create", BASE + "/app"] in pg.evaluate("window.__log")), (1, 0, True))
    pg.close()

    # 5. other pages and states
    pg = popup("https://www.youtube.com/", "YouTube", token=token)
    check("a page that is not a video: says to open one", (vis(pg), "Open a video" in pg.inner_text("#v-novideo")), (["v-novideo"], True))
    pg.close()
    pg = popup(VIDEO, srv_url="http://127.0.0.1:8797", token=token)
    check("ViralCut not running: says how to start it, offers Try again", (vis(pg), pg.inner_text("#status"), pg.is_visible("#retry")), (["v-off"], "ViralCut is off", True))
    if SHOTS: pg.screenshot(path=f"{SHOTS}/ext-off.png")
    pg.close()
    pg = popup(VIDEO, token="not-the-key")
    check("a key that was replaced: back to Connect with a plain message", (vis(pg), "again" in pg.inner_text("#msg")), (["v-connect"], True))
    pg.close()
    pg = popup(VIDEO, token=token, at=10)
    check("'only from here on' is hidden near the start", pg.is_visible("#fromrow"), False)
    check("no script errors in any popup state", pg._errs, [])
    pg.close()

    # 6. the app picks up what waits for options (no clicking in the extension)
    extinbox.clear_all = None
    extinbox.add(uid, "https://www.youtube.com/watch?v=abcdefghijk", "Another video")
    ap = b.new_page(viewport={"width": 1280, "height": 800})
    aerr = []; ap.on("pageerror", lambda e: aerr.append(str(e)))
    ap.goto(BASE + "/app"); ap.wait_for_timeout(4000)
    body = ap.inner_text("body")
    check("the app puts the waiting video in the Home box and does NOT start it", ("Make clips" in body, "A long talk about money" in body, len(extinbox.items(uid))), (True, True, 0))
    check("nothing started by itself", len([j for j in jobs.all_jobs() if "abcdefghijk" in str(j.get("source"))]), 0)
    if SHOTS: ap.screenshot(path=f"{SHOTS}/ext-app.png")
    # Settings: Connect shows a code
    ap.keyboard.press("Escape"); ap.wait_for_timeout(500); ap.evaluate("go('settings', 'ext')"); ap.wait_for_timeout(2000)
    if SHOTS: ap.screenshot(path=f"{SHOTS}/ext-settings.png")
    ap.click("[data-act=extconnect]", timeout=5000); ap.wait_for_timeout(900)
    shown = ap.inner_text("#ext_code").replace(" ", "")
    check("Settings: Connect shows a 6 digit code that the extension can use", (len(shown), shown.isdigit(), exttoken.redeem(shown) is not None), (6, True, True))
    check("no script errors in the app", aerr, [])
    b.close()
srv.should_exit = True
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
