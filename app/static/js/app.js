(() => {
  "use strict";

  const THEME_KEY = "dt-theme";

  const applyTheme = (theme) => {
    const root = document.documentElement;
    root.dataset.theme = theme;
    root.setAttribute("data-bs-theme", theme);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = theme === "dark" ? "#0f121a" : "#161c33";

    const toggle = document.getElementById("theme-toggle");
    if (toggle) {
      const isDark = theme === "dark";
      toggle.setAttribute("aria-pressed", isDark ? "true" : "false");
      toggle.setAttribute("aria-label", isDark ? "Switch to light mode" : "Switch to dark mode");
      toggle.setAttribute("title", isDark ? "Switch to light mode" : "Switch to dark mode");
      const icon = toggle.querySelector("i");
      if (icon) {
        icon.className = isDark ? "bi bi-sun-fill" : "bi bi-moon-stars-fill";
      }
    }
    window.dispatchEvent(new CustomEvent("dt:themechange", { detail: { theme } }));
  };

  const toggleBtn = document.getElementById("theme-toggle");
  if (toggleBtn) {
    applyTheme(document.documentElement.dataset.theme === "dark" ? "dark" : "light");
    toggleBtn.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      try {
        window.localStorage.setItem(THEME_KEY, next);
      } catch (_) {}
      applyTheme(next);
    });
  }

  if (document.cookie.split("; ").some((part) => part === "dt_activity_log_error=1")) {
    document.cookie = "dt_activity_log_error=; Max-Age=0; Path=/; SameSite=Lax";
    const warning = document.createElement("div");
    warning.className = "alert alert-warning m-3";
    warning.setAttribute("role", "alert");
    warning.textContent = "The activity log could not be saved. Your completed changes are not affected; contact the host operator.";
    document.getElementById("main-content").prepend(warning);
  }

  // Auto-dismiss non-error flash alerts after 6 seconds for a cleaner UX.
  document.querySelectorAll(".flash-area .alert-success, .flash-area .alert-info").forEach((alertEl) => {
    window.setTimeout(() => {
      if (window.bootstrap && window.bootstrap.Alert) {
        window.bootstrap.Alert.getOrCreateInstance(alertEl).close();
      }
    }, 6000);
  });

  // Confirmation dialogs for consequential actions: <button data-confirm="...">.
  document.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-confirm]");
    if (trigger && !window.confirm(trigger.dataset.confirm)) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);

  // Unsaved-change warning for forms marked data-dirty-warning.
  let dirty = false;
  document.querySelectorAll("form[data-dirty-warning]").forEach((form) => {
    form.addEventListener("input", () => { dirty = true; });
    form.addEventListener("change", () => { dirty = true; });
    form.addEventListener("submit", () => { dirty = false; });
  });
  window.addEventListener("beforeunload", (event) => {
    if (!dirty) return;
    event.preventDefault();
    event.returnValue = "";
  });

  // Duplicate-submission guard: keep the clicked button's value, then disable all buttons.
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (event.defaultPrevented || form.method.toLowerCase() !== "post") return;
    if (form.dataset.submitting === "1") {
      event.preventDefault();
      return;
    }
    form.dataset.submitting = "1";
    const submitter = event.submitter;
    if (submitter && submitter.name) {
      const carrier = document.createElement("input");
      carrier.type = "hidden";
      carrier.name = submitter.name;
      carrier.value = submitter.value;
      form.append(carrier);
    }
    window.setTimeout(() => {
      form.querySelectorAll("button[type=submit], input[type=submit]").forEach((button) => {
        button.disabled = true;
        button.setAttribute("aria-busy", "true");
      });
    }, 0);
  });

  // Restore buttons when the browser returns to a page from its back/forward cache.
  window.addEventListener("pageshow", () => {
    document.querySelectorAll("form[data-submitting]").forEach((form) => {
      delete form.dataset.submitting;
      form.querySelectorAll("button[disabled][aria-busy]").forEach((button) => {
        button.disabled = false;
        button.removeAttribute("aria-busy");
      });
    });
  });

  // Move focus to a server-side error summary so screen-reader users hear it.
  const summary = document.getElementById("error-summary");
  if (summary) summary.focus();

  // Send the CSRF token with every HTMX request.
  document.addEventListener("htmx:configRequest", (event) => {
    const token = document.querySelector('meta[name="csrf-token"]');
    if (token) event.detail.headers["X-CSRF-Token"] = token.content;
  });

  // Auto-submit filter forms when a select changes (progressive enhancement).
  document.querySelectorAll("form[data-autosubmit] select").forEach((select) => {
    select.addEventListener("change", () => select.form.requestSubmit());
  });

  document.querySelectorAll("[data-history-back]").forEach((button) => {
    button.addEventListener("click", () => window.history.back());
  });
})();
