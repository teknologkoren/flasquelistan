// Google Photos-style vertical date scrubber for /quotes/, with continuous
// horizontal granularity: drag along the right rail for 1:1 bar dates, slide
// left to smoothly slow down to quote-by-quote precision, and slide back right
// to blend seamlessly back onto the bar's dates.
//
// Core math lives in quoteScrubberCore.js. Hidden without JS; hides itself
// when the visible quote list doesn't need scrolling (e.g. short lists or
// narrow search results from quoteFilter.js).
(function () {
  'use strict';

  var core = QuoteScrubberCore;
  var root = document.getElementById('quote-scrubber');
  if (!root) {
    return;
  }

  var COMPACT_MEDIA = '(max-width: 57.5rem)';
  var TRACK_INSET_Y = 12;
  var SCAN_TOP_PAD = 60;
  var SCAN_BOTTOM_PAD = 64;
  var DEADZONE_PX = 20;
  var TARGET_SCROLL_PX_PER_DRAG_PX = 1.5;
  var MIN_TICK_SPACING_PX = 24;
  var MOBILE_IDLE_DELAY_MS = 1800;
  var FLASH_DURATION_MS = 1100;

  var locale = root.dataset.locale || 'sv';
  var labels = {
    nav: root.dataset.labelNav || 'Hoppa till datum',
    hintFine: root.dataset.hintFine || '← dra vänster för finjustering',
    fineTemplate: root.dataset.labelFine || 'Finjustering {speed}',
    returning: root.dataset.labelReturn || '→ tillbaka mot datumlisten',
    undated: root.dataset.labelUndated || 'före tidens början...',
  };

  var dateFormatter = null;
  if (typeof Intl !== 'undefined' && typeof Intl.DateTimeFormat === 'function') {
    try {
      dateFormatter = new Intl.DateTimeFormat(locale, {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        timeZone: 'UTC',
      });
    } catch (_err) {
      dateFormatter = null;
    }
  }

  function formatShortDate(parsed, fallbackText) {
    if (!parsed) {
      return fallbackText || labels.undated;
    }
    if (dateFormatter) {
      return dateFormatter.format(new Date(Date.UTC(parsed.year, parsed.month - 1, parsed.day)));
    }
    return parsed.year + '-' + String(parsed.month).padStart(2, '0') + '-' +
      String(parsed.day).padStart(2, '0');
  }

  // Build scrubber DOM once inside #quote-scrubber.
  root.innerHTML =
    '<div class="qs-overlay" aria-hidden="true">' +
      '<svg class="qs-tether"></svg>' +
      '<div class="qs-bubble">' +
        '<div class="qs-bubble-main">' +
          '<span class="qs-bubble-date"></span>' +
          '<span class="qs-bubble-id"></span>' +
        '</div>' +
        '<div class="qs-bubble-meter">' +
          '<span class="qs-meter-track"><span class="qs-meter-fill"></span></span>' +
          '<span class="qs-meter-label"></span>' +
        '</div>' +
      '</div>' +
      '<div class="qs-pointer-dot"></div>' +
    '</div>' +
    '<div class="qs-rail" role="slider" tabindex="0" aria-orientation="vertical"' +
      ' aria-valuemin="0" aria-valuemax="100" aria-valuenow="0">' +
      '<div class="qs-wash" aria-hidden="true"></div>' +
      '<div class="qs-track-line" aria-hidden="true"></div>' +
      '<div class="qs-offset-band" aria-hidden="true"></div>' +
      '<div class="qs-bar-ghost" aria-hidden="true"></div>' +
      '<div class="qs-ticks" aria-hidden="true"></div>' +
      '<div class="qs-hover-line" aria-hidden="true"></div>' +
      '<div class="qs-thumb" aria-hidden="true">' +
        '<svg class="qs-grip-icon" viewBox="0 0 16 16">' +
          '<path d="M8 2.5 4.8 6h6.4L8 2.5zm0 11L11.2 10H4.8L8 13.5z"/>' +
        '</svg>' +
      '</div>' +
    '</div>';

  var overlay = root.querySelector('.qs-overlay');
  var tetherSvg = root.querySelector('.qs-tether');
  var bubble = root.querySelector('.qs-bubble');
  var bubbleDate = root.querySelector('.qs-bubble-date');
  var bubbleId = root.querySelector('.qs-bubble-id');
  var meterFill = root.querySelector('.qs-meter-fill');
  var meterLabel = root.querySelector('.qs-meter-label');
  var pointerDot = root.querySelector('.qs-pointer-dot');

  var rail = root.querySelector('.qs-rail');
  var offsetBand = root.querySelector('.qs-offset-band');
  var barGhost = root.querySelector('.qs-bar-ghost');
  var ticksEl = root.querySelector('.qs-ticks');
  var hoverLine = root.querySelector('.qs-hover-line');
  var thumb = root.querySelector('.qs-thumb');

  rail.setAttribute('aria-label', labels.nav);

  // Index all quote cards once (metadata stays constant; visibility & Y tops
  // are re-measured on filter/resize/drag start).
  var allCards = Array.prototype.map.call(
    document.querySelectorAll('.quote.card'),
    function (card) {
      var parsed = core.parseIsoDate(card.dataset.date || '');
      var whenEl = card.querySelector('.quote-when');
      var whenText = whenEl ? whenEl.textContent.trim() : '';
      var idNum = card.id.replace(/^quote-/, '');
      return {
        card: card,
        idLabel: idNum ? '#' + idNum : '',
        year: parsed ? parsed.year : null,
        shortDate: formatShortDate(parsed, whenText),
      };
    }
  );

  if (!allCards.length) {
    return;
  }

  var compactMq = typeof window.matchMedia === 'function'
    ? window.matchMedia(COMPACT_MEDIA)
    : null;

  var visibleItems = [];
  var visibleTops = [];
  var tickEls = [];
  var cachedMaxScroll = 0;
  var cachedViewportH = 0;

  var scrubbing = false;
  var scrubState = null;
  var dragGeom = null;
  var needsRemeasure = false;
  var activePointerId = null;
  var activePointerType = 'mouse';
  var railAnchorX = 0;
  var grabOffsetY = 0;
  var prevTouchClientY = 0;
  var prevTouchScreenY = 0;
  var lastAppliedScrollY = null;
  var idleTimer = null;
  var scrollRaf = null;
  var resizeRaf = null;
  var flashedCard = null;
  var flashTimer = null;

  function isCompact() {
    return compactMq ? compactMq.matches : window.innerWidth <= 920;
  }

  function currentMaxScroll() {
    return Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
  }

  function maxPullPx() {
    return Math.min(260, Math.max(120, Math.round(window.innerWidth * 0.55)));
  }

  function trackUsableHeight() {
    var h = dragGeom ? dragGeom.railHeight : rail.clientHeight;
    return Math.max(1, h - TRACK_INSET_Y * 2);
  }

  function trackYFromRatio(r) {
    return TRACK_INSET_Y + core.clamp(r, 0, 1) * trackUsableHeight();
  }

  function ratioFromClientY(clientY) {
    var top = dragGeom ? dragGeom.railTop : rail.getBoundingClientRect().top;
    var height = dragGeom ? dragGeom.railHeight : rail.getBoundingClientRect().height;
    return core.clamp(
      (clientY - top - TRACK_INSET_Y) / Math.max(1, height - TRACK_INSET_Y * 2),
      0,
      1
    );
  }

  function quoteAtRatio(r) {
    if (!visibleItems.length) {
      return null;
    }
    var scanY = core.scanYForRatio(
      r,
      cachedMaxScroll,
      cachedViewportH,
      SCAN_TOP_PAD,
      SCAN_BOTTOM_PAD
    );
    var idx = core.findQuoteIndexAtScanY(visibleTops, scanY);
    return idx >= 0 ? visibleItems[idx] : null;
  }

  function clearOverlay() {
    bubble.classList.remove('is-visible', 'is-active');
    offsetBand.classList.remove('is-shown');
    barGhost.classList.remove('is-shown');
    pointerDot.classList.remove('is-shown');
    tetherSvg.innerHTML = '';
  }

  function flashCard(card) {
    if (flashedCard) {
      flashedCard.classList.remove('quote-scrubber-target');
      clearTimeout(flashTimer);
    }
    flashedCard = card || null;
    if (!flashedCard) {
      return;
    }
    flashedCard.classList.add('quote-scrubber-target');
    flashTimer = setTimeout(function () {
      if (flashedCard) {
        flashedCard.classList.remove('quote-scrubber-target');
        flashedCard = null;
      }
    }, FLASH_DURATION_MS);
  }

  function scheduleIdleHide() {
    clearTimeout(idleTimer);
    if (!isCompact() || scrubbing) {
      return;
    }
    idleTimer = setTimeout(function () {
      if (!scrubbing && isCompact()) {
        root.classList.remove('is-awake');
      }
    }, MOBILE_IDLE_DELAY_MS);
  }

  function wakeCompactHandle() {
    if (!isCompact()) {
      return;
    }
    root.classList.add('is-awake');
    scheduleIdleHide();
  }

  function measureAndRenderTicks() {
    cachedViewportH = window.innerHeight;
    cachedMaxScroll = currentMaxScroll();
    var scrollY = window.scrollY;

    visibleItems = [];
    visibleTops = [];
    for (var i = 0; i < allCards.length; i++) {
      var entry = allCards[i];
      if (entry.card.hidden) {
        continue;
      }
      var top = entry.card.getBoundingClientRect().top + scrollY;
      visibleItems.push({
        card: entry.card,
        idLabel: entry.idLabel,
        year: entry.year,
        shortDate: entry.shortDate,
        top: top,
      });
      visibleTops.push(top);
    }

    var shouldShow = core.isScrollableEnough(
      visibleItems.length,
      cachedMaxScroll,
      cachedViewportH
    );
    root.hidden = !shouldShow;
    if (!shouldShow) {
      if (scrubbing) {
        finishScrub(false);
      }
      clearOverlay();
      return;
    }

    var anchors = core.buildYearAnchors(
      visibleItems,
      cachedMaxScroll,
      cachedViewportH,
      SCAN_TOP_PAD,
      SCAN_BOTTOM_PAD
    );
    var usableH = trackUsableHeight();
    var ticks = core.selectVisibleTicks(anchors, usableH, MIN_TICK_SPACING_PX);

    ticksEl.innerHTML = '';
    tickEls = ticks.map(function (a) {
      var el = document.createElement('div');
      el.className = 'qs-tick';
      el.style.top = trackYFromRatio(a.ratio) + 'px';
      el.dataset.year = a.key;
      el.innerHTML =
        '<span class="qs-tick-label">' + a.key + '</span>' +
        '<span class="qs-tick-dot"></span>';
      ticksEl.appendChild(el);
      return el;
    });

    syncFromScroll();
  }

  function updateThumbAndAria(r, item) {
    var y = trackYFromRatio(r);
    thumb.style.top = y + 'px';

    var pct = Math.round(core.clamp(r, 0, 1) * 100);
    rail.setAttribute('aria-valuenow', String(pct));
    if (item) {
      rail.setAttribute('aria-valuetext', item.shortDate);
      var yrKey = item.year !== null ? String(item.year) : core.UNDATED_KEY;
      for (var i = 0; i < tickEls.length; i++) {
        tickEls[i].classList.toggle('is-current', tickEls[i].dataset.year === yrKey);
      }
    }
    return y;
  }

  function syncFromScroll() {
    if (root.hidden || !visibleItems.length) {
      return null;
    }
    cachedMaxScroll = currentMaxScroll();
    var r = cachedMaxScroll > 0 ? core.clamp(window.scrollY / cachedMaxScroll, 0, 1) : 0;
    var item = quoteAtRatio(r);
    updateThumbAndAria(r, item);
    return {r: r, item: item};
  }

  function renderFeedback(opts) {
    var item = opts.item;
    if (!item) {
      return;
    }
    var railRight = dragGeom ? dragGeom.railRight : rail.getBoundingClientRect().right;
    var ovLeft = dragGeom ? dragGeom.ovLeft : overlay.getBoundingClientRect().left;
    var ovTop = dragGeom ? dragGeom.ovTop : overlay.getBoundingClientRect().top;
    var ovH = dragGeom ? dragGeom.ovHeight : (overlay.getBoundingClientRect().height || window.innerHeight);
    var compact = isCompact();
    var touchLike = compact || activePointerType === 'touch';

    bubbleDate.textContent = item.shortDate;
    bubbleId.textContent = item.idLabel;
    meterFill.style.width = Math.round(opts.u * 100) + '%';

    if (opts.active) {
      if (opts.returning) {
        meterLabel.textContent = labels.returning;
      } else if (opts.u <= 0.01) {
        meterLabel.textContent = '1× · ' + labels.hintFine;
      } else {
        meterLabel.textContent = labels.fineTemplate.replace(
          '{speed}',
          core.formatSpeed(opts.gain)
        );
      }
    } else {
      meterLabel.textContent = '';
    }

    bubble.classList.add('is-visible');
    bubble.classList.toggle('is-active', opts.active);

    var bw = bubble.offsetWidth || 140;
    var bh = bubble.offsetHeight || 36;
    var trackCenterX = railRight - 7 - ovLeft;
    var yS = trackYFromRatio(opts.s);
    var yR = trackYFromRatio(opts.r);
    var ptrX = opts.clientX - ovLeft;
    var ptrY = opts.effClientY - ovTop;

    var bx;
    var by;
    if (!opts.active) {
      bx = Math.max(10, trackCenterX - bw - 48);
      by = core.clamp(yR - bh / 2, 6, Math.max(6, ovH - bh - 6));
    } else if (touchLike) {
      // Float above-left of the finger so a thumb never hides the date pill.
      var maxMobileBx = Math.max(10, trackCenterX - bw - 44);
      bx = core.clamp(ptrX - bw * 0.72, 10, maxMobileBx);
      by = core.clamp(ptrY - bh - 34, 8, Math.max(8, ovH - bh - 8));
    } else {
      var anchorX = Math.min(ptrX, trackCenterX - 24);
      var maxDesktopBx = Math.max(10, trackCenterX - bw - 48);
      bx = core.clamp(anchorX - bw - 18, 10, maxDesktopBx);
      by = core.clamp(ptrY - bh / 2, 6, Math.max(6, ovH - bh - 6));
    }
    bubble.style.left = Math.round(bx) + 'px';
    bubble.style.top = Math.round(by) + 'px';

    // Show hollow bar-position ring & connecting band when fine-scrubbed away
    // from the raw bar height.
    var diverged = opts.active && Math.abs(yR - yS) > 7;
    barGhost.classList.toggle('is-shown', diverged);
    offsetBand.classList.toggle('is-shown', diverged);
    if (diverged) {
      barGhost.style.top = yR + 'px';
      offsetBand.style.top = Math.min(yS, yR) + 'px';
      offsetBand.style.height = Math.abs(yR - yS) + 'px';
    }

    var pulledLeft = opts.active && opts.u > 0.02;
    var startX = compact ? (railRight - 26 - ovLeft) : (trackCenterX - 6);
    var targetX = core.clamp(ptrX, 12, Math.max(12, startX - 6));
    var targetY = core.clamp(ptrY, 10, Math.max(10, ovH - 10));

    pointerDot.classList.toggle('is-shown', pulledLeft);
    if (pulledLeft) {
      pointerDot.style.left = Math.round(targetX) + 'px';
      pointerDot.style.top = Math.round(targetY) + 'px';
      var midX = (startX + targetX) / 2;
      tetherSvg.innerHTML =
        '<path d="M ' + startX + ' ' + yS + ' C ' + midX + ' ' + yS + ', ' +
          midX + ' ' + targetY + ', ' + targetX + ' ' + targetY + '"' +
          ' fill="none" stroke="#436cb3" stroke-width="1.5"' +
          ' stroke-dasharray="3 3" opacity="0.7"/>';
    } else {
      tetherSvg.innerHTML = '';
    }
  }

  function applyScrubScroll(ratio) {
    var baseMax = dragGeom ? dragGeom.maxScroll : cachedMaxScroll;
    var targetScrollY = Math.min(core.clamp(ratio, 0, 1) * baseMax, currentMaxScroll());
    var rounded = Math.round(targetScrollY);
    if (lastAppliedScrollY !== null && rounded === lastAppliedScrollY) {
      return;
    }
    lastAppliedScrollY = rounded;
    window.scrollTo(0, targetScrollY);
  }

  function startScrub(e) {
    if (root.hidden || !visibleItems.length) {
      return;
    }
    if (e.button !== undefined && e.button !== 0) {
      return;
    }
    var compact = isCompact();
    // In compact/mobile mode, only grabs on the edge handle start a scrub;
    // the rest of the rail stays pass-through so page scrolling is unaffected.
    if (compact && !thumb.contains(e.target)) {
      return;
    }

    e.preventDefault();
    clearTimeout(idleTimer);
    measureAndRenderTicks();
    if (root.hidden) {
      return;
    }

    // Snapshot and lock rail/overlay geometry for the duration of the drag so
    // mobile browser toolbars expanding/collapsing near the bottom cannot shift
    // the track height and create a scroll-vs-resize feedback loop.
    var railRect = rail.getBoundingClientRect();
    var ovRect = overlay.getBoundingClientRect();
    dragGeom = {
      railTop: railRect.top,
      railRight: railRect.right,
      railHeight: railRect.height,
      ovLeft: ovRect.left,
      ovTop: ovRect.top,
      ovHeight: ovRect.height || window.innerHeight,
      maxScroll: cachedMaxScroll,
    };
    rail.style.height = dragGeom.railHeight + 'px';
    rail.style.bottom = 'auto';
    overlay.style.height = dragGeom.ovHeight + 'px';
    overlay.style.bottom = 'auto';
    needsRemeasure = false;
    lastAppliedScrollY = null;

    scrubbing = true;
    activePointerId = e.pointerId;
    activePointerType = e.pointerType || 'mouse';
    prevTouchClientY = e.clientY;
    prevTouchScreenY = e.screenY || 0;
    root.classList.add('is-scrubbing', 'is-awake');
    document.documentElement.classList.add('quote-scrubbing');

    try {
      (compact ? thumb : rail).setPointerCapture(e.pointerId);
    } catch (_err) {
      // Synthetic events without an active pointer id can skip capture.
    }

    var thumbRect = thumb.getBoundingClientRect();
    var thumbCenterY = thumbRect.top + thumbRect.height / 2;
    var hitThumb = compact || Math.abs(e.clientY - thumbCenterY) <= 18;
    grabOffsetY = hitThumb ? (e.clientY - thumbCenterY) : 0;
    railAnchorX = dragGeom.railRight - 7;

    var effY = e.clientY - grabOffsetY;
    var r0 = ratioFromClientY(effY);
    var startS = hitThumb
      ? (dragGeom.maxScroll > 0 ? core.clamp(window.scrollY / dragGeom.maxScroll, 0, 1) : 0)
      : r0;
    var u0 = core.computeFineDepth(railAnchorX, e.clientX, DEADZONE_PX, maxPullPx());

    scrubState = {s: startS, prevR: r0, prevU: u0};
    if (!hitThumb) {
      applyScrubScroll(startS);
    }
    var item = quoteAtRatio(startS);
    updateThumbAndAria(startS, item);
    renderFeedback({
      s: startS,
      r: r0,
      u: u0,
      gain: 1,
      returning: false,
      active: true,
      clientX: e.clientX,
      effClientY: effY,
      item: item,
    });
  }

  function moveScrub(e) {
    if (root.hidden || !visibleItems.length) {
      return;
    }
    if (!scrubbing) {
      if (isCompact() || e.pointerType === 'touch') {
        return;
      }
      var hoverR = ratioFromClientY(e.clientY);
      hoverLine.style.top = trackYFromRatio(hoverR) + 'px';
      var hoverItem = quoteAtRatio(hoverR);
      renderFeedback({
        s: hoverR,
        r: hoverR,
        u: 0,
        gain: 1,
        returning: false,
        active: false,
        clientX: e.clientX,
        effClientY: e.clientY,
        item: hoverItem,
      });
      return;
    }
    if (activePointerId !== null && e.pointerId !== activePointerId) {
      return;
    }

    if (activePointerType === 'touch') {
      var scale = window.visualViewport ? window.visualViewport.scale : 1;
      var shiftY = core.detectViewportShiftY(
        prevTouchClientY,
        prevTouchScreenY,
        e.clientY,
        e.screenY || 0,
        scale
      );
      if (shiftY) {
        grabOffsetY += shiftY;
      }
      prevTouchClientY = e.clientY;
      prevTouchScreenY = e.screenY || 0;
    }

    var effY = e.clientY - grabOffsetY;
    var r = ratioFromClientY(effY);
    var u = core.computeFineDepth(railAnchorX, e.clientX, DEADZONE_PX, maxPullPx());
    var minGain = core.computeMinGain(
      dragGeom ? dragGeom.maxScroll : cachedMaxScroll,
      trackUsableHeight(),
      TARGET_SCROLL_PX_PER_DRAG_PX
    );
    var next = core.stepScrub(scrubState, {r: r, u: u, minGain: minGain});
    scrubState = {s: next.s, prevR: next.prevR, prevU: next.prevU};

    applyScrubScroll(next.s);
    var item = quoteAtRatio(next.s);
    updateThumbAndAria(next.s, item);
    renderFeedback({
      s: next.s,
      r: r,
      u: u,
      gain: next.gain,
      returning: next.returning,
      active: true,
      clientX: e.clientX,
      effClientY: effY,
      item: item,
    });
  }

  function finishScrub(highlight) {
    if (!scrubbing) {
      return;
    }
    var finalItem = scrubState ? quoteAtRatio(scrubState.s) : null;
    scrubbing = false;
    scrubState = null;
    dragGeom = null;
    activePointerId = null;
    lastAppliedScrollY = null;
    rail.style.height = '';
    rail.style.bottom = '';
    overlay.style.height = '';
    overlay.style.bottom = '';
    root.classList.remove('is-scrubbing');
    document.documentElement.classList.remove('quote-scrubbing');
    clearOverlay();
    if (highlight && finalItem) {
      flashCard(finalItem.card);
    }
    if (needsRemeasure) {
      needsRemeasure = false;
      measureAndRenderTicks();
    }
    scheduleIdleHide();
  }

  rail.addEventListener('pointerdown', startScrub);
  rail.addEventListener('pointermove', moveScrub);
  rail.addEventListener('pointerleave', function () {
    if (!scrubbing) {
      clearOverlay();
    }
  });
  rail.addEventListener('pointerup', function (e) {
    if (scrubbing && (activePointerId === null || e.pointerId === activePointerId)) {
      finishScrub(true);
    }
  });
  rail.addEventListener('pointercancel', function () {
    finishScrub(false);
  });
  rail.addEventListener('lostpointercapture', function () {
    finishScrub(false);
  });
  thumb.addEventListener('lostpointercapture', function () {
    finishScrub(false);
  });

  // Keyboard navigation on the slider rail.
  rail.addEventListener('keydown', function (e) {
    if (root.hidden || !visibleItems.length) {
      return;
    }
    var r = cachedMaxScroll > 0 ? core.clamp(window.scrollY / cachedMaxScroll, 0, 1) : 0;
    var nextR = null;
    if (e.key === 'ArrowDown') {
      nextR = core.clamp(r + 0.04, 0, 1);
    } else if (e.key === 'ArrowUp') {
      nextR = core.clamp(r - 0.04, 0, 1);
    } else if (e.key === 'PageDown') {
      nextR = core.clamp(r + 0.15, 0, 1);
    } else if (e.key === 'PageUp') {
      nextR = core.clamp(r - 0.15, 0, 1);
    } else if (e.key === 'Home') {
      nextR = 0;
    } else if (e.key === 'End') {
      nextR = 1;
    }
    if (nextR === null) {
      return;
    }
    e.preventDefault();
    applyScrubScroll(nextR);
    var item = quoteAtRatio(nextR);
    updateThumbAndAria(nextR, item);
    if (item) {
      flashCard(item.card);
    }
  });

  window.addEventListener('scroll', function () {
    if (scrubbing || root.hidden) {
      return;
    }
    wakeCompactHandle();
    if (scrollRaf === null) {
      scrollRaf = window.requestAnimationFrame(function () {
        scrollRaf = null;
        if (!scrubbing) {
          syncFromScroll();
        }
      });
    }
  }, {passive: true});

  window.addEventListener('resize', function () {
    if (scrubbing) {
      needsRemeasure = true;
      return;
    }
    if (resizeRaf === null) {
      resizeRaf = window.requestAnimationFrame(function () {
        resizeRaf = null;
        if (scrubbing) {
          needsRemeasure = true;
          return;
        }
        measureAndRenderTicks();
      });
    }
  }, {passive: true});

  document.addEventListener('quotes:filtered', function () {
    measureAndRenderTicks();
  });

  measureAndRenderTicks();
})();
