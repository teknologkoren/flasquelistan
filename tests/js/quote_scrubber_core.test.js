// Unit tests for the quote date scrubber's core logic. Run with:
//   node --test 'tests/js/*.test.js'
// Uses only Node's built-in test runner; no dependencies.
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const core = require('../../flasquelistan/static/js/quoteScrubberCore.js');

test('parseIsoDate parses valid YYYY-MM-DD dates and rejects invalid/missing ones', () => {
  assert.deepEqual(core.parseIsoDate('2023-11-14'), { year: 2023, month: 11, day: 14 });
  assert.deepEqual(core.parseIsoDate(' 2016-11-02 '), { year: 2016, month: 11, day: 2 });
  assert.equal(core.parseIsoDate(''), null);
  assert.equal(core.parseIsoDate(null), null);
  assert.equal(core.parseIsoDate('2023-13-01'), null);
  assert.equal(core.parseIsoDate('2023-00-10'), null);
  assert.equal(core.parseIsoDate('2023-05-32'), null);
  assert.equal(core.parseIsoDate('not-a-date'), null);
});

test('scanYForRatio and ratioForCardTop are exact inverses across the full document', () => {
  const maxScroll = 4000;
  const viewportH = 800;
  const topPad = 60;
  const bottomPad = 64;

  // At r = 0, scanY sits at topPad; at r = 1, it reaches the bottom viewport.
  assert.equal(core.scanYForRatio(0, maxScroll, viewportH, topPad, bottomPad), 60);
  assert.equal(
    core.scanYForRatio(1, maxScroll, viewportH, topPad, bottomPad),
    maxScroll + viewportH - bottomPad
  );

  for (const r of [0, 0.15, 0.5, 0.85, 1]) {
    const y = core.scanYForRatio(r, maxScroll, viewportH, topPad, bottomPad);
    const back = core.ratioForCardTop(y, maxScroll, viewportH, topPad, bottomPad);
    assert.ok(Math.abs(back - r) < 1e-12, `expected ${back} ≈ ${r}`);
  }
});

test('buildYearAnchors deduplicates years and maps undated quotes to ∞', () => {
  const items = [
    { top: 100, year: 2026 },
    { top: 300, year: 2026 },
    { top: 900, year: 2024 },
    { top: 2200, year: 2018 },
    { top: 4400, year: null },
    { top: 4600, year: null },
  ];
  const anchors = core.buildYearAnchors(items, 4000, 800, 60, 64);
  assert.deepEqual(anchors.map((a) => a.key), ['2026', '2024', '2018', '∞']);
  assert.deepEqual(anchors.map((a) => a.index), [0, 2, 3, 4]);
  // Ratios are strictly increasing and undated quotes sit inside (0.9, 1.0].
  for (let i = 1; i < anchors.length; i++) {
    assert.ok(anchors[i].ratio > anchors[i - 1].ratio);
  }
  assert.ok(anchors[3].ratio > 0.9 && anchors[3].ratio < 1.0);
});

test('selectVisibleTicks prevents label overlap while keeping first and last anchors', () => {
  const anchors = [
    { key: '2026', ratio: 0.0, index: 0 },
    { key: '2025', ratio: 0.03, index: 1 }, // too close to 2026
    { key: '2024', ratio: 0.30, index: 2 },
    { key: '2020', ratio: 0.65, index: 3 },
    { key: '2016', ratio: 0.95, index: 4 }, // collides with ∞ below
    { key: '∞', ratio: 0.98, index: 5 },
  ];
  // 24px spacing on a 240px track => 0.10 ratio gap.
  const kept = core.selectVisibleTicks(anchors, 240, 24);
  assert.deepEqual(kept.map((a) => a.key), ['2026', '2024', '2020', '∞']);
  assert.deepEqual(core.selectVisibleTicks([], 240, 24), []);
});

test('findQuoteIndexAtScanY finds the active quote with binary search', () => {
  const tops = [120, 240, 410, 600, 900];
  assert.equal(core.findQuoteIndexAtScanY([], 200), -1);
  assert.equal(core.findQuoteIndexAtScanY(tops, 50), 0);
  assert.equal(core.findQuoteIndexAtScanY(tops, 120), 0);
  assert.equal(core.findQuoteIndexAtScanY(tops, 239), 0);
  assert.equal(core.findQuoteIndexAtScanY(tops, 240), 1);
  assert.equal(core.findQuoteIndexAtScanY(tops, 550), 2);
  assert.equal(core.findQuoteIndexAtScanY(tops, 9999), 4);
});

test('isScrollableEnough hides the scrubber for short lists', () => {
  assert.equal(core.isScrollableEnough(1, 5000, 800), false);
  assert.equal(core.isScrollableEnough(10, 150, 800), false);
  assert.equal(core.isScrollableEnough(10, 319, 800), false);
  assert.equal(core.isScrollableEnough(10, 320, 800), true);
  assert.equal(core.isScrollableEnough(3, 250, 400), true);
});

