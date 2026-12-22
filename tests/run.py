"""Run the test suite against a throwaway copy of the app.

    python tests/run.py

Starts ViralCut on a spare port with an empty, temporary data folder, runs the tests against it, then stops it and
deletes the folder. Your real data and your running server are never touched. No AI key is needed: the tests cover accounts, permissions, limits and the queue, not clip quality."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = int(os.environ.get("PEAKCUT_TEST_PORT", "8799"))
BASE = f"http://127.0.0.1:{PORT}"


def main() -> int:
    if sys.version_info >= (3, 14):
        print("NOTE: this Python is very new; some pinned packages may have no ready-made file for it. Run tools/pyenv.py check (or tools\\windows-baseline.bat) to see which Python versions fit and to set one up.")
    data = Path(tempfile.mkdtemp(prefix="peakcut-test-"))
    env = {**os.environ, "PEAKCUT_DATA": str(data), "PEAKCUT_PORT": str(PORT), "PEAKCUT_PUBLIC_URL": BASE,
           "PEAKCUT_HOST": "127.0.0.1", "PEAKCUT_AUTO_RELOAD": "0", "DATABASE_URL": "",
           "PEAKCUT_ACCOUNTS": "1",                   # these tests are about people signing in; tests/test_local.py covers the default
           # nothing outside this machine is contacted: no AI, no email, no Google sign-in
           "PEAKCUT_SMTP_HOST": "", "PEAKCUT_VERIFY_EMAIL": "1",   # the tests cover the confirm-your-email rule
           "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "", "GOOGLE_CLIENT_FILE": "", "PYTHONUNBUFFERED": "1",
           "PEAKCUT_BOOTSTRAP": "0", "PEAKCUT_AI_KEY": "", "PEAKCUT_AI_KEY_FILE": "", "PEAKCUT_AI_MODELS": "",
           "PEAKCUT_UPLOAD_PART_MB": "5", "PEAKCUT_MAX_UPLOAD_MB": "64"}
    log = data / "server.log"
    failed = []
    with log.open("w", encoding="utf-8") as out:
        server = subprocess.Popen([sys.executable, "-m", "studio.server"], cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT)
    try:
        for _ in range(90):
            try:
                urllib.request.urlopen(BASE + "/healthz", timeout=2)
                break
            except Exception:  # noqa: BLE001
                if server.poll() is not None:
                    print(log.read_text(encoding="utf-8", errors="replace")[-2000:])
                    return 1
                time.sleep(1)
        else:
            print("The test server did not start.")
            return 1
        runs = [("permissions", ["tests/test_permissions.py", BASE, str(ROOT), sys.executable]),
                ("abuse and limits", ["tests/test_abuse.py", BASE, str(ROOT)]),
                ("queue under load", ["tests/test_load_queue.py", str(ROOT)]),
                ("deleting and bulk actions", ["tests/test_delete.py"]),
                ("big uploads in pieces", ["tests/test_upload_parts.py", BASE]),
                ("AI services", ["tests/test_ai.py"]),
                ("no sign-in, and the AI key from the dashboard", ["tests/test_local.py"]),
                ("Hindi and Urdu captions in Roman letters", ["tests/test_roman.py"]),
                ("connecting YouTube, Instagram and TikTok", ["tests/test_connect.py"]),
                ("the new-version notice", ["tests/test_updates.py"]),
                ("no limits by default", ["tests/test_limits.py"]),
                ("fetching ffmpeg and Deno (pinned, resumable, offline-safe)", ["tests/test_bootstrap.py"]),
                ("the free AI pool: failover, cooldowns, privacy, repair, loudness-only end", ["tests/test_pool.py"]),
                ("browser extension door and its files", ["tests/test_extension.py"]),
                ("browser extension popup in a real browser, and the app picking up its videos", ["tests/test_extension_ui.py"]),
                ("follow-the-face layout (optional; real-face checks need OpenCV)", ["tests/test_reframe.py"]),
                ("sealed keys", ["tests/test_vault.py"]),
                ("finding release files for the pins list", ["tests/test_fill_pins.py"]),
                ("portable build logic (Python pick, launcher, folder, zip)", ["tests/test_portable.py"]),
                ("clip-quality scoring and the eval command", ["tests/test_eval.py"]),
                ("no-AI fallback from speech and loudness, reading across the join of two parts", ["tests/test_quality.py"]),
                ("answer cache, clip fingerprint, safe output files, stop and supervisor", ["tests/test_pipeline.py"]),
                ("free-pool settings page routes, consent gate and key-save check", ["tests/test_pool_settings.py"]),
                ("log file and finding the models that really work", ["tests/test_discover.py"]),
                ("podcast and stream prompts, trace files, draft then full quality", ["tests/test_draft.py"]),
                ("YouTube bot check: opt-in browser sign-in", ["tests/test_ytaccess.py"]),
                ("model lists in the log and suggested models", ["tests/test_modelhint.py"]),
                ("download a video's transcript and AI log", ["tests/test_tracezip.py"]),
                ("clip editor: preview before saving, one style for all clips", ["tests/test_preview.py"]),
                ("YouTube captions: wait on 429, remember, refuse unreadable languages", ["tests/test_captions429.py"]),
                ("YouTube captions: choose English or Hindi/Urdu track, never a translation", ["tests/test_captionpick.py"]),
                ("Soft clip length: finish the thought, split long moments into parts", ["tests/test_softlen.py"]),
                ("Videos page: show/hide clips, clip rows, failed cards", ["tests/test_ui_videos.py"]),
                ("Clip player: own controls, keyboard, slider", ["tests/test_player.py"]),
                ("Stop really stops: programs, downloads, waits, speech-to-text, the page", ["tests/test_stop.py"]),
                ("Audit fixes (rev31): NaN/Infinity, odd numbers, part past the end, odd ids", ["tests/test_audit.py"]),
                ("Fixes taken over from the original project (rev32): email header, Google link, download errors, file locks", ["tests/test_upstream_fixes.py"]),
                ("YouTube captions refused: other ways, patient waiting, Stop", ["tests/test_captionways.py"]),
                ("Portable launcher: free port, ready check, plain-words failures", ["tests/test_launch.py"]),
                ("Hinglish captions: Hindi in Roman letters, English words as English", ["tests/test_hinglish.py"]),
                ("Whole video or pieces by measured speed; pieces fetched several at once", ["tests/test_fetchplan.py"]),
                ("Captions look like a browser (curl_cffi) and fall back to a plain request", ["tests/test_impersonate.py"]),
                ("What a clip waits for: video download, words, line", ["tests/test_waiting.py"]),
                ("Subtitles the person adds (SRT, VTT, Whisper JSON): parsing, limits, upload, retry", ["tests/test_subs.py"]),
                ("Optional stronger YouTube access: pinned download, separate helper, plugin", ["tests/test_potoken.py"]),
                ("Gemini answering with no text: asked again, then a clear message", ["tests/test_gemini_empty.py"]),
                ("the pack tool (split into small zips, join and check)", ["tests/test_claude_pack.py"]),
                ("finding a Python that fits and building the virtual environment", ["tests/test_pyenv.py"]),
                ("the fork's licence, names, version file and update source", ["tests/test_fork.py"])]
        for name, args in runs:
            print(f"\n=== {name} ===", flush=True)
            r = subprocess.run([sys.executable, *args], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
            lines = (r.stdout + r.stderr).splitlines()
            passed = sum(1 for x in lines if x.startswith("PASS"))
            for x in lines:
                if not x.startswith("PASS") and x.strip():
                    print("  " + x)
            print(f"  {passed} checks passed")
            if r.returncode != 0 or any(x.startswith("FAIL") for x in lines):
                failed.append(name)
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
        shutil.rmtree(data, ignore_errors=True)
    print("\nFAILED: " + ", ".join(failed) if failed else "\nAll tests passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
