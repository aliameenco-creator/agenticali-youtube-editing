---
name: "agenticali-shorts"
description: "Make or improve AgenticAli vertical shorts (9:16 explainers) in bulk from voiceovers or face videos: create batches, rewrite each short's beats (spec.json) with the shorts MCP, check frames, render. Use when Ali asks for shorts, reels, TikToks, or to improve / fix a short or a batch."
---

# AgenticAli shorts

Shorts live in `shorts/<date> <batch>/NN <name>/` and are made in the Shorts app (`Make shorts.bat`, `_tools/shorts/`, see its README). The app auto-drafts every short from its transcript; **your job is to turn the draft into a real explainer**: right scene per beat, few strong words on screen, timed to the voice. Ali then reviews on the timeline, approves and renders.

Brand: `_brand/BRAND.md` (read it once per session) and `_brand/tokens.json`. Strategy: `_brand/SHORTS-PLAYBOOK.md` (what is working in the niche, hook patterns, how the face is used, posting); read it before improving a batch. The engine applies the colours, fonts, captions and safe zones itself; you only choose scenes, words and timing.

## Tools (shorts MCP)

`list_shorts(batch?)` · `read_short(short)` · `write_spec(short, spec)` · `view_short(short, seconds)` · `set_title(short, title)` · `new_batch(name, files, captions, theme, cuts, music)` · `process(target, force?)` · `render(target, approved_only?)`

`short` = `"<batch folder>/<NN name>"`. Times are seconds on the short's own timeline (the same as `transcript`).

If the MCP is not loaded, use `python _tools/shorts/shorts.py` (`status`, `check`, `stills <short> 1,2,3 --sheet`, `render`) and edit `build/spec.json` directly. The open app picks up file changes within 2 s.

## Making a batch

Ali usually creates batches in the app. If he gives you files: `new_batch(name, files)`. Defaults: captions on, cream, `cuts: "none"` (never cut an AI voiceover: it is already perfect), music auto. Use `cuts: "silence"` only for his own rambly recordings when he asks. A video and an audio file with the same name become one face + voice short.

## Improving a short (the main job)

1. `read_short(short)`: kind (`voice`, `face`, `face+voice`), `small_face`, the transcript as `[start-end] word@time …` lines, the current spec and its warnings.
2. Plan beats (aim for one every 2.5-5 s; 6-12 per 45 s short):
   - **The first 2 s are the hook.** Open on the boldest claim or number (`stat`, `bigword`, or a `title` with a kicker). For face shorts start on `face` (or `split` when `small_face`).
   - **Pick the scene from the meaning:** a number → `stat`; "three things / first, second" → `list`; tools named → `logos` (real logos; one tile per tool, `at` = the spoken name); before vs after / wrong vs right → `compare`; asking an AI → `chat`; code, prompts, commands → `code`; a pipeline (A sends to B) → `flow`; Ali's real site or app → `image` with a screenshot in `<short>/assets/` (capture the real site with Playwright, never a mock-up) and a `focus` box; the ending → `cta` (voice shorts) or `label` "Follow for more" (face shorts); one punchy word → `bigword`; everything else → `title`.
   - **Face shorts:** `face` for the hook, opinions and the CTA; `split` while explaining; `pip` (graphic large, face in a rounded square bottom-left, captions beside it) for dense visuals: lists, flows, code, screenshots, clips; `motion` only for a few seconds of something very dense. Alternate layouts so the face keeps moving between big and small (never more than 2 `pip` beats in a row). Never more than about 6 s of plain `face` in a row without a graphic. When `small_face` is true, use `split` instead of `face`.
   - **On-screen words:** 3-7 words, not the sentence (captions already carry it). One meaning word in `*italics*`. Use the speaker's own words where possible: words that match the transcript rise exactly when spoken; invented words appear with the first matched word.
   - **Hold:** the last on-screen word must be spoken ≥ 1.2 s before the beat ends. If not, use earlier words or move the cut. `write_spec` warns about every violation; fix them all.
   - Fix transcript mishearings on screen, and in captions via `"captions": {"on": true, "fix": {"cloud code": "Claude Code"}}`.
   - Caption key words: set `"captions": {"emphasis": ["Claude", "usage", …]}`, 4 to 8 words that carry the meaning (tool names and numbers are automatic). Only these turn copper.
   - **Bring in the real thing from the web.** When Ali names a product, feature, page, post, price or number: find the official source (Firecrawl search), capture it with Playwright at phone width (400 px viewport, device scale 3, crop to the key paragraph) into `<short>/assets/`, show it with an `image` beat (`focus` on the sentence, `label` = the source), and check the claim against it. List anything the source contradicts in your summary to Ali. Official demo clips: 8 s or less, credited.
3. `write_spec(short, spec)`. Only `start` matters per beat (each one ends at the next start). Keep `theme`, `captions` and `music` from the current spec unless asked. Read the warnings and fix them.
4. `view_short(short, [times])`: 6-10 frames, about 0.6 s after each beat's key word lands, plus one mid-transition. Look at them: overlaps, text too small, empty frames, the face crop. Fix and check again.
5. `set_title` with a short, specific title (it names the export). Tell Ali in one line per short what each beat shows, then say the shorts are ready to review in the app. Do not render until he approves, unless he asks.

For a whole batch: go short by short. Keep the same look across the batch, but never reuse the same scene sequence for every short.

## Hard rules

- Never cut words from an AI voiceover. Never touch `raw/`.
- On-screen text is always English, even when Ali speaks Urdu: translate the meaning and give `at` in seconds (the time of the matching spoken word), because English words will not match an Urdu transcript. Turn captions off (`"captions": {"on": false}`) if the transcript is not usable English.
- Logos only from `_logos/` (the spec resolves them; a warning means the file is missing: download the official one to `_logos/custom/<name>.png` and say so).
- Hooks and voice shorts are faceless. Nothing important goes into the safe zones (the engine keeps scenes out of them; do not put key info in captions only).
- Words that land on screen hold ≥ 1.2 s. Soft, sparse SFX (automatic). Music sits under the voice (automatic).
- Demo content is invented (no real client names) unless it is Ali's own site.

## When the engine needs something new

Scenes live in `_tools/shorts/engine/scenes.js`. Each one draws in a 940 × 1000 box with `draw(t, b, q)`, plus `sfx(b)` and `assets(b)`; helpers are in `core.js` (`R`, `drawLines`, `fitText`, `matchTimes`, `at`, `pill`, `tickMark`, `img`). Add a scene there (and to `SCENES` in `shorts.py`, `SCENE_HELP` / `SCENE_DEFAULT` in `static/app.js`) instead of hand-rendering one short. Check it with `shorts.py stills … --sheet` in both the cream and charcoal themes and in split layout.
