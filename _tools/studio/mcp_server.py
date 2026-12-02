#!/usr/bin/env python3
"""MCP server: lets Claude work on the edit open in the AgenticAli Studio.

It talks to the running Studio (Edit video.bat) over its local HTTP API (see
claude_api.py). Edits are applied by the open Studio window itself, so they
show up live, autosave, and can be undone with Ctrl+Z like a manual edit.

Times: "edit seconds" are positions in the cut video (what the viewer sees,
hook not counted); "source seconds" are positions in build/edit/recording.mp4
and in transcript/recording.words.json.

Registered for this workspace in .mcp.json. Needs: pip install "mcp>=2"
"""
import json
import os
import urllib.error
import urllib.request

from mcp.server.mcpserver import Image, MCPServer

mcp = MCPServer("agenticali-studio")
PORTS = [int(os.environ["STUDIO_PORT"])] if os.environ.get("STUDIO_PORT") else list(range(8000, 8011))
_base = {"url": None}


def _request(method, path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(_studio() + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get("detail")
        except ValueError:
            detail = None
        raise RuntimeError(detail or f"Studio answered {exc.code}") from None


def _studio():
    """Base URL of the running Studio (the one with a video open, if several)."""
    if _base["url"]:
        try:
            urllib.request.urlopen(_base["url"] + "/instance", timeout=2)
            return _base["url"]
        except OSError:
            _base["url"] = None
    found = None
    for port in PORTS:
        url = f"http://127.0.0.1:{port}"
        try:
            with urllib.request.urlopen(url + "/instance", timeout=1) as res:
                info = json.loads(res.read())
        except OSError:
            continue
        found = found or url
        if info.get("open"):
            found = url
            break
    if not found:
        raise RuntimeError("The Studio is not running. Ask Ali to open it (Edit video.bat).")
    _base["url"] = found
    return found


def _ops(ops, wait=30.0):
    return _request("POST", "/api/ops", {"ops": ops, "wait": wait}, timeout=wait + 5)["results"]


@mcp.tool()
def studio_status() -> dict:
    """The video open in the Studio: folder, source and edit length, clip count,
    markers (edit seconds), overlays, whether a transcript exists, and whether
    the Studio window is connected (page_seen_seconds_ago)."""
    return _request("GET", "/api/state")


@mcp.tool()
def read_transcript(around_markers: bool = False, context_seconds: float = 6.0) -> dict:
    """Transcript of the CUT video: only the words that survive the cuts, in short
    lines with their edit time (edit/edit_end) and source time (src/src_end).
    around_markers=True returns only lines within context_seconds of Ali's markers."""
    return _request("GET", f"/api/transcript?around_markers={str(around_markers).lower()}"
                           f"&context={context_seconds}")


@mcp.tool()
def read_handoff() -> dict:
    """What Ali asked for with the Send to Claude button: mode ("markers" = look
    only at the marked places, "full" = the whole video), note, marker times,
    frame files and the for-claude.txt transcript path."""
    return _request("GET", "/api/handoff")


@mcp.tool()
def view_frames(edit_seconds: list[float], width: int = 960) -> list:
    """Still frames of the cut video at these edit times, to see what is on
    screen there. Returned as images (up to 12; more are saved and listed)."""
    frames = _request("POST", "/api/frames", {"times": edit_seconds, "width": width}, timeout=180)["frames"]
    out = []
    for f in frames[:12]:
        out.append(f"edit {f['edit']:.2f}s (source {f['source']:.2f}s):")
        out.append(Image(path=f["path"]))
    if len(frames) > 12:
        out.append("More frames saved: " + ", ".join(f["path"] for f in frames[12:]))
    return out


@mcp.tool()
def cut_ranges(source_ranges: list[list[float]]) -> list:
    """Remove these SOURCE-time ranges [[start, end], ...] from the edit (mistakes,
    repeated takes, filler). Use word times from transcript/recording.words.json.
    One undo step in the Studio. Ali reviews and adjusts them there."""
    return _ops([{"type": "cut", "ranges": source_ranges}])


@mcp.tool()
def restore_ranges(source_ranges: list[list[float]]) -> list:
    """Put SOURCE-time ranges back into the edit (undo a cut)."""
    return _ops([{"type": "restore", "ranges": source_ranges}])


@mcp.tool()
def add_overlay(path: str, edit_seconds: float | None = None, source_seconds: float | None = None,
                duration: float | None = None, label: str | None = None, volume_db: float = 0.0,
                start_in_file: float = 0.0) -> list:
    """Lay a motion graphic (an MP4 under the video's build/ or exports/) over the
    edit on the Motion track. Place it by edit_seconds, or better by
    source_seconds of the first word it explains, so it follows that word if
    cuts change. duration defaults to the file length. Its audio (SFX) plays at
    volume_db; the picture covers the edit while it plays."""
    op = {"type": "overlay_add", "path": path, "label": label, "vol": volume_db, "in": start_in_file}
    if source_seconds is not None:
        op["src"] = source_seconds
    else:
        op["at"] = edit_seconds or 0.0
    if duration:
        op["dur"] = duration
    return _ops([op])


@mcp.tool()
def update_overlay(overlay_id: str, edit_seconds: float | None = None, source_seconds: float | None = None,
                   duration: float | None = None, volume_db: float | None = None, label: str | None = None) -> list:
    """Move, trim, relabel or change the volume of an overlay (ids from studio_status)."""
    op = {"type": "overlay_update", "id": overlay_id, "at": edit_seconds, "src": source_seconds,
          "dur": duration, "vol": volume_db, "label": label}
    return _ops([{k: v for k, v in op.items() if v is not None}])


@mcp.tool()
def remove_overlay(overlay_id: str) -> list:
    """Delete an overlay from the Motion track."""
    return _ops([{"type": "overlay_remove", "id": overlay_id}])


@mcp.tool()
def show_in_studio(edit_seconds: float) -> list:
    """Move the Studio's playhead to this edit time so Ali sees the spot."""
    return _ops([{"type": "seek", "at": edit_seconds}])


@mcp.tool()
def open_video(folder: str) -> dict:
    """Open (sync/join if needed) a video folder from videos/ in the Studio."""
    _request("POST", "/start/open", {"folder": folder})
    return {"started": True, "check": "studio_status in a few seconds"}


if __name__ == "__main__":
    mcp.run()
