"""What the portable launcher runs (python -m studio.launch): start ViralCut, wait until it really answers, open the browser.

For people who just want to use the app: it picks a free port when 8765 is taken, opens the page only when it is ready (not after a
guess), says in plain words when something went wrong and where to look, and fetches the speech model in the background the first time.
The server itself is still `python -m studio.server`; nothing here changes how it works."""
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

BASE_PORT = 8765
TRIES = 11


def _busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def answers(port: int, timeout=1.5) -> bool:
    """True when something on this port answers like ViralCut does."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=timeout) as r:
            return r.status == 200 and b'"ok"' in r.read(200)
    except Exception:  # noqa: BLE001 - not there, or not ours
        return False


def pick_port(want: int = BASE_PORT, busy=_busy) -> int:
    """The wanted port if it is free, else the next free one."""
    for p in range(want, want + TRIES):
        if not busy(p):
            return p
    raise RuntimeError(f"No free port between {want} and {want + TRIES - 1}. Close other programs and try again.")


def wait_ready(port: int, proc, timeout=240, check=answers, tick=0.5) -> bool:
    """Waits until the server answers. False when it stopped by itself or took too long."""
    end = time.time() + timeout
    while time.time() < end:
        if proc.poll() is not None:
            return False
        if check(port):
            return True
        time.sleep(tick)
    return False


def last_lines(path: Path, n=12) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
    except OSError:
        return ""


def _fetch_model(say):
    def go():
        try:
            subprocess.run([sys.executable, "-m", "studio.fetch_model"], check=False)
        except OSError:
            say("(The speech model could not be fetched. Videos that have YouTube captions still work.)")
    threading.Thread(target=go, daemon=True).start()


def run(cmd, port, say=print, open_browser=True, log_file: Path | None = None, model=None, env=None, timeout=240) -> int:
    """Start the server command, wait for it, open the browser, and stay until it stops. Returns the exit code."""
    if answers(port):
        say(f"ViralCut is already running. Opening it: http://127.0.0.1:{port}")
        if open_browser:
            webbrowser.open(f"http://127.0.0.1:{port}")
        return 0
    say("Starting ViralCut. The first start can take a minute.")
    proc = subprocess.Popen(cmd, env=env)
    try:
        if not wait_ready(port, proc, timeout):
            if proc.poll() is None:
                proc.terminate()
                say("\nViralCut did not become ready in time. Close this window and open it again. If it keeps happening, send the file\n"
                    "data\\logs\\viralcut.log to whoever gave you this program.")
                return 1
            say(f"\nViralCut stopped while starting (code {proc.returncode}).")
            tail = last_lines(log_file) if log_file else ""
            if tail:
                say("The last lines of data\\logs\\viralcut.log:\n" + tail)
            say("A common cause is another program (or an older ViralCut window) still using it. Close those and try again.")
            return proc.returncode or 1
        url = f"http://127.0.0.1:{port}"
        say(f"\nViralCut is ready: {url}\nKeep this window open while you use it. Close it to stop ViralCut.\n")
        if open_browser:
            webbrowser.open(url)
        if model:
            model(say)
        proc.wait()
        return proc.returncode or 0
    except KeyboardInterrupt:
        proc.terminate()
        return 0


def main(argv=None) -> int:
    from . import config, transcribe          # after the settings are read, so data and bin folders are the portable ones
    want = int(os.environ.get("VIRALCUT_PORT") or os.environ.get("PEAKCUT_PORT") or BASE_PORT)
    try:
        port = want if answers(want) else pick_port(want)
    except RuntimeError as e:
        print(str(e))
        return 1
    if port != want and not answers(want):
        print(f"Port {want} is in use by another program, so ViralCut uses {port}.")
    env = dict(os.environ, PEAKCUT_PORT=str(port), VIRALCUT_PORT=str(port))
    env.pop("PEAKCUT_PUBLIC_URL", None)
    model = None
    if not transcribe.model_ready() and os.environ.get("VIRALCUT_SKIP_MODEL") != "1":
        def model(say):
            say("Getting the speech model in the background (one time, about 500 MB). You can already use ViralCut;\n"
                "it is only needed for videos that have no YouTube captions.")
            _fetch_model(say)
    return run([sys.executable, "-m", "studio.server"], port, open_browser=os.environ.get("VIRALCUT_NO_BROWSER") != "1",
               log_file=config.DATA_DIR / "logs" / "viralcut.log", model=model, env=env)


if __name__ == "__main__":
    sys.exit(main())
