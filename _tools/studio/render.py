#!/usr/bin/env python3
"""Render the final video from a list of kept ranges.

The editor webapp posts the segments the user decided to keep (in seconds, in
order) plus an audio gain. This stitches those ranges back together with one
ffmpeg filter_complex (trim + concat, frame accurate), boosts the audio, and
writes the final file. Re-encode is required because the cuts make a stream
copy impossible.

Used by editor/app.py. Also runnable on its own for testing:
    python editor/render.py synced.mp4 out.mp4 --segments "0,26 34,396" --gain 4
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from functools import lru_cache


class ExportCancelled(Exception):
    """Raised inside an export when the user presses Cancel."""


# The export thread sets JOB.token; every ffmpeg it starts registers there so
# Cancel can stop it at once. Other work (preview, proxy) is never affected.
JOB = threading.local()


class CancelToken:
    def __init__(self):
        self.cancelled = False
        self.procs = []

    def cancel(self):
        self.cancelled = True
        for proc in list(self.procs):
            try:
                proc.kill()
            except OSError:
                pass


def find_ffmpeg():
    path = shutil.which("ffmpeg")
    if path:
        return path
    fallback = os.path.expandvars(
        r"%LOCALAPPDATA%\Python\pythoncore-3.14-64\Scripts\ffmpeg.exe")
    return fallback if os.path.exists(fallback) else None


def find_ffprobe():
    path = shutil.which("ffprobe")
    if path:
        return path
    fallback = os.path.expandvars(
        r"%LOCALAPPDATA%\Python\pythoncore-3.14-64\Scripts\ffprobe.exe")
    return fallback if os.path.exists(fallback) else None


# Quick Sync (h264_qsv) uses the Intel iGPU's hardware H.264 encoder. On a
# machine with no dedicated GPU it renders several times faster than the CPU
# software encoder (libx264) and barely touches the CPU. Probe for it once and
# fall back to libx264 if the ffmpeg build or the driver does not support it.
_CPU_ENCODE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]
_qsv_ok = None


@lru_cache(maxsize=4)
def video_encode_args(ffmpeg):
    """Fastest working H.264 encoder args. Prefers Intel Quick Sync, falls back
    to CPU libx264. The QSV probe runs once and is cached."""
    for args in (["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "21"],
                 ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "21", "-qp_p", "23"]):
        try:
            result = subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi",
                "-i", "color=s=256x256:d=0.1", *args, "-f", "null", "-"],
                capture_output=True, timeout=10)
            if result.returncode == 0:
                return args
        except (subprocess.SubprocessError, OSError):
            pass
    global _qsv_ok
    if _qsv_ok is None:
        try:
            r = subprocess.run(
                [ffmpeg, "-v", "error", "-f", "lavfi",
                 "-i", "color=c=black:s=256x256:d=0.1",
                 "-c:v", "h264_qsv", "-f", "null", "-"],
                capture_output=True, timeout=30)
            _qsv_ok = r.returncode == 0
        except (subprocess.SubprocessError, OSError):
            _qsv_ok = False
    if _qsv_ok:
        return ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "23"]
    return list(_CPU_ENCODE)


def run_encode(ffmpeg, build_cmd, total=0.0, on_progress=None):
    """Run an ffmpeg encode with the best encoder, retrying once on the CPU
    encoder if Quick Sync errors out mid-run. `build_cmd(venc)` returns the
    full argv given a list of video-codec args."""
    venc = video_encode_args(ffmpeg)
    try:
        run_ffmpeg(build_cmd(venc), total, on_progress)
    except RuntimeError:
        if "libx264" in venc:
            raise
        run_ffmpeg(build_cmd(list(_CPU_ENCODE)), total, on_progress)


def _parse_ts(ts):
    """ffmpeg out_time '00:00:03.500000' -> seconds, or None."""
    try:
        h, m, s = ts.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    except (ValueError, AttributeError):
        return None


def run_ffmpeg(cmd, total=0.0, on_progress=None):
    """Run ffmpeg, streaming its progress. `cmd` should request progress on
    stdout (-progress pipe:1 -nostats). Calls on_progress(fraction 0..1) as it
    goes. Raises a RuntimeError with the real message on failure."""
    # A file prevents ffmpeg's stderr pipe filling while stdout is being read.
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as errors:
        _run_ffmpeg(cmd, total, on_progress, errors)


def _run_ffmpeg(cmd, total, on_progress, errors):
    token = getattr(JOB, "token", None)
    if token and token.cancelled:
        raise ExportCancelled("Export cancelled")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errors,
                            stdin=subprocess.DEVNULL,
                            text=True, encoding="utf-8", errors="replace")
    if token:
        token.procs.append(proc)
    try:
        for line in proc.stdout:
            line = line.strip()
            if on_progress and total > 0 and line.startswith("out_time="):
                sec = _parse_ts(line.split("=", 1)[1])
                if sec is not None:
                    on_progress(min(sec / total, 0.999))
    finally:
        proc.stdout.close()
    proc.wait()
    if token:
        token.procs.remove(proc)
        if token.cancelled:
            raise ExportCancelled("Export cancelled")
    if proc.returncode != 0:
        errors.seek(0)
        tail = errors.read().strip().splitlines()
        raise RuntimeError(" ".join(tail[-3:]) if tail else "ffmpeg failed")
    if on_progress:
        on_progress(1.0)


def probe_av(path, ffprobe=None):
    """Return (has_audio, duration_seconds) for a media file."""
    ffprobe = ffprobe or find_ffprobe()
    cmd = [ffprobe, "-v", "error", "-show_entries",
           "stream=codec_type:format=duration", "-of", "json", path]
    data = json.loads(subprocess.run(cmd, capture_output=True, check=True).stdout)
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams", []))
    duration = float(data.get("format", {}).get("duration", 0) or 0)
    return has_audio, duration


_FADE_S = 0.01   # 10 ms micro-fade at each interior cut point; removes pops without audible fade


CLUSTER_GAP = 4.0   # removed stretches longer than this are skipped by seeking, not decoded


def probe_fps(path, ffprobe=None):
    ffprobe = ffprobe or find_ffprobe()
    out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=r_frame_rate", "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip()
    num, _, den = out.partition("/")
    try:
        return float(num) / float(den or 1)
    except ValueError:
        return 30.0


MUTE_DB = -60.0      # a clip volume at or below this is silent


def as_clip(r):
    """(start, end) or (start, end, volume_db, fade_in, fade_out) -> 5-tuple."""
    s, e = float(r[0]), float(r[1])
    vol = float(r[2]) if len(r) > 2 else 0.0
    fin = float(r[3]) if len(r) > 3 else 0.0
    fout = float(r[4]) if len(r) > 4 else 0.0
    return (s, e, vol, max(0.0, fin), max(0.0, fout))


def joinable(prev, cur):
    """Neighbouring clips merge only if their audio settings allow one cut."""
    return prev[2] == cur[2] and not prev[4] and not cur[3]


def snap_to_frames(segments, fps):
    """Cut on exact frame boundaries so every clip's picture and sound have
    identical length. Without this each cut can differ by part of a frame and
    concat pads the shorter stream, so sound drifts against picture.
    Returns (start, end, volume_db, fade_in, fade_out) tuples."""
    out = []
    for c in sorted((as_clip(r) for r in segments), key=lambda c: c[0]):
        # round outward: snapping may keep a sliver more pause, never less speech
        a, b = math.floor(c[0] * fps + 1e-6) / fps, math.ceil(c[1] * fps - 1e-6) / fps
        if b - a < 1 / fps - 1e-9:
            continue
        clip = (a, b, c[2], c[3], c[4])
        if out and a <= out[-1][1] + 1e-9:
            prev = out[-1]
            if joinable(prev, clip):
                out[-1] = (prev[0], max(prev[1], b), prev[2], prev[3], clip[4])
                continue
            a = prev[1]                      # touching clips with different audio: keep both
            if b - a < 1 / fps - 1e-9:
                continue
            clip = (a, b, c[2], c[3], c[4])
        out.append(clip)
    return out


def edit_length(segments, fps):
    return sum(c[1] - c[0] for c in snap_to_frames(segments, fps))


def edit_time_of(source_t, segments, fps):
    """Where source time `source_t` lands in the exported edit (the frame-snapped
    clips build_edit cuts). A time inside a removed stretch maps to the start of
    the next kept clip."""
    acc = 0.0
    for c in snap_to_frames(segments, fps):
        if source_t < c[0]:
            return acc
        if source_t <= c[1]:
            return acc + (source_t - c[0])
        acc += c[1] - c[0]
    return acc


def build_edit(video, segments, gain_db=0.0, normalize=False, fps=None):
    """Return (input_args, filter_graph, video_label, audio_label) that cut the
    kept `segments` (start, end seconds) out of `video` and join them.

    Kept ranges are grouped; each group is its own input opened with a fast
    seek (-ss before -i), so long removed stretches are never decoded. That
    makes exports faster and keeps progress moving steadily. Each range gets a
    10 ms audio fade at every interior cut so cuts never click."""
    fps = fps or probe_fps(video)
    segs = snap_to_frames(segments, fps)
    if not segs:
        raise ValueError("No kept segments to render. Revive at least one part.")
    half = 0.5 / fps   # frame times sit on the grid; bounds half a frame early pick whole frames
    groups = []
    for clip in segs:
        if groups and clip[0] - groups[-1][-1][1] <= CLUSTER_GAP:
            groups[-1].append(clip)
        else:
            groups.append([clip])
    inputs, chains, pads = [], [], []
    n, k = len(segs), 0
    for gi, group in enumerate(groups):
        x0, x1 = group[0][0], group[-1][1]
        inputs += ["-ss", f"{x0:.6f}", "-t", f"{x1 - x0 + 0.5:.6f}", "-i", video]
        for s, e, vol, fin, fout in group:
            a, b = s - x0, e - x0
            chains.append(f"[{gi}:v]trim=start={max(0.0, a - half):.6f}:end={b - half:.6f},setpts=PTS-STARTPTS[v{k}]")
            dur = e - s
            micro = min(_FADE_S, dur * 0.25) if n > 1 else 0.0
            aud = f"[{gi}:a]atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS"
            if vol <= MUTE_DB:
                aud += ",volume=0"
            elif abs(vol) > 1e-6:
                aud += f",volume={vol:.2f}dB"
            # the clip's own fades, else a 10 ms micro-fade at interior cuts (no clicks)
            fade_in = min(fin, dur) if fin > 0 else (micro if k > 0 else 0.0)
            fade_out = min(fout, dur) if fout > 0 else (micro if k < n - 1 else 0.0)
            if fade_in > 0.005:
                aud += f",afade=t=in:st=0:d={fade_in:.4f}"
            if fade_out > 0.005:
                aud += f",afade=t=out:st={max(0.0, dur - fade_out):.4f}:d={fade_out:.4f}"
            chains.append(aud + f"[a{k}]")
            pads.append(f"[v{k}][a{k}]")
            k += 1
    chains.append(f"{''.join(pads)}concat=n={n}:v=1:a=1[vc][ac]")
    chains.append("[vc]format=yuv420p[vout]")
    afilters = []
    if abs(gain_db) > 1e-6:
        afilters.append(f"volume={gain_db}dB")
    if normalize:
        afilters.append("loudnorm=I=-14:TP=-1.5:LRA=11")
    audio_label = "[ac]"
    if afilters:
        chains.append(f"[ac]{','.join(afilters)}[aout]")
        audio_label = "[aout]"
    return inputs, ";".join(chains), "[vout]", audio_label


def render(video, segments, output, gain_db=0.0, normalize=False, ffmpeg=None,
           on_progress=None, preview=False):
    """Render `output` from the kept `segments` of `video`. Returns output path."""
    ffmpeg = ffmpeg or find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found.")

    total = edit_length(segments, probe_fps(video))
    # An unchanged picture needs no video encode, even when audio is boosted.
    plain = all(as_clip(r)[2:] == (0.0, 0.0, 0.0) for r in segments)
    if not preview and plain and len(segments) == 1 and abs(segments[0][0]) < 0.001:
        _, duration = probe_av(video)
        if abs(segments[0][1] - duration) < 0.05:
            filters = []
            if gain_db:
                filters.append(f"volume={gain_db}dB")
            if normalize:
                filters.append("loudnorm=I=-14:TP=-1.5:LRA=11")
            audio = ["-af", ",".join(filters), "-c:a", "aac", "-b:a", "192k"] if filters else ["-c:a", "copy"]
            run_ffmpeg([ffmpeg, "-y", "-v", "error", "-progress", "pipe:1", "-nostats",
                "-i", video, "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
                *audio, "-movflags", "+faststart", output], total, on_progress)
            return output
    edit_inputs, graph, vlabel, alabel = build_edit(video, segments, gain_db, normalize)
    if preview:
        graph += f";{vlabel}scale=w='min(960,iw)':h='min(540,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2[preview]"
        vlabel = "[preview]"

    # Write the graph to a script file: a long edit can blow past the Windows
    # command-line length limit if passed inline.
    fd, graph_file = tempfile.mkstemp(suffix=".txt", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(graph)
        def build(venc):
            return [
                ffmpeg, "-y", "-v", "error", "-progress", "pipe:1", "-nostats",
                *edit_inputs,
                "-filter_complex_script", graph_file,
                "-map", vlabel, "-map", alabel,
                *venc,
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                output,
            ]
        if preview:
            run_ffmpeg(build(["-c:v", "libx264", "-preset", "ultrafast", "-crf", "25", "-threads", "2"]), total, on_progress)
        else:
            run_encode(ffmpeg, build, total, on_progress)
    finally:
        os.remove(graph_file)
    return output


def stitch(inputs, output, width, height, fps, ffmpeg=None, ffprobe=None,
           on_progress=None):
    """Concatenate finished video files in order into `output`. Each input is
    scaled and padded to width x height at fps so clips of slightly different
    specs join without glitches. Clips that have no audio get silence so the
    stitch still works."""
    ffmpeg = ffmpeg or find_ffmpeg()
    ffprobe = ffprobe or find_ffprobe()
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found.")
    if not inputs:
        raise ValueError("No clips to stitch.")
    if len(inputs) == 1:
        raise ValueError("Stitch needs more than one clip; render directly instead.")

    metas = [probe_av(p, ffprobe) for p in inputs]      # (has_audio, duration)
    total = sum(dur for _has, dur in metas)

    # one ffmpeg input per clip, plus a silent input for each audioless clip
    cmd_inputs = []
    for p in inputs:
        cmd_inputs += ["-i", p]
    silence_for = {}
    nxt = len(inputs)
    for i, (has_audio, dur) in enumerate(metas):
        if not has_audio:
            cmd_inputs += ["-f", "lavfi", "-t", f"{max(dur, 0.1):.3f}",
                           "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
            silence_for[i] = nxt
            nxt += 1

    chains, pads = [], []
    for i, (has_audio, _dur) in enumerate(metas):
        chains.append(
            f"[{i}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},"
            f"format=yuv420p[v{i}]")
        a_in = f"[{i}:a]" if has_audio else f"[{silence_for[i]}:a]"
        chains.append(
            f"{a_in}aresample=48000,aformat=sample_fmts=fltp:"
            f"channel_layouts=stereo[a{i}]")
        pads.append(f"[v{i}][a{i}]")
    chains.append(f"{''.join(pads)}concat=n={len(inputs)}:v=1:a=1[vo][ao]")
    graph = ";".join(chains)

    fd, graph_file = tempfile.mkstemp(suffix=".txt", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(graph)
        def build(venc):
            return [ffmpeg, "-y", "-v", "error", "-progress", "pipe:1",
                    "-nostats"] + cmd_inputs + [
                "-filter_complex_script", graph_file,
                "-map", "[vo]", "-map", "[ao]",
                *venc,
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                output]
        run_encode(ffmpeg, build, total, on_progress)
    finally:
        os.remove(graph_file)
    return output


def render_sequence(video, segments, items, output, width, height, fps,
                    gain_db=0.0, normalize=False, ffmpeg=None, ffprobe=None,
                    on_progress=None, overlays=None):
    """Cut the edit and join it with finished clips (hook, outro) in ONE encode.

    `items` is the final order: {"kind": "edit"} once, plus {"kind": "file",
    "path": ...} entries. Unlike render() followed by stitch(), the edit is
    never encoded twice, so a hook adds only its own length to export time.
    Gain applies to the edit only; loudness normalization applies to the
    joined result so the hook and the edit land at the same level.

    `overlays` are motion graphics laid over the edit: {"path", "at" (seconds
    into the cut edit), "dur", "in" (seconds into the overlay file), "vol" dB}.
    Their picture covers the edit for `dur`; their sound (SFX) mixes under the
    voice. Done in the same encode pass."""
    ffmpeg = ffmpeg or find_ffmpeg()
    ffprobe = ffprobe or find_ffprobe()
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found.")
    if sum(1 for it in items if it.get("kind") == "edit") != 1:
        raise ValueError("The sequence must contain the edit exactly once.")
    edit_inputs, edit_graph, vlabel, alabel = build_edit(video, segments, gain_db, False)
    edit_seconds = edit_length(segments, probe_fps(video))

    norm = (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p")
    anorm = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    chains = [edit_graph,
              f"{vlabel}{norm}[ve]", f"{alabel}{anorm}[ae]"]
    cmd_inputs = list(edit_inputs)
    pads, total = [], edit_seconds
    nxt = edit_inputs.count("-i")
    vcur, acur = "[ve]", "[ae]"
    for n, ov in enumerate(overlays or []):
        at, dur, off = float(ov["at"]), float(ov["dur"]), float(ov.get("in") or 0)
        if dur <= 0 or at >= edit_seconds:
            continue
        dur = min(dur, edit_seconds - at)
        has_audio, _ = probe_av(ov["path"], ffprobe)
        idx = nxt
        cmd_inputs += ["-i", ov["path"]]
        nxt += 1
        chains.append(f"[{idx}:v]trim=start={off:.3f}:duration={dur:.3f},setpts=PTS-STARTPTS+{at:.3f}/TB,"
                      f"{norm}[ov{n}]")
        chains.append(f"{vcur}[ov{n}]overlay=eof_action=pass:enable='between(t,{at:.3f},{at + dur:.3f})'[ve{n}]")
        vcur = f"[ve{n}]"
        vol = float(ov.get("vol") or 0)
        if has_audio and vol > MUTE_DB:
            chains.append(f"[{idx}:a]atrim=start={off:.3f}:duration={dur:.3f},asetpts=PTS-STARTPTS,"
                          f"adelay={round(at * 1000)}:all=1,{anorm},volume={vol:.2f}dB[oa{n}]")
            chains.append(f"{acur}[oa{n}]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[ae{n}]")
            acur = f"[ae{n}]"
    if vcur != "[ve]" or acur != "[ae]":
        chains.append(f"{vcur}null[vE]")
        chains.append(f"{acur}anull[aE]")
        vcur, acur = "[vE]", "[aE]"
    for it in items:
        if it.get("kind") == "edit":
            pads.append(f"{vcur}{acur}")
            continue
        has_audio, dur = probe_av(it["path"], ffprobe)
        total += dur
        idx = nxt
        cmd_inputs += ["-i", it["path"]]
        nxt += 1
        if has_audio:
            a_in = f"[{idx}:a]"
        else:
            cmd_inputs += ["-f", "lavfi", "-t", f"{max(dur, 0.1):.3f}",
                           "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
            a_in = f"[{nxt}:a]"
            nxt += 1
        chains.append(f"[{idx}:v]{norm}[v{idx}x]")
        vol = float(it.get("vol") or 0)
        gain = ",volume=0" if vol <= MUTE_DB else (f",volume={vol:.2f}dB" if abs(vol) > 1e-6 else "")
        chains.append(f"{a_in}{anorm}{gain}[a{idx}x]")
        pads.append(f"[v{idx}x][a{idx}x]")
    chains.append(f"{''.join(pads)}concat=n={len(pads)}:v=1:a=1[vo][ao]")
    out_audio = "[ao]"
    if normalize:
        chains.append("[ao]loudnorm=I=-14:TP=-1.5:LRA=11[aon]")
        out_audio = "[aon]"

    fd, graph_file = tempfile.mkstemp(suffix=".txt", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(";".join(chains))
        def build(venc):
            return [ffmpeg, "-y", "-v", "error", "-progress", "pipe:1", "-nostats",
                    *cmd_inputs, "-filter_complex_script", graph_file,
                    "-map", "[vo]", "-map", out_audio, *venc,
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", output]
        run_encode(ffmpeg, build, total, on_progress)
    finally:
        os.remove(graph_file)
    return output


def _parse_segments(spec):
    out = []
    for pair in spec.split():
        s, e = pair.split(",")
        out.append((float(s), float(e)))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", help="the synced video to cut from")
    p.add_argument("output", help="final file to write")
    p.add_argument("--segments", required=True,
                   help='kept ranges, e.g. "0,26 34,396" (seconds)')
    p.add_argument("--gain", type=float, default=0.0, help="audio gain in dB")
    p.add_argument("--normalize", action="store_true",
                   help="normalize loudness to -14 LUFS")
    args = p.parse_args()
    try:
        out = render(os.path.abspath(args.video), _parse_segments(args.segments),
                     os.path.abspath(args.output), args.gain, args.normalize)
    except Exception as exc:  # noqa: BLE001 - surface a clean message to the CLI
        sys.exit(f"Render failed: {exc}")
    print(f"Done: {out}")


if __name__ == "__main__":
    main()
