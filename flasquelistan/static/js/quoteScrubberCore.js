// The pure logic of the quote date scrubber (quoteScrubber.js): date parsing,
// proportional year-tick placement, binary lookup of the quote under the
// current scroll position, and the horizontal-granularity scrubbing kinematics.
// Kept separate from the DOM so it can be unit-tested with Node:
//   node --test 'tests/js/*.test.js'
var QuoteScrubberCore = (function () {
  'use strict';

  var UNDATED_KEY = '∞';

  function clamp(v, min, max) {
    if (v < min) return min;
    if (v > max) return max;
    return v;
  }

  // Parse a "YYYY-MM-DD" attribute rendered by quotes.html into numeric parts,
  // or null for undated quotes ("före tidens början...") or invalid input.
  function parseIsoDate(iso) {
    if (typeof iso !== 'string') {
      return null;
    }
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso.trim());
    if (!m) {
      return null;
    }
    var year = parseInt(m[1], 10);
    var month = parseInt(m[2], 10);
    var day = parseInt(m[3], 10);
    if (month < 1 || month > 12 || day < 1 || day > 31) {
      return null;
    }
    return {year: year, month: month, day: day};
  }

  // Compute the document-Y scan line corresponding to normalized scroll ratio r
  // in [0, 1]. Moving the scan point linearly from topPad (at r = 0) down to
  // viewportHeight - bottomPad (at r = 1) means every quote—including the last
  // viewport's worth of undated quotes—is reachable and stays inside the frame.
  function scanYForRatio(r, maxScroll, viewportHeight, topPad, bottomPad) {
    var clamped = clamp(r, 0, 1);
    var scanSpan = Math.max(0, viewportHeight - topPad - bottomPad);
    return topPad + clamped * (Math.max(0, maxScroll) + scanSpan);
  }

  // Exact inverse of scanYForRatio: the track ratio where scanY passes cardTop.
  function ratioForCardTop(cardTop, maxScroll, viewportHeight, topPad, bottomPad) {
    var scanSpan = Math.max(0, viewportHeight - topPad - bottomPad);
    var totalSpan = Math.max(0, maxScroll) + scanSpan;
    if (totalSpan <= 0) {
      return 0;
    }
    return clamp((cardTop - topPad) / totalSpan, 0, 1);
  }

  // Build proportional year anchors [{key, ratio, index}] from visible quote
  // items [{top, year}] (newest first; year is null for undated quotes).
  function buildYearAnchors(items, maxScroll, viewportHeight, topPad, bottomPad) {
    var seen = Object.create(null);
    var anchors = [];
    for (var i = 0; i < items.length; i++) {
      var key = items[i].year !== null && items[i].year !== undefined
        ? String(items[i].year)
        : UNDATED_KEY;
      if (!seen[key]) {
        seen[key] = true;
        anchors.push({
          key: key,
          ratio: ratioForCardTop(items[i].top, maxScroll, viewportHeight, topPad, bottomPad),
          index: i,
        });
      }
    }
    return anchors;
  }

  // Filter proportional year anchors so rendered labels don't overlap on the
  // track. Always keeps the first anchor and preserves the bottom anchor (e.g.
  // "∞" or the oldest year) by dropping the preceding label if they collide.
  function selectVisibleTicks(anchors, trackHeight, minSpacingPx) {
    if (!anchors.length) {
      return [];
    }
    if (trackHeight <= 0 || minSpacingPx <= 0) {
      return anchors.slice();
    }
    var minRatioGap = minSpacingPx / trackHeight;
    var kept = [anchors[0]];
    for (var i = 1; i < anchors.length; i++) {
      var anchor = anchors[i];
      var isLast = i === anchors.length - 1;
      var prev = kept[kept.length - 1];
      if (anchor.ratio - prev.ratio >= minRatioGap) {
        kept.push(anchor);
      } else if (isLast && kept.length > 1) {
        // Keep the bottommost anchor ("∞" or oldest year) over a crowded
        // penultimate label, provided it still clears the one before that.
        var beforePrev = kept[kept.length - 2];
        if (anchor.ratio - beforePrev.ratio >= minRatioGap) {
          kept[kept.length - 1] = anchor;
        }
      }
    }
    return kept;
  }

  // Binary search over non-decreasing card document-Y tops to find the active
  // quote at scanY. Returns -1 only when tops is empty.
  function findQuoteIndexAtScanY(tops, scanY) {
    if (!tops.length) {
      return -1;
    }
    var lo = 0;
    var hi = tops.length - 1;
    var best = 0;
    while (lo <= hi) {
      var mid = (lo + hi) >> 1;
      if (tops[mid] <= scanY) {
        best = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }
    return best;
  }

  // Only show the scrubber when there are at least 2 visible quotes and enough
  // scroll travel to make scrubbing worthwhile.
  function isScrollableEnough(quoteCount, maxScroll, viewportHeight) {
    if (quoteCount < 2) {
      return false;
    }
    var minTravel = Math.max(200, viewportHeight * 0.4);
    return maxScroll >= minTravel;
  }

  // Calibrate the slowest vertical gain (at full leftward pull u = 1) to the
  // document height so full-left always feels like smooth quote-by-quote
  // scrubbing whether the page has 50 quotes or 2,000. Never exceeds 1.
  function computeMinGain(maxScroll, trackHeight, targetScrollPxPerDragPx) {
    if (maxScroll <= 0 || trackHeight <= 0) {
      return 1;
    }
    var target = targetScrollPxPerDragPx > 0 ? targetScrollPxPerDragPx : 1.5;
    var natural = (target * trackHeight) / maxScroll;
    return clamp(natural, 0.01, 1);
  }

  // Convert horizontal leftward pull distance into fine-scrub depth u in [0, 1].
  // Small wobble inside deadzonePx stays locked at u = 0 (direct 1:1 bar).
  function computeFineDepth(railX, pointerX, deadzonePx, maxPullPx) {
    var dx = Math.max(0, railX - pointerX);
    if (dx <= deadzonePx) {
      return 0;
    }
    var span = Math.max(1, maxPullPx - deadzonePx);
    return clamp((dx - deadzonePx) / span, 0, 1);
  }

  // Exponential speed curve from 1x (u = 0) down to minGain (u = 1), giving
  // perceptually uniform precision steps as you drag further left.
  function computeGain(u, minGain) {
    return Math.pow(clamp(minGain, 0.001, 1), clamp(u, 0, 1));
  }

  // Pure step of the horizontal-granularity kinematics:
  //   - At u = 0 (on the rail): s stays locked 1:1 to bar ratio r.
  //   - Moving left (u >= prevU): vertical motion scales by gain(u) with zero
  //     horizontal drift when moving purely left.
  //   - Moving right (u < prevU): remaining offset (r - s) converges linearly
  //     with u via pull = (prevU - u) / prevU, so returning to the rail is
  //     frame-rate-independent and lands on s === r with zero snap.
  function stepScrub(state, input) {
    var r = clamp(input.r, 0, 1);
    var u = clamp(input.u, 0, 1);
    var gain = computeGain(u, input.minGain);
    var dr = r - state.prevR;
    var returning = u < state.prevU - 0.002 && Math.abs(r - state.s) > 0.004;

    var nextS = clamp(state.s + dr * gain, 0, 1);
    if (u < state.prevU && state.prevU > 0) {
      var pull = (state.prevU - u) / state.prevU;
      nextS = nextS + (r - nextS) * pull;
    }
    if (u === 0) {
      nextS = r;
    }
    nextS = clamp(nextS, 0, 1);

    return {
      s: nextS,
      prevR: r,
      prevU: u,
      gain: gain,
      returning: returning,
    };
  }

  // Human-readable granularity label, e.g. "1×" or "1/6×".
  function formatSpeed(gain) {
    if (gain >= 0.75) {
      return '1×';
    }
    return '1/' + Math.max(2, Math.round(1 / gain)) + '×';
  }

  // Detect sudden vertical viewport-origin shifts on mobile (e.g. Android
  // Chrome's top URL bar sliding in or out while a finger stays down): clientY
  // teleports by the toolbar height while physical screenY only changes by the
  // finger's actual motion. Returns the shift to absorb into grabOffsetY.
  function detectViewportShiftY(prevClientY, prevScreenY, clientY, screenY, visualScale) {
    if (visualScale && Math.abs(visualScale - 1) > 0.02) {
      return 0;
    }
    if (!prevScreenY || !screenY) {
      return 0;
    }
    var deltaClient = clientY - prevClientY;
    var deltaScreen = screenY - prevScreenY;
    var shift = deltaClient - deltaScreen;
    return Math.abs(shift) > 4 ? shift : 0;
  }

  return {
    UNDATED_KEY: UNDATED_KEY,
    clamp: clamp,
    parseIsoDate: parseIsoDate,
    scanYForRatio: scanYForRatio,
    ratioForCardTop: ratioForCardTop,
    buildYearAnchors: buildYearAnchors,
    selectVisibleTicks: selectVisibleTicks,
    findQuoteIndexAtScanY: findQuoteIndexAtScanY,
    isScrollableEnough: isScrollableEnough,
    computeMinGain: computeMinGain,
    computeFineDepth: computeFineDepth,
    computeGain: computeGain,
    stepScrub: stepScrub,
    formatSpeed: formatSpeed,
    detectViewportShiftY: detectViewportShiftY,
  };
})();

if (typeof module === 'object' && module.exports) module.exports = QuoteScrubberCore;
