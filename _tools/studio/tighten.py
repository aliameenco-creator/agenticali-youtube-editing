"""Find the empty spaces Ali removes by hand: clips with no words in them, and silence at the start/end of
clips and between words. Prints the source ranges to pass to the studio MCP `cut_ranges`.

  python _tools/studio/tighten.py "videos/<folder>" [--from SOURCE_SECONDS] [--out cuts.json]

Rules learned from Ali's own edit (2026-11-08): he keeps ~0.04 s before the first word of a clip and ~0.18 s
after the last, and keeps almost no clip without speech. A wordless clip that still has voice energy is
re-transcribed; it is cut only if nothing but filler ("okay", "thank you") comes back.
"""
import argparse, json, os, subprocess
from pathlib import Path
import numpy as np

LEAD, TAIL, MIN_GAP = 0.06, 0.15, 0.45

ap = argparse.ArgumentParser()
ap.add_argument("folder"); ap.add_argument("--from", dest="start", type=float, default=0.0)
ap.add_argument("--out", default=None)
ap.add_argument("--no-low", action="store_true", help="only cut true silence, not low-signal audio")
a = ap.parse_args()
LOW = not a.no_low
folder = Path(a.folder)
edit = json.loads((folder / "build/edit/recording.studio.json").read_text(encoding="utf8"))["edit"]
words = json.loads((folder / "transcript/recording.words.json").read_text(encoding="utf8"))
raw = folder / "build/edit/cache/audio16k.raw"
if not raw.exists():
    raw.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(folder / "build/edit/recording.mp4"),
                    "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", str(raw)], check=True)
A = np.fromfile(raw, dtype=np.int16).astype(np.float32) / 32768
fr = A[: len(A) // 320 * 320].reshape(-1, 320)                 # 20 ms frames
db = 20 * np.log10(np.sqrt((fr ** 2).mean(1)) + 1e-9)
speech = np.median(db[np.concatenate([np.arange(int(w["s"] * 50), int(w["e"] * 50)) for w in words])])
wfr = np.concatenate([np.arange(int(w["s"] * 50), int(w["e"] * 50)) for w in words])
loud = float(np.percentile(db[wfr], 75))              # how loud Ali's words really are
thr = speech - 18                                       # clearly silent
# LOW-SIGNAL: audio that is there but so quiet it only draws a flat sliver in the waveform (breath, room tone,
# a far keyboard). Ali never keeps it, so it is cut like silence. 200 ms peak-hold, 20 dB under his loud words.
pk = np.maximum.reduce([np.roll(db, k) for k in range(-5, 5)])
low_thr = loud - 20
voiced = lambda s, e: ((pk[int(s * 50):int(e * 50)] > low_thr) if LOW else (db[int(s * 50):int(e * 50)] > thr)).sum() / 50

clips = []
for s in edit["segments"]:
    if s["kept"]:
        if clips and abs(clips[-1][1] - s["start"]) < 1e-6:
            clips[-1][1] = s["end"]
        else:
            clips.append([s["start"], s["end"]])

cuts, check = [], []
for c0, c1 in clips:
    if c0 < a.start:
        continue
    ws = [w for w in words if c0 <= (w["s"] + w["e"]) / 2 <= c1]
    if not ws:
        (cuts if voiced(c0, c1) < 0.3 else check).append([c0, c1])
        continue
    s0, e0 = ws[0]["s"] - LEAD, ws[-1]["e"] + TAIL
    if s0 - c0 > 0.08 and voiced(c0, s0) < 0.15: cuts.append([c0, s0])
    if c1 - e0 > 0.08 and voiced(e0, c1) < 0.15: cuts.append([e0, c1])
    for w1, w2 in zip(ws, ws[1:]):
        g0, g1 = w1["e"] + TAIL, w2["s"] - 0.08
        if g1 - g0 > MIN_GAP and voiced(g0, g1) < 0.15: cuts.append([g0, g1])

if check:   # wordless but voiced: make sure Whisper did not miss real speech
    from faster_whisper import WhisperModel
    m = WhisperModel("small.en", device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    filler = {"", "okay", "ok", "thank you", "thanks", "um", "uh", "you", "so"}
    for c0, c1 in check:
        seg = A[int(max(0, c0 - .2) * 16000):int((c1 + .2) * 16000)]
        text = " ".join(s.text for s in m.transcribe(seg, language="en", beam_size=1)[0]).lower().strip(" .!?,")
        if text in filler:
            cuts.append([c0, c1])
        else:
            print(f"kept {c0:.2f}-{c1:.2f}: Whisper hears {text!r}")

cuts = [[round(x, 3), round(y, 3)] for x, y in sorted(cuts)]
print(f"{len(cuts)} ranges, {sum(y - x for x, y in cuts):.1f} s")
out = Path(a.out) if a.out else folder / "build/edit/silence-cuts.json"
out.write_text(json.dumps(cuts), encoding="utf8")
print("saved", out)
