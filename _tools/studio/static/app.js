"use strict";

// ---- state ----------------------------------------------------------------
// state.segments is the SOURCE timeline: contiguous [{start,end,kept}] over the
// whole recording. The visible timeline is: optional hook clip first, then the
// EDITED sequence (only kept clips, end to end, gaps removed). "Timeline time"
// T is seconds along that visible timeline; "edited time" excludes the hook.
const state = {
  duration: 0, fps: 30, segments: [],
  gainDb: 0, normalize: false, skip: true,
  pps: 0,           // timeline scale in px per second; fixed while editing (CapCut)
  peaks: [], film: null,
  padSec: 0.1,       // breathing room kept next to speech when pauses are removed
  autoRaw: null,     // last pause analysis before padding, so padding can be re-applied
  autoHist: -1,      // history entry that holds the untouched pause analysis
  playRate: 1,
  hook: null,        // {path,label,duration,url,peaks,film}: plays before the edit
  extras: [],        // finished clips appended after the edit, in export order
  markers: [],       // timeline seconds
  overlays: [],      // motion graphics over the edit: {id,path,label,url,src,dur,in,vol}; src = source anchor
  selOverlay: null,  // id of the selected overlay
  range: null,       // {a,b} timeline seconds (I / O)
  selected: new Set(),   // "hook" or segment indexes
  tool: "select", snap: true, skim: false,
  waveH: 20,
  exportSpeed: null,
};

let history = [], histIndex = -1;
const $ = (id) => document.getElementById(id);
const hookVideo = $("hook-video");
// Two decks play the main video. While one plays the current clip, the other
// waits on the next clip's first frame and takes over at the cut, so the edit
// plays live with no preview render (how CapCut plays a timeline).
const decks = [$("video"), $("video-b")];
let deckIndex = 0;
const cur = () => decks[deckIndex];
const spare = () => decks[1 - deckIndex];
const timelineEl = $("timeline"), contentEl = $("content"), tracksEl = $("tracks");
const rulerEl = $("ruler"), clipsCanvas = $("clips-canvas"), playheadEl = $("playhead");
const HEAD_H = 18, FILM_H = 44, RULER_H = 28, LEFT = 8, RIGHT_PAD = 80;

let audioCtx = null, gainNode = null, waveScale = 1, availableClips = [], clipsKey = "";
const sprites = new Map();
const playback = { sourceUrl: "", mode: "source", ranges: [], ready: null, pending: null, timer: null,
  intent: 0, switching: false, zone: "main", playing: false, starting: false, reverse: 0,
  skimHold: null, waiting: false, prepared: null, swapping: null, mediaUrl: "", switchPos: null };

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

// ---- boot -----------------------------------------------------------------
// One writer: this tab id is registered on load; an older tab still open becomes read-only.
const TAB = (crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2));
let readOnly = false;
function becomeReadOnly() {
  if (readOnly) return;
  readOnly = true; clearTimeout(saveTimer);
  $("save-status").textContent = "Read-only: this video is open in a newer tab. Close this tab (or press F5 to edit here).";
}

async function boot() {
  const p = await (await fetch(`/project?tab=${encodeURIComponent(TAB)}`)).json();
  state.duration = p.duration;
  state.fps = p.fps;
  state.autoRaw = p.segments;
  state.segments = withPadding(p.segments, state.padSec);
  const saved = p.saved;
  if (saved?.segments?.length) restoreSaved(saved);
  state.exportSpeed = p.export_speed;
  state.exportFolder = p.export_folder || "";
  state.rendersFolder = p.renders_folder;
  $("project-name").textContent = p.name;
  for (const d of decks) d.src = p.video_url;
  playback.mediaUrl = p.video_url;
  decks[1].muted = true;
  $("media-name").textContent = p.name;
  $("media-duration").textContent = fmt(p.duration);
  $("detail-duration").textContent = tc(p.duration);
  $("detail-fps").textContent = `${p.fps.toFixed(2)} fps`;
  $("audio-name").textContent = p.sync?.audio || "Main audio · embedded track";
  $("render-name").value = p.name.replace(/\.(mp4|mov|mkv|avi|webm|m4v)$/i, "").replace(/-synced$/, "") + " - edit";
  $("sync-info").textContent = p.sync
    ? `Main audio: ${p.sync.audio} · ${p.sync.method} · offset ${p.sync.offset_seconds.toFixed(3)}s · camera audio removed`
    : "Audio: loaded video track. Run Edit video.bat with the screen recording and voice file in raw/ to synchronize them.";
  decks[0].addEventListener("loadedmetadata", () => {
    if (playback.booted) return;
    playback.booted = true;
    if (!state.duration) state.duration = decks[0].duration;
    const kl = keptList();
    if (kl.length && !playback.userMoved) decks[0].currentTime = kl[0].start; // start on the first words
    layout(); redraw();
  }, { once: true });
  resetHistory();
  state.autoHist = saved && !saved.untouched ? -1 : histIndex;
  // Saving starts only once the saved edit (including its hook) is fully back.
  // A first save of the fresh pause analysis, so Claude (claude_api.py) reads the edit you see.
  (saved?.hook ? restoreHook(saved.hook) : Promise.resolve()).finally(() => { saveReady = true; if (!saved) saveNow(); });
  if (p.silence_threshold_db != null && !saved) $("analysis-status").textContent =
    `Removed only true silence (quieter than ${p.silence_threshold_db} dB for ${$("pause-length").value}s or more). Every cut stays editable.`;
  if (saved) showSaved(saved.savedAt, "Restored your last edit");
  wire();
  wireTimelineSize();
  layout(); redraw();
  buildShortcutList();
  watchTasks();
  loadClips();
  loadWaveform();
  loadFilmstrip();
  loadProxy();
  const exportState = await (await fetch("/render-status")).json();
  if (exportState.active) { $("render").disabled = true; openExport(); pollRender(); }
  requestAnimationFrame(tick);
  watchInstance();
  watchClaudeOps();
}

// A newer launch replaces this Studio (new video). Follow it instead of
// showing a stale project; say so if the Studio was closed.
function watchInstance() {
  let id = null, misses = 0;
  setInterval(async () => {
    try {
      const d = await (await fetch("/instance", { cache: "no-store" })).json();
      misses = 0;
      if (id && d.id !== id) location.reload();
      id = d.id;
    } catch {
      if (++misses === 2) {
        pause();
        $("preview-status").textContent = "This Studio session has ended. Run edit.bat again or close this window.";
      }
    }
  }, 3000);
}

// ---- media-derived data ---------------------------------------------------
async function loadWaveform() {
  try {
    const d = await (await fetch("/waveform")).json();
    state.peaks = d.peaks || [];
    if (d.duration && !state.duration) state.duration = d.duration;
  } catch { state.peaks = []; }
  drawClips();
}

async function loadFilmstrip() {
  try {
    const res = await fetch("/filmstrip");
    if (!res.ok) return;
    state.film = await res.json();
    const img = await loadSprite(state.film.url);
    drawClips();
    // Media card cover: a frame a little way in, like CapCut's import thumbnail.
    const f = state.film, idx = Math.min(f.count - 1, Math.floor(f.count * 0.1));
    const c = document.createElement("canvas");
    c.width = f.w; c.height = f.h;
    c.getContext("2d").drawImage(img, (idx % f.cols) * f.w, Math.floor(idx / f.cols) * f.h, f.w, f.h, 0, 0, f.w, f.h);
    $("media-thumb").style.backgroundImage = `url("${c.toDataURL("image/jpeg", .8)}")`;
  } catch { /* thumbnails are optional */ }
}

function loadSprite(url) {
  if (sprites.has(url)) return sprites.get(url).promise;
  const img = new Image();
  const entry = { img, ready: false };
  entry.promise = new Promise((resolve, reject) => {
    img.onload = () => { entry.ready = true; resolve(img); };
    img.onerror = reject;
  });
  sprites.set(url, entry);
  img.src = url;
  return entry.promise;
}

function peakReference(peaks) {
  if (peaks._ref) return peaks._ref;
  const sorted = peaks.filter(p => p > .005).sort((a, b) => a - b);
  peaks._ref = sorted.length ? Math.max(.05, sorted[Math.floor(sorted.length * .95)]) : 1;
  return peaks._ref;
}

// ---- source <-> edited <-> timeline mapping -------------------------------
let keptCache = null;
function bump() { keptCache = null; }
// Clips are exactly the kept segments: what you see is what plays and exports.
function keptList() {
  if (keptCache) return keptCache;
  const out = [];
  let acc = 0;
  state.segments.forEach((s, idx) => {
    if (!s.kept || s.end - s.start <= 1e-6) return;
    const dur = s.end - s.start;
    out.push({ idx, start: s.start, end: s.end, edStart: acc, edEnd: acc + dur });
    acc += dur;
  });
  keptCache = out;
  return out;
}
function keptTotal() { const kl = keptList(); return kl.length ? kl[kl.length - 1].edEnd : 0; }

// Removed pauses shrink by `pad` next to speech, so cuts never clip a word.
// The padding goes into the segments themselves (not just the display), so
// every clip edge on the timeline is a real cut point. Pauses shorter than
// two paddings become a seam: the two clips meet in the middle of the pause.
function withPadding(segments, pad) {
  const dur = state.duration;
  const kept = segments.filter((s) => s.kept && s.end - s.start > 1e-6);
  const spans = kept.map((s, i) => {
    const prev = kept[i - 1], next = kept[i + 1];
    return [Math.max(0, s.start - pad, prev ? (prev.end + s.start) / 2 : 0),
            Math.min(dur, s.end + pad, next ? (s.end + next.start) / 2 : dur)];
  });
  const out = [];
  let cursor = 0;
  for (const [a, b] of spans) {
    if (b - a <= 1e-6) continue;
    if (a > cursor + 1e-6) out.push({ start: cursor, end: a, kept: false });
    out.push({ start: Math.max(a, cursor), end: b, kept: true });
    cursor = b;
  }
  if (cursor < dur - 1e-6) out.push({ start: cursor, end: dur, kept: false });
  return out.length ? out : [{ start: 0, end: dur, kept: true }];
}

// Kept ranges merged. This is what gets previewed and exported; its total
// length equals keptTotal().
function effectiveKept() {
  const out = [];
  for (const it of keptList()) {
    if (out.length && it.start <= out[out.length - 1][1] + 1e-6) out[out.length - 1][1] = Math.max(out[out.length - 1][1], it.end);
    else out.push([it.start, it.end]);
  }
  return out;
}

function sourceToEdited(src) {
  const kl = keptList();
  for (const it of kl) {
    if (src < it.start) return it.edStart;          // src sits in a removed gap
    if (src <= it.end) return it.edStart + (src - it.start);
  }
  return kl.length ? kl[kl.length - 1].edEnd : 0;
}
function editedToSource(ed) {
  const kl = keptList();
  for (const it of kl) {
    if (ed < it.edEnd - 1e-9) return it.start + Math.max(0, ed - it.edStart);
  }
  return kl.length ? kl[kl.length - 1].end : 0;
}

const hookLen = () => state.hook ? state.hook.duration : 0;
const total = () => hookLen() + keptTotal();
function items() {
  const H = hookLen(), out = [];
  if (state.hook) out.push({ kind: "hook", key: "hook", t0: 0, t1: H, start: 0, end: H });
  for (const it of keptList()) {
    const gap = dragGap && it.edStart >= dragGap.from - 1e-9 ? dragGap.seconds : 0;
    out.push({ ...it, kind: "clip", key: it.idx, t0: H + it.edStart + gap, t1: H + it.edEnd + gap });
  }
  return out;
}
// The scale (px per second) only changes when you zoom. Cutting, trimming or
// adding a hook never rescales the timeline: clips after an edit slide to
// close the gap and everything else stays where it was (CapCut behaviour).
const fitPps = () => Math.max(1e-6, (timelineEl.clientWidth - LEFT - RIGHT_PAD) / (total() || 1));
const minPps = () => Math.min(fitPps(), 4);                 // zoomed out: whole edit and then some
const maxPps = () => (state.fps || 30) * 14;                // zoomed in: ~14 px per frame
const pps = () => state.pps || fitPps();
const contentWidth = () => Math.max(timelineEl.clientWidth, LEFT + total() * pps() + Math.max(RIGHT_PAD, timelineEl.clientWidth * 0.4));
const xOf = (T) => LEFT + T * pps();
const tOfX = (x) => clamp((x - LEFT) / pps(), 0, total());
const tAtClient = (clientX) => tOfX(clientX - contentEl.getBoundingClientRect().left);

// Timeline cut points for Up / Down and snapping.
function cutPoints() {
  const pts = [0];
  for (const it of items()) pts.push(it.t1);
  return pts;
}

