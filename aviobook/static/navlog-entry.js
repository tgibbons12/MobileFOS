(() => {
  const dialog = document.querySelector("#fix-dialog");
  if (!dialog) return;
  const get = id => dialog.querySelector("#fix-" + id);
  const fl = get("fl");
  const fuel = get("fuel");
  const utc = get("utc");
  const nextUtc = get("next-utc");
  const status = get("status");
  const form = get("form");
  const clear = get("clear");
  let current, saving = false;

  const table = document.querySelector(".navlog-table");
  let swipe, ignoreSwipeClick = false;

  table.addEventListener("pointerdown", event => {
    if (event.pointerType !== "touch" || !event.isPrimary) return;
    const row = event.target.closest(".navlog-fix");
    if (row) swipe = { row, id: event.pointerId, x: event.clientX, y: event.clientY, tracking: false };
  });

  table.addEventListener("pointermove", event => {
    if (swipe?.id !== event.pointerId) return;
    const dx = event.clientX - swipe.x;
    const dy = Math.abs(event.clientY - swipe.y);
    if (!swipe.tracking && dy > 8) {
      swipe = null;
      return;
    }
    if (Math.abs(dx) > 18 && dy <= 8) swipe.tracking = true;
    if (swipe.tracking) swipe.row.classList.toggle("is-swiping", dx < -30 && dy < 30);
  });

  function finishSwipe(event) {
    if (swipe?.id !== event.pointerId) return;
    const { row, tracking, x, y } = swipe;
    swipe = null;
    row.classList.remove("is-swiping");
    if (event.type !== "pointerup" || !tracking) return;
    ignoreSwipeClick = true;
    const dx = event.clientX - x;
    if (Math.abs(event.clientY - y) >= 30) return;
    if (dx < -60) openEditor(row.querySelector(".fix-entry"));
    else if (dx > 60) addDot(row);
  }

  // Long press on a waypoint confirms it too.
  let press;
  const stopPress = () => { clearTimeout(press); press = null; };
  table.addEventListener("pointerdown", event => {
    const row = event.target.closest(".navlog-fix");
    if (!row || event.target.closest(".fix-entry")) return;
    stopPress();
    press = setTimeout(() => { press = null; ignoreSwipeClick = true; openMenu(row); }, 550);
  });
  ["pointermove", "pointerup", "pointercancel", "pointerleave"].forEach(type =>
    table.addEventListener(type, event => { if (type !== "pointermove" || Math.abs(event.movementX) + Math.abs(event.movementY) > 2) stopPress(); }));
  table.addEventListener("contextmenu", event => { if (event.target.closest(".navlog-fix")) event.preventDefault(); });

  table.addEventListener("pointerup", finishSwipe);
  table.addEventListener("pointercancel", finishSwipe);
  document.addEventListener("pointerdown", () => { ignoreSwipeClick = false; }, true);
  table.addEventListener("click", event => {
    if (ignoreSwipeClick && event.detail) return;
    const row = event.target.closest(".navlog-fix");
    if (!row) return;
    if (event.target.closest(".fix-entry")) {
      openEditor(row.querySelector(".fix-entry"));
      return;
    }
    toggleRow(row);
  });

  function toggleRow(row, open) {
    const toggle = row.querySelector(".fix-expand");
    const detail = document.getElementById(toggle.getAttribute("aria-controls"));
    detail.hidden = open === undefined ? !detail.hidden : !open;
    toggle.setAttribute("aria-expanded", String(!detail.hidden));
  }

  const all = document.querySelector("#fix-all");
  if (all) all.addEventListener("click", () => {
    const rows = [...table.querySelectorAll(".navlog-fix")];
    const open = rows.some(row => row.querySelector(".fix-expand").getAttribute("aria-expanded") !== "true");
    rows.forEach(row => toggleRow(row, open));
  });

  function openEditor(button) {
    if (dialog.open) return;
    current = button;
    const fix = button.dataset;
    get("ident").textContent = fix.ident;
    get("planned-fl").textContent = fix.plannedFl || "-";
    get("planned-utc").textContent = fix.plannedUtc || "-";
    get("planned-fuel").textContent = fix.plannedFuel || "-";
    // Unlogged waypoints open with the plan values, ready to confirm.
    fl.value = fix.fl || fix.plannedFl;
    fuel.value = fix.fuel || (fix.plannedFuel || "").replace(/,/g, "");
    utc.value = fix.utc || fix.plannedUtc;
    nextUtc.value = fix.nextUtc;
    nextUtc.disabled = !fix.nextIdent;
    get("next-field").hidden = nextUtc.disabled;
    clear.hidden = ![fix.fl, fix.fuel, fix.utc, fix.nextUtc].some(Boolean);
    status.textContent = "";
    dialog.showModal();
  }

  async function save(remove) {
    if (saving || !current) return;
    saving = true;
    form.querySelectorAll("button").forEach(button => { button.disabled = true; });
    status.textContent = "Saving entry…";
    try {
      await avioPost(current.dataset.url, {
        flight_id: Number(dialog.dataset.flightId),
        plan: dialog.dataset.plan,
        fl: remove || fl.value === "" ? null : fl.valueAsNumber,
        fuel: remove || fuel.value === "" ? null : fuel.valueAsNumber,
        utc: remove ? "" : utc.value,
        next_utc: remove || nextUtc.disabled ? "" : nextUtc.value
      });
      history.replaceState(null, "", "#waypoint-" + current.dataset.fix);
      location.reload();
    } catch (error) {
      status.textContent = error.message;
      saving = false;
      form.querySelectorAll("button").forEach(button => { button.disabled = false; });
    }
  }

  // --- waypoint tools: dots, notes, direct to, added waypoints, divert (kept on this device) ---
  const KEY = "avio-nav:" + dialog.dataset.plan;
  const load = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) { return {}; } };
  const store = st => { try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {} };
  const rows = () => [...table.querySelectorAll("tr.navlog-fix")];
  const idx = row => Number(row.id.replace("waypoint-", ""));

  function paint() {
    const st = load();
    table.querySelectorAll("tr.nv-added").forEach(r => r.remove());
    rows().forEach(row => {
      const i = idx(row);
      const n = (st.dots || {})[i] || 0;
      row.querySelector(".fx-dots").textContent = n ? " " + "●".repeat(n) : "";
      const note = (st.notes || {})[i] || "";
      const nb = row.querySelector(".fx-note");
      nb.textContent = note; nb.hidden = !note;
      const d = st.direct;
      row.classList.toggle("skipped", !!d && i > d.from && i < d.to);
      row.classList.toggle("diverted", !!st.divert && i > st.divert.at);
    });
    const cols = table.querySelector("tr.navlog-fix").children.length;
    const blank = "<td>-</td>".repeat(cols - 2);
    (st.added || []).forEach(a => {
      const after = document.getElementById("waypoint-" + a.after);
      if (!after) return;
      const detail = document.getElementById("fix-info-" + a.after);
      const tr = document.createElement("tr");
      tr.className = "navlog-fix nv-added";
      tr.innerHTML = '<th scope="row"><span class="fix-expand"><span class="fx-id"></span></span></th>' + blank + '<td class="navlog-action"></td>';
      tr.querySelector(".fx-id").textContent = a.ident;
      (detail || after).after(tr);
    });
    if (st.divert) {
      const tr = document.createElement("tr");
      tr.className = "navlog-fix nv-added nv-divert";
      tr.innerHTML = '<th scope="row"><span class="fix-expand"><span class="fx-id"></span></span></th>' + "<td>-</td>".repeat(cols - 2) + '<td class="navlog-action"></td>';
      tr.querySelector(".fx-id").textContent = "DIVERT " + st.divert.to;
      table.querySelector("tbody").appendChild(tr);
    }
  }

  function addDot(row) {
    const st = load(), i = idx(row);
    st.dots = st.dots || {};
    st.dots[i] = ((st.dots[i] || 0) + 1) % 4;
    store(st); paint();
  }

  const menu = document.querySelector("#fix-menu");
  let menuRow = null;
  function openMenu(row) {
    menuRow = row;
    const r = row.getBoundingClientRect();
    menu.hidden = false;
    menu.style.top = Math.min(window.innerHeight - menu.offsetHeight - 70, Math.max(70, r.top + r.height / 2 - menu.offsetHeight / 2)) + "px";
    menu.style.left = Math.min(window.innerWidth - menu.offsetWidth - 16, r.left + r.width * 0.42) + "px";
    row.classList.add("menu-on");
    const alts = (table.dataset.alternates || "").split(",").filter(Boolean);
    menu.querySelector('[data-act="divert"]').disabled = !alts.length;
  }
  function closeMenu() { menu.hidden = true; if (menuRow) menuRow.classList.remove("menu-on"); }
  document.addEventListener("pointerdown", e => { if (!menu.hidden && !menu.contains(e.target)) closeMenu(); });

  const ask = document.querySelector("#fix-ask"), askInput = ask.querySelector("#ask-input"), askSelect = ask.querySelector("#ask-select");
  let askDone = null;
  function askFor(title, label, value, choices, done) {
    ask.querySelector("#ask-title").textContent = title;
    ask.querySelector("#ask-label").textContent = label;
    askInput.hidden = !!choices; askSelect.hidden = !choices;
    if (choices) askSelect.innerHTML = choices.map(c => `<option>${c}</option>`).join("");
    else askInput.value = value || "";
    askDone = done;
    ask.showModal();
    (choices ? askSelect : askInput).focus();
  }
  ask.querySelector("#ask-form").addEventListener("submit", e => {
    e.preventDefault();
    const v = (askSelect.hidden ? askInput.value : askSelect.value).trim();
    ask.close();
    if (askDone) askDone(v);
  });
  ask.querySelector("#ask-cancel").addEventListener("click", () => ask.close());

  menu.addEventListener("click", e => {
    const b = e.target.closest("[data-act]");
    if (!b || !menuRow) return;
    const row = menuRow, i = idx(row), ident = row.querySelector(".fx-id").textContent;
    closeMenu();
    const st = load();
    if (b.dataset.act === "confirm") openEditor(row.querySelector(".fix-entry"));
    if (b.dataset.act === "note") askFor("NOTE\n" + ident, "NOTE", (st.notes || {})[i], null, v => {
      st.notes = st.notes || {}; if (v) st.notes[i] = v; else delete st.notes[i]; store(st); paint();
    });
    if (b.dataset.act === "edit") askFor("EDIT ROUTE\nAFTER " + ident, "WAYPOINT", "", null, v => {
      if (!v) return; st.added = st.added || []; st.added.push({after: i, ident: v.toUpperCase()}); store(st); paint();
    });
    if (b.dataset.act === "direct") {
      const logged = rows().filter(r => r.classList.contains("logged")).map(idx);
      const from = logged.length ? Math.max(...logged) : 0;
      st.direct = i > from ? {from, to: i} : null; store(st); paint();
    }
    if (b.dataset.act === "divert") askFor("DIVERT", "ALTERNATE", "", (table.dataset.alternates || "").split(",").filter(Boolean), v => {
      st.divert = v ? {at: i, to: v} : null; store(st); paint();
    });
  });
  paint();

  form.addEventListener("submit", event => { event.preventDefault(); save(false); });
  clear.addEventListener("click", () => save(true));
  get("cancel").addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", event => { if (saving) event.preventDefault(); });
})();
