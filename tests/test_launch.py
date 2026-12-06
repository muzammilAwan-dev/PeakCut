"""The portable launcher's logic: free port, waiting for readiness, plain-words failures, the files it writes. No network, no Windows."""
import http.server, os, socket, sys, tempfile, threading
from pathlib import Path
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-launch-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0")
sys.path.insert(0, "."); sys.path.insert(0, "tools")
fails = []
def check(n, got, want=True):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:240]}")); ok or fails.append(n)
from studio import launch
import build_portable as bp

s = socket.socket(); s.bind(("127.0.0.1", 0)); busy = s.getsockname()[1]; s.listen(1)
check("a busy port is skipped, the next free one is used", launch.pick_port(busy) in range(busy + 1, busy + launch.TRIES), True)
check("a free port is kept", launch.pick_port(busy, busy=lambda p: False), busy)
try: launch.pick_port(busy, busy=lambda p: True); res = "found"
except RuntimeError as e: res = "none" if "No free port" in str(e) else str(e)
check("nothing free: says so in words", res, "none")
s.close()

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ok = self.path == "/healthz"
        self.send_response(200 if ok else 404); self.end_headers(); self.wfile.write(b'{"ok":true}' if ok else b"")
    def log_message(self, *a): pass
srv = http.server.HTTPServer(("127.0.0.1", 0), H); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
check("a ViralCut answering /healthz is recognised", launch.answers(port), True)
check("another program on a port is not taken for ViralCut", launch.answers(busy), False)
class P:
    def __init__(self, code=None): self.c = code
    def poll(self): return self.c
check("wait: ready when it answers", launch.wait_ready(port, P(), timeout=3, tick=0.05), True)
check("wait: gives up at once when the server stopped", launch.wait_ready(busy, P(3), timeout=3, tick=0.05), False)
check("wait: gives up after the time limit", launch.wait_ready(busy, P(), timeout=0.3, tick=0.05), False)

said = []
code = launch.run([sys.executable, "-c", "raise SystemExit(3)"], busy, said.append, open_browser=False, timeout=5)
check("a server that stops while starting: its code is returned and the message explains", (code, any("stopped while starting" in x for x in said), any("another program" in x for x in said)), (3, True, True))
said.clear()
check("already running: no second copy, exit 0", (launch.run([sys.executable, "-c", "pass"], port, said.append, open_browser=False), any("already running" in x for x in said)), (0, True))
lf = Path(tempfile.mkdtemp()) / "l.log"; lf.write_text("\n".join(f"line {i}" for i in range(30)))
check("the last lines of the log are shown", launch.last_lines(lf, 3), "line 27\nline 28\nline 29")

bat = bp.launcher_text("ViralCut", "VIRALCUT")
check("the portable launcher runs the launcher module, with data and tools beside it", all(x in bat for x in ("studio.launch", 'VIRALCUT_DATA=%~dp0data', 'VIRALCUT_BIN_DIR=%~dp0bin')), True)
check("and is plain ASCII", bat.isascii(), True)
rd = bp.readme_text("ViralCut")
check("READ ME FIRST: unblock tip, first-start downloads, where files live, how to update", all(x in rd for x in ("Unblock", "speech model", '"data" folder', "To update")), True)
check("READ ME FIRST is plain ASCII with Windows paths intact", (rd.isascii(), "D:\\ViralCut" in rd, "data\\logs\\viralcut.log" in rd), (True, True, True))
mk = Path("tools/make-portable.bat").read_bytes()
check("make-portable.bat has Windows line endings and is ASCII", (b"\r\n" in mk, mk.isascii(), b"build_portable.py" in mk), (True, True, True))
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
