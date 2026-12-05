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
          var vp = pg.getViewport({scale: width / pg.getViewport({scale: 1}).width});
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
  var current = null, total = 0, at = 1, pen = false, want = 1, pending = false;

  function press(b, on) { b.setAttribute('aria-pressed', on ? 'true' : 'false'); b.classList.toggle('on', !!on); }
  function place() {
    var h = document.querySelector('.hdr');
    win.style.top = isFs() ? '0' : (h ? h.getBoundingClientRect().bottom : 0) + 'px';
  }
  function draw() {
    if (!current) return;
    place();
    if (!pending) want = at;
    pending = want > 1;
    render(body, current, Math.min(body.clientWidth - 32, 1100), false, function (n) { total = n; label(); },
           function (n, el) { if (pending && n === want) { body.scrollTop = el.offsetTop - 12; pending = false; } });
  }
  function label() {
    pages.textContent = total ? at + ' / ' + total : '';
    var marks = store.get('avio-marks', {})[current] || [];
    press(markBtn, marks.indexOf(at) >= 0);
  }
  function open(url, name, from) {
    current = url; total = 0; at = 1; pending = false;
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
    requestAnimationFrame(function () { body.scrollTop = 0; draw(); });
  }
  function close() {
    if (document.fullscreenElement || document.webkitFullscreenElement) exitFs();
    win.classList.remove('open', 'max');
    document.body.classList.remove('pw-lock');
    body.innerHTML = ''; current = null;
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

  // Page tools: track the page in view, step with < >.
  body.addEventListener('scroll', function () {
    if (pending) return;
    var mid = body.scrollTop + body.clientHeight / 3, n = 1;
    body.querySelectorAll('.pg').forEach(function (p) { if (p.offsetTop <= mid) n = +p.dataset.page; });
    if (n !== at) { at = n; label(); }
  });
  function go(d) {
    var p = body.querySelector('.pg[data-page="' + Math.max(1, Math.min(total, at + d)) + '"]');
    if (p) { body.scrollTo({top: p.offsetTop - 12, behavior: 'smooth'}); at = +p.dataset.page; label(); }
  }

  // Pen: draw on the page's ink layer; strokes stay on this device.
  function setPen(on) { pen = on; press(penBtn, on); body.classList.toggle('inking', on); }
  var stroke = null;
  body.addEventListener('pointerdown', function (e) {
    if (!pen || !e.target.classList.contains('ink')) return;
    var c = e.target, r = c.getBoundingClientRect(), k = c.width / r.width, g = c.getContext('2d');
    g.strokeStyle = '#e8453c'; g.lineWidth = 2.5 * k; g.lineCap = g.lineJoin = 'round';
    g.beginPath(); g.moveTo((e.clientX - r.left) * k, (e.clientY - r.top) * k);
    stroke = {c: c, r: r, k: k, g: g};
    c.setPointerCapture(e.pointerId); e.preventDefault();
  });
  body.addEventListener('pointermove', function (e) {
    if (!stroke) return;
    stroke.g.lineTo((e.clientX - stroke.r.left) * stroke.k, (e.clientY - stroke.r.top) * stroke.k);
    stroke.g.stroke();
  });
  function endStroke() {
    if (!stroke) return;
    try { localStorage.setItem(inkKey(current, stroke.c.parentNode.dataset.page), stroke.c.toDataURL()); } catch (e) {}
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