// ---- history (Ctrl+Z covers cuts, hook, appended clips and markers) -------
function snapshot() {
  return { segments: state.segments.map((s) => ({ ...s })), hook: state.hook && { ...state.hook },
           extras: state.extras.slice(), markers: state.markers.slice(),
           overlays: state.overlays.map((o) => ({ ...o })) };
}
function resetHistory() { history = [snapshot()]; histIndex = 0; refreshHistory(); }
function pushHistory() {
  invalidatePreview();
  scheduleSave();
  history = history.slice(0, histIndex + 1);
  history.push(snapshot());
  if (history.length > 300) history.shift();
  histIndex = history.length - 1;
  refreshHistory();
}
function applyState(snap) {
  scheduleSave();
  state.segments = snap.segments.map((s) => ({ ...s }));
  // keep the loaded waveform/thumbnails when the same hook comes back
  const live = state.hook;
  state.hook = snap.hook && { ...snap.hook, ...(live && live.path === snap.hook.path ? { peaks: live.peaks, film: live.film } : {}) };
  state.extras = snap.extras.slice();
  state.markers = snap.markers.slice();
  state.overlays = (snap.overlays || []).map((o) => ({ ...o }));
  if (!state.overlays.some((o) => o.id === state.selOverlay)) state.selOverlay = null;
  state.selected.clear();
  bump();
  syncHookMedia();
  invalidatePreview();
  redraw();
  refreshHistory();
}
function undo() { if (histIndex > 0) { histIndex--; applyState(history[histIndex]); } }
function redo() { if (histIndex < history.length - 1) { histIndex++; applyState(history[histIndex]); } }
function refreshHistory() {
  $("undo").disabled = histIndex <= 0;
  $("redo").disabled = histIndex >= history.length - 1;
}
function commit() { state.selected.clear(); state.range = null; redraw(); pushHistory(); return true; }

// ---- layout + drawing -----------------------------------------------------
function clipHeight() { return HEAD_H + FILM_H + state.waveH; }
function trackTop() {
  // CapCut keeps the main track low, leaving open space above it.
  const h = timelineEl.clientHeight;
  return Math.round(clamp((h - clipHeight()) * 0.58, RULER_H + 10, Math.max(RULER_H + 10, h - clipHeight() - 8)));
}
// Zoom relative to "fit the whole timeline" (1 = fit), for the slider and tests.
function zoomRatio() { return pps() / fitPps(); }
function layout() {
  if (!state.pps && timelineEl.clientWidth > LEFT + RIGHT_PAD && total()) state.pps = fitPps();
  contentEl.style.width = contentWidth() + "px";
  const top = trackTop();
  document.documentElement.style.setProperty("--wave-h", state.waveH + "px");
  contentEl.style.setProperty("--track-top", top + "px");
  const header = $("track-header");
  header.style.top = top + "px";
  header.style.height = clipHeight() + "px";
  contentEl.style.setProperty("--ov-top", (top - OV_H - 10) + "px");
  const oh = $("overlay-header");
  oh.style.top = (top - OV_H - 10) + "px";
  oh.style.height = OV_H + "px";
  const lo = Math.log(minPps()), hi = Math.log(maxPps());
  $("zoom-slider").value = hi > lo ? (Math.log(pps()) - lo) / (hi - lo) * 100 : 0;
}

// Cheap repaint for drags: timeline only, no side panels.
function drawTimelineOnly() { bump(); layout(); drawTracks(); drawRuler(); drawClips(); drawRange(); }
function redraw() {
  bump();
  layout();
  syncInspector();
  if (state.range && state.range.b > total()) state.range.b = total();
  drawTracks(); drawRuler(); drawClips(); drawRange();
  updateStats(); syncLibrary(); updateExportInfo();
}

function viewportCanvas(canvas, height) {
  const dpr = window.devicePixelRatio || 1;
  const viewW = timelineEl.clientWidth;
  canvas.style.left = timelineEl.scrollLeft + "px";
  canvas.style.width = viewW + "px";
  canvas.style.height = height + "px";
  const W = Math.max(1, Math.round(viewW * dpr)), H = Math.max(1, Math.round(height * dpr));
  if (canvas.width !== W) canvas.width = W;
  if (canvas.height !== H) canvas.height = H;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, viewW, height);
  return { ctx, viewW, scroll: timelineEl.scrollLeft };
}

function drawRuler() {
  const { ctx, viewW, scroll } = viewportCanvas(rulerEl, RULER_H);
  ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--tl-bg").trim();
  ctx.fillRect(0, 0, viewW, RULER_H);
  const p = pps(), fps = state.fps || 30, end = total();
  if (!end) return;
  const steps = [1, 2, 5, 10, 15].map(f => f / fps).concat([1, 2, 3, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]);
  const major = steps.find(s => s * p >= 76) || 3600;
  let minor = major / 5;
  if (minor < 1 / fps - 1e-9) minor = 1 / fps;
  if (minor * p < 5) minor = major / 2;
  const t0 = Math.max(0, (scroll - LEFT) / p), t1 = Math.min(end, (scroll + viewW - LEFT) / p);
  ctx.strokeStyle = "#4a4a4e";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let k = Math.floor(t0 / minor); k * minor <= t1 + 1e-9; k++) {
    const x = Math.round(LEFT + k * minor * p - scroll) + .5;
    ctx.moveTo(x, RULER_H - 4); ctx.lineTo(x, RULER_H);
  }
  ctx.stroke();
  ctx.fillStyle = "#86868a";
  ctx.font = "10px Segoe UI, sans-serif";
  ctx.strokeStyle = "#5a5a5e";
  ctx.beginPath();
  for (let k = Math.floor(t0 / major); k * major <= t1 + 1e-9; k++) {
    const t = k * major;
    const x = Math.round(LEFT + t * p - scroll) + .5;
    ctx.moveTo(x, 6); ctx.lineTo(x, RULER_H);
    const frames = Math.round(t * fps) % Math.round(fps);
    const label = major < 1 && frames ? `${frames}f` : rulerLabel(t);
    ctx.fillText(label, x + 4, 15);
  }
  ctx.stroke();
  if (state.range) {
    const a = LEFT + state.range.a * p - scroll, b = LEFT + state.range.b * p - scroll;
    ctx.fillStyle = "rgba(34,211,224,.28)";
    ctx.fillRect(a, 0, Math.max(1, b - a), RULER_H);
  }
  ctx.fillStyle = "#22d3e0";
  for (const m of state.markers) {
    const x = LEFT + m * p - scroll;
    if (x < -8 || x > viewW + 8) continue;
    ctx.beginPath();
    ctx.moveTo(x - 4, 2); ctx.lineTo(x + 4, 2); ctx.lineTo(x + 4, 9); ctx.lineTo(x, 13); ctx.lineTo(x - 4, 9);
    ctx.closePath(); ctx.fill();
  }
  ctx.fillStyle = "#2a2a2c";
  ctx.fillRect(0, RULER_H - 1, viewW, 1);
}
function rulerLabel(t) {
  const s = Math.round(t), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, sec = s % 60;
  return (h ? `${h}:${String(m).padStart(2, "0")}` : String(m).padStart(2, "0")) + ":" + String(sec).padStart(2, "0");
}

function drawTracks() {
  tracksEl.innerHTML = "";
  const last = state.segments.length - 1;
  let n = 0;
  for (const it of items()) {
    const el = document.createElement("div");
    el.className = "seg" + (it.kind === "hook" ? " hook" : "") + (state.selected.has(it.key) ? " selected" : "");
    const x0 = xOf(it.t0), x1 = xOf(it.t1);
    el.style.left = x0 + "px";
    el.style.width = Math.max(2, x1 - x0 - 2) + "px";
    el.dataset.key = it.key;
    const label = document.createElement("div");
    label.className = "seg-label";
    const name = it.kind === "hook" ? `Hook · ${state.hook.label.split("/").pop()}` : `Clip ${++n}`;
    label.innerHTML = `<span class="chip">${it.kind === "hook" ? "⚡" : "▣"}</span><span></span><span class="tc"></span>`;
    label.children[1].textContent = name;
    label.lastChild.textContent = tc(it.t1 - it.t0);
    el.appendChild(label);
    if (it.kind === "clip") {
      if (it.idx > 0) el.insertAdjacentHTML("beforeend", '<div class="edge left"></div>');
      if (it.idx < last) el.insertAdjacentHTML("beforeend", '<div class="edge right"></div>');
    }
    tracksEl.appendChild(el);
  }
  drawOverlays();
}
function refreshSelection() {
  for (const el of tracksEl.children) {
    const key = el.dataset.key === "hook" ? "hook" : Number(el.dataset.key);
    el.classList.toggle("selected", state.selected.has(key));
  }
  syncInspector();
}

// ---- clip panel (CapCut: select a clip and its properties appear on the right)
const dbToGain = (db) => (db <= -60 ? 0 : Math.pow(10, (db || 0) / 20));
function selectedClips() {
  return [...state.selected].filter((k) => k !== "hook" && state.segments[k]?.kept).map((k) => state.segments[k]);
}
function syncInspector() {
  const keys = [...state.selected].filter((k) => k === "hook" ? !!state.hook : state.segments[k]?.kept);
  const show = keys.length > 0;
  $("clip-panel").hidden = $("clip-heading").hidden = !show;
  $("project-panel").hidden = $("project-heading").hidden = show;
  if (!show) return;
  const clips = selectedClips(), onlyHook = !clips.length;
  const first = onlyHook ? { vol: state.hook.vol || 0, fin: 0, fout: 0 } : clips[0];
  $("clip-count").textContent = onlyHook ? "Hook" : clips.length > 1 ? `${clips.length} clips` : "1 clip";
  setClipControls(first.vol || 0, first.fin || 0, first.fout || 0);
  $("clip-fin-row").hidden = $("clip-fout-row").hidden = onlyHook;
  const it = onlyHook ? null : keptList().find((k) => k.idx === state.segments.indexOf(clips[0]));
  $("clip-at").textContent = it ? tc(hookLen() + it.edStart) : "00:00:00:00";
  $("clip-dur").textContent = it ? tc(it.end - it.start) : tc(hookLen());
  $("clip-in").textContent = it ? tc(it.start) : "-";
  $("clip-out").textContent = it ? tc(it.end) : "-";
}
function setClipControls(vol, fin, fout) {
  $("clip-vol").value = vol; $("clip-vol-val").textContent = vol <= -60 ? "Muted" : `${vol > 0 ? "+" : ""}${Number(vol).toFixed(1)} dB`;
  $("clip-fin").value = fin; $("clip-fin-val").textContent = `${Number(fin).toFixed(2)} s`;
  $("clip-fout").value = fout; $("clip-fout-val").textContent = `${Number(fout).toFixed(2)} s`;
}
// Live while dragging; one undo step when the slider is released.
function applyClipAudio(field, value, commitStep) {
  for (const k of state.selected) {
    if (k === "hook") { if (state.hook && field === "vol") state.hook.vol = value; continue; }
    const seg = state.segments[k];
    if (!seg?.kept) continue;
    if (field === "vol") seg.vol = value;
    else seg[field] = Math.min(value, (seg.end - seg.start) / 2);
  }
  const f = selectedClips()[0];
  setClipControls(field === "vol" ? value : (f?.vol || 0), f?.fin || 0, f?.fout || 0);
  drawClips();
  updateLiveGain(true);
  if (commitStep) { history = history.slice(0, histIndex + 1); history.push(snapshot()); histIndex = history.length - 1; refreshHistory(); scheduleSave(); }
}

// Filmstrip + waveform for the visible part of every clip, CapCut style: the
// picture tiles under the clip's name bar and a thin waveform strip along the
// bottom with bars growing up from the clip's bottom edge. One canvas covers
// only the viewport, so it stays crisp at any zoom.
function drawClips() {
  const height = clipHeight();
  const { ctx, viewW, scroll } = viewportCanvas(clipsCanvas, height);
  const p = pps();
  const css = getComputedStyle(document.documentElement);
  const v = (name) => css.getPropertyValue(name).trim();
  const colors = {
    clip: { film: v("--clip-film"), wave: v("--clip-wave"), bar: v("--clip-bar") },
    hook: { film: v("--clip-film"), wave: v("--hook-wave"), bar: v("--hook-bar") },
  };
  const waveTop = HEAD_H + FILM_H, wH = state.waveH;
  for (const it of items()) {
    const x0 = xOf(it.t0) - scroll, x1 = xOf(it.t1) - scroll - 2;
    if (x1 < 0 || x0 > viewW || x1 - x0 < .5) continue;
    const c = colors[it.kind];
    const film = it.kind === "hook" ? state.hook.film : state.film;
    const peaks = it.kind === "hook" ? state.hook.peaks : state.peaks;
    const dur = it.kind === "hook" ? state.hook.duration : state.duration;
    // waveform follows the clip's volume and fades, like CapCut
    const seg = it.kind === "clip" ? state.segments[it.idx] : null;
    const level = dbToGain(seg ? seg.vol : state.hook.vol);
    const gainAt = (src) => {
      let g = level;
      if (seg?.fin) g *= clamp((src - it.start) / seg.fin, 0, 1);
      if (seg?.fout) g *= clamp((it.end - src) / seg.fout, 0, 1);
      return g;
    };
    ctx.save();
    ctx.beginPath(); ctx.rect(x0, 0, x1 - x0, height); ctx.clip();
    ctx.fillStyle = c.film; ctx.fillRect(x0, HEAD_H, x1 - x0, FILM_H);
    const sprite = film && sprites.get(film.url);
    if (sprite?.ready) {
      const tw = FILM_H * film.w / film.h;
      const first = Math.max(0, Math.floor(-x0 / tw));
      for (let i = first; x0 + i * tw < Math.min(x1, viewW); i++) {
        const x = x0 + i * tw;
        const src = it.start + (i * tw) / p;
        const idx = clamp(Math.round(src / film.interval), 0, film.count - 1);
        ctx.drawImage(sprite.img, (idx % film.cols) * film.w, Math.floor(idx / film.cols) * film.h, film.w, film.h, x, HEAD_H, tw, FILM_H);
      }
    } else if (film) loadSprite(film.url).then(drawClips).catch(() => {});
    ctx.fillStyle = c.wave; ctx.fillRect(x0, waveTop, x1 - x0, wH);
    if (peaks?.length && dur) {
      const ref = peakReference(peaks), P = peaks.length;
      ctx.fillStyle = c.bar;
      const from = Math.max(Math.floor(x0), 0), to = Math.min(x1, viewW);
      for (let x = from; x < to; x += 2) {
        const s0 = it.start + (x - x0) / p, s1 = s0 + 2 / p;
        let i0 = clamp(Math.floor(s0 / dur * P), 0, P - 1);
        const i1 = clamp(Math.ceil(s1 / dur * P), i0 + 1, P);
        let peak = 0;
        for (; i0 < i1; i0++) if (peaks[i0] > peak) peak = peaks[i0];
        const h = Math.min(1, peak / ref * waveScale * gainAt(s0)) * (wH - 3);
        if (h >= .6) ctx.fillRect(x, waveTop + wH - 1 - h, 1, h);
      }
    }
    ctx.restore();
  }
}

