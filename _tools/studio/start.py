"""The Studio's start screen: pick recordings, or open a video from videos/.

The page (static/start.html) lists the videos in the workspace and lets you
build a new one CapCut-style: for each part, pick the screen recording and the
voice file that goes with it. Opening runs edit.py's pipeline in a background
job (copy into raw/, sync, join), loads the edit and starts the transcript.
"""
import os
import re
import subprocess
import threading
import time

from fastapi import HTTPException
from pydantic import BaseModel

import edit as pipeline
import sync

JOB = {"active": False, "steps": [], "error": None, "done": False, "folder": None}
JOB_LOCK = threading.Lock()
TRANSCRIBE = {"proc": None, "folder": None, "log": None}


class Part(BaseModel):
    screen: str
    voice: str
    offset: float | None = None


class OpenRequest(BaseModel):
    folder: str | None = None        # an existing video folder name
    title: str | None = None         # or a new video
    date: str | None = None
    parts: list[Part] = []


class PickRequest(BaseModel):
    kind: str                         # "video" or "audio"
    start: str | None = None


def probe_duration(path):
    try:
        return round(pipeline.render_mod.probe_av(path)[1], 1)
    except Exception:
        return None


def video_status(folder):
    p = pipeline.paths(folder)
    info = {"name": os.path.basename(folder), "path": folder,
            "synced": os.path.exists(p["recording"]),
            "edited": os.path.exists(os.path.splitext(p["recording"])[0] + ".studio.json"),
            "transcript": os.path.exists(p["recording"]) and pipeline.transcript_ok(folder),
            "exports": len([f for f in os.listdir(os.path.join(folder, "exports"))
                            if f.lower().endswith(".mp4")]) if os.path.isdir(os.path.join(folder, "exports")) else 0}
    try:
        pairs = pipeline.find_pairs(p["raw"])
        info["parts"] = [{"screen": os.path.basename(v), "voice": os.path.basename(a)} for v, a in pairs]
        info["problem"] = None
    except ValueError as exc:
        info["parts"] = []
        info["problem"] = str(exc).splitlines()[0]
    return info


def transcribe_progress():
    """(fraction or None, finished, failed) for the background transcript."""
    proc, log = TRANSCRIBE["proc"], TRANSCRIBE["log"]
    if not proc:
        return None
    frac = None
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            text = f.read()[-400:]
        hits = re.findall(r"([\d.]+)s / ([\d.]+)s", text)
        if hits:
            done, total = map(float, hits[-1])
            frac = min(1.0, done / total) if total else None
    except OSError:
        pass
    code = proc.poll()
    return {"fraction": frac, "finished": code is not None, "failed": code not in (None, 0),
            "folder": os.path.basename(TRANSCRIBE["folder"])}


def attach(app, load_project, render_active, task_progress=None, task_finish=None):
    """Add the start-screen routes to the Studio app."""

    @app.get("/start/videos")
    def videos():
        root = pipeline.VIDEOS
        names = sorted((n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n))),
                       reverse=True) if os.path.isdir(root) else []
        return {"videos": [video_status(os.path.join(root, n)) for n in names],
                "today": time.strftime("%Y-%m-%d"), "videos_folder": root}

    @app.post("/start/pick")
    def pick(req: PickRequest):
        """Windows file picker; the files stay where they are until you open."""
        import tkinter
        from tkinter import filedialog
        exts = pipeline.VIDEO_EXTS if req.kind == "video" else pipeline.AUDIO_EXTS
        pattern = " ".join("*" + e for e in sorted(exts))
        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            initial = os.path.dirname(req.start) if req.start and os.path.exists(req.start) \
                else os.path.expanduser("~")
            path = filedialog.askopenfilename(
                parent=root, initialdir=initial,
                title="Pick the screen recording" if req.kind == "video" else "Pick the voice recording",
                filetypes=[("Screen recording" if req.kind == "video" else "Voice recording", pattern),
                           ("All files", "*.*")])
        finally:
            root.destroy()
        if not path:
            return {"path": None}
        path = os.path.normpath(path)
        return {"path": path, "name": os.path.basename(path),
                "size": os.path.getsize(path), "duration": probe_duration(path)}

    def step(label, frac):
        with JOB_LOCK:
            steps = JOB["steps"]
            if not steps or steps[-1]["label"] != label:
                if steps:
                    steps[-1]["fraction"] = 1.0
                steps.append({"label": label, "fraction": 0.0, "started": time.monotonic()})
            if frac is not None:
                steps[-1]["fraction"] = max(steps[-1]["fraction"], float(frac))

    def run(req):
        try:
            if req.folder:
                folder = pipeline.resolve_folder(req.folder)
            else:
                if not req.parts:
                    raise ValueError("Add at least one screen recording and voice file.")
                folder = pipeline.new_video_folder(req.title, req.date)
            JOB["folder"] = os.path.basename(folder)
            if req.parts:
                pipeline.import_pairs(folder, [(p.screen, p.voice) for p in req.parts])
            offsets = [p.offset for p in req.parts] if any(p.offset is not None for p in req.parts) else None
            sync.ON_PROGRESS = step
            recording = pipeline.prepare(folder, offsets)
            step("Opening the edit", None)
            load_project(recording)
            proc = pipeline.start_transcription(folder)
            if proc:
                TRANSCRIBE.update(proc=proc, folder=folder,
                                  log=os.path.join(pipeline.paths(folder)["edit"], "transcribe.log"))
                if task_progress:
                    threading.Thread(target=watch_transcript, daemon=True).start()
            step("Opening the edit", 1.0)
            JOB["done"] = True
        except (Exception, SystemExit) as exc:   # shown on the start screen (sync.py exits with the reason)
            JOB["error"] = str(exc)
        finally:
            sync.ON_PROGRESS = None
            JOB["active"] = False

    def watch_transcript():
        update = task_progress("transcript", "Transcribing for auto-cuts")
        while True:
            state = transcribe_progress()
            if not state:
                return
            if state["fraction"] is not None:
                update(min(state["fraction"], 0.999))
            if state["finished"]:
                task_finish("transcript", "Transcription failed (build/edit/transcribe.log)"
                            if state["failed"] else None)
                return
            time.sleep(1.0)

    @app.post("/start/open")
    def open_video(req: OpenRequest):
        if render_active():
            raise HTTPException(409, "An export is running. Wait for it to finish.")
        with JOB_LOCK:
            if JOB["active"]:
                raise HTTPException(409, "A video is already being prepared.")
            JOB.update(active=True, steps=[], error=None, done=False, folder=None)
        threading.Thread(target=run, args=(req,), daemon=True).start()
        return {"ok": True}

    @app.get("/start/status")
    def status():
        with JOB_LOCK:
            now = time.monotonic()
            steps = [{"label": s["label"], "fraction": round(s["fraction"], 3),
                      "elapsed": round(now - s["started"], 1)} for s in JOB["steps"]]
        return {"active": JOB["active"], "done": JOB["done"], "error": JOB["error"],
                "folder": JOB["folder"], "steps": steps, "transcript": transcribe_progress()}

    @app.post("/start/launch-shorts")
    def launch_shorts():
        """Open the Shorts app (_tools/shorts/app.py): reuse a running one, else start it."""
        import json
        import sys
        import urllib.request

        def ping(port):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=0.5) as r:
                    return json.loads(r.read()).get("app") == "agenticali-shorts"
            except Exception:
                return False

        for port in range(8100, 8110):
            if ping(port):
                return {"url": f"http://127.0.0.1:{port}/"}
        shorts_app = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shorts", "app.py")
        subprocess.Popen([sys.executable, shorts_app, "--no-open"], cwd=os.path.dirname(os.path.dirname(os.path.dirname(shorts_app))),
                         creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        for _ in range(60):
            time.sleep(0.5)
            for port in range(8100, 8110):
                if ping(port):
                    return {"url": f"http://127.0.0.1:{port}/"}
        raise HTTPException(500, "Shorts did not start. Run Make shorts.bat.")

    @app.post("/start/reveal")
    def reveal(name: str):
        folder = os.path.join(pipeline.VIDEOS, name)
        if not os.path.isdir(folder) or os.path.dirname(os.path.abspath(folder)) != os.path.abspath(pipeline.VIDEOS):
            raise HTTPException(404)
        subprocess.Popen(["explorer", os.path.normpath(folder)])
        return {"ok": True}
