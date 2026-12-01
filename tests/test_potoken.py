"""Optional "stronger YouTube access": the helper is never in ViralCut, is downloaded only on request from a pinned, hash-checked address,
runs as a separate program on 127.0.0.1, and its yt-dlp plugin is loaded by yt-dlp itself. A pretend release site, a pretend helper
program and a pretend plugin are used: no network, no real helper."""
import hashlib, http.server, io, json, os, shutil, stat, sys, tempfile, threading, time, zipfile
from pathlib import Path
DATA = Path(tempfile.mkdtemp(prefix="pc-pot-"))
os.environ["PEAKCUT_DATA"] = str(DATA)
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0", PEAKCUT_PUBLIC_URL="http://127.0.0.1:8765",
                  NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
os.environ.pop("PEAKCUT_PINS_FILE", None)
sys.path.insert(0, "."); sys.path.insert(0, "tools")
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:240]}")); ok or fails.append(n)

from studio import bootstrap, config, potoken

# ---- as shipped: nothing is pinned, so nothing can be downloaded
shipped = json.loads(Path("studio/pins.json").read_text(encoding="utf-8"))
check("the shipped pins file lists the helper but holds no address or fingerprint yet (nothing can be fetched until the owner pins it)",
      all(v == "" for p in shipped["optional"]["potoken"]["platforms"]["win64"].values() for k, v in p.items() if k in ("url", "sha256")), True)
potoken._platform = lambda: "win64"
check("shipped: not available, and enabling says what to do", (potoken.pin(), potoken.state()["available"], potoken.opts()), (None, False, {}))
try: potoken.enable(); r = "enabled"
except ValueError as e: r = "fill_pins.py --only potoken" in str(e)
check("shipped: pressing the button gives a plain message, never a download", r, True)
check("the helper's licence is stated and it is not inside the repository", (potoken.LICENSE, [str(p) for p in Path(".").rglob("bgutil*") if ".git" not in p.parts]), ("GPL-3.0-or-later", []))

# ---- a pretend release site, helper and plugin
HELPER = f'''#!{sys.executable}
import http.server, json, os, sys
a = sys.argv[1:]
open("argv.txt", "w").write(" ".join(a) + "|" + os.environ.get("TOKEN_TTL", "") + "|" + os.environ.get("CACHE_DIR", ""))
if a[0] != "server" or "--host" not in a: sys.exit(3)
host, port = a[a.index("--host") + 1], int(a[a.index("--port") + 1])
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def do_GET(self):
        b = json.dumps({{"server_uptime": 1, "version": "0.0.0-test"}}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
http.server.HTTPServer((host, port), H).serve_forever()
'''.encode()
DEAD = f"#!{sys.executable}\nimport sys\nprint('cannot start')\nsys.exit(1)\n".encode()
PLUGIN_SRC = '''
from yt_dlp.extractor.youtube.pot.provider import PoTokenProvider, register_provider, register_preference
@register_provider
class BgUtilHTTPPTP(PoTokenProvider):
    PROVIDER_NAME = "bgutil:http"
    BUG_REPORT_LOCATION = "test"
    _SUPPORTED_CONTEXTS = ()
    _SUPPORTED_CLIENTS = ()
    def is_available(self): return False
    def _real_request_pot(self, request): raise NotImplementedError
@register_preference(BgUtilHTTPPTP)
def pref(provider, request): return 1
'''
def zipped(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in files.items(): z.writestr(n, d)
    return b.getvalue()
PLUGIN = zipped({"yt_dlp_plugins/extractor/getpot_testbg.py": PLUGIN_SRC})
site = {"/helper.exe": HELPER, "/plugin.zip": PLUGIN, "/dead.exe": DEAD, "/evil.zip": zipped({"yt_dlp_plugins/../../evil.py": "x"}), "/notplugin.zip": zipped({"readme.txt": "hi"})}
hits = []
class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        hits.append(self.path); b = site.get(self.path)
        if b is None: self.send_response(404); self.end_headers(); return
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site); threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_address[1]}"
sha = lambda b: hashlib.sha256(b).hexdigest()
pins_file = DATA / "pins.json"
def write_pins(server="/helper.exe", plugin="/plugin.zip", server_sha=None, plugin_sha=None, server_url=None):
    srv_b, plg_b = site[server], site[plugin]
    pins_file.write_text(json.dumps({"schema": 1, "tools": {}, "optional": {"potoken": {"version": "9.9.9", "repo": "https://example.test/h", "platforms": {"testplat": {
        "server": {"name": "bgutil-pot.exe", "url": server_url or BASE + server, "sha256": server_sha or sha(srv_b), "size": len(srv_b)},
        "plugin": {"name": "helper-plugin.zip", "url": BASE + plugin, "sha256": plugin_sha or sha(plg_b), "size": len(plg_b)}}}}}}), encoding="utf-8")
    os.environ["PEAKCUT_PINS_FILE"] = str(pins_file)
