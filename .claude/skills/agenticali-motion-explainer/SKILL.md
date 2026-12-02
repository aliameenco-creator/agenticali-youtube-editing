---
name: "agenticali-motion-explainer"
description: "Make a faceless, voice-synced motion explainer video (MP4 + synthesized SFX WAV) from an SRT transcript in the AgenticAli brand style. Use for YouTube hooks/intros/explainers from a voiceover script."
---

# AgenticAli motion explainer

Turn an SRT of Ali's voiceover into a 1920x1080, 30 fps MP4 where every meaningful word gets a visual on the frame it is spoken, plus original synthesized sound effects. The video starts at 0:00 so it drops under the voice with no offset. Nothing is drawn by hand: canvas animation in one HTML file, rendered frame-by-frame by headless Chromium into ffmpeg, sound synthesized in numpy.

The bar (Ali's words): always motion, conveys the meaning efficiently, must NOT look like generic AI slop; unique, powerful, touches the audience.

## Brand system

The source of truth is `_brand/BRAND.md` (guide) and `_brand/tokens.json` (values, read by the shorts engine). If they ever disagree with the summary below, they win. For vertical shorts use the `agenticali-shorts` skill instead of this one.

- Background: bright cream `#F5F1E8` (always light frame). Ink `#1A1A1A`. Surface `#252525`.
- Copper `#E38C35` = primary accent (highlights, tags, progress, selected). Lavender `#6E77CB` = secondary (italic accent words, AI replies, hover outlines). Warm grey `#8A8478` labels. Sand `#E6DECF` grid/borders.
- Dark charcoal only for contained panels (chat, code, AI context), never the whole frame (unless Ali asks).
- Fonts: Georgia (serif headlines; the key word of a line in italic lavender), Plus Jakarta Sans (UI, bold titles), Space Mono (small uppercase letter-spaced labels, code, values). If not installed and can't be downloaded: Lora, Poppins, DejaVu Sans Mono — and tell Ali, offer to swap if he attaches font files.
- Signature headline: serif sentence, meaning-word italic lavender ("great-looking website", "days.").

## Hard rules

- ALWAYS MOVING: camera drift (~1% scale, ~5px), drifting grid, carets, spinning icons. No static frame, including the end hold.
- SYNC TO THE WORD, not the subtitle line. Visual lands within 0.15 s of its word.
- LET WORDS STAY (Ali's rule). A word that has landed stays readable for a while: it must NOT exit the moment it is spoken or the moment the next line starts. Minimum hold after a headline's LAST word lands: 1.2 s (aim 1.5-2.5 s); a single key word/number: at least 1.0 s. Start the exit only after the hold. If the next beat starts sooner, keep the old text on screen and bring the new text in somewhere else (other line, other side), or carry the old line into the next scene; do not cut it off. A scene's last line holds until that scene's transition, which comes after the hold.
- Show, don't tell: "border radius" = a corner visibly rounding with px counting; "stretches into days" = the word stretching.
- One persistent hero object (a demo website, a price stack) that the script changes in place.
- Little text: short serif headline or small mono label per beat.
- NO header bar, NO timecode, NO chapter labels, NO ruler (Ali removed these).
- Clean editorial: whitespace, grid, thin borders, flat colour. No gradients, glows, glassmorphism, blobs, stock imagery.
- Logos: the real logo from `_logos/` (`color/`, `bright/` on dark, `dark/` on light; `manifest.json` lists aliases), drawn unaltered. Never redraw a brand logo. If it is missing, download the official file into `_logos/custom/` and say so.
- If the video shows a site/app Ali built, capture that real site (Playwright, 2x, full page + element rects) and animate it. Never a mock-up. Hooks are faceless.
- Transcript mishearings are fixed on screen ("cloud code" = Claude Code; "built on top" was "billed on top"). Confirm doubtful ones.
- Demo content is invented ("Field & Form" studio, "theirbusiness.com", "Client 01"). No real clients.

## Workspace paths

Fonts and engine files: `_tools/motion-engine/` (copy `fonts/`, `render.py`, `sfxlib.py`, `sheet.py`, `head.html` into `videos/<folder>/build/<part>/`). Word timings: `transcript/recording.words.json` from the `transcribe` skill (use them instead of spreading SRT words evenly). Music: reuse from `_music/` or generate an instrumental bed, mix it about 10 dB under the voice with side-chain ducking, and master to −14 LUFS. Reference build: `videos/2026-11-07 how to avoid vibe coding slop/build/hook/` (real-site capture, zoom+blur on giveaways, wipe to the redesign).

## Process

1. Read the SRT. Note TurboScribe's watermark text in cue 1 — ignore it.
2. Beat sheet: per cue, spread words evenly across start..end to get per-word times. Mark words needing visuals (numbers, names, actions, contrasts). DUR = last cue end + ~0.5 s.
3. Scene plan: 5-12 scenes; for each, hero visual, few on-screen words, what moves, transition in/out, which words trigger what. Make the hook (first ~5 s) the most creative moment.
4. Write `video.html` from the engine template below. Each scene is `function sN(t){ if(t<start||t>end) return; ... }`, every element computes progress `P(t,a,b)` from absolute time, entrances 0.35-0.5 s ease-out, exits 0.25-0.35 s. Set each exit time as `lastWordTime + hold` (hold >= 1.2 s), never as "next cue start".
5. Render 15-25 stills at key timestamps, tile into contact sheets, LOOK at them. Check mid-transition frames of anything that stacks/scrolls (chat bubbles overlapped once). Fix and re-check.
6. Render video. 7. Write `sfx.py` timeline mirroring the animation times. 8. Mux. 9. Send MP4 + effects-only WAV; one line per scene of what happens; list substitutions/assumptions.

## Animation vocabulary

| Move | Use for |
| --- | --- |
| Masked word rise (`R`, `RL` with per-word times) | every headline |
| Counter / slot-machine digit reels (tight clip mask ~0.86 of font size) | prices, sizes, counts |
| Stack/drop with landing shake | things added on top |
| Live edit on hero object + inspector outline with label | specific changes |
| Before -> after breakdown beside it (swatches, corner diagram with radius circle, "Aa" wipe) | design properties |
| Hard wipe with copper edge line | scene/state change |
| Typing with caret | prompts, code, URLs |
| Chat stack from bottom (shift older with eo, delay new bubble ~0.06 s) | back-and-forth |
| Stretch (scaleX) then masked swap | time/scale growing |
| Ping-pong documents between nodes + version counter | review cycles |
| Fill-up cells/bars with hatch | time or money consumed |
| Cursor + hover outlines + click ripple + packet along a curve into a panel that types structured data | pointing, sending context |

## Engine template (video.html)

```html
<!doctype html><html><head><meta charset="utf-8"><title>Explainer</title>
<style>html,body{margin:0;background:#000}canvas{display:block}</style></head>
<body><canvas id="c" width="1920" height="1080"></canvas><script>
const c=document.getElementById('c'),x=c.getContext('2d');
const W=1920,H=1080,DUR=55; // set DUR
const BG='#F5F1E8',INK='#1A1A1A',COP='#E38C35',LAV='#6E77CB',MUT='#8A8478',CREAM='#F5F1E8';
let tNow=0;
const cl=v=>Math.max(0,Math.min(1,v));const P=(t,a,b)=>cl((t-a)/(b-a));
const eo=p=>p>=1?1:1-Math.pow(2,-10*p);
const eio=p=>p<.5?4*p*p*p:1-Math.pow(-2*p+2,3)/2;
const eb=p=>{if(p<=0)return 0;if(p>=1)return 1;const c1=1.70158,c3=c1+1;return 1+c3*Math.pow(p-1,3)+c1*Math.pow(p-1,2);};
const lerp=(a,b,p)=>a+(b-a)*p;
function hx(s){const n=parseInt(s.slice(1),16);return[(n>>16)&255,(n>>8)&255,n&255];}
function mix(a,b,p){const A=hx(a),B=hx(b);return`rgb(${A.map((v,i)=>Math.round(v+(B[i]-v)*cl(p))).join(',')})`;}
const FAM={S:'Serif',J:'Sans',M:'Mono'};
function F(o){x.font=`${o.it?'italic ':''}${o.w||400} ${o.s||40}px ${FAM[o.f||'J']}`;x.letterSpacing=(o.ls||0)+'px';}
function T(s,X,Y,o={}){x.save();F(o);x.fillStyle=o.c||INK;x.globalAlpha*=(o.a??1);x.textAlign=o.al||'left';x.fillText(s,X,Y);x.restore();}
function TW(s,o={}){x.save();F(o);const w=x.measureText(s).width;x.restore();return w;}
function rr(X,Y,w,h,r){x.beginPath();x.roundRect(X,Y,w,h,Math.max(0,Math.min(r,w/2,h/2)));}
// masked rise: p = enter progress 0..1, q = exit progress 0..1
function R(s,X,Y,o,p,q=0){if(p<=0||q>=1)return;const S=o.s||40;const w=TW(s,o);let x0=X;if(o.al==='center')x0=X-w/2;if(o.al==='right')x0=X-w;
 x.save();x.beginPath();x.rect(x0-40,Y-S*1.08,w+80,S*1.42);x.clip();const dy=(1-eo(p))*S*1.25-eo(q)*S*1.3;T(s,X,Y+dy,o);x.restore();}
// rich line, one word per spoken time: RL([['Anyone can'],['great',{it:1,c:LAV}]],960,300,{f:'S',s:90},t,0,0,.5,q,'center',[0.24,0.48,1.02])
function RL(parts,X,Y,base,t,t0,st,dur,q,al,times){const ws=[];parts.forEach(([s,ov])=>s.split(' ').filter(Boolean).forEach(w=>ws.push([w,Object.assign({},base,ov||{})])));
 const sp=TW(' ',base);const tot=ws.reduce((a,[w,o])=>a+TW(w,o),0)+sp*(ws.length-1);let cx=al==='center'?X-tot/2:al==='right'?X-tot:X;
 ws.forEach(([w,o],i)=>{const a=times?times[i]:t0+i*st;const oo=Object.assign({},o);delete oo.al;R(w,cx,Y,oo,P(t,a,a+dur),q);cx+=TW(w,o)+sp;});}
function pill(s,X,Y,p,q=0,bg=COP,fg='#FFFFFF',al='left'){if(p<=0||q>=1)return;const o={f:'M',w:700,s:15,ls:3};const w=TW(s,o)+36;const x0=al==='right'?X-w:al==='center'?X-w/2:X;const e=eio(p);
 x.save();x.globalAlpha*=Math.min(1,p*2)*(1-eo(q));x.beginPath();x.rect(x0,Y-30,w*e,44);x.clip();x.fillStyle=bg;rr(x0,Y-30,w,44,10);x.fill();T(s,x0+18,Y-2,Object.assign({},o,{c:fg}));x.restore();}
// inspector highlight in a scaled local space (s = current scale)
function hl(r,label,p,col=COP,s=1,dash=true){if(p<=0)return;const [X,Y,w,h]=r;const e=eo(p);x.save();x.globalAlpha*=Math.min(1,p*2);
 x.strokeStyle=col;x.lineWidth=2.5/s;if(dash){x.setLineDash([8/s,6/s]);x.lineDashOffset=-tNow*30/s;}
 const pad=(8+(1-e)*14)/s;x.strokeRect(X-pad,Y-pad,w+pad*2,h+pad*2);x.setLineDash([]);
 if(label){const o={f:'M',s:14/s,w:700,c:'#FFFFFF'};const lw=TW(label,o)+20/s;x.fillStyle=col;rr(X-pad,Y-pad-32/s,lw,26/s,5/s);x.fill();T(label,X-pad+10/s,Y-pad-14/s,o);}
 x.restore();}
const IM={}; // [['logoKey','logos/file.png']].forEach(([k,s])=>{IM[k]=new Image();IM[k].src=s;});

function s1(t){ if(t>6)return; /* scene code */ }

function bg(t){x.fillStyle=BG;x.fillRect(-100,-100,W+200,H+200);x.save();x.strokeStyle='#E7DFCF';x.lineWidth=1;x.globalAlpha=.45;const o=(t*8)%60;
 for(let X=-60+o;X<W+60;X+=60){x.beginPath();x.moveTo(X,-100);x.lineTo(X,H+100);x.stroke();}
 for(let Y=-60+o;Y<H+60;Y+=60){x.beginPath();x.moveTo(-100,Y);x.lineTo(W+100,Y);x.stroke();}x.restore();}
function draw(t){tNow=t;x.setTransform(1,0,0,1,0,0);x.globalAlpha=1;
 const s=1+.01*Math.sin(t*.4)+.0003*t;x.translate(W/2+5*Math.sin(t*.3),H/2+4*Math.cos(t*.26));x.scale(s,s);x.translate(-W/2,-H/2);
 bg(t);s1(t);}
window.draw=draw;
const FONTS=[['Serif','fonts/Serif.ttf',{weight:'400 700'}],['Serif','fonts/Serif-Italic.ttf',{weight:'400 700',style:'italic'}],['Sans','fonts/Sans-Regular.ttf',{weight:'400'}],['Sans','fonts/Sans-Medium.ttf',{weight:'500'}],['Sans','fonts/Sans-Bold.ttf',{weight:'700'}],['Mono','fonts/Mono.ttf',{weight:'400'}],['Mono','fonts/Mono-Bold.ttf',{weight:'700'}]];
Promise.all(Object.values(IM).map(i=>i.decode()).concat(FONTS.map(([f,file,d])=>new FontFace(f,`url(${file})`,d).load().then(ff=>document.fonts.add(ff))))).then(()=>{window.ready=true;
 if(!navigator.webdriver){const t0=performance.now();(function loop(){draw(((performance.now()-t0)/1000)%DUR);requestAnimationFrame(loop);})();}});
</script></body></html>
```

Canvas tips: draw order = paint order (later scenes on top). For a hard wipe, clip a rect whose edge moves with eio(P(t,a,b)) and draw a 6px copper bar on the edge. For a hero object, write one `drawThing(state)` in local coords and place it with translate/scale per scene; drive its state (colours via `mix`, radius, scale, font wipe) from t.

## render.py

```python
# usage: python3 render.py video.html stills 1.5,3.0,8.2   |   python3 render.py video.html video out.mp4 55
import sys, base64, subprocess, http.server, threading, functools, os
from playwright.sync_api import sync_playwright
HERE = os.path.dirname(os.path.abspath(__file__)); page = sys.argv[1]; mode = sys.argv[2]
h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=HERE); h.log_message = lambda *a: None
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8770), h); threading.Thread(target=srv.serve_forever, daemon=True).start()
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1920, "height": 1080})
    pg.on("pageerror", lambda e: print("pageerror:", e))
    pg.goto(f"http://127.0.0.1:8770/{page}"); pg.wait_for_function("window.ready===true", timeout=20000)
    def grab(t):
        d = pg.evaluate(f"(()=>{{draw({t});return document.getElementById('c').toDataURL('image/png');}})()")
        return base64.b64decode(d.split(",", 1)[1])
    if mode == "stills":
        os.makedirs(os.path.join(HERE, "stills"), exist_ok=True)
        for t in [float(v) for v in sys.argv[3].split(",")]:
            open(os.path.join(HERE, "stills", f"t{t:05.2f}.png"), "wb").write(grab(t))
    else:
        out, dur, fps = sys.argv[3], float(sys.argv[4]), 30
        ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(fps), "-i", "-",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "15", "-preset", "slow", "-r", str(fps), "-movflags", "+faststart", out], stdin=subprocess.PIPE)
        for i in range(int(dur * fps)): ff.stdin.write(grab(i / fps))
        ff.stdin.close(); ff.wait()
    b.close()
srv.shutdown()
```

Contact sheet: tile stills with PIL (3 columns of 640x360) and view the image before rendering the full video.

## Sound: sfxlib.py (all synthesized, no samples)

```python
import numpy as np, scipy.signal as ss, scipy.io.wavfile as wf, math
SR = 48000; DUR = 55.0; N = int(SR * DUR)   # set DUR to the video length
L = np.zeros(N); R = np.zeros(N); SEND = np.zeros(N)
rng = np.random.default_rng(7)
def tt(d): return np.arange(int(d * SR)) / SR
def noise(d): return rng.standard_normal(int(d * SR))
def bp(x, lo, hi, o=2): return ss.sosfilt(ss.butter(o, [lo, min(hi, SR/2*.95)], 'band', fs=SR, output='sos'), x)
def lp(x, f, o=2): return ss.sosfilt(ss.butter(o, f, 'low', fs=SR, output='sos'), x)
def hp(x, f, o=2): return ss.sosfilt(ss.butter(o, f, 'high', fs=SR, output='sos'), x)
def add(sig, t, g=1.0, pan=0.0, rev=0.15):
    i = int(t * SR)
    if i >= N or i + len(sig) <= 0: return
    s = sig * g; e = min(N, i + len(s)); a = (pan + 1) * math.pi / 4
    L[i:e] += s[:e-i] * math.cos(a) * 1.414; R[i:e] += s[:e-i] * math.sin(a) * 1.414; SEND[i:e] += s[:e-i] * rev
def sweep_bp(x, f0, f1, curve=1.0, width=0.5):
    n = len(x); out = np.zeros(n); C = 256; zi = None
    for s in range(0, n, C):
        p = (s / max(1, n - 1)) ** curve; fc = f0 * (f1 / f0) ** p
        sos = ss.butter(2, [fc * (1 - width * .6), min(fc * (1 + width), SR/2*.95)], 'band', fs=SR, output='sos')
        if zi is None: zi = np.zeros((sos.shape[0], 2))
        y, zi = ss.sosfilt(sos, x[s:s+C], zi=zi); out[s:s+C] = y
    return out
def norm(x): m = np.max(np.abs(x)); return x / m if m > 0 else x
def tick(f=2400, d=.04):
    t = tt(d); return norm(np.sin(2*np.pi*f*t) * np.exp(-t/.007) + hp(noise(d), 3000) * np.exp(-t/.0025) * .5)
def blip(f=900, d=.12, dec=.035):
    t = tt(d); return norm((np.sin(2*np.pi*f*t) + .25*np.sin(2*np.pi*2*f*t)) * np.minimum(1, t/.002) * np.exp(-t/dec))
def thud(f0=55, d=.5, punch=3.0, body=.12, click=.35):
    t = tt(d); f = f0 * (1 + (punch - 1) * np.exp(-t/.025))
    s = np.sin(2*np.pi*np.cumsum(f)/SR) * np.exp(-t/body) + lp(noise(d), 2500) * np.exp(-t/.008) * click
    return norm(np.tanh(s * 1.6))
def whoosh(d=.5, f0=400, f1=3000, curve=1.0, peak=.6):
    t = tt(d); p = t / d; e = np.where(p < peak, (p/peak)**1.6, ((1-p)/(1-peak))**1.3)
    return norm(sweep_bp(noise(d), f0, f1, curve) * e)
def impact(f0=45, d=1.2, bright=.4):
    t = tt(d); s = thud(f0, d, punch=4, body=.28, click=.5) + lp(noise(d), 4000) * np.exp(-t/.09) * bright + np.sin(2*np.pi*f0*.5*t) * np.exp(-t/.4) * .4
    return norm(np.tanh(s * 1.3))
def chime(f=1320, d=1.4):
    t = tt(d); s = 0
    for k, a, dec in [(1, 1, d/3.2), (2.76, .35, d/7), (5.4, .15, d/12), (2.0, .2, d/5)]: s = s + a * np.sin(2*np.pi*f*k*t) * np.exp(-t/dec)
    return norm(s * np.minimum(1, t/.003))
def key():
    d = .045; t = tt(d); return norm(bp(noise(d), 1800, 7000) * np.exp(-t/.004) + np.sin(2*np.pi*(160 + rng.uniform(-20, 20))*t) * np.exp(-t/.01) * .5)
def knock(f0=120):
    d = .22; t = tt(d); return norm(thud(f0, d, punch=2.2, body=.04, click=.2) + bp(noise(d), 500, 1800) * np.exp(-t/.007) * .6)
def stamp():
    d = .35; t = tt(d); return norm(thud(85, d, punch=2.6, body=.06, click=.6) + bp(noise(d), 900, 4000) * np.exp(-t/.02) * .5)
def slash(d=.32):
    t = tt(d); p = t/d; return norm(np.tanh(norm(sweep_bp(noise(d), 7000, 700, curve=.7, width=.8) * np.minimum(1, p/.08) * (1-p)**1.2) * 2.5))
def riser(d=.9):
    t = tt(d); p = t/d; s = sweep_bp(noise(d), 250, 7000, curve=1.8) * p**2.2 + np.sin(2*np.pi*np.cumsum(90 + 420*p**2)/SR) * p**2 * .35
    return norm(s)
def pop(f=700):
    d = .08; t = tt(d); f_ = f * (1 + .6*np.exp(-t/.01)); return norm(np.sin(2*np.pi*np.cumsum(f_)/SR) * np.exp(-t/.018))
def denied():
    d = .38; t = tt(d); sq = lp(np.sign(np.sin(2*np.pi*196*t)), 1400)
    gate = lp(((t < .13) | ((t > .19) & (t < .33))).astype(float), 200); return norm(sq * gate)
def zip_(d=.7):
    t = tt(d); p = t/d; f = 260 + 1300*p**1.4
    return norm((np.sin(2*np.pi*np.cumsum(f)/SR) * .4 + sweep_bp(noise(d), 600, 5000, 1.2) * .8) * np.minimum(1, p/.05) * (1 - p*.6))
def hum_rise(d, f0, f1):
    t = tt(d); p = t/d; f = f0 + (f1-f0)*p
    s = (np.sin(2*np.pi*np.cumsum(f)/SR) + .3*np.sin(2*np.pi*np.cumsum(f*2.01)/SR)) * (.7 + .3*np.sin(2*np.pi*6*t))
    return norm(s * np.minimum(1, p/.1) * np.minimum(1, (1-p)/.15))
def master(path, fade=.8):
    irt = tt(1.4); ir = lp(rng.standard_normal(len(irt)), 5000) * np.exp(-irt/.32); ir /= np.sqrt(np.sum(ir**2))
    wet = ss.fftconvolve(SEND, ir)[:N] * .55
    mix = hp(np.stack([L + wet, R + wet], 1).T, 28).T
    mix = np.tanh(mix / np.max(np.abs(mix)) * 1.25) / np.tanh(1.25) * 10 ** (-3 / 20)
    f = np.ones(N); fl = int(fade*SR); f[-fl:] = np.linspace(1, 0, fl)**2
    wf.write(path, SR, (mix * f[:, None] * 32767).astype(np.int16))
```

Then `sfx.py`: `from sfxlib import *`, one `add(sound(...), time, gain, pan=, rev=)` per animation event using the SAME times as the HTML, then `master('sfx_stem.wav')`.

Sound mapping: tick = counters/digits/highlights/list items (space >=24 ms) · thud (gain .13-.22) = headline word landing · impact = big reveal · whoosh low->high = enter, high->low = exit · chime = success/ready/logo/received · pop = tiles/bubbles/nodes · key = typed chars (>=30 ms apart) · knock/stamp = click, tag, reel lock · slash = strike-through/font swap · zip = line drawn/packet sent · hum_rise = growing/generating · denied = wrong/blocked · riser = lead-in to the biggest hit. Raise pitch with each repeat (stacking, filling). Pan to match screen position. Reverb on chimes/hits only. Master peaks -3 dBFS so it sits under the voice. Busy moments: fewer, quieter sounds.

## Mux

```bash
python3 render.py video.html video video_silent.mp4 55
python3 sfx.py
ffmpeg -y -i video_silent.mp4 -i sfx_stem.wav -map 0:v -map 1:a -c:v copy -c:a aac -b:a 256k -shortest -movflags +faststart final_1080p.mp4
```

## Checklist before delivering

- Duration = last cue + ~0.5 s; starts 0:00; 1920x1080 30 fps.
- Visuals within 0.15 s of their words; no static frames; mid-transition stills checked for overlaps/clipping.
- Hold check: for every headline/label, exit start minus its last word time >= 1.2 s (key words >= 1.0 s). Render a still ~1 s after each line's last word: the line must still be fully on screen.
- Names spelled right; only brand colours/fonts; no header/timecode/gradients/glows; logos are Ali's files unaltered.
- Sound: synthesized only, peak -3 dBFS.
- Deliver MP4 + effects-only WAV with a short scene-by-scene summary and any substitutions (fonts, missing logos, interpretations of the transcript). You can't hear the mix: say so and invite timestamp feedback.