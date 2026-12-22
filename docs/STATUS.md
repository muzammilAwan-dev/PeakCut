# Status (update at the end of every slice)

Branch: `develop`. Last updated: 2026-11-19 (everything that can be built and tested offline is built; the real-test list is `docs/RELEASE_TEST.md`).

| Slice | Scope (short) | State |
| --- | --- | --- |
| Task 1 | Audit (`docs/AUDIT.md`) | done |
| S0 | Fork hygiene, branding, CI, VERSION, update check | done (Windows suite green) |
| S1 | Engine bootstrap: ffmpeg, Deno | built; pins filled (2026-11-26); first-run fetch not yet tried |
| S1b | yt-dlp nightly + daily check | **not built** (needs internet to verify; yt-dlp is pinned in `requirements.txt`) |
| S2 | Pool backend | done (Windows green) |
| S2b | Pool settings tab, consent dialog, key-save check | **built**, checked in a real browser; real providers UNVERIFIED |
| S3 | Portable build + launcher | **built, never run**: `python tools/build_portable.py` on Windows |
| S4 | Answer cache, clip fingerprint, safe output, Stop button, supervisor | **built**, tested with real ffmpeg |
| S5 | Eval harness (`tools/eval.py`) | built; needs a labelled set (`docs/EVAL.md`) |
| S6 | Quality: speech+loudness fallback, 60 s overlap between parts | built; candidate pre-scoring for the AI **not built** (needs eval data first) |
| S6d | Hindi/Urdu speech model | **not built**: needs a second speech model with word timings, which cannot be checked offline. Roman-letter captions already exist |
| S6e | Undo one edit | built (one step, swaps with the edit). Review queue not built |
| S6f | Follow-the-face layout | built, optional (`requirements-optional.txt`), real face test passes with OpenCV |
| S6b | Optional extras | not built |
| S7 | Key vault (Windows DPAPI) | built; real Windows sealing UNVERIFIED |
| S8 | Browser extension "Clip this" | built; never loaded into a real browser |
| S9 | Activity log + "Find working models" | **built** (sandbox-tested incl. real browser); real providers UNVERIFIED |
| S10 | Trace files, podcast/stream modes, per-video settings, draft-then-full-quality | **built** (real ffmpeg tests, real-browser check); real YouTube download of sections UNVERIFIED |
| S11 | YouTube access (bot check) + caption logging | **built** (key-free tests); real YouTube, Chrome/Edge cookie reading on Windows, and the PO-token provider UNVERIFIED / not built; owner runs `tools/yt_check.py` |
| S12 | Extension sends YouTube sign-in; model lists logged + known-good models; trace zip; ASR/clip timing logs | **built** (key-free tests, real-browser check of the settings tab); extension never loaded in a real Chrome; real cookie refresh UNVERIFIED |
| S13 | Captions on 429 (retry, cache, unreadable-language stop); one block with captions; clip preview + restyle all; per-video style/layout/quality/range | **built** (key-free tests + real-browser check of the dialog); real YouTube 429 behaviour and Hindi/Urdu speech (S6d) UNVERIFIED / not built |
| S14 | Caption language switch (English default, Hindi or Urdu, or as spoken; global/creator/per-video; picks the person's captions, then YouTube's original speech-to-text, never a machine translation); optional "Enable stronger YouTube access" (PO-token helper downloaded on request, pinned + SHA-256, separate process, plugin loaded by yt-dlp) | **built** (key-free tests, real-browser check of the page); the helper and its plugin have NEVER run for real: pin not filled, asset names, `--host/--port` flags, plugin zip layout UNVERIFIED |
| S-Brand | Name ViralCut, new logos, `VIRALCUT_*` settings | done (the GitHub repository name is unchanged) |
| Release | Clean-VM test | **owner**: follow `docs/RELEASE_TEST.md` |

Sandbox suite: all passed. Windows suite 2026-11-26: all passed except 2 key-file checks that did not expect Windows key sealing (test fixed in rev 12).

## Baseline
**First Windows attempt (2026-11-17): did not run.** The machine has Python 3.14.6; `pip install -r requirements.txt` failed on numpy 2.2.6 (no 3.14 wheel, no C compiler). Fix: `tools\windows-baseline.bat` now finds a Python that fits (or offers to install one) by itself, so just run it again. ffmpeg was found at `C:\ffmpeg\bin`.

**Windows baseline (2026-11-18, Win 11, Python 3.13.17 picked by `tools/pyenv.py`): all 16 test files pass, exit 0** (after fixing two Windows-only bugs in `tools/claude_pack.py` / its test). Only a harmless starlette warning (`httpx2`).

