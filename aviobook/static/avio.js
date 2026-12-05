// Aviobook screens: UTC clock, signing, and actions against MobileCCI's endpoints.
(function () {
  var utc = document.getElementById('utc');
  function tick() {
    var d = new Date();
    utc.textContent = String(d.getUTCHours()).padStart(2, '0') + ':' +
      String(d.getUTCMinutes()).padStart(2, '0') + ' UTC';
  }
  if (utc) { tick(); setInterval(tick, 15000); }

  // POST JSON, resolve to the body, reject with the server's error text.
  window.avioPost = function (url, body) {
    return fetch(url, {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body || {})
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) throw new Error(j.error || ('Request failed (' + r.status + ')'));
        return j;
      });
    });
  };

  function say(el, text) {
    var box = el && el.closest('[data-msg-scope]');
    var msg = box ? box.querySelector('.msg') : document.querySelector('.msg');
    if (msg) msg.textContent = text || '';
  }

  // Buttons that POST and then reload or go somewhere: data-post, optional
  // data-body (JSON), data-then (URL), data-busy (label while waiting).
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-post]');
    if (!b || b.disabled) return;
    e.preventDefault();
    var label = b.innerHTML;
    b.disabled = true;
    if (b.dataset.busy) b.textContent = b.dataset.busy;
    say(b, '');
    avioPost(b.dataset.post, b.dataset.body ? JSON.parse(b.dataset.body) : {})
      .then(function (j) {
        if (b.dataset.then) location.href = b.dataset.then;
        else if (j.ofp_url && b.dataset.follow) location.href = j.ofp_url;
        else location.reload();
      })
      .catch(function (err) { b.disabled = false; b.innerHTML = label; say(b, err.message); });
  });

  // Signature sheet for Fit for Duty and OFP acceptance (MobileCCI /fos/<id>/sign).
  var sheet = document.getElementById('sign-sheet');
  if (!sheet) return;
  var pad = document.getElementById('sign-pad'), ctx = pad.getContext('2d');
  var drawing = false, inked = false, pending = null;
  ctx.lineWidth = 4; ctx.lineCap = 'round'; ctx.strokeStyle = '#031d2a';
  function at(ev) {
    var r = pad.getBoundingClientRect();
    return [(ev.clientX - r.left) * pad.width / r.width, (ev.clientY - r.top) * pad.height / r.height];
  }
  pad.addEventListener('pointerdown', function (ev) {
    drawing = true; pad.setPointerCapture(ev.pointerId);
    var p = at(ev); ctx.beginPath(); ctx.moveTo(p[0], p[1]);
  });
  pad.addEventListener('pointermove', function (ev) {
    if (!drawing) return;
    var p = at(ev); ctx.lineTo(p[0], p[1]); ctx.stroke(); inked = true;
  });
  pad.addEventListener('pointerup', function () { drawing = false; });
  function clear() { ctx.clearRect(0, 0, pad.width, pad.height); inked = false; }
  function close() { sheet.classList.remove('open'); pending = null; }

  document.addEventListener('click', function (e) {
    var t = e.target.closest('[data-sign]');
    if (t) {
      e.preventDefault();
      pending = {leg: t.dataset.leg, kind: t.dataset.sign};
      document.getElementById('sign-title').textContent =
        pending.kind === 'ffd' ? 'FIT FOR DUTY' : 'ACCEPT OFP RELEASE';
      document.getElementById('sign-msg').textContent = '';
      clear(); sheet.classList.add('open');
      return;
    }
    if (e.target.closest('[data-sign-clear]')) clear();
    if (e.target.closest('[data-sign-cancel]')) close();
    var ok = e.target.closest('[data-sign-ok]');
    if (ok && pending) {
      if (!inked) { document.getElementById('sign-msg').textContent = 'Sign in the box first.'; return; }
      ok.disabled = true;
      avioPost('/fos/' + pending.leg + '/sign', {kind: pending.kind, signature: pad.toDataURL('image/png')})
        .then(function () { location.reload(); })
        .catch(function (err) { ok.disabled = false; document.getElementById('sign-msg').textContent = err.message; });
    }
  });
  document.addEventListener('keydown', function (e) {
    var t = e.target.closest && e.target.closest('[data-sign]');
    if (t && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); t.click(); }
    if (e.key === 'Escape') close();
  });
})();

// Collapsible airport/FIR sections in the weather and NOTAM briefings.
window.toggleNotamSub = function (id) {
  var body = document.getElementById(id), arrow = document.getElementById(id + '-arrow');
  if (!body) return;
  var shut = body.style.display === 'none';
  body.style.display = shut ? '' : 'none';
  if (arrow) arrow.classList.toggle('collapsed', !shut);
};

