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

  // Render url into box at the given CSS width; thumb renders page one only.
  function render(box, url, width, thumb, count) {
    var dpr = window.devicePixelRatio || 1;
    var run = (box._run || 0) + 1;
    box._run = run;
    box.innerHTML = '';
    return lib().then(function (L) {
      return L.getDocument({url: url, standardFontDataUrl: BASE + 'standard_fonts/'}).promise;
    }).then(function (pdf) {
      if (count) count.textContent = pdf.numPages + (pdf.numPages === 1 ? ' page' : ' pages');
      (function page(n) {
        if (box._run !== run || n > (thumb ? 1 : pdf.numPages)) return;
        pdf.getPage(n).then(function (pg) {
          var vp = pg.getViewport({scale: width / pg.getViewport({scale: 1}).width});
          var c = document.createElement('canvas');
          c.width = vp.width * dpr; c.height = vp.height * dpr;
          c.style.width = vp.width + 'px'; c.style.height = vp.height + 'px';
          box.appendChild(c);
          pg.render({canvasContext: c.getContext('2d'), viewport: vp,
                     transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null}).promise
            .then(function () { page(n + 1); });
        });
      })(1);
    }).catch(function () { if (!thumb) box.textContent = 'This document could not be opened.'; });
  }

  document.querySelectorAll('[data-pdf]').forEach(function (box) {
    var thumb = 'pdfThumb' in box.dataset;
    render(box, box.dataset.pdf, thumb ? box.clientWidth : Math.min(box.clientWidth - 24, 900), thumb,
           thumb ? null : document.querySelector('[data-pdf-pages]'));
    if (!thumb) {
      box.classList.add('tap');
      box.addEventListener('click', function () { open(box.dataset.pdf, box.getAttribute('aria-label') || ''); });
    }
  });

  var win = document.getElementById('pdfwin');
  if (!win) return;
  var body = win.querySelector('.pw-body'), title = win.querySelector('.pw-title'),
      pages = win.querySelector('.pw-pages'), fsBtn = win.querySelector('[data-pw-fs]');
  var current = null, zoom = 1;
  function draw() { if (current) render(body, current, Math.max(200, (body.clientWidth - 32) * zoom), false, pages); }
  function open(url, name) {
    current = url; zoom = 1;
    title.textContent = name;
    pages.textContent = '';
    win.classList.add('open');
    document.body.classList.add('pw-lock');
    requestAnimationFrame(draw);
  }
  function close() {
    if (document.fullscreenElement || document.webkitFullscreenElement) exitFs();
    win.classList.remove('open', 'max');
    document.body.classList.remove('pw-lock');
    body.innerHTML = ''; current = null; fsLabel();
  }
  function isFs() { return !!(document.fullscreenElement || document.webkitFullscreenElement) || win.classList.contains('max'); }
  function fsLabel() { fsBtn.lastChild.textContent = isFs() ? 'Exit full screen' : 'Enter full screen'; }
  function exitFs() {
    if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen();
    else if (document.webkitFullscreenElement && document.webkitExitFullscreen) document.webkitExitFullscreen();
  }
  function toggleFs() {
    if (isFs()) { exitFs(); win.classList.remove('max'); setTimeout(function () { fsLabel(); draw(); }, 150); return; }
    var req = win.requestFullscreen || win.webkitRequestFullscreen;
    var done = function () { setTimeout(function () { fsLabel(); draw(); }, 150); };
    // Where the browser has no element full screen (iPad home-screen apps), fill the window instead.
    var fallback = function () { win.classList.add('max'); done(); };
    if (!req) return fallback();
    try {
      var r = req.call(win);
      if (r && r.then) r.then(done, fallback); else done();
    } catch (e) { fallback(); }
  }
  ['fullscreenchange', 'webkitfullscreenchange'].forEach(function (ev) {
    document.addEventListener(ev, function () { fsLabel(); draw(); });
  });
  document.addEventListener('click', function (e) {
    var t = e.target.closest('[data-pdf-open]');
    if (t) { e.preventDefault(); open(t.dataset.pdfOpen, t.dataset.title || ''); }
  });
  win.querySelector('[data-pw-close]').addEventListener('click', close);
  fsBtn.addEventListener('click', toggleFs);
  win.querySelector('[data-pw-in]').addEventListener('click', function () { zoom = Math.min(3, zoom + 0.25); draw(); });
  win.querySelector('[data-pw-out]').addEventListener('click', function () { zoom = Math.max(0.5, zoom - 0.25); draw(); });
  win.addEventListener('click', function (e) { if (e.target === win) close(); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && win.classList.contains('open') && !isFs()) close(); });
  window.avioOpenPdf = open;
  var auto = document.querySelector('[data-autoopen]');
  if (auto) {
    var a = auto.querySelector('[data-kind="' + auto.dataset.autoopen + '"]');
    if (a) open(a.dataset.pdfOpen, a.dataset.title || '');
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
