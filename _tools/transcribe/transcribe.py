"""Local transcription: video/audio -> SRT + word-level JSON. Runs on CPU, no API, no AI tokens.

usage:
  python transcribe.py "<video or audio>"                 # writes next to the input
  python transcribe.py "<file>" --model small.en --until 30  # only the first 30 s (fast, e.g. a hook)
  python transcribe.py "<file>" --out "<folder>"

outputs (named after the input):
  <name>.srt          subtitle cues (<= ~7 words / 3.5 s each), ready for editors
  <name>.words.json   [{"w": "word", "s": start, "e": end, "p": prob}], what the motion engine syncs to
  <name>.txt          plain transcript, one cue per line, with [mm:ss] stamps (cheap to read)

Models (downloaded once to ~/.cache/huggingface): base.en (fastest), small.en (default, good),
medium.en (best, slow on CPU). Fixes like "cloud code" -> "Claude Code" are applied from fixes.json.
"""
import argparse, json, os, re, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))


def extract_audio(src, until=None):
    # 16 kHz mono WAV is what Whisper wants; decoding once with ffmpeg is faster than letting it decode the mp4
    fd, wav = tempfile.mkstemp(suffix=".wav"); os.close(fd)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src]
    if until: cmd += ["-t", str(until)]
    cmd += ["-vn", "-ac", "1", "-ar", "16000", wav]
    subprocess.run(cmd, check=True)
    return wav


def load_fixes():
    p = os.path.join(HERE, "fixes.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}


def apply_fixes(text, fixes):
    for wrong, right in fixes.items():
        text = re.sub(r"\b" + re.escape(wrong) + r"\b", right, text, flags=re.I)
    return text


def ts(t, sep=","):
    h, r = divmod(t, 3600); m, s = divmod(r, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d}{sep}{int(round((s % 1) * 1000)) % 1000:03d}"


def cues_from_words(words, max_words=7, max_dur=3.5, gap=0.6):
    # break on sentence punctuation, pauses, length or duration so cues stay short and readable
    cues, cur = [], []
    for i, w in enumerate(words):
        if cur and (w["s"] - cur[-1]["e"] > gap or len(cur) >= max_words or w["e"] - cur[0]["s"] > max_dur):
            cues.append(cur); cur = []
        cur.append(w)
        if re.search(r"[.?!]$", w["w"]):
            cues.append(cur); cur = []
    if cur: cues.append(cur)
    return cues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--model", default="small.en")
    ap.add_argument("--until", type=float, help="only transcribe the first N seconds")
    ap.add_argument("--out", help="output folder (default: next to the input)")
    a = ap.parse_args()

    from faster_whisper import WhisperModel
    src = os.path.abspath(a.src)
    out_dir = a.out or os.path.dirname(src)
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, os.path.splitext(os.path.basename(src))[0])

    t0 = time.time()
    wav = extract_audio(src, a.until)
    model = WhisperModel(a.model, device="cpu", compute_type="int8", cpu_threads=os.cpu_count() or 4)
    # pass samples, not a path: faster-whisper's own PyAV decoder breaks with newer PyAV versions
    import numpy as np, scipy.io.wavfile as wf
    audio = wf.read(wav)[1].astype(np.float32) / 32768.0
    segs, info = model.transcribe(audio, word_timestamps=True, vad_filter=True, beam_size=5,
                                  condition_on_previous_text=False)
    fixes = load_fixes()
    words = []
    for seg in segs:
        for w in seg.words:
            txt = w.word.strip()
            if txt:
                words.append({"w": txt, "s": round(w.start, 3), "e": round(w.end, 3), "p": round(w.probability, 3)})
        print(f"\r  {seg.end:7.1f}s / {info.duration:.1f}s", end="", flush=True)
    os.remove(wav)
    print()

    # multi-word fixes ("cloud code") are applied on the joined cue text; single-word fixes per word too
    for w in words:
        w["w"] = apply_fixes(w["w"], {k: v for k, v in fixes.items() if " " not in k})

    cues = cues_from_words(words)
    with open(base + ".srt", "w", encoding="utf-8") as f:
        for i, c in enumerate(cues, 1):
            f.write(f"{i}\n{ts(c[0]['s'])} --> {ts(c[-1]['e'])}\n{apply_fixes(' '.join(w['w'] for w in c), fixes)}\n\n")
    with open(base + ".txt", "w", encoding="utf-8") as f:
        for c in cues:
            m, s = divmod(c[0]["s"], 60)
            f.write(f"[{int(m):02d}:{s:05.2f}] {apply_fixes(' '.join(w['w'] for w in c), fixes)}\n")
    json.dump(words, open(base + ".words.json", "w", encoding="utf-8"), indent=0, ensure_ascii=False)

    low = [w for w in words if w["p"] < 0.5]
    print(f"done in {time.time() - t0:.0f}s: {len(words)} words, {len(cues)} cues, {len(low)} low-confidence words")
    print(f"  {base}.srt\n  {base}.words.json\n  {base}.txt")


if __name__ == "__main__":
    main()
