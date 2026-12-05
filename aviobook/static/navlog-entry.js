(() => {
  const dialog = document.querySelector("#fix-dialog");
  if (!dialog) return;
  const get = id => dialog.querySelector("#fix-" + id);
  const fuel = get("fuel"), utc = get("utc"), status = get("status"), form = get("form");
  const clear = get("clear");
  let current, saving = false;
  document.addEventListener("click", event => {
    const button = event.target.closest(".fix-entry");
    if (!button) return;
    current = button;
    const fix = button.dataset;
    get("title").textContent = fix.ident + " · Waypoint check";
    get("planned").textContent = "Planned elapsed " + (fix.et || "—") + " · Planned FOB " + (fix.plannedFuel || "—");
    const details = get("details");
    details.replaceChildren();
    for (const [key, value] of JSON.parse(fix.details)) {
      if (value == null || value === "") continue;
      const field = document.createElement("div");
      const label = document.createElement("dt");
      const reading = document.createElement("dd");
      label.textContent = key;
      reading.textContent = value;
      field.append(label, reading);
      details.append(field);
    }
    fuel.value = fix.fuel;
    utc.value = fix.utc;
    clear.hidden = !fix.fuel && !fix.utc;
    status.textContent = "";
    dialog.showModal();
  });
  async function save(remove) {
    if (saving || !current) return;
    saving = true;
    form.querySelectorAll("button").forEach(button => { button.disabled = true; });
    status.textContent = "Saving entry…";
    try {
      await avioPost(current.dataset.url, {
        flight_id: Number(dialog.dataset.flightId), plan: dialog.dataset.plan,
        fuel: remove || fuel.value === "" ? null : fuel.valueAsNumber,
        utc: remove ? "" : utc.value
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
