
import numpy as np, scipy.signal as ss, scipy.io.wavfile as wf, math
SR = 48000; DUR = 180.0; N = int(SR * DUR)   # set DUR to the video length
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
