"""What Claude uses to work on the open edit (through mcp_server.py or HTTP).

Read side, from the autosaved edit (<video>.studio.json, at most 0.5 s old):
  GET  /api/state         the open video, its folders, edit length, markers, overlays
  GET  /api/transcript    the words that survive the cuts, timed on the FINAL video
  POST /api/frames        still frames at final-video times, saved as JPGs
  GET  /api/handoff       what the Send to Claude button last asked for

Write side: Claude never edits the save file (the page would overwrite it).
It queues operations; the open Studio window applies them through its own
code, so they land in undo history and autosave like any manual edit:
  POST /api/ops           queue [{type, ...}], wait for the page to apply them
  GET  /api/ops/pending   (page) take queued operations
  POST /api/ops/done      (page) report results

Times: "source" = seconds in build/edit/recording.mp4 (the transcript's
times); "edit" = seconds in the cut video, before any hook; the hook is
added in front on export.
"""
import json
import os
import subprocess
import threading
import time
import uuid

from fastapi import HTTPException
from pydantic import BaseModel

OPS = {"queue": [], "results": {}, "seen": 0.0}
# Only the most recently opened Studio tab may save or take Claude's operations; an older tab left open
# would otherwise autosave its stale copy over newer edits.
WRITER = {"tab": None}
OPS_LOCK = threading.Lock()
OPS_CHANGED = threading.Condition(OPS_LOCK)


class FramesRequest(BaseModel):
    times: list[float]            # final-video (edit) seconds
    width: int = 1280


class OpsRequest(BaseModel):
    ops: list[dict]
    wait: float = 8.0


class DoneRequest(BaseModel):
    batch: str
    results: list[dict]


class HandoffRequest(BaseModel):
    mode: str = "markers"         # "markers" or "full"
    note: str = ""


def fmt(t):
    t = max(0.0, t)
    return f"{int(t // 60)}:{t % 60:04.1f}"


# ---- the edit, as Claude needs it ---------------------------------------------
class Edit:
    """Source <-> edit time mapping for a saved edit (same rules as app.js)."""
    def __init__(self, saved, duration):
        segs = (saved or {}).get("segments") or [{"start": 0.0, "end": duration, "kept": True}]
        self.kept, acc = [], 0.0
        for s in segs:
            if s.get("kept") and s["end"] - s["start"] > 1e-6:
                self.kept.append((s["start"], s["end"], acc))
                acc += s["end"] - s["start"]
        self.total = acc
        hook = (saved or {}).get("hook")
        self.hook = float(hook.get("duration") or 0) if hook else 0.0
        self.markers = [round(m - self.hook, 3) for m in (saved or {}).get("markers", []) if m >= self.hook - 1e-6]
        self.overlays = (saved or {}).get("overlays", [])

    def to_edit(self, src):
        """Edit time of a source time, or None when it was cut."""
        for a, b, e0 in self.kept:
            if a - 1e-6 <= src <= b + 1e-6:
                return e0 + max(0.0, src - a)
        return None

    def to_source(self, ed):
        for a, b, e0 in self.kept:
            if ed < e0 + (b - a) - 1e-9:
                return a + max(0.0, ed - e0)
        return self.kept[-1][1] if self.kept else 0.0


def transcript_lines(edit, words, max_words=16, gap=0.7):
    """Kept words grouped into short lines, each with its edit time."""
    lines, cur, last = [], [], None
    for w in words:
        mid = (w["s"] + w["e"]) / 2
        ed = edit.to_edit(mid)
        if ed is None:
            continue
        ed_start = edit.to_edit(w["s"])
        ed_start = ed if ed_start is None else ed_start
        if cur and (ed_start - last > gap or len(cur) >= max_words):
            lines.append(cur)
            cur = []
        cur.append({"w": w["w"], "edit": round(ed_start, 3), "src": w["s"], "src_end": w["e"]})
        last = edit.to_edit(w["e"]) or ed
        if w["w"].rstrip().endswith((".", "?", "!")):
            lines.append(cur)
            cur = []
    if cur:
        lines.append(cur)
    return [{"edit": l[0]["edit"], "edit_end": round(edit.to_edit(l[-1]["src_end"]) or l[-1]["edit"], 3),
             "src": l[0]["src"], "src_end": l[-1]["src_end"],
             "text": " ".join(x["w"] for x in l)} for l in lines]