test('computeMinGain calibrates slowdown to page length and never speeds up past 1x', () => {
  // Huge page: clamped to minimum 0.01.
  assert.equal(core.computeMinGain(500000, 600, 1.5), 0.01);
  // Short page: never exceeds 1.0.
  assert.equal(core.computeMinGain(500, 600, 1.5), 1);
  // Typical multi-year list: scales smoothly between 0.01 and 1.
  const mid = core.computeMinGain(15000, 600, 1.5);
  assert.ok(Math.abs(mid - 0.06) < 1e-12);
});

test('computeFineDepth respects deadzone and ramps linearly to 1', () => {
  assert.equal(core.computeFineDepth(1000, 1010, 20, 220), 0);
  assert.equal(core.computeFineDepth(1000, 980, 20, 220), 0);
  assert.equal(core.computeFineDepth(1000, 880, 20, 220), 0.5);
  assert.equal(core.computeFineDepth(1000, 780, 20, 220), 1);
  assert.equal(core.computeFineDepth(1000, 500, 20, 220), 1);
});

test('stepScrub: 1:1 on rail, zero drift moving left, fine speed when left', () => {
  const minGain = 0.0625; // 1/16x at full left, 1/4x at u = 0.5
  let st = { s: 0.4, prevR: 0.4, prevU: 0 };

  // Straight vertical movement on rail stays locked 1:1.
  st = core.stepScrub(st, { r: 0.5, u: 0, minGain });
  assert.equal(st.s, 0.5);
  assert.equal(st.gain, 1);
  assert.equal(st.returning, false);

  // Moving purely left (dr = 0) does not shift s.
  st = core.stepScrub(st, { r: 0.5, u: 0.5, minGain });
  assert.equal(st.s, 0.5);
  assert.ok(Math.abs(st.gain - 0.25) < 1e-12);
  assert.equal(st.returning, false);

  // Dragging vertically while pulled halfway left moves at 1/4x speed.
  st = core.stepScrub(st, { r: 0.7, u: 0.5, minGain });
  assert.ok(Math.abs(st.s - 0.55) < 1e-12); // 0.5 + 0.2 * 0.25
  assert.equal(st.returning, false);
});

test('stepScrub: moving back right converges linearly and frame-rate-independently to bar r', () => {
  const minGain = 0.1;
  const start = { s: 0.5, prevR: 0.8, prevU: 0.8 };

  // One big move halfway back to the rail (u: 0.8 -> 0.4, dr = 0).
  const oneStepHalf = core.stepScrub(start, { r: 0.8, u: 0.4, minGain });
  assert.ok(Math.abs(oneStepHalf.s - 0.65) < 1e-12);
  assert.equal(oneStepHalf.returning, true);

  // Twenty tiny moves from u = 0.8 -> 0.4 must land on the exact same midpoint!
  let manySteps = start;
  for (let i = 1; i <= 20; i++) {
    manySteps = core.stepScrub(manySteps, { r: 0.8, u: 0.8 - (0.4 * i) / 20, minGain });
    assert.equal(manySteps.returning, true);
  }
  assert.ok(Math.abs(manySteps.s - oneStepHalf.s) < 1e-12);

  // Continuing from u = 0.4 -> 0 in tiny steps lands seamlessly on r = 0.8.
  for (let i = 1; i <= 20; i++) {
    manySteps = core.stepScrub(manySteps, { r: 0.8, u: 0.4 - (0.4 * i) / 20, minGain });
  }
  assert.equal(manySteps.s, 0.8);
});

test('formatSpeed formats 1x and fractional speeds cleanly', () => {
  assert.equal(core.formatSpeed(1), '1×');
  assert.equal(core.formatSpeed(0.8), '1×');
  assert.equal(core.formatSpeed(0.5), '1/2×');
  assert.equal(core.formatSpeed(0.16), '1/6×');
  assert.equal(core.formatSpeed(0.0625), '1/16×');
});

test('detectViewportShiftY absorbs mobile top-bar teleports and ignores normal motion', () => {
  // Normal finger drag: clientY and screenY move together.
  assert.equal(core.detectViewportShiftY(600, 656, 610, 666, 1), 0);
  // Small subpixel noise is ignored.
  assert.equal(core.detectViewportShiftY(600, 656, 602, 656, 1), 0);
  // Top URL bar hides (+56px clientY jump while physical finger moves +1px).
  assert.equal(core.detectViewportShiftY(600, 656, 657, 657, 1), 56);
  // Top URL bar re-appears (-56px clientY jump while finger is stationary).
  assert.equal(core.detectViewportShiftY(657, 657, 601, 657, 1), -56);
  // Synthetic events (screenY === 0) and pinch-zoomed viewports return 0.
  assert.equal(core.detectViewportShiftY(600, 0, 660, 0, 1), 0);
  assert.equal(core.detectViewportShiftY(600, 656, 656, 656, 1.5), 0);
});
