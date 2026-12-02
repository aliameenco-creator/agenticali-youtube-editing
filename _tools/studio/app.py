#!/usr/bin/env python3
"""CapCut-lite review editor for the AgenticAli pipeline.

Normally started by _tools/studio/edit.py, which syncs the recordings first.
To open an already synced video directly:

    python _tools/studio/app.py "videos/<folder>/build/edit/<name>-synced.mp4"

Everything is kept inside that video's folder (see video_paths): exports go to
exports/, hooks and b-roll are picked from build/, and the playback cache and
settings live in build/edit/.

Requires: fastapi, uvicorn (plus ffmpeg/ffprobe on PATH).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
import time
import math
import re
import tempfile
import hashlib
import atexit
import logging
import socket
import urllib.request
import uuid

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import render as render_mod
import silence
import start as start_mod
import claude_api

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}


def video_paths(video):
    """The workspace folders for a video at videos/<folder>/build/edit/x.mp4.
    The video folder is the nearest parent holding raw/ (or exports/); a video
    outside that layout uses its own folder."""
    folder = os.path.dirname(os.path.abspath(video))
    root, probe = folder, folder
    while True:
        if os.path.isdir(os.path.join(probe, "raw")) or os.path.isdir(os.path.join(probe, "exports")):
            root = probe
            break
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    edit = os.path.join(root, "build", "edit")
    return {"root": root, "exports": os.path.join(root, "exports"), "build": os.path.join(root, "build"),
            "raw": os.path.join(root, "raw"), "edit": edit, "cache": os.path.join(edit, "cache")}


# Set for the opened video by main(). Placeholders keep imports (tests) working.
_PATHS = video_paths(os.path.join(HERE, "x.mp4"))
RENDERS = _PATHS["exports"]                  # every finished video lands here
CLIPS = _PATHS["build"]                      # hooks, outros, b-roll
FOOTAGE = _PATHS["raw"]
CLIP_ROOTS = (CLIPS, RENDERS, FOOTAGE)       # where stitch clips may come from
# Filled in by main() before the server starts. One project per launch.
PROJECT = {}


def find_ffprobe():
    path = shutil.which("ffprobe")
    if path:
        return path
    fallback = os.path.expandvars(
        r"%LOCALAPPDATA%\Python\pythoncore-3.14-64\Scripts\ffprobe.exe")
    return fallback if os.path.exists(fallback) else None


def probe_fps_duration(video):
    """Return (fps, duration_seconds) for the video via ffprobe."""
    ffprobe = find_ffprobe()
    if not ffprobe:
        raise RuntimeError("ffprobe not found (it ships with ffmpeg).")
    cmd = [ffprobe, "-v", "error", "-select_streams", "v:0",
           "-show_entries", "stream=r_frame_rate", "-show_entries",
           "format=duration", "-of", "json", video]
    data = json.loads(subprocess.run(cmd, capture_output=True, check=True).stdout)
    rate = data["streams"][0]["r_frame_rate"]
    num, _, den = rate.partition("/")
    fps = float(num) / float(den or 1)
    duration = float(data["format"]["duration"])
    return fps, duration


def probe_spec(video):
    """Return (width, height, fps) for the video via ffprobe."""
    ffprobe = find_ffprobe()
    if not ffprobe:
        raise RuntimeError("ffprobe not found (it ships with ffmpeg).")
    cmd = [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
           "stream=width,height,r_frame_rate", "-of", "json", video]
    s = json.loads(subprocess.run(cmd, capture_output=True, check=True).stdout)["streams"][0]
    num, _, den = s["r_frame_rate"].partition("/")
    return int(s["width"]), int(s["height"]), round(float(num) / float(den or 1), 3)


# ---- background work with progress ----------------------------------------
# Every slow job (waveform, filmstrip, playback preview) reports here so the UI
# can show percent done and an estimate of the time remaining.
TASKS = {}
TASKS_LOCK = threading.Lock()


def eta_seconds(started, frac):
    """Remaining seconds from the average rate so far, or None while too early."""
    elapsed = time.monotonic() - started
    if frac <= 0.02 or elapsed < 0.5:
        return None
    return max(0.0, elapsed * (1 - frac) / frac)


def task_progress(name, label):
    """Register a running task and return its on_progress(fraction) callback."""
    with TASKS_LOCK:
        TASKS[name] = {"name": name, "label": label, "fraction": 0.0,
                       "started": time.monotonic(), "active": True, "error": None}
    def update(frac):
        task = TASKS.get(name)
        if task and task["active"]:
            task["fraction"] = max(task["fraction"], min(1.0, float(frac)))
    return update


def task_finish(name, error=None):
    task = TASKS.get(name)
    if task:
        task.update(active=False, fraction=1.0 if not error else task["fraction"],
                    error=str(error) if error else None,
                    elapsed=round(time.monotonic() - task["started"], 1))


PEAK_SR = 8000          # decode audio at this rate before bucketing
PEAKS_PER_SEC = 100     # waveform resolution: ~100 amplitude points per second
MAX_PEAKS = 400000      # safety cap on payload size (keeps 100/s up to ~66 min)


def compute_peaks(video, duration=0.0, on_progress=None):
    """Decode the whole audio track to mono PCM and reduce it to amplitude peaks
    (0..1) at ~PEAKS_PER_SEC per second across the source. The timeline draws
    these as a waveform. Returns [] if ffmpeg/numpy is unavailable or the file
    has no audio, so the UI degrades to no waveform instead of breaking.
    Progress is the decoded byte count against the expected PCM size."""
    ffmpeg = render_mod.find_ffmpeg()
    if not ffmpeg:
        return []
    cmd = [ffmpeg, "-v", "error", "-i", video, "-map", "a:0?", "-ac", "1",
           "-ar", str(PEAK_SR), "-f", "s16le", "-"]
    expected = max(1, duration * PEAK_SR * 2)
    chunks, read = [], 0
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL)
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
    raw = b"".join(chunks)
    if not raw:
        return []
    try:
        import numpy as np
    except ImportError:
        return []
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if samples.size == 0:
        return []
    seconds = samples.size / PEAK_SR
    buckets = int(min(MAX_PEAKS, max(1, round(seconds * PEAKS_PER_SEC))))
    buckets = min(buckets, samples.size)
    # Bucket edges at exact times. (A whole-number samples-per-bucket used to drop the remainder, so the
    # waveform drifted ahead of the audio: ~5 s off by the end of an hour-long recording.)
    edges = np.round(np.arange(buckets) * (samples.size / buckets)).astype(np.int64)
    peaks = np.maximum.reduceat(np.abs(samples), edges) / 32768.0
    peaks = np.power(peaks, 0.7)        # gentle gamma: lift quiet speech so it's visible
    return [round(float(p), 3) for p in peaks]


def list_clips():
    """Finished videos available to stitch, from build/ and exports/."""
    out = []
    for root, prefix in ((CLIPS, "build"), (RENDERS, "exports")):
        if not os.path.isdir(root):
            continue
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if os.path.join(dirpath, d) != os.path.dirname(PROXY_CACHE)]   # build/edit is the pipeline's own
            for fn in sorted(files):
                if os.path.splitext(fn)[1].lower() in VIDEO_EXTS:
                    full = os.path.join(dirpath, fn)
                    label = (prefix + "/" + os.path.relpath(full, root)).replace("\\", "/")
                    out.append({"label": label, "path": full})
    return out


def is_allowed_clip(path):
    """Only allow stitch inputs that live under build/ exports/ raw/."""
    rp = os.path.realpath(path)
    for root in CLIP_ROOTS:
        try:
            if os.path.commonpath([rp, os.path.realpath(root)]) == os.path.realpath(root):
                return True
        except ValueError:
            pass
    return False


def load_segments(cuts_json, fps, duration):
    """Turn Auto-Editor v1 chunks into second-based segments.

    Each chunk is [start_frame, end_frame, speed]; speed 1 means keep, anything
    else (0 or 99999) means the silence was cut. Frames convert to seconds with
    the timeline fps. If the cut list is missing, fall back to one kept block."""
    if not os.path.exists(cuts_json):
        return [{"start": 0.0, "end": round(duration, 3), "kept": True}]
    with open(cuts_json, encoding="utf-8") as f:
        data = json.load(f)
    segments = []
    for chunk in data.get("chunks", []):
        start_f, end_f, speed = chunk[0], chunk[1], chunk[2]
        segments.append({
            "start": round(start_f / fps, 3),
            "end": round(end_f / fps, 3),
            "kept": abs(float(speed) - 1.0) < 1e-6,
        })
    return segments or [{"start": 0.0, "end": round(duration, 3), "kept": True}]


def safe_name(name):
    """Turn a typed title into a safe file/folder name for Windows."""
    name = (name or "").strip()
    for ch in '<>:"/\\|?*':
        name = name.replace(ch, " ")
    name = " ".join(name.split()).strip(" .")   # collapse spaces, no trailing dots
    return name[:80]


def merge_kept(segments):
    """Kept clips as (start, end, volume_db, fade_in, fade_out), touching clips
    joined when their audio settings allow it, so the renderer makes the
    fewest cuts."""
    def num(seg, key):
        v = seg.get(key, 0) or 0
        return float(v) if isinstance(v, (int, float)) and math.isfinite(v) else 0.0
    kept = sorted(((s["start"], s["end"], max(-120.0, min(24.0, num(s, "vol"))),
                    max(0.0, min(10.0, num(s, "fin"))), max(0.0, min(10.0, num(s, "fout"))))
                   for s in segments if s.get("kept")), key=lambda r: r[0])
    merged = []
    for clip in kept:
        if merged and clip[0] - merged[-1][1] < 1e-3 and render_mod.joinable(merged[-1], clip):
            p = merged[-1]
            merged[-1] = (p[0], max(p[1], clip[1]), p[2], p[3], clip[4])
        else:
            merged.append(clip)
    return merged


app = FastAPI()


@app.middleware("http")
async def no_cache(request, call_next):
    """Never let the browser cache the UI. Stale app.js/index.html silently
    break the editor (e.g. keyboard shortcuts stop firing) after an update."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index():
    """The editor, or the start screen while no video is open."""
    return FileResponse(os.path.join(STATIC, "index.html" if PROJECT else "start.html"))