function drawRange() {
  const band = $("range");
  if (!state.range) { band.hidden = true; return; }
  band.hidden = false;
  band.style.left = xOf(state.range.a) + "px";
  band.style.width = Math.max(1, xOf(state.range.b) - xOf(state.range.a)) + "px";
}

let scrollRaf = 0;
function onTimelineScroll() {
  if (scrollRaf) return;
  scrollRaf = requestAnimationFrame(() => { scrollRaf = 0; drawRuler(); drawClips(); });
}

function finalSeconds() {
  return hookLen() + keptTotal() + state.extras.reduce((n, x) => n + x.duration, 0);
}
function updateStats() {
  const cuts = state.segments.filter((s) => !s.kept).length;
  $("stats").textContent = `Final ${tc(finalSeconds())}  ·  edit ${fmt(keptTotal())} of ${fmt(state.duration)}  ·  ${cuts} cut` +
    (state.hook ? `  ·  hook ${fmt(hookLen())}` : "");
}

// ---- zoom -----------------------------------------------------------------
// Zoom keeps the point under the mouse (or the playhead) fixed on screen.
function setPps(next, anchorClientX) {
  const rect = timelineEl.getBoundingClientRect();
  const anchor = anchorClientX ?? (rect.left + clamp(xOf(playheadT()) - timelineEl.scrollLeft, 0, rect.width));
  const vx = anchor - rect.left;
  const T = tOfX(timelineEl.scrollLeft + vx);
  state.pps = clamp(next, minPps(), maxPps());
  layout();
  timelineEl.scrollLeft = xOf(T) - vx;
  redraw();
}
const zoomIn = () => setPps(pps() * 1.5);
const zoomOut = () => setPps(pps() / 1.5);
const zoomFit = () => { state.pps = fitPps(); timelineEl.scrollLeft = 0; redraw(); };

// ---- playback -------------------------------------------------------------
function setZone(zone) {
  if (playback.zone === zone) return;
  playback.zone = zone;
  $("stage").classList.toggle("hook-zone", zone === "hook");
  if (zone === "hook") { for (const d of decks) d.pause(); hookVideo.hidden = false; }
  else { hookVideo.pause(); hookVideo.hidden = true; }
}
function mediaT() {
  if (playback.zone === "hook") return hookVideo.currentTime || 0;
  return hookLen() + sourceToEdited(getSourceTime());
}
function playheadT() { return playback.skimHold ?? mediaT(); }
function seekT(T) {
  playback.userMoved = true;
  T = clamp(T, 0, total());
  const H = hookLen();
  if (state.hook && T < H) { setZone("hook"); hookVideo.currentTime = T; }
  else { setZone("main"); seekSource(editedToSource(T - H)); }
}
// source seconds under the playhead, or null while it is over the hook
function playheadSrc() { const ed = playheadT() - hookLen(); return ed < 0 ? null : editedToSource(ed); }

function getSourceTime() {
  return playback.switchPos ?? (cur().currentTime || 0);
}
function seekSource(time) {
  if (playback.switchPos != null) { playback.switchPos = time; return; }
  cancelSwap();
  cur().currentTime = time;
  playback.prepared = null;
}
function showDeck() {
  decks.forEach((d, i) => d.classList.toggle("front", i === deckIndex));
}

// Switch both decks to another file (the proxy) without moving the playhead.
function setMainMedia(url) {
  if (url === playback.mediaUrl) return;
  const pos = getSourceTime(), wasPlaying = playback.playing && playback.zone === "main";
  cancelSwap();
  playback.switchPos = pos;
  playback.mediaUrl = url;
  const d0 = cur();
  d0.addEventListener("loadedmetadata", () => {
    const at = playback.switchPos ?? pos;
    playback.switchPos = null;
    d0.currentTime = at;
    if (wasPlaying && playback.playing) d0.play().catch(() => {});
  }, { once: true });
  for (const d of decks) { d.pause(); d.src = url; d.load(); }
  playback.prepared = null;
}

async function loadProxy() {
  $("preview-status").textContent = "Optimizing for smooth playback…";
  watchTasks();
  try {
    const res = await fetch("/proxy");
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Proxy unavailable");
    setMainMedia(data.url);
    $("preview-status").textContent = "Smooth playback ready";
  } catch (e) { $("preview-status").textContent = `${e.message}`; }
}

function ensureAudio() {
  if (audioCtx) return;
  audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  gainNode = audioCtx.createGain();
  gainNode.gain.value = Math.pow(10, state.gainDb / 20);
  gainNode.connect(audioCtx.destination);
  deckGains = decks.map((d) => { const g = audioCtx.createGain(); audioCtx.createMediaElementSource(d).connect(g).connect(gainNode); return g; });
  hookGain = audioCtx.createGain();
  audioCtx.createMediaElementSource(hookVideo).connect(hookGain).connect(audioCtx.destination);
  updateLiveGain(true);
}
let deckGains = [], hookGain = null;
// Gain of the clip playing at source time t: its volume times its fade envelope.
function clipGainAt(t) {
  const it = keptList().find((k) => t >= k.start - 1e-3 && t < k.end + 1e-3);
  if (!it) return 1;
  const seg = state.segments[it.idx];
  let g = dbToGain(seg.vol);
  if (seg.fin) g *= clamp((t - it.start) / seg.fin, 0, 1);
  if (seg.fout) g *= clamp((it.end - t) / seg.fout, 0, 1);
  return g;
}
function updateLiveGain(now) {
  if (!audioCtx) return;
  const g = clipGainAt(getSourceTime());
  const param = deckGains[deckIndex]?.gain;
  if (param) { if (now) param.value = g; else param.setTargetAtTime(g, audioCtx.currentTime, 0.008); }
  if (hookGain) hookGain.gain.value = state.hook ? dbToGain(state.hook.vol) : 1;
}
function resumeAudio() { ensureAudio(); if (audioCtx.state === "suspended") audioCtx.resume(); }

function togglePlay() {
  if (playback.playing || playback.starting || playback.reverse) pause();
  else play(1);
}
async function play(rate = 1) {
  stopReverse(); endSkim(true);
  resumeAudio();
  const intent = ++playback.intent;
  playback.starting = true; playback.playing = true; state.playRate = rate;
  updatePlayIcon();
  try {
    if (playheadT() >= total() - 0.5 / (state.fps || 30)) seekT(0);
    if (playback.zone === "hook") { hookVideo.playbackRate = rate; await hookVideo.play(); }
    else await playMain(intent, rate);
  } catch (e) {
    if (intent === playback.intent) { playback.playing = false; $("preview-status").textContent = `Playback unavailable: ${e.message}`; }
  } finally {
    if (intent === playback.intent) playback.starting = false;
    updatePlayIcon();
  }
}
async function playMain(intent, rate) {
  if (intent !== playback.intent) return;
  const d = cur();
  if (state.skip) {
    // Starting inside a removed pause: begin at the next clip.
    const clip = clipFrom(getSourceTime());
    if (!clip) { playback.playing = false; return; }
    if (getSourceTime() < clip.start - 1e-3) seekSource(clip.start);
  }
  d.muted = false;
  d.playbackRate = rate;
  await d.play();
}
function pause() {
  ++playback.intent;
  playback.playing = false; playback.starting = false;
  cancelSwap();
  for (const d of decks) { d.pause(); d.playbackRate = 1; }
  hookVideo.pause();
  stopReverse();
  state.playRate = 1; hookVideo.playbackRate = 1;
  updatePlayIcon();
}
function activeMedia() { return playback.zone === "hook" ? hookVideo : cur(); }
function playForward() {                    // L: play, press again for 2x / 4x / 8x
  if (playback.reverse) { stopReverse(); play(1); return; }
  if (!playback.playing) { play(1); return; }
  state.playRate = Math.min(8, state.playRate * 2);
  activeMedia().playbackRate = state.playRate;
}
function playBackward() {                   // J: reverse, press again for faster
  if (playback.playing) pause();
  endSkim(true);
  playback.reverse = playback.reverse ? Math.min(8, playback.reverse * 2) : 1;
  updatePlayIcon();
}
function stopReverse() { if (playback.reverse) { playback.reverse = 0; updatePlayIcon(); } }

let shownIcon = "";
function updatePlayIcon() {
  const icon = playback.playing || playback.reverse ? "#i-pause" : "#i-play";
  if (icon !== shownIcon) { $("play-icon").setAttribute("href", icon); shownIcon = icon; }
}

hookVideo.addEventListener("ended", () => {
  if (!playback.playing) return;
  const intent = ++playback.intent, rate = state.playRate;
  playback.starting = true;
  seekT(hookLen());
  playMain(intent, rate).catch((e) => { $("preview-status").textContent = `Playback unavailable: ${e.message}`; playback.playing = false; })
    .finally(() => { if (intent === playback.intent) playback.starting = false; });
});
for (const d of decks) d.addEventListener("ended", () => { if (d === cur()) { playback.playing = false; updatePlayIcon(); } });

// ---- live cut engine ---------------------------------------------------------
const PREROLL = 0.15;   // seconds the waiting deck starts early (muted, hidden)

// The kept clip containing source time t, or the next one after it.
function clipFrom(t) {
  for (const it of keptList()) if (t < it.end - 1e-4) return it;
  return null;
}
function cancelSwap() {
  if (playback.swapping) spare().pause();
  playback.swapping = null;
  spare().muted = true;
}
// Runs every frame while playing: parks the spare deck on the next clip,
// starts it a moment early, and swaps decks exactly at the cut.
function runCutEngine() {
  if (!state.skip || playback.zone !== "main" || playback.switchPos != null) return;
  const d = cur(), sp = spare(), t = d.currentTime, rate = state.playRate;
  const half = 0.5 / (state.fps || 30);
  if (playback.swapping) {
    // The old deck is holding its last frame; show the new one once it reaches the cut.
    if (sp.currentTime >= playback.swapping.start - half || sp.ended) finishSwap();
    return;
  }
  const kl = keptList();
  const i = kl.findIndex((it) => t < it.end - 1e-4);           // clip containing t, or the next one
  const clip = i >= 0 ? kl[i] : null;
  const prep = playback.prepared;
  const inGap = !clip || t < clip.start - 0.02;
  if (inGap) {
    // The frame loop runs ~60 times a second, so the deck can slip a few ms
    // past a cut. Swap if the next clip is already rolling, else jump to it.
    if (!clip) { pause(); return; }
    if (prep && prep.rolled && Math.abs(prep.start - clip.start) < 1e-6) startSwap(d, sp, clip.start);
    else if (!d.seeking) { playback.fallbacks = (playback.fallbacks || 0) + 1; seekSource(clip.start); }
    return;
  }
  const next = kl[i + 1];
  if (!next || next.start - clip.end < 1e-3) return;            // last clip, or a seam that plays straight through
  if (!prep || Math.abs(prep.start - next.start) > 1e-6) {
    sp.pause(); sp.muted = true;
    // Start the waiting deck slightly ahead to cover its measured start-up delay.
    sp.currentTime = Math.max(0, next.start - PREROLL * rate + (playback.lag || 0));
    playback.prepared = { start: next.start, rolled: false };
    return;
  }
  if (!prep.rolled && t >= clip.end - PREROLL * rate && sp.readyState >= 2 && !sp.seeking) {
    sp.playbackRate = rate;
    sp.play().catch(() => {});
    prep.rolled = true;
  }
  if (prep.rolled && t >= clip.end - half) startSwap(d, sp, next.start);
}
function startSwap(d, sp, start) {
  // Learn how late the waiting deck arrives at the cut and pre-roll that much earlier next time.
  const late = clamp(start - sp.currentTime, -0.1, 0.2);
  playback.lag = clamp((playback.lag || 0) * 0.6 + late * 0.6, 0, 0.12);
  d.pause();
  playback.swapping = { start };
  if (sp.currentTime >= start - 0.5 / (state.fps || 30)) finishSwap();
}
function finishSwap() {
  const old = cur();
  deckIndex = 1 - deckIndex;
  const now = cur();
  if (deckGains[deckIndex]) deckGains[deckIndex].gain.value = clipGainAt(playback.swapping?.start ?? now.currentTime);
  now.muted = false;
  old.muted = true;
  old.pause();
  playback.swapping = null;
  playback.prepared = null;
  showDeck();
}

