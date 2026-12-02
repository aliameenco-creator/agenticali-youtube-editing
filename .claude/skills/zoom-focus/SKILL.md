---
name: zoom-focus
description: Add smooth zoom-ins with the surroundings blurred to screen-recording footage, timed to what Ali is pointing at or talking about. Use when a talking-over-screen section needs more engagement, or Ali asks to zoom into / highlight part of the screen.
---

# Zoom-focus on screen recordings

Tool: `_tools/zoom-focus/zoomfocus.py`. Per frame it eases a camera zoom toward a rectangle (0.6 s in, 0.5 s out), blurs and slightly darkens everything outside it (feathered rounded mask), draws a thin copper outline, and pastes the facecam back untouched.

## Steps

1. Find moments in `transcript/recording.txt` where Ali says "this section / this card / this text / look at…".
2. Grab frames at those times with a 100 px grid (ffmpeg + PIL) and read off the rect `[x, y, w, h]` in source pixels. Include a little context; the zoom is capped at `max_zoom` (2.2).
3. Write `build/zooms/zooms.json` (format in the script docstring). Set `keep` to the facecam box.
4. `python zoomfocus.py zooms.json preview` renders the zoomed middle frame of each zoom to `preview/` and prints a `change` score. Anything flagged "region moves" means the page scrolled inside the window. Measure frame-to-frame motion and trim the window to the still part, or split it into two zooms with new rects.
5. `python zoomfocus.py zooms.json clips` writes one mp4 per zoom with audio, to check motion.
6. `python zoomfocus.py zooms.json render` writes the whole video (audio copied). On this PC that's roughly real-time.

Rules of thumb: windows of 3–9 s, with at least 2 s between zooms. Don't zoom during scrolling or typing. One idea per zoom.