@app.get("/start")
def start_page():
    return FileResponse(os.path.join(STATIC, "start.html"))


@app.get("/media/{name}")
def media(name: str):
    """The open video, served with range requests so the player can seek."""
    if not PROJECT or name != PROJECT["video_name"]:
        raise HTTPException(404)
    return FileResponse(PROJECT["video"])


@app.get("/project")
def project(tab: str = ""):
    if not PROJECT:
        raise HTTPException(404, "No video open.")
    if tab:
        claude_api.WRITER["tab"] = tab          # the newest tab becomes the only one allowed to save
    return JSONResponse({
        "name": PROJECT["name"],
        "video_url": "/media/" + urllib.parse.quote(PROJECT["video_name"]),
        "fps": PROJECT["fps"],
        "duration": PROJECT["duration"],
        "segments": PROJECT["segments"],
        "sync": PROJECT.get("sync"),
        "export_speed": load_speed(),
        "export_folder": load_settings().get("export_folder"),
        "renders_folder": RENDERS,
        "saved": load_saved(),
        "silence_threshold_db": PROJECT.get("threshold"),
    })


# ---- autosave (like CapCut's drafts) --------------------------------------------
# Every edit is written next to the video as <name>.studio.json, atomically, so
# a crash or power cut loses nothing. It is only reloaded for the same file.
def save_path():
    return os.path.splitext(PROJECT["video"])[0] + ".studio.json"


