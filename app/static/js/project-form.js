(function () {
  const status = document.getElementById("f-status");
  const wrapper = document.getElementById("actual-end-wrapper");
  if (!status || !wrapper) return;
  const terminal = new Set(["completed", "cancelled"]);
  function sync() {
    wrapper.hidden = !terminal.has(status.value);
  }
  status.addEventListener("change", sync);
  sync();
})();
