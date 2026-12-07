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

  function formatRange(start, end) {
    if (!start || !end) return "";
    const format = (value) => {
      const date = new Date(value + "T00:00:00Z");
      if (Number.isNaN(date.getTime())) return value;
      return date.toLocaleDateString("en-GB", {
        day: "2-digit",
        month: "short",
        year: "numeric",
        timeZone: "UTC",
      });
    };
    return `${format(start)} – ${format(end)}`;
  }

  function bind(form, period, startInput, endInput, exact, rangeOutput) {
    if (!form || !period || !startInput || !endInput) return;
    const today = form.dataset.today;
    const updateRange = () => {
      if (rangeOutput) rangeOutput.textContent = formatRange(startInput.value, endInput.value);
    };
    const applyPeriod = (clearExact) => {
      if (!["7", "30", "90"].includes(period.value)) return;
      const range = rangeFor(today, Number(period.value));
      startInput.value = range.start;
      endInput.value = range.end;
      if (clearExact && exact) exact.value = "";
    };
    period.addEventListener("change", () => {
      applyPeriod(true);
      updateRange();
    });
    if (exact) {
      exact.addEventListener("change", () => {
        if (exact.value) {
          startInput.value = "";
          endInput.value = "";
        }
        updateRange();
      });
    }
    [startInput, endInput].forEach((input) => {
      input.addEventListener("change", () => {
        if (exact && (startInput.value || endInput.value)) exact.value = "";
        updateRange();
      });
    });
    applyPeriod(false);
    updateRange();
  }

  document.querySelectorAll("form[data-dashboard-filters]").forEach((form) => {
    bind(
      form,
      form.querySelector("#p-period"),
      form.querySelector("#p-start"),
      form.querySelector("#p-end"),
      null,
      form.querySelector("#personal-range") || document.querySelector("#personal-range")
    );
    bind(
      form,
      form.querySelector("#d-period"),
      form.querySelector("#d-start"),
      form.querySelector("#d-end"),
      form.querySelector("#d-work_date"),
      null
    );
  });
})();
