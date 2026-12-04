for (const form of document.querySelectorAll("form[data-action]")) {
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const status = form.querySelector("[role=status]");
    const button = form.querySelector("button[type=submit]");
    const create = form.dataset.action === "create";
    const data = Object.fromEntries(new FormData(form));
    delete data.csrf_token;
    if (!create) data.force = data.force === "true";
    button.disabled = true;
    status.textContent = create ? "Saving flight…" : "Generating flight packet…";
    try {
      const response = await fetch(form.action, {
        method: "POST",
        headers: {"Content-Type": "application/json",
                  "X-CSRF-Token": document.querySelector("meta[name=csrf-token]").content},
        body: JSON.stringify(data),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Request failed.");
      if (create) window.location.assign(result.fos_url);
      else if (window.location.search.includes("deck=performance")) {
        const target = new URL(window.location.href);
        target.searchParams.set("deck", "ofp");
        target.searchParams.set("document", "wb");
        window.location.assign(target);
      } else window.location.reload();
    } catch (error) {
      status.textContent = error.message;
      button.disabled = false;
    }
  });
}

const runway = document.querySelector("#deck-runway");
const intersection = document.querySelector("#deck-intersection");
if (runway && intersection) {
  runway.addEventListener("change", () => {
    intersection.selectedIndex = 0;
    for (const option of intersection.querySelectorAll("[data-runway]")) {
      option.disabled = option.hidden = option.dataset.runway !== runway.value;
    }
  });
}