def load_saved():
    path = save_path()
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if data.get("source") != media_key(PROJECT["video"]):
        return None          # the video was re-synced; its old edit no longer applies
    return data.get("edit")


class SaveRequest(BaseModel):
    edit: dict
    tab: str = ""


@app.post("/save")
def save(req: SaveRequest):
    writer = claude_api.WRITER["tab"]
    if writer and req.tab != writer:
        raise HTTPException(409, "This video is open in a newer Studio tab; this tab is read-only.")
    path = save_path()
    pending = path + ".tmp"
    payload = {"version": 1, "source": media_key(PROJECT["video"]), "saved_at": time.time(), "edit": req.edit}
    with open(pending, "w", encoding="utf-8") as f:
        json.dump(payload, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(pending, path)
    return {"saved_at": payload["saved_at"]}


@app.get("/clips")
def clips():
    return {"clips": list_clips()}


@app.get("/tasks")
def tasks():
    """Background work in flight (and recently finished) with time estimates."""
    out = []
    for task in list(TASKS.values()):
        item = {k: v for k, v in task.items() if k != "started"}
        item["percent"] = round(task["fraction"] * 100, 1)
        if task["active"]:
            item["elapsed"] = round(time.monotonic() - task["started"], 1)
            item["eta_seconds"] = eta_seconds(task["started"], task["fraction"])
        out.append(item)
    return {"tasks": out}


# Per-file caches for things derived from media (peaks, filmstrips). Keyed by
# path + size + mtime so a replaced file is never served stale data.
DERIVED = {}
DERIVED_LOCKS = {}
DERIVED_GUARD = threading.Lock()


def media_key(path):
    st = os.stat(path)
    return hashlib.sha256(json.dumps([os.path.realpath(path), st.st_size, st.st_mtime_ns]).encode()).hexdigest()[:32]


def derived(kind, path, build):
    """Compute build() once per (kind, file); concurrent callers wait for it."""
    key = (kind, media_key(path))
    with DERIVED_GUARD:
        lock = DERIVED_LOCKS.setdefault(key, threading.Lock())
    with lock:
        if key not in DERIVED:
            DERIVED[key] = build()
        return DERIVED[key]


def peaks_for(path, duration, task_name, label):
    def build():
        update = task_progress(task_name, label)
        try:
            return compute_peaks(path, duration, update)
        finally:
            task_finish(task_name)
    return derived("peaks", path, build)


@app.get("/waveform")
def waveform():
    """Amplitude peaks for the timeline. Computed once (in the background from
    launch, with progress in /tasks) then cached for the life of the process."""
    peaks = peaks_for(PROJECT["video"], PROJECT["duration"], "waveform", "Reading audio waveform")
    return {"peaks": peaks, "duration": PROJECT["duration"]}


# ---- filmstrip thumbnails --------------------------------------------------
THUMB_W, THUMB_H, THUMB_COLS, THUMB_MAX = 128, 72, 20, 300


def build_filmstrip(path, duration, on_progress=None):
    """One JPEG sprite of evenly spaced frames, used to tile clip filmstrips
    like CapCut. Long files decode keyframes only, which is far faster and
    plenty for thumbnails."""
    interval = max(0.5, duration / THUMB_MAX)
    count = max(1, math.ceil(duration / interval))
    rows = math.ceil(count / THUMB_COLS)
    out = os.path.join(PREVIEW_DIR.name, f"film-{media_key(path)}.jpg")
    if not os.path.exists(out):
        ffmpeg = render_mod.find_ffmpeg()
        fast = ["-skip_frame", "nokey"] if duration > 300 else []
        vf = (f"fps=1/{interval:.4f},scale={THUMB_W}:{THUMB_H}:force_original_aspect_ratio=decrease,"
              f"pad={THUMB_W}:{THUMB_H}:(ow-iw)/2:(oh-ih)/2:color=black")
        # Frames stream out raw so progress is real (a tile filter only emits at
        # the very end), then a second quick pass packs them into one JPEG.
        frame_bytes = THUMB_W * THUMB_H * 3
        proc = subprocess.Popen([ffmpeg, "-v", "error", *fast, "-i", path, "-an", "-vf", vf,
                                 "-frames:v", str(count), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        frames = bytearray()
        try:
            while True:
                chunk = proc.stdout.read(frame_bytes * 8)
                if not chunk:
                    break
                frames += chunk
                if on_progress:
                    on_progress(min(0.97, len(frames) / frame_bytes / count))
        finally:
            proc.stdout.close()
            proc.wait()
        got = len(frames) // frame_bytes
        if not got:
            raise RuntimeError("No frames decoded for thumbnails.")
        pending = out + ".pending.jpg"
        subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                        "-s", f"{THUMB_W}x{THUMB_H}", "-i", "-", "-vf", f"tile={THUMB_COLS}x{rows}",
                        "-frames:v", "1", "-q:v", "4", pending],
                       input=bytes(frames[:got * frame_bytes]), check=True, capture_output=True)
        os.replace(pending, out)
        count = got
    return {"url": f"/filmstrip-img/{os.path.basename(out)[5:-4]}", "interval": interval,
            "count": count, "cols": THUMB_COLS, "w": THUMB_W, "h": THUMB_H}


def filmstrip_for(path, duration, task_name, label):
    def build():
        update = task_progress(task_name, label)
        try:
            return build_filmstrip(path, duration, update)
        except Exception as exc:  # noqa: BLE001 - thumbnails are optional
            task_finish(task_name, exc)
            return None
        finally:
            if TASKS.get(task_name, {}).get("active"):
                task_finish(task_name)
    return derived("film", path, build)


@app.get("/filmstrip")
def filmstrip(path: str = ""):
    if not path:
        data = filmstrip_for(PROJECT["video"], PROJECT["duration"], "filmstrip", "Building thumbnails")
    else:
        clip = checked_clip(path)
        data = filmstrip_for(clip, render_mod.probe_av(clip)[1], "hook-filmstrip", "Hook thumbnails")
    if not data:
        raise HTTPException(500, "Thumbnails unavailable.")
    return data


# ---- playback proxy (CapCut-style) -------------------------------------------
# A light 540p copy with a keyframe every half second. The player plays the
# edit live from it (no preview render after edits) and seeks instantly.
# Export always uses the original. Cached across launches.
PROXY_CACHE = _PATHS["cache"]
PROXY_KEEP = 6


def build_proxy(path, duration, fps, on_progress=None):
    os.makedirs(PROXY_CACHE, exist_ok=True)
    out = os.path.join(PROXY_CACHE, f"proxy-{media_key(path)}.mp4")
    if not os.path.exists(out):
        pending = out + ".pending.mp4"
        try:
            render_mod.run_ffmpeg([
                render_mod.find_ffmpeg(), "-y", "-v", "error", "-progress", "pipe:1", "-nostats",
                "-i", path, "-map", "0:v:0", "-map", "0:a:0?",
                "-vf", f"scale=-2:'min(540,ih)',fps={fps}", "-c:v", "libx264", "-preset", "ultrafast",
                "-tune", "fastdecode", "-crf", "26", "-g", str(max(1, round(fps / 2))),
                "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", pending], duration, on_progress)
            os.replace(pending, out)
        finally:
            if os.path.exists(pending):
                os.remove(pending)
    old = sorted((os.path.join(PROXY_CACHE, f) for f in os.listdir(PROXY_CACHE)
                  if f.startswith("proxy-") and f.endswith(".mp4") and ".pending" not in f),
                 key=os.path.getmtime)
    os.utime(out)
    for stale in old[:-PROXY_KEEP]:
        if stale != out:
            try:
                os.remove(stale)
            except OSError:
                pass
    return {"url": f"/proxy-media/{media_key(path)}"}


def proxy_for(path, duration, fps):
    def build():
        update = task_progress("proxy", "Optimizing for smooth playback")
        try:
            result = build_proxy(path, duration, fps, update)
            task_finish("proxy")
            return result
        except Exception as exc:  # noqa: BLE001 - playback falls back to the original
            task_finish("proxy", exc)
            return None
    return derived("proxy", path, build)


@app.get("/proxy")
def proxy():
    data = proxy_for(PROJECT["video"], PROJECT["duration"], PROJECT["fps"])
    if not data:
        raise HTTPException(500, "Proxy unavailable; playing the original.")
    return data


@app.get("/proxy-media/{key}")
def proxy_media(key: str):
    if not re.fullmatch(r"[a-f0-9]{32}", key):
        raise HTTPException(404)
    path = os.path.join(PROXY_CACHE, f"proxy-{key}.mp4")
    if not os.path.isfile(path):
        raise HTTPException(404)
    return FileResponse(path, media_type="video/mp4")


@app.get("/filmstrip-img/{key}")
def filmstrip_img(key: str):
    if not re.fullmatch(r"[a-f0-9]{32}", key):
        raise HTTPException(404)
    path = os.path.join(PREVIEW_DIR.name, f"film-{key}.jpg")
    if not os.path.isfile(path):
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg")


# ---- hook and other stitch clips --------------------------------------------
HOOKS = os.path.join(CLIPS, "hooks")


def checked_clip(path):
    if not path or not os.path.isfile(path) or not is_allowed_clip(path):
        raise HTTPException(400, "Clip not found in build, exports or raw.")
    if os.path.splitext(path)[1].lower() not in VIDEO_EXTS:
        raise HTTPException(400, "Not a video file.")
    return os.path.realpath(path)


def clip_label(path):
    for root, prefix in ((CLIPS, "build"), (RENDERS, "exports"), (FOOTAGE, "raw")):
        try:
            if os.path.commonpath([os.path.realpath(path), os.path.realpath(root)]) == os.path.realpath(root):
                return (prefix + "/" + os.path.relpath(path, root)).replace("\\", "/")
        except ValueError:
            pass
    return os.path.basename(path)


@app.get("/clip-info")
def clip_info(path: str):
    clip = checked_clip(path)
    has_audio, duration = render_mod.probe_av(clip)
    if duration <= 0:
        raise HTTPException(400, "That clip has no playable duration.")
    return {"path": clip, "label": clip_label(clip), "duration": duration, "has_audio": has_audio,
            "url": "/clip-media?path=" + urllib.parse.quote(clip)}


@app.get("/clip-media")
def clip_media(path: str):
    return FileResponse(checked_clip(path))


@app.get("/clip-waveform")
def clip_waveform(path: str):
    clip = checked_clip(path)
    duration = render_mod.probe_av(clip)[1]
    return {"peaks": peaks_for(clip, duration, "hook-waveform", "Hook waveform"), "duration": duration}


@app.post("/upload")
async def upload(request: Request, name: str):
    """Copy a video picked in the browser into build/hooks/. The browser sends
    the raw file body, so its upload progress drives the import progress bar."""
    base, ext = os.path.splitext(os.path.basename(name))
    if ext.lower() not in VIDEO_EXTS:
        raise HTTPException(400, f"Use a video file ({', '.join(sorted(VIDEO_EXTS))}).")
    base = safe_name(base) or "hook"
    os.makedirs(HOOKS, exist_ok=True)
    target = os.path.join(HOOKS, base + ext.lower())
    n = 2
    while os.path.exists(target):
        target = os.path.join(HOOKS, f"{base} ({n}){ext.lower()}")
        n += 1
    pending = target + ".part"
    try:
        with open(pending, "wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
        os.replace(pending, target)
    except BaseException:
        if os.path.exists(pending):
            os.remove(pending)
        raise
    try:
        return clip_info(target)
    except HTTPException:
        os.remove(target)
        raise


class RenderRequest(BaseModel):
    segments: list[dict]
    gain_db: float = Field(default=0.0, ge=-6, le=20)
    normalize: bool = False
    name: str = ""
    # ordered final sequence; each item is {"kind": "edit"} or
    # {"kind": "file", "path": "..."}. Defaults to just the edit.
    sequence: list[dict] = None
    folder: str = ""           # custom destination folder; empty = the video's exports/
    overwrite: bool = False
    # motion graphics over the edit: {"path", "at" (edit seconds), "dur", "in", "vol"}
    overlays: list[dict] = []


PREVIEW_DIR = tempfile.TemporaryDirectory(prefix="agenticali-preview-")
atexit.register(PREVIEW_DIR.cleanup)
PREVIEW_LOCK = threading.Lock()


class PreviewRequest(BaseModel):
    ranges: list[tuple[float, float]] = Field(min_length=1, max_length=2000)


@app.post("/preview")
def prepare_preview(req: PreviewRequest):
    last = 0.0
    for start, end in req.ranges:
        if not (math.isfinite(start) and math.isfinite(end) and last <= start < end <= PROJECT["duration"] + .05):
            raise HTTPException(400, "Invalid preview ranges.")
        last = end
    stamp = os.stat(PROJECT["video"])
    key = hashlib.sha256(json.dumps([PROJECT["video"], stamp.st_mtime_ns, stamp.st_size, req.ranges]).encode()).hexdigest()
    output = os.path.join(PREVIEW_DIR.name, key + ".mp4")
    with PREVIEW_LOCK:
        if not os.path.exists(output):
            pending = os.path.join(PREVIEW_DIR.name, key + ".pending.mp4")
            update = task_progress("preview", "Preparing playback preview")
            try:
                render_mod.render(PROJECT["video"], req.ranges, pending, preview=True,
                                  on_progress=update)
                os.replace(pending, output)
                task_finish("preview")
            except Exception as exc:
                task_finish("preview", exc)
                if os.path.exists(pending):
                    os.remove(pending)
                raise HTTPException(500, f"Could not prepare playback: {exc}") from exc
            # Keep recent revisions available for undo. Never touch source/export files.
            files = sorted((os.path.join(PREVIEW_DIR.name, f) for f in os.listdir(PREVIEW_DIR.name)
                            if f.endswith('.mp4') and '.pending.' not in f), key=os.path.getmtime)
            for old in files[:-8]:
                try:
                    os.remove(old)
                except OSError:
                    pass  # Windows may still have this revision open in the player.
    return {"url": f"/preview/{key}", "duration": sum(e-s for s,e in req.ranges)}


@app.get("/preview/{key}")
def preview_media(key: str):
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise HTTPException(404)
    path = os.path.join(PREVIEW_DIR.name, key + ".mp4")
    if not os.path.isfile(path):
        raise HTTPException(404)
    return FileResponse(path, media_type="video/mp4")


# Live state of the one render in flight (one project, one render at a time).
RENDER = {"active": False, "phase": "", "percent": 0.0, "cancelled": False,
          "output": None, "error": None, "done": False, "kept_seconds": 0.0}
RENDER_TOKEN = {"token": None}
RENDER_LOCK = threading.Lock()


class AutoCutRequest(BaseModel):
    # None = automatic: just above this recording's own silence level
    threshold_db: float | None = Field(default=None, ge=-100, le=-10)
    min_pause: float = Field(default=0.55, ge=0.2, le=5)


def silence_db():
    if "db" not in PROJECT:
        update = task_progress("analysis", "Finding pauses")
        try:
            PROJECT["db"] = silence.window_db(PROJECT["video"], render_mod.find_ffmpeg(), update, PROJECT["duration"])
        finally:
            task_finish("analysis")
    return PROJECT["db"]


@app.post("/auto-cut")
def auto_cut(req: AutoCutRequest):
    """Mark only stretches with no sound at all (at the recording's silence
    level for at least min_pause seconds). Speech is never marked."""
    segments, threshold = silence.find_pauses(silence_db(), PROJECT["duration"], req.min_pause, req.threshold_db)
    return {"segments": segments, "threshold_db": None if threshold is None else round(threshold, 1)}


STATS_FILE = os.path.join(HERE, "export_stats.json")


def load_speed():
    """Export speed (seconds of video per second of work) from past exports,
    used to estimate how long the next export will take before it starts."""
    try:
        with open(STATS_FILE, encoding="utf-8") as f:
            return float(json.load(f)["speed"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_speed(video_seconds, elapsed):
    if video_seconds < 2 or elapsed < 1:
        return
    speed = video_seconds / elapsed
    old = load_speed()
    speed = speed if old is None else old * 0.4 + speed * 0.6
    try:
        with open(STATS_FILE, "w", encoding="utf-8") as f:
            json.dump({"speed": round(speed, 3)}, f)
    except OSError:
        pass


def _render_job(video, ranges, sequence, gain_db, normalize, output, folder, overlays=()):
    started = time.monotonic()
    def progress(frac):
        RENDER["percent"] = max(RENDER["percent"], round(min(0.999, frac) * 100, 1))
    temp_dir = None
    render_mod.JOB.token = RENDER_TOKEN["token"]
    try:
        temp_dir = tempfile.mkdtemp(prefix="export-", dir=folder)
        final_tmp = os.path.join(temp_dir, "final.mp4")
        RENDER["started_at"] = started
        if len(sequence) == 1 and not overlays:
            RENDER["phase"] = "rendering edit"
            render_mod.render(video, ranges, final_tmp, gain_db=gain_db,
                              normalize=normalize, on_progress=progress)
        else:
            RENDER["phase"] = "rendering " + " + ".join(
                "edit" if it.get("kind") == "edit" else it.get("role") or "clip" for it in sequence)
            w, h, fps = probe_spec(video)
            files = [{"kind": it["kind"], "path": it.get("path"), "vol": it.get("vol", 0)} for it in sequence]
            render_mod.render_sequence(video, ranges, files, final_tmp, w, h, fps,
                                       gain_db=gain_db, normalize=normalize,
                                       on_progress=progress, overlays=list(overlays))
        os.replace(final_tmp, output)
        save_speed(RENDER["kept_seconds"], time.monotonic() - started)
        RENDER.update(percent=100.0, output=output, done=True, active=False, phase="done")
    except render_mod.ExportCancelled:
        RENDER.update(cancelled=True, done=True, active=False, phase="cancelled")
    except Exception as exc:  # noqa: BLE001 - surfaced to the UI via /render-status
        if RENDER_TOKEN["token"] and RENDER_TOKEN["token"].cancelled:
            RENDER.update(cancelled=True, done=True, active=False, phase="cancelled")
        else:
            RENDER.update(error=str(exc), done=True, active=False, phase="error")
    finally:
        render_mod.JOB.token = None
        RENDER["elapsed_seconds"] = round(time.monotonic() - started, 1)
        try:
            # A just-killed encoder can hold its file for a moment on Windows.
            for _ in range(10):
                if not temp_dir or not os.path.exists(temp_dir):
                    break
                shutil.rmtree(temp_dir, ignore_errors=True)
                time.sleep(0.2)
        finally:
            RENDER_LOCK.release()


@app.post("/render")
def do_render(req: RenderRequest):
    if RENDER["active"]:
        raise HTTPException(409, "A render is already running.")
    name = safe_name(req.name)
    if not name:
        raise HTTPException(400, "Give the video a name first.")
    for seg in req.segments:
        s, e = seg.get("start"), seg.get("end")
        if (not isinstance(s, (int, float)) or not isinstance(e, (int, float))
                or not math.isfinite(s) or not math.isfinite(e)
                or not 0 <= s < e <= PROJECT["duration"] + 0.05):
            raise HTTPException(400, "Invalid timeline range.")
    ranges = merge_kept(req.segments)
    if not ranges:
        raise HTTPException(400, "Nothing kept to render. Revive at least one part.")

    sequence = req.sequence or [{"kind": "edit"}]
    if sum(1 for it in sequence if it.get("kind") == "edit") != 1:
        raise HTTPException(400, "The sequence must contain your edit exactly once.")
    for it in sequence:
        if it.get("kind") not in ("edit", "file"):
            raise HTTPException(400, "Unknown sequence item.")
        if it.get("kind") == "file" and not is_allowed_clip(it.get("path", "")):
            raise HTTPException(400, f"Clip not allowed: {it.get('path')}")
    overlays = []
    fps_src = render_mod.probe_fps(PROJECT["video"])
    for ov in req.overlays:
        if not is_allowed_clip(ov.get("path", "")) or not os.path.isfile(ov.get("path", "")):
            raise HTTPException(400, f"Overlay not allowed: {ov.get('path')}")
        try:
            # Place by the source word it is pinned to, on the frame-snapped edit
            # the exporter cuts, so it stays on its words however many cuts come before.
            at = render_mod.edit_time_of(float(ov["src"]), ranges, fps_src) if ov.get("src") is not None else float(ov["at"])
            overlays.append({"path": ov["path"], "at": at, "dur": float(ov["dur"]),
                             "in": float(ov.get("in") or 0), "vol": float(ov.get("vol") or 0)})
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, "Invalid overlay.")

    if req.folder:
        folder = os.path.abspath(os.path.expandvars(req.folder.strip().strip('"')))
        if not os.path.isdir(folder):
            raise HTTPException(400, f"Folder not found: {folder}")
    else:
        folder = RENDERS
        os.makedirs(folder, exist_ok=True)
    output = os.path.join(folder, name + ".mp4")
    if os.path.exists(output) and not req.overwrite:
        return JSONResponse({"exists": True, "output": output}, status_code=409)
    if req.folder:
        save_settings(export_folder=folder)
    kept_secs = round(sum(c[1] - c[0] for c in ranges)
                      + sum(render_mod.probe_av(it["path"])[1] for it in sequence if it.get("kind") == "file"), 1)

    if not RENDER_LOCK.acquire(blocking=False):
        raise HTTPException(409, "A render is already running.")

    RENDER.update(active=True, phase="starting", percent=0.0, output=None, cancelled=False,
                  error=None, done=False, kept_seconds=kept_secs, started_at=time.monotonic())
    RENDER_TOKEN["token"] = render_mod.CancelToken()
    threading.Thread(
        target=_render_job,
        args=(PROJECT["video"], ranges, sequence, req.gain_db, req.normalize,
              output, folder, overlays),
        daemon=True).start()
    return {"started": True}


@app.get("/render-status")
def render_status():
    status = dict(RENDER)
    elapsed = time.monotonic() - status.get("started_at", time.monotonic()) if status["active"] else status.get("elapsed_seconds", 0)
    status["elapsed_seconds"] = round(max(0, elapsed), 1)
    p = status["percent"]
    status["eta_seconds"] = round(elapsed * (100-p) / p) if status["active"] and 1 < p < 99 else None
    status["speed"] = round(status["kept_seconds"] * p / 100 / elapsed, 2) if status["active"] and p > 1 and elapsed > 0 else None
    status["estimate_speed"] = load_speed()
    return status


@app.post("/render-cancel")
def render_cancel():
    """Stop the running export. The temporary file is removed and any earlier
    video with the same name is left untouched."""
    token = RENDER_TOKEN["token"]
    if RENDER["active"] and token:
        token.cancel()
    return {"ok": True}


# Per video once one is open (main/load_project); until then, a scratch file.
SETTINGS_FILE = os.path.join(tempfile.gettempdir(), "agenticali-studio-settings.json")


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(**values):
    data = {**load_settings(), **values}
    try:
        os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


@app.post("/pick-folder")
def pick_folder(start: str = ""):
    """Open the Windows folder picker (the Studio runs on this PC)."""
    import tkinter
    from tkinter import filedialog
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        initial = start if os.path.isdir(start) else (load_settings().get("export_folder") or RENDERS)
        path = filedialog.askdirectory(parent=root, initialdir=initial, title="Export to folder", mustexist=True)
    finally:
        root.destroy()
    return {"path": os.path.normpath(path) if path else None}


@app.post("/reveal")
def reveal():
    """Show the last export in Explorer."""
    output = RENDER.get("output")
    if not output or not os.path.isfile(output):
        raise HTTPException(404, "No finished export to show.")
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(output)])
    return {"ok": True}


def open_app_window(url):
    """Open the Studio in its own app window (Edge or Chrome) so it feels like
    a desktop editor and browser shortcuts get out of the way. Falls back to
    the default browser."""
    candidates = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for exe in candidates:
        if os.path.isfile(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--start-maximized"])
                return
            except OSError:
                pass
    webbrowser.open(url)


# ---- one Studio at a time ---------------------------------------------------
# Opening a new project replaces a Studio that is still running from an
# earlier session, so the new video never fails with "address already in use".
INSTANCE = uuid.uuid4().hex
SERVER = {}


@app.get("/instance")
def instance():
    return {"id": INSTANCE, "name": PROJECT.get("name"), "open": bool(PROJECT)}


@app.post("/shutdown")
def shutdown():
    """Asked by a newer Studio launch. Refused while an export is running."""
    if RENDER["active"]:
        raise HTTPException(409, "An export is running.")
    if SERVER.get("server"):
        SERVER["server"].should_exit = True
    return {"ok": True}


def port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def wait_free(port, seconds=6.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if port_free(port):
            return True
        time.sleep(0.2)
    return False


def studio_status(port):
    """The export status of a Studio on `port`, or None if something else is there."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/render-status", timeout=2) as r:
            data = json.loads(r.read())
        return data if "active" in data else None
    except (OSError, ValueError):
        return None


def stop_old_studio(port):
    """Close an earlier Studio on `port`: politely first, then (for versions
    without /shutdown) by ending that exact process, only if it is app.py."""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/shutdown", method="POST")
        urllib.request.urlopen(req, timeout=2).close()
        if wait_free(port):
            return True
    except (OSError, ValueError):
        pass
    try:
        import psutil
    except ImportError:
        return False
    for conn in psutil.net_connections(kind="tcp"):
        if conn.status == psutil.CONN_LISTEN and conn.laddr and conn.laddr.port == port and conn.pid:
            try:
                proc = psutil.Process(conn.pid)
                if proc.pid != os.getpid() and any(a.endswith("app.py") for a in proc.cmdline()):
                    proc.terminate()
                    proc.wait(5)
            except (psutil.Error, OSError):
                return False
    return wait_free(port)


def claim_port(port):
    if port_free(port):
        return port
    status = studio_status(port)
    if status is not None and not status.get("active") and stop_old_studio(port):
        print("Closed the Studio that was still open from an earlier session.")
        return port
    if status is not None and status.get("active"):
        print("An export is still running in the open Studio; leaving it alone.")
    for candidate in range(port + 1, port + 50):
        if port_free(candidate):
            print(f"Port {port} is busy, using {candidate}.")
            return candidate
    sys.exit(f"No free port found near {port}.")


class QuietDisconnects(logging.Filter):
    """Windows logs a scary traceback whenever the browser drops a video range
    request ("closed by the remote host"). It is harmless, so hide it."""
    def filter(self, record):
        exc = record.exc_info[1] if record.exc_info else None
        return not isinstance(exc, (ConnectionResetError, ConnectionAbortedError))


def load_project(video):
    """Make `video` the open project: its folders, pause analysis and the slow
    cached work (waveform, thumbnails, proxy). Open editor windows reload."""
    global RENDERS, CLIPS, FOOTAGE, CLIP_ROOTS, HOOKS, PROXY_CACHE, SETTINGS_FILE, INSTANCE
    video = os.path.abspath(video)
    if not os.path.exists(video):
        raise FileNotFoundError(f"File not found: {video}")
    paths = video_paths(video)
    RENDERS, CLIPS, FOOTAGE = paths["exports"], paths["build"], paths["raw"]
    CLIP_ROOTS = (CLIPS, RENDERS, FOOTAGE)
    HOOKS = os.path.join(CLIPS, "hooks")
    PROXY_CACHE = paths["cache"]
    SETTINGS_FILE = os.path.join(paths["edit"], "studio_settings.json")
    fps, duration = probe_fps_duration(video)
    PROJECT.clear()
    PROJECT.update({
        "video": video,
        "video_name": os.path.basename(video),
        "name": os.path.basename(paths["root"]) if paths["root"] != os.path.dirname(video) else os.path.basename(video),
        "fps": fps,
        "duration": duration,
    })
    # Pauses: only true silence (see silence.py). A saved edit, if any, is
    # restored in the page and takes priority over this analysis.
    print("Finding pauses (only stretches with no sound)...", flush=True)
    segments, threshold = silence.find_pauses(silence_db(), duration, min_pause=0.55)
    PROJECT.update(segments=segments, threshold=round(threshold, 1))
    sync_file = os.path.splitext(video)[0] + ".sync.json"
    if os.path.exists(sync_file):
        with open(sync_file, encoding="utf-8") as f:
            PROJECT["sync"] = json.load(f)
    n_cut = sum(1 for s in PROJECT["segments"] if not s["kept"])
    print(f"Loaded {PROJECT['name']}  ({len(PROJECT['segments'])} segments, "
          f"{n_cut} cut by silence detection)")
    # Start the slow, cacheable work now so it is ready (or visibly progressing)
    # by the time the page asks for it.
    threading.Thread(target=lambda: peaks_for(video, duration, "waveform", "Reading audio waveform"), daemon=True).start()
    threading.Thread(target=lambda: filmstrip_for(video, duration, "filmstrip", "Building thumbnails"), daemon=True).start()
    threading.Thread(target=lambda: proxy_for(video, duration, fps), daemon=True).start()
    INSTANCE = uuid.uuid4().hex      # open editor windows notice and reload


def main():
    logging.getLogger("asyncio").addFilter(QuietDisconnects())
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", nargs="?", help="a synced video (build/edit/recording.mp4); "
                   "omit to open the start screen and pick recordings")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--no-open", action="store_true",
                   help="do not auto-open the browser")
    p.add_argument("--browser-tab", action="store_true",
                   help="open in a normal browser tab instead of an app window")
    args = p.parse_args()

    if args.video:
        try:
            load_project(args.video)
        except FileNotFoundError as exc:
            sys.exit(str(exc))
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    port = claim_port(args.port)
    url = f"http://127.0.0.1:{port}/"
    print(f"Open {url}")
    if not args.no_open:
        opener = (lambda: webbrowser.open(url)) if args.browser_tab else (lambda: open_app_window(url))
        threading.Timer(1.0, opener).start()
    start_mod.attach(app, load_project, lambda: RENDER["active"], task_progress, task_finish)
    claude_api.attach(app, lambda: PROJECT, load_saved, video_paths, render_mod.find_ffmpeg)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    SERVER["server"] = server
    server.run()


if __name__ == "__main__":
    main()
