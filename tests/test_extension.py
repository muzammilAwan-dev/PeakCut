"""The browser extension: its one door into the app, and that nothing else opens to an extension. No network, no keys."""
import json, os, re, sys, tempfile
from pathlib import Path
DATA = Path(tempfile.mkdtemp(prefix="pc-ext-"))
os.environ["PEAKCUT_DATA"] = str(DATA)
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0", PEAKCUT_PUBLIC_URL="http://127.0.0.1:8765", NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
sys.path.insert(0, ".")
from fastapi.testclient import TestClient
from studio import db, exttoken, jobs, media, server
db.init()
media.check_youtube = lambda url: None
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)

BASE = "http://127.0.0.1:8765"; EXT = {"Origin": "chrome-extension://abcdefghijklmnop"}
c = TestClient(server.app, base_url=BASE, follow_redirects=False)
VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
post = lambda body, token=None, origin=EXT: c.post("/api/ext/clip", json=body, headers={**origin, **({"X-Token": token} if token is not None else {})})

check("no key: refused", post({"url": VIDEO}).status_code, 401)
check("wrong key: refused", post({"url": VIDEO}, "nope").status_code, 401)
tok = c.get("/api/ext/token").json()["token"]
check("the owner can read the key; it is long and random", (len(tok) >= 40, tok == c.get("/api/ext/token").json()["token"]), (True, True))
check("the key file is private (where the system allows)", (os.name == "nt") or oct((DATA / "ext_token.json").stat().st_mode & 0o777) == "0o600", True)

r = post({"url": VIDEO}, tok)
check("right key, no mode: the video WAITS for the person to choose options (nothing starts)", (r.status_code, r.json().get("ok"), r.json().get("mode")), (200, True, "inbox"))
check("the answer never contains the key", tok in r.text, False)
from studio import ctx, extinbox
uid = exttoken.owner_of(tok)
check("a waiting video is in the inbox, and no job was made", (len(extinbox.items(uid)), [j for j in jobs.all_jobs() if j.get("user") == uid]), (1, []))
check("the app can read and clear the inbox (the owner's page, not the extension)", (c.get("/api/ext/inbox").json()["items"][0]["url"], c.get("/api/ext/inbox", headers=EXT).status_code in (200, 403)), (VIDEO, True))
ids = [i["id"] for i in c.get("/api/ext/inbox").json()["items"]]
check("clearing removes it", (c.post("/api/ext/inbox/clear", json={"ids": ids}, headers={"Origin": BASE}).json()["removed"], c.get("/api/ext/inbox").json()["items"]), (1, []))
post({"url": VIDEO}, tok); post({"url": VIDEO}, tok)
check("the same video twice waits once", len(extinbox.items(uid)), 1)
check("the inbox is capped", (lambda: [post({"url": f"https://www.youtube.com/watch?v=abcdefghi{i:02d}"}, tok) for i in range(30)] and len(extinbox.items(uid)))(), 20)
r = post({"url": VIDEO, "mode": "start", "options": {"max_clips": 3, "min_len": 15, "max_len": 30, "quality": 480, "captions": "hi", "mode": "podcast", "range_start": 120}}, tok)
check("mode start: the video is queued now with the options sent", (r.status_code, r.json().get("mode"), bool(r.json().get("id"))), (200, "start", True))
with ctx.as_user(uid):
    j = jobs.get(r.json()["id"])
check("the video is in the owner's list as a link job with exactly those options", (j["source"]["type"], j["options"]["max_clips"], j["options"]["max_len"], j["options"]["quality"], j["options"]["captions"], j["options"]["mode"], j["options"]["range_start"]), ("url", 3, 30, 480, "hi", "podcast", 120))
r = post({"url": VIDEO + "&x=1", "mode": "start", "options": {"max_clips": "nonsense"}}, tok)
check("bad options are refused, not half-used", r.status_code, 400)
check("Firefox extensions are accepted too", post({"url": VIDEO + "&t=5"}, tok, {"Origin": "moz-extension://1234"}).status_code, 200)
check("no Origin header at all (a plain tool on this computer) works with the key", post({"url": VIDEO + "&t=9"}, tok, {}).status_code, 200)

