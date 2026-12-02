// Stress test for Q / W / Ctrl+B / Delete at random playhead positions.
// Every key either cuts or (only in the documented edge cases) does nothing,
// and the cut list stays valid after every edit. Undo returns to the start.
// Start: python editor/app.py footage/videop-synced.mp4 --no-open --port 8017
import puppeteer from '../scripts/node_modules/puppeteer/lib/esm/puppeteer/puppeteer.js';
import assert from 'node:assert/strict';

const browser = await puppeteer.launch({headless: true});
try {
  const page = await browser.newPage();
  await page.setViewport({width: 1440, height: 900});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(process.env.EDITOR_URL || 'http://127.0.0.1:8017');
  await page.waitForFunction(() => typeof state !== 'undefined' && state.duration > 0 && keptTotal() > 0);
  const result = await page.evaluate(() => {
    let seed = 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const valid = () => {
      const s = state.segments;
      if (Math.abs(s[0].start) > 1e-9 || Math.abs(s[s.length - 1].end - state.duration) > 1e-6) return 'does not span the source';
      for (let i = 0; i < s.length; i++) {
        if (!(s[i].end > s[i].start)) return `empty segment ${i}`;
        if (i && Math.abs(s[i].start - s[i - 1].end) > 1e-9) return `gap/overlap at ${i}`;
      }
      if (Math.abs(effectiveKept().reduce((n, [a, b]) => n + b - a, 0) - keptTotal()) > 1e-6) return 'export length differs from timeline';
      return null;
    };
    const start = JSON.stringify(state.segments), startHist = histIndex;
    const tol = 0.5 / state.fps;
    const stats = {q: 0, w: 0, split: 0, del: 0, noop: 0};
    for (let n = 0; n < 300 && keptTotal() > 2; n++) {
      const T = rnd() * keptTotal();
      seekT(T);
      const clip = mainClipAtPlayhead();
      const before = keptTotal(), segs = state.segments.length;
      const op = ['q', 'w', 'split', 'del'][Math.floor(rnd() * 4)];
      const off = T - clip.edStart;
      if (op === 'q') cutSide('left');
      else if (op === 'w') cutSide('right');
      else if (op === 'split') splitAtPlayhead();
      else { state.selected.clear(); deleteSelection(); }
      const bad = valid();
      if (bad) return {fail: `${op} at ${T}: ${bad}`};
      const changed = keptTotal() < before - 1e-9 || state.segments.length !== segs;
      // Allowed no-ops: Q on a clip's first frame, W / split on its last frame.
      const allowedNoop = (op === 'q' && off <= tol) || ((op === 'w' || op === 'split') && clip.edEnd - T <= tol) || (op === 'split' && off <= tol);
      if (!changed && !allowedNoop) return {fail: `${op} did nothing at ${T} (offset ${off}, clip ${clip.edEnd - clip.edStart})`};
      if (changed) stats[op]++; else stats.noop++;
      if (changed) {
        const snap = JSON.stringify(history[histIndex - 1].segments);
        undo();
        if (JSON.stringify(state.segments) !== snap) return {fail: `undo after ${op} did not restore`};
      }
    }
    while (histIndex > startHist) undo();
    return {stats, restored: JSON.stringify(state.segments) === start, hist: histIndex};
  });
  assert.ok(!result.fail, result.fail);
  assert.ok(result.restored, 'undo restores the original cut list');
  if (errors.length) throw new Error(errors.join('\n'));
  console.log(JSON.stringify(result));
} finally { await browser.close(); }
