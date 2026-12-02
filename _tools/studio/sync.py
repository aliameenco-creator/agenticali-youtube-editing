#!/usr/bin/env python3
"""Sync one screen recording with its voice recording.

Finds where the voice file starts on the video timeline (FFT cross-correlation
of the two audio tracks, verified in five windows across the first ten
minutes), drops the screen recording's own audio and puts the voice on it.
The video stream is copied, never re-encoded. A short voice file is padded
with silence so the whole video is kept.

Normally called by edit.py for every pair in a video's raw/ folder. Alone:

    python _tools/studio/sync.py screen.mp4 voice.wav out.mp4 [--offset 2.4]

Offset is where the voice begins on the video timeline, in seconds. Positive:
the voice started after the video. Leave it out to detect it.

Requires: ffmpeg, numpy.
"""
import argparse
import os
import shutil
import subprocess
import sys
import json
import time

import numpy as np

SR = 16000              # detection sample rate; 1 sample = 0.06 ms, plenty
SEARCH_SECONDS = 600    # only the first 10 minutes are used to find sync
PIP_SCRIPTS = os.path.expandvars(
    r"%LOCALAPPDATA%\Python\pythoncore-3.14-64\Scripts")

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
AUDIO_EXTS = {".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg"}


def find_tool(name):
    path = shutil.which(name)
    if path:
        return path
    fallback = os.path.join(PIP_SCRIPTS, name + ".exe")
    if os.path.exists(fallback):
        return fallback
    return None


def fmt_clock(secs):
    secs = int(max(0, secs))
    return f"{secs // 60}:{secs % 60:02d}"


# Optional listener for the Studio's start screen: called as (label, frac),
# frac None when a step starts and 1.0 when it is done.
ON_PROGRESS = None


def notify(label, frac):
    if ON_PROGRESS:
        ON_PROGRESS(label, frac)


class Stage:
    """Console step header plus a live bar: percent, elapsed, time remaining."""
    def __init__(self, number, total, label):
        self.label = f"[{number}/{total}] {label}"
        self.name = label
        self.started = time.monotonic()
        print(self.label + "...", flush=True)
        notify(label, None)

    def progress(self, frac):
        frac = min(max(frac, 0.0), 1.0)
        notify(self.name, frac)
        elapsed = time.monotonic() - self.started
        left = f" | about {fmt_clock(elapsed * (1 - frac) / frac)} left" if 0.02 < frac < 1 and elapsed > 1 else ""
        bar = "#" * int(frac * 30)
        print(f"\r      [{bar:<30}] {frac * 100:5.1f}% | {fmt_clock(elapsed)} elapsed{left}   ",
              end="", flush=True)

    def done(self, note=""):
        notify(self.name, 1.0)
        print(f"\r      done in {fmt_clock(time.monotonic() - self.started)}{'  ' + note if note else ''}"
              + " " * 50, flush=True)


def media_duration(ffmpeg, path):
    probe = os.path.join(os.path.dirname(ffmpeg), "ffprobe" + os.path.splitext(ffmpeg)[1])
    probe = probe if os.path.exists(probe) else (find_tool("ffprobe") or "ffprobe")
    try:
        out = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration",
                              "-of", "csv=p=0", path], capture_output=True, text=True).stdout
        return float(out.strip() or 0)
    except (OSError, ValueError):
        return 0.0


def run_with_progress(cmd, total, stage):
    """Run ffmpeg with -progress on stdout and feed the stage's bar."""
    cmd = cmd[:1] + ["-progress", "pipe:1", "-nostats"] + cmd[1:]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL)
    for line in proc.stdout:
        if total > 0 and line.startswith("out_time_us="):
            try:
                stage.progress(int(line.split("=", 1)[1]) / 1e6 / total)
            except ValueError:
                pass
    proc.wait()
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, cmd)


