"""Zoom-focus: smooth camera zoom into a screen region while everything around it softly blurs.

usage:
  python zoomfocus.py zooms.json preview   # stills at the middle of every zoom -> <out_dir>/preview/
  python zoomfocus.py zooms.json clips     # short mp4 per zoom (with audio) to check motion
  python zoomfocus.py zooms.json render    # whole video, zooms applied, audio copied

zooms.json:
{
  "src": "../raw/recording.mp4",            # relative to the json file
  "out": "../exports/main - zooms.mp4",
  "keep": [1615, 790, 290, 290],            # optional: region drawn untouched on top (facecam)
  "max_zoom": 2.2, "fill": 0.62,            # optional: zoom cap, share of the frame the region fills
  "zooms": [
    {"start": 26.4, "end": 31.6, "rect": [600, 300, 720, 340], "note": "the color... super generic"}
  ]
}
rect = x, y, w, h in source pixels. Zoom eases in over 0.6 s and out over 0.5 s inside start..end.
Pick windows where the page does not scroll, then check with `preview` before `render`.
"""
import json, os, subprocess, sys, math
import numpy as np, cv2

COP = np.array([53, 140, 227], np.float32)  # brand copper #E38C35 in BGR


def eio(p):
    p = min(1.0, max(0.0, p))
    return 4 * p ** 3 if p < .5 else 1 - (-2 * p + 2) ** 3 / 2


def envelope(t, z, tin=.6, tout=.5):
    return eio((t - z["start"]) / tin) * (1 - eio((t - (z["end"] - tout)) / tout))


def rounded_mask(W, H, r, rad, feather):
    m = np.zeros((H, W), np.float32)
    x, y, w, h = [int(round(v)) for v in r]
    cv2.rectangle(m, (x + rad, y), (x + w - rad, y + h), 1, -1)
    cv2.rectangle(m, (x, y + rad), (x + w, y + h - rad), 1, -1)
    for cx, cy in [(x + rad, y + rad), (x + w - rad, y + rad), (x + rad, y + h - rad), (x + w - rad, y + h - rad)]:
        cv2.circle(m, (cx, cy), rad, 1, -1)
    if feather > 0:
        m = cv2.GaussianBlur(m, (0, 0), feather)
    return m


def fast_blur(img, sigma):
    if sigma < .5: return img
    small = cv2.resize(img, (img.shape[1] // 4, img.shape[0] // 4), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), sigma / 4)
    return cv2.resize(small, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)


def apply(frame, z, k, cfg):
    """frame: HxWx3 uint8 BGR; k: 0..1 zoom strength."""
    H, W = frame.shape[:2]
    rx, ry, rw, rh = z["rect"]
    Z = min(cfg.get("max_zoom", 2.2), cfg.get("fill", .62) * W / rw, cfg.get("fill", .62) * H / rh * 1.25)
    Z = max(1.0, Z)
    zf = 1 + (Z - 1) * k
    vw, vh = W / zf, H / zf
    cx = (1 - k) * W / 2 + k * (rx + rw / 2)
    cy = (1 - k) * H / 2 + k * (ry + rh / 2)
    x0 = min(max(cx - vw / 2, 0), W - vw); y0 = min(max(cy - vh / 2, 0), H - vh)
    M = np.float32([[zf, 0, -x0 * zf], [0, zf, -y0 * zf]])
    sharp = cv2.warpAffine(frame, M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    R = [(rx - x0) * zf, (ry - y0) * zf, rw * zf, rh * zf]
    pad = 14
    R = [R[0] - pad, R[1] - pad, R[2] + 2 * pad, R[3] + 2 * pad]
    blur = fast_blur(sharp, 2 + 18 * k).astype(np.float32) * (1 - .22 * k)
    m = rounded_mask(W, H, R, 16, 3 + 6 * (1 - k))[..., None] * min(1, k * 3) + (1 - min(1, k * 3))
    out = sharp.astype(np.float32) * m + blur * (1 - m)
    if cfg.get("outline", True) and k > .05:
        ol = np.zeros((H, W), np.uint8)
        x, y, w, h = [int(round(v)) for v in R]
        cv2.rectangle(ol, (x, y), (x + w, y + h), 255, 2, lineType=cv2.LINE_AA)
        a = (ol.astype(np.float32) / 255 * min(1, (k - .05) * 2) * .9)[..., None]
        out = out * (1 - a) + COP * a
    out = np.clip(out, 0, 255).astype(np.uint8)
    kp = cfg.get("keep")
    if kp:
        x, y, w, h = kp
        out[y:y + h, x:x + w] = frame[y:y + h, x:x + w]
    return out


def probe(src):
    o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate",
                        "-show_entries", "format=duration", "-of", "json", src], capture_output=True, text=True).stdout
    j = json.loads(o); s = j["streams"][0]; n, d = s["r_frame_rate"].split("/")
    return s["width"], s["height"], float(n) / float(d), float(j["format"]["duration"])


def reader(src, W, H, start=0, dur=None):
    cmd = ["ffmpeg", "-v", "error", "-ss", str(start), "-i", src]
    if dur: cmd += ["-t", str(dur)]
    cmd += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=W * H * 3 * 4)
    while True:
        b = p.stdout.read(W * H * 3)
        if len(b) < W * H * 3: break
        yield np.frombuffer(b, np.uint8).reshape(H, W, 3)
    p.wait()


