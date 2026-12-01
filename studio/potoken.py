"""Optional "stronger YouTube access": a helper that makes YouTube accept ViralCut's downloads and caption requests.

Why: YouTube increasingly wants a small proof-of-origin code (a "PO token") with every request. Without it you see "Sign in to
confirm you're not a bot" or "429 too many requests" for captions. A free helper program can make that code.

How it is kept apart from ViralCut (this is a licence matter, not only a tidy-up):
  * The helper is GPL-3.0-or-later; ViralCut is MIT. So it is NEVER inside ViralCut's zip or repository. It is downloaded only when
    the owner presses "Enable stronger YouTube access", from the helper's own release page, to `data/potoken/` on the owner's computer.
  * Two files come from that one release: the helper PROGRAM (a separate process that ViralCut starts and talks to over
    http://127.0.0.1) and its yt-dlp PLUGIN (a zip that yt-dlp itself loads). ViralCut never imports or copies their code.
  * Both are pinned in `studio/pins.json` ("optional" > "potoken") with an exact address and SHA-256, like ffmpeg. A file whose
    fingerprint differs is thrown away. With no pin filled in, nothing is downloaded (fill it: `python tools/fill_pins.py --only potoken`).

Off until the owner enables it. Everything stays on this computer: the helper listens on 127.0.0.1 only.
"""
import atexit
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import applog, bootstrap, config

LICENSE = "GPL-3.0-or-later"
PIN_KEY = "potoken"
PROVIDER = "bgutil:http"                        # the name the plugin gives its provider inside yt-dlp (UNVERIFIED for the real plugin: shown in the status)
EXT_ARG = "youtubepot-bgutilhttp"               # yt-dlp's name for that provider's settings (from the plugin's own source)
PING_WAIT = 12                                  # seconds the helper may take to start answering
RETRY_AFTER = 60                                # seconds before a helper that failed to start is tried again
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_SHA = re.compile(r"[0-9a-f]{64}")

_lock = threading.RLock()
_proc = None
_port = 0
_failed_until = 0.0
_plugin_ready = False
_hash_ok = ""                                   # the helper file that was checked in this run
_cfg = {"mtime": None, "enabled": False}
_job = {"busy": False, "done": 0, "total": 0, "step": "", "error": ""}
_platform = bootstrap.platform_key               # tests replace this


# ---------------------------------------------------------------- where things are
def root() -> Path:
    return config.DATA_DIR / "potoken"


def server_file(pin_=None) -> Path:
    return root() / "server" / ((pin_ or pin() or {"server": {"name": "bgutil-pot"}})["server"]["name"])


def plugin_file(pin_=None) -> Path:
    return root() / "plugin" / ((pin_ or pin() or {"plugin": {"name": "plugin.zip"}})["plugin"]["name"])


def _settings_file() -> Path:
    return config.DATA_DIR / "potoken.json"


def _marker() -> Path:
    return root() / "installed.json"


# ---------------------------------------------------------------- the pin
def pin():
    """The pinned downloads for this computer, or None when there is no complete, valid pin (then nothing is ever downloaded)."""
    try:
        e = json.loads(bootstrap.pins_path().read_text(encoding="utf-8"))["optional"][PIN_KEY]
        p = e["platforms"][_platform()]
        out = {"version": str(e.get("version") or ""), "repo": str(e.get("repo") or ""), "license": LICENSE}
        for part in ("server", "plugin"):
            x = p[part]
            bootstrap._check_url(x["url"])
            bootstrap._safe_name(x["name"])
            if not _SHA.fullmatch(str(x.get("sha256") or "")):
                return None
            out[part] = {"url": x["url"], "sha256": x["sha256"], "size": int(x.get("size") or 0), "name": x["name"]}
        if not out["plugin"]["name"].endswith(".zip"):
            return None
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError, bootstrap.DownloadError):
        return None


# ---------------------------------------------------------------- the owner's choice
def enabled() -> bool:
    f = _settings_file()
    try:
        m = f.stat().st_mtime_ns
    except OSError:
        _cfg.update(mtime=None, enabled=False)
        return False
    if _cfg["mtime"] != m:
        try:
            _cfg.update(mtime=m, enabled=bool(json.loads(f.read_text(encoding="utf-8")).get("enabled")))
        except (OSError, ValueError, AttributeError):
            _cfg.update(mtime=m, enabled=False)
    return _cfg["enabled"]


def _save(on: bool):
    f = _settings_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"enabled": bool(on)}), encoding="utf-8")
    _cfg["mtime"] = None


def installed(pin_=None) -> bool:
    """Both files are here and were fetched for the pin that is current now."""
    p = pin_ or pin()
    if not p:
        return False
    try:
        m = json.loads(_marker().read_text(encoding="utf-8"))
        return m.get("server") == p["server"]["sha256"] and m.get("plugin") == p["plugin"]["sha256"] and server_file(p).is_file() and plugin_file(p).is_file()
    except (OSError, ValueError, AttributeError):
        return False


