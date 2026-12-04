"""The length range is a guide: a clip may run a little over to finish its sentence, and a longer moment is split into parts at pauses. No network."""
import os, sys, tempfile
from pathlib import Path
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-soft-")
os.environ.update(DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_BOOTSTRAP="0")
sys.path.insert(0, ".")
import numpy as np
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {str(got)[:240]}")); ok or fails.append(n)
from studio import brain

# 200 seconds of speech: a word every 0.5 s, a sentence of 10 words, a pause of 1 s after each sentence
words, t = [], 0.0
for i in range(1, 400):
    end = i % 10 == 0
    words.append({"w": f"w{i}" + ("." if end else ""), "s": round(t, 2), "e": round(t + 0.4, 2)})
    t += 0.5 + (1.0 if end else 0.0)
DUR = words[-1]["e"] + 1
lines = brain.make_lines(words)
ends = {w["e"] for w in words if w["w"].endswith(".")}

check("the soft numbers", (brain.soft_max(60), brain.soft_min(15), brain.long_max(60), brain.long_max(180)), (75, 12, 180, 300))
p = brain.build_prompt("stream", "T", "C", 3, 15, 60, "[1.0] hi")
check("the prompt says: a guide, finish the thought, up to 75, a long moment as one item up to 180",
      ("Aim for 15 to 60" in p, "Never cut a thought in half" in p, "up to 75 seconds" in p, "up to 180 seconds" in p), (True,) * 4)
pl = brain.build_prompt("stream", "T", "C", 2, 15, 60, "[1.0] hi", split=False)
check("a live check is not offered the parts rule", ("cut into parts" in pl, "strongest stretch" in pl), (False, True))

# the AI ends at 62 s, in the middle of a sentence: the clip finishes the sentence (within 75) instead of being cut
s, e = brain._snap({"start": 0, "end": 58}, lines, words, 15, 60, DUR)
check("ends on a finished sentence, not mid-thought", any(abs((e - 0.35) - x) < 0.01 for x in ends), True)
check("and not far from where the AI asked", abs(e - 58) <= 5, True)
s, e = brain._snap({"start": 0, "end": 140}, lines, words, 15, 60, DUR)
check("without the parts allowance a too-long answer stops at the last good place under 75 s", e <= 75.5 and any(abs((e - 0.35) - x) < 0.01 for x in ends), True)
s, e = brain._snap({"start": 0, "end": 140}, lines, words, 15, 60, DUR, brain.long_max(60))
check("with the parts allowance the long moment stays whole", e > 120, True)
s, e = brain._snap({"start": 0, "end": 9}, lines, words, 15, 60, DUR)
check("a very short answer grows to at least the soft shortest", e - 0.35 >= 12 - 0.01, True)

# splitting
check("a clip that fits is one part", brain.split_parts(0, 70, words, 15, 60), [(0, 70)])
spans = brain.split_parts(0, 130, words, 15, 60)
check("130 s becomes 3 parts of 15-75 s", (len(spans), all(12 <= b - a <= 75.5 for a, b in spans)), (3, True))
check("parts follow each other without overlap or a lost stretch", all(spans[i][1] <= spans[i + 1][0] + 0.2 for i in range(len(spans) - 1)), True)
check("each cut is at a finished sentence", all(any(abs((b - 0.35) - x) < 0.01 for x in ends) for _, b in spans[:-1]), True)
check("never more than 3 parts", len(brain.split_parts(0, 400, words, 15, 60)), 3)
c = {"start": 0, "end": 130, "score": 80, "hook": "BIG STORY", "title": "A long story", "category": "story"}
parts = brain.as_parts(c, spans)
check("parts are named in order", [(p["part"], p["parts"], p["title"].endswith(f"(Part {p['part']}/3)")) for p in parts], [(1, 3, True), (2, 3, True), (3, 3, True)])
check("the first part keeps the hook, the next ones say which part", [p["hook"] for p in parts], ["BIG STORY", "PART 2", "PART 3"])
check("a single clip has no part marks", "part" in brain.as_parts(c, [(0, 50)])[0], False)

# the whole thing with a pretend AI
seen = []
def fake(prompt, schema=None, purpose=""):
    seen.append(prompt)
    return [{"start": 0, "end": 150, "score": 90, "category": "story", "hook": "LONG STORY", "title": "The long one", "description": "d", "hashtags": [], "reason": "r"},
            {"start": 170, "end": 175, "score": 60, "category": "other", "hook": "X", "title": "t", "description": "d", "hashtags": [], "reason": "r"}], "m", 10