def attach(app, project, load_saved, paths_for, ffmpeg):
    """Add the Claude routes. `project()` is the open PROJECT dict."""

    def need():
        p = project()
        if not p:
            raise HTTPException(409, "No video is open in the Studio.")
        return p

    def current():
        p = need()
        return p, Edit(load_saved(), p["duration"]), paths_for(p["video"])

    def words_for(paths):
        f = os.path.join(paths["root"], "transcript", "recording.words.json")
        if not os.path.exists(f):
            return None
        with open(f, encoding="utf-8") as fh:
            return json.load(fh)

    def claude_dir(paths):
        d = os.path.join(paths["edit"], "claude")
        os.makedirs(os.path.join(d, "frames"), exist_ok=True)
        return d

    @app.get("/api/state")
    def api_state():
        p, edit, paths = current()
        words = words_for(paths)
        return {"video": p["video"], "folder": paths["root"], "name": p["name"],
                "source_duration": round(p["duration"], 3), "edit_duration": round(edit.total, 3),
                "hook_seconds": edit.hook, "clips": len(edit.kept),
                "markers_edit_seconds": edit.markers, "overlays": edit.overlays,
                "transcript": bool(words), "page_seen_seconds_ago": round(time.time() - OPS["seen"], 1)
                if OPS["seen"] else None,
                "builds": os.path.join(paths["root"], "build")}

    @app.get("/api/transcript")
    def api_transcript(around_markers: bool = False, context: float = 6.0):
        p, edit, paths = current()
        words = words_for(paths)
        if words is None:
            raise HTTPException(404, "No transcript yet (transcript/recording.words.json).")
        lines = transcript_lines(edit, words)
        if around_markers and edit.markers:
            lines = [l for l in lines if any(m - context <= l["edit_end"] and l["edit"] <= m + context
                                             for m in edit.markers)]
        return {"edit_duration": round(edit.total, 3), "markers": edit.markers, "lines": lines}

    def grab(paths, video, edit, times, width):
        out = []
        d = os.path.join(claude_dir(paths), "frames")
        for t in times:
            t = min(max(0.0, float(t)), max(0.0, edit.total - 0.05))
            src = edit.to_source(t)
            f = os.path.join(d, f"edit-{t:07.2f}s.jpg")
            subprocess.run([ffmpeg(), "-y", "-v", "error", "-ss", f"{src:.3f}", "-i", video,
                            "-frames:v", "1", "-vf", f"scale={int(width)}:-2", "-q:v", "3", f],
                           check=True)
            out.append({"edit": round(t, 3), "source": round(src, 3), "path": f})
        return out

    @app.post("/api/frames")
    def api_frames(req: FramesRequest):
        p, edit, paths = current()
        if len(req.times) > 120:
            raise HTTPException(400, "At most 120 frames per call.")
        return {"frames": grab(paths, p["video"], edit, req.times, req.width)}

    @app.post("/claude/handoff")
    def handoff(req: HandoffRequest):
        """The Send to Claude button: write what Claude should look at."""
        p, edit, paths = current()
        if req.mode not in ("markers", "full"):
            raise HTTPException(400, "Mode is markers or full.")
        d = claude_dir(paths)
        words = words_for(paths)
        lines = transcript_lines(edit, words) if words else []
        if req.mode == "markers":
            times = sorted(set([m for m in edit.markers] + [m + 1.5 for m in edit.markers]))
        else:
            step = max(3.0, edit.total / 60)
            times = [i * step for i in range(int(edit.total // step) + 1)]
        frames = grab(paths, p["video"], edit, times, 1280)
        marks = list(enumerate(edit.markers, 1))
        out = [f"# {p['name']}", f"Edit: {fmt(edit.total)} long, {len(edit.kept)} clips. "
               f"Claude should look at: {'the MARKERS only' if req.mode == 'markers' else 'the FULL video'}.",
               f"Note from Ali: {req.note}" if req.note else "", ""]
        for line in lines:
            while marks and marks[0][1] <= line["edit_end"]:
                n, m = marks.pop(0)
                out.append(f"  ▼ MARKER {n} at {fmt(m)}")
            out.append(f"[{fmt(line['edit'])}] {line['text']}")
        for n, m in marks:
            out.append(f"  ▼ MARKER {n} at {fmt(m)}")
        if not words:
            out.append("(No transcript yet.)")
        text = "\n".join(out) + "\n"
        with open(os.path.join(d, "for-claude.txt"), "w", encoding="utf-8") as f:
            f.write(text)
        info = {"mode": req.mode, "note": req.note, "sent_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "markers_edit_seconds": edit.markers, "frames": frames,
                "transcript": os.path.join(d, "for-claude.txt")}
        with open(os.path.join(d, "handoff.json"), "w", encoding="utf-8") as f:
            json.dump(info, f, indent=2)
        return {"ok": True, "frames": len(frames), "file": info["transcript"]}

    @app.get("/api/handoff")
    def api_handoff():
        _p, _edit, paths = current()
        f = os.path.join(paths["edit"], "claude", "handoff.json")
        if not os.path.exists(f):
            raise HTTPException(404, "Send to Claude has not been used for this video yet.")
        with open(f, encoding="utf-8") as fh:
            return json.load(fh)

    # ---- operations applied by the open page -----------------------------------
    @app.post("/api/ops")
    def api_ops(req: OpsRequest):
        need()
        batch = uuid.uuid4().hex
        with OPS_CHANGED:
            OPS["queue"].append({"batch": batch, "ops": req.ops})
            deadline = time.monotonic() + max(0.0, min(req.wait, 30.0))
            while batch not in OPS["results"]:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                OPS_CHANGED.wait(left)
            results = OPS["results"].pop(batch, None)
            if results is None:
                OPS["queue"] = [b for b in OPS["queue"] if b["batch"] != batch]
        if results is None:
            raise HTTPException(504, "The Studio window did not answer. Is it open on this video?")
        return {"results": results}

    @app.get("/api/ops/pending")
    def ops_pending(tab: str = ""):
        if WRITER["tab"] and tab != WRITER["tab"]:
            return {"batches": [], "read_only": True}
        with OPS_LOCK:
            OPS["seen"] = time.time()
            batches, OPS["queue"] = OPS["queue"], []
        return {"batches": batches}

    @app.post("/api/ops/done")
    def ops_done(req: DoneRequest):
        with OPS_CHANGED:
            OPS["results"][req.batch] = req.results
            OPS_CHANGED.notify_all()
        return {"ok": True}