# ---------------------------------------------------------------- downloading
def _check_plugin_zip(f: Path):
    """The plugin must be a small zip holding yt-dlp plugin code and nothing that climbs out of its folder."""
    try:
        with zipfile.ZipFile(f) as z:
            names = [i.filename for i in z.infolist() if not i.is_dir()]
            if sum(i.file_size for i in z.infolist()) > 20_000_000:
                raise bootstrap.DownloadError("the plugin file is much bigger than expected")
    except zipfile.BadZipFile:
        names = []
    if (not names or not any(n.startswith("yt_dlp_plugins/") for n in names)
            or any(n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/") or ":" in n.split("/")[0] for n in names)):
        f.unlink(missing_ok=True)
        raise bootstrap.DownloadError("the plugin file is not what was expected, so it was thrown away")


def _install(p: dict):
    done = {"server": 0, "plugin": 0}

    def prog(part):
        def f(d, t):
            done[part] = d
            _job.update(done=sum(done.values()), total=(p["server"]["size"] or t) + (p["plugin"]["size"] or 0))
        return f
    try:
        for part, label in (("server", "the helper program"), ("plugin", "its yt-dlp plugin")):
            _job.update(step=f"Downloading {label}")
            x = p[part]
            dest = server_file(p) if part == "server" else plugin_file(p)
            bootstrap.download(x["url"], dest, x["sha256"], x["size"], prog(part))
            if part == "plugin":
                _check_plugin_zip(dest)
            else:
                try:
                    os.chmod(dest, 0o755)
                except OSError:
                    pass
        _marker().write_text(json.dumps({"server": p["server"]["sha256"], "plugin": p["plugin"]["sha256"], "version": p["version"]}), encoding="utf-8")
        applog.log("potoken.installed", version=p["version"])
        _job.update(error="")
        if enabled():
            _job.update(step="Starting the helper")
            ensure_running()
            attach_plugin()
    except bootstrap.DownloadError as e:
        _job.update(error=str(e))
        applog.log("potoken.install", "warning", why=str(e)[:200])
    except OSError as e:
        _job.update(error="could not save the files (" + (str(e)[:80] or "disk error") + ")")
        applog.log("potoken.install", "warning", why=str(e)[:200])
    finally:
        _job.update(busy=False, step="")


def start_install(wait=False) -> bool:
    """Download the helper in the background. False when one is already being fetched or there is no pin."""
    p = pin()
    with _lock:
        if not p or _job["busy"]:
            return False
        _job.update(busy=True, done=0, total=0, step="Starting", error="")
    t = threading.Thread(target=_install, args=(p,), name="potoken-install", daemon=True)
    t.start()
    if wait:
        t.join()
    return True


def enable(wait=False):
    """The owner pressed "Enable stronger YouTube access". Raises ValueError (a plain message) when it cannot be offered."""
    if not pin():
        raise ValueError("This copy of ViralCut has no checked download address for the helper yet. Run  python tools/fill_pins.py --only potoken  once, "
                         "then restart ViralCut.")
    _save(True)
    applog.log("potoken.enabled")
    if not installed():
        start_install(wait=wait)
        return

    def go():
        ensure_running()
        attach_plugin()
    if wait:
        go()
    else:
        threading.Thread(target=go, daemon=True).start()


def disable():
    _save(False)
    stop()
    applog.log("potoken.disabled")


def remove():
    """Turn it off and delete what was downloaded."""
    disable()
    shutil.rmtree(root(), ignore_errors=True)
    applog.log("potoken.removed")


# ---------------------------------------------------------------- the helper process
def _free_port() -> int:
    for want in (4416, 0):                      # the helper's usual port when free, else any free one
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", want))
                return s.getsockname()[1]
            except OSError:
                continue
    return 0


def _ping(port: int, timeout=2.0):
    """The helper's answer to /ping as a dict, or None."""
    try:
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with op.open(f"http://127.0.0.1:{port}/ping", timeout=timeout) as r:
            v = json.loads(r.read(20_000).decode("utf-8", "replace"))
            return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _log_tail(n=160) -> str:
    try:
        return re.sub(r"\s+", " ", (root() / "server.log").read_text(encoding="utf-8", errors="replace")[-n:]).strip()
    except OSError:
        return ""


def stop():
    global _proc, _port
    with _lock:
        p, _proc, _port = _proc, None, 0
    if p and p.poll() is None:
        try:
            p.terminate()
            p.wait(timeout=5)
        except Exception:  # noqa: BLE001
            try:
                p.kill()
            except Exception:  # noqa: BLE001
                pass


def running() -> bool:
    return bool(_proc and _proc.poll() is None and _port)


def ensure_running() -> str:
    """Start the helper if it is not running. Returns its address on this computer, or "" when it is off, missing or would not start."""
    global _proc, _port, _failed_until, _hash_ok
    if not enabled():
        return ""
    if running():
        return f"http://127.0.0.1:{_port}"
    with _lock:
        if running():
            return f"http://127.0.0.1:{_port}"
        p = pin()
        if not p or not installed(p) or time.time() < _failed_until:
            return ""
        exe = server_file(p)
        if _hash_ok != p["server"]["sha256"]:
            if bootstrap.sha256_file(exe) != p["server"]["sha256"]:      # changed on disk since it was fetched: never run it
                _failed_until = time.time() + 3600
                applog.log("potoken.server", "warning", why="the helper file no longer matches its SHA-256 pin")
                return ""
            _hash_ok = p["server"]["sha256"]
        port = _free_port()
        env = {**os.environ, "TOKEN_TTL": "6", "RUST_LOG": "warn", "CACHE_DIR": str(root() / "cache")}
        try:
            (root() / "cache").mkdir(parents=True, exist_ok=True)
            with open(root() / "server.log", "wb") as log:
                proc = subprocess.Popen([str(exe), "server", "--host", "127.0.0.1", "--port", str(port)], cwd=str(root()), env=env, stdin=subprocess.DEVNULL,
                                        stdout=log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        except OSError as e:
            _failed_until = time.time() + RETRY_AFTER
            applog.log("potoken.server", "warning", why=str(e)[:160])
            return ""
        ping, end = None, time.time() + PING_WAIT
        while time.time() < end and proc.poll() is None:
            ping = _ping(port)
            if ping is not None:
                break
            time.sleep(0.25)
        if ping is None:
            try:
                proc.terminate()
            except OSError:
                pass
            _failed_until = time.time() + RETRY_AFTER
            applog.log("potoken.server", "warning", why="it did not answer", exited=proc.poll() is not None, tail=_log_tail())
            return ""
        _proc, _port = proc, port
        atexit.register(stop)
        applog.log("potoken.server", port=port, version=str(ping.get("version", ""))[:20])
        return f"http://127.0.0.1:{port}"


# ---------------------------------------------------------------- the yt-dlp plugin
def provider_loaded() -> bool:
    try:
        from yt_dlp.extractor.youtube.pot._registry import _pot_providers
        return any(getattr(c, "PROVIDER_NAME", "") == PROVIDER for c in _pot_providers.value.values())
    except Exception:  # noqa: BLE001
        return False


def attach_plugin() -> bool:
    """Let yt-dlp load the downloaded plugin zip from data/potoken/plugin/. Done once per run; works before or after yt-dlp was first used."""
    global _plugin_ready
    if _plugin_ready:
        return True
    p = pin()
    if not p or not installed(p):
        return False
    with _lock:
        if _plugin_ready:
            return True
        try:
            import yt_dlp  # noqa: F401
            from yt_dlp import globals as g, plugins
            d = str(plugin_file(p).parent)
            if d not in g.plugin_dirs.value:
                g.plugin_dirs.value = list(g.plugin_dirs.value) + [d]
            for f in sys.meta_path:
                if isinstance(f, plugins.PluginFinder):
                    f.invalidate_caches()
            plugins.load_all_plugins()
        except Exception as e:  # noqa: BLE001 - a plugin problem must never break downloading
            applog.log("potoken.plugin", "warning", why=str(e)[:200])
            return False
        _plugin_ready = True
    ok = provider_loaded()
    applog.log("potoken.plugin", "info" if ok else "warning", loaded=ok)
    return True


def opts() -> dict:
    """The yt-dlp options that switch the helper on, or {} while it is off, missing or not running. Cheap when it is off."""
    if not enabled():
        return {}
    base = ensure_running()
    if not base or not attach_plugin():
        return {}
    return {"extractor_args": {EXT_ARG: {"base_url": [base]}}}


# ---------------------------------------------------------------- what the settings page shows
def state() -> dict:
    p = pin()
    inst = installed(p)
    on = enabled()
    note = ""
    if not p:
        note = "Not available in this copy yet: its download address is not pinned. Run  python tools/fill_pins.py --only potoken  once and restart."
    elif _job["error"]:
        note = "The download failed: " + _job["error"]
    elif on and inst and not running() and time.time() < _failed_until:
        note = "The helper did not start. " + (_log_tail() or "See the log.")
    elif on and inst and running() and _plugin_ready and not provider_loaded():
        note = "The helper runs, but yt-dlp did not recognise the downloaded plugin. See the log."
    pct = int(100 * _job["done"] / _job["total"]) if _job["total"] else 0
    return {"available": bool(p), "enabled": on, "installed": inst, "running": running(), "plugin_loaded": provider_loaded() if _plugin_ready else False,
            "busy": _job["busy"], "step": _job["step"], "percent": min(100, pct), "version": (p or {}).get("version", ""), "license": LICENSE,
            "repo": (p or {}).get("repo", ""), "note": note}
