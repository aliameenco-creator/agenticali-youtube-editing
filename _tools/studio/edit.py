#!/usr/bin/env python3
"""One command from raw recordings to an open edit.

A video is a folder videos/YYYY-MM-DD <title>/ with raw/ transcript/ build/
exports/. Its raw/ holds one or more pairs: a screen recording and the voice
recorded with it. This script:

  1. pairs the recordings in raw/ (see find_pairs)
  2. syncs each pair (sync.py): the voice replaces the screen audio
  3. joins the parts in order into build/edit/recording.mp4
  4. transcribes recording.mp4 locally into transcript/ (in the background),
     so Claude can cut mistakes and repeated takes from the words
  5. opens the Studio on it

Steps that are already up to date are skipped, so running it again just opens
the edit. Usage:

    python _tools/studio/edit.py "videos/2026-11-07 my video"
    python _tools/studio/edit.py "videos/2026-11-07 my video" --offset 1 2.4
    python _tools/studio/edit.py                  # opens the Studio's start screen
    python _tools/studio/edit.py "<folder>" --no-open --no-transcribe

Or skip the command line: Edit video.bat at the workspace root opens the
start screen, where you pick each screen recording and voice file.
"""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import render as render_mod   # noqa: E402
import sync                   # noqa: E402

WORKSPACE = os.path.dirname(os.path.dirname(HERE))
VIDEOS = os.path.join(WORKSPACE, "videos")
TRANSCRIBE = os.path.join(WORKSPACE, "_tools", "transcribe", "transcribe.py")
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
AUDIO_EXTS = {".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg"}
SUBFOLDERS = ("raw", "transcript", "build", "exports")


def log(label, frac=None):
    sync.notify(label, frac)


# ---- folders -----------------------------------------------------------------
def safe_title(title):
    title = (title or "").strip()
    for ch in '<>:"/\\|?*':
        title = title.replace(ch, " ")
    return " ".join(title.split()).strip(" .")[:80]


def new_video_folder(title, date=None):
    """Create videos/<date> <title>/ with its subfolders and return it."""
    title = safe_title(title)
    if not title:
        raise ValueError("Give the video a title.")
    date = date or datetime.date.today().isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        raise ValueError("Date must be YYYY-MM-DD.")
    folder = os.path.join(VIDEOS, f"{date} {title}")
    for sub in SUBFOLDERS:
        os.makedirs(os.path.join(folder, sub), exist_ok=True)
    return folder


def resolve_folder(arg):
    """Accept a full path, a path relative to the workspace, or a folder name."""
    for cand in (arg, os.path.join(WORKSPACE, arg), os.path.join(VIDEOS, arg)):
        if os.path.isdir(cand):
            return os.path.abspath(cand)
    raise ValueError(f"Video folder not found: {arg}")


def paths(folder):
    edit = os.path.join(folder, "build", "edit")
    return {"raw": os.path.join(folder, "raw"), "edit": edit,
            "recording": os.path.join(edit, "recording.mp4"),
            "parts": os.path.join(edit, "parts.json"),
            "transcript": os.path.join(folder, "transcript")}


# ---- pairing -----------------------------------------------------------------
def part_number(name):
    """The part a file belongs to: 'part 2 - screen.mp4' -> 2, 'take3.wav' -> 3."""
    nums = re.findall(r"\d+", os.path.splitext(name)[0])
    return int(nums[-1]) if nums else None


def find_pairs(raw):
    """[(screen, voice), ...] in part order. One video + one audio is a pair;
    with several, files are matched by the number in their names (part 1,
    part 2 ...), which is how the start screen names them."""
    vids, auds = [], []
    for name in sorted(os.listdir(raw)) if os.path.isdir(raw) else []:
        full = os.path.join(raw, name)
        ext = os.path.splitext(name)[1].lower()
        if os.path.isfile(full):
            (vids if ext in VIDEO_EXTS else auds if ext in AUDIO_EXTS else []).append(full)
    if not vids or not auds:
        raise ValueError(f"raw/ needs a screen recording and a voice file "
                         f"(found {len(vids)} video, {len(auds)} audio).")
    if len(vids) == 1 and len(auds) == 1:
        return [(vids[0], auds[0])]
    by_num = {}
    for kind, files in (("video", vids), ("audio", auds)):
        for f in files:
            n = part_number(os.path.basename(f))
            slot = by_num.setdefault(n, {"video": [], "audio": []})
            slot[kind].append(f)
    bad = [n for n, s in by_num.items() if n is None or len(s["video"]) != 1 or len(s["audio"]) != 1]
    if bad:
        listing = "\n".join("  " + os.path.basename(f) for f in vids + auds)
        raise ValueError("Can't tell which voice file goes with which screen recording:\n"
                         f"{listing}\nName them 'part 1 - screen.mp4', 'part 1 - voice.wav', "
                         "'part 2 - ...', or use the Studio's start screen to pair them.")
    return [(by_num[n]["video"][0], by_num[n]["audio"][0]) for n in sorted(by_num)]


