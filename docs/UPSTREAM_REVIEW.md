# Review of the original project (2026-12-21)

The original project's current `main` was compared with ours, file by file. It has grown to about 21,000 lines in `studio/` (ours: about 13,000) and many new files. Nothing here copies its name, logo or wording about itself. Its licence (MIT) allows reuse of code with the notice kept; the name and logo are reserved by it and stay out.

## Taken over in rev32 (each reproduced in our code first; `tests/test_upstream_fixes.py`)
| What | Why it was a real problem here |
|---|---|
| Email check (`auth.EMAIL_RE`) and one-address rule in `mailer.send` | `a,victim@gmail.com` was accepted at sign-up and the mail header became two recipients, so the server could be made to mail third parties. Only with accounts and mail on |
| Google sign-in finds the account by Google identity first | The old query matched sub OR email, so a different Google identity with the same email entered an account already linked to someone else |
| `file_access_retries: 10` for downloads | Windows (antivirus, OneDrive) can lock a just-finished file ("WinError 5"); yt-dlp's default is 3 tries |
| `safe.friendly`: plain words for 401/403/404/429/5xx, ffmpeg's HTTP exit codes (FFmpeg `error.h`: `-MKTAG(0xF8,'4','0','3')`), "no video formats", and yt-dlp's developer notes removed | Download failures showed raw yt-dlp text |

## Worth considering (ranked for ViralCut; none done yet; owner decides)
1. **YouTube routes for info and downloads**: try direct, then other YouTube clients (`web_safari`, `mweb`, `android_vr`), remember the route that worked, pause when all are refused. We only do this for captions. UNVERIFIED: YouTube cannot be reached from the build machine.
2. **Speech-model downloader** (`fetch_model.py`): stall timeout, SHA-256 check, unpack-then-move so a cut download never leaves half a model, one row per language, Settings page. Ours has no timeout or check (CLAUDE.md rule 8 gap). The original only offers English and Arabic, so there is no ready Hindi/Urdu model, only the mechanism for our deferred Hindi/Urdu slice.
3. **yt-dlp version**: the original pins 2026.10.26 with the `[default]` extra on Python 3.11+; PyPI has 2026.12.12; we pin 2026.10.21. A bump needs the owner's OK and a real YouTube test.
4. **Podcast split screen** (`split.py`, face tracking with opencv): two people stacked, one person centred. Fits podcast channels. Large; needs opencv (already optional here).
5. **Settings, Storage** (`storage.py`): move the data folder to another drive. Useful for the portable app.
6. **Desktop icon** (`shortcut.py`): Start menu and desktop icon for the portable app.
7. Hashtags without an AI call (`hashtags.py`), "Rising now" from the public YouTube feed (`rising.py`), oEmbed fallback for title and picture when YouTube refuses the player.
8. Long Windows paths: the speech library fails to load when the full path is over 260 characters; the original retries through the short folder name. Our clip render already uses a short work folder; the speech library does not. Only matters in very deep folders.
9. Clip Studio (music, sound effects, zoom and speed effects, colour look): big; own slice if wanted.

## Left out on purpose
- Posting to TikTok, Instagram, X, LinkedIn, Threads and campaign auto-post (do-not-build list).
- Live recording, Twitch ad removal, "Live now" discovery, recorder service, buffered quality review (Twitch/Kick focused, heavy; ours is not a stream recorder).
- Hosted-service parts, update checker pointing at the original, macOS load statistics, GPU worker self-restart, its branding, trademark file and promotional text.
