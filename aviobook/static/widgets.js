// Preflight widgets: + picker (saved to the pilot's profile), calculator, converter, crosswind, D-ATIS.
(function () {
  var root = document.querySelector('.tiles'); if (!root) return;
  function dlg(id) { return document.getElementById(id); }
  document.querySelectorAll('.wdlg [data-close]').forEach(function (b) { b.addEventListener('click', function () { b.closest('dialog').close(); }); });

  root.addEventListener('click', function (ev) {
    var t = ev.target.closest('[data-widget]'); if (!t) return;
    var w = t.dataset.widget;
    if (w === 'add') dlg('w-add').showModal();
    else if (w === 'calc') dlg('w-calc').showModal();
    else if (w === 'conv') dlg('w-conv').showModal();
    else if (w === 'xwind') dlg('w-xwind').showModal();
    else if (w === 'duty') { dutyTick(); dlg('w-duty').showModal(); }
    else if (w === 'datis_o' || w === 'datis_d') showAtis(t.dataset.icao);
  });

  // Picker: move up/down, remove, add.
  var picker = dlg('w-add');
  if (picker) picker.addEventListener('click', function (ev) {
    var b = ev.target.closest('.wb'); if (!b) return;
    var row = b.closest('.wrow'), on = dlg('w-on'), off = dlg('w-off');
    if (b.classList.contains('up') && row.previousElementSibling) on.insertBefore(row, row.previousElementSibling);
    else if (b.classList.contains('dn') && row.nextElementSibling) on.insertBefore(row.nextElementSibling, row);
    else if (b.classList.contains('rm')) off.appendChild(row);
    else if (b.classList.contains('add')) on.appendChild(row);
  });
  var save = dlg('w-save');
  if (save) save.addEventListener('click', function () {
    var keys = [].map.call(dlg('w-on').querySelectorAll('.wrow'), function (r) { return r.dataset.k; });
    avioPost(root.dataset.save, {widgets: keys}).then(function () { location.reload(); });
  });

  // Calculator
  var out = dlg('calc-out'), cur = '0', acc = null, op = null, fresh = true;
  function show(v) { out.textContent = String(v).length > 12 ? (+v).toPrecision(10).replace(/\.?0+$/, '') : v; }
  function calc(a, b, o) { return o === '+' ? a + b : o === '−' ? a - b : o === '×' ? a * b : o === '÷' ? (b ? a / b : NaN) : b; }
  if (out) dlg('w-calc').addEventListener('click', function (ev) {
    var k = ev.target.dataset && ev.target.dataset.k; if (!k) return;
    if (/[0-9]/.test(k)) { cur = fresh || cur === '0' ? k : cur + k; fresh = false; }
    else if (k === '.') { if (fresh) { cur = '0.'; fresh = false; } else if (cur.indexOf('.') < 0) cur += '.'; }
    else if (k === '⌫') { cur = cur.length > 1 ? cur.slice(0, -1) : '0'; }
    else if (k === 'C') { cur = '0'; acc = null; op = null; fresh = true; }
    else if (k === '±') { cur = String(-parseFloat(cur)); }
    else if (k === '%') { cur = String(parseFloat(cur) / 100); }
    else {
      if (op && !fresh) { acc = calc(acc, parseFloat(cur), op); cur = String(+acc.toFixed(10)); }
      else if (!op) acc = parseFloat(cur);
      op = k === '=' ? null : k; fresh = true;
    }
    show(cur);
  });

  // Unit converter: either box converts the other
  var F = {'KG|LB': [2.20462, 0], 'L|USG': [0.264172, 0], 'M|FT': [3.28084, 0], 'KM|NM': [0.539957, 0], 'HPA|INHG': [0.0295300, 0]};
  function conv(pair, v, back) {
    if (pair === '°C|°F') return back ? (v - 32) * 5 / 9 : v * 9 / 5 + 32;
    var f = F[pair][0]; return back ? v / f : v * f;
  }
  document.querySelectorAll('.crow').forEach(function (row) {
    row.addEventListener('input', function (ev) {
      var a = row.querySelector('[data-u=a]'), b = row.querySelector('[data-u=b]');
      var src = ev.target, dst = src === a ? b : a, v = parseFloat(src.value);
      if (isNaN(v)) { dst.value = ''; return; }
      var r = conv(row.dataset.pair, v, src === b);
      dst.value = Math.abs(r) >= 100 ? r.toFixed(0) : r.toFixed(2);
    });
  });

  // Crosswind
  var xo = dlg('xw-out');
  if (xo) dlg('w-xwind').addEventListener('input', function () {
    var rwy = parseFloat(dlg('xw-rwy').value), dir = parseFloat(dlg('xw-dir').value), spd = parseFloat(dlg('xw-spd').value), gst = parseFloat(dlg('xw-gst').value);
    if (rwy > 0 && rwy <= 36) rwy *= 10;
    if (isNaN(rwy) || isNaN(dir) || isNaN(spd)) { xo.innerHTML = ''; return; }
    var a = (dir - rwy) * Math.PI / 180;
    function line(s, tag) {
      var x = s * Math.sin(a), h = s * Math.cos(a);
      return '<div><span class="lbl">' + tag + '</span>' + Math.round(Math.abs(x)) + ' KT ' + (x >= 0 ? 'FROM R' : 'FROM L') +
        ' · ' + (h >= 0 ? 'HEAD ' : 'TAIL ') + Math.round(Math.abs(h)) + ' KT</div>';
    }
    xo.innerHTML = line(spd, 'STEADY') + (isNaN(gst) ? '' : line(gst, 'GUST'));
  });

  // D-ATIS
  function esc(s) { return String(s).replace(/[&<>]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;'}[c]; }); }
  function showAtis(icao) {
    var body = dlg('datis-body'); dlg('datis-h').textContent = icao + ' D-ATIS'; body.textContent = 'Loading…';
    dlg('w-datis').showModal();
    fetch(root.dataset.datis.replace('ICAO', icao)).then(function (r) { return r.json(); }).then(function (j) {
      body.innerHTML = (j.atis || []).length ? j.atis.map(function (a) {
        return '<div class="ai"><div class="lbl">' + esc(a.type) + (a.code ? ' · INFO ' + esc(a.code) : '') + '</div><p>' + esc(a.text) + '</p></div>';
      }).join('') : '<p class="empty">No D-ATIS for ' + esc(icao) + '.</p>';
    }, function () { body.innerHTML = '<p class="empty">No D-ATIS for ' + esc(icao) + '.</p>'; });
  }

  // Duty clock: Part 117 FDP remaining from report, ticking live.
  function hm(ms) { var neg = ms < 0, m = Math.round(Math.abs(ms) / 60000); return (neg ? '-' : '') + Math.floor(m / 60) + ':' + ('0' + m % 60).slice(-2); }
  function z(d) { return ('0' + d.getUTCHours()).slice(-2) + ('0' + d.getUTCMinutes()).slice(-2) + 'Z'; }
  function dutyTick() {
    var now = Date.now(), tile = document.querySelector('.tile.duty[data-end]');
    if (tile) {
      var left = Date.parse(tile.dataset.end) - now, rep = Date.parse(tile.dataset.report);
      tile.querySelector('.dl').innerHTML = now < rep ? 'Report in<br>' + hm(rep - now) : 'FDP<br>' + hm(left);
      tile.classList.toggle('warn', now >= rep && left < 3600000);
    }
    var box = document.querySelector('#w-duty .duty-box[data-end]'); if (!box) return;
    var r = Date.parse(box.dataset.report), e = Date.parse(box.dataset.end), rl = box.dataset.release && Date.parse(box.dataset.release);
    document.getElementById('duty-left').textContent = now < r ? hm(e - r) : hm(e - now);
    box.classList.toggle('warn', now >= r && e - now < 3600000);
    document.getElementById('duty-fill').style.width = Math.max(0, Math.min(100, (now - r) / (e - r) * 100)) + '%';
    document.getElementById('duty-endz').textContent = z(new Date(e));
    if (rl) {
      document.getElementById('duty-rls').style.left = Math.max(0, Math.min(100, (rl - r) / (e - r) * 100)) + '%';
      document.getElementById('duty-rlsz').textContent = z(new Date(rl));
      document.getElementById('duty-margin').textContent = hm(e - rl) + ' MARGIN';
    }
  }
  dutyTick(); setInterval(dutyTick, 20000);
})();