def copy_with_progress(src, dst, label):
    total = os.path.getsize(src) or 1
    pending = dst + ".part"
    done = 0
    with open(src, "rb") as fi, open(pending, "wb") as fo:
        while True:
            chunk = fi.read(8 << 20)
            if not chunk:
                break
            fo.write(chunk)
            done += len(chunk)
            log(label, done / total)
    os.replace(pending, dst)
    shutil.copystat(src, dst)
    log(label, 1.0)


def import_pairs(folder, pairs):
    """Copy picked (screen, voice) files into raw/ as 'part N - screen.ext' /
    'part N - voice.ext' (just 'screen' / 'voice' for a single pair). Files
    already in raw/ are renamed copies, never moved; originals are left alone."""
    raw = paths(folder)["raw"]
    os.makedirs(raw, exist_ok=True)
    single = len(pairs) == 1
    for i, (video, audio) in enumerate(pairs, 1):
        for src, role in ((video, "screen"), (audio, "voice")):
            if not os.path.isfile(src):
                raise ValueError(f"File not found: {src}")
            name = (role if single else f"part {i} - {role}") + os.path.splitext(src)[1].lower()
            dst = os.path.join(raw, name)
            if os.path.exists(dst):
                if os.path.samefile(src, dst):
                    continue
                raise ValueError(f"raw/ already has {name}. Pick a new video, or open this one.")
            copy_with_progress(src, dst, f"Copying {os.path.basename(src)} into raw/")


# ---- sync and join -------------------------------------------------------------
def stamp(path):
    st = os.stat(path)
    return [os.path.basename(path), st.st_size, int(st.st_mtime)]


