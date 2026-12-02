# AgenticAli YouTube editing workspace

Master folder for every @agenticali video. Shared assets live in `_` folders at the top; each long video gets its own dated folder under `videos/`, and shorts are made in batches under `shorts/`.

## Layout

```
_brand/            Ali's brand assets: photos, colour + type sheet, frames, glows, Skool thumbnail
  BRAND.md         The brand guide (colours, type, motion, shorts safe zones, mix); shareable
  tokens.json      The same brand as data: the shorts engine reads it (edit this to re-brand)
_logos/            Logo library (bright / dark / color / svg / wordmarks + manifest.json, resolver.py)
  custom/          Logos added by hand that are not in the library yet
_music/            Music beds, named "YYYY-MM-DD <mood> <bpm> (<source>).wav". Reuse before generating new ones.
Edit video.bat     Opens the Studio start screen (pick screen + voice per part, or open a video)
Make shorts.bat    Opens the Shorts app (many vertical shorts at once); each app links to the other
_tools/
  studio/          Local CapCut-style editor + sync/join pipeline (edit.py, sync.py, app.py). See its README.md
  shorts/          Shorts app + pipeline (app.py, shorts.py, engine/, mcp_server.py). See its README.md
  transcribe/      Local Whisper → SRT + word timings (no API, no tokens)
  zoom-focus/      Smooth zoom into a screen region with the rest blurred, for screen-recording footage
  motion-engine/   Canvas → MP4 renderer (head.html, helpers.js, render.py, sfxlib.py, sheet.py, fonts/)
.claude/skills/    Skills Claude loads for this workspace (motion explainer, shorts, transcribe, zoom-focus)
videos/
  YYYY-MM-DD <title>/
    raw/           Recordings, untouched: "part N - screen.mp4" + "part N - voice.wav" (or screen/voice for one part)
    transcript/    recording.srt, recording.words.json, recording.txt
    build/         Source for everything generated (edit/, hook/, explainers/, zooms/ …): code, stills, intermediate renders
      edit/        Studio: synced parts, recording.mp4 (joined, the edit source), recording.studio.json (the edit), parts.json
    exports/       Finished files to drop in the editor or upload
    thumbnail.png
```

## Starting a new video

1. Ali double-clicks `Edit video.bat`, types the title, picks the screen recording + voice file for each part and clicks *Sync & open edit*. This creates `videos/YYYY-MM-DD <title>/` with `raw/ transcript/ build/ exports/`, copies the files into `raw/`, syncs each pair, joins them into `build/edit/recording.mp4`, opens the Studio and transcribes in the background. Same from the CLI: `python _tools/studio/edit.py "videos/<folder>"`. Thumbnail goes in the folder root.
2. Transcript: `transcript/recording.{srt,words.json,txt}` is made from `build/edit/recording.mp4`, so its times are the Studio's source times. If missing: `python _tools/transcribe/transcribe.py "videos/<folder>/build/edit/recording.mp4" --out "videos/<folder>/transcript"`. Read `recording.txt` (short, timestamped) instead of the SRT to save tokens. Add recurring mishearings to `_tools/transcribe/fixes.json`.
3. Work on the open edit through the **studio MCP** tools (`_tools/studio/mcp_server.py`), never by writing `recording.studio.json` (the open Studio overwrites it). Transcript cuts: from `read_transcript` / `recording.words.json` find mistakes, repeated takes (keep the last), false starts and filler, then `cut_ranges` with source times; Ali reviews and adjusts them in the Studio and exports to `exports/`. Before cutting read `_tools/studio/editing-rules.md` (what Ali taught us); after cutting run `python _tools/studio/learn_from_edits.py snapshot "videos/<folder>"`, and after Ali re-edits run `... diff ...` and add the patterns to the rules.
4. Motion graphics: Ali marks spots with M and clicks *Send to Claude* (Markers only or Full video). Read it with `read_handoff` + `read_transcript(around_markers=True)` (markers mode) or the full `read_transcript`, and look with `view_frames` (only at the markers unless Ali asked for the full video). Build each explainer with the `agenticali-motion-explainer` skill in `build/explainers/<name>/`, timed to the words' **edit** times, with its SFX muxed into the MP4, then `add_overlay(path, source_seconds=<first word's source time>)`. Hooks: same skill, in `build/hook/`; Ali puts the hook in front from the Hook tab.
5. Screen-recording sections: list zooms in `build/zooms/zooms.json`, run `preview`, fix anything flagged, then `render` (see `_tools/zoom-focus/zoomfocus.py`).
6. Exports go to `exports/` with descriptive names (`<title> - edit.mp4`, `hook - final (voice + sfx + music).mp4`, `hook - sfx only.wav`, …).

## Shorts

Separate from the long-video pipeline. Ali opens `Make shorts.bat` (or *Shorts ↗* on the Studio start screen), drops any number of voiceovers and/or face videos into a new batch and picks captions, look (cream / charcoal), voice cuts (default **none**: AI voiceovers are never cut) and music.

```
shorts/<date> <batch>/
  batch.json  exports/NN <title>.mp4
  NN <slug>/  meta.json  raw/  transcript/audio.*  assets/  build/{spec.json, audio.wav, source.mp4, face.json, …}
```

Each short is processed in the background (prepare, transcribe, face tracking, auto-draft). Then Claude improves the beats with the `agenticali-shorts` skill through the **shorts MCP** (`read_short`, `write_spec`, `view_short`, …; never hand-render a short). Ali reviews each short live on its timeline, approves, and clicks *Render approved* (two at a time). Voice-only shorts are full-screen motion graphics; face shorts switch per beat between `face`, `split` and `motion`.

## Rules

- Logos: always the real logo from `_logos/` (pick `color/`, or `bright/` on dark and `dark/` on light). If one is missing, download the official one into `_logos/custom/` and say so.
- When a video shows a site or app Ali built, use that real site (capture it with Playwright from its source file), never a mock-up.
- Hooks are faceless unless Ali asks otherwise.
- Words that land on screen hold ≥1.2 s after they are spoken.
- Mix: voice on top; music ≈10 dB under the voice and side-chain ducked; SFX ≈7 dB under; master to −14 LUFS, −1.5 dBTP.
- Never delete raw footage or exports. Old build folders can be archived inside their video folder.
