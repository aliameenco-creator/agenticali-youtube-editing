# AgenticAli Studio

Local video editor for the workspace (copied from Personal Assistant/editor and adapted to the `videos/` layout). Sync screen recordings with their voice files, remove pauses, cut by hand, add the hook and export.

## Start

Double-click **`Edit video.bat`** in the workspace root. The start screen opens:

- **New video:** type the title (and date), then for each part click *Screen recording* and *Voice* and pick the two files that belong together. *+ Add part* for a second recording session; parts are joined in order. *Sync & open edit* creates `videos/<date> <title>/`, copies the files into `raw/` as `part N - screen.mp4` / `part N - voice.wav` (just `screen` / `voice` for one part), syncs each pair, joins them and opens the edit. Your original files are not moved.
- **Your videos:** *Open* any video whose `raw/` has its pairs. Work already done is skipped, so reopening is instant and your edit is restored.
- In the editor, **Videos** (top bar) goes back to the start screen.

Command line, same pipeline (`edit.py`):

```powershell
python _tools/studio/edit.py "videos/2026-11-07 my video"           # sync, join, transcribe, open
python _tools/studio/edit.py "videos/2026-11-07 my video" --offset 1.2 -0.8   # manual offset per part
python _tools/studio/edit.py                                       # start screen
```

Files dropped into `raw/` by hand are paired automatically when there is one video and one audio, or by the number in their names (`part 1`, `part 2` …).

## Where things go

```
videos/<date title>/
  raw/                     part N - screen.* / part N - voice.*   (never modified)
  build/edit/
    part N.mp4             each pair synced (screen video + voice audio, video stream copied)
    recording.mp4          all parts joined: the video the Studio edits
    recording.studio.json  your edit (autosaved)
    parts.json             where each part starts and ends in recording.mp4
    cache/                 playback proxy
  build/hooks/             hooks imported in the Studio (build/ is also where the Hook tab finds motion-explainer renders)
  transcript/recording.*   word-level transcript of recording.mp4, made in the background, used for transcript cuts
  exports/<date title> - edit.mp4
```

The transcript is made from `recording.mp4`, so its times are the Studio's source times: a cut list built from the words lines up with the timeline exactly.

## Motion graphics and Claude

**Motion track.** Motion graphics (explainers made with the motion-explainer skill, MP4s under `build/`) sit on the *Motion* track above the main track. Each one covers the picture while your voice keeps playing; its own sound (SFX) mixes in at its volume. It is pinned to the source time of the words it explains, so it moves with them when you change cuts earlier in the video. Click to select (the playhead jumps to it), drag to move, drag its right edge to trim, Delete removes, Ctrl+Z undoes. Export composites them in the same single encode pass, placed by their words on the frame-snapped edit.

**Send to Claude** (top bar). Choose *Markers only* (the places you marked with M) or *Full video*, add an optional note, and click *Prepare for Claude*. It writes `build/edit/claude/for-claude.txt` (only the words you kept, on final-video times, with your markers inline), `handoff.json` and still frames in `build/edit/claude/frames/`. Then tell Claude in chat.

**Studio MCP** (`mcp_server.py`, registered in the workspace `.mcp.json`; needs `pip install "mcp>=2"`). Claude works on the open edit through the running Studio: `studio_status`, `read_transcript` (cut video, optionally just around markers), `read_handoff`, `view_frames`, `cut_ranges` / `restore_ranges` (source times, from the transcript), `add_overlay` / `update_overlay` / `remove_overlay`, `show_in_studio`, `open_video`. Claude never writes the save file: changes are queued (`claude_api.py`) and applied by the open Studio window itself, so they appear live, autosave, and are one Ctrl+Z step each. The Studio window must be open.

## Editor


The Studio looks and handles like CapCut desktop: media on the left, player in the middle, details on the right, and a full-width timeline. Each clip has a teal name bar with its timecode, a filmstrip and a thin waveform strip with bars rising from the clip's bottom edge. It opens in its own app window (Edge or Chrome `--app`); pass `--browser-tab` to use a normal tab.

Keyboard shortcuts follow CapCut's default keymap (the action names match CapCut's own `User Data/Config/Shortcut` files): Space, J/K/L, Ctrl+B split, Q/W delete left/right, Backspace/Del, Ctrl+Z / Ctrl+Shift+Z, A select tool, B split tool, N snapping, S preview axis, M markers, I/O range (Delete cuts it exactly), Up/Down edit points, Left/Right frames, Shift+Left/Right one second, Ctrl+= / Ctrl+- / Shift+Z zoom, Ctrl+I import, Ctrl+E export. Click a clip to select it, Ctrl/Shift+click to add, drag on empty track space to box select. The full list is under Shortcuts in the top bar. Clips cannot be dragged to reorder; the timeline is always magnetic.

**Hook:** Import a video (Ctrl+I, the Import button, or drop a file on the window) and it becomes the hook: copied to `build/hooks/`, placed in front of the edit on the timeline and played before it. Any clip in the Media bin can be used as the hook or added after the edit. Export renders the hook and the cut edit in one encode pass, so the edit is never encoded twice.

**Progress:** Importing a hook shows upload size, speed and time left. Waveform, thumbnails and the playback proxy report percent and time left in the top bar. Export shows percent, time left, speed and an expected finish time, and estimates the duration before you start from your previous export speed (`export_stats.json`). The start screen shows each copy / sync / join step with a progress bar.