// Documents render with pdf.js (same build MobileCCI uses), page by page.
// Inline viewers and attachment cards open a large window with a full-screen option.
(function () {
  var BASE = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/';
  var loading = null;
  function lib() {
    if (!loading) loading = new Promise(function (ok, fail) {
      var s = document.createElement('script');
      s.src = BASE + 'pdf.min.js';
      s.onload = function () { pdfjsLib.GlobalWorkerOptions.workerSrc = BASE + 'pdf.worker.min.js'; ok(pdfjsLib); };
      s.onerror = fail;
      document.head.appendChild(s);
    });
    return loading;
  }

  var store = {
    get: function (k, d) { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } },
    set: function (k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
  };

  // Render url into box at the given CSS width; thumb renders page one only.
  // Full renders wrap each page with an ink layer for the pen.
  function render(box, url, width, thumb, onDoc, onPage) {
    var dpr = window.devicePixelRatio || 1;
    var run = (box._run || 0) + 1;
    box._run = run;
    box.innerHTML = '';
    return lib().then(function (L) {
      return L.getDocument({url: url, standardFontDataUrl: BASE + 'standard_fonts/'}).promise;
    }).then(function (pdf) {
      if (onDoc) onDoc(pdf.numPages);
      (function page(n) {
        if (box._run !== run || n > (thumb ? 1 : pdf.numPages)) return;
        pdf.getPage(n).then(function (pg) {
          var v1 = pg.getViewport({scale: 1});
          // width: a CSS width, or {w, h, zoom}: fit the whole page in w x h, then zoom.
          var sc = typeof width === 'object' ? Math.min(width.w / v1.width, width.h / v1.height) * width.zoom : width / v1.width;
          var vp = pg.getViewport({scale: sc});
          var c = document.createElement('canvas');
          c.className = 'pdfc';
          c.width = vp.width * dpr; c.height = vp.height * dpr;
          c.style.width = vp.width + 'px'; c.style.height = vp.height + 'px';
          if (thumb) box.appendChild(c);
          else {
            var w = document.createElement('div');
            w.className = 'pg'; w.dataset.page = n;
            w.style.width = vp.width + 'px'; w.style.height = vp.height + 'px';
            var ink = document.createElement('canvas');
            ink.className = 'ink'; ink.width = c.width; ink.height = c.height;
            w.appendChild(c); w.appendChild(ink); box.appendChild(w);
            loadInk(ink, url, n);
            if (onPage) onPage(n, w);
          }
          pg.render({canvasContext: c.getContext('2d'), viewport: vp,
                     transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null}).promise
            .then(function () { page(n + 1); });
        });
      })(1);
    }).catch(function () { if (!thumb) box.textContent = 'This document could not be opened.'; });
  }

  function inkKey(url, n) { return 'avio-ink:' + url + '#' + n; }
  function loadInk(ink, url, n) {
    var d = localStorage.getItem(inkKey(url, n));
    if (!d) return;
    var im = new Image();
    im.onload = function () { ink.getContext('2d').drawImage(im, 0, 0, ink.width, ink.height); };
    im.src = d;
  }

  document.querySelectorAll('[data-pdf]').forEach(function (box) {
    render(box, box.dataset.pdf, box.clientWidth, true);
  });

  var win = document.getElementById('pdfwin');
  if (!win) return;
  var body = win.querySelector('.pw-body'), title = win.querySelector('.pw-title'),
      pages = win.querySelector('.pw-pages'), exportBtn = win.querySelector('[data-pw-export]'),
      penBtn = win.querySelector('[data-pw-pen]'), markBtn = win.querySelector('[data-pw-mark]'),
      nightBtn = win.querySelector('[data-pw-night]');
  var current = null, total = 0, at = 1, pen = false, zoom = 1, doc = null, gen = 0;
  // One page per screen, swiped side to side, with a page strip below.
  var strip = document.createElement('div');
  strip.className = 'pw-strip';
  body.parentNode.insertBefore(strip, body.nextSibling);

  function press(b, on) { b.setAttribute('aria-pressed', on ? 'true' : 'false'); b.classList.toggle('on', !!on); }
  function place() {
    var h = document.querySelector('.hdr');
    win.style.top = isFs() ? '0' : (h ? h.getBoundingClientRect().bottom : 0) + 'px';
  }
  function fitScale(v1) { return Math.min((body.clientWidth - 32) / v1.width, (body.clientHeight - 88) / v1.height); }
  function pageInto(n, z) {
    var slide = body.children[n - 1], my = gen;
    if (!doc || !slide) return Promise.resolve();
    var dpr = window.devicePixelRatio || 1;
    return doc.getPage(n).then(function (pg) {
      if (my !== gen) return;
      var vp = pg.getViewport({scale: fitScale(pg.getViewport({scale: 1})) * z});
      var c = document.createElement('canvas');
      c.className = 'pdfc'; c.width = vp.width * dpr; c.height = vp.height * dpr;
      var w = document.createElement('div');
      w.className = 'pg'; w.dataset.page = n;
      w.style.width = vp.width + 'px'; w.style.height = vp.height + 'px';
      var ink = document.createElement('canvas');
      ink.className = 'ink'; ink.width = c.width; ink.height = c.height;
      w.appendChild(c); w.appendChild(ink);
      return pg.render({canvasContext: c.getContext('2d'), viewport: vp,
                        transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null}).promise.then(function () {
        if (my !== gen) return;
        slide.innerHTML = ''; slide.appendChild(w); loadInk(ink, current, n);
        // Text line boxes (ink-canvas pixels) for the smart highlighter; scanned pages have none.
        pg.getTextContent().then(function (tc) {
          w._text = tc.items.filter(function (it) { return it.str && it.str.trim(); }).map(function (it) {
            var t = pdfjsLib.Util.transform(vp.transform, it.transform), h = Math.hypot(t[2], t[3]);
            return {x: t[4] * dpr, y: (t[5] - h) * dpr, w: it.width * vp.scale * dpr, h: h * 1.15 * dpr};
          });
        }).catch(function () {});
      });
    });
  }
  // Page scrubber (as iPad's own): a floating bar of small thumbnails sampled across the
  // document, the current page raised, and a "n of N" bubble while dragging.
  var bubble = document.createElement('div');
  bubble.className = 'pw-bubble'; bubble.hidden = true;
  strip.parentNode.appendChild(bubble);
  var MAX_T = 22, slots = [];
  function slotFor(n) { var best = 0; slots.forEach(function (p, i) { if (Math.abs(p - n) < Math.abs(slots[best] - n)) best = i; }); return best; }
  function thumbs() {
    var my = gen, k = Math.max(1, Math.min(total, MAX_T, Math.floor((body.clientWidth - 80) / 25)));
    slots = [];
    for (var i = 0; i < k; i++) slots.push(k === 1 ? 1 : Math.round(1 + i * (total - 1) / (k - 1)));
    var lane = document.createElement('div'); lane.className = 'lane'; strip.appendChild(lane);
    slots.forEach(function (n) {
      var c = document.createElement('canvas'); c.dataset.page = n; lane.appendChild(c);
    });
    var cur = document.createElement('canvas'); cur.className = 'cur'; lane.appendChild(cur);
    (function t(i) {
      if (my !== gen || i >= slots.length) return;
      doc.getPage(slots[i]).then(function (pg) {
        var c = lane.children[i], v1 = pg.getViewport({scale: 1}), vp = pg.getViewport({scale: 40 / v1.height});
        c.width = vp.width; c.height = vp.height;
        pg.render({canvasContext: c.getContext('2d'), viewport: vp}).promise.then(function () { t(i + 1); });
      });
    })(0);
    markCur();
  }
  function markCur() {
    var lane = strip.querySelector('.lane'); if (!lane || !doc) return;
    var cur = lane.querySelector('.cur'), my = gen, n = at;
    var slot = lane.children[slotFor(n)];
    cur.style.left = (slot.offsetLeft + slot.offsetWidth / 2) + 'px';
    doc.getPage(n).then(function (pg) {
      if (my !== gen || n !== at) return;
      var v1 = pg.getViewport({scale: 1}), vp = pg.getViewport({scale: 96 / v1.height});
      cur.width = vp.width; cur.height = vp.height;
      pg.render({canvasContext: cur.getContext('2d'), viewport: vp});
    });
  }
  function draw() {
    if (!current) return;
    place();
    var my = ++gen, url = current;
    body.innerHTML = ''; strip.innerHTML = '';
    lib().then(function (L) {
      return L.getDocument({url: url, standardFontDataUrl: BASE + 'standard_fonts/'}).promise;
    }).then(function (pdf) {
      if (my !== gen) return;
      doc = pdf; total = pdf.numPages; at = Math.min(at, total);
      for (var i = 0; i < total; i++) { var sl = document.createElement('div'); sl.className = 'slide'; body.appendChild(sl); }
      body.scrollLeft = (at - 1) * body.clientWidth;
      label();
      var order = [at];
      for (var n = 1; n <= total; n++) if (n !== at) order.push(n);
      (function next(i) { if (i < order.length && my === gen) pageInto(order[i], order[i] === at ? zoom : 1).then(function () { next(i + 1); }); })(0);
      thumbs();
    }).catch(function () { if (my === gen) body.textContent = 'This document could not be opened.'; });
  }
  function label() {
    pages.textContent = total ? at + ' / ' + total : '';
    var marks = store.get('avio-marks', {})[current] || [];
    press(markBtn, marks.indexOf(at) >= 0);
    markCur();
  }
  function open(url, name, from) {
    commitText(); undo = []; redo = [];
    current = url; total = 0; at = 1; zoom = 1; body.classList.remove('zoomed');
    title.textContent = name;
    pages.textContent = '';
    var ex = from && from.dataset.export, leg = from && from.dataset.exportLeg;
    exportBtn.hidden = !(ex || leg);
    exportBtn.setAttribute('href', ex || '#');
    if (leg && !ex) { exportBtn.dataset.sign = 'ffd'; exportBtn.dataset.leg = leg; }
    else { delete exportBtn.dataset.sign; delete exportBtn.dataset.leg; }
    win.classList.add('open');
    document.body.classList.add('pw-lock');
    press(nightBtn, store.get('avio-night', false));
    body.classList.toggle('night', store.get('avio-night', false));
    setPen(false);
    requestAnimationFrame(draw);
  }
  function close() {
    if (document.fullscreenElement || document.webkitFullscreenElement) exitFs();
    win.classList.remove('open', 'max');
    document.body.classList.remove('pw-lock');
    body.innerHTML = ''; strip.innerHTML = ''; current = null; doc = null; gen++;
  }
  function isFs() { return !!(document.fullscreenElement || document.webkitFullscreenElement) || win.classList.contains('max'); }
  function exitFs() {
    if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen();
    else if (document.webkitFullscreenElement && document.webkitExitFullscreen) document.webkitExitFullscreen();
  }
  function fsState() { win.classList.toggle('fs', isFs()); setTimeout(draw, 120); }
  function toggleFs() {
    if (isFs()) { exitFs(); win.classList.remove('max'); fsState(); return; }
    var req = win.requestFullscreen || win.webkitRequestFullscreen;
    // Where the browser has no element full screen (iPad home-screen apps), cover the window instead.
    var fallback = function () { win.classList.add('max'); fsState(); };
    if (!req) return fallback();
    try {
      var r = req.call(win);
      if (r && r.then) r.then(fsState, fallback); else fsState();
    } catch (e) { fallback(); }
  }
  ['fullscreenchange', 'webkitfullscreenchange'].forEach(function (ev) {
    document.addEventListener(ev, fsState);
  });

  // Page tools: the page in view follows the swipe; < >, arrows and the strip step pages.
  body.addEventListener('scroll', function () {
    if (zoom > 1 || !body.clientWidth) return;
    var n = Math.round(body.scrollLeft / body.clientWidth) + 1;
    if (n !== at && n >= 1 && n <= total) { at = n; label(); }
  });
  function show(n, smooth) {
    n = Math.max(1, Math.min(total, n));
    if (zoom > 1) { var was = at; zoom = 1; body.classList.remove('zoomed'); pageInto(was, 1); }
    at = n; label();
    body.scrollTo({left: (n - 1) * body.clientWidth, behavior: smooth ? 'smooth' : 'auto'});
  }
  function go(d) { show(at + d, true); }
  var scrubbing = false;
  function scrubTo(x) {
    var lane = strip.querySelector('.lane'); if (!lane || !total) return;
    var r = lane.getBoundingClientRect(), f = Math.max(0, Math.min(1, (x - r.left) / r.width));
    var n = Math.max(1, Math.min(total, Math.round(1 + f * (total - 1))));
    bubble.textContent = n + ' of ' + total.toLocaleString(); bubble.hidden = false;
    if (n !== at) show(n, false);
  }
  strip.addEventListener('pointerdown', function (e) { scrubbing = true; strip.setPointerCapture(e.pointerId); scrubTo(e.clientX); e.preventDefault(); });
  strip.addEventListener('pointermove', function (e) { if (scrubbing) scrubTo(e.clientX); });
  ['pointerup', 'pointercancel'].forEach(function (t) { strip.addEventListener(t, function () { scrubbing = false; setTimeout(function () { if (!scrubbing) bubble.hidden = true; }, 600); }); });

  // Pinch to zoom the page in view (the rest of the app never zooms): live preview, then a sharp re-render.
  // Zoomed, one finger pans the page; double tap returns to fit and swiping resumes.
  var pinch = null, lastTap = 0;
  function gap(t) { return Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY); }
  function slideNow() { return body.children[at - 1]; }
  body.addEventListener('touchstart', function (e) {
    if (e.touches.length !== 2 || pen) return;
    var sl = slideNow(), g = sl && sl.querySelector('.pg'); if (!g) return;
    var r = sl.getBoundingClientRect();
    pinch = {d: gap(e.touches), r: 1, sl: sl, g: g,
             mx: (e.touches[0].clientX + e.touches[1].clientX) / 2 - r.left,
             my: (e.touches[0].clientY + e.touches[1].clientY) / 2 - r.top,
             sx: sl.scrollLeft, sy: sl.scrollTop};
    body.classList.add('zoomed');
  }, {passive: true});
  body.addEventListener('touchmove', function (e) {
    if (!pinch || e.touches.length !== 2) return;
    e.preventDefault();
    var z = Math.max(1, Math.min(5, zoom * gap(e.touches) / pinch.d));
    pinch.r = z / zoom;
    pinch.g.style.zoom = pinch.r;
    pinch.sl.scrollLeft = (pinch.sx + pinch.mx) * pinch.r - pinch.mx;
    pinch.sl.scrollTop = (pinch.sy + pinch.my) * pinch.r - pinch.my;
  }, {passive: false});
  body.addEventListener('touchend', function (e) {
    if (pinch) {
      if (e.touches.length) return;
      var p = pinch; pinch = null;
      var z = Math.max(1, Math.min(5, zoom * p.r));
      if (Math.abs(z - zoom) < 0.02) { p.g.style.zoom = ''; body.classList.toggle('zoomed', zoom > 1); return; }
      zoom = z; body.classList.toggle('zoomed', zoom > 1);
      var left = p.sl.scrollLeft, top = p.sl.scrollTop;
      pageInto(at, zoom).then(function () { p.sl.scrollLeft = left; p.sl.scrollTop = top; });
      lastTap = 0;
      return;
    }
    if (pen || e.changedTouches.length !== 1 || e.touches.length) return;
    var now = Date.now();
    if (now - lastTap < 300 && zoom !== 1) { zoom = 1; body.classList.remove('zoomed'); pageInto(at, 1); lastTap = 0; return; }
    lastTap = now;
  });

  // Markup bar, as on iPad: undo/redo, pen, smart highlighter, eraser, text, line, arrow,
  // box, circle; three widths; colour swatches plus a custom colour; clear page.
  // Ink stays on this device, per document page.
  var tools = document.createElement('div');
  tools.className = 'pw-tools'; tools.hidden = true;
  var PEN_C = ['#111111', '#e8453c', '#1f6fe5', '#1f9d55', '#f08a24', '#8e44ec'],
      HI_C = ['#ffe14d', '#7cf27c', '#ff8ad8', '#7cd3ff', '#ffb347'];
  var WIDTH = {pen: [1.5, 3, 6], hi: [10, 15, 24], erase: [12, 24, 44], text: [14, 20, 30]};
  var mk = Object.assign({tool: 'pen', pen: PEN_C[1], hi: HI_C[0], w: 1}, store.get('avio-markup', {}));
  var I = function (d) { return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' + d + '</svg>'; };
  var TOOLS = [
    ['pen', 'Pen', I('<path d="M4 20l1-4L16 5l3 3L8 19z"/><path d="M14 7l3 3"/>')],
    ['hi', 'Highlighter', I('<path d="M6 15l7-11 5 3-7 11z"/><path d="M6 15l-1 5 4-2"/><path d="M4 22h16" stroke-width="3" opacity=".5"/>')],
    ['erase', 'Eraser', I('<path d="M8 20h12"/><path d="M4 15l9-10 7 7-8 8H8z"/><path d="M9 10l7 7"/>')],
    ['text', 'Text', I('<path d="M5 6V4h14v2"/><path d="M12 4v16"/><path d="M9 20h6"/>')],
    ['line', 'Line', I('<path d="M5 19L19 5"/>')],
    ['arrow', 'Arrow', I('<path d="M5 19L19 5"/><path d="M10 5h9v9"/>')],
    ['rect', 'Box', I('<rect x="4" y="6" width="16" height="12" rx="1"/>')],
    ['oval', 'Circle', I('<ellipse cx="12" cy="12" rx="8" ry="7"/>')]
  ];
  tools.innerHTML =
    '<button type="button" class="ic" data-do="undo" aria-label="Undo">' + I('<path d="M9 14L4 9l5-5"/><path d="M4 9h11a5 5 0 010 10h-3"/>') + '</button>' +
    '<button type="button" class="ic" data-do="redo" aria-label="Redo">' + I('<path d="M15 14l5-5-5-5"/><path d="M20 9H9a5 5 0 000 10h3"/>') + '</button>' +
    '<span class="sep"></span>' +
    TOOLS.map(function (t) { return '<button type="button" class="ic" data-tool="' + t[0] + '" aria-label="' + t[1] + '">' + t[2] + '</button>'; }).join('') +
    '<span class="sep"></span><span class="wd">' +
    [0, 1, 2].map(function (i) { return '<button type="button" data-w="' + i + '" aria-label="Width"><i style="width:' + (5 + i * 5) + 'px;height:' + (5 + i * 5) + 'px"></i></button>'; }).join('') +
    '</span><span class="sep"></span><span class="sw"></span>' +
    '<label class="c cust" aria-label="Custom colour"><input type="color"></label>' +
    '<span class="sep"></span><button type="button" class="ic" data-do="clear" aria-label="Clear page">' + I('<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/>') + '</button>';
  win.querySelector('.pw').appendChild(tools);
  var custom = tools.querySelector('.cust input');
  function colKey() { return mk.tool === 'hi' ? 'hi' : 'pen'; }
  function paintTools() {
    tools.querySelectorAll('[data-tool]').forEach(function (b) { b.classList.toggle('on', b.dataset.tool === mk.tool); });
    tools.querySelectorAll('[data-w]').forEach(function (b) { b.classList.toggle('on', +b.dataset.w === mk.w); });
    var list = colKey() === 'hi' ? HI_C : PEN_C, cur = mk[colKey()], erase = mk.tool === 'erase';
    tools.querySelector('.sw').innerHTML = erase ? '' : list.map(function (c) {
      return '<button type="button" class="c' + (c === cur ? ' on' : '') + '" data-c="' + c + '" style="background:' + c + '" aria-label="Colour"></button>';
    }).join('');
    var cl = tools.querySelector('.cust'); cl.hidden = erase;
    cl.classList.toggle('on', !erase && list.indexOf(cur) < 0); cl.style.background = list.indexOf(cur) < 0 ? cur : '';
    custom.value = cur;
    tools.querySelector('[data-do=undo]').disabled = !undo.length;
    tools.querySelector('[data-do=redo]').disabled = !redo.length;
    store.set('avio-markup', mk);
  }
  custom.addEventListener('input', function () { mk[colKey()] = custom.value; paintTools(); });

  // Undo/redo keep a picture of the page's ink from before each change.
  var undo = [], redo = [];
  function inkOf(page) { var w = body.querySelector('.pg[data-page="' + page + '"]'); return w && w.querySelector('.ink'); }
  function saveInk(c) { try { localStorage.setItem(inkKey(current, c.parentNode.dataset.page), c.toDataURL()); } catch (e) {} }
  function snap(c) { return {page: c.parentNode.dataset.page, url: c.toDataURL()}; }
  function remember(c) { undo.push(snap(c)); if (undo.length > 40) undo.shift(); redo = []; paintTools(); }
  function restore(from, to) {
    var s = from.pop(); if (!s) return;
    var c = inkOf(s.page); if (!c) { from.push(s); return; }
    to.push(snap(c));
    var im = new Image();
    im.onload = function () { var g = c.getContext('2d'); g.clearRect(0, 0, c.width, c.height); g.drawImage(im, 0, 0, c.width, c.height); saveInk(c); paintTools(); };
    im.src = s.url;
  }
  tools.addEventListener('click', function (e) {
    var b = e.target.closest('button'); if (!b) return;
    if (b.dataset.tool) { commitText(); mk.tool = b.dataset.tool; }
    if (b.dataset.w) mk.w = +b.dataset.w;
    if (b.dataset.c) mk[colKey()] = b.dataset.c;
    if (b.dataset.do === 'undo') restore(undo, redo);
    if (b.dataset.do === 'redo') restore(redo, undo);
    if (b.dataset.do === 'clear') {
      var c = inkOf(at); if (c) { remember(c); c.getContext('2d').clearRect(0, 0, c.width, c.height); saveInk(c); }
    }
    paintTools();
  });
  function setPen(on) { if (!on) commitText(); pen = on; press(penBtn, on); body.classList.toggle('inking', on); tools.hidden = !on; if (on) paintTools(); }

  // Text: tap to place a box, type, tap elsewhere to set it on the page.
  var textBox = null;
  function commitText() {
    if (!textBox) return;
    var t = textBox, v = t.el.value.trim(); textBox = null; t.el.remove();
    if (!v) return;
    remember(t.c);
    var g = t.c.getContext('2d'), size = WIDTH.text[mk.w] * t.k;
    g.save(); g.fillStyle = t.col; g.textBaseline = 'top'; g.font = '600 ' + size + 'px "Open Sans", sans-serif';
    v.split('\n').forEach(function (line, i) { g.fillText(line, t.x, t.y + i * size * 1.25); });
    g.restore(); saveInk(t.c);
  }
  function placeText(e, c) {
    var r = c.getBoundingClientRect(), k = c.width / r.width;
    var el = document.createElement('textarea');
    el.className = 'pw-text'; el.rows = 1;
    el.style.left = (e.clientX - r.left) + 'px'; el.style.top = (e.clientY - r.top - 6) + 'px';
    el.style.color = mk.pen; el.style.fontSize = WIDTH.text[mk.w] + 'px';
    c.parentNode.appendChild(el);
    textBox = {el: el, c: c, k: k, x: (e.clientX - r.left) * k, y: (e.clientY - r.top - 6 + 3) * k, col: mk.pen};
    el.addEventListener('input', function () { el.style.height = 'auto'; el.style.height = el.scrollHeight + 'px'; });
    setTimeout(function () { el.focus(); }, 0);
  }

  var stroke = null, SHAPES = {line: 1, arrow: 1, rect: 1, oval: 1};
  function pt(e) { return {x: (e.clientX - stroke.r.left) * stroke.k, y: (e.clientY - stroke.r.top) * stroke.k}; }
  body.addEventListener('pointerdown', function (e) {
    if (!pen) return;
    if (e.target.classList.contains('pw-text')) return;
    if (textBox) { commitText(); e.preventDefault(); return; }
    if (!e.target.classList.contains('ink')) return;
    var c = e.target;
    if (mk.tool === 'text') { e.preventDefault(); placeText(e, c); return; }
    var r = c.getBoundingClientRect(), k = c.width / r.width, g = c.getContext('2d');
    remember(c);
    stroke = {c: c, r: r, k: k, g: g, tool: mk.tool, pts: []};
    stroke.pts.push(pt(e));
    if (mk.tool === 'hi' || SHAPES[mk.tool]) stroke.snap = g.getImageData(0, 0, c.width, c.height);
    c.setPointerCapture(e.pointerId); e.preventDefault();
  });
  function style(g, k, tool) {
    g.lineCap = g.lineJoin = 'round';
    if (tool === 'erase') { g.globalCompositeOperation = 'destination-out'; g.strokeStyle = '#000'; g.lineWidth = WIDTH.erase[mk.w] * k; }
    else if (tool === 'hi') { g.globalAlpha = .38; g.strokeStyle = g.fillStyle = mk.hi; g.lineWidth = WIDTH.hi[mk.w] * k; g.lineCap = 'butt'; }
    else { g.strokeStyle = g.fillStyle = mk.pen; g.lineWidth = WIDTH.pen[mk.w] * k; }
  }
  function drawPath(g, pts, k, tool) {
    g.save(); style(g, k, tool);
    g.beginPath(); g.moveTo(pts[0].x, pts[0].y);
    for (var i = 1; i < pts.length; i++) g.lineTo(pts[i].x, pts[i].y);
    if (pts.length === 1) g.lineTo(pts[0].x + .1, pts[0].y);
    g.stroke(); g.restore();
  }
  function drawShape(s, p) {
    var g = s.g, a = s.pts[0];
    g.putImageData(s.snap, 0, 0);
    g.save(); style(g, s.k, 'pen'); g.beginPath();
    if (s.tool === 'rect') g.rect(a.x, a.y, p.x - a.x, p.y - a.y);
    else if (s.tool === 'oval') g.ellipse((a.x + p.x) / 2, (a.y + p.y) / 2, Math.abs(p.x - a.x) / 2, Math.abs(p.y - a.y) / 2, 0, 0, Math.PI * 2);
    else {
      g.moveTo(a.x, a.y); g.lineTo(p.x, p.y);
      if (s.tool === 'arrow') {
        var ang = Math.atan2(p.y - a.y, p.x - a.x), L = Math.max(14 * s.k, g.lineWidth * 4);
        g.moveTo(p.x - L * Math.cos(ang - .45), p.y - L * Math.sin(ang - .45)); g.lineTo(p.x, p.y);
        g.lineTo(p.x - L * Math.cos(ang + .45), p.y - L * Math.sin(ang + .45));
      }
    }
    g.stroke(); g.restore();
  }
  body.addEventListener('pointermove', function (e) {
    if (!stroke) return;
    var p = pt(e), s = stroke;
    if (SHAPES[s.tool]) { s.end = p; drawShape(s, p); return; }
    if (s.tool === 'hi') { s.pts.push(p); s.g.putImageData(s.snap, 0, 0); drawPath(s.g, s.pts, s.k, 'hi'); return; }
    drawPath(s.g, [s.pts[s.pts.length - 1], p], s.k, s.tool);
    s.pts.push(p);
  });
  // Smart highlight: text under the stroke gets an exact box per line; with no text
  // (scanned pages) a mostly level stroke becomes a straight bar.
  function finishHighlight(s) {
    s.g.putImageData(s.snap, 0, 0);
    var xs = s.pts.map(function (p) { return p.x; }), ys = s.pts.map(function (p) { return p.y; });
    var x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs), y0 = Math.min.apply(null, ys), y1 = Math.max.apply(null, ys);
    var text = s.c.parentNode._text || [], boxes = [], hw = WIDTH.hi[mk.w] * s.k;
    text.forEach(function (t) {
      var mid = t.y + t.h / 2;
      if (mid >= y0 - t.h * .6 && mid <= y1 + t.h * .6 && t.x < x1 && t.x + t.w > x0)
        boxes.push({x: Math.max(t.x, x0), y: t.y, w: Math.min(t.x + t.w, x1) - Math.max(t.x, x0), h: t.h});
    });
    s.g.save(); s.g.globalAlpha = .38; s.g.fillStyle = mk.hi;
    if (boxes.length) boxes.forEach(function (b) { s.g.fillRect(b.x, b.y, b.w, b.h); });
    else if (y1 - y0 < Math.max(18 * s.k, (x1 - x0) * .25)) { var cy = (y0 + y1) / 2; s.g.fillRect(x0, cy - hw / 2, x1 - x0, hw); }
    else { s.g.restore(); drawPath(s.g, s.pts, s.k, 'hi'); s.g.save(); }
    s.g.restore();
  }
  function endStroke() {
    if (!stroke) return;
    if (stroke.tool === 'hi') finishHighlight(stroke);
    if (SHAPES[stroke.tool] && !stroke.end) stroke.g.putImageData(stroke.snap, 0, 0);
    saveInk(stroke.c);
    stroke = null;
  }
  body.addEventListener('pointerup', endStroke);
  body.addEventListener('pointercancel', endStroke);

  document.addEventListener('click', function (e) {
    var t = e.target.closest('[data-pdf-open]');
    if (t) { e.preventDefault(); open(t.dataset.pdfOpen, t.dataset.title || '', t); }
  });
  win.querySelector('[data-pw-close]').addEventListener('click', close);
  win.querySelector('[data-pw-fs]').addEventListener('click', toggleFs);
  win.querySelector('[data-pw-prev]').addEventListener('click', function () { go(-1); });
  win.querySelector('[data-pw-next]').addEventListener('click', function () { go(1); });
  penBtn.addEventListener('click', function () { setPen(!pen); });
  nightBtn.addEventListener('click', function () {
    var on = !store.get('avio-night', false);
    store.set('avio-night', on); press(nightBtn, on); body.classList.toggle('night', on);
  });
  markBtn.addEventListener('click', function () {
    var all = store.get('avio-marks', {}), m = all[current] || [], i = m.indexOf(at);
    if (i >= 0) m.splice(i, 1); else m.push(at);
    all[current] = m; store.set('avio-marks', all); label();
  });
  exportBtn.addEventListener('click', function (e) { if (exportBtn.getAttribute('href') === '#') e.preventDefault(); });
  window.addEventListener('resize', function () { if (current) draw(); });
  document.addEventListener('keydown', function (e) {
    if (!win.classList.contains('open')) return;
    if (e.key === 'Escape' && !isFs()) close();
    if (e.key === 'ArrowRight' || e.key === 'PageDown') go(1);
    if (e.key === 'ArrowLeft' || e.key === 'PageUp') go(-1);
  });
  window.avioOpenPdf = open;
  var auto = document.querySelector('[data-autoopen]');
  if (auto) {
    var a = auto.querySelector('[data-kind="' + auto.dataset.autoopen + '"]');
    if (a) open(a.dataset.pdfOpen, a.dataset.title || '', a);
  }
})();