function scrollPlayheadIntoView(T) {
  const x = xOf(T), left = timelineEl.scrollLeft, w = timelineEl.clientWidth;
  if (x < left + 16 || x > left + w - 40) timelineEl.scrollLeft = x - w * 0.25;
}

let lastTick = performance.now();
function tick(now) {
  const dt = Math.min(0.1, (now - lastTick) / 1000);
  lastTick = now;
  if (playback.reverse) {
    const T = playheadT() - dt * playback.reverse;
    if (T <= 0) { seekT(0); stopReverse(); } else seekT(T);
  }
  if (playback.playing && !playback.starting) { runCutEngine(); updateLiveGain(false); }
  syncOverlayVideo();
  if (playback.playing && !playback.starting && !playback.swapping && playback.switchPos == null && cur().paused && hookVideo.paused) { playback.playing = false; state.playRate = 1; }
  updatePlayIcon();
  const T = playheadT();
  playheadEl.style.left = xOf(T) + "px";
  $("clock-now").textContent = tc(T);
  $("clock-total").textContent = tc(total());
  const rate = playback.reverse ? -playback.reverse : (playback.playing ? state.playRate : 1);
  $("clock-rate").textContent = rate !== 1 ? `${rate}x` : "";
  if (playback.playing || playback.reverse) scrollPlayheadIntoView(T);
  requestAnimationFrame(tick);
}

function toggleFullscreen() {
  if (document.fullscreenElement) document.exitFullscreen();
  else $("stage").requestFullscreen().catch(() => {});
}

// ---- preview axis (S): hover to preview without moving the playhead -------
let skimRaf = 0, skimTarget = 0, dragging = false;
function onSkimMove(e) {
  if (!state.skim || playback.playing || playback.reverse || dragging) return;
  if (playback.skimHold == null) playback.skimHold = mediaT();
  skimTarget = tAtClient(e.clientX);
  const line = $("skim-line");
  line.hidden = false;
  line.style.left = xOf(skimTarget) + "px";
  if (!skimRaf) skimRaf = requestAnimationFrame(() => { skimRaf = 0; if (playback.skimHold != null) seekT(skimTarget); });
}
function endSkim(restore) {
  $("skim-line").hidden = true;
  if (playback.skimHold == null) return;
  const hold = playback.skimHold;
  playback.skimHold = null;
  if (restore) seekT(hold);
}

// ---- editing operations ---------------------------------------------------
const halfFrame = () => 0.5 / (state.fps || 30);
function splitSourceAt(t, keptOnly = false) {
  const tol = halfFrame();
  const i = state.segments.findIndex((s) => t > s.start + tol && t < s.end - tol && (!keptOnly || s.kept));
  if (i === -1) return -1;
  const seg = state.segments[i];
  const right = { start: t, end: seg.end, kept: seg.kept };
  if (seg.vol) right.vol = seg.vol;
  if (seg.fout) { right.fout = seg.fout; seg.fout = 0; }
  state.segments.splice(i + 1, 0, right);
  seg.end = t;
  return i;
}
// The main-track clip under the playhead. A playhead sitting exactly on a cut
// belongs to the clip that starts there, like CapCut.
function mainClipAtPlayhead() {
  const ed = playheadT() - hookLen();
  if (ed < -1e-9) return null;
  return keptList().find((it) => ed >= it.edStart - 1e-9 && ed < it.edEnd - 1e-9) || null;
}
function splitAtT(T) {                       // Ctrl+B, or click with the Split tool
  const ed = T - hookLen();
  const it = keptList().find((k) => ed > k.edStart && ed < k.edEnd);
  if (!it) return;
  if (splitSourceAt(it.start + (ed - it.edStart), true) !== -1) { const keep = playheadT(); commit(); seekT(keep); }
}
function splitAtPlayhead() { splitAtT(playheadT()); }

// Q deletes the part of the clip left of the playhead, W the part right of it.
// The rest of the timeline slides back to close the gap (no rescale) and the
// playhead lands on the join, ready for the next cut.
function cutSide(side) {
  const it = mainClipAtPlayhead();
  if (!it) return;
  const H = hookLen(), ed = playheadT() - H;
  const seg = state.segments[it.idx];
  const t = seg.start + (ed - it.edStart);
  const tol = halfFrame();
  const atStart = t <= seg.start + tol, atEnd = t >= seg.end - tol;
  if (side === "left") {
    if (atStart) return;                     // nothing left of the playhead in this clip
    if (atEnd) seg.kept = false;
    else state.segments[splitSourceAt(t, true)].kept = false;
  } else {
    if (atEnd) return;                       // nothing right of the playhead in this clip
    if (atStart) seg.kept = false;           // playhead on the clip's first frame: the whole clip goes
    else state.segments[splitSourceAt(t, true) + 1].kept = false;
  }
  commit();
  seekT(H + (side === "left" ? it.edStart : ed));
}

function clipAtPlayhead() {
  const T = playheadT();
  return items().find((it) => T >= it.t0 && T < it.t1) || null;
}
function deleteSelection() {                 // Backspace / Del
  if (state.selOverlay) { removeOverlay(state.selOverlay); return; }
  if (state.range && state.range.b - state.range.a > 1e-3) { cutRange(state.range.a, state.range.b); return; }
  let keys = [...state.selected];
  if (!keys.length) { const it = clipAtPlayhead(); if (it) keys = [it.key]; }
  if (!keys.length) return;
  const keep = playheadT();
  let changed = false;
  for (const k of keys) {
    if (k === "hook") { if (state.hook) { state.hook = null; changed = true; } }
    else if (state.segments[k]?.kept) { state.segments[k].kept = false; changed = true; }
  }
  if (!changed) return;
  syncHookMedia();
  commit();
  seekT(Math.min(keep, total()));
}

// Delete the I/O range from the edit (the hook is never partially cut).
function cutRange(a, b) {
  const H = hookLen();
  const ea = Math.max(0, a - H), eb = b - H;
  state.range = null;
  if (eb <= ea + 1e-3) { redraw(); return; }
  const u = editedToSource(ea);
  const v = eb >= keptTotal() - 1e-6 ? state.duration : editedToSource(eb);
  splitSourceAt(u, true); splitSourceAt(v, true);
  let changed = false;
  for (const s of state.segments) {
    if (s.kept && s.start >= u - 1e-6 && s.end <= v + 1e-6) { s.kept = false; changed = true; }
  }
  if (changed) { commit(); seekT(Math.min(a, total())); } else redraw();
}

function selectAll() {
  state.selected = new Set(items().map((it) => it.key));
  refreshSelection();
}
function setRangePoint(which) {
  const T = playheadT();
  const r = state.range || { a: 0, b: total() };
  if (which === "a") { r.a = T; if (r.b <= T) r.b = total(); }
  else { r.b = T; if (r.a >= T) r.a = 0; }
  state.range = r;
  drawRange(); drawRuler();
}
function rangeFromClip() {
  const sel = items().find((it) => state.selected.has(it.key)) || clipAtPlayhead();
  if (!sel) return;
  state.range = { a: sel.t0, b: sel.t1 };
  drawRange(); drawRuler();
}
function clearRange() { state.range = null; drawRange(); drawRuler(); }

function toggleMarker() {
  const T = playheadT(), tol = 1.5 / (state.fps || 30);
  const i = state.markers.findIndex((m) => Math.abs(m - T) <= tol);
  if (i >= 0) state.markers.splice(i, 1);
  else { state.markers.push(T); state.markers.sort((a, b) => a - b); }
  drawRuler(); pushHistory();
}
function jumpMarker(dir) {
  const T = playheadT();
  const target = dir > 0 ? state.markers.find((m) => m > T + 1e-3) : [...state.markers].reverse().find((m) => m < T - 1e-3);
  if (target == null) return;
  pause(); seekT(target); scrollPlayheadIntoView(target);
}
function jumpCut(dir) {
  pause();
  const T = playheadT(), pts = cutPoints();
  const target = dir > 0 ? pts.find((b) => b > T + 1e-3) : [...pts].reverse().find((b) => b < T - 1e-3);
  if (target == null) return;
  seekT(target); scrollPlayheadIntoView(target);
}
function stepBy(seconds) {
  pause();
  const T = clamp(playheadT() + seconds, 0, total());
  seekT(T); scrollPlayheadIntoView(T);
}
function goTo(T) { pause(); seekT(T); scrollPlayheadIntoView(T); }

function setTool(tool) {
  state.tool = tool;
  $("tool-icon").setAttribute("href", tool === "split" ? "#i-blade" : "#i-select");
  timelineEl.classList.toggle("split-tool", tool === "split");
  $("tool-menu").hidden = true;
}
function toggleSnap() { state.snap = !state.snap; $("snap").classList.toggle("on", state.snap); }
function toggleSkim() {
  state.skim = !state.skim;
  $("skim").classList.toggle("on", state.skim);
  if (!state.skim) endSkim(true);
}
function nudgeGain(d) { setGain(clamp(state.gainDb + d, -6, 20)); }
function setGain(db) {
  state.gainDb = db;
  $("gain").value = db;
  $("gain-val").textContent = db + " dB";
  if (gainNode) gainNode.gain.value = Math.pow(10, db / 20);
  scheduleSave();
}
function escapeKey() {
  if (state.selOverlay) { state.selOverlay = null; drawOverlays(); return; }
  if (!$("tool-menu").hidden) { $("tool-menu").hidden = true; return; }
  if (state.selected.size) { state.selected.clear(); refreshSelection(); return; }
  if (state.range) clearRange();
}

// ---- keyboard: CapCut default keymap ---------------------------------------
// Action ids match CapCut's own shortcut config (User Data/Config/Shortcut).
const KEYMAP = [
  ["Basic", "undo", "Undo", ["Ctrl+Z"], undo, true],
  ["Basic", "redo", "Redo", ["Ctrl+Shift+Z", "Ctrl+Y"], redo, true],
  ["Basic", "importMedia", "Import media (as hook)", ["Ctrl+I"], () => pickFile()],
  ["Basic", "exportVideo", "Export", ["Ctrl+E"], () => openExport()],
  ["Basic", "closeDialog", "Deselect / close menu", ["Escape"], escapeKey],
  ["Player", "togglePlay", "Play / pause", ["Space"], togglePlay],
  ["Player", "speedPlayBackward", "Play backward (again = faster)", ["J"], playBackward],
  ["Player", "speedPlayPause", "Pause", ["K"], pause],
  ["Player", "speedPlayForward", "Play forward (again = faster)", ["L"], playForward],
  ["Player", "showFullscreen", "Full screen player", ["Ctrl+Shift+F"], toggleFullscreen],
  ["Player", "voiceUp", "Volume up", ["Ctrl+."], () => nudgeGain(1), true],
  ["Player", "voiceDown", "Volume down", ["Ctrl+,"], () => nudgeGain(-1), true],
  ["Timeline", "prevFrame", "Previous frame", ["Left"], () => stepBy(-1 / (state.fps || 30)), true],
  ["Timeline", "nextFrame", "Next frame", ["Right"], () => stepBy(1 / (state.fps || 30)), true],
  ["Timeline", "largePreFrame", "Back 1 second", ["Shift+Left"], () => stepBy(-1), true],
  ["Timeline", "largeNextFrame", "Forward 1 second", ["Shift+Right"], () => stepBy(1), true],
  ["Timeline", "prevCutPoint", "Previous edit point", ["Up"], () => jumpCut(-1), true],
  ["Timeline", "nextCutPoint", "Next edit point", ["Down"], () => jumpCut(1), true],
  ["Timeline", "locateFirstFrame", "Go to start", ["Home"], () => goTo(0)],
  ["Timeline", "locateLastFrame", "Go to end", ["End"], () => goTo(total())],
  ["Timeline", "zoomIn", "Zoom in timeline", ["Ctrl+=", "Ctrl+Shift+=", "Ctrl++"], zoomIn, true],
  ["Timeline", "zoomOut", "Zoom out timeline", ["Ctrl+-"], zoomOut, true],
  ["Timeline", "quicklyAdjustZoomFit", "Zoom to fit", ["Shift+Z"], zoomFit],
  ["Edit", "cutoff", "Split", ["Ctrl+B"], splitAtPlayhead],
  ["Edit", "batchCut", "Split all tracks", ["Ctrl+Shift+B"], splitAtPlayhead],
  ["Edit", "cutLeft", "Delete left (trim to playhead)", ["Q"], () => cutSide("left")],
  ["Edit", "cutRight", "Delete right (trim to playhead)", ["W"], () => cutSide("right")],
  ["Edit", "del", "Delete selected / range", ["Backspace", "Del"], deleteSelection],
  ["Edit", "selectAll", "Select all", ["Ctrl+A"], selectAll],
  ["Edit", "switchToSelect", "Select tool", ["A"], () => setTool("select")],
  ["Edit", "switchToCut", "Split tool", ["B"], () => setTool("split")],
  ["Edit", "adsorb", "Auto snapping on / off", ["N"], toggleSnap],
  ["Edit", "preview", "Preview axis on / off", ["S"], toggleSkim],
  ["Marks", "mark", "Add / remove marker", ["M"], toggleMarker],
  ["Marks", "nextTimeMark", "Next marker", ["Shift+M"], () => jumpMarker(1)],
  ["Marks", "prevTimeMark", "Previous marker", ["Alt+Shift+M"], () => jumpMarker(-1)],
  ["Marks", "selectRangeStart", "Range in point", ["I"], () => setRangePoint("a")],
  ["Marks", "selectRangeEnd", "Range out point", ["O"], () => setRangePoint("b")],
  ["Marks", "selectRangeBySegment", "Range from selected clip", ["Shift+X"], rangeFromClip],
  ["Marks", "cancelRangeSelect", "Clear range", ["Alt+X"], clearRange],
];
const MOUSE_HELP = [
  ["Mouse", "Zoom timeline", ["Ctrl+Wheel"]],
  ["Mouse", "Split clip where you click", ["Right-click"]],
  ["Mouse", "Scroll timeline", ["Wheel", "Alt+Wheel"]],
  ["Mouse", "Add to selection", ["Ctrl+Click", "Shift+Click"]],
  ["Mouse", "Box select", ["Drag empty track"]],
  ["Mouse", "Trim clip edge", ["Drag clip edge"]],
];
const CODE_NAMES = { Space: "Space", ArrowLeft: "Left", ArrowRight: "Right", ArrowUp: "Up", ArrowDown: "Down",
  Home: "Home", End: "End", Backspace: "Backspace", Delete: "Del", Escape: "Escape", Enter: "Return",
  NumpadEnter: "Return", Tab: "Tab", Equal: "=", Minus: "-", NumpadAdd: "+", NumpadSubtract: "-",
  Comma: ",", Period: ".", BracketLeft: "[", BracketRight: "]", Backquote: "`", Semicolon: ";", Slash: "/" };
