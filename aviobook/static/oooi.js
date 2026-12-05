// OOOI page: one tap per event; saved through MobileCCI's /fos/<id>/completion.
(() => {
  const page = document.getElementById("oooi");
  if (!page) return;
  const KEYS = ["out", "off", "on", "in"];
  const $ = id => document.getElementById("oooi-" + id);
  const status = $("status"), next = $("next");
  const saved = JSON.parse(page.dataset.oooi || "{}");
  const pad = n => String(n).padStart(2, "0");
  const hm = d => pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes());
  const mins = v => v ? +v.slice(0, 2) * 60 + +v.slice(3, 5) : null;
  const dur = m => pad(Math.floor(m / 60)) + ":" + pad(m % 60);
  const span = (a, b) => (a == null || b == null) ? null : ((b - a) % 1440 + 1440) % 1440;

  const outSaved = saved.out && new Date(saved.out);
  // Times count from the OUT date (today if OUT isn't logged), rolling past midnight.
  const baseDay = outSaved && !isNaN(outSaved) ? outSaved.toISOString().slice(0, 10) : new Date().toISOString().slice(0, 10);
  KEYS.forEach(k => {
    const d = saved[k] && new Date(saved[k]);
    $(k).value = d && !isNaN(d) ? hm(d) : "";
  });
  $("clear").disabled = !KEYS.some(k => saved[k]);

  function paint() {
    const v = Object.fromEntries(KEYS.map(k => [k, mins($(k).value)]));
    page.querySelectorAll("[data-span]").forEach(el => {
      const [a, b] = el.dataset.span.split("-");
      const m = span(v[a], v[b]);
      el.textContent = m == null ? "-" : dur(m);
    });
    page.querySelectorAll("tr[data-key]").forEach(tr => {
      const cell = tr.querySelector(".df"), ref = mins(tr.dataset.ref), val = v[tr.dataset.key];
      if (ref == null || val == null) { cell.textContent = "-"; cell.className = "df"; return; }
      let d = span(ref, val); if (d > 720) d -= 1440;
      cell.textContent = d === 0 ? "0" : (d > 0 ? "+" : "-") + (Math.abs(d) >= 60 ? dur(Math.abs(d)) : Math.abs(d));
      cell.className = "df " + (d > 0 ? "late" : "ok");
    });
    const todo = KEYS.find(k => v[k] == null);
    next.hidden = !todo;
    if (todo) next.textContent = todo.toUpperCase() + " NOW";
  }

  function instants() {
    const out = {};
    let day = new Date(baseDay + "T00:00:00Z"), last = null;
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
    page.querySelectorAll("button,input").forEach(b => { b.disabled = true; });
    try {
      const r = await fetch(page.dataset.url, {method, headers: {"Content-Type": "application/json"},
                                               body: body ? JSON.stringify(body) : undefined});
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || "Request failed (" + r.status + ")");
      location.reload();
    } catch (e) {
      status.textContent = e.message;
      page.querySelectorAll("button,input").forEach(b => { b.disabled = false; });
    }
  }
  const save = () => { if (!$("out").value) { status.textContent = "OUT is required."; return; } send("POST", instants()); };

  next.addEventListener("click", () => {
    const k = KEYS.find(key => !$(key).value);
    if (!k) return;
    if (k === "out") {
      // A fresh OUT starts the day now.
      const now = new Date();
      send("POST", {out: now.toISOString(), off: "", on: "", in: ""});
      return;
    }
    $(k).value = hm(new Date());
    save();
  });
  KEYS.forEach(k => $(k).addEventListener("change", () => { paint(); save(); }));
  $("clear").addEventListener("click", () => send("DELETE"));
  paint();
})();