potoken._platform = lambda: "testplat"
def reset():
    potoken.stop(); potoken._failed_until = 0.0; potoken._hash_ok = ""; potoken._job.update(busy=False, done=0, total=0, step="", error="")
    shutil.rmtree(potoken.root(), ignore_errors=True); (config.DATA_DIR / "potoken.json").unlink(missing_ok=True); potoken._cfg["mtime"] = None; hits.clear()

# ---- the pin is checked before anything is fetched
write_pins()
check("a good pin is read", (potoken.pin() or {}).get("version"), "9.9.9")
for label, kw in (("a plain http address from the internet", {"server_url": "http://example.com/h.exe"}), ("a bad fingerprint", {"server_sha": "xyz"}), ("an empty fingerprint", {"plugin_sha": "0" * 63})):
    write_pins(**kw); check(f"a pin with {label} is refused", potoken.pin(), None)
write_pins()
check("off by default: nothing downloaded, nothing started, no yt-dlp option", (potoken.enabled(), potoken.opts(), hits, potoken.running()), (False, {}, [], False))

# ---- pressing the button: download, check, store
reset(); write_pins()
potoken.enable(wait=True)
st = potoken.state()
check("enable downloads both files, checks them and stores them under data/potoken/", (potoken.installed(), potoken.server_file().is_file(), potoken.plugin_file().is_file(), st["error"] if "error" in st else "", st["note"]), (True, True, True, "", ""))
check("both came from the pinned addresses, once each", sorted(hits), ["/helper.exe", "/plugin.zip"])
check("they are inside the data folder (the user's own computer), not the app folder", str(potoken.root()).startswith(str(DATA)), True)
check("the helper program is made runnable", bool(potoken.server_file().stat().st_mode & stat.S_IXUSR) or os.name == "nt", True)
check("the switch is on and the helper runs on this computer only", (potoken.enabled(), potoken.running(), st["license"]), (True, True, "GPL-3.0-or-later"))
base = potoken.ensure_running()
check("it answers on 127.0.0.1", (base.startswith("http://127.0.0.1:"), potoken._ping(int(base.rsplit(":", 1)[1]))["version"]), (True, "0.0.0-test"))
argv, ttl, cache = (potoken.root() / "argv.txt").read_text().split("|")
check("it was started as a separate program, bound to 127.0.0.1 only, with its cache inside data/potoken", (argv.startswith("server --host 127.0.0.1 --port "), ttl, cache.startswith(str(potoken.root()))), (True, "6", True))
o = potoken.opts()
check("yt-dlp is told where it is (the plugin's own setting name)", o, {"extractor_args": {"youtubepot-bgutilhttp": {"base_url": [base]}}})
check("yt-dlp loaded the plugin from the downloaded zip", potoken.provider_loaded(), True)
check("the status page can see all of it", (potoken.state()["running"], potoken.state()["plugin_loaded"], potoken.state()["installed"]), (True, True, True))
from studio import media
check("media passes the option on to every yt-dlp session", "potoken.opts()" in Path("studio/media.py").read_text(encoding="utf-8"), True)
check("a second enable downloads nothing more", (potoken.enable(wait=True), len(hits)), (None, 2))

