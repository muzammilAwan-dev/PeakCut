"""Fills studio/pins.json for you: finds the newest dated ffmpeg release and the newest Deno release on GitHub, takes the
publisher's fingerprint from the release, downloads each file once and writes the entry (tools/make_pins.py does the
download and the check). Run it on a computer with internet, look at what it prints, then commit studio/pins.json.

    python tools/fill_pins.py [--yes] [--only ffmpeg|deno|potoken]

`--only potoken` pins the optional "stronger YouTube access" helper (a GPL program, so it is never put in the zip: ViralCut downloads
it to the user's computer only when the button is pressed). It is never part of a plain run.

Without a publisher fingerprint it stops unless you pass --yes (the fingerprint is then simply what was downloaded).
ffmpeg is the GPL build because the app needs the x264 encoder. It is downloaded to the user's own computer on first
start; it is never put inside the app's zip."""
import argparse
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def api(url):
    req = urllib.request.Request(url, headers={"User-Agent": "fill-pins", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def text(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "fill-pins"}), timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def _sha_from(body: str, filename: str) -> str:
    for line in body.splitlines():
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
        if m and m.group(2).split("/")[-1] == filename:
            return m.group(1).lower()
    return ""


def find_ffmpeg(get_json=api, get_text=text):
    """(url, release name, publisher sha256 or '') of the newest dated BtbN build for Windows 64-bit (GPL)."""
    for rel in get_json("https://api.github.com/repos/BtbN/FFmpeg-Builds/releases?per_page=30"):
        if not str(rel.get("tag_name", "")).startswith("autobuild-"):
            continue
        assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
        name = next((n for n in assets if re.fullmatch(r"ffmpeg-N-\d+-g[0-9a-f]+-win64-gpl\.zip", n)), None)
        if name:
            sums = assets.get("checksums.sha256")
            return assets[name], rel["tag_name"], _sha_from(get_text(sums), name) if sums else ""
    raise RuntimeError("no dated ffmpeg release with a win64-gpl zip was found on BtbN/FFmpeg-Builds")


def find_deno(get_json=api, get_text=text):
    rel = get_json("https://api.github.com/repos/denoland/deno/releases/latest")
    name = "deno-x86_64-pc-windows-msvc.zip"
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    if name not in assets:
        raise RuntimeError(f"{name} is not in the newest Deno release")
    sums = assets.get(name + ".sha256sum")
    sha = ""
    if sums:
        body = get_text(sums).strip()
        sha = (re.match(r"^([0-9a-fA-F]{64})", body).group(1).lower() if re.match(r"^[0-9a-fA-F]{64}", body) else _sha_from(body, name))
    return assets[name], str(rel.get("tag_name", "")).lstrip("v"), sha


FINDERS = {"ffmpeg": find_ffmpeg, "deno": find_deno}

# ---- the optional helper (not in FINDERS: a plain run does not touch it). The two file names are from the project's own
# documentation; if a release names them differently, find_potoken says what it saw instead of guessing.
POT_REPO = "jim60105/bgutil-ytdlp-pot-provider-rs"
POT_SERVER = "bgutil-pot-windows-x86_64.exe"
POT_PLUGIN = "bgutil-ytdlp-pot-provider-rs.zip"
SUM_FILES = ("{n}.sha256", "{n}.sha256sum", "SHA256SUMS", "sha256sums.txt", "checksums.txt", "checksums.sha256")


def _publisher_sha(asset: dict, assets: dict, get_text) -> str:
    """The publisher's fingerprint for one file: the 'digest' GitHub shows, else a checksum file in the release, else ''."""
    d = str(asset.get("digest") or "")
    if d.startswith("sha256:") and re.fullmatch(r"[0-9a-f]{64}", d[7:]):
        return d[7:]
    for pat in SUM_FILES:
        a = assets.get(pat.format(n=asset["name"]))
        if a:
            body = get_text(a["browser_download_url"]).strip()
            m = re.match(r"^([0-9a-fA-F]{64})(\s|$)", body)
            return m.group(1).lower() if m and "\n" not in body else _sha_from(body, asset["name"])
    return ""


def find_potoken(get_json=api, get_text=text):
    """(version, {"server": (url, publisher sha or ''), "plugin": (url, sha or '')}) from the newest full release that holds both files."""
    seen = []
    for rel in get_json(f"https://api.github.com/repos/{POT_REPO}/releases?per_page=10"):
        if rel.get("draft") or rel.get("prerelease"):
            continue
        assets = {a["name"]: a for a in rel.get("assets", []) if a.get("name")}
        if POT_SERVER in assets and POT_PLUGIN in assets:
            out = {part: (assets[n]["browser_download_url"], _publisher_sha(assets[n], assets, get_text)) for part, n in (("server", POT_SERVER), ("plugin", POT_PLUGIN))}
            return str(rel.get("tag_name", "")).lstrip("v"), out
        seen = seen or sorted(assets)
    raise RuntimeError(f"no release of {POT_REPO} has both {POT_SERVER} and {POT_PLUGIN} (the newest has: {', '.join(seen[:12]) or 'nothing'})")


def fetch_file(url: str):
    """(sha256, size, first bytes of the file) of a download, streamed (never kept)."""
    import hashlib
    sys.path.insert(0, str(HERE.parent))
    from studio import bootstrap as b
    b._check_url(url)
    h, n, head = hashlib.sha256(), 0, b""
    with urllib.request.build_opener(b._SafeRedirects).open(urllib.request.Request(url, headers={"User-Agent": "fill-pins"}), timeout=60) as r:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            head = head or chunk[:4]
            h.update(chunk)
            n += len(chunk)
            print(f"\r  {n / 1048576:.1f} MB", end="", flush=True)
    print()
    return h.hexdigest(), n, head


def pin_potoken(version, found, pins_file, fetch=fetch_file, platform="win64") -> None:
    """Measure both files and write them into the pins file. Raises RuntimeError (nothing written) on any mismatch."""
    got = {}
    for part, (url, sha) in found.items():
        digest, size, head = fetch(url)
        if sha and sha != digest:
            raise RuntimeError(f"NOT WRITTEN: the {part} download is {digest}, the publisher says {sha}")
        if part == "plugin" and head[:2] != b"PK":
            raise RuntimeError("NOT WRITTEN: the plugin file is not a zip")
        if part == "server" and head[:2] != b"MZ":
            raise RuntimeError("NOT WRITTEN: the helper program is not a Windows program")
        got[part] = {"url": url, "sha256": digest, "size": size}
    data = json.loads(Path(pins_file).read_text(encoding="utf-8"))
    entry = data["optional"]["potoken"]
    entry["version"] = version
    for part, v in got.items():
        entry["platforms"][platform][part].update(v)
    Path(pins_file).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _potoken_main(yes: bool, find=None, fetch=None, pins_file=HERE.parent / "studio" / "pins.json") -> int:
    try:
        version, found = (find or find_potoken)()
    except (RuntimeError, OSError, ValueError, KeyError) as e:
        print(f"potoken: could not find a release ({e}).")
        return 1
    print(f"potoken: {version}  (GPL-3.0-or-later; downloaded by the user's ViralCut only on request, never bundled)")
    for part, (url, sha) in found.items():
        print(f"  {part}: {url}\n    publisher fingerprint: {sha or 'none published'}")
    if not all(sha for _, sha in found.values()) and not yes:
        print("  No fingerprint from the publisher for every file; run again with --yes to pin what is downloaded.")
        return 1
    try:
        pin_potoken(version, found, pins_file, fetch or fetch_file)
    except (RuntimeError, OSError, ValueError) as e:
        print(f"potoken: {e}")
        return 1
    print("Done. Commit studio/pins.json.")
    return 0


def main(argv=None, finders=None, runner=subprocess.run) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--only", choices=sorted(FINDERS) + ["potoken"])
    a = ap.parse_args(argv)
    if a.only == "potoken":
        return _potoken_main(a.yes)
    for tool, find in (finders or FINDERS).items():
        if a.only and tool != a.only:
            continue
        try:
            url, version, sha = find()
        except (RuntimeError, OSError, ValueError, KeyError) as e:
            print(f"{tool}: could not find a release ({e}). Use tools/make_pins.py by hand.")
            return 1
        print(f"{tool}: {version}\n  {url}\n  publisher fingerprint: {sha or 'none published'}")
        if not sha and not a.yes:
            print("  No fingerprint from the publisher; run again with --yes to pin what is downloaded.")
            return 1
        cmd = [sys.executable, str(HERE / "make_pins.py"), tool, url, "--version", version] + (["--sha256", sha] if sha else [])
        if runner(cmd).returncode != 0:
            print(f"{tool}: not pinned.")
            return 1
    print("Done. Commit studio/pins.json.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
