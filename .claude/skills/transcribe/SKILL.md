---
name: transcribe
description: Transcribe a video or audio file locally (faster-whisper on CPU, no API, no AI tokens) into an SRT, a word-timing JSON and a short timestamped text file. Use whenever a video in this workspace has no SRT, or word-level timing is needed for motion graphics or zooms.
---

# Local transcription

```bash
python "_tools/transcribe/transcribe.py" "videos/<folder>/raw/recording.mp4" --out "videos/<folder>/transcript"
# only the hook / first N seconds (fast):
python "_tools/transcribe/transcribe.py" "<file>" --until 30
# better accuracy, slower: --model medium.en   (default small.en; base.en fastest)
```

Outputs, named after the input:
- `<name>.txt`: one short cue per line with `[mm:ss.ss]`. Read this to understand the video; it is the cheapest form.
- `<name>.words.json`: `[{"w","s","e","p"}]` per word (start, end, probability). Sync visuals to `s`. Words with `p < 0.5` may be misheard, so check them.
- `<name>.srt`: short cues (≤7 words / 3.5 s) for the editor or YouTube captions.

Speed: a 7-minute video takes a few minutes on this PC with `small.en`. Run it in the background and do other work meanwhile.

Recurring mishearings ("cloud code" → "Claude Code") go in `_tools/transcribe/fixes.json`. Use whole phrases only; a single common word like "cloud" would also change legitimate uses.

Note: the script passes audio samples to Whisper itself, because faster-whisper's own PyAV decoder breaks with the installed PyAV version.
