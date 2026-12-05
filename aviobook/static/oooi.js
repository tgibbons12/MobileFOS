// OOOI page: times saved through MobileCCI's /fos/<id>/completion.
(() => {
  const page = document.getElementById("oooi");
  if (!page) return;
  const KEYS = ["out", "off", "on", "in"];
  const $ = id => document.getElementById("oooi-" + id);
  const status = $("status");
  const saved = JSON.parse(page.dataset.oooi || "{}");
  const pad = n => String(n).padStart(2, "0");
  const ymd = d => d.getUTCFullYear() + "-" + pad(d.getUTCMonth() + 1) + "-" + pad(d.getUTCDate());
  const hm = d => pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes());
  const mins = v => v ? +v.slice(0, 2) * 60 + +v.slice(3, 5) : null;
  const dur = m => pad(Math.floor(m / 60)) + ":" + pad(m % 60);

  const first = KEYS.map(k => saved[k] && new Date(saved[k])).find(d => d && !isNaN(d));
  $("date").value = first ? ymd(first) : (page.dataset.date || ymd(new Date()));
  KEYS.forEach(k => {
    const d = saved[k] && new Date(saved[k]);
    $(k).value = d && !isNaN(d) ? hm(d) : "";
  });
  $("clear").disabled = !KEYS.some(k => saved[k]);

  // Minutes from a to b, across midnight.
  const span = (a, b) => (a == null || b == null) ? null : ((b - a) % 1440 + 1440) % 1440;
  const diff = (ref, v) => { if (ref == null || v == null) return null; const d = span(ref, v); return d > 720 ? d - 1440 : d; };

  function paint() {
    const v = Object.fromEntries(KEYS.map(k => [k, mins($(k).value)]));
    page.querySelectorAll("[data-span]").forEach(el => {
      const [a, b] = el.dataset.span.split("-");
      const m = span(v[a], v[b]);
      el.textContent = m == null ? "-" : dur(m);
    });
    [["out", page.dataset.std], ["in", page.dataset.sta]].forEach(([k, ref]) => {
      const pill = page.querySelector(`[data-key="${k}"] .pill`);
      const d = diff(mins(ref), v[k]);
      pill.hidden = d == null;
      if (d == null) return;
      const m = Math.abs(d), txt = m >= 60 ? dur(m) : String(m);
      pill.textContent = d > 0 ? "LATE +" + txt : d < 0 ? "EARLY -" + txt : "ON TIME";
      pill.className = "pill " + (d > 0 ? "late" : "ok");
    });
    KEYS.forEach(k => {
      page.querySelector(`[data-key="${k}"]`).classList.toggle("set", v[k] != null);
      page.querySelector(`[data-step="${k}"]`).classList.toggle("done", v[k] != null);
    });
  }
  KEYS.forEach(k => $(k).addEventListener("input", paint));
  page.querySelectorAll("[data-now]").forEach(b => b.addEventListener("click", () => {
    const now = new Date();
    if (!KEYS.some(k => $(k).value)) $("date").value = ymd(now);
    $(b.dataset.now).value = hm(now);
    paint();
  }));
  const sched = span(mins(page.dataset.std), mins(page.dataset.sta));
  if (sched != null) $("sched").textContent = dur(sched);
  paint();

  // Each time is on the OUT date, rolling to the next day past midnight.
  function instants() {
    const out = {};
    let day = new Date($("date").value + "T00:00:00Z"), last = null;
    for (const k of KEYS) {
      const val = $(k).value;
      if (!val) { out[k] = ""; continue; }
      let t = new Date(day.toISOString().slice(0, 10) + "T" + val + ":00Z");
      if (last && t < last) { day = new Date(day.getTime() + 864e5); t = new Date(t.getTime() + 864e5); }
      out[k] = t.toISOString();
      last = t;
    }
    return out;
  }

  async function send(method, body) {
    status.textContent = "";
    const buttons = page.querySelectorAll("button");
    buttons.forEach(b => { b.disabled = true; });
    try {
      const r = await fetch(page.dataset.url, {method, headers: {"Content-Type": "application/json"},
                                               body: body ? JSON.stringify(body) : undefined});
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || "Request failed (" + r.status + ")");
      location.reload();
    } catch (e) {
      status.textContent = e.message;
      buttons.forEach(b => { b.disabled = false; });
    }
  }
  $("save").addEventListener("click", () => {
    if (!$("out").value) { status.textContent = "OUT is required."; return; }
    send("POST", instants());
  });
  $("clear").addEventListener("click", () => send("DELETE"));
})();
