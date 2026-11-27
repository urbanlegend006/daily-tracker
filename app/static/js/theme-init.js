(() => {
  "use strict";
  const KEY = "dt-theme";
  let theme = null;
  try {
    theme = window.localStorage.getItem(KEY);
  } catch (_) {}
  if (theme !== "light" && theme !== "dark") {
    theme = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }
  const root = document.documentElement;
  root.dataset.theme = theme;
  root.setAttribute("data-bs-theme", theme);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) {
    meta.content = theme === "dark" ? "#0f1117" : "#1a1f36";
  }
})();
