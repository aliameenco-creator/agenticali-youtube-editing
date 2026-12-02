# python render.py stills 51,52.5   |   python render.py video START END out.mp4
import sys, base64, subprocess, http.server, threading, functools, os
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); mode = sys.argv[1]
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
port=8771+os.getpid()%200
srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Q, directory=HERE)); threading.Thread(target=srv.serve_forever, daemon=True).start()
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1920, "height": 1080})
    pg.on("pageerror", lambda e: print("pageerror:", e)); pg.on("console", lambda m: print("console:", m.text) if m.type=="error" else None)
    pg.goto(f"http://127.0.0.1:{port}/v.html"); pg.wait_for_function("window.ready===true", timeout=20000)
    def grab(t, fmt='png'):
        d = pg.evaluate("t=>{draw(t);return document.getElementById('c').toDataURL('image/png');}", t)
        return base64.b64decode(d.split(",", 1)[1])
    if mode == "sfx":
        import json; json.dump(pg.evaluate("window.SFX"),open(os.path.join(HERE,"sfx.json"),"w"))
    elif mode == "stills":
        os.makedirs(os.path.join(HERE, "stills"), exist_ok=True)
        for t in [float(v) for v in sys.argv[2].split(",")]:
            open(os.path.join(HERE, "stills", f"t{t:07.2f}.png"), "wb").write(grab(t))
    else:
        a, e, out, fps = float(sys.argv[2]), float(sys.argv[3]), sys.argv[4], 30
        ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-i", "-",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "14", "-preset", "medium", "-r", str(fps), out], stdin=subprocess.PIPE)
        f0, f1 = round(a*fps), round(e*fps)
        for i in range(f0, f1+1): ff.stdin.write(grab(i / fps))
        ff.stdin.close(); ff.wait()
    b.close()
srv.shutdown()