function keyName(e) {
  if (/^Key[A-Z]$/.test(e.code)) return e.code.slice(3);
  if (/^Digit\d$/.test(e.code)) return e.code.slice(5);
  if (/^Numpad\d$/.test(e.code)) return e.code.slice(6);
  return CODE_NAMES[e.code] || null;
}
function comboOf(e) {
  const k = keyName(e);
  if (!k) return null;
  return [e.ctrlKey || e.metaKey ? "Ctrl" : "", e.altKey ? "Alt" : "", e.shiftKey ? "Shift" : "", k].filter(Boolean).join("+");
}
function canon(s) {
  let key, rest;
  if (s.endsWith("++")) { key = "+"; rest = s.slice(0, -2); }
  else { const i = s.lastIndexOf("+"); key = i < 0 ? s : s.slice(i + 1); rest = i < 0 ? "" : s.slice(0, i); }
  const mods = new Set(rest ? rest.split("+") : []);
  return [mods.has("Ctrl") ? "Ctrl" : "", mods.has("Alt") ? "Alt" : "", mods.has("Shift") ? "Shift" : "", key].filter(Boolean).join("+");
}
const KEYS = new Map();
for (const [, id, , keys, run, repeat] of KEYMAP) for (const k of keys) KEYS.set(canon(k), { id, run, repeat: !!repeat });

function onKey(e) {
  if (e.isComposing) return;
  if (e.target.id === "render-name") {
    if (e.key === "Enter") { e.preventDefault(); doRender(); }
    return;
  }
  if (document.querySelector("dialog[open]")) return;
  const t = e.target;
  const typing = (t.tagName === "INPUT" && !["range", "checkbox"].includes(t.type)) || t.tagName === "TEXTAREA" || t.tagName === "SELECT";
  if (typing) { if (e.key === "Escape" || e.key === "Enter") t.blur(); return; }
  const combo = comboOf(e);
  const action = combo && KEYS.get(combo);
  if (!action) return;
  e.preventDefault();
  e.stopPropagation();
  if (e.repeat && !action.repeat) return;
  action.run();
}

function buildShortcutList() {
  const groups = new Map();
  const shown = (k) => !k.includes("Shift+=") && k !== "Ctrl++";
  for (const [group, , label, keys] of KEYMAP) {
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push([label, keys.filter(shown)]);
  }
  for (const [group, label, keys] of MOUSE_HELP) {
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push([label, keys]);
  }
  const list = $("shortcut-list");
  list.innerHTML = "";
  for (const [group, rows] of groups) {
    const col = document.createElement("div");
    col.innerHTML = `<h3>${group}</h3>`;
    for (const [label, keys] of rows) {
      const row = document.createElement("div");
      row.className = "row";
      const name = document.createElement("span");
      name.textContent = label;
      const chips = document.createElement("span");
      keys.forEach((k, i) => {
        if (i) chips.append(" / ");
        for (const part of (k.endsWith("++") ? [...k.slice(0, -2).split("+"), "+"] : k.split("+"))) {
          const kbd = document.createElement("kbd");
          kbd.textContent = part;
          chips.append(kbd);
        }
      });
      row.append(name, chips);
      col.appendChild(row);
    }
    list.appendChild(col);
  }
}

// ---- mouse on the timeline --------------------------------------------------
function snapT(T, exclude) {
  if (!state.snap) return T;
  const tol = 8 / pps();
  let best = T, dist = tol;
  for (const c of [...cutPoints(), ...state.markers, playback.skimHold ?? -1]) {
    if (c < 0 || c === exclude) continue;
    if (Math.abs(c - T) < dist) { dist = Math.abs(c - T); best = c; }
  }
  return best;
}

function onTimelineDown(e) {
  if (e.button !== 0) return;
  const y = e.clientY - contentEl.getBoundingClientRect().top;
  // An edge under the playhead line still trims (edges win over the line).
  const edge = e.target.closest(".edge") || edgeUnder(e);
  if (edge) { startEdgeDrag(edge.classList.contains("left") ? "left" : "right", Number(edge.parentElement.dataset.key), e); return; }
  if (e.target.closest(".playhead")) { startScrub(e, e.clientX - playheadClientX()); return; }
  if (y < RULER_H) { startScrub(e, 0); return; }
  if (state.selOverlay) { state.selOverlay = null; drawOverlays(); }
  const seg = e.target.closest(".seg");
  if (seg) { onClipDown(e, seg); return; }
  startMarquee(e);
}
function edgeUnder(e) {
  for (const el of document.elementsFromPoint(e.clientX, e.clientY)) if (el.classList?.contains("edge")) return el;
  return null;
}
// The playhead line sits above clips; where a clip edge is under it, show the
// trim cursor because a press there trims (CapCut gives edges priority).
function onHoverCursor(e) {
  if (dragging) return;
  playheadEl.classList.toggle("over-edge", !!e.target.closest(".playhead") && !!edgeUnder(e));
}
function playheadClientX() { return contentEl.getBoundingClientRect().left + xOf(playheadT()); }

// While a drag runs, holding the mouse near the left or right end of the
// timeline scrolls it, and the dragged thing keeps following the mouse.
function dragWithAutoScroll(down, onMove, onUp) {
  let last = down, raf = 0;
  dragging = true;
  const step = () => {
    raf = 0;
    const r = timelineEl.getBoundingClientRect(), zone = 36;
    let dx = 0;
    if (last.clientX < r.left + zone) dx = -Math.ceil((r.left + zone - last.clientX) / 3);
    else if (last.clientX > r.right - zone) dx = Math.ceil((last.clientX - (r.right - zone)) / 3);
    if (dx) {
      const before = timelineEl.scrollLeft;
      timelineEl.scrollLeft += dx;
      if (timelineEl.scrollLeft !== before) onMove(last);
      raf = requestAnimationFrame(step);
    }
  };
  const move = (e) => { last = e; onMove(e); if (!raf) raf = requestAnimationFrame(step); };
  const up = (e) => {
    dragging = false;
    if (raf) cancelAnimationFrame(raf);
    document.removeEventListener("mousemove", move);
    document.removeEventListener("mouseup", up);
    if (onUp) onUp(e);
  };
  document.addEventListener("mousemove", move);
  document.addEventListener("mouseup", up);
}

// Grab the ruler or the playhead line anywhere and drag it. `grab` keeps the
// line from jumping when it is picked up a few pixels off-centre.
function startScrub(e, grab = 0) {
  if (!total()) return;
  e.preventDefault();
  pause(); endSkim(false);
  playheadEl.classList.add("dragging");
  document.body.classList.add("cursor-playhead");
  const seek = (ev) => seekT(snapT(tAtClient(ev.clientX - grab)));
  seek(e);
  dragWithAutoScroll(e, seek, () => {
    playheadEl.classList.remove("dragging");
    document.body.classList.remove("cursor-playhead");
  });
}

function onClipDown(e, seg) {
  e.preventDefault();
  const key = seg.dataset.key === "hook" ? "hook" : Number(seg.dataset.key);
  if (state.tool === "split") {
    if (key !== "hook") { pause(); endSkim(false); splitAtT(snapT(tAtClient(e.clientX))); }
    return;
  }
  if (e.ctrlKey || e.metaKey || e.shiftKey) {
    if (state.selected.has(key)) state.selected.delete(key); else state.selected.add(key);
  } else state.selected = new Set([key]);
  refreshSelection();
}

// Drag on empty track space draws a selection box; a plain click moves the
// playhead and clears the selection (CapCut behaviour).
function startMarquee(down) {
  if (!total()) return;
  down.preventDefault();
  const rect = () => contentEl.getBoundingClientRect();
  const x0 = down.clientX - rect().left, y0 = down.clientY - rect().top;
  let box = null, x1 = x0, y1 = y0;
  const move = (e) => {
    x1 = e.clientX - rect().left; y1 = e.clientY - rect().top;
    if (!box && Math.abs(x1 - x0) + Math.abs(y1 - y0) < 5) return;
    if (!box) { box = document.createElement("div"); box.className = "select-box"; contentEl.appendChild(box); }
    Object.assign(box.style, { left: Math.min(x0, x1) + "px", top: Math.min(y0, y1) + "px",
      width: Math.abs(x1 - x0) + "px", height: Math.abs(y1 - y0) + "px" });
  };
  dragWithAutoScroll(down, move, (e) => {
    if (!box) {
      pause(); endSkim(false);
      state.selected.clear(); refreshSelection();
      seekT(snapT(tAtClient(down.clientX)));
      return;
    }
    box.remove();
    const top = trackTop(), bottom = top + clipHeight();
    const lo = Math.min(x0, x1), hi = Math.max(x0, x1);
    if (!(e.ctrlKey || e.shiftKey)) state.selected.clear();
    if (Math.max(y0, y1) >= top && Math.min(y0, y1) <= bottom) {
      for (const it of items()) if (xOf(it.t1) > lo && xOf(it.t0) < hi) state.selected.add(it.key);
    }
    refreshSelection();
  });
}

// Pull a clip edge to recover footage from a cut or trim it. The edge follows
// the mouse, the player shows the frame at the edge, the playhead holds its
// place on the timeline, and the edge snaps to the playhead and markers (N).
// Trimming a left edge leaves a gap while dragging; it closes on release.
let dragGap = null;   // {from, seconds}: display-only gap during a left-edge trim
// Join the run of removed pieces beside a clip edge into one, so dragging the edge can recover the whole gap
// up to the next kept clip (like CapCut/Premiere), not just the first removed piece.
function mergeCutRun(si, side) {
  const S = state.segments;
  const j = side === "right" ? si + 1 : si - 1;
  if (!S[j] || S[j].kept) return si;
  let k = j;
  if (side === "right") {
    while (S[k + 1] && !S[k + 1].kept) k++;
    if (k > j) { S[j].end = S[k].end; S.splice(j + 1, k - j); bump(); }
    return si;
  }
  while (S[k - 1] && !S[k - 1].kept) k--;
  if (k < j) { S[j].start = S[k].start; S.splice(k, j - k); bump(); }
  return si - (j - k);
}

