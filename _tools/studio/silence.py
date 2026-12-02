"""Find the parts of a recording where nothing is said.

Conservative on purpose: only stretches that stay at the recording's own
silence level (its noise floor) are reported, so quiet speech, word endings
and soft starts are never treated as silence. The threshold adapts to each
recording; nothing here removes filler words or picks takes.

Used by editor/app.py (initial cut list and Remove pauses).
"""
import subprocess

import numpy as np

SR = 16000          # analysis sample rate
WIN = 0.02          # 20 ms analysis windows


def window_db(path, ffmpeg="ffmpeg", on_progress=None, duration=0.0):
    """Short-term loudness (dBFS) of the first audio track in 20 ms windows."""
    cmd = [ffmpeg, "-v", "error", "-i", path, "-map", "a:0?", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    chunks, read, expected = [], 0, max(1, duration * SR * 2)
    try:
        while True:
            chunk = proc.stdout.read(1 << 20)
            if not chunk:
                break
            chunks.append(chunk)
            read += len(chunk)
            if on_progress and duration:
                on_progress(min(read / expected, 0.99))
    finally:
        proc.stdout.close()
        proc.wait()
    x = np.frombuffer(b"".join(chunks), np.int16).astype(np.float32) / 32768.0
    w = int(SR * WIN)
    n = len(x) // w
    if not n:
        return np.zeros(0, np.float32)
    rms = np.sqrt((x[:n * w].reshape(n, w) ** 2).mean(axis=1) + 1e-12)
    return 20 * np.log10(rms)


def auto_threshold(db):
    """A level just above the room's silence: the noise floor plus 30% of the
    distance to typical speech, and never less than 10 dB above the floor."""
    floor = float(np.percentile(db, 10))
    speech = float(np.percentile(db, 90))
    return floor + max(10.0, 0.3 * (speech - floor))


def find_pauses(db, duration, min_pause=0.55, threshold_db=None):
    """Return contiguous [{start, end, kept}] covering 0..duration, where
    kept=False marks stretches with no sound at all for at least min_pause.

    A single loud window (a click) does not break a pause, but two or more
    consecutive windows above the threshold always count as sound."""
    if not len(db):
        return [{"start": 0.0, "end": round(duration, 3), "kept": True}], None
    thr = auto_threshold(db) if threshold_db is None else float(threshold_db)
    loud = db > thr
    # ignore isolated single-window spikes inside silence
    sound = loud.copy()
    sound[1:-1] = loud[1:-1] & (loud[:-2] | loud[2:])
    segments, cursor = [], 0.0
    i, n = 0, len(sound)
    need = max(1, int(round(min_pause / WIN)))
    while i < n:
        if sound[i]:
            i += 1
            continue
        j = i
        while j < n and not sound[j]:
            j += 1
        if j - i >= need:
            a, b = i * WIN, min(duration, j * WIN)
            if j >= n:
                b = duration
            if a > cursor:
                segments.append({"start": round(cursor, 3), "end": round(a, 3), "kept": True})
            segments.append({"start": round(a, 3), "end": round(b, 3), "kept": False})
            cursor = b
        i = j
    if cursor < duration - 1e-3:
        segments.append({"start": round(cursor, 3), "end": round(duration, 3), "kept": True})
    return segments or [{"start": 0.0, "end": round(duration, 3), "kept": True}], thr