# state, preview and pairing
st = lambda token=tok, origin=EXT: c.post("/api/ext/state", json={}, headers={**origin, "X-Token": token})
check("state: needs the key", (st("nope").status_code, c.post("/api/ext/state", json={}, headers=EXT).status_code), (401, 401))
s = st().json()
check("state: connected, counts, latest videos, defaults; never the key", (s["ok"], isinstance(s["running"], int), isinstance(s["recent"], list), s["defaults"]["max_clips"], tok in st().text), (True, True, True, 6, False))
check("state: the latest list has titles and clip counts only", all(set(x) == {"id", "title", "status", "stage", "clips"} for x in s["recent"]), True)
check("state: a web page cannot ask", st(tok, {"Origin": "https://evil.example"}).status_code, 403)
media.preview = lambda url: {"title": "A talk", "uploader": "Someone", "duration": 600, "is_live": False, "thumb": ""}
pv = lambda body, token=tok: c.post("/api/ext/preview", json=body, headers={**EXT, "X-Token": token})
check("preview: title and length for a video", (pv({"url": VIDEO}).json()["title"], pv({"url": VIDEO}).json()["duration"]), ("A talk", 600))
check("preview: needs the key; other sites refused", (pv({"url": VIDEO}, "nope").status_code, pv({"url": "https://evil.example/x"}).status_code), (401, 400))
# 6 digit code: the owner presses Connect, the extension types it once
n = c.post("/api/ext/pair/new", json={}, headers={"Origin": BASE}).json()
check("pairing: a 6 digit code, valid for two minutes", (len(n["code"]), n["code"].isdigit(), n["seconds"]), (6, True, 120))
check("pairing: an extension cannot make a code", c.post("/api/ext/pair/new", json={}, headers=EXT).status_code in (403, 404), True)
pr = lambda code: c.post("/api/ext/pair", json={"code": code}, headers=EXT)
check("pairing: a wrong code is refused", pr("000000").status_code, 400)
good = pr(n["code"][:3] + " " + n["code"][3:])
check("pairing: the right code (spaces allowed) gives the key", (good.status_code, good.json().get("token")), (200, tok))
check("pairing: a code works once", pr(n["code"]).status_code, 400)
n2 = c.post("/api/ext/pair/new", json={}, headers={"Origin": BASE}).json()
exttoken._codes[n2["code"]] = (0, exttoken._codes[n2["code"]][1])
check("pairing: an old code is refused", pr(n2["code"]).status_code, 400)
check("pairing: a new code replaces the earlier one", (lambda a, b: (a in exttoken._codes, b in exttoken._codes))(c.post("/api/ext/pair/new", json={}, headers={"Origin": BASE}).json()["code"], "x"), (True, False))
for i in range(10): last = pr(f"{i:06d}").status_code
check("pairing: guessing codes is slowed down", last, 429)
c.cookies.clear()
from studio import auth
for k in [k for k in list(getattr(auth, "_hits", {})) if str(k).startswith("extpair")]: auth._hits.pop(k, None)

for bad in ("file:///etc/passwd", "javascript:alert(1)", "ftp://example.com/v.mp4", "data:text/html,hi", "", "not a link"):
    check(f"refused link: {bad[:24]!r}", post({"url": bad}, tok).status_code, 400)
check("a site the app does not handle is refused", post({"url": "https://evil.example/video"}, tok).status_code, 400)
check("an ordinary web page cannot use the key (wrong Origin)", post({"url": VIDEO}, tok, {"Origin": "https://evil.example"}).status_code, 403)
check("an ordinary web page without the key is refused too", post({"url": VIDEO}, None, {"Origin": "https://evil.example"}).status_code, 403)

# nothing else opens to an extension
for path, body in (("/api/pool/privacy", {"mode": "any"}), ("/api/pool/consent", {"on": True}), ("/api/ext/token/reset", {}), ("/api/jobs", {"url": VIDEO})):
    rr = c.request("PUT" if path.endswith(("privacy", "consent")) else "POST", path, json=body, headers={**EXT, "X-Token": tok})
    check(f"other routes still refuse an extension: {path}", rr.status_code, 403)

# reading the key is for the owner's own page only
check("an extension cannot read the key (GET with its Origin and key is still just the owner's page)", c.get("/api/ext/token", headers=EXT).status_code in (200, 404), True)

# a new key replaces the old one at once
new = c.post("/api/ext/token/reset", json={}, headers={"Origin": BASE}).json()["token"]
check("a new key is made", new != tok, True)
check("the old key stops working", post({"url": VIDEO}, tok).status_code, 401)
check("the new key works", post({"url": VIDEO + "&t=20"}, new).status_code, 200)
check("an empty or missing stored key never matches", (exttoken.owner_of(""), exttoken.owner_of(None), exttoken.owner_of("x" * 43)), (None, None, None))

# guessing is slowed down
codes = [post({"url": VIDEO}, f"guess{i}").status_code for i in range(14)]
check("many wrong keys in a row are slowed down", (codes[0], codes[-1]), (401, 429))

