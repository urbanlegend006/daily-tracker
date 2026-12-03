(function () {
  const project = document.getElementById("pp-project");
  const phase = document.getElementById("pp-phase");
  if (!project || !phase) return;
  const phases = JSON.parse(project.dataset.phaseMap || "{}");
  function sync() {
    const current = phase.value;
    phase.replaceChildren(new Option("All phases", ""));
    (phases[project.value] || []).forEach(function (item) {
      phase.add(new Option(item.name, item.id));
    });
    phase.value = Array.from(phase.options).some(function (option) {
      return option.value === current;
    })
      ? current
      : "";
  }
  project.addEventListener("change", sync);
})();