def synced_ok(out, video, audio):
    """True when `out` was synced from exactly these two files."""
    meta = os.path.splitext(out)[0] + ".sync.json"
    if not os.path.exists(out) or not os.path.exists(meta):
        return False
    try:
        with open(meta, encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        return False
    return info.get("sources") == [stamp(video), stamp(audio)]


def spec(path):
    ffprobe = render_mod.find_ffprobe()
    out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=codec_name,width,height,r_frame_rate,pix_fmt", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)["streams"][0]


def join(parts, out):
    """Join synced parts in order. Same codec/size/fps: lossless stream copy.
    Otherwise re-encode through the Studio's stitcher (GPU when available)."""
    specs = [spec(p) for p in parts]
    pending = os.path.splitext(out)[0] + "-temp.mp4"
    label = f"Joining {len(parts)} parts"
    log(label)
    print(f"{label}...", flush=True)
    if all(s == specs[0] for s in specs):
        listing = pending + ".txt"
        with open(listing, "w", encoding="utf-8") as f:
            for p in parts:
                f.write("file '" + p.replace("\\", "/").replace("'", "'\\''") + "'\n")
        try:
            subprocess.run([render_mod.find_ffmpeg(), "-y", "-v", "error", "-f", "concat", "-safe", "0",
                            "-i", listing, "-c", "copy", "-movflags", "+faststart", pending], check=True)
        finally:
            os.remove(listing)
    else:
        num, _, den = specs[0]["r_frame_rate"].partition("/")
        fps = round(float(num) / float(den or 1), 3)
        render_mod.stitch(parts, pending, specs[0]["width"], specs[0]["height"], fps,
                          on_progress=lambda frac: log(label, frac))
    os.replace(pending, out)
    log(label, 1.0)


def prepare(folder, offsets=None):
    """Sync every pair in raw/ and join them into build/edit/recording.mp4.
    Returns that path. Skips work that is already up to date."""
    p = paths(folder)
    pairs = find_pairs(p["raw"])
    os.makedirs(p["edit"], exist_ok=True)
    offsets = list(offsets or [])
    single = len(pairs) == 1
    synced, layout, start = [], [], 0.0
    for i, (video, audio) in enumerate(pairs, 1):
        out = p["recording"] if single else os.path.join(p["edit"], f"part {i}.mp4")
        offset = offsets[i - 1] if i <= len(offsets) else None
        if offset is None and synced_ok(out, video, audio):
            print(f"Part {i} already synced.")
        else:
            info = sync.sync_pair(video, audio, out, offset, step=(2 * i - 1, 2 * len(pairs)))
            info["sources"] = [stamp(video), stamp(audio)]
            with open(os.path.splitext(out)[0] + ".sync.json", "w", encoding="utf-8") as f:
                json.dump(info, f, indent=2)
        dur = render_mod.probe_av(out)[1]
        layout.append({"part": i, "screen": os.path.basename(video), "voice": os.path.basename(audio),
                       "start": round(start, 3), "end": round(start + dur, 3)})
        start += dur
        synced.append(out)

    if not single:
        previous = None
        if os.path.exists(p["parts"]):
            with open(p["parts"], encoding="utf-8") as f:
                previous = json.load(f)
        fresh = (os.path.exists(p["recording"]) and previous == layout
                 and all(os.path.getmtime(s) <= os.path.getmtime(p["recording"]) for s in synced))
        if fresh:
            print("Parts already joined.")
        else:
            join(synced, p["recording"])
            # The Studio shows one main audio line; point it at the parts list.
            with open(os.path.splitext(p["recording"])[0] + ".sync.json", "w", encoding="utf-8") as f:
                json.dump({"video": f"{len(pairs)} screen recordings",
                           "audio": f"{len(pairs)} voice files",
                           "offset_seconds": 0.0, "method": "per-part verified correlation, joined",
                           "original_audio_removed": True, "parts": layout}, f, indent=2)
    with open(p["parts"], "w", encoding="utf-8") as f:
        json.dump(layout, f, indent=2)
    return p["recording"]


def transcript_ok(folder):
    p = paths(folder)
    words = os.path.join(p["transcript"], "recording.words.json")
    return os.path.exists(words) and os.path.getmtime(words) >= os.path.getmtime(p["recording"])


def start_transcription(folder):
    """Transcribe recording.mp4 into transcript/ in a separate process, so the
    edit can open straight away. Returns the process, or None when up to date."""
    if transcript_ok(folder):
        return None
    p = paths(folder)
    os.makedirs(p["transcript"], exist_ok=True)
    logfile = open(os.path.join(p["edit"], "transcribe.log"), "w", encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen([sys.executable, TRANSCRIBE, p["recording"], "--out", p["transcript"]],
                            stdout=logfile, stderr=subprocess.STDOUT, creationflags=flags)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", nargs="?", help="the video folder; omit to open the start screen")
    ap.add_argument("--offset", type=float, nargs="+", help="manual sync offset per part, in seconds")
    ap.add_argument("--no-open", action="store_true", help="prepare only, do not open the Studio")
    ap.add_argument("--no-transcribe", action="store_true", help="skip the transcript")
    ap.add_argument("--wait-transcript", action="store_true", help="finish the transcript before opening")
    args = ap.parse_args()
    app_py = os.path.join(HERE, "app.py")
    if not args.folder:
        sys.exit(subprocess.call([sys.executable, app_py]))
    try:
        folder = resolve_folder(args.folder)
        recording = prepare(folder, args.offset)
    except ValueError as exc:
        sys.exit(str(exc))
    print(f"\nEdit video: {recording}")
    if not args.no_transcribe:
        proc = start_transcription(folder)
        if proc:
            print("Transcribing in the background -> transcript/recording.* "
                  "(log: build/edit/transcribe.log)")
            if args.wait_transcript or args.no_open:
                proc.wait()
                print("Transcript done." if proc.returncode == 0 else "Transcription failed; see the log.")
    if args.no_open:
        return
    print("Opening the Studio. Press Ctrl+C here when done.")
    subprocess.call([sys.executable, app_py, recording])


if __name__ == "__main__":
    main()
