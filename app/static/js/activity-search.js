(function () {
  const exact = document.getElementById("s-work_date");
  const start = document.getElementById("s-start");
  const end = document.getElementById("s-end");
  if (!exact || !start || !end) return;
  exact.addEventListener("change", function () {
    if (exact.value) {
      start.value = "";
      end.value = "";
    }
  });
  [start, end].forEach(function (input) {
    input.addEventListener("change", function () {
      if (start.value || end.value) exact.value = "";
    });
  });

  const project = document.getElementById("s-project");
  const phase = document.getElementById("s-phase");
  if (project && phase) {
    const syncPhases = function () {
      const selected = project.value;
      Array.from(phase.options).forEach(function (option) {
        if (!option.value) return;
        const visible = !selected || option.dataset.project === selected;
        option.hidden = !visible;
        option.disabled = !visible;
      });
      if (phase.selectedOptions.length && phase.selectedOptions[0].disabled) {
        phase.value = "";
      }
    };
    project.addEventListener("change", syncPhases);
    syncPhases();
  }

  const inspectorHeading = document.getElementById("inspector-heading");
  if (inspectorHeading && new URLSearchParams(window.location.search).has("selected_entry")) {
    if (window.innerWidth >= 1200) {
      inspectorHeading.focus({ preventScroll: true });
    }
  }

  const saveBtn = document.getElementById("save-search-preset");
  const loadBtn = document.getElementById("load-search-preset");
  const PRESET_KEY = "dt-saved-search";
  if (saveBtn) {
    let saveTimer = 0;
    saveBtn.addEventListener("click", () => {
      try {
        window.localStorage.setItem(PRESET_KEY, window.location.search || "");
        if (!saveBtn.dataset.originalHtml) {
          saveBtn.dataset.originalHtml = saveBtn.innerHTML;
        }
        window.clearTimeout(saveTimer);
        saveBtn.textContent = "Filter saved!";
        saveTimer = window.setTimeout(() => {
          saveBtn.innerHTML = saveBtn.dataset.originalHtml;
        }, 2000);
      } catch (_) {}
    });
  }
  if (loadBtn) {
    loadBtn.addEventListener("click", () => {
      try {
        const q = window.localStorage.getItem(PRESET_KEY);
        if (q) {
          window.location.href = "/search/activity" + q;
        } else {
          const prevText = loadBtn.textContent;
          loadBtn.textContent = "No saved filter";
          window.setTimeout(() => {
            loadBtn.textContent = prevText;
          }, 2000);
        }
      } catch (_) {}
    });
  }
})();
