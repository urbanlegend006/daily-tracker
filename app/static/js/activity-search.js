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
})();
