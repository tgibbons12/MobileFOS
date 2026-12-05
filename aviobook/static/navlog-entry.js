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
    if (!swipe.tracking && (dy > 8 || dx > 18)) {
      swipe = null;
      return;
    }
    if (dx < -18 && dy <= 8) swipe.tracking = true;
    if (swipe.tracking) swipe.row.classList.toggle("is-swiping", dx < -30 && dy < 30);
  });

  function finishSwipe(event) {
    if (swipe?.id !== event.pointerId) return;
    const { row, tracking, x, y } = swipe;
    swipe = null;
    row.classList.remove("is-swiping");
    if (event.type !== "pointerup" || !tracking) return;
    ignoreSwipeClick = true;
    if (event.clientX - x < -60 && Math.abs(event.clientY - y) < 30) {
      openEditor(row.querySelector(".fix-entry"));
    }
  }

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
    const toggle = row.querySelector(".fix-expand");
    const detail = document.getElementById(toggle.getAttribute("aria-controls"));
    detail.hidden = !detail.hidden;
    toggle.setAttribute("aria-expanded", String(!detail.hidden));
  });

  function openEditor(button) {
    if (dialog.open) return;
    current = button;
    const fix = button.dataset;
    get("title").textContent = fix.ident + " · Waypoint log";
    get("planned-fl").textContent = "Plan: " + (fix.plannedFl || "—");
    get("planned-utc").textContent = "Plan: " + (fix.plannedUtc || "—");
    get("planned-fuel").textContent = "Plan: " + (fix.plannedFuel || "—");
    fl.value = fix.fl;
    fuel.value = fix.fuel;
    utc.value = fix.utc;
    nextUtc.value = fix.nextUtc;
    nextUtc.disabled = !fix.nextIdent;
    get("next-field").hidden = nextUtc.disabled;
    get("next-label").textContent = "ETA at " + fix.nextIdent + " (UTC)";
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

  form.addEventListener("submit", event => { event.preventDefault(); save(false); });
  clear.addEventListener("click", () => save(true));
  get("cancel").addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", event => { if (saving) event.preventDefault(); });
})();