function startEdgeDrag(side, si, down) {
  si = mergeCutRun(si, side);
  const seg = state.segments[si];
  const neighbor = side === "right" ? state.segments[si + 1] : state.segments[si - 1];
  const clip = keptList().find((k) => k.idx === si);
  if (!seg || !neighbor || !clip) return;
  down.preventDefault(); down.stopPropagation();
  pause(); endSkim(false);
  const hold = playheadT();
  playback.skimHold = hold;
  document.body.classList.add("cursor-trim");
  const H = hookLen(), p = pps(), frame = 2 * halfFrame();
  const startEnd = seg.end, startStart = seg.start;
  const cx = (e) => e.clientX - contentEl.getBoundingClientRect().left;
  const startCX = cx(down);
  const minLen = neighbor.kept ? frame : 0;
  const targets = [hold, ...state.markers];
  const snap = (T) => {
    if (!state.snap) return null;
    let best = null, dist = 8 / p;
    for (const c of targets) if (Math.abs(c - T) < dist) { dist = Math.abs(c - T); best = c; }
    return best;
  };
  let moved = false;
  const move = (e) => {
    const d = (cx(e) - startCX) / p;
    moved = moved || Math.abs(cx(e) - startCX) > 1;
    if (side === "right") {
      let t = startEnd + d;
      const hit = snap(H + clip.edStart + (t - seg.start));
      if (hit != null) t = seg.start + (hit - H - clip.edStart);
      t = clamp(t, seg.start + frame, neighbor.end - minLen);
      seg.end = t; neighbor.start = t;
      seekSource(Math.max(seg.start, t - frame));
    } else {
      let t = startStart + d;
      const hit = snap(H + clip.edStart + (t - startStart));
      if (hit != null) t = startStart + (hit - H - clip.edStart);
      t = clamp(t, neighbor.start + minLen, seg.end - frame);
      seg.start = t; neighbor.end = t;
      dragGap = !neighbor.kept && t > startStart ? { from: clip.edStart, seconds: t - startStart } : null;
      seekSource(t);
    }
    drawTimelineOnly();
  };
  dragWithAutoScroll(down, move, () => {
    dragGap = null;
    document.body.classList.remove("cursor-trim");
    playback.skimHold = null;
    state.segments = state.segments.filter((x) => x.end - x.start > 1e-6);
    if (moved) { state.selected.clear(); redraw(); pushHistory(); }
    else redraw();
    seekT(Math.min(hold, total()));
  });
}

// ---- hook + appended clips ----------------------------------------------------
async function loadClips() {
  try {
    const data = await (await fetch("/clips")).json();
    availableClips = data.clips || [];
  } catch { availableClips = []; }
  const key = JSON.stringify(availableClips);
  if (key === clipsKey) return;
  clipsKey = key;
  const grid = $("media-grid");
  grid.querySelectorAll(".lib-card").forEach((el) => el.remove());
  for (const c of availableClips) {
    const card = document.createElement("div");
    card.className = "media-card lib-card";
    card.innerHTML = `<div class="media-thumb"><video muted preload="metadata"></video><span class="thumb-duration"></span></div>
      <div class="card-actions"><button class="hook-pick" title="Play this before your edit">Use as hook</button><button class="end-pick" title="Append after your edit">+ End</button></div>
      <div class="asset-name"></div>`;
    const v = card.querySelector("video");
    v.src = `/clip-media?path=${encodeURIComponent(c.path)}#t=0.5`;
    v.addEventListener("loadedmetadata", () => { card.querySelector(".thumb-duration").textContent = fmt(v.duration); }, { once: true });
    card.querySelector(".asset-name").textContent = c.label;
    card.title = c.label;
    card.querySelector(".hook-pick").onclick = () => useAsHook(c.path);
    card.querySelector(".end-pick").onclick = () => appendClip(c.path);
    grid.appendChild(card);
  }
}

async function clipInfo(path) {
  const res = await fetch(`/clip-info?path=${encodeURIComponent(path)}`);
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Could not read clip");
  return data;
}
async function useAsHook(path) {
  try { setHook(await clipInfo(path)); } catch (e) { uploadMessage(path.split(/[\\/]/).pop(), e.message); }
}
async function appendClip(path) {
  try {
    const info = await clipInfo(path);
    state.extras.push({ path: info.path, label: info.label, duration: info.duration });
    redraw(); pushHistory();
    showLibrary("hook");
  } catch (e) { uploadMessage(path.split(/[\\/]/).pop(), e.message); }
}

function setHook(info) {
  pause();
  const keep = playheadT() - hookLen();
  state.hook = { path: info.path, label: info.label, duration: info.duration, url: info.url, peaks: [], film: null };
  syncHookMedia();
  redraw(); pushHistory();
  seekT(Math.max(0, keep) + hookLen());
  showLibrary("hook");
  loadHookMedia(state.hook);
}
function loadHookMedia(hook) {
  watchTasks();
  fetch(`/clip-waveform?path=${encodeURIComponent(hook.path)}`).then((r) => r.json())
    .then((d) => { hook.peaks = d.peaks || []; drawClips(); }).catch(() => {});
  fetch(`/filmstrip?path=${encodeURIComponent(hook.path)}`).then((r) => r.ok ? r.json() : null)
    .then((f) => { if (f) { hook.film = f; loadSprite(f.url).then(drawClips).catch(() => {}); } }).catch(() => {});
}
function removeHook() {
  if (!state.hook) return;
  const keep = playheadT() - hookLen();
  state.hook = null;
  syncHookMedia();
  commit();
  seekT(Math.max(0, keep));
}
function syncHookMedia() {
  if (!state.hook) {
    setZone("main");
    hookVideo.removeAttribute("src"); hookVideo.dataset.path = "";
    $("hook-thumb").removeAttribute("src");
    return;
  }
  if (hookVideo.dataset.path !== state.hook.path) {
    hookVideo.dataset.path = state.hook.path;
    hookVideo.src = state.hook.url;
    $("hook-thumb").src = state.hook.url + "#t=0.5";
  }
}

function syncLibrary() {
  $("hook-empty").hidden = !!state.hook;
  $("hook-card").hidden = !state.hook;
  if (state.hook) {
    $("hook-name").textContent = state.hook.label;
    $("hook-duration").textContent = `${tc(state.hook.duration)} · plays first`;
  }
  const seq = $("sequence");
  seq.innerHTML = "";
  const rows = [];
  if (state.hook) rows.push({ cls: "hook", name: `Hook · ${state.hook.label.split("/").pop()}`, dur: state.hook.duration, remove: removeHook });
  rows.push({ cls: "edit", name: "This edit", dur: keptTotal() });
  state.extras.forEach((x, i) => rows.push({ cls: "file", name: x.label, dur: x.duration, i }));
  rows.forEach((r, n) => {
    const el = document.createElement("div");
    el.className = "seq-item " + r.cls;
    el.innerHTML = `<span class="seq-num">${n + 1}</span><span class="seq-name"></span><span class="muted">${fmt(r.dur)}</span>`;
    el.querySelector(".seq-name").textContent = r.name;
    el.title = r.name;
    if (r.i != null) {
      const mk = (txt, title, fn) => { const b = document.createElement("button"); b.textContent = txt; b.title = title; b.onclick = fn; el.appendChild(b); };
      mk("▲", "Move up", () => moveExtra(r.i, -1));
      mk("▼", "Move down", () => moveExtra(r.i, 1));
      mk("✕", "Remove", () => { state.extras.splice(r.i, 1); redraw(); pushHistory(); });
    } else if (r.remove) {
      const b = document.createElement("button"); b.textContent = "✕"; b.title = "Remove hook"; b.onclick = r.remove; el.appendChild(b);
    }
    seq.appendChild(el);
  });
}
function moveExtra(i, d) {
  const j = i + d;
  if (j < 0 || j >= state.extras.length) return;
  [state.extras[i], state.extras[j]] = [state.extras[j], state.extras[i]];
  redraw(); pushHistory();
}

function showLibrary(name) {
  document.querySelectorAll("[data-library]").forEach((tab) => tab.classList.toggle("active", tab.dataset.library === name));
  $("video-library").hidden = name !== "video";
  $("hook-library").hidden = name !== "hook";
  $("audio-library").hidden = name !== "audio";
}

function uploadMessage(name, text) {
  $("upload-progress").hidden = false;
  $("upload-name").textContent = name;
  $("upload-pct").textContent = "";
  $("upload-fill").style.width = "0%";
  $("upload-eta").textContent = text;
}
function pickFile() { $("file-input").click(); }
function importHookFile(file) {
  if (!file) return;
  if (!/^video\//.test(file.type) && !/\.(mp4|mov|mkv|avi|webm|m4v)$/i.test(file.name)) {
    uploadMessage(file.name, "That is not a video file.");
    return;
  }
  const box = $("upload-progress");
  box.hidden = false;
  $("upload-name").textContent = `Importing ${file.name}`;
  $("upload-pct").textContent = "0%";
  $("upload-fill").style.width = "0%";
  $("upload-eta").textContent = `${(file.size / 1048576).toFixed(0)} MB`;
  const started = performance.now();
  const xhr = new XMLHttpRequest();
  xhr.open("POST", `/upload?name=${encodeURIComponent(file.name)}`);
  xhr.setRequestHeader("Content-Type", "application/octet-stream");
  xhr.upload.onprogress = (ev) => {
    if (!ev.lengthComputable) return;
    const f = ev.loaded / ev.total, secs = (performance.now() - started) / 1000;
    $("upload-pct").textContent = `${Math.round(f * 100)}%`;
    $("upload-fill").style.width = f * 100 + "%";
    const speed = ev.loaded / 1048576 / Math.max(secs, .001);
    $("upload-eta").textContent = `${(ev.loaded / 1048576).toFixed(0)} of ${(ev.total / 1048576).toFixed(0)} MB · ${speed.toFixed(0)} MB/s` +
      (f > .02 && f < 1 ? ` · about ${fmt(secs * (1 - f) / f)} left` : f >= 1 ? " · checking video…" : "");
  };
  xhr.onload = () => {
    let data = {};
    try { data = JSON.parse(xhr.responseText); } catch { /* handled below */ }
    if (xhr.status !== 200) { $("upload-eta").textContent = `Import failed: ${data.detail || xhr.statusText}`; return; }
    $("upload-pct").textContent = "100%";
    $("upload-fill").style.width = "100%";
    $("upload-eta").textContent = `Imported in ${fmt((performance.now() - started) / 1000)} · set as hook`;
    setHook(data);
    loadClips();
    setTimeout(() => { box.hidden = true; }, 4000);
  };
  xhr.onerror = () => { $("upload-eta").textContent = "Import failed: the editor server did not respond."; };
  xhr.send(file);
}

// ---- background work indicator ---------------------------------------------
let tasksTimer = null, idlePolls = 0;
function watchTasks() {
  idlePolls = 0;
  if (!tasksTimer) { tasksTimer = setInterval(pollTasks, 600); pollTasks(); }
}
function taskText(t) {
  return `${t.label} ${Math.round(t.percent)}%` + (t.eta_seconds != null ? ` · about ${fmt(t.eta_seconds)} left` : "");
}
async function pollTasks() {
  let d;
  try { d = await (await fetch("/tasks")).json(); } catch { return; }
  const active = d.tasks.filter((t) => t.active);
  $("activity").hidden = !active.length;
  $("activity-text").textContent = active.map(taskText).join("   ·   ");
  const px = d.tasks.find((t) => t.name === "proxy");
  if (px?.active) $("preview-status").textContent = taskText(px) + " · playing the original meanwhile";
  if (active.length) idlePolls = 0;
  else if (++idlePolls > 3) { clearInterval(tasksTimer); tasksTimer = null; }
}

