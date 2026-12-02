import puppeteer from '../scripts/node_modules/puppeteer/lib/esm/puppeteer/puppeteer.js';
import assert from 'node:assert/strict';
const browser = await puppeteer.launch({headless:true, args:['--autoplay-policy=no-user-gesture-required']});
try {
  const page = await browser.newPage();
  await page.setViewport({width:1440,height:1000});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(process.env.EDITOR_URL || 'http://127.0.0.1:8018');
  await page.waitForFunction(() => typeof state !== 'undefined' && state.duration > 0);
  // Live playback (no preview render): play an edit with real gaps and log the
  // source time of every displayed frame. No frame may come from a removed
  // pause, nothing may stall, and wall time must match the edit length.
  await page.waitForFunction(() => playback.mediaUrl.includes('/proxy-media/') && playback.switchPos == null, {timeout: 180000});
  await page.evaluate(() => {
    pause();
    state.segments = [{start:0,end:.7,kept:true},{start:.7,end:2,kept:false},
      {start:2,end:2.7,kept:true},{start:2.7,end:4,kept:false},
      {start:4,end:4.7,kept:true},{start:4.7,end:6,kept:false},
      {start:6,end:6.3,kept:true},{start:6.3,end:state.duration,kept:false}];
    redraw(); pushHistory(); seekT(0);
  });
  await page.waitForFunction(() => !cur().seeking && cur().readyState >= 3);
  await page.evaluate(() => {
    window.samples = [];
    const log = () => {
      const d = playback.zone === 'main' ? cur() : null;
      if (d && playback.playing && !playback.swapping) window.samples.push({t: d.currentTime, wall: performance.now()});
      if (playback.playing || window.samples.length === 0) requestAnimationFrame(log);
    };
    requestAnimationFrame(log);
  });
  const started = Date.now();
  await page.click('#play');
  await page.waitForFunction(() => !playback.playing && window.samples.length > 10, {timeout: 20000});
  const wall = (Date.now() - started) / 1000;
  const result = await page.evaluate(() => {
    const kept = effectiveKept(), fr = 1 / state.fps;
    const outside = window.samples.filter(s => !kept.some(([a, b]) => s.t >= a - fr && s.t <= b + fr));
    let stall = 0;
    for (let i = 1; i < window.samples.length; i++) {
      const s0 = window.samples[i - 1], s1 = window.samples[i];
      if (Math.abs(s1.t - s0.t) < 1e-6) stall = Math.max(stall, s1.wall - s0.wall);
    }
    return {samples: window.samples.length, outside: outside.length, firstOutside: outside[0], maxStallMs: Math.round(stall), edit: keptTotal(), end: getSourceTime()};
  });
  assert.equal(result.outside, 0, `played a removed pause: ${JSON.stringify(result.firstOutside)}`);
  assert.ok(result.maxStallMs < 250, `stalled ${result.maxStallMs} ms`);
  assert.ok(wall < result.edit + 1.2, `edit of ${result.edit}s took ${wall}s to play`);
  assert.ok(Math.abs(result.end - 6.3) < .1, `ended at ${result.end}`);
  await page.evaluate(() => seekT(1.05));
  await page.waitForFunction(() => !cur().seeking);
  assert.ok(Math.abs(await page.evaluate(() => getSourceTime()) - 2.35) < .05, 'timeline time maps to the right source frame');
  const segsBefore = await page.evaluate(() => state.segments.length);
  await page.click('#split');
  assert.equal(await page.evaluate(() => state.segments.length), segsBefore + 1, 'Split adds a cut');
  const before = await page.$eval('.timeline-panel', el => el.clientHeight);
  await page.focus('#timeline-resize');
  for (let i = 0; i < 4; i++) await page.keyboard.press('ArrowUp');
  const after = await page.$eval('.timeline-panel', el => el.clientHeight);
  assert.ok(after > before, 'Timeline divider enlarges panel');
  await page.$eval('#zoom-slider', el => {el.value=50; el.dispatchEvent(new Event('input'));});
  assert.ok(await page.evaluate(() => pps() > minPps() && pps() <= maxPps()), 'Zoom slider sets the scale within limits');
  await page.$eval('#wave-height', el => {el.value=40; el.dispatchEvent(new Event('input'));});
  assert.equal(await page.$eval('#clips-canvas', el => el.style.height), `${18 + 44 + 40}px`);
  await page.click('#zoom-fit');
  // CapCut box select: drag over the track from empty space, then Delete.
  const track = await page.$eval('#tracks', el => {const r=el.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height};});
  const keptBefore = await page.evaluate(() => keptTotal());
  await page.mouse.move(track.x + track.w * .02, track.y - 12);
  await page.mouse.down();
  await page.mouse.move(track.x + track.w * .5, track.y + track.h / 2, {steps: 8});
  await page.mouse.up();
  assert.ok(await page.evaluate(() => state.selected.size) > 0, 'Box select picks clips');
  await page.keyboard.press('Delete');
  assert.ok(await page.evaluate(() => keptTotal()) < keptBefore - .1, 'Delete removes the selected clips');
  await page.click('#undo');
  assert.ok(Math.abs(await page.evaluate(() => keptTotal())-keptBefore)<.001);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({playback:result,wall,timelineBefore:before,timelineAfter:after,errors}));
} finally {await browser.close();}
