(function () {
  const status = document.getElementById("f-status");
  const wrapper = document.getElementById("actual-end-wrapper");
  const terminal = new Set(["completed", "cancelled"]);

  function syncActualEnd() {
    if (!status || !wrapper) return;
    wrapper.hidden = !terminal.has(status.value);
  }
  if (status && wrapper) {
    status.addEventListener("change", syncActualEnd);
    syncActualEnd();
  }

  // Live preview & interactive blueprint template cards
  const codeEl = document.getElementById("f-code");
  const nameEl = document.getElementById("f-name");
  const prioEl = document.getElementById("f-priority");
  const leadEl = document.getElementById("f-engineering_lead_id");
  const startEl = document.getElementById("f-start_date");
  const endEl = document.getElementById("f-planned_end_date");
  const tplSelect = document.getElementById("f-template");
  const tplCards = Array.from(document.querySelectorAll("[data-template-card]"));
  const tplDataEl = document.getElementById("ob-templates-data");

  const prevCode = document.getElementById("ob-prev-code");
  const prevTitle = document.getElementById("ob-prev-title");
  const prevStatus = document.getElementById("ob-prev-status");
  const prevPrio = document.getElementById("ob-prev-priority");
  const prevDates = document.getElementById("ob-prev-dates");
  const prevDur = document.getElementById("ob-prev-duration");
  const prevLead = document.getElementById("ob-prev-lead");
  const prevAvatar = document.getElementById("ob-prev-avatar");
  const bpName = document.getElementById("ob-prev-bp-name");
  const bpCount = document.getElementById("ob-prev-bp-count");
  const phaseList = document.getElementById("ob-phase-list");
  const msWrap = document.getElementById("ob-milestone-wrap");
  const msList = document.getElementById("ob-ms-list");

  let templates = [];
  if (tplDataEl) {
    try {
      templates = JSON.parse(tplDataEl.textContent || "[]");
    } catch (_err) {
      templates = [];
    }
  }

  const statusToneMap = {
    active: "green",
    completed: "green",
    in_progress: "blue",
    onboarding: "blue",
    on_hold: "amber",
    delayed: "amber",
    cancelled: "red",
  };

  function parseDate(val) {
    if (!val || !/^\d{4}-\d{2}-\d{2}$/.test(val)) return null;
    const [y, m, d] = val.split("-").map(Number);
    return new Date(Date.UTC(y, m - 1, d));
  }

  function fmtDate(dt) {
    return dt.toLocaleDateString("en-GB", {
      day: "2-digit",
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    });
  }

  function initials(text) {
    const parts = text.trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return "—";
    return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
  }

  function syncIdentity() {
    if (prevCode && codeEl) {
      const val = codeEl.value.trim();
      prevCode.textContent = val || "CODE";
      prevCode.classList.toggle("is-empty", !val);
    }
    if (prevTitle && nameEl) {
      const val = nameEl.value.trim();
      prevTitle.textContent = val || "Untitled project";
      prevTitle.classList.toggle("is-empty", !val);
    }
    if (prevStatus && status) {
      const opt = status.options[status.selectedIndex];
      const tone = statusToneMap[status.value] || "gray";
      prevStatus.className = `ob-prev-status is-${tone}`;
      prevStatus.innerHTML = `<span class="prj-dot" aria-hidden="true"></span>`;
      prevStatus.appendChild(document.createTextNode(opt ? opt.text : "Status"));
    }
    if (prevPrio && prioEl) {
      const opt = prioEl.options[prioEl.selectedIndex];
      prevPrio.textContent = opt ? opt.text : "Medium";
      prevPrio.className = `ob-prev-priority is-${prioEl.value || "medium"}`;
    }
    if (prevLead && leadEl) {
      const opt = leadEl.options[leadEl.selectedIndex];
      const label = leadEl.value && opt ? opt.text : "Not set";
      prevLead.textContent = label;
      if (prevAvatar) {
        prevAvatar.textContent = leadEl.value && opt ? initials(opt.text) : "—";
        const tone = leadEl.value ? label.length % 4 : 0;
        prevAvatar.className = `ltc-avatar is-tone-${tone} ob-prev-avatar${leadEl.value ? "" : " is-empty"}`;
      }
    }
  }

  function syncDates() {
    const s = startEl ? parseDate(startEl.value) : null;
    const e = endEl ? parseDate(endEl.value) : null;
    if (prevDates && prevDur) {
      if (s && e) {
        const diffDays = Math.round((e.getTime() - s.getTime()) / 86400000);
        prevDates.textContent = `${fmtDate(s)} → ${fmtDate(e)}`;
        if (diffDays < 0) {
          prevDur.textContent = "End date is before start date";
          prevDur.classList.add("is-warn");
        } else {
          const weeks = (diffDays / 7).toFixed(diffDays % 7 === 0 ? 0 : 1);
          prevDur.textContent = `${diffDays} day${diffDays === 1 ? "" : "s"} · ~${weeks} wk${weeks === "1" ? "" : "s"}`;
          prevDur.classList.remove("is-warn");
        }
      } else if (s) {
        prevDates.textContent = `Starts ${fmtDate(s)}`;
        prevDur.textContent = "Add planned end date for duration";
        prevDur.classList.remove("is-warn");
      } else if (e) {
        prevDates.textContent = `Ends ${fmtDate(e)}`;
        prevDur.textContent = "Add start date for duration";
        prevDur.classList.remove("is-warn");
      } else {
        prevDates.textContent = "Set start & end dates";
        prevDur.textContent = "Duration calculates automatically";
        prevDur.classList.remove("is-warn");
      }
    }
  }

  function renderBlueprint() {
    if (!tplSelect || !templates.length) return;
    const activeCode = tplSelect.value || templates[0].code;
    const tpl = templates.find((item) => item.code === activeCode) || templates[0];

    tplCards.forEach((card) => {
      const selected = card.getAttribute("data-template-card") === tpl.code;
      card.classList.toggle("is-selected", selected);
      card.setAttribute("aria-pressed", selected ? "true" : "false");
    });

    if (bpName) bpName.textContent = tpl.name;
    if (bpCount) {
      const pCount = (tpl.phases || []).length;
      const mCount = (tpl.milestones || []).length;
      bpCount.textContent = mCount ? `${pCount} phases · ${mCount} milestones` : `${pCount} phases`;
    }
    if (phaseList) {
      phaseList.innerHTML = "";
      (tpl.phases || []).forEach((phaseName, idx) => {
        const li = document.createElement("li");
        li.className = "ob-phase-item";
        const num = document.createElement("span");
        num.className = "ob-phase-num";
        num.textContent = String(idx + 1);
        const label = document.createElement("span");
        label.className = "ob-phase-name";
        label.textContent = phaseName;
        li.append(num, label);
        phaseList.appendChild(li);
      });
    }
    if (msWrap && msList) {
      const items = tpl.milestones || [];
      msWrap.hidden = !items.length;
      msList.innerHTML = "";
      const s = startEl ? parseDate(startEl.value) : null;
      const e = endEl ? parseDate(endEl.value) : null;
      const span = s && e && e.getTime() >= s.getTime() ? Math.round((e.getTime() - s.getTime()) / 86400000) : null;
      items.forEach((ms) => {
        const li = document.createElement("li");
        li.className = "ob-ms-item";
        const left = document.createElement("span");
        left.className = "ob-ms-name";
        left.textContent = ms.name;
        const right = document.createElement("span");
        right.className = "ob-ms-date tabular-nums";
        if (span !== null) {
          const dt = new Date(s.getTime() + Math.round(span * Number(ms.at || 0)) * 86400000);
          right.textContent = fmtDate(dt);
        } else {
          right.textContent = `${Math.round(Number(ms.at || 0) * 100)}%`;
        }
        li.append(left, right);
        msList.appendChild(li);
      });
    }
  }

  tplCards.forEach((card) => {
    card.addEventListener("click", () => {
      if (!tplSelect) return;
      tplSelect.value = card.getAttribute("data-template-card");
      tplSelect.dispatchEvent(new Event("change", { bubbles: true }));
    });
  });

  if (codeEl) codeEl.addEventListener("input", syncIdentity);
  if (nameEl) nameEl.addEventListener("input", syncIdentity);
  if (status) status.addEventListener("change", syncIdentity);
  if (prioEl) prioEl.addEventListener("change", syncIdentity);
  if (leadEl) leadEl.addEventListener("change", syncIdentity);
  if (startEl) startEl.addEventListener("change", () => { syncDates(); renderBlueprint(); });
  if (endEl) endEl.addEventListener("change", () => { syncDates(); renderBlueprint(); });
  if (tplSelect) tplSelect.addEventListener("change", renderBlueprint);

  syncIdentity();
  syncDates();
  renderBlueprint();
})();
