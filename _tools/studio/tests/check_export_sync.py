"""Export accuracy check: cut a real recording at many points and verify the
result against the source (length, audio alignment, picture alignment).

    python editor/check_export_sync.py footage/video-synced.mp4 [ranges.json]

Without ranges.json it uses the recording's own pause detection. Fails if the
output length is off by more than one frame, if audio drifts more than 15 ms
anywhere, or if a sampled frame does not match its source frame.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import render  # noqa: E402
import silence  # noqa: E402

SR = 8000


def pcm(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR),
                          "-f", "s16le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32)


def frame(path, t):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.4f}", "-i", path, "-frames:v", "1",
                          "-vf", "scale=320:180,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).astype(np.float32)


def main():
    src = sys.argv[1]
    _, duration = render.probe_av(src)
    if len(sys.argv) > 2:
        ranges = json.load(open(sys.argv[2]))
    else:
        segs, _ = silence.find_pauses(silence.window_db(src), duration)
        ranges = [(s["start"], s["end"]) for s in segs if s["kept"]]
    fps = render.probe_fps(src)
    kept = [c[:2] for c in render.snap_to_frames(ranges, fps)]
    out = os.path.join(tempfile.mkdtemp(), "check.mp4")
    t0 = time.time()
    render.render(src, ranges, out)
    took = time.time() - t0
    expected_len = sum(b - a for a, b in kept)
    _, out_len = render.probe_av(out)
    a_src, a_out = pcm(src), pcm(out)
    expected = np.concatenate([a_src[int(round(a * SR)):int(round(b * SR))] for a, b in kept])
    offsets = []
    for t in np.linspace(2, len(expected) / SR - 4, 20):
        i, w = int(t * SR), 2 * SR
        e, o = expected[i:i + w], a_out[i - 400:i + w + 400]
        if np.std(e) < 50 or len(o) < w + 800:
            continue
        c = np.correlate(o, e, "valid")
        offsets.append((np.argmax(c) - 400) / SR * 1000)

    def mapped(t):
        for a, b in kept:
            if t < b - a:
                return a + t
            t -= b - a
        return kept[-1][1]
    frame_diffs = []
    for t in np.linspace(0.5, expected_len - 1, 10):
        o, s = frame(out, t), frame(src, mapped(t))
        frame_diffs.append(float(np.abs(o - s).mean()))
    report = {"ranges": len(kept), "export_seconds": round(took, 1), "expected_length": round(expected_len, 3),
              "output_length": round(out_len, 3), "audio_offsets_ms": [round(x, 1) for x in offsets],
              "frame_diffs": [round(x, 2) for x in frame_diffs]}
    print(json.dumps(report))
    assert abs(out_len - expected_len) <= 1.5 / fps, "output length differs from the edit"
    assert offsets and max(abs(x) for x in offsets) <= 15, "audio drifts against the edit"
    assert max(frame_diffs) < 6, "a frame does not match its source frame"
    print("export is frame and sample accurate")


if __name__ == "__main__":
    main()
