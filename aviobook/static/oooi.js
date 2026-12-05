// OOOI times for one leg, saved through MobileCCI's /fos/<id>/completion.
(() => {
  const dialog = document.getElementById("oooi-dialog");
  const open = document.getElementById("oooi-open");
  if (!dialog || !open) return;
  const KEYS = ["out", "off", "on", "in"];
  const $ = id => document.getElementById("oooi-" + id);
  const status = $("status");
  const saved = JSON.parse(dialog.dataset.oooi || "{}");
  const pad = n => String(n).padStart(2, "0");
  const ymd = d => d.getUTCFullYear() + "-" + pad(d.getUTCMonth() + 1) + "-" + pad(d.getUTCDate());
  const hm = d => pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes());

  function fill() {
    const first = KEYS.map(k => saved[k] && new Date(saved[k])).find(d => d && !isNaN(d));
    $("date").value = first ? ymd(first) : (dialog.dataset.date || ymd(new Date()));
    KEYS.forEach(k => {
      const d = saved[k] && new Date(saved[k]);
      $(k).value = d && !isNaN(d) ? hm(d) : "";
    });
    $("clear").hidden = !KEYS.some(k => saved[k]);
    status.textContent = "";
  }

  open.addEventListener("click", () => { fill(); dialog.showModal(); });
  $("cancel").addEventListener("click", () => dialog.close());
  dialog.querySelectorAll("[data-now]").forEach(b => b.addEventListener("click", () => {
    const now = new Date();
    if (!KEYS.some(k => $(k).value)) $("date").value = ymd(now);
    $(b.dataset.now).value = hm(now);
  }));

  // Each time is on the OUT date, rolling to the next day past midnight.
  function instants() {
    const out = {};
    let day = new Date($("date").value + "T00:00:00Z"), last = null;
    for (const k of KEYS) {
      const v = $(k).value;
      if (!v) { out[k] = ""; continue; }
      let t = new Date(day.toISOString().slice(0, 10) + "T" + v + ":00Z");
      if (last && t < last) { day = new Date(day.getTime() + 864e5); t = new Date(t.getTime() + 864e5); }
      out[k] = t.toISOString();
      last = t;
    }
    return out;
  }

  async function send(method, body) {
    status.textContent = "";
    dialog.querySelectorAll("button").forEach(b => { b.disabled = true; });
    try {
      const r = await fetch(dialog.dataset.url, {method, headers: {"Content-Type": "application/json"},
                                                 body: body ? JSON.stringify(body) : undefined});
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || "Request failed (" + r.status + ")");
      location.reload();
    } catch (e) {
      status.textContent = e.message;
      dialog.querySelectorAll("button").forEach(b => { b.disabled = false; });
    }
  }

  $("form").addEventListener("submit", e => {
    e.preventDefault();
    if (!$("out").value) { status.textContent = "OUT is required."; return; }
    send("POST", instants());
  });
  $("clear").addEventListener("click", () => send("DELETE"));
})();