def decode_mono(ffmpeg, path, seconds):
    """Decode the first `seconds` of any media file to mono float32 PCM."""
    cmd = [ffmpeg, "-v", "error", "-i", path, "-t", str(seconds),
           "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    out = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(out, np.int16).astype(np.float32)


def find_offset(video_audio, mic_audio):
    """Return (offset_seconds, confidence). Offset = where the mic track
    begins on the video timeline. FFT cross-correlation."""
    if min(len(video_audio), len(mic_audio)) < SR:
        raise ValueError("Sync needs at least one second of audio in both recordings.")
    a = video_audio - video_audio.mean()
    b = mic_audio - mic_audio.mean()
    if min(float(np.std(a)), float(np.std(b))) < 1e-6:
        raise ValueError("Cannot synchronize a silent track. Supply --offset manually.")
    nfft = 1 << (len(a) + len(b) - 1).bit_length()
    corr = np.fft.irfft(np.fft.rfft(a, nfft) * np.conj(np.fft.rfft(b, nfft)),
                        nfft)
    k = int(np.argmax(np.abs(corr)))
    peak = float(np.abs(corr[k]))
    floor = float(np.median(np.abs(corr))) + 1e-12
    if k > nfft // 2:
        k -= nfft
    return k / SR, peak / floor


def verified_offset(video_audio, mic_audio):
    """Verify the global candidate with independent windows across the overlap."""
    offset, confidence = find_offset(video_audio, mic_audio)
    shift = round(offset * SR)
    v0, m0 = max(0, shift), max(0, -shift)
    overlap = min(len(video_audio) - v0, len(mic_audio) - m0)
    window = min(8 * SR, overlap // 3)
    if window < SR:
        raise ValueError("Too little matching audio to confirm sync. Supply --offset manually.")
    checks = []
    for pos in np.linspace(0, overlap - window, 5).astype(int):
        a = video_audio[v0 + pos:v0 + pos + window]
        b = mic_audio[m0 + pos:m0 + pos + window]
        if min(float(np.std(a)), float(np.std(b))) < 1:
            continue
        residual, score = find_offset(a, b)
        if score >= 20:
            checks.append(residual)
    if confidence < 20 or len(checks) < 3 or max(abs(x) for x in checks) > 0.08:
        raise ValueError("Audio matches are inconsistent or drift exceeds 80 ms. "
                         "Check the recordings, or supply a measured --offset.")
    return offset + float(np.median(checks)), confidence


def sync_pair(video, audio, out, offset=None, step=(1, 2)):
    """Write `out`: the video with `audio` as its only sound, in sync.
    Returns the sync info that is also saved as <out>.sync.json."""
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        sys.exit("ffmpeg not found. Install it first.")
    n, total = step
    if offset is not None:
        method, confidence = "manual", None
        print(f"Using manual offset: {offset:+.3f} s")
    else:
        stage = Stage(n, total, f"Matching {os.path.basename(audio)} to {os.path.basename(video)}")
        va = decode_mono(ffmpeg, video, SEARCH_SECONDS)
        stage.progress(0.4)
        ma = decode_mono(ffmpeg, audio, SEARCH_SECONDS)
        stage.progress(0.8)
        try:
            offset, confidence = verified_offset(va, ma)
        except ValueError as exc:
            sys.exit(f"{os.path.basename(video)}: {exc}")
        method = "verified correlation"
        stage.done(f"offset {offset:+.3f} s, confidence {confidence:.0f}")

    stage = Stage(n + 1, total, "Putting the voice onto the video")
    pending = os.path.splitext(out)[0] + "-temp.mp4"
    if offset >= 0:
        cmd = [ffmpeg, "-y", "-v", "error", "-i", video, "-i", audio,
               "-af", f"adelay={round(offset * 1000)}:all=1,apad"]
    else:
        cmd = [ffmpeg, "-y", "-v", "error", "-i", video, "-ss", f"{-offset:.3f}", "-i", audio,
               "-af", "apad"]
    cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-shortest", pending]
    run_with_progress(cmd, media_duration(ffmpeg, video), stage)
    os.replace(pending, out)
    stage.done()
    info = {"video": os.path.basename(video), "audio": os.path.basename(audio),
            "offset_seconds": offset, "method": method, "confidence": confidence,
            "original_audio_removed": True}
    with open(os.path.splitext(out)[0] + ".sync.json", "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)
    return info


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", help="screen recording (its audio is discarded)")
    p.add_argument("audio", help="voice recording (the keeper)")
    p.add_argument("out", help="synced output .mp4")
    p.add_argument("--offset", type=float, default=None, help="manual offset in seconds, skips detection")
    args = p.parse_args()
    for f in (args.video, args.audio):
        if not os.path.exists(f):
            sys.exit(f"File not found: {f}")
    sync_pair(os.path.abspath(args.video), os.path.abspath(args.audio), os.path.abspath(args.out), args.offset)


if __name__ == "__main__":
    main()