def writer(out, W, H, fps, audio_src=None, a_start=0, a_dur=None):
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-"]
    if audio_src:
        cmd += ["-ss", str(a_start)] + (["-t", str(a_dur)] if a_dur else []) + ["-i", audio_src, "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "256k"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-shortest", out]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE)


def main():
    cfg_path, mode = sys.argv[1], sys.argv[2]
    base = os.path.dirname(os.path.abspath(cfg_path))
    cfg = json.load(open(cfg_path, encoding="utf-8"))
    src = os.path.normpath(os.path.join(base, cfg["src"]))
    W, H, fps, dur = probe(src)
    zooms = sorted(cfg["zooms"], key=lambda z: z["start"])

    if mode == "preview":
        d = os.path.join(base, "preview"); os.makedirs(d, exist_ok=True)
        for i, z in enumerate(zooms):
            t = z["start"] + .6 + (z["end"] - z["start"] - 1.1) / 2
            f = next(reader(src, W, H, t, 1 / fps))
            cv2.imwrite(os.path.join(d, f"z{i:02d}_{t:07.2f}.jpg"), apply(f, z, 1.0, cfg), [cv2.IMWRITE_JPEG_QUALITY, 88])
            # stability check: how much the region changes across the zoom (page scrolled = big number)
            a = next(reader(src, W, H, z["start"] + .3, 1 / fps)); b = next(reader(src, W, H, z["end"] - .3, 1 / fps))
            x, y, w, h = z["rect"]
            diff = float(np.mean(np.abs(a[y:y + h, x:x + w].astype(int) - b[y:y + h, x:x + w].astype(int))))
            print(f"z{i:02d} {z['start']:7.2f}-{z['end']:7.2f}  change={diff:5.1f}{'  <- region moves, check' if diff > 12 else ''}  {z.get('note', '')}")
        return

    if mode == "clips":
        d = os.path.join(base, "clips"); os.makedirs(d, exist_ok=True)
        for i, z in enumerate(zooms):
            a, b = z["start"] - .5, z["end"] + .5
            w = writer(os.path.join(d, f"z{i:02d}.mp4"), W, H, fps, src, a, b - a)
            for j, f in enumerate(reader(src, W, H, a, b - a)):
                t = a + j / fps; k = envelope(t, z)
                w.stdin.write((apply(f, z, k, cfg) if k > .001 else f).tobytes())
            w.stdin.close(); w.wait(); print("clip", i)
        return

    out = os.path.normpath(os.path.join(base, cfg["out"]))
    w = writer(out, W, H, fps, src, 0, None)
    n = int(dur * fps)
    for j, f in enumerate(reader(src, W, H)):
        t = j / fps
        k, z = 0, None
        for zz in zooms:
            if zz["start"] <= t <= zz["end"]:
                kk = envelope(t, zz)
                if kk > k: k, z = kk, zz
        w.stdin.write((apply(f, z, k, cfg) if k > .001 else f).tobytes())
        if j % 300 == 0: print(f"\r  {t:6.1f}s / {dur:.1f}s", end="", flush=True)
    w.stdin.close(); w.wait(); print("\n", out)


if __name__ == "__main__":
    main()