// Flightbox: filter messages, mark everything read.
(function () {
  var q = document.getElementById('fb-search');
  if (q) q.addEventListener('input', function () {
    var t = q.value.trim().toLowerCase();
    document.querySelectorAll('.fbm').forEach(function (m) {
      m.hidden = t && m.textContent.toLowerCase().indexOf(t) < 0;
    });
  });
  var all = document.getElementById('fb-read');
  if (all) all.addEventListener('click', function () {
    var urls = [].map.call(document.querySelectorAll('.fbm[data-ack]'), function (m) { return m.dataset.ack; });
    all.disabled = true;
    urls.reduce(function (p, u) { return p.then(function () { return avioPost(u); }); }, Promise.resolve())
      .then(function () { location.reload(); }, function () { location.reload(); });
  });
  var route = document.getElementById('copy-route');
  if (route) route.addEventListener('click', function () {
    var text = document.getElementById('atc-route').textContent.trim();
    (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject()).then(function () {
      route.classList.add('done'); setTimeout(function () { route.classList.remove('done'); }, 1200);
    }, function () {});
  });
})();

// Numeric keypad: iPad has no number-pad keyboard, so numeric fields get their own.
(function () {
  var pad = null, field = null;
  function build() {
    pad = document.createElement('div');
    pad.className = 'numpad';
    pad.innerHTML = ['1','2','3','4','5','6','7','8','9','.','0','del'].map(function (k) {
      return '<button type="button" data-k="' + k + '">' + (k === 'del' ? '&#9003;' : k) + '</button>';
    }).join('') + '<button type="button" class="done" data-k="done">Done</button>';
    // Keys act on press (no click), so taps never move focus, raise callouts or zoom; delete repeats while held.
    var repeat = null;
    function key(k) {
      if (!field) return;
      var v = field.value;
      if (k === 'done') { field.blur(); hide(); return; }
      if (k === 'del') v = v.slice(0, -1);
      else if (k === '.') { if (v.indexOf('.') < 0) v = (v || '0') + '.'; }
      else v += k;
      field.value = v;
      field.dispatchEvent(new Event('input', {bubbles: true}));
    }
    function stop() { if (repeat) { clearTimeout(repeat); clearInterval(repeat); repeat = null; } }
    pad.addEventListener('touchstart', function (e) { e.preventDefault(); }, {passive: false});
    pad.addEventListener('pointerdown', function (e) {
      e.preventDefault();
      var b = e.target.closest('button'); if (!b) return;
      var k = b.dataset.k; key(k);
      if (k === 'del') repeat = setTimeout(function () { repeat = setInterval(function () { key('del'); }, 90); }, 450);
    });
    ['pointerup', 'pointercancel', 'pointerleave'].forEach(function (t) { pad.addEventListener(t, stop); });
    pad.addEventListener('contextmenu', function (e) { e.preventDefault(); });
  }
  function show(input) {
    if (!pad) build();
    field = input;
    var dlg = input.closest('dialog[open]');
    (dlg || document.body).appendChild(pad);
    pad.hidden = false;
  }
  function hide() {
    if (pad) pad.hidden = true;
    field = null;
  }
  function numeric(el) { return el && el.matches && el.matches('input[inputmode="decimal"], input[data-numpad]'); }
  document.addEventListener('focusin', function (e) {
    if (!numeric(e.target)) return;
    e.target.setAttribute('data-numpad', '');
    e.target.setAttribute('inputmode', 'none');
    show(e.target);
  });
  document.addEventListener('focusout', function (e) {
    if (numeric(e.target)) setTimeout(function () { if (!numeric(document.activeElement)) hide(); }, 0);
  });
  function prep() {
    document.querySelectorAll('input[inputmode="decimal"]').forEach(function (el) {
      el.setAttribute('data-numpad', ''); el.setAttribute('inputmode', 'none');
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', prep); else prep();
  // Fields added later (navlog entry, RVSD) must never summon the system keyboard either.
  new MutationObserver(prep).observe(document.documentElement, {childList: true, subtree: true});
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') hide(); });
  document.addEventListener('close', function () { hide(); }, true);
})();

/* UTC / LT toggle: swaps every [data-lt][data-z] time; choice kept per device */
(function(){
  function apply(m){
    document.querySelectorAll('[data-lt][data-z]').forEach(function(e){ e.textContent = e.getAttribute(m === 'z' ? 'data-z' : 'data-lt'); });
    document.querySelectorAll('.tztog button').forEach(function(b){ b.classList.toggle('on', b.dataset.tz === m); });
  }
  var m = 'lt'; try { m = localStorage.getItem('avio.tz') || 'lt'; } catch(e) {}
  document.addEventListener('click', function(ev){
    var b = ev.target.closest && ev.target.closest('.tztog button'); if (!b) return;
    m = b.dataset.tz; try { localStorage.setItem('avio.tz', m); } catch(e) {}
    apply(m);
  });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function(){ apply(m); }); else apply(m);
})();

/* Preflight pill: countdown to STD, then +HH:MM past STD until OUT is recorded */
(function(){
  function pad(n){ return String(n).padStart(2, '0'); }
  function tick(){
    document.querySelectorAll('.ontime[data-std]').forEach(function(e){
      var d = Math.round((Date.now() / 1000 - +e.dataset.std) / 60), a = Math.abs(d);
      e.textContent = (d > 0 ? '+' : '\u2212') + pad(Math.floor(a / 60)) + ':' + pad(a % 60);
      e.classList.toggle('late', d > 0);
    });
  }
  tick(); setInterval(tick, 15000);
})();
