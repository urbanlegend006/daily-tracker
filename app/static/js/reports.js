(function () {
  const form = document.querySelector("form[data-reports-form]");
  const warning = document.getElementById("reports-unapplied");
  if (!form) return;
  const applied = new URLSearchParams(form.dataset.applied || "");
  const linkState = () => {
    const current = new URLSearchParams(new FormData(form));
    const changed = Array.from(new Set([...applied.keys(), ...current.keys()])).some(
      (key) => (applied.get(key) || "") !== (current.get(key) || "")
    );
    document.querySelectorAll(".export-link").forEach((link) => {
      link.classList.toggle("disabled", changed);
      link.setAttribute("aria-disabled", changed ? "true" : "false");
      link.tabIndex = changed ? -1 : 0;
      if (changed) {
        link.dataset.blockedHref = link.getAttribute("href");
        link.setAttribute("href", "#");
      } else if (link.dataset.blockedHref) {
        link.setAttribute("href", link.dataset.blockedHref);
        delete link.dataset.blockedHref;
      }
    });
    if (warning) warning.hidden = !changed;
  };
  form.addEventListener("input", linkState);
  form.addEventListener("change", linkState);
  linkState();
})();
