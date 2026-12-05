(() => {
  "use strict";
  const KEY = "dt-theme";
  const root = document.documentElement;
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  const resolve = (preference) => {
    if (preference === "system") {
      return media && media.matches ? "dark" : "light";
    }
    return preference === "dark" ? "dark" : "light";
  };

  const apply = (preference) => {
    const theme = resolve(preference);
    root.dataset.theme = theme;
    root.dataset.themePreference = preference;
    root.setAttribute("data-bs-theme", theme);
    root.style.colorScheme = theme;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = theme === "dark" ? "#111218" : "#ffffff";
  };

  let stored = null;
  try {
    stored = window.localStorage.getItem(KEY);
  } catch (_) {}
  const preference =
    stored === "light" || stored === "dark" || stored === "system" ? stored : "system";
  apply(preference);

  if (media) {
    const onChange = () => {
      if (root.dataset.themePreference === "system") apply("system");
    };
    if (media.addEventListener) {
      media.addEventListener("change", onChange);
    } else if (media.addListener) {
      media.addListener(onChange);
    }
  }
})();