# ---- tampering and failures
pid1 = potoken._proc.pid
potoken.stop(); potoken._hash_ok = ""
potoken.server_file().write_bytes(HELPER + b"\n# changed\n")
check("a helper file that no longer matches its fingerprint is never run", (potoken.ensure_running(), potoken.opts(), potoken.running()), ("", {}, False))
reset(); write_pins(server_sha="a" * 64)
potoken.enable(wait=True)
check("a download that does not match its fingerprint is thrown away", (potoken.installed(), potoken.server_file().exists(), "does not match" in potoken.state()["note"]), (False, False, True))
check("and nothing runs", (potoken.running(), potoken.opts()), (False, {}))
reset(); site["/p.zip"] = site["/evil.zip"]; write_pins(plugin="/p.zip")
potoken.enable(wait=True)
check("a plugin zip that climbs out of its folder is refused and deleted", (potoken.installed(), potoken.plugin_file().exists(), "not what was expected" in potoken.state()["note"]), (False, False, True))
reset(); write_pins(plugin="/notplugin.zip")
potoken.enable(wait=True)
check("a zip with no yt-dlp plugin in it is refused", (potoken.installed(), "not what was expected" in potoken.state()["note"]), (False, True))
reset(); write_pins(server="/dead.exe")
potoken.enable(wait=True); potoken._failed_until = 0
t0 = time.time(); r = potoken.ensure_running()
check("a helper that cannot start is given up on: no address, no yt-dlp option, no long wait", (r, potoken.opts(), time.time() - t0 < potoken.PING_WAIT), ("", {}, True))
check("and the page says so, with what the helper printed", ("did not start" in potoken.state()["note"], "cannot start" in potoken.state()["note"]), (True, True))
check("it is not retried at once on every download", (potoken.ensure_running(), potoken._failed_until > time.time()), ("", True))

# ---- turning it off and removing it
reset(); write_pins()
potoken.enable(wait=True)
potoken.disable()
check("turning it off stops the helper and yt-dlp stops being told about it", (potoken.enabled(), potoken.running(), potoken.opts(), potoken.installed()), (False, False, {}, True))
potoken.enable(wait=True)
check("turning it on again needs no new download", (potoken.running(), len(hits)), (True, 2))
potoken.remove()
check("removing deletes the downloaded files and switches it off", (potoken.root().exists(), potoken.enabled(), potoken.installed(), potoken.running()), (False, False, False, False))

# ---- the routes (owner only)
from fastapi.testclient import TestClient
from studio import db, server
db.init()
H = {"Origin": "http://127.0.0.1:8765"}
c = TestClient(server.app, base_url="http://127.0.0.1:8765", follow_redirects=False)
reset(); write_pins()
j = c.get("/api/potoken").json()
check("the page can read the status", (j["available"], j["enabled"], j["installed"], j["license"]), (True, False, False, "GPL-3.0-or-later"))
r = c.post("/api/potoken/enable", json={}, headers=H)
for _ in range(60):
    j = c.get("/api/potoken").json()
    if not j["busy"] and j["installed"]: break
    time.sleep(0.25)
