# Release test (Windows, owner)

Do in order. Stop at the first failure and send the text of the error.

1. **Install the update:** extract the zip over the repo. `git status` should show only expected files.
2. **Suite:** `python tests/run.py > baseline-windows.txt`. Expect every file to pass. Send the file back.
3. **Pins:** `python tools/fill_pins.py`, then check `studio/pins.json` has hashes for ffmpeg and Deno. Commit it.
4. **Optional face test:** `pip install -r requirements-optional.txt`, then `python tests/run.py` again (the face checks switch on).
5. **Dev run:** `python -m studio.server`, open http://127.0.0.1:8765. Title must say ViralCut.
6. **Free pool:** Settings, Free AI pool. Paste one free key (e.g. Groq or Gemini), tick consent, press Test. Expect a green row and a "JSON mode" note. Send a screenshot if any row is red.
7. **Real video:** add a short stream (10 to 20 min). Make clips. Check: clips start and end at sentences, Stop button works, Undo restores the previous edit, the face layout (if installed) follows the speaker.
8. **No-AI path:** remove the keys, run the same video again. Clips must still appear (loudness fallback).
9. **Portable:** `python tools/build_portable.py`. Unzip the result on a clean folder (or another PC), double-click `ViralCut.bat`. First start downloads ffmpeg; the dashboard must open.
10. **Extension:** Chrome or Edge, `chrome://extensions`, Developer mode, Load unpacked, pick `extension/`. Copy the key from Settings, Browser extension into the popup. Open any video page, press Clip this. A job must appear.
11. **Keys sealed:** open `data/pool.json`; saved keys should start with `dpapi:`.
12. **YouTube access:** run `.venv\Scripts\python.exe tools\yt_check.py` (add a video link of your own as an argument if you like) and keep `yt-check.txt`. Then Settings, YouTube access, choose Automatic, press Test; expect a green line. Make clips from a YouTube link that has captions: `data\logs\viralcut.log` must show `youtube.captions.used`.
13. **Extension sign-in (Chrome/Edge):** load `extension/` again (version 0.2.0), open its popup, tick the YouTube box, allow. In ViralCut, Settings, YouTube access: pick Automatic, Save; the line "Sign-in from the browser extension: received ..." must appear. Press Test. `data\logs\viralcut.log` must show `youtube.cookies.received` (never a value). Then Forget removes it.
14. **Logs:** press Find models / Find working models and check `pool.discover.models` and `ai.models` list everything the service offers. Make clips from a video and press "Transcript and AI log" on its row.
15. **Clip editor:** open a clip, change Caption style: within a second or two a picture appears with the new style and a "Back to the clip" link. Tick "all the other clips" and press Save and re-make: every clip changes. Press Settings on a video row before Make clips: style, layout, quality, part of the video are there.
16. **Captions on a repeat:** make clips from the same YouTube link twice; the second time `youtube.captions.cached` is in the log. A Hindi link with blocked captions stops with a plain message.
17. **Eval (optional):** follow `docs/EVAL.md` with 3 to 5 videos you picked by hand.

Known not built: Hindi/Urdu speech model (S6d), yt-dlp nightly updater (S1b), AI candidate pre-scoring.
14. **Caption language:** in the composer pick English, then Hindi or Urdu, and make clips from a Hindi video with YouTube captions and an English one. `data\logs\viralcut.log` shows `youtube.captions.found` (tracks, `chose=`), `will_try` and `youtube.captions.used`. A video that YouTube reports as the wrong language must still work when you choose the right one.
15. **Stronger YouTube access:** run `.venv\Scripts\python.exe tools\fill_pins.py --only potoken` (prints the two files; add `--yes` if no publisher fingerprint), commit `studio/pins.json`, restart. Settings, YouTube access, press "Enable stronger YouTube access": it must download, then say the helper is running and the plugin loaded. `data\potoken\server.log` shows why if not. Then Test YouTube now and make clips from a link that used to answer 429 or the bot check.
16. **Remake in 1080p:** make clips from a link in the default (draft) mode, tick the clips you like, press **Make 1080p** on the bar at the bottom (or on one clip). Each one is fetched again and made sharper; `data\logs\viralcut.log` shows `job.final` and `job.final.piece height=1080`. The clip editor preview must show a picture, not a broken icon. In the extension popup the Save button must be visible; paste the key, press Save, "Saved." appears and Clip this video turns on.
17. **Soft clip length:** make clips from a 30+ minute podcast with Shortest 15 and Longest 60. No clip should end mid-sentence; some may run up to about 75 s. A long story shows up as "(Part 1/2)", "(Part 2/2)" clips that follow each other, with hook "PART 2" on the later part.
18. **Speed of a long video:** make clips from a 50-60 minute YouTube link in the default (draft) mode. `data\logs\viralcut.log` should show `media.download kind=whole` (MB, seconds, mb_per_s) once, and no `kind=piece` lines; the first clip should finish soon after the AI. Compare with the 531 s of 2026-12-04. Ten minutes after the last clip, `asr.released` appears and the Python memory in Task Manager drops by about 1 GB.
19. **Videos page:** the arrow on each video hides or shows its clips and is remembered after a reload. A failed clip is a small card with Try again. No button is cut off at 1920 and at 1280 px wide. The clip dialog shows the whole picture and its close button. Paste two links: each row has Own settings; with one link there is only Options.