**Timeline behaviour (CapCut):** the scale only changes when you zoom; cutting, trimming or adding a hook never rescales the timeline, the clips after an edit slide back to close the gap and the view stays where it is. Grab the playhead line anywhere along its height (diamond cursor) or the ruler and drag it; any drag near the left or right end scrolls the timeline. Hovering a clip edge shows the CapCut trim cursor and a cyan edge; dragging it trims or recovers footage, the player shows the edge frame and the playhead holds its place. Q deletes the part of the clip left of the playhead and W the part right of it; a playhead on a clip's first frame belongs to that clip, so W there removes the whole clip. After Q or W the playhead sits on the join, ready for the next cut. Every clip edge is a real cut point: cut padding is written into the cuts when pauses are removed. The Cut padding slider re-applies live while the edit is still the untouched pause analysis; after manual cuts it applies to the next Remove pauses.

Drag the divider above the timeline to resize it. The zoom slider goes down to frame level. Waveform settings change its height and visual boost without changing audio volume.

**Sync** (`sync.py`) finds where the voice starts on the screen recording by matching their audio, verifies the offset in five windows within the first ten minutes, drops the screen audio and uses only the voice. A short voice file is padded with silence to keep the full video. Inconsistent matches stop with an explanation; set a manual offset per part on the start screen (*Manual sync offset*) or with `--offset`. Positive means the voice started after the video. Clock drift is detected when the sampled matches differ by more than 80 ms; it is not automatically corrected.

**Pause removal cuts only true silence.** When a video opens, the Studio measures that recording's own silence level (its noise floor) and marks only stretches that stay at that level for at least 0.55 s; quiet speech, word endings and breaths are never cut, and filler words are left for you. On a 7-minute test recording the old Auto-Editor list removed 308 s including speech in 150 of 194 cuts; the new detection removes 198 s, all of it at the -81 dB floor. Remove pauses re-runs it: Shortest pause (0.4 to 1.2 s, default 0.55 s), Silence level (Auto or a fixed dB), Breathing room (default 100 ms of pause kept next to speech, written into the cuts).

**Clip audio (CapCut's Audio tab):** select one or more clips and the right panel shows Audio and Clip tabs: Volume (-60 dB = mute to +20 dB), Fade in and Fade out. Changes play live through the two-player engine, show in the waveform, are undoable, and export exactly (each clip gets its own volume and fades; clips with different settings are never merged into one cut). A selected hook has Volume.

**Export destination and cancel:** the Export dialog shows where the video will be saved. Change... opens the Windows folder picker (remembered per project and as the default); Default returns to the video's `exports/`. If a video with that name exists you are asked before it is replaced. Cancel export stops the encoder at once and leaves no file behind; an earlier video with the same name is untouched.

Colours are sampled from CapCut 9.6: window `#131313`, panels `#262626`, panel headers `#2f2f2f`, accent `#00bfcc`, clips `#004d52` with `#00777e` waveform bars.

**Autosave:** every change is saved within half a second to `<video>.studio.json` next to the recording (written atomically). Reopening the same video restores the edit, hook, appended clips, markers and settings; the top bar shows "Auto saved" with the time. If the video is re-synced, the old save is ignored.

**Export** groups the kept clips and seeks to each group instead of decoding removed stretches, cuts on exact frame boundaries (rounded outward, so snapping never removes sound) and adds 10 ms fades at cuts. `python _tools/studio/tests/check_export_sync.py <video>` verifies length, audio alignment and frames against the source; on a 169-cut edit the output matched to the millisecond with audio within 0.5 ms, and exported in 21 s instead of 72 s.

Opening a new project closes a Studio still running from an earlier session (never during an export; then it uses the next free port), and an already open Studio window reloads onto the new project.

The final 100% appears only after the output is complete. Refreshing reconnects to an active export. Outputs go to `exports/<name>.mp4`; a successful repeat export replaces that named output, while a failed encode preserves the previous file.

The exporter probes NVIDIA, AMD, and Intel H.264 hardware encoders and falls back to CPU encoding on failure. An uncut video uses stream copy, avoiding video re-encoding. Frame-accurate cuts still need encoding; a hook or appended clip is joined in the same pass. Speed depends on source resolution, effects, and hardware; no fixed speedup is guaranteed.

This is audio-based pause editing, not transcript or visual-scene understanding. It does not identify mistakes, repeated takes, or select B-roll. Export order is hook, edit, then any appended clips (reorder them under Hook). Gain previews live; loudness normalization is applied on export.

Implementation references: [FFmpeg progress](https://ffmpeg.org/ffmpeg.html), [audio filters](https://ffmpeg.org/ffmpeg-filters.html).

Validation:

```powershell
python -m unittest discover -s _tools/studio/tests -p "test_*.py" -v
node --check _tools/studio/static/app.js
```

Optional browser smoke tests: start `python _tools/studio/app.py <copy of a recording.mp4> --no-open --port 8017` and run `node _tools/studio/tests/check_browser.mjs`; another on port 8018 for `check_playback.mjs`. Run them on a copy, never a real project: they edit and autosave (set `EDITOR_SAVE_FILE` to the copy's `.studio.json`, and optionally `EDITOR_EXPORT_DIR` to an empty folder to test Cancel). `check_cuts_stress.mjs` (port 8017) runs 300 random Q / W / split / delete edits and checks every result and undo.

CapCut instead of the Studio: `python _tools/studio/capcut.py export "videos/<folder>/build/edit/recording.mp4"` writes an editable CapCut project to that video's `build/capcut/` (see [CAPCUT.md](CAPCUT.md)).
