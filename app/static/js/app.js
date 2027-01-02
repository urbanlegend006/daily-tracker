(() => {
  "use strict";

  const THEME_KEY = "dt-theme";

  const applyTheme = (theme, preference = theme) => {
    const root = document.documentElement;
    root.dataset.theme = theme;
    root.dataset.themePreference = preference;
    root.setAttribute("data-bs-theme", theme);
    root.style.colorScheme = theme;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = theme === "dark" ? "#181b26" : "#F5F5F9";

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
      const label = document.getElementById("theme-label");
      if (label) label.textContent = isDark ? "Light" : "Dark";
    }
    window.dispatchEvent(new CustomEvent("dt:themechange", { detail: { theme } }));
  };

  const colorSchemeMedia = window.matchMedia
    ? window.matchMedia("(prefers-color-scheme: dark)")
    : null;
  if (colorSchemeMedia) {
    const onColorSchemeChange = () => {
      if (document.documentElement.dataset.themePreference === "system") {
        applyTheme(colorSchemeMedia.matches ? "dark" : "light", "system");
      }
    };
    if (colorSchemeMedia.addEventListener) {
      colorSchemeMedia.addEventListener("change", onColorSchemeChange);
    } else if (colorSchemeMedia.addListener) {
      colorSchemeMedia.addListener(onColorSchemeChange);
    }
  }

  const toggleBtn = document.getElementById("theme-toggle");
  if (toggleBtn) {
    const root = document.documentElement;
    const preference = root.dataset.themePreference
      || (root.dataset.theme === "dark" ? "dark" : "light");
    applyTheme(root.dataset.theme === "dark" ? "dark" : "light", preference);
    toggleBtn.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      try {
        window.localStorage.setItem(THEME_KEY, next);
      } catch (_) {}
      applyTheme(next, next);
    });
  }

  if (document.cookie.split("; ").some((part) => part === "dt_activity_log_error=1")) {
    document.cookie = "dt_activity_log_error=; Max-Age=0; Path=/; SameSite=Lax";
    const warning = document.createElement("div");
    warning.className = "alert alert-warning m-3";
    warning.setAttribute("role", "alert");
    warning.textContent = "The activity log could not be saved. Your completed changes are still here; try again, or ask an administrator for help.";
    document.getElementById("main-content").prepend(warning);
  }

  // Remember dashboard disclosure state per page/section.
  const initDisclosures = (root = document) => {
    root.querySelectorAll("details.dashboard-disclosure[id]").forEach((details) => {
      const key = `dt-disclosure:${window.location.pathname}:${details.id}`;
      try {
        const saved = window.localStorage.getItem(key);
        if (saved === "open" || saved === "closed") details.open = saved === "open";
      } catch (_) {}
      if (details.dataset.disclosureBound === "true") return;
      details.dataset.disclosureBound = "true";
      details.addEventListener("toggle", () => {
        try {
          window.localStorage.setItem(key, details.open ? "open" : "closed");
        } catch (_) {}
      });
    });
  };
  initDisclosures();
  document.body.addEventListener("htmx:afterSwap", (event) => {
    initDisclosures(event.target instanceof Element ? event.target : document);
  });

  // Keep metric-help tooltips inside the main content area at narrow/edge cards.
  const alignHelpTooltip = (button) => {
    const main = document.getElementById("main-content");
    if (!main) return;
    button.style.removeProperty("--dt-tooltip-shift");
    const buttonRect = button.getBoundingClientRect();
    const mainRect = main.getBoundingClientRect();
    const margin = 12;
    const maxWidth = Math.min(288, window.innerWidth * 0.8);
    const halfTooltip = maxWidth / 2;
    const center = buttonRect.left + buttonRect.width / 2;
    const minCenter = Math.max(margin, mainRect.left + margin) + halfTooltip;
    const maxCenter = Math.min(window.innerWidth - margin, mainRect.right - margin) - halfTooltip;
    const clamped = Math.min(Math.max(center, minCenter), maxCenter);
    const shift = Math.round(clamped - center);
    button.classList.toggle("tooltip-align-start", buttonRect.left - 160 < mainRect.left);
    button.classList.toggle("tooltip-align-end", buttonRect.left + 160 > mainRect.right);
    button.style.setProperty("--dt-tooltip-shift", `${shift}px`);
  };
  const closeHelpTooltips = (except = null) => {
    document.querySelectorAll(".metric-help.tooltip-open").forEach((button) => {
      if (button === except) return;
      button.classList.remove("tooltip-open");
      button.setAttribute("aria-expanded", "false");
    });
  };
  document.querySelectorAll(".metric-help").forEach((button) => {
    button.addEventListener("mouseenter", () => alignHelpTooltip(button));
    button.addEventListener("focus", () => alignHelpTooltip(button));
  });
  document.body.addEventListener("htmx:afterSwap", (event) => {
    const root = event.target instanceof Element ? event.target : document;
    root.querySelectorAll(".metric-help").forEach((button) => {
      button.addEventListener("mouseenter", () => alignHelpTooltip(button));
      button.addEventListener("focus", () => alignHelpTooltip(button));
    });
  });
  document.addEventListener("click", (event) => {
    const button = event.target.closest(".metric-help");
    if (!button) {
      closeHelpTooltips();
      return;
    }
    const opening = !button.classList.contains("tooltip-open");
    closeHelpTooltips(button);
    button.classList.toggle("tooltip-open", opening);
    button.setAttribute("aria-expanded", opening ? "true" : "false");
    if (opening) alignHelpTooltip(button);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    const active = document.querySelector(".metric-help.tooltip-open");
    if (!active) return;
    closeHelpTooltips();
    active.focus();
  });

  // Auto-dismiss non-error flash alerts after 6 seconds for a cleaner UX.
  document.querySelectorAll(".flash-area .alert-success, .flash-area .alert-info").forEach((alertEl) => {
    window.setTimeout(() => {
      if (window.bootstrap && window.bootstrap.Alert) {
        window.bootstrap.Alert.getOrCreateInstance(alertEl).close();
      }
    }, 6000);
  });

  function showFieldError(field, message) {
    field.classList.add("is-invalid");
    const id = `${field.id}-client-error`;
    let hint = document.getElementById(id);
    if (!hint) {
      hint = document.createElement("div");
      hint.id = id;
      hint.className = "invalid-feedback";
      field.after(hint);
    }
    hint.textContent = message;
    field.focus();
  }

  function reasonMissing(trigger) {
    const fieldId = trigger.dataset.validateField;
    const minLength = Number(trigger.dataset.validateMinlength || 0);
    if (!fieldId || !minLength) return false;
    const field = document.getElementById(fieldId);
    if (!field || field.value.trim().length >= minLength) return false;
    showFieldError(field, `Enter at least ${minLength} characters to continue.`);
    return true;
  }

  // Confirmation dialogs for consequential actions: <button data-confirm="...">.
  document.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-confirm], [data-validate-field]");
    if (!trigger) return;
    // Only submission controls run form validation. Confirmation-only buttons
    // (for example removing a saved work row from an incomplete draft) must
    // be able to open the modal without being blocked by unrelated fields.
    if (trigger.type === "submit") {
      if (trigger.form && !trigger.form.noValidate && !trigger.form.checkValidity()) {
        trigger.form.reportValidity();
        event.preventDefault();
        event.stopImmediatePropagation();
        return;
      }
      if (reasonMissing(trigger)) {
        event.preventDefault();
        event.stopImmediatePropagation();
        return;
      }
      if (trigger.form) {
        const validateEvent = new CustomEvent("dt:validate", { cancelable: true, detail: { trigger } });
        if (!trigger.form.dispatchEvent(validateEvent)) {
          event.preventDefault();
          event.stopImmediatePropagation();
          return;
        }
      }
    }
    if (trigger.dataset.confirm && trigger.dataset.confirmed !== "1") {
      event.preventDefault();
      event.stopImmediatePropagation();
      const modalEl = document.getElementById("dt-confirm-modal");
      if (modalEl && window.bootstrap && window.bootstrap.Modal) {
        const msgEl = document.getElementById("dt-confirm-message");
        const acceptBtn = document.getElementById("dt-confirm-accept");
        const isDanger =
          trigger.dataset.confirmTone === "danger" ||
          /discard|delete|remove|reject|unlock|return|deactivate/i.test(trigger.dataset.confirm);
        if (msgEl) msgEl.textContent = trigger.dataset.confirm;
        if (acceptBtn) {
          acceptBtn.className = isDanger ? "btn btn-sm btn-danger" : "btn btn-sm btn-primary";
          acceptBtn.textContent = isDanger ? "Yes, continue" : "Confirm";
          acceptBtn.onclick = () => {
            trigger.dataset.confirmed = "1";
            window.bootstrap.Modal.getOrCreateInstance(modalEl).hide();
            trigger.click();
            delete trigger.dataset.confirmed;
          };
        }
        window.bootstrap.Modal.getOrCreateInstance(modalEl).show();
      } else {
        trigger.dataset.confirmed = "1";
        trigger.click();
        delete trigger.dataset.confirmed;
      }
    }
  }, true);

  document.addEventListener("input", (event) => {
    if (event.target.classList && event.target.classList.contains("is-invalid")) {
      event.target.classList.remove("is-invalid");
      const hint = document.getElementById(`${event.target.id}-client-error`);
      if (hint) hint.remove();
    }
  });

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

  // HTMX out-of-band updates can leave a hidden clone of the header badge behind.
  document.body.addEventListener("htmx:afterSwap", () => {
    const badges = [...document.querySelectorAll("#nav-bell-badge")];
    badges.slice(1).forEach((badge) => badge.remove());
  });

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

  // RAID form progressive enhancements (Risk score preview, Dependency owner toggle, auto-open closure).
  const raidForm = document.querySelector("form[data-raid-form]");
  if (raidForm) {
    const kind = raidForm.dataset.raidForm;
    if (kind === "risks") {
      const prob = raidForm.querySelector("#f-probability");
      const imp = raidForm.querySelector("#f-impact");
      const preview = document.getElementById("risk-score-preview");
      const card = document.getElementById("risk-exposure-card");
      const scoreNum = document.getElementById("risk-score-num");
      const scoreFormula = document.getElementById("risk-score-formula");
      const bandBadge = document.getElementById("risk-band-badge");
      const bandMeter = document.getElementById("risk-band-meter");
      const miniMatrix = document.getElementById("risk-mini-matrix");
      const probWords = { 1: "Rare", 2: "Unlikely", 3: "Possible", 4: "Likely", 5: "Almost certain" };
      const impWords = { 1: "Minimal", 2: "Minor", 3: "Moderate", 4: "Major", 5: "Severe" };
      const syncRequiredStar = (fieldId, required) => {
        const label = raidForm.querySelector(`label[for="${fieldId}"]`);
        if (!label) return;
        let star = label.querySelector(".rf-dyn-star");
        if (required && !star) {
          star = document.createElement("span");
          star.className = "text-danger rf-dyn-star";
          star.setAttribute("aria-hidden", "true");
          star.textContent = " *";
          label.appendChild(star);
        } else if (!required && star) {
          star.remove();
        }
      };
      const updateRiskPreview = () => {
        if (!prob || !imp || !preview) return;
        const p = Number(prob.value || 0);
        const i = Number(imp.value || 0);
        if (!p || !i) return;
        const score = p * i;
        const lowMax = Number(raidForm.dataset.riskLowMax || 4);
        const mediumMax = Number(raidForm.dataset.riskMediumMax || 9);
        const highMax = Number(raidForm.dataset.riskHighMax || 14);
        const band = score <= lowMax ? "Low" : score <= mediumMax ? "Medium" : score <= highMax ? "High" : "Critical";
        const tone = band.toLowerCase();
        const isHigh = band === "High" || band === "Critical";
        if (card) card.className = `card rf-instrument is-${tone}`;
        if (scoreNum) scoreNum.textContent = String(score);
        if (scoreFormula) scoreFormula.textContent = `P${p} ${probWords[p] || ""} × I${i} ${impWords[i] || ""}`;
        if (bandBadge) {
          bandBadge.textContent = band;
          bandBadge.className = `rm-score-badge is-${tone} font-monospace`;
        }
        if (bandMeter) {
          bandMeter.querySelectorAll(".rf-meter-seg").forEach((seg) => {
            seg.classList.toggle("is-active", seg.dataset.band === tone);
          });
        }
        if (miniMatrix) {
          miniMatrix.querySelectorAll(".rf-mini-cell").forEach((cell) => {
            const active = Number(cell.dataset.p) === p && Number(cell.dataset.i) === i;
            cell.classList.toggle("is-active", active);
            cell.setAttribute("aria-pressed", active ? "true" : "false");
          });
        }
        syncRequiredStar("f-owner_id", isHigh);
        syncRequiredStar("f-target_date", isHigh);
        preview.className = `rf-req-note small${isHigh ? " is-warning" : ""}`;
        preview.innerHTML = isHigh
          ? `<i class="bi bi-exclamation-triangle-fill me-1" aria-hidden="true"></i><strong>${band} risk:</strong> Owner and Target date are required before saving.`
          : `<i class="bi bi-info-circle me-1" aria-hidden="true"></i><strong>${band} risk:</strong> Owner and Target date are optional.`;
      };
      if (miniMatrix && prob && imp) {
        miniMatrix.querySelectorAll(".rf-mini-cell").forEach((cell) => {
          cell.addEventListener("click", () => {
            prob.value = cell.dataset.p || prob.value;
            imp.value = cell.dataset.i || imp.value;
            prob.dispatchEvent(new Event("change", { bubbles: true }));
          });
        });
      }
      if (prob && imp) {
        prob.addEventListener("change", updateRiskPreview);
        imp.addEventListener("change", updateRiskPreview);
        updateRiskPreview();
      }
    } else if (kind === "dependencies") {
      const ext = raidForm.querySelector("#f-is_external");
      const intWrap = raidForm.querySelector(".dep-internal-owner");
      const extWrap = raidForm.querySelector(".dep-external-owner");
      const toggleDepOwners = () => {
        if (!ext || !intWrap || !extWrap) return;
        extWrap.hidden = !ext.checked;
        intWrap.hidden = ext.checked;
        if (ext.checked) {
          const internal = intWrap.querySelector("select");
          if (internal) internal.value = "";
        }
      };
      if (ext) {
        toggleDepOwners();
        ext.addEventListener("change", toggleDepOwners);
      }
    } else if (kind === "blockers") {
      const statusSel = raidForm.querySelector("#f-status");
      const details = document.getElementById("blocker-resolution-details");
      if (statusSel && details) {
        statusSel.addEventListener("change", () => {
          if (statusSel.value === "resolved" || statusSel.value === "closed") details.open = true;
        });
      }
    } else if (kind === "actions") {
      const statusSel = raidForm.querySelector("#f-status");
      const details = document.getElementById("action-closure-details");
      if (statusSel && details) {
        statusSel.addEventListener("change", () => {
          if (statusSel.value === "done") details.open = true;
        });
      }
    }
  }
  // Leave Tracker interactive timeline picker, quick presets & live working-day counter.
  const leaveForm = document.querySelector("form[data-leave-form]");
  if (leaveForm) {
    const startInput = leaveForm.querySelector("#f-start_date");
    const endInput = leaveForm.querySelector("#f-end_date");
    const portionSel = leaveForm.querySelector("#f-day_portion");
    const durBadge = document.getElementById("lv-duration-preview");
    const holidays = new Set(JSON.parse(leaveForm.dataset.holidays || "[]"));
    const fmtDate = (d) =>
      `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const parseIso = (s) => {
      if (!s) return null;
      const parts = s.split("-").map(Number);
      if (parts.length !== 3 || parts.some(Number.isNaN)) return null;
      return new Date(parts[0], parts[1] - 1, parts[2]);
    };
    const syncDuration = () => {
      if (!durBadge || !startInput || !endInput) return;
      const s = parseIso(startInput.value);
      const e = parseIso(endInput.value);
      if (!s || !e || e < s) {
        durBadge.textContent = "—";
        return;
      }
      const isHalf = portionSel && portionSel.value !== "full";
      let count = 0;
      const cur = new Date(s);
      while (cur <= e && count < 366) {
        const dow = cur.getDay();
        if (dow !== 0 && dow !== 6 && !holidays.has(fmtDate(cur))) {
          count += isHalf ? 0.5 : 1;
        }
        cur.setDate(cur.getDate() + 1);
      }
      durBadge.textContent = `${count.toFixed(1)} day${count === 1 ? "" : "s"}`;
      document.querySelectorAll("[data-pick-date]").forEach((btn) => {
        const iso = btn.dataset.pickDate;
        btn.classList.toggle("is-selected", iso >= startInput.value && iso <= endInput.value);
      });
    };
    leaveForm.querySelectorAll("[data-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const d = new Date();
        if (btn.dataset.preset === "tomorrow") d.setDate(d.getDate() + 1);
        else if (btn.dataset.preset === "next_mon") {
          const add = (8 - d.getDay()) % 7 || 7;
          d.setDate(d.getDate() + add);
        }
        const iso = fmtDate(d);
        if (startInput) startInput.value = iso;
        if (endInput) endInput.value = iso;
        syncDuration();
      });
    });
    let pickingRange = false;
    document.querySelectorAll("[data-pick-date]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const iso = btn.dataset.pickDate;
        if (!iso || !startInput || !endInput) return;
        if (!pickingRange) {
          startInput.value = iso;
          endInput.value = iso;
          pickingRange = true;
        } else {
          if (iso < startInput.value) {
            endInput.value = startInput.value;
            startInput.value = iso;
          } else {
            endInput.value = iso;
          }
          pickingRange = false;
        }
        syncDuration();
      });
    });
    [startInput, endInput, portionSel].forEach((el) => {
      if (el) el.addEventListener("change", syncDuration);
    });
    syncDuration();
  }

  // Reveal collapsed server-side validation errors and clear stale messages as users edit.
  const openErrorContainers = (root) => {
    (root || document).querySelectorAll("details").forEach((details) => {
      if (details.querySelector(".is-invalid, .invalid-feedback")) details.open = true;
    });
    (root || document).querySelectorAll(".collapse").forEach((panel) => {
      if (!panel.querySelector(".is-invalid, .invalid-feedback")) return;
      panel.classList.add("show");
      const trigger = document.querySelector(`[aria-controls="${panel.id}"]`);
      if (trigger) trigger.setAttribute("aria-expanded", "true");
    });
  };
  openErrorContainers(document);
  document.addEventListener("input", (event) => {
    const field = event.target;
    if (!field || !field.classList || !field.classList.contains("is-invalid")) return;
    field.classList.remove("is-invalid");
    const container = field.closest(".col-md-6, .col-md-4, .col-12, .col-md-3, .col-md-2, .col-md-1, .col-6, .col-sm-6, .col-sm-4, .col-xl-3, .col-xl-4, .col-lg-6");
    const feedback = container && container.querySelector(".invalid-feedback");
    if (feedback) feedback.remove();
  });
  document.addEventListener("htmx:afterSwap", (event) => openErrorContainers(event.target));

  // Mobile header account popover: click-only disclosure (never revealed by hover).
  const headerAccountWrap = document.querySelector(".header-account-wrap");
  const headerAccountToggle = document.getElementById("header-account-toggle");
  const headerAccountMenu = document.getElementById("header-account-menu");
  if (headerAccountWrap && headerAccountToggle && headerAccountMenu) {
    const closeHeaderAccount = (returnFocus = false) => {
      if (headerAccountMenu.hidden) return;
      headerAccountMenu.hidden = true;
      headerAccountToggle.setAttribute("aria-expanded", "false");
      if (returnFocus) headerAccountToggle.focus();
    };
    const openHeaderAccount = () => {
      headerAccountMenu.hidden = false;
      headerAccountToggle.setAttribute("aria-expanded", "true");
    };
    headerAccountToggle.addEventListener("click", () => {
      if (headerAccountMenu.hidden) openHeaderAccount();
      else closeHeaderAccount();
    });
    document.addEventListener("click", (event) => {
      if (!headerAccountWrap.contains(event.target)) closeHeaderAccount();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !headerAccountMenu.hidden) closeHeaderAccount(true);
    });
  }

  // Keep the active sidebar link visible when a short viewport forces the nav to scroll.
  const sidebarNav = document.querySelector(".sidebar-nav");
  const activeNavLink = sidebarNav && sidebarNav.querySelector(".nav-link.active");
  if (sidebarNav && activeNavLink) {
    const navRect = sidebarNav.getBoundingClientRect();
    const linkRect = activeNavLink.getBoundingClientRect();
    if (linkRect.top < navRect.top || linkRect.bottom > navRect.bottom) {
      sidebarNav.scrollTop +=
        linkRect.top - navRect.top - (sidebarNav.clientHeight - activeNavLink.offsetHeight) / 2;
    }
  }

  // Select-all checkbox for bulk actions (e.g. Pending reviews on Team & Portfolio dashboard).
  const syncSelectAllCount = (scope, targetName) => {
    const master = scope.querySelector(`[data-select-all="${targetName}"]`);
    const items = [...scope.querySelectorAll(`input[type="checkbox"][name="${targetName}"]`)];
    const checked = items.filter((box) => box.checked).length;
    if (master) {
      master.checked = items.length > 0 && checked === items.length;
      master.indeterminate = checked > 0 && checked < items.length;
    }
    const counter = scope.querySelector("[data-select-all-count]");
    if (counter) {
      const noun = items.length === 1 ? "entry" : "entries";
      counter.textContent = checked > 0
        ? `(${checked} of ${items.length} selected)`
        : `(${items.length} submitted ${noun})`;
    }
    const submitBtn = scope.querySelector("[data-select-all-submit]");
    if (submitBtn) {
      submitBtn.disabled = checked === 0;
    }
  };
  const initSelectAll = (root = document) => {
    const scopes = [];
    if (root instanceof Element && root.matches("[data-select-all-scope]")) scopes.push(root);
    if (root.querySelectorAll) scopes.push(...root.querySelectorAll("[data-select-all-scope]"));
    scopes.forEach((scope) => {
      const master = scope.querySelector("[data-select-all]");
      if (master && master.dataset.selectAll) syncSelectAllCount(scope, master.dataset.selectAll);
    });
  };
  initSelectAll();
  document.body.addEventListener("htmx:afterSwap", (event) => {
    initSelectAll(event.target instanceof Element ? event.target : document);
  });
  document.addEventListener("change", (event) => {
    const target = event.target;
    if (!(target instanceof HTMLInputElement) || target.type !== "checkbox") return;
    const scope = target.closest("[data-select-all-scope]");
    if (!scope) return;
    if (target.dataset.selectAll) {
      const name = target.dataset.selectAll;
      scope.querySelectorAll(`input[type="checkbox"][name="${name}"]`).forEach((box) => {
        box.checked = target.checked;
      });
      syncSelectAllCount(scope, name);
    } else if (target.name && scope.querySelector(`[data-select-all="${target.name}"]`)) {
      syncSelectAllCount(scope, target.name);
    }
  });

  // Expand / Collapse all project-work accordions on entry detail.
  document.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-accordion-toggle]");
    if (!btn) return;
    const scope = document.querySelector(btn.getAttribute("data-accordion-scope") || "body");
    if (!scope) return;
    const open = btn.getAttribute("data-accordion-toggle") === "open";
    scope.querySelectorAll("details.project-work-group").forEach((details) => {
      details.open = open;
    });
  });

  // Copy-to-clipboard buttons (e.g. the backup restore command).
  document.querySelectorAll("[data-copy-target]").forEach((button) => {
    button.addEventListener("click", async () => {
      const target = document.querySelector(button.getAttribute("data-copy-target"));
      if (!target) return;
      const text = target.textContent.trim();
      const label = button.querySelector("[data-copy-label]");
      const original = label ? label.textContent : "";
      const showResult = (ok) => {
        if (!label) return;
        label.textContent = ok ? "Copied" : "Copy failed";
        window.setTimeout(() => { label.textContent = original; }, 1800);
      };
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(text);
        } else {
          const area = document.createElement("textarea");
          area.value = text;
          area.setAttribute("readonly", "");
          area.style.position = "fixed";
          area.style.opacity = "0";
          document.body.appendChild(area);
          area.select();
          const copied = document.execCommand("copy");
          area.remove();
          if (!copied) throw new Error("copy failed");
        }
        showResult(true);
      } catch (error) {
        showResult(false);
      }
    });
  });

  // Password show/hide toggles (login, register, change password).
  document.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-password-toggle]");
    if (!btn) return;
    const input = document.querySelector(btn.getAttribute("data-password-toggle"));
    if (!input) return;
    const reveal = input.type === "password";
    input.type = reveal ? "text" : "password";
    btn.setAttribute("aria-pressed", reveal ? "true" : "false");
    btn.setAttribute("aria-label", reveal ? "Hide password" : "Show password");
    btn.setAttribute("title", reveal ? "Hide password" : "Show password");
    const icon = btn.querySelector("i");
    if (icon) icon.className = reveal ? "bi bi-eye-slash" : "bi bi-eye";
  });

  // Deterministic live password requirements checklist.
  document.querySelectorAll("[data-password-checklist]").forEach((list) => {
    const pwInput = document.querySelector(list.dataset.passwordInput || "");
    const confirmInput = document.querySelector(list.dataset.confirmInput || "");
    if (!pwInput) return;
    const minLen = Number(list.dataset.min || 12);
    const email = (list.dataset.email || "").trim().toLowerCase();
    const setRule = (name, ok) => {
      const item = list.querySelector(`[data-rule="${name}"]`);
      if (!item) return;
      item.classList.toggle("text-success", ok);
      item.classList.toggle("text-secondary", !ok);
      const icon = item.querySelector("i");
      if (icon) icon.className = ok ? "bi bi-check-circle-fill me-1" : "bi bi-circle me-1";
    };
    const update = () => {
      const val = pwInput.value || "";
      setRule("length", val.length >= minLen);
      if (email) setRule("not-email", val.length > 0 && val.trim().toLowerCase() !== email);
      if (confirmInput) setRule("match", val.length > 0 && val === (confirmInput.value || ""));
    };
    pwInput.addEventListener("input", update);
    if (confirmInput) confirmInput.addEventListener("input", update);
    update();
  });

  // Per-row copy buttons (e.g. backup restore commands with real filenames).
  document.querySelectorAll("[data-copy-text]").forEach((button) => {
    button.addEventListener("click", async () => {
      const text = button.getAttribute("data-copy-text") || "";
      if (!text) return;
      const label = button.querySelector("[data-copy-label]");
      const original = label ? label.textContent : "";
      const showResult = (ok) => {
        if (!label) return;
        label.textContent = ok ? "Copied" : "Copy failed";
        window.setTimeout(() => { label.textContent = original; }, 1800);
      };
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(text);
        } else {
          const area = document.createElement("textarea");
          area.value = text;
          area.setAttribute("readonly", "");
          area.style.position = "fixed";
          area.style.opacity = "0";
          document.body.appendChild(area);
          area.select();
          const copied = document.execCommand("copy");
          area.remove();
          if (!copied) throw new Error("copy failed");
        }
        showResult(true);
      } catch (_) {
        showResult(false);
      }
    });
  });

  // Dirty-row highlight for lookup value rows.
  document.querySelectorAll("tr[data-lookup-item]").forEach((row) => {
    const itemId = row.getAttribute("data-lookup-item");
    const fields = [...row.querySelectorAll("[data-initial]")];
    const saveBtn = row.querySelector(`[data-lookup-save="${itemId}"]`);
    const updateRow = () => {
      const changed = fields.some((field) => {
        const initial = field.getAttribute("data-initial") ?? "";
        if (field instanceof HTMLInputElement && field.type === "checkbox") {
          return (field.checked ? "1" : "0") !== initial;
        }
        return field.value !== initial;
      });
      row.classList.toggle("lookup-row-dirty", changed);
      if (saveBtn) {
        saveBtn.classList.toggle("btn-primary", changed);
        saveBtn.classList.toggle("btn-outline-primary", !changed);
        saveBtn.textContent = changed ? "Save*" : "Save";
      }
    };
    fields.forEach((field) => {
      field.addEventListener("input", updateRow);
      field.addEventListener("change", updateRow);
    });
  });

  // Unsaved-change counter & discard reset for Application settings.
  const settingsForm = document.querySelector("form[data-settings-form]");
  if (settingsForm) {
    const fields = [...settingsForm.querySelectorAll("[data-initial]")];
    const counter = document.getElementById("settings-dirty-count");
    const discardBtn = document.getElementById("settings-discard-btn");
    const updateSettingsDirty = () => {
      const count = fields.filter((field) => {
        const initial = field.getAttribute("data-initial") ?? "";
        if (field instanceof HTMLInputElement && field.type === "checkbox") {
          return (field.checked ? "1" : "0") !== initial;
        }
        return field.value !== initial;
      }).length;
      if (counter) {
        counter.textContent = count === 0
          ? "No unsaved changes"
          : `${count} unsaved change${count === 1 ? "" : "s"}`;
        counter.classList.toggle("text-warning-emphasis", count > 0);
        counter.classList.toggle("fw-semibold", count > 0);
        counter.classList.toggle("text-secondary", count === 0);
      }
      if (discardBtn) discardBtn.disabled = count === 0;
    };
    settingsForm.addEventListener("input", updateSettingsDirty);
    settingsForm.addEventListener("change", updateSettingsDirty);
    settingsForm.addEventListener("reset", () => {
      window.setTimeout(updateSettingsDirty, 0);
    });
    updateSettingsDirty();
  }
})();
