(function () {
  function iso(value) {
    return value.toISOString().slice(0, 10);
  }

  function rangeFor(today, days) {
    const end = new Date(today + "T00:00:00Z");
    const start = new Date(end);
    start.setUTCDate(start.getUTCDate() - (days - 1));
    return { start: iso(start), end: iso(end) };
  }

  function bind(form, period, startInput, endInput, exact) {
    if (!form || !period || !startInput || !endInput) return;
    const today = form.dataset.today;
    const applyPeriod = (clearExact) => {
      if (!["7", "30", "90"].includes(period.value)) return;
      const range = rangeFor(today, Number(period.value));
      startInput.value = range.start;
      endInput.value = range.end;
      if (clearExact && exact) exact.value = "";
    };
    period.addEventListener("change", () => applyPeriod(true));
    if (exact) {
      exact.addEventListener("change", () => {
        if (exact.value) {
          startInput.value = "";
          endInput.value = "";
        }
      });
    }
    [startInput, endInput].forEach((input) => {
      input.addEventListener("change", () => {
        if (exact && (startInput.value || endInput.value)) exact.value = "";
      });
    });
    applyPeriod(false);
  }

  document.querySelectorAll("form[data-dashboard-filters]").forEach((form) => {
    bind(
      form,
      form.querySelector("#p-period"),
      form.querySelector("#p-start"),
      form.querySelector("#p-end"),
      null
    );
    bind(
      form,
      form.querySelector("#d-period"),
      form.querySelector("#d-start"),
      form.querySelector("#d-end"),
      form.querySelector("#d-work_date")
    );
  });
})();