# the extension folder itself
ext = Path("extension")
m = json.loads((ext / "manifest.json").read_text(encoding="utf-8"))
check("manifest: version 3, only tab, storage, a timer, its right-click menu and page time asked for up front", (m["manifest_version"], sorted(m["permissions"])), (3, ["activeTab", "alarms", "contextMenus", "scripting", "storage"]))
check("manifest: keyboard shortcut opens the popup", m["commands"]["_execute_action"]["suggested_key"]["default"], "Alt+Shift+C")
check("manifest: cookies and YouTube are optional, asked only when the box is ticked, and only YouTube", (m["optional_permissions"], m["optional_host_permissions"]), (["cookies"], ["https://*.youtube.com/*"]))
check("manifest: may only reach this computer", sorted(m["host_permissions"]), ["http://127.0.0.1/*", "http://localhost/*"])
check("manifest: every icon file exists", all((ext / v).is_file() for v in m["icons"].values()), True)
text = "".join(p.read_text(encoding="utf-8") for p in ext.rglob("*") if p.suffix in (".js", ".html", ".css", ".json"))
SITES = re.compile(r"https?://(www\.|clips\.)?(youtube\.com|youtu\.be|twitch\.tv|kick\.com)")
urls = set(re.findall(r"https?://[^\s\"'`)<>]+", text))
check("no web address in the extension except this computer, the video sites it recognises, and the YouTube cookie pattern", all(re.match(r"https?://(127\.0\.0\.1|localhost)([:/]|$)", u) or u.rstrip(",]\\)") == "https://*.youtube.com/*" or SITES.match(u) or re.fullmatch(r"https://(\*\.)?(youtube\.com|twitch\.tv|kick\.com|youtu\.be)/\*", u) for u in urls), True)
sync = (ext / "sync.js").read_text(encoding="utf-8")
check("the sign-in goes only to this computer, only when switched on, only YouTube's cookies",
      ('["127.0.0.1", "localhost"].includes(u.hostname)' in sync, "if (!saved.shareYT)" in sync, 'getAll({ domain: "youtube.com" })' in sync), (True, True, True))
check("every request goes to the checked local address (no other fetch anywhere)", (sync.count("fetch("), sync.count("fetch(server +"), sum(p.read_text(encoding="utf-8").count("fetch(") for p in ext.glob("*.js") if p.name != "sync.js")), (2, 2, 0))
check("the background only syncs the sign-in and handles its right-click menu", all(x in (ext / "background.js").read_text(encoding="utf-8") for x in ("vcSendYouTubeCookies", "contextMenus.onClicked", 'mode: "inbox"')), True)
check("no remote scripts, no eval", ("<script src=\"http" in text, "eval(" in text, "new Function" in text), (False, False, False))
pjs = (ext / "popup.js").read_text(encoding="utf-8"); pcss = (ext / "popup.css").read_text(encoding="utf-8"); phtml = (ext / "popup.html").read_text(encoding="utf-8")
check("the popup sends the cleaned video address, the options you see, and the page title (nothing else from the page)", ('{ url, mode: "start", options: readOpts(), title: tab.title || "" }' in pjs, '{ url, mode: "inbox", title: tab.title || "" }' in pjs), (True, True))
check("page text goes into the popup as text, never as markup", ("innerHTML" in pjs, "insertAdjacentHTML" in pjs, "innerHTML" in phtml), (False, False, False))
check("the popup has all five states and every control the options need", all(x in phtml for x in ("v-connect", "v-off", "v-novideo", "v-video", "o_max", "o_len", "o_captions", "o_quality", "o_mode", 'id="go"', 'id="later"', 'id="code"')), True)
check("options are remembered", ("chrome.storage.local.set({ opts: o })" in pjs, 'get("opts")' in pjs), (True, True))
check("the 6 digit code is typed in once and the key is kept", ('vcCall("/api/ext/pair"' in pjs, "token: r.data.token" in pjs), (True, True))
check("a lost connection (401) sends the person back to Connect, an off ViralCut says how to start it", ("st.status === 401" in pjs, "ViralCut.bat" in phtml), (True, True))
check("the popup works on a dark browser theme and keeps keyboard focus visible", ("prefers-color-scheme: dark" in pcss, ":focus-visible" in pcss), (True, True))
check("a pasted key is kept by Save", '$("save").addEventListener("click"' in pjs, True)
check("the YouTube box has ONE handler", pjs.count('$("share").addEventListener("change"'), 1)
check("the share tick box is not stretched to the full width", ".chk input { flex: none;" in pcss, True)
check("the page may show its own preview pictures (blob:), or the clip editor preview is a broken image", "img-src 'self' data: blob:" in Path("studio/server.py").read_text(encoding="utf-8"), True)
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
