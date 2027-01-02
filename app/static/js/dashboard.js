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
    const submitBtn = form.querySelector('button[type="submit"]');
    const markPending = (pending) => {
      if (rangeOutput) rangeOutput.dataset.pending = pending ? "true" : "false";
      if (submitBtn && rangeOutput) {
        submitBtn.classList.toggle("btn-primary", pending);
        submitBtn.classList.toggle("btn-outline-primary", !pending);
      }
    };
    const syncDateFields = () => {
      form.querySelectorAll("[data-period-dates]").forEach((node) => {
        const kind = node.getAttribute("data-period-dates");
        const visible = kind === "exact" ? period.value === "exact" : period.value === "custom";
        node.classList.toggle("d-none", !visible);
        node.querySelectorAll("input, select, textarea").forEach((control) => {
          control.disabled = !visible;
        });
      });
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
      syncDateFields();
      markPending(true);
    });
    if (exact) {
      exact.addEventListener("change", () => {
        if (exact.value) {
          startInput.value = "";
          endInput.value = "";
        }
        markPending(true);
      });
    }
    [startInput, endInput].forEach((input) => {
      input.addEventListener("change", () => {
        if (exact && (startInput.value || endInput.value)) exact.value = "";
        if (period && (startInput.value || endInput.value) && period.value !== "custom") {
          period.value = "custom";
        }
        syncDateFields();
        markPending(true);
      });
    });
    // Server markup already reflects the active period, custom-range visibility
    // and any preserved validation-error values. Do not overwrite it on load.
    markPending(false);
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

  document.querySelectorAll("[data-bs-tab-target]").forEach((trigger) => {
    trigger.addEventListener("click", () => {
      const target = trigger.getAttribute("data-bs-tab-target");
      const tabBtn = target ? document.querySelector(`#dashboard-tabs [data-bs-target="${target}"]`) : null;
      if (tabBtn && window.bootstrap && window.bootstrap.Tab) {
        window.bootstrap.Tab.getOrCreateInstance(tabBtn).show();
      }
    });
  });

  const TAB_KEY = "dt-dashboard-tab";
  const dashboardTabs = document.getElementById("dashboard-tabs");
  if (dashboardTabs) {
    dashboardTabs.querySelectorAll('[data-bs-toggle="tab"]').forEach((tabBtn) => {
      tabBtn.addEventListener("shown.bs.tab", () => {
        try {
          const target = tabBtn.getAttribute("data-bs-target");
          if (target) window.sessionStorage.setItem(TAB_KEY, target);
        } catch (_) {}
      });
    });
    if (!window.location.search) {
      try {
        const savedTab = window.sessionStorage.getItem(TAB_KEY);
        if (savedTab) {
          const savedBtn = dashboardTabs.querySelector(`[data-bs-target="${savedTab}"]`);
          if (savedBtn && window.bootstrap && window.bootstrap.Tab) {
            window.bootstrap.Tab.getOrCreateInstance(savedBtn).show();
          }
        }
      } catch (_) {}
    }
  }
})();