check("the button downloads in the background and then it is on", (r.status_code, j["installed"], j["enabled"], j["running"]), (200, True, True, True))
check("turn off", (c.post("/api/potoken/disable", json={}, headers=H).json()["enabled"], potoken.running()), (False, False))
check("remove", (c.delete("/api/potoken", headers=H).json()["installed"], potoken.root().exists()), (False, False))
os.environ["PEAKCUT_PINS_FILE"] = str(DATA / "none.json")
r = c.post("/api/potoken/enable", json={}, headers=H)
check("with nothing pinned the button is refused with a plain message", (r.status_code, "fill_pins" in r.json().get("detail", "")), (400, True))
log = (DATA / "logs" / "viralcut.log").read_text(encoding="utf-8") if (DATA / "logs" / "viralcut.log").exists() else ""
check("it is all in the activity log", all(k in log for k in ("potoken.installed", "potoken.server", "potoken.enabled", "potoken.disabled")), True)

# ---- the pins tool: finding and measuring the release files (a pretend GitHub)
import fill_pins as fp
SH = "c" * 64
def asset(n, digest=None): return {"name": n, "browser_download_url": f"https://github.com/x/{n}", **({"digest": digest} if digest else {})}
rels = [{"tag_name": "v0.7.0", "draft": True, "assets": [asset(fp.POT_SERVER), asset(fp.POT_PLUGIN)]},
        {"tag_name": "v0.6.9", "assets": [asset("bgutil-pot-linux-x86_64")]},
        {"tag_name": "v0.6.3", "assets": [asset(fp.POT_SERVER, "sha256:" + SH), asset(fp.POT_PLUGIN), asset(fp.POT_PLUGIN + ".sha256")]}]
ver, found = fp.find_potoken(lambda u: rels, lambda u: "d" * 64 + "  " + fp.POT_PLUGIN + "\n")
check("the newest full release with both files wins; a draft is skipped; the publisher's fingerprints are used (digest or checksum file)",
      (ver, found["server"][1], found["plugin"][1], found["server"][0].endswith(fp.POT_SERVER)), ("0.6.3", SH, "d" * 64, True))
try: fp.find_potoken(lambda u: rels[1:2], lambda u: ""); r = "found"
except RuntimeError as e: r = "bgutil-pot-linux-x86_64" in str(e)
check("when the names differ it says which files the release has (no guessing)", r, True)
pf = DATA / "pins2.json"; pf.write_text(Path("studio/pins.json").read_text(encoding="utf-8"), encoding="utf-8")
meas = {"https://github.com/x/" + fp.POT_SERVER: (SH, 1234, b"MZ\x90\x00"), "https://github.com/x/" + fp.POT_PLUGIN: ("d" * 64, 99, b"PK\x03\x04")}
fp.pin_potoken(ver, found, pf, lambda u: meas[u])
w = json.loads(pf.read_text(encoding="utf-8"))["optional"]["potoken"]
check("the measured addresses and fingerprints are written next to the ffmpeg and Deno pins, which are left alone",
      (w["version"], w["platforms"]["win64"]["server"]["sha256"], w["platforms"]["win64"]["plugin"]["size"], json.loads(pf.read_text(encoding="utf-8"))["tools"] == shipped["tools"]), ("0.6.3", SH, 99, True))
before = pf.read_text(encoding="utf-8")
meas2 = dict(meas); meas2["https://github.com/x/" + fp.POT_SERVER] = ("e" * 64, 1234, b"MZ")
try: fp.pin_potoken(ver, found, pf, lambda u: meas2[u]); r = "written"
except RuntimeError as e: r = "publisher says" in str(e)
check("a download that differs from the publisher's fingerprint writes nothing", (r, pf.read_text(encoding="utf-8") == before), (True, True))
meas3 = dict(meas); meas3["https://github.com/x/" + fp.POT_PLUGIN] = ("d" * 64, 99, b"<htm")
try: fp.pin_potoken(ver, found, pf, lambda u: meas3[u]); r = "written"
except RuntimeError as e: r = "not a zip" in str(e)
check("a plugin that is not a zip writes nothing", (r, pf.read_text(encoding="utf-8") == before), (True, True))
check("a plain run of the pins tool never touches the helper", "potoken" not in fp.FINDERS, True)
potoken.stop()
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