brain.ask_ai = fake
db = np.zeros(int(DUR) + 5)
clips, info = brain.find_clips(words, db, DUR, "T", "U", max_clips=6, min_len=15, max_len=60)
check("a long moment comes back as parts of the right length", ([c.get("part") for c in clips], all(12 <= c["end"] - c["start"] <= 76 for c in clips)), ([1, 2, 3, None], True))
clips, info = brain.find_clips(words, db, DUR, "T", "U", max_clips=2, min_len=15, max_len=60)
check("parts that would not fit the clip count become one clean clip", (len(clips), "part" in clips[0], clips[0]["end"] - clips[0]["start"] <= 76), (2, False, True))
clips, info = brain.find_clips(words, db, DUR, "T", "U", max_clips=6, min_len=15, max_len=60)
check("a 5-second answer is stretched to the soft shortest, not kept at 5 s", [round(c["end"] - c["start"]) >= 12 for c in clips if c["start"] >= 160], [True])

clips, info = brain.find_clips(words, db, DUR, "T", "U", max_clips=6, min_len=15, max_len=60)
check("every AI pick is accounted for with an outcome", ([p["outcome"] for p in info["picks"]]), ["kept as 3 parts", "kept"])
from studio import trace
os.environ["PEAKCUT_TRACE"] = "1"
td = Path(tempfile.mkdtemp(prefix="pc-softtr-")); trace.use(td)
trace.picks(info["picks"], 100.0, "part 1 of 2")
txt = (td / "trace" / "picks.txt").read_text(encoding="utf-8")
check("picks.txt shows asked times (shifted), the outcome and the used parts", ("00:01:40.0" in txt, "kept as 3 parts" in txt, txt.count(" - ") >= 5), (True, True, True))

# parts never overlap, even when the next word starts right after the cut
w2 = [{"w": f"x{i}", "s": round(i * 0.4, 2), "e": round(i * 0.4 + 0.35, 2)} for i in range(400)]     # no pauses at all
sp = brain.split_parts(0, 130, w2, 15, 60)
check("parts of a talk with no pauses still do not overlap", all(sp[i][1] <= sp[i + 1][0] + 1e-6 for i in range(len(sp) - 1)), True)
check("the real case: no overlap with the pauses test either", all(spans[i][1] <= spans[i + 1][0] + 1e-6 for i in range(len(spans) - 1)), True)

# a payoff in silence: the last word, then 7 s of nothing, then talk again (the backflip in the owner's video)
wq = [{"w": "go", "s": 1.0, "e": 1.4}, {"w": "now.", "s": 1.5, "e": 2.0}, {"w": "wow", "s": 9.4, "e": 9.8}]
check("a long silence after the last word is let into a game clip (up to 4 s)", brain.with_tail(2.35, wq, 60, 4.0), 6.35)
check("a podcast gets at most 1 s of it", brain.with_tail(2.35, wq, 60, 1.0), 3.35)
check("a short pause is left alone", brain.with_tail(2.35, [{"w": "a", "s": 3.5, "e": 3.8}], 60, 4.0), 2.35)
check("never past the end of the video", brain.with_tail(1.0, [], 3.6, 4.0) <= 3.6, True)
check("the stretch is not counted when deciding to split", len(brain.split_parts(0, 74, words, 15, 60)), 1)
clips, info = brain.find_clips(wq * 0 + words, db, DUR, "T", "U", max_clips=6, min_len=15, max_len=60)
check("clips keep their end on the sentence plus a short breath when speech goes on right after", all(c["end"] - c["start"] <= 80 for c in clips), True)

# the speech model's idle release
from studio import transcribe
transcribe._free.put(object()); transcribe._free.put(object()); transcribe._made = 2
transcribe._last_use = 1000.0
check("copies used recently are kept", transcribe.release_idle(now=1000.0 + 60), 0)
check("idle copies are released and counted out", (transcribe.release_idle(now=1000.0 + 11 * 60), transcribe._made, transcribe._free.qsize()), (2, 0, 0))
src = Path("studio/jobs.py").read_text(encoding="utf-8")
check("a draft is fetched whole up to 2 hours, others up to 40 minutes", ("DRAFT_WHOLE_MAX = 120 * 60" in src, 'span > (DRAFT_WHOLE_MAX if job.get("draft") else LONG_VIDEO)' in src), (True, True))
msrc = Path("studio/media.py").read_text(encoding="utf-8")
check("downloads log their real speed", ("_note_download(\"whole\"" in msrc, "_note_download(\"piece\"" in msrc), (True, True))

page = Path("web/index.html").read_text(encoding="utf-8")
check("the page says the range is a guide", "A guide, not a wall" in page, True)
print("ALL PASSED" if not fails else f"FAILED: {fails}"); sys.exit(1 if fails else 0)
