# @title ViralCut subtitle maker (faster-whisper large-v3, free Colab T4) - Hindi / Urdu / English
# Set the language here: "hi" Hindi, "ur" Urdu, "en" English.
LANGUAGE = "hi"
# Colab: Runtime > Change runtime type > T4 GPU. Run this cell, pick your audio/video file(s), and the .srt downloads.
# Then add that .srt to the video in ViralCut (Subtitles button).
import os, re, sys, gc, glob, ctypes, time, zipfile, subprocess, textwrap, site
from concurrent.futures import ThreadPoolExecutor
import numpy as np

def log(m): print(m, flush=True)

# ---------- 1. Upload
from google.colab import files
log("[1/4] Upload your video/audio file(s) - select several at once (Ctrl/Shift+click):")
uploaded = files.upload()
if not uploaded:
    raise SystemExit("No file uploaded. Rerun the cell.")
natural = lambda t: [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", t)]
names = sorted(uploaded, key=natural)   # 1, 2, ..., 10 order
del uploaded; gc.collect()              # drop in-memory copies; files stay on disk
log(f"      {len(names)} file(s) queued")

# ---------- 2. Install + CUDA 12 libs (Colab ships CUDA 13; CTranslate2 needs 12)
log("[2/4] Installing faster-whisper + CUDA 12 libs (~1-2 min first time)...")
r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--progress-bar", "off",
                    "faster-whisper>=1.1.0", "nvidia-cublas-cu12", "nvidia-cudnn-cu12"],
                   capture_output=True, text=True)
if r.returncode:
    log(r.stderr[-1500:]); raise RuntimeError("pip failed")

has_gpu = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True).returncode == 0
log(f"[GPU] {'detected' if has_gpu else 'NONE - Runtime > Change runtime type > T4 GPU'}")

if has_gpu:
    roots = set(site.getsitepackages() + [p for p in sys.path if p.endswith("-packages")])
    loaded = 0
    for pat in ("cublas/lib/libcublasLt.so.12", "cublas/lib/libcublas.so.12",
                "cudnn/lib/libcudnn*.so.9"):
        for root in roots:
            for p in sorted(glob.glob(os.path.join(root, "nvidia", pat))):
                try:
                    ctypes.CDLL(p, mode=ctypes.RTLD_GLOBAL); loaded += 1
                except OSError as e:
                    log(f"      [WARN] {os.path.basename(p)}: {str(e)[:100]}")
    log(f"      Preloaded {loaded} CUDA 12 libs")

from faster_whisper import WhisperModel
try:
    from faster_whisper import BatchedInferencePipeline
except ImportError:
    BatchedInferencePipeline = None

# ---------- 3. Load model (fallback chain + warm-up)
log("[3/4] Loading Whisper large-v3 (first run downloads ~3GB)...")
CHAIN = ([("large-v3", "float16"), ("large-v3", "int8_float16"), ("medium", "int8_float16")]
         if has_gpu else [("small", "int8")])
model = None
for name, ct in CHAIN:
    try:
        m = WhisperModel(name, device="cuda" if has_gpu else "cpu", compute_type=ct)
        list(m.transcribe(np.zeros(16000, dtype=np.float32), language=LANGUAGE)[0])
        model = m
        log(f"      Using {name} ({ct})")
        break
    except Exception as e:
        log(f"      [WARN] {name}/{ct} failed: {str(e)[:200]}")
        gc.collect()
if model is None:
    raise RuntimeError("No model could run. Runtime > Restart session, rerun the cell.")

batched = BatchedInferencePipeline(model=model) if (BatchedInferencePipeline and has_gpu) else None

# ---------- helpers
PROMPT = {"hi": "यह हिंदी में बातचीत है।", "ur": "یہ اردو میں گفتگو ہے۔"}.get(LANGUAGE)   # a short hint in the language; none for English
MAX_CHARS, MAX_DUR, MAX_GAP = 42, 6.0, 0.8
ENDS = ("।", ".", "?", "!")

def decode_audio(path):
    """Decode with ffmpeg -> 16kHz mono float32 array (bypasses PyAV version issues)."""
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-map", "0:a:0",
                        "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                       capture_output=True)
    if r.returncode or not r.stdout:
        raise RuntimeError("ffmpeg failed: " + r.stderr.decode(errors="ignore")[-500:])
    return np.frombuffer(r.stdout, dtype=np.float32)

def ts(s):
    ms = round(max(s, 0) * 1000)
    h, ms = divmod(ms, 3_600_000); m, ms = divmod(ms, 60_000); s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

MAX_WORD = 1.2   # Whisper stretches word ends across pauses; clamp them
TINY = 12        # cues shorter than this (chars) get merged into a neighbour

def wend(w):
    return min(w.end, w.start + MAX_WORD)

def merge_tiny(cues):
    out = []
    i = 0
    while i < len(cues):
        st, en, tx = cues[i]
        if len(tx) < TINY:
            if out and st - out[-1][1] < 1.0 and len(out[-1][2]) + len(tx) < 2 * MAX_CHARS \
                    and en - out[-1][0] < MAX_DUR + 2:
                out[-1][1] = en
                out[-1][2] = (out[-1][2] + " " + tx).strip()
                i += 1; continue
            if i + 1 < len(cues) and cues[i + 1][0] - en < 1.0 \
                    and len(cues[i + 1][2]) + len(tx) < 2 * MAX_CHARS:
                cues[i + 1][0] = st
                cues[i + 1][2] = (tx + " " + cues[i + 1][2]).strip()
                i += 1; continue
        out.append([st, en, tx])
        i += 1
    return out

