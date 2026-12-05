# Making subtitles for free in Google Colab

Use this when YouTube has no captions for a video (often Hindi or Urdu), or when you do not want the speech model on your computer.
Add the finished file with the **Subtitles** button on a video in the box, or **Add subtitles and try again** on a stopped video.

## Files (the owner's own tested scripts, kept in `web/colab/`)
- `web/colab/subtitles.py`: the Colab cell (faster-whisper large-v3 on the free T4, falls back to smaller models, loads the model once, several files at once, one .zip when many). Set `LANGUAGE` at the top: `"hi"`, `"ur"` or `"en"`. This is the owner's v5 "bulk" script; versions 1.2 to 4 were earlier steps of the same one. Changes made by us: the language switch, and a short neutral hint in the language instead of the React tutorial one. UNVERIFIED after those changes (not run on Colab by us).
- `web/colab/audio-extractor.bat`: drag one or many videos onto it; each gets a small mono 16 kHz .mp3 next to it (much quicker to upload). Needs `ffmpeg` on the PATH.
- Both are downloaded from the Add subtitles window (`/api/colab/subtitles.py` is copied to the clipboard, the .bat is a download).

## Steps
1. On your computer: drag the video(s) onto the audio extractor (.bat).
2. colab.research.google.com, New notebook, Runtime > Change runtime type > T4 GPU.
3. Paste the script into one cell, check `LANGUAGE`, run, choose the .mp3 files.
4. The .srt downloads (a .zip for several: unzip it). Add it to the video in ViralCut.

## Accepted by ViralCut
- `.srt`, `.vtt` (words are spread over each line by length), or Whisper-style `.json` (exact word times).
- UTF-8, up to 8 MB, at least 20 words. Kept for 14 days.

## Notes
- YouTube often blocks Colab's servers, so get the audio on your computer and upload it.
- Free Colab has GPU time limits; long videos can take a while.
- Any other tool that writes SRT, VTT or Whisper JSON works too.