// ---- wiring ---------------------------------------------------------------
function wire() {
  $("export-open").onclick = openExport;
  wireClaude();
  $("export-close").onclick = () => $("export-dialog").close();
  $("shortcuts-open").onclick = () => $("shortcuts-dialog").showModal();
  $("shortcuts-close").onclick = () => $("shortcuts-dialog").close();
  $("fullscreen").onclick = toggleFullscreen;
  $("reveal").onclick = () => fetch("/reveal", { method: "POST" });
  $("dest-change").onclick = chooseDestination;
  $("dest-default").onclick = () => { state.exportFolder = ""; scheduleSave(); updateDestination(); };
  $("render-cancel").onclick = cancelExport;
  for (const [id, field] of [["clip-vol", "vol"], ["clip-fin", "fin"], ["clip-fout", "fout"]]) {
    $(id).addEventListener("input", (e) => applyClipAudio(field, Number(e.target.value), false));
    $(id).addEventListener("change", (e) => applyClipAudio(field, Number(e.target.value), true));
  }
  $("clip-audio-reset").onclick = () => { for (const f of ["vol", "fin", "fout"]) applyClipAudio(f, 0, f === "fout"); };
  document.querySelectorAll("[data-prop]").forEach((b) => { b.onclick = () => {
    document.querySelectorAll("[data-prop]").forEach((x) => x.classList.toggle("active", x === b));
    $("prop-audio").hidden = b.dataset.prop !== "audio";
    $("prop-info").hidden = b.dataset.prop !== "info";
  }; });
  document.querySelectorAll("[data-library]").forEach((btn) => { btn.onclick = () => showLibrary(btn.dataset.library); });
  $("import-btn").onclick = pickFile;
  $("hook-import").onclick = pickFile;
  $("hook-remove").onclick = removeHook;
  $("file-input").onchange = (e) => { const f = e.target.files[0]; e.target.value = ""; importHookFile(f); };

  // Drop a video anywhere to import it as the hook.
  window.addEventListener("dragover", (e) => { if (e.dataTransfer?.types?.includes("Files")) { e.preventDefault(); document.querySelector(".library").classList.add("drag"); } });
  window.addEventListener("dragleave", (e) => { if (!e.relatedTarget) document.querySelector(".library").classList.remove("drag"); });
  window.addEventListener("drop", (e) => {
    document.querySelector(".library").classList.remove("drag");
    if (!e.dataTransfer?.files?.length) return;
    e.preventDefault();
    importHookFile(e.dataTransfer.files[0]);
  });

  contentEl.addEventListener("mousedown", onTimelineDown);
  // Right-click on a clip splits it where you clicked (faster than moving the playhead and pressing Ctrl+B).
  contentEl.addEventListener("contextmenu", (e) => {
    const seg = e.target.closest(".seg");
    if (!seg) return;
    e.preventDefault();
    if (seg.dataset.key === "hook") return;
    pause(); endSkim(false); splitAtT(snapT(tAtClient(e.clientX)));
  });
  contentEl.addEventListener("mousemove", onSkimMove);
  contentEl.addEventListener("mousemove", onHoverCursor);
  contentEl.addEventListener("mouseleave", () => { if (!dragging) endSkim(true); });
  timelineEl.addEventListener("wheel", (e) => {
    e.preventDefault();
    if (e.ctrlKey) { setPps(pps() * (e.deltaY < 0 ? 1.25 : 0.8), e.clientX); return; }
    timelineEl.scrollLeft += Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
  }, { passive: false });
  timelineEl.addEventListener("scroll", onTimelineScroll, { passive: true });
  window.addEventListener("resize", () => { layout(); redraw(); });

  $("play").addEventListener("click", togglePlay);
  $("split").onclick = splitAtPlayhead;
  $("del-left").onclick = () => cutSide("left");
  $("del-right").onclick = () => cutSide("right");
  $("delete").onclick = deleteSelection;
  $("marker").onclick = toggleMarker;
  $("undo").onclick = undo;
  $("redo").onclick = redo;
  $("render").onclick = doRender;
  $("snap").onclick = toggleSnap;
  $("skim").onclick = toggleSkim;
  $("tool-btn").onclick = () => { $("tool-menu").hidden = !$("tool-menu").hidden; };
  document.querySelectorAll("[data-tool]").forEach((b) => { b.onclick = () => setTool(b.dataset.tool); });
  document.addEventListener("mousedown", (e) => { if (!e.target.closest(".tool-switch")) $("tool-menu").hidden = true; });
  $("zoom-in").onclick = zoomIn;
  $("zoom-out").onclick = zoomOut;
  $("zoom-fit").onclick = zoomFit;
  $("auto-cut").onclick = autoCut;

  $("skip").addEventListener("change", (e) => { state.skip = e.target.checked; invalidatePreview(); scheduleSave(); });
  // Padding lives in the cut points. While the edit is still the untouched
  // pause analysis, the slider re-applies it live; after manual cuts it only
  // affects the next Remove pauses, so hand edits are never thrown away.
  $("pad").addEventListener("input", (e) => {
    state.padSec = parseInt(e.target.value, 10) / 1000;
    $("pad-val").textContent = e.target.value + " ms";
    scheduleSave();
    if (state.autoRaw && histIndex === state.autoHist) {
      state.segments = withPadding(state.autoRaw, state.padSec);
      history[histIndex] = snapshot();
      state.selected.clear();
      redraw(); invalidatePreview();
      $("analysis-status").textContent = "Breathing room updated.";
    } else {
      $("analysis-status").textContent = "Breathing room applies to the next Remove pauses. Your manual cuts are kept.";
    }
  });
  $("gain").addEventListener("input", (e) => setGain(parseFloat(e.target.value)));
  $("normalize").addEventListener("change", (e) => { state.normalize = e.target.checked; scheduleSave(); });
  $("render-name").addEventListener("input", () => { scheduleSave(); updateDestination(); });

  // Keep shortcuts live after clicking controls (CapCut never traps focus).
  document.addEventListener("click", (e) => { const b = e.target.closest("button"); if (b && !b.closest("dialog")) b.blur(); });
  document.addEventListener("change", (e) => { if (e.target.matches("input[type=range], input[type=checkbox], select")) e.target.blur(); });
  window.addEventListener("focus", loadClips);
  document.addEventListener("keydown", onKey);
  // Closing a dialog returns focus to its button; drop it so no ring lingers.
  document.querySelectorAll("dialog").forEach((d) => d.addEventListener("close", () => document.activeElement?.blur()));
}

function wireTimelineSize() {
  const workspace = document.querySelector(".workspace");
  function sizeTimeline(value) {
    const percent = clamp(Number(value), 28, 70);
    workspace.dataset.timeline = percent;
    workspace.style.setProperty("--timeline-share", `${percent}fr`);
    workspace.style.setProperty("--player-share", `${100 - percent}fr`);
    layout(); redraw();
  }
  $("zoom-slider").oninput = (e) => {
    const lo = Math.log(minPps()), hi = Math.log(maxPps());
    setPps(Math.exp(lo + (hi - lo) * Number(e.target.value) / 100));
  };
  $("wave-height").oninput = (e) => {
    state.waveH = Number(e.target.value);
    $("wave-height-val").textContent = `${state.waveH} px`;
    layout(); redraw();
  };
  $("wave-scale").oninput = (e) => { waveScale = Number(e.target.value); drawClips(); };
  const divider = $("timeline-resize");
  divider.onpointerdown = (e) => {
    divider.setPointerCapture(e.pointerId);
    divider.onpointermove = (move) => {
      const bounds = workspace.getBoundingClientRect();
      sizeTimeline((bounds.bottom - move.clientY) / bounds.height * 100);
    };
    divider.onpointerup = () => { divider.onpointermove = null; };
    divider.onpointercancel = () => { divider.onpointermove = null; };
  };
  divider.onkeydown = (e) => {
    if (["ArrowUp", "ArrowDown"].includes(e.key)) {
      e.preventDefault(); e.stopPropagation();
      sizeTimeline(Number(workspace.dataset.timeline || 43) + (e.key === "ArrowUp" ? 3 : -3));
    }
  };
  new ResizeObserver(() => { layout(); redraw(); }).observe(timelineEl);
}

// ---- export ---------------------------------------------------------------
function exportSequence() {
  const seq = [];
  if (state.hook) seq.push({ kind: "file", path: state.hook.path, role: "hook", vol: state.hook.vol || 0 });
  seq.push({ kind: "edit" });
  for (const x of state.extras) seq.push({ kind: "file", path: x.path, role: "clip" });
  return seq;
}
function updateExportInfo() {
  const parts = [];
  if (state.hook) parts.push(`hook ${fmt(hookLen())}`);
  parts.push(`edit ${fmt(keptTotal())}`);
  if (state.extras.length) parts.push(`${state.extras.length} clip${state.extras.length > 1 ? "s" : ""} ${fmt(state.extras.reduce((n, x) => n + x.duration, 0))}`);
  $("export-summary").textContent = `${tc(finalSeconds())}  (${parts.join(" + ")})`;
  $("export-estimate").textContent = state.exportSpeed
    ? `about ${fmt(finalSeconds() / state.exportSpeed)} (from your last export)`
    : "shown once export starts";
}

async function doRender() {
  openExport();
  if ($("render").disabled) return;
  const btn = $("render"), status = $("status");
  const name = $("render-name").value.trim();
  if (!name) {
    status.className = "status err";
    status.textContent = "Give the video a name first.";
    $("render-name").focus();
    return;
  }
  btn.disabled = true;
  $("reveal").hidden = true;
  showBar(0);
  status.className = "status work";
  status.textContent = "Starting export…";
  try {
    const res = await fetch("/render", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(exportBody(name, false)),
    });
    let data = await res.json();
    if (res.status === 409 && data.exists) {
      if (!confirm(`A video named "${name}.mp4" already exists here:\n${data.output}\n\nReplace it?`)) {
        status.className = "status"; status.textContent = "Not exported. Choose another name or folder.";
        btn.disabled = false; hideBar(); return;
      }
      const again = await fetch("/render", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(exportBody(name, true)) });
      data = await again.json();
      if (!again.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Export failed");
    } else if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Export failed");
  } catch (err) {
    status.className = "status err";
    status.textContent = "Error: " + err.message;
    btn.disabled = false;
    hideBar();
    return;
  }
  pollRender();
}
function exportBody(name, overwrite) {
  return {
    segments: exportClips(), gain_db: state.gainDb, normalize: state.normalize, name,
    sequence: exportSequence(), folder: state.exportFolder || "", overwrite,
    overlays: state.overlays.map((o) => ({ path: o.path, src: o.src, at: overlayStart(o), dur: o.dur, in: o.in || 0, vol: o.vol || 0 })),
  };
}
// Kept clips with their audio settings; neighbours with identical settings and
// no fades between them are joined so the export makes as few cuts as possible.
function exportClips() {
  const out = [];
  for (const it of keptList()) {
    const s = state.segments[it.idx];
    const clip = { start: it.start, end: it.end, kept: true, vol: s.vol || 0, fin: s.fin || 0, fout: s.fout || 0 };
    const prev = out[out.length - 1];
    if (prev && Math.abs(prev.end - clip.start) < 1e-6 && prev.vol === clip.vol && !prev.fout && !clip.fin) prev.end = clip.end, prev.fout = clip.fout;
    else out.push(clip);
  }
  return out;
}
function updateDestination() {
  const name = $("render-name").value.trim() || "video";
  $("export-dest").textContent = state.exportFolder ? `${state.exportFolder}\\${name}.mp4` : `${state.rendersFolder || "exports"}\\${name}.mp4`;
  $("export-dest").title = $("export-dest").textContent;
  $("dest-default").hidden = !state.exportFolder;
}
async function chooseDestination() {
  $("dest-change").disabled = true;
  try {
    const d = await (await fetch(`/pick-folder?start=${encodeURIComponent(state.exportFolder || "")}`, { method: "POST" })).json();
    if (d.path) { state.exportFolder = d.path; scheduleSave(); }
  } finally { $("dest-change").disabled = false; updateDestination(); }
}
async function cancelExport() {
  $("render-cancel").disabled = true;
  $("status").textContent = "Cancelling…";
  await fetch("/render-cancel", { method: "POST" }).catch(() => {});
}

function pollRender() {
  const status = $("status");
  $("render-cancel").hidden = false;
  $("render-cancel").disabled = false;
  const timer = setInterval(async () => {
    let s;
    try { s = await (await fetch("/render-status")).json(); } catch { return; }
    showBar(s.percent);
    if (!s.done) {
      const left = s.eta_seconds != null ? s.eta_seconds
        : (s.estimate_speed && s.kept_seconds ? Math.max(0, s.kept_seconds / s.estimate_speed - s.elapsed_seconds) : null);
      $("render-left").textContent = left != null ? `about ${fmt(left)} left` : "estimating time…";
      const doneAt = left != null ? new Date(Date.now() + left * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : null;
      status.className = "status work";
      status.textContent = `${capitalize(s.phase)} · elapsed ${fmt(s.elapsed_seconds)}` +
        (s.speed ? ` · ${s.speed.toFixed(1)}x real time` : "") + (doneAt ? ` · done around ${doneAt}` : "");
      return;
    }
    clearInterval(timer);
    $("render").disabled = false;
    $("render-cancel").hidden = true;
    if (s.cancelled) {
      status.className = "status";
      status.textContent = "Export cancelled. Nothing was overwritten.";
      hideBar();
    } else if (s.error) {
      status.className = "status err";
      status.textContent = "Error: " + s.error;
      hideBar();
    } else {
      showBar(100);
      $("render-left").textContent = `done in ${fmt(s.elapsed_seconds)}`;
      status.className = "status ok";
      status.textContent = `Exported ${tc(s.kept_seconds)} of video in ${fmt(s.elapsed_seconds)}. Saved to ${s.output}`;
      $("reveal").hidden = false;
      if (s.estimate_speed) state.exportSpeed = s.estimate_speed;
      updateExportInfo();
    }
  }, 400);
}

function showBar(p) {
  $("export-label").textContent = p < 100 ? `Exporting ${Math.round(p)}%` : "Export";
  $("render-bar").setAttribute("aria-valuenow", String(p));
  $("render-bar").style.display = "block";
  $("render-big").hidden = false;
  $("render-pct").textContent = `${Math.round(p)}%`;
  $("render-fill").style.width = clamp(p, 0, 100) + "%";
}
function hideBar() { $("render-bar").style.display = "none"; $("render-big").hidden = true; $("export-label").textContent = "Export"; }
function capitalize(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : "Exporting"; }
function openExport() { updateExportInfo(); updateDestination(); if (!$("export-dialog").open) $("export-dialog").showModal(); }

// ---- util -----------------------------------------------------------------
function fmt(secs) {
  secs = Math.max(0, Math.round(secs || 0));
  const h = Math.floor(secs / 3600), m = Math.floor(secs / 60) % 60, s = secs % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}
// CapCut timecode HH:MM:SS:FF
function tc(secs) {
  const fps = Math.round(state.fps || 30);
  const frames = Math.max(0, Math.floor((secs || 0) * fps + 1e-6));
  const f = frames % fps, s = Math.floor(frames / fps);
  const p2 = (n) => String(n).padStart(2, "0");
  return `${p2(Math.floor(s / 3600))}:${p2(Math.floor(s / 60) % 60)}:${p2(s % 60)}:${p2(f)}`;
}

async function autoCut() {
  pause();
  const btn = $("auto-cut"), label = $("analysis-status");
  btn.disabled = true;
  label.textContent = "Analyzing main audio…";
  try {
    const res = await fetch("/auto-cut", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ min_pause: Number($("pause-length").value),
        threshold_db: $("silence-db").value === "auto" ? null : Number($("silence-db").value) }) });
    const data = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check the analysis settings.");
    state.segments = withPadding(data.segments, state.padSec);
    commit();
    state.autoRaw = data.segments;
    state.autoHist = histIndex;
    const cuts = state.segments.filter((s) => !s.kept);
    label.textContent = `${cuts.length} pauses removed · ${fmt(state.duration - keptTotal())} saved. Ctrl+Z restores the previous edit.`;
  } catch (e) { label.textContent = e.message; }
  finally { btn.disabled = false; }
}

// ---- autosave (CapCut-style drafts) -------------------------------------------
// Every change is written to <video>.studio.json next to the recording within
// half a second, so a crash or power cut loses nothing. Reopening the same
// video restores the edit, hook, appended clips, markers and settings.
let saveTimer = null, saveReady = false;
function collectEdit() {
  return {
    segments: state.segments,
    hook: state.hook && { path: state.hook.path, label: state.hook.label, duration: state.hook.duration, url: state.hook.url },
    extras: state.extras, markers: state.markers, overlays: state.overlays,
    padSec: state.padSec, gainDb: state.gainDb, normalize: state.normalize, skip: state.skip,
    autoRaw: state.autoRaw, untouched: histIndex === state.autoHist,
    renderName: $("render-name").value, exportFolder: state.exportFolder || "", savedAt: Date.now(),
  };
}
function scheduleSave() {
  if (!saveReady) return;
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveNow, 500);
}
async function saveNow() {
  clearTimeout(saveTimer);
  if (readOnly) return;
  const edit = collectEdit();
  try {
    const res = await fetch("/save", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ edit, tab: TAB }) });
    if (res.status === 409) { becomeReadOnly(); return; }
    if (!res.ok) throw new Error();
    showSaved(edit.savedAt, "Auto saved");
  } catch { $("save-status").textContent = "Not saved yet: retrying"; scheduleSave(); }
}
function showSaved(at, label) {
  const time = new Date(at || Date.now()).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  $("save-status").textContent = `${label} ${time}`;
}
function restoreSaved(saved) {
  state.segments = saved.segments.map((s) => ({ ...s }));
  state.extras = saved.extras || [];
  state.markers = saved.markers || [];
  state.overlays = saved.overlays || [];
  if (saved.autoRaw) state.autoRaw = saved.autoRaw;
  if (typeof saved.padSec === "number") {
    state.padSec = saved.padSec;
    $("pad").value = Math.round(saved.padSec * 1000);
    $("pad-val").textContent = `${Math.round(saved.padSec * 1000)} ms`;
  }
  if (typeof saved.gainDb === "number") setGain(saved.gainDb);
  state.normalize = !!saved.normalize; $("normalize").checked = state.normalize;
  if (saved.skip === false) { state.skip = false; $("skip").checked = false; }
  if (saved.renderName) $("render-name").value = saved.renderName;
  if (saved.exportFolder) state.exportFolder = saved.exportFolder;
  bump();
}
// The hook file may have been moved or deleted since the last session.
async function restoreHook(hook) {
  try {
    const info = await clipInfo(hook.path);
    state.hook = { ...info, peaks: [], film: null };
    history[histIndex] = snapshot();
    syncHookMedia();
    redraw();
    loadHookMedia(state.hook);
  } catch { $("analysis-status").textContent = `Your hook ${hook.label} was not found, so it was left out.`; }
}
window.addEventListener("beforeunload", () => {
  if (!saveTimer) return;
  navigator.sendBeacon("/save", new Blob([JSON.stringify({ edit: collectEdit() })], { type: "application/json" }));
});

// Edits apply to live playback at once: the engine re-plans the next cut.
function invalidatePreview() { cancelSwap(); playback.prepared = null; }
function restoreSource() { pause(); }



// ---- overlay track: motion graphics over the edit -----------------------------
// An overlay is pinned to the SOURCE time of the words it explains (o.src), so
// it moves with them when cuts change earlier in the video. It covers the
// picture for o.dur seconds of the cut edit; its own sound (SFX) mixes in at o.vol.
const OV_H = 30;
const overlayVideo = $("overlay-video");
function overlayStart(o) { return sourceToEdited(o.src); }          // edit seconds
function overlayAt(ed) {
  for (const o of state.overlays) { const a = overlayStart(o); if (ed >= a - 1e-6 && ed < a + o.dur) return o; }
  return null;
}
function drawOverlays() {
  let box = $("overlays");
  if (!box) { box = document.createElement("div"); box.id = "overlays"; box.className = "overlays"; contentEl.appendChild(box); }
  box.innerHTML = "";
  const H = hookLen();
  for (const o of state.overlays) {
    const el = document.createElement("div");
    el.className = "ov" + (o.id === state.selOverlay ? " selected" : "");
    const x0 = xOf(H + overlayStart(o)), x1 = xOf(H + overlayStart(o) + o.dur);
    el.style.left = x0 + "px";
    el.style.width = Math.max(4, x1 - x0) + "px";
    el.dataset.id = o.id;
    el.title = `${o.label}\n${tc(overlayStart(o))} · ${o.dur.toFixed(1)} s · drag to move, drag the right edge to trim, Delete removes`;
    el.innerHTML = '<span class="ov-chip">✦</span><span class="ov-name"></span><div class="ov-edge"></div>';
    el.querySelector(".ov-name").textContent = o.label;
    el.addEventListener("pointerdown", onOverlayDown);
    box.appendChild(el);
  }
  $("overlay-header").classList.toggle("empty", !state.overlays.length);
}
function onOverlayDown(e) {
  if (e.button !== 0) return;
  e.stopPropagation(); e.preventDefault();
  const el = e.currentTarget, o = state.overlays.find((x) => x.id === el.dataset.id);
  if (!o) return;
  state.selOverlay = o.id; state.selected.clear(); refreshSelection();
  const trim = e.target.classList.contains("ov-edge");
  const x0 = e.clientX, start0 = overlayStart(o), dur0 = o.dur, max = keptTotal();
  let moved = false;
  dragging = true;
  const move = (ev) => {
    const d = (ev.clientX - x0) / pps();
    if (Math.abs(ev.clientX - x0) > 2) moved = true;
    if (trim) o.dur = clamp(dur0 + d, 0.2, Math.max(0.2, (o.fileDur || dur0 + 600) - (o.in || 0)));
    else o.src = editedToSource(clamp(start0 + d, 0, Math.max(0, max - 0.1)));
    drawOverlays();
  };
  const up = () => {
    dragging = false;
    window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
    if (moved) { pushHistory(); redraw(); } else { seekT(hookLen() + overlayStart(o)); drawOverlays(); }
  };
  window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  drawOverlays();
}
function removeOverlay(id) {
  const n = state.overlays.length;
  state.overlays = state.overlays.filter((o) => o.id !== id);
  if (state.selOverlay === id) state.selOverlay = null;
  if (state.overlays.length !== n) commit();
}
async function addOverlay({ path, at, src, dur, label, vol, in: inSec }) {
  const info = await clipInfo(path);
  const offset = Math.max(0, inSec || 0);
  const o = {
    id: "ov" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
    path: info.path, url: info.url, label: label || info.label.split("/").pop(),
    src: src != null ? src : editedToSource(clamp(at || 0, 0, keptTotal())),
    dur: Math.min(dur || info.duration - offset, info.duration - offset), in: offset,
    vol: vol || 0, fileDur: info.duration,
  };
  state.overlays.push(o);
  state.overlays.sort((a, b) => a.src - b.src);
  return o;
}
function syncOverlayVideo() {
  const ed = playheadT() - hookLen();
  const o = playback.zone === "main" && ed >= 0 ? overlayAt(ed) : null;
  if (!o) {
    if (!overlayVideo.hidden) { overlayVideo.pause(); overlayVideo.hidden = true; }
    return;
  }
  if (overlayVideo.dataset.path !== o.path) { overlayVideo.dataset.path = o.path; overlayVideo.src = o.url; }
  overlayVideo.hidden = false;
  overlayVideo.volume = clamp(dbToGain(o.vol), 0, 1);
  const want = (o.in || 0) + (ed - overlayStart(o));
  const playing = playback.playing && !playback.reverse;
  if (overlayVideo.readyState >= 1 && !overlayVideo.seeking && Math.abs(overlayVideo.currentTime - want) > (playing ? 0.25 : 0.02))
    overlayVideo.currentTime = want;
  overlayVideo.playbackRate = state.playRate || 1;
  if (playing && overlayVideo.paused) overlayVideo.play().catch(() => {});
  if (!playing && !overlayVideo.paused) overlayVideo.pause();
}

// ---- Claude: Send to Claude, and edits Claude makes through the Studio API ----
function wireClaude() {
  const dlg = $("claude-dialog");
  $("claude-open").onclick = () => {
    $("claude-status").textContent = state.markers.length
      ? `${state.markers.length} marker${state.markers.length > 1 ? "s" : ""} on the timeline (M adds one).`
      : "No markers yet: press M on the timeline where you want motion graphics, or send the full video.";
    dlg.showModal();
  };
  $("claude-cancel").onclick = () => dlg.close();
  $("claude-send").onclick = async () => {
    const mode = document.querySelector('input[name="claude-mode"]:checked').value;
    $("claude-send").disabled = true;
    $("claude-status").textContent = "Preparing transcript and frames…";
    try {
      await saveNow();
      const res = await fetch("/claude/handoff", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode, note: $("claude-note").value.trim() }) });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || "Failed");
      $("claude-status").textContent = `Ready (${d.frames} frames). Now tell Claude in chat, e.g. "check the Studio".`;
    } catch (e) { $("claude-status").textContent = `Could not prepare it: ${e.message}`; }
    finally { $("claude-send").disabled = false; }
  };
}
async function applyClaudeOp(op) {
  const H = hookLen();
  const mark = (ranges, kept) => {
    let secs = 0;
    for (const [a, b] of ranges) {
      if (!(b > a)) continue;
      splitSourceAt(a); splitSourceAt(b);
      for (const s of state.segments) if (s.start >= a - 1e-6 && s.end <= b + 1e-6 && s.kept !== kept) { s.kept = kept; secs += s.end - s.start; }
    }
    return secs;
  };
  switch (op.type) {
    case "cut": return { removed_seconds: +mark(op.ranges || [], false).toFixed(3) };
    case "restore": return { restored_seconds: +mark(op.ranges || [], true).toFixed(3) };
    case "overlay_add": { const o = await addOverlay(op); return { id: o.id, at: +overlayStart(o).toFixed(3), dur: o.dur }; }
    case "overlay_update": {
      const o = state.overlays.find((x) => x.id === op.id);
      if (!o) throw new Error(`No overlay ${op.id}`);
      if (op.at != null) o.src = editedToSource(clamp(op.at, 0, keptTotal()));
      if (op.src != null) o.src = op.src;
      for (const k of ["dur", "vol", "in", "label"]) if (op[k] != null) o[k] = op[k];
      return { id: o.id, at: +overlayStart(o).toFixed(3), dur: o.dur };
    }
    case "overlay_remove": { const n = state.overlays.length; state.overlays = state.overlays.filter((o) => o.id !== op.id); return { removed: n - state.overlays.length }; }
    case "markers_clear": { const n = state.markers.length; state.markers = []; return { cleared: n }; }
    case "seek": { goTo(H + clamp(op.at || 0, 0, keptTotal())); return { at: op.at }; }
    default: throw new Error(`Unknown operation ${op.type}`);
  }
}
function watchClaudeOps() {
  let busy = false;
  // Tick from a Worker: Chrome throttles a background tab's own timers to once a minute, but not a worker's,
  // so Claude's edits still land while the Studio tab is hidden.
  const every = (fn, ms) => {
    try {
      const w = new Worker(URL.createObjectURL(new Blob([`setInterval(() => postMessage(0), ${ms})`], { type: "text/javascript" })));
      w.onmessage = fn;
    } catch { setInterval(fn, ms); }
  };
  every(async () => {
    if (busy || !saveReady || readOnly) return;
    busy = true;
    try {
      const { batches, read_only } = await (await fetch(`/api/ops/pending?tab=${encodeURIComponent(TAB)}`, { cache: "no-store" })).json();
      if (read_only) { becomeReadOnly(); return; }
      for (const b of batches) {
        const results = [];
        let changed = false;
        for (const op of b.ops) {
          try { results.push({ ok: true, ...(await applyClaudeOp(op)) }); if (op.type !== "seek") changed = true; }
          catch (e) { results.push({ ok: false, error: e.message }); }
        }
        if (changed) { pause(); commit(); await saveNow(); $("save-status").textContent += " · edited by Claude"; }
        await fetch("/api/ops/done", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ batch: b.batch, results }) });
      }
    } catch { /* Studio restarting */ }
    finally { busy = false; }
  }, 700);
}

boot().catch((e) => { openExport(); $("status").textContent = `Could not load editor: ${e.message}`; });
