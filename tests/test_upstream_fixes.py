"""Fixes taken over from the project this one was forked from (rev32). Each was reproduced in our code first. No network."""
import os, sys, tempfile, time
from pathlib import Path
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-up-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="1", PEAKCUT_BOOTSTRAP="0")
sys.path.insert(0, ".")
fails = []


def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:240]}")); ok or fails.append(n)


from studio import auth, db, mailer, media, safe
db.init()

# ---- 1. an email address that would become several in a mail header is refused at sign-up
for bad in ("a,victim@gmail.com", "x;victim@gmail.com", "x<victim@gmail.com", 'a"b@example.com', "a(b)@example.com", "a\\b@example.com", "a b@example.com", "a@b@example.com"):
    check(f"sign-up refuses {bad!r}", bool(auth.EMAIL_RE.match(bad)), False)
for good in ("ok.name+tag@example.com", "a_b-c@sub.example.co.uk", "UPPER@Example.COM", "x@y.io"):
    check(f"sign-up still accepts {good!r}", bool(auth.EMAIL_RE.match(good)), True)

# ---- 2. and the mailer itself sends to exactly one address, whatever reaches it
sent = []
class _T:
    def __init__(self, target=None, **kw): sent.append(target)
    def start(self): pass
mailer.ready = lambda: True
mailer.threading.Thread = _T
for bad in ("a,victim@gmail.com", "a@x.com,b@y.com", "A <a@x.com>", "a@x.com;b@y.com"):
    sent.clear()
    check(f"mailer refuses to send to {bad!r}", (mailer.send(bad, "s", "t", "i", "b", "http://l", "o"), len(sent)), (False, 0))
sent.clear()
check("mailer still sends to one plain address", (mailer.send("one@example.com", "s", "t", "i", "b", "http://l", "o"), len(sent)), (True, 1))

# ---- 3. Google sign-in: the Google identity decides who someone is, the email only finds an old password account
import httpx
def _google(sub, email):
    class R:
        def __init__(s, d, code=200): s._d, s.status_code = d, code
        def json(s): return s._d
    httpx.post = lambda *a, **k: R({"access_token": "t"})
    httpx.get = lambda *a, **k: R({"email": email, "email_verified": True, "sub": sub, "name": "N"})
    auth._states["st"] = (time.time(), "/app")
    return auth.google_finish("code", "st")
auth.save_photo = lambda *a, **k: None
os.environ["PEAKCUT_GOOGLE_CLIENT_ID"] = "x"
u1, _, _ = _google("sub-A", "owner@example.com")
check("first Google sign-in creates the account", u1.email, "owner@example.com")
u1b, _, _ = _google("sub-A", "owner@example.com")
check("the same Google identity signs in to the same account", u1b.id, u1.id)
try:
    _google("sub-B", "owner@example.com"); got = "signed in"
except auth.AuthError as e:
    got = "refused" if "different Google account" in str(e) else str(e)
check("a different Google identity with the same email is refused", got, "refused")
# an older password account for an email is still taken over by its Google owner (and its password dropped)
pw_user, _ = auth._create("old@example.com", "Old", password_hash="x")
u3, _, _ = _google("sub-C", "old@example.com")
check("a password account is linked to its first Google identity", u3.id, pw_user.id)

# ---- 4. download errors are said in plain words
mk = lambda st: -(0xF8 | ord(st[0]) << 8 | ord(st[1]) << 16 | ord(st[2]) << 24)       # FFmpeg's AVERROR_HTTP_* (libavutil/error.h)
for st, word in (("403", "403"), ("404", "404"), ("429", "429"), ("401", "401"), ("503", "5xx")):
    for code in (mk(st), mk(st) & 0xFFFFFFFF):
        check(f"ffmpeg exit code {code} reads as error {word}", f"error {word}" in safe.friendly(f"ffmpeg exited with code {code}"), True)
check("yt-dlp's 'HTTP Error 429' reads as plain words", "too many downloads" in safe.friendly("ERROR: unable to download video data: HTTP Error 429: Too Many Requests"), True)
check("developer note and prefix are removed", safe.friendly("ERROR: [youtube] abc123: Video unavailable. This video is private; please report this issue on https://github.com/yt-dlp/yt-dlp/issues"), "Video unavailable. This video is private")
check("colour codes still removed", safe.friendly("\x1b[0;31mERROR:\x1b[0m boom"), "boom")
check("'no video formats' is explained", "didn't hand over" in safe.friendly("ERROR: [twitch:stream] x: No video formats found!"), True)
check("an unknown ffmpeg code is left as it is", "ffmpeg exited with code -1" in safe.friendly("ffmpeg exited with code -1"), True)
check("server paths are still hidden", "[file]" in safe.friendly(r"cannot open C:\Users\me\data\a.mp4 now"), True)

# ---- 5. Windows can lock a just-finished file for a moment: yt-dlp is told to wait and retry (its default is 3 tries)
check("downloads retry a locked file 10 times", media._ydl({}).params.get("file_access_retries"), 10)

print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
