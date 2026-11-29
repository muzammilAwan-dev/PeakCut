"""The clip editor: a picture of the edit before it is saved, and one style for every clip. Real ffmpeg, no network."""
import os, subprocess, sys, tempfile
from pathlib import Path
DATA = Path(tempfile.mkdtemp(prefix="pc-pv-"))
os.environ["PEAKCUT_DATA"] = str(DATA)
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0", NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
sys.path.insert(0, ".")
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)

from fastapi.testclient import TestClient
from studio import auth, db, jobs, render, server
db.init()
c = TestClient(server.app, base_url="http://127.0.0.1:8765", follow_redirects=False)
H = {"Origin": "http://127.0.0.1:8765"}
uid = auth.local_user().id
d = DATA / "j1"; d.mkdir()
src = d / "src.mp4"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=20", "-f", "lavfi", "-i", "sine=frequency=300:duration=20",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)], check=True)
words = [{"w": w, "s": 2.0 + i * 0.4, "e": 2.35 + i * 0.4} for i, w in enumerate("this is the part that people will remember for years".split())]
import json
(d / "words.json").write_text(json.dumps(words), encoding="utf-8")
def clip(i, status="done"):
    return {"id": f"clip0{i}", "start": 1.0, "end": 9.0, "hook": "WAIT FOR IT", "style": "bounce", "layout": "blur", "status": status, "version": 1,
            "title": "t", "description": "", "hashtags": [], "score": 70, "file": f"clip0{i}.mp4", "cover": f"clip0{i}.jpg"}
JID = "20261129-pvpv0001"
jobs._jobs[JID] = {"id": JID, "user": uid, "kind": "video", "dir": str(d), "status": "done", "source_path": str(src), "duration": 20, "width": 640, "height": 360,
                   "clips": [clip(1), clip(2), clip(3, "rendering")], "source": {"type": "file"}, "options": dict(jobs.DEFAULTS), "creator": None, "title": "T"}
URL = f"/api/jobs/{JID}/clips/clip01/preview"

r = c.post(URL, json={}, headers=H)
check("a preview is a JPEG picture", (r.status_code, r.content[:3]), (200, b"\xff\xd8\xff"))
base = r.content
neon = c.post(URL, json={"style": next(k for k in render.STYLES if k != "bounce")}, headers=H).content
check("another caption style gives another picture", neon != base, True)
check("so does another layout", c.post(URL, json={"layout": "crop"}, headers=H).content != base, True)
check("and other big text", c.post(URL, json={"hook": "NOBODY TELLS YOU THIS"}, headers=H).content != base, True)
check("face layout is shown (centred) instead of failing", c.post(URL, json={"layout": "face"}, headers=H).status_code, 200)
check("nothing is changed by looking: the saved clip is as it was", (jobs._jobs[JID]["clips"][0]["style"], jobs._jobs[JID]["clips"][0]["status"]), ("bounce", "done"))
check("bad times are refused plainly", c.post(URL, json={"start": 5, "end": 6}, headers=H).status_code, 400)
check("a made-up style falls back to the default, it does not break", c.post(URL, json={"style": "<script>"}, headers=H).content == base, True)
check("an unknown clip is not found", c.post(f"/api/jobs/{JID}/clips/clip99/preview", json={}, headers=H).status_code, 404)
check("someone else's video is not found", c.post("/api/jobs/20261129-nope0000/clips/clip01/preview", json={}, headers=H).status_code, 404)

# one style for every clip
queued = []
orig = jobs._q.put
jobs._q.put = lambda item: queued.append(item)
other = next(k for k in render.STYLES if k != "bounce")
r = c.post(f"/api/jobs/{JID}/restyle", json={"style": other, "layout": "crop", "except": "clip01"}, headers=H)
check("the other finished clips are queued, not the one skipped or the busy one", (r.status_code, r.json()["queued"], [q[2] for q in queued]), (200, 1, ["clip02"]))
check("they now carry the new look", (jobs._jobs[JID]["clips"][1]["style"], jobs._jobs[JID]["clips"][1]["layout"]), (other, "crop"))
check("a style that does not exist is refused", c.post(f"/api/jobs/{JID}/restyle", json={"style": "x", "layout": "crop"}, headers=H).status_code, 400)
jobs._q.put = orig
print("ALL PASSED" if not fails else f"{len(fails)} failed: {fails}")
sys.exit(1 if fails else 0)