def build_cues(segments, total):
    cues, cur, last = [], [], 0
    def flush():
        if cur:
            cues.append([cur[0].start, wend(cur[-1]), "".join(w.word for w in cur).strip()])
            cur.clear()
    for seg in segments:
        pct = int(100 * seg.end / total) if total else 0
        if pct >= last + 10:
            last = pct - pct % 10
            log(f"      {last}% ({ts(seg.end)})")
        if not seg.words:
            flush(); cues.append([seg.start, seg.end, seg.text.strip()]); continue
        for w in seg.words:
            if cur:
                txt = "".join(x.word for x in cur).strip()
                if (w.start - wend(cur[-1]) > MAX_GAP or wend(w) - cur[0].start > MAX_DUR
                        or len(txt) + len(w.word) > 2 * MAX_CHARS):
                    flush()
            cur.append(w)
            if w.word.strip().endswith(ENDS) and len("".join(x.word for x in cur)) > 15:
                flush()
    flush()
    return merge_tiny(cues)

def wrap2(text):
    ln = textwrap.wrap(text, MAX_CHARS)
    if len(ln) > 2:  # balance into at most 2 lines
        ln = textwrap.wrap(text, (len(text) + 1) // 2 + 8)
    return "\n".join(ln)

def write_srt(cues, path):
    lines, n = [], 0
    for i, (st, en, text) in enumerate(cues):
        if not text: continue
        en = max(en, st + 0.4)
        if i + 1 < len(cues): en = min(en, cues[i + 1][0])
        n += 1
        lines += [str(n), f"{ts(st)} --> {ts(en)}", wrap2(text), ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return n

def run(audio, use_batched):
    common = dict(language=LANGUAGE, task="transcribe", beam_size=5, word_timestamps=True,
                  initial_prompt=PROMPT, compression_ratio_threshold=2.4, no_speech_threshold=0.6)
    if use_batched:
        segs, info = batched.transcribe(audio, batch_size=8, **common)
    else:
        segs, info = model.transcribe(audio, vad_filter=True,
                                      vad_parameters=dict(min_silence_duration_ms=500),
                                      condition_on_previous_text=False, **common)
    return build_cues(segs, info.duration), info

# ---------- 4. Process (model loaded once; next file is decoded while the current one transcribes)
out_dir = "/content/output"
os.makedirs(out_dir, exist_ok=True)
for f in glob.glob(f"{out_dir}/*"):
    os.remove(f)

use_batched = batched is not None
used, done, failed = set(), [], []
pool = ThreadPoolExecutor(max_workers=1)
fut = pool.submit(decode_audio, names[0])
t_all = time.time()

for i, src in enumerate(names):
    log(f"\n=== [{i+1}/{len(names)}] {src} ===")
    audio, err = None, None
    try:
        audio = fut.result()
    except Exception as e:
        err = e
    if i + 1 < len(names):
        fut = pool.submit(decode_audio, names[i + 1])
    if err is not None:
        log(f"      [ERROR] {str(err)[:300]}"); failed.append(src); continue

    mins = len(audio) / 16000 / 60
    log(f"      Audio: {mins:.1f} min - transcribing...")
    t = time.time()
    try:
        try:
            cues, info = run(audio, use_batched)
        except Exception as e:
            if not use_batched: raise
            log(f"      [WARN] Batched mode failed ({str(e)[:150]}), using standard mode for the rest")
            use_batched = False
            gc.collect()
            cues, info = run(audio, False)

        stem, name, k = os.path.splitext(src)[0], None, 1
        name = f"{stem}_subtitles.srt"
        while name in used:                      # avoid overwriting same-named files
            k += 1; name = f"{stem}_{k}_subtitles.srt"
        used.add(name)
        srt = os.path.join(out_dir, name)
        n = write_srt(cues, srt)
        if n == 0:
            log("      [WARN] No speech detected - empty SRT")
        dt = time.time() - t
        log(f"      {n} subtitles in {dt:.0f}s ({mins*60/max(dt,1):.1f}x realtime)")
        done.append((src, srt, n))
    except Exception as e:
        log(f"      [ERROR] {str(e)[:300]}"); failed.append(src)
    finally:
        del audio; gc.collect()
        try: os.remove(src)                      # free disk space
        except OSError: pass

pool.shutdown()
log(f"\n[SUMMARY] {len(done)} done, {len(failed)} failed, {time.time()-t_all:.0f}s total")
for f in failed: log(f"      FAILED: {f}")

# ---------- 5. Download (one zip for many files avoids the browser's multi-download block)
if len(done) == 1:
    files.download(done[0][1])
elif len(done) > 1:
    zpath = os.path.join(out_dir, "subtitles.zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for _, srt, _ in done:
            z.write(srt, os.path.basename(srt))
    files.download(zpath)

log("\n[DONE]")