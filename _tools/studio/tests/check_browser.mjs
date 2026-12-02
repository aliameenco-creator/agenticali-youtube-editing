// Browser smoke test for the Studio: CapCut controls, hook, progress, layout.
// Start: python editor/app.py footage/videop-synced.mp4 --no-open --port 8017
// Run:   node editor/check_browser.mjs
import puppeteer from '../scripts/node_modules/puppeteer/lib/esm/puppeteer/puppeteer.js';
import assert from 'node:assert/strict';
import fs from 'node:fs';

// The test edits and autosaves. Point it at a copy of a video, never your real
// project, and pass that copy's save file so each run starts clean.
if (process.env.EDITOR_SAVE_FILE) fs.rmSync(process.env.EDITOR_SAVE_FILE, {force: true});

const browser = await puppeteer.launch({headless: true});
const press = async (page, combo) => {
  const parts = combo.split('+'), key = parts.pop();
  for (const m of parts) await page.keyboard.down(m);
  await page.keyboard.press(key);
  for (const m of parts.reverse()) await page.keyboard.up(m);
};
try {
  const page = await browser.newPage();
  await page.setViewport({width: 1440, height: 1000});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(process.env.EDITOR_URL || 'http://127.0.0.1:8017');
  await page.waitForFunction(() => typeof state !== 'undefined' && state.duration > 0 && keptTotal() > 0);
  await page.waitForFunction(() => state.peaks.length > 0 && state.film, {timeout: 60000});
  const segs = () => page.evaluate(() => state.segments.length);
  const kept = () => page.evaluate(() => keptTotal());

  // Ctrl+B splits at the playhead; Ctrl+Z / Ctrl+Shift+Z undo and redo.
  await page.evaluate(() => { const c = keptList().find(k => k.end - k.start > .5); seekT(hookLen() + (c.edStart + c.edEnd) / 2); });
  const before = await segs();
  await press(page, 'Control+KeyB');
  assert.equal(await segs(), before + 1, 'Ctrl+B split');
  await press(page, 'Control+KeyZ');
  assert.equal(await segs(), before, 'Ctrl+Z undo');
  await press(page, 'Control+Shift+KeyZ');
  assert.equal(await segs(), before + 1, 'Ctrl+Shift+Z redo');
  await press(page, 'Control+KeyZ');

  // Q deletes left of the playhead, W deletes right.
  const k0 = await kept();
  await press(page, 'KeyQ');
  assert.ok(await kept() < k0, 'Q trims');
  await press(page, 'Control+KeyZ');
  await press(page, 'KeyW');
  assert.ok(await kept() < k0, 'W trims');
  await press(page, 'Control+KeyZ');
  assert.ok(Math.abs(await kept() - k0) < 1e-6);

  // Click a clip to select it (white outline), Delete removes it.
  // click the middle of a clip that is away from the playhead line
  const target = await page.evaluate(() => {
    const ph = playheadEl.getBoundingClientRect().x;
    const el = [...document.querySelectorAll('.seg')].find(s => { const r = s.getBoundingClientRect(); return r.width > 30 && Math.abs(r.x + r.width / 2 - ph) > 20; });
    const r = el.getBoundingClientRect();
    return {x: r.x + r.width / 2, y: r.y + r.height / 2};
  });
  await page.mouse.click(target.x, target.y);
  assert.equal(await page.$$eval('.seg.selected', els => els.length), 1, 'click selects');
  // Selecting a clip opens its Audio panel on the right (CapCut).
  assert.equal(await page.$eval('#clip-panel', el => el.hidden), false, 'clip panel shows on select');
  assert.equal(await page.$eval('#project-panel', el => el.hidden), true);
  await page.$eval('#clip-vol', el => { el.value = -6; el.dispatchEvent(new Event('input')); el.dispatchEvent(new Event('change')); });
  await page.$eval('#clip-fout', el => { el.value = 0.2; el.dispatchEvent(new Event('input')); el.dispatchEvent(new Event('change')); });
  const audioSet = await page.evaluate(() => { const k = [...state.selected][0]; return {vol: state.segments[k].vol, fout: state.segments[k].fout, exported: exportClips().some(c => c.vol === -6 && c.fout === 0.2)}; });
  assert.deepEqual(audioSet, {vol: -6, fout: 0.2, exported: true}, 'clip volume and fade apply and export');
  await press(page, 'Control+KeyZ');
  await press(page, 'Control+KeyZ');
  assert.equal(await page.evaluate(() => state.segments.some(sg => sg.vol || sg.fout)), false, 'undo clears clip audio changes');
  await page.mouse.click(target.x, target.y);
  await press(page, 'Delete');
  assert.ok(await kept() < k0, 'Delete removes the selected clip');
  await press(page, 'Control+KeyZ');

  // I / O range + Backspace cuts the range.
  await page.evaluate(() => seekT(1));
  await press(page, 'KeyI');
  await page.evaluate(() => seekT(3));
  await press(page, 'KeyO');
  assert.deepEqual(await page.evaluate(() => [state.range.a, state.range.b].map(n => Math.round(n))), [1, 3]);
  await press(page, 'Backspace');
  assert.ok(Math.abs((k0 - await kept()) - 2) < .15, 'range cut removes ~2 s');
  await press(page, 'Control+KeyZ');

  // Markers, tools, toggles, zoom.
  await press(page, 'KeyM');
  assert.equal(await page.evaluate(() => state.markers.length), 1);
  await press(page, 'KeyB');
  assert.equal(await page.evaluate(() => state.tool), 'split');
  await press(page, 'KeyA');
  assert.equal(await page.evaluate(() => state.tool), 'select');
  await press(page, 'KeyN');
  assert.equal(await page.evaluate(() => state.snap), false);
  await press(page, 'KeyN');
  await press(page, 'KeyS');
  assert.equal(await page.evaluate(() => state.skim), true);
  await press(page, 'KeyS');
  await press(page, 'Control+Equal');
  assert.ok(await page.evaluate(() => zoomRatio() > 1.2), 'Ctrl+= zooms');
  await press(page, 'Shift+KeyZ');
  assert.ok(await page.evaluate(() => Math.abs(zoomRatio() - 1) < 1e-6), 'Shift+Z fits');
  await press(page, 'Home');
  assert.ok(await page.evaluate(() => playheadT() < .05));
  await press(page, 'ArrowDown');
  assert.ok(await page.evaluate(() => playheadT() > 0), 'Down jumps to next cut');

  // Q then W back to back, and W on a clip's first frame: both always cut.
  // The timeline scale never changes because of a cut (no shrinking).
  await press(page, 'Shift+KeyZ');
  await page.evaluate(() => { const c = keptList().find(k => k.end - k.start > 1); seekT(hookLen() + c.edStart + .4); });
  const scale0 = await page.evaluate(() => pps());
  const q0 = await kept();
  await press(page, 'KeyQ');
  const q1 = await kept();
  assert.ok(q0 - q1 > .35, 'Q cuts');
  assert.ok(await page.evaluate(() => { const c = mainClipAtPlayhead(); return c && Math.abs(playheadT() - hookLen() - c.edStart) < 1e-6; }), 'playhead sits on the join after Q');
  await press(page, 'KeyW');
  assert.ok(await kept() < q1 - .05, 'W right after Q cuts (playhead on a clip start)');
  assert.equal(await page.evaluate(() => pps()), scale0, 'cutting never rescales the timeline');
  await press(page, 'ArrowDown');
  const w0 = await kept();
  await press(page, 'KeyW');
  assert.ok(await kept() < w0, 'W after Down (on a cut point) cuts');
  for (let i = 0; i < 3; i++) await press(page, 'Control+KeyZ');
  assert.ok(Math.abs(await kept() - k0) < 1e-6, 'undo restores everything');

  // Every clip edge is a real cut point: playing from a clip start plays that clip.
  assert.ok(await page.evaluate(() => JSON.stringify(effectiveKept().reduce((n, [a, b]) => n + b - a, 0).toFixed(6)) === JSON.stringify(keptTotal().toFixed(6))));

  // Grab the playhead line in the empty area above the track and drag it.
  await page.evaluate(() => { setPps(pps() * 4); seekT(hookLen() + 1); scrollPlayheadIntoView(playheadT()); });
  const frames = () => page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  await frames();   // the playhead is drawn on the next frame after a seek
  const line = await page.evaluate(() => { const r = playheadEl.getBoundingClientRect(); return { x: r.x, y: r.y + 60 }; });
  assert.ok(await page.evaluate(({x, y}) => !!document.elementFromPoint(x, y).closest('.playhead'), line), 'playhead line is grabbable');
  const t0 = await page.evaluate(() => playheadT());
  await page.mouse.move(line.x, line.y);
  await page.mouse.down();
  await page.mouse.move(line.x + 150, line.y, {steps: 6});
  await page.mouse.up();
  const t1 = await page.evaluate(() => playheadT());
  assert.ok(Math.abs((t1 - t0) * await page.evaluate(() => pps()) - 150) < 12, `dragging the line moves the playhead (${t0} -> ${t1})`);

  // Dragging to the right end of the timeline auto-scrolls it.
  const tl = await page.$eval('#timeline', el => { const r = el.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width }; });
  const s0 = await page.$eval('#timeline', el => el.scrollLeft);
  await frames();
  const ph = await page.evaluate(() => { const r = playheadEl.getBoundingClientRect(); return { x: r.x, y: r.y + 60 }; });
  await page.mouse.move(ph.x, ph.y);
  await page.mouse.down();
  await page.mouse.move(tl.x + tl.w - 5, ph.y, {steps: 5});
  await new Promise(r => setTimeout(r, 600));
  await page.mouse.up();
  assert.ok(await page.$eval('#timeline', el => el.scrollLeft) > s0 + 50, 'auto-scroll while dragging');

  // Clip edges use the CapCut trim cursor and trimming holds the playhead.
  await press(page, 'Shift+KeyZ');
  const edgeInfo = await page.evaluate(() => {
    const c = keptList().find(k => k.end - k.start > 1.5);
    setPps(Math.max(pps(), 120 / (c.end - c.start)));
    timelineEl.scrollLeft = xOf(hookLen() + c.edStart) - 100;
    seekT(hookLen() + c.edEnd + .3);
    drawTimelineOnly();
    const el = document.querySelector(`.seg[data-key="${c.idx}"] .edge.right`);
    const r = el.getBoundingClientRect();
    return { x: r.x + 3, y: r.y + r.height / 2, cursor: getComputedStyle(el).cursor };
  });
  assert.match(edgeInfo.cursor, /svg/, 'edge uses the CapCut trim cursor');
  const hold = await page.evaluate(() => playheadT());
  const e0 = await kept();
  await page.mouse.move(edgeInfo.x, edgeInfo.y);
  await page.mouse.down();
  await page.mouse.move(edgeInfo.x - 8, edgeInfo.y, {steps: 4});
  await page.mouse.up();
  assert.ok(await kept() < e0, 'dragging a right edge trims');
  const held = await page.evaluate(() => playheadT());
  assert.ok(Math.abs(held - hold) < 1e-4, `playhead holds its place while trimming (${hold} -> ${held}, proxy ${await page.evaluate(() => playback.mediaUrl)})`);
  await press(page, 'Control+KeyZ');
  assert.ok(Math.abs(await kept() - k0) < 1e-6);

  // Hook: pick clips/intro.mp4 from the library; it sits at the front.
  await page.waitForSelector('.lib-card .hook-pick');
  await page.evaluate(() => document.querySelector('.lib-card .hook-pick').click());
  await page.waitForFunction(() => state.hook && document.querySelector('.seg.hook'));
  const hook = await page.evaluate(() => ({len: hookLen(), first: items()[0].kind, seq: exportSequence().map(s => s.role || s.kind)}));
  assert.equal(hook.first, 'hook');
  assert.deepEqual(hook.seq, ['hook', 'edit']);
  await page.waitForFunction(() => state.hook.peaks.length && state.hook.film, {timeout: 60000});
  await press(page, 'Home');
  assert.equal(await page.evaluate(() => playback.zone), 'hook', 'Home on a hooked edit shows the hook');
  await page.evaluate(() => seekT(hookLen() + .5));
  assert.equal(await page.evaluate(() => playback.zone), 'main');
  await press(page, 'Control+KeyZ');
  assert.equal(await page.evaluate(() => state.hook), null, 'undo removes hook');
  await press(page, 'Control+Shift+KeyZ');
  assert.ok(await page.evaluate(() => !!state.hook), 'redo restores hook');

  await page.screenshot({path: 'editor/browser-check.png'});

  // Autosave: an edit survives a reload (crash or power cut) exactly.
  await press(page, 'Escape');
  await page.evaluate(() => { const c = keptList().find(k => k.end - k.start > 1); seekT(hookLen() + c.edStart + .5); });
  await press(page, 'KeyQ');
  await page.waitForFunction(() => /Auto saved/.test(document.querySelector('#save-status').textContent), {timeout: 5000});
  const savedEdit = await page.evaluate(() => JSON.stringify({segments: state.segments, hook: state.hook?.path, markers: state.markers}));
  await page.reload();
  await page.waitForFunction(() => typeof state !== 'undefined' && state.duration > 0 && /Restored/.test(document.querySelector('#save-status').textContent));
  await page.waitForFunction(() => !!state.hook, {timeout: 10000});
  assert.equal(await page.evaluate(() => JSON.stringify({segments: state.segments, hook: state.hook?.path, markers: state.markers})), savedEdit, 'edit restored after reload');

  // Export dialog shows the final length and an estimate.
  await press(page, 'Control+KeyE');
  assert.equal(await page.$eval('#export-dialog', el => el.open), true);
  const summary = await page.$eval('#export-summary', el => el.textContent);
  assert.match(summary, /hook/);
  assert.ok((await page.$eval('#export-dest', el => el.textContent)).endsWith('.mp4'), 'destination shown');
  await page.screenshot({path: 'editor/export-check.png'});
  // Cancel a running export from the dialog: nothing is written.
  if (process.env.EDITOR_EXPORT_DIR) {
    await page.evaluate((dir) => { state.exportFolder = dir; $('render-name').value = 'cancel-test'; updateDestination(); }, process.env.EDITOR_EXPORT_DIR);
    await page.click('#render');
    await page.waitForFunction(() => !document.querySelector('#render-cancel').hidden, {timeout: 10000});
    await new Promise(r => setTimeout(r, 1500));
    await page.click('#render-cancel');
    await page.waitForFunction(() => /cancelled/i.test(document.querySelector('#status').textContent), {timeout: 20000});
    assert.equal(fs.readdirSync(process.env.EDITOR_EXPORT_DIR).length, 0, 'cancelled export leaves nothing behind');
    assert.equal(await page.$eval('#render', el => el.disabled), false);
  }
  await page.keyboard.press('Escape');

  await page.click('#shortcuts-open');
  assert.ok(await page.$$eval('#shortcut-list .row', r => r.length) > 30);
  await page.keyboard.press('Escape');

  for (const [width, height] of [[1920, 1080], [1366, 768], [390, 844]]) {
    await page.setViewport({width, height});
    await new Promise(r => setTimeout(r, 200));
    const d = await page.evaluate(() => ({width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight}));
    assert.ok(d.width <= width, `Horizontal overflow at ${width}: ${d.width}`);
    if (width > 760) assert.ok(d.height <= height, `Vertical overflow at ${width}`);
    await page.screenshot({path: `editor/layout-${width}.png`, fullPage: true});
  }
  if (errors.length) throw new Error(errors.join('\n'));
  console.log(JSON.stringify({ok: true, hook, summary}));
} finally { await browser.close(); }
