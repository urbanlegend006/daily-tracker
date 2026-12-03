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
})();
