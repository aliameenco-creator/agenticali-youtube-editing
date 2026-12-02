"""Studio-style voice cleanup for a finished export (video stream is copied, not re-encoded).

    python _tools/studio/enhance_audio.py "<export.mp4>" [out.mp4]

Chain: rumble cut -> FFT denoise -> de-mud/presence EQ -> de-ess -> gentle
compression -> master to -14 LUFS / -1.5 dBTP. Default output: "<name> - enhanced.mp4".
"""
import subprocess
import sys
from pathlib import Path

CHAIN = ",".join([
    "highpass=f=80",
    "afftdn=nr=12:nf=-45:tn=1",
    "equalizer=f=200:t=q:w=1.0:g=-2",      # take out boxiness
    "equalizer=f=3500:t=q:w=1.0:g=2.5",    # presence / clarity
    "equalizer=f=9000:t=h:w=0.7:g=2",      # air
    "deesser=i=0.4:m=0.5:f=0.5",
    "acompressor=threshold=-21dB:ratio=3:attack=8:release=120:makeup=3",
    "loudnorm=I=-14:TP=-1.5:LRA=9",
    "alimiter=limit=0.84",
])


def main():
    src = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else src.with_name(src.stem + " - enhanced.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-stats", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0",
                    "-c:v", "copy", "-af", CHAIN, "-c:a", "aac", "-b:a", "256k", "-ar", "48000",
                    "-movflags", "+faststart", str(out)], check=True)
    print(out)


if __name__ == "__main__":
    main()
