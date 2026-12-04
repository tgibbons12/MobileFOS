(() => {
  const root = document.getElementById("av-library");
  if (!root) return;
  const get = id => root.querySelector("#library-" + id);
  const pack = get("pack"), query = get("query"), days = get("days");
  const results = get("results"), status = get("status"), notice = get("notice");
  const add = get("add"), brief = get("brief"), duty = get("duty");
  const pageSize = 30;
  let matches = [], page = 0, selection = null, listing = 0, detail = 0;
  const params = new URLSearchParams(location.search);

  function element(tag, value) {
    const el = document.createElement(tag);
    el.textContent = value == null || value === "" ? "—" : String(value);
    return el;
  }

  async function json(url, options) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || "Could not load this pairing.");
    return data;
  }

  function packURL() {
    return "/pbs/packs/" + pack.value.split("|").map(encodeURIComponent).join("/") + "/sequences";
  }

  function address(seq) {
    const url = new URL(location.href);
    url.searchParams.set("pack", pack.value);
    for (const [key, value] of [["q", query.value], ["days", days.value], ["seq", seq]]) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    history.replaceState(null, "", url);
  }

  function resetPreview() {
    ++detail;
    selection = null;
    get("title").textContent = "Select a pairing";
    get("meta").textContent = "Trip preview";
    notice.textContent = "Select a sequence to review its duty days and flight legs.";
    brief.replaceChildren();
    duty.replaceChildren();
    add.hidden = true;
  }

  function renderResults() {
    const begin = page * pageSize;
    results.replaceChildren(...matches.slice(begin, begin + pageSize).map(item => {
      const li = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("aria-pressed", String(selection?.seq === String(item.seq)));
      button.append(element("strong", "SEQ " + item.seq),
                    element("span", (item.routing || []).join(" → ")),
                    element("small", item.days + " d · " + item.legs + " legs"));
      button.addEventListener("click", () => openSequence(String(item.seq)));
      li.append(button);
      return li;
    }));
    get("pages").hidden = matches.length <= pageSize;
    get("prev").disabled = page === 0;
    get("next").disabled = begin + pageSize >= matches.length;
    get("page").textContent = (begin + 1) + "–" + Math.min(begin + pageSize, matches.length);
  }

  function dutyDay(day) {
    const section = document.createElement("section");
    const head = element("h3", "Day " + day.duty_day + (day.date ? " · " + day.date : ""));
    const timings = element("p", "Report " + (day.report || "—") + " · Release " + (day.release || "—"));
    const table = document.createElement("table");
    const header = table.createTHead().insertRow();
    for (const label of ["Flight", "From", "To", "Out", "In", "Aircraft"]) {
      const th = element("th", label);
      th.scope = "col";
      header.append(th);
    }
    const body = table.createTBody();
    for (const leg of day.legs || []) {
      const row = body.insertRow();
      for (const value of [leg.flight_number || leg.flight || leg.flt, leg.origin, leg.destination,
                           leg.dep_local, leg.arr_local, leg.equipment || leg.fleet_type_icao]) {
        row.append(element("td", value));
      }
    }
    const scroll = document.createElement("div");
    scroll.className = "av-duty-table";
    scroll.append(table);
    section.append(head, timings, scroll);
    return section;
  }

  async function openSequence(seq) {
    resetPreview();
    const version = detail;
    const url = packURL() + "/" + encodeURIComponent(seq);
    address(seq);
    notice.textContent = "Loading sequence…";
    try {
      const data = await json(url);
      if (version !== detail) return;
      selection = {seq, url};
      get("title").textContent = "SEQ " + seq;
      get("meta").textContent = pack.selectedOptions[0].textContent;
      notice.textContent = "";
      brief.append(...[["Days", data.days], ["Block", data.block], ["Pay", data.tpay], ["Time away", data.tafb]]
        .map(([label, value]) => {
          const item = document.createElement("dl");
          item.append(element("dt", label), element("dd", value));
          return item;
        }));
      duty.replaceChildren(...(data.duty_days || []).map(dutyDay));
      add.hidden = false;
      add.disabled = false;
      for (const button of results.querySelectorAll("button")) {
        button.setAttribute("aria-pressed", String(button.firstChild.textContent === "SEQ " + seq));
      }
    } catch (error) {
      if (version === detail) notice.textContent = error.message;
    }
  }

  async function find(seq) {
    const version = ++listing;
    resetPreview();
    results.replaceChildren();
    get("pages").hidden = true;
    if (!pack.value) return;
    status.textContent = "Searching pairings…";
    address(seq);
    try {
      const found = await json(packURL() + "?" + new URLSearchParams({q: query.value, days: days.value}));
      if (version !== listing) return;
      matches = found;
      const index = matches.findIndex(item => String(item.seq) === seq);
      page = index >= 0 ? Math.floor(index / pageSize) : 0;
      status.textContent = matches.length ? matches.length + " pairings" : "No matching pairings.";
      renderResults();
      if (index >= 0) await openSequence(seq);
    } catch (error) {
      if (version === listing) status.textContent = error.message;
    }
  }

  get("filter").addEventListener("submit", event => { event.preventDefault(); find(); });
  pack.addEventListener("change", () => find());
  get("prev").addEventListener("click", () => { --page; renderResults(); });
  get("next").addEventListener("click", () => { ++page; renderResults(); });
  add.addEventListener("click", async () => {
    if (!selection) return;
    if (!window.confirm("Add this pairing to My Trip? A saved copy of the same sequence will be refreshed from this bid pack.")) return;
    const item = selection;
    add.disabled = true;
    notice.textContent = "Adding pairing…";
    try {
      await json(item.url + "/promote", {method: "POST", headers: {
        "X-CSRF-Token": document.querySelector("meta[name=csrf-token]").content
      }});
      if (item === selection) notice.textContent = "Added to My Trip.";
    } catch (error) {
      if (item === selection) {
        notice.textContent = error.message;
        add.disabled = false;
      }
    }
  });

  async function loadPacks() {
    try {
      const packs = await json("/pbs/packs");
      const seen = new Set();
      for (const item of packs) {
        const key = [item.opr, item.base, item.fleet].join("|");
        if (seen.has(key)) continue;
        seen.add(key);
        pack.add(new Option([item.opr, item.base, item.fleet].join(" / "), key));
      }
      if (!packs.length) { status.textContent = "No bid packs available."; return; }
      const chosen = params.get("pack");
      if (seen.has(chosen)) pack.value = chosen;
      query.value = params.get("q") || "";
      const length = params.get("days");
      if ([...days.options].some(option => option.value === length)) days.value = length;
      await find(params.get("seq"));
    } catch (error) {
      status.textContent = error.message;
    }
  }
  loadPacks();
})();