**Sandbox, real suite (2026-11-18, Linux, Python 3.13, wheels from `claude-pack`):** `python tests/run.py` -> 16 files, 510 checks, **all passed**, no skips. This includes `tests/test_ai.py` and the server half of `tests/test_updates.py`, previously unrun. Warning only: starlette says `httpx` in `TestClient` is deprecated (prefers `httpx2`); harmless now.


## Open questions for the owner
- Trademark and domain check for ViralCut.
- Path of the extracted FuseClip reference folder (kept outside the repo; never opened).

## Known UNVERIFIED (resolve by experiment before relying on them)
- `studio/pins.json` filled 2026-11-26 on Windows (`tools/fill_pins.py`): ffmpeg autobuild-2026-11-25-12-41 (hash matches the publisher's), Deno 2.9.8 (no publisher hash; trusted on first download). Not yet used by a real first-run fetch.
- The pool catalog (`studio/providers.default.json`): every limit, model id, context size and data-terms statement was copied from PLAN section 4.1 and not re-checked; Cloudflare's OpenAI-compatible path, model id and context size are guesses flagged inside the file.
- A first-run on a clean Windows machine: does the background fetch finish before the first job needs ffmpeg? (`bootstrap.wait()` exists; no job calls it yet. S3.)
- CI (`.github/workflows/ci.yml`) has never run on GitHub; Linux may need ffmpeg installed.
- `yt-dlp-ejs` present and Deno found on PATH in a clean venv (S1, first step).
- Whisper large-v3-turbo speed on 4 cores and its peak RAM (S6d benchmark).
- YouTube auto-captions available for Urdu (live check).
- Live clipping real-time factor on a 4-core machine (D19).
- Free-provider JSON quality on Hindi and Urdu transcripts (S5 eval).
- Whether unsigned downloads trigger Windows warnings (decide before public release).
- sherpa-onnx native packaging on a clean Windows machine (S3 gate).
- Every free provider: limits, model ids, the check request (`GET /models` and the 3 JSON-mode tries) and Cloudflare's path.
- `tools/build_portable.py` and `tools/fill_pins.py` on Windows (asset names of the BtbN and Deno releases are assumed from memory).
- Windows key sealing (`studio/vault.py`); moving `data/` to another computer asks for keys again.
- Browser extension in a real Chrome or Edge; with sign-in switched on (`PEAKCUT_ACCOUNTS=1`) the extension door is untested.
- Follow-the-face quality on real streams (the built-in detector sees front-facing faces only).
- A stuck video is stopped after 20 minutes without any change; a clip being cut at that moment finishes first.
- Stronger YouTube access (S14): `tools/fill_pins.py --only potoken` finds both release files (names `bgutil-pot-windows-x86_64.exe`, `bgutil-ytdlp-pot-provider-rs.zip` come from the project's docs, not seen); the server's `server --host 127.0.0.1 --port N` flags and `/ping`; that its plugin zip holds `yt_dlp_plugins/` and registers `bgutil:http`; that YouTube then accepts the downloads and captions. Settings shows what yt-dlp actually loaded.
- English chosen while YouTube's page says another language: trusted (own English model runs). Shows in the log as `youtube.captions.language_note`.
- rev30: (1) Stop really stops: per-video `ctx.Scope` kills ffmpeg (`studio/proc.py`), ends yt-dlp downloads (`_stop_hook`), speech-to-text, AI waits and caption waits; the page shows "Stopping..." at once and "Stop now"; a worker that does not react is bypassed after 12 s; leftovers of a failed video (whole-video download) end with it; closing the app stops everything and running videos resume on the next start. (2) YouTube caption refusals (HTTP 429): the same track is asked through other clients (`CAPTION_CLIENTS`), then signed in if the owner allowed it, the first waits are shorter (3, 8 s), and the video waits twice (45 s, 2 min, with a countdown) before it stops and offers "Add subtitles". UNVERIFIED: whether any other client delivers the track on the owner's connection (YouTube cannot be reached from the build machine; the log lines `youtube.captions.skip client=` and `youtube.captions.other_way` will say), the stop of YouTube's piece-by-piece (DASH) and section downloads (only a plain file download was tried), the look of "Stopping..."/"Stop now" on a real running video.
- rev31 (bug audit; only reproduced bugs): (1) a subtitle JSON with NaN/Infinity/1e999 times made the upload answer HTTP 500 and stored non-JSON; now such times are skipped (`studio/subs.py`), times are capped, a BOM-only file says "No subtitle lines". (2) a number setting of "inf"/"nan"/1e999 (video options, creator settings, digest hour, AI sample chars) was HTTP 500 or leaked a Python message; now a plain 400 (`OverflowError` handled). (3) a chosen part starting at/after the video's end ended "Done, nothing clip-worthy" after a full download, or `range() arg 3 must not be zero`; now one plain message, said before downloading when the length is known; `plan_blocks` never uses a zero step. (4) `/api/ext/inbox/clear` with a non-list `ids` was HTTP 500. Checked and found fine: ASS caption escaping (fuzzed), SRT/VTT/JSON parsers (fuzzed), Hinglish transliteration (fuzzed), all POST/PUT/DELETE/GET API routes with malformed input, Host/Origin checks, pairing code throttle, password/session handling, extension service-worker listeners. Tests: `tests/test_audit.py`.
- rev32 (review of the original project, `docs/UPSTREAM_REVIEW.md`): took over 4 reproduced fixes: email header injection (`auth.EMAIL_RE`, `mailer.send`), Google sign-in linked by Google identity first, `file_access_retries: 10`, plain-words download errors in `safe.friendly` (the "ERROR: [site] id:" prefix is now dropped; `test_ytaccess` updated). Ranked list of what else is worth taking is in the review doc. UNVERIFIED: none of the YouTube-side ideas can be tried from the build machine.
- rev29 (extension 0.3.0): the extension no longer starts a video by itself. Popup shows the video (title, channel, length), the main options (clips, length, spoken language, quality, type), "Make clips now" or "Choose more options in ViralCut" (waits in `data/ext_inbox.json`, the app moves it into the Home box and nothing starts until Make clips). Connect with a 6 digit code (Settings, Browser extension). Right-click menu, Alt+Shift+C, "only from here on", latest videos, plain states (not connected / ViralCut off / not a video). New routes `/api/ext/state|preview|pair|pair/new|inbox`. UNVERIFIED: loading it unpacked in a real Chrome/Edge (tests use a browser with the extension API replaced by a stand-in), the right-click menu and Alt+Shift+C (cannot be tried without a real browser), reading the play position on YouTube. Not done on purpose: a button inside the YouTube page (needs permission to read all of YouTube at install).
- rev28: (1) pieces are fetched 4 at a time and whole-vs-pieces is chosen from measured speeds (`whole_is_faster`, log line `job.fetch_plan`); (2) Hinglish: English words said in Hindi/Urdu are spelled as English (prompt, loanword table in `roman.py`, retry when the AI is busy, looser guard `_same_word`); (3) own video player in the clip window; (4) portable: `studio/launch.py`, new READ ME FIRST, `tools/make-portable.bat`. UNVERIFIED: the real Windows run of the portable zip (never built here: needs Windows + internet), speed gain of 4 parallel pieces, how the AI spells real Hindi with the new prompt. KNOWN GAP: the speech model download (`fetch_model`) has no SHA-256 pin (rule 8); needs a real download to compute one.
- rev27: `curl-cffi==0.16.3` (+ cffi, pycparser, certifi, the set yt-dlp 2026.10.21 pins; 0.17 is refused by that yt-dlp) added: caption downloads are Chrome-like when it is installed, plain when not. UNVERIFIED: whether it really lowers the 429 count on the owner's Windows (look for fewer `youtube.captions.retry` lines); run `pip install -r requirements.txt` first.
- rev26: the clip placeholder says what it really waits for (getting the video with a percent, checking the words, next in line / how many ahead; `clip.wait`, `job.video_pct`); Options button on every pasted video, the shared one is "Options for all"; the owner's Colab v5 script and audio extractor (.bat) are in `web/colab/`. UNVERIFIED: the Colab script after our two small edits; the percent while the video downloads on Windows.
- rev25: added subtitles (`studio/subs.py`): parsing and routes are tested with made-up files; the Colab recipe in the page and `docs/COLAB_SUBTITLES.md` is UNVERIFIED (not run on Colab), and a real uploaded Hindi file has not been run end to end. The composer rows and the failed-video button were rendered, not tried on Windows.
- rev24: videos page redone (show/hide per video, clip rows, failed cards, dialog); checked in a rendered page, not on Windows/Chrome. The composer with two real links was not rendered (needs the network): look at it once.
- rev23: whole 480p download for drafts up to 2 h (speed unverified: look for `media.download kind=whole` in the log, it should show several MB/s), silent tail on game clips, idle release of the speech model.
- rev22: soft clip length and parts are tested on a made-up transcript only; how the cuts feel on a real podcast needs one look (RELEASE_TEST).
- rev21: remake in 1080p (per clip, per video, selection bar) on a real YouTube video: `download_section` at 1080 and the sound matching for a clip that was already full quality are tested with a fake cut only. Popup Save button and the clip preview picture need one look in the owner's real Chrome/Edge.
