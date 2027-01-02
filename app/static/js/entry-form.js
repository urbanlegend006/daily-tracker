(() => {
  "use strict";
  const form = document.getElementById("entry-form");
  if (!form) return;

  const readJson = (id, fallback) => {
    const node = document.getElementById(id);
    try { return node ? JSON.parse(node.textContent) : fallback; } catch (_) { return fallback; }
  };
  const options = readJson("entry-options", {});
  const initial = readJson("entry-initial", []);
  const serverErrors = readJson("entry-errors", {});
  const totalsPanel = document.getElementById("totals-panel");
  const markDirty = () => {
    if (totalsPanel) totalsPanel.classList.add("is-dirty");
  };
  form.addEventListener("input", markDirty, true);
  form.addEventListener("change", markDirty, true);
  form.addEventListener("submit", markDirty, true);
  if (Object.keys(serverErrors || {}).length) markDirty();
  const list = document.getElementById("work-list");
  const workStatus = document.getElementById("work-list-status");
  const emptyNote = document.getElementById("work-empty");
  const hidden = document.getElementById("works-json");
  const announceWork = (message) => {
    if (!workStatus) return;
    workStatus.textContent = "";
    window.setTimeout(() => { workStatus.textContent = message; }, 0);
  };
  const countLabels = {
    planned: "Planned", designed: "Designed", reviewed: "Reviewed",
    automation_candidates: "Automation candidates", automated: "Automated", executed: "Executed",
    passed: "Passed", failed: "Failed", blocked: "Blocked", skipped: "Skipped", not_run: "Not run",
    defects_raised: "Defects raised", defects_retested: "Defects retested", defects_closed: "Defects closed",
    scripts_created: "Scripts created", scripts_updated: "Scripts updated", scripts_executed: "Scripts executed",
  };
  let uid = 0;

  const el = (tag, attrs = {}, children = []) => {
    const node = document.createElement(tag);
    Object.entries(attrs).forEach(([key, value]) => {
      if (value === undefined || value === null || value === false) return;
      if (key === "text") node.textContent = value;
      else if (key === "className") node.className = value;
      else node.setAttribute(key, value === true ? "" : String(value));
    });
    children.forEach((child) => child && node.append(child));
    return node;
  };

  const field = (title, control, col = "col-md-6", required = false) => {
    const label = el("label", { className: "form-label", for: control.id, text: title });
    if (required) label.append(el("span", { className: "text-danger", "aria-hidden": "true", text: " *" }));
    return el("div", { className: col }, [label, control]);
  };

  const selectControl = (name, items, value, blank) => {
    const id = `w${++uid}-${name}`;
    const select = el("select", { className: "form-select", id, "data-field": name });
    if (blank !== undefined) select.append(el("option", { value: "", text: blank }));
    items.forEach(([code, text]) => {
      const option = el("option", { value: code, text });
      if (String(value ?? "") === String(code)) option.selected = true;
      select.append(option);
    });
    return select;
  };

  const inputControl = (name, value, type = "text", attrs = {}) => {
    const id = `w${++uid}-${name}`;
    const input = el(type === "textarea" ? "textarea" : "input", {
      className: "form-control", id, "data-field": name, ...(type === "textarea" ? { rows: 2 } : { type }), ...attrs,
    });
    input.value = value ?? "";
    return input;
  };

  const checkControl = (name, title, checked) => {
    const id = `w${++uid}-${name}`;
    const input = el("input", { className: "form-check-input", type: "checkbox", id, "data-field": name });
    input.checked = Boolean(checked);
    return el("div", { className: "form-check form-check-inline" }, [
      input, el("label", { className: "form-check-label", for: id, text: title }),
    ]);
  };

  const phaseOptions = (projectId) =>
    ((options.phases || {})[projectId] || []).map((phase) => [phase.id, phase.name]);

  const populateSelect = (select, items, selectedId, emptyProjectMsg, noItemsMsg, blankLabel) => {
    if (!select) return;
    if (!items && emptyProjectMsg) {
      select.replaceChildren(el("option", { value: "", text: emptyProjectMsg }));
      select.disabled = true;
      return;
    }
    if (!items.length) {
      select.replaceChildren(el("option", { value: "", text: noItemsMsg }));
      select.disabled = true;
      return;
    }
    select.disabled = false;
    select.replaceChildren(el("option", { value: "", text: blankLabel }));
    items.forEach(([id, name]) => {
      const option = el("option", { value: id, text: name });
      if (String(selectedId ?? "") === String(id)) option.selected = true;
      select.append(option);
    });
  };

  const populatePhases = (select, projectId, selectedId = "") => {
    if (!projectId) {
      populateSelect(select, null, "", "Choose a project first", "", "");
      return;
    }
    populateSelect(
      select,
      phaseOptions(projectId),
      selectedId,
      "",
      "No phases configured for this project",
      "No phase"
    );
  };

  const CORE_COUNTS = ["planned", "executed", "passed", "failed", "blocked"];

  const executionToggle = (value) => {
    const current = value === "automated" ? "automated" : "manual";
    const groupName = `exec-type-${++uid}`;
    const hiddenInput = el("input", {
      type: "hidden",
      id: `w${uid}-execution_type`,
      "data-field": "execution_type",
      value: current,
    });
    const btnGroup = el("div", {
      className: "btn-group w-100 execution-type-toggle",
      role: "group",
      "aria-label": "Execution type",
    });
    const choices = (options.executionTypes || [["manual", "Manual"], ["automated", "Automated"]])
      .filter(([code]) => code === "manual" || code === "automated");
    choices.forEach(([code, text]) => {
      const radioId = `${groupName}-${code}`;
      const radio = el("input", {
        type: "radio",
        className: "btn-check",
        name: groupName,
        id: radioId,
        value: code,
        autocomplete: "off",
      });
      if (current === code) radio.checked = true;
      radio.addEventListener("change", () => {
        if (radio.checked) {
          hiddenInput.value = code;
          hiddenInput.dispatchEvent(new Event("change", { bubbles: true }));
        }
      });
      const icon = el("i", {
        className: `bi ${code === "automated" ? "bi-robot" : "bi-person-check"} me-1`,
        "aria-hidden": "true",
      });
      const lbl = el("label", { className: "btn btn-outline-primary btn-sm", for: radioId }, [
        icon, document.createTextNode(text),
      ]);
      btnGroup.append(radio, lbl);
    });
    const wrap = el("div", {}, [
      hiddenInput,
      btnGroup,
      el("div", {
        className: "form-text",
        text: "Use a separate test-metric group for manual and automated test runs.",
      }),
    ]);
    return wrap;
  };

  const projectSelectControl = (value) => {
    const id = `w${++uid}-project_id`;
    const select = el("select", { className: "form-select", id, "data-field": "project_id" });
    select.append(el("option", { value: "", text: "Select a project" }));
    const projects = options.projects || [];
    const hasAssignedMeta = projects.some((p) => p.assigned === true);
    const hasOtherMeta = projects.some((p) => p.assigned === false);
    const addOption = (parent, p) => {
      const option = el("option", { value: p.id, text: p.label });
      if (String(value ?? "") === String(p.id)) option.selected = true;
      parent.append(option);
    };
    if (hasAssignedMeta && hasOtherMeta) {
      const assignedGroup = el("optgroup", { label: "My assigned projects" });
      const otherGroup = el("optgroup", { label: "Other active projects" });
      projects.forEach((p) => addOption(p.assigned ? assignedGroup : otherGroup, p));
      select.append(assignedGroup, otherGroup);
    } else {
      projects.forEach((p) => addOption(select, p));
    }
    return select;
  };

  const buildMetric = (container, data = {}) => {
    const group = el("fieldset", { className: "metric-group border rounded p-3" });
    group.append(el("legend", { className: "float-none w-auto px-2 fs-6", text: "Test-metric group" }));
    group.append(el("input", { type: "hidden", "data-field": "id", value: data.id ?? "" }));
    const row = el("div", { className: "row g-2 align-items-start" });
    row.append(field("Testing category", selectControl("testing_category_id",
      (options.categories || []).map((c) => [c.id, c.label]), data.testing_category_id, "Select…"), "col-md-6", true));
    const execControl = executionToggle(data.execution_type);
    const execLabel = el("label", { className: "form-label", text: "Execution type" });
    row.append(el("div", { className: "col-md-6" }, [execLabel, execControl]));
    row.append(field("Test suite", inputControl("test_suite", data.test_suite, "text", { maxlength: 120, placeholder: "e.g. Smoke / API suite" }), "col-12"));
    CORE_COUNTS.forEach((name) => {
      const input = inputControl(name, data[name] ?? 0, "number", { min: 0, max: 1_000_000, step: 1, inputmode: "numeric" });
      input.classList.add("metric-count");
      row.append(field(countLabels[name] || name, input, "col-6 col-sm-4 col-md"));
    });
    row.append(el("p", {
      className: "col-12 form-text mb-0 mt-1",
      text: "Enter today's counts for this entry only (not cumulative project totals). Reports sum counts across the selected date range.",
    }));

    const extraFields = (options.countFields || []).filter((name) => !CORE_COUNTS.includes(name));
    const hasExtended =
      ["module", "feature", "component", "variance_explanation", "notes"].some((k) => Boolean(data[k]))
      || extraFields.some((k) => Number(data[k] || 0) > 0);
    const extraGrid = el("div", { className: "row g-2 mt-1" });
    extraGrid.append(field("Module", inputControl("module", data.module, "text", { maxlength: 120 }), "col-sm-4"));
    extraGrid.append(field("Feature", inputControl("feature", data.feature, "text", { maxlength: 120 }), "col-sm-4"));
    extraGrid.append(field("Component", inputControl("component", data.component, "text", { maxlength: 120 }), "col-sm-4"));
    extraFields.forEach((name) => {
      const input = inputControl(name, data[name] ?? 0, "number", { min: 0, max: 1_000_000, step: 1, inputmode: "numeric" });
      input.classList.add("metric-count");
      extraGrid.append(field(countLabels[name] || name, input, "col-6 col-md-3"));
    });
    extraGrid.append(field("Variance explanation", inputControl("variance_explanation", data.variance_explanation, "textarea", { maxlength: 1000 }), "col-md-6"));
    extraGrid.append(field("Notes", inputControl("notes", data.notes, "textarea", { maxlength: 4000 }), "col-md-6"));
    const extraDetails = el("details", { className: "col-12 metric-extra-details mt-1", open: hasExtended }, [
      el("summary", { className: "small fw-semibold text-primary", text: "Extended design, automation & defect counts (optional)" }),
      el("p", { className: "form-text mb-1", text: "Use these only when the day's work included design, automation, or defect handling. Omitted counts are treated as zero and therefore do not contribute to those project metrics." }),
      extraGrid,
    ]);
    row.append(extraDetails);

    const message = el("div", { className: "metric-check small text-danger col-12", role: "status" });
    row.append(message);
    const remove = el("button", { type: "button", className: "btn btn-sm btn-outline-danger remove-metric" }, [
      el("i", { className: "bi bi-trash", "aria-hidden": "true" }), document.createTextNode(" Remove group"),
    ]);
    row.append(el("div", { className: "col-12 text-end" }, [remove]));
    group.append(row);
    container.append(group);
    checkMetric(group);
    return group;
  };

  const buildWork = (data = {}) => {
    const row = el("fieldset", { className: "work-row border rounded" });
    const legend = el("legend", { className: "visually-hidden", text: "Project work" });
    row.append(legend, el("input", { type: "hidden", "data-field": "id", value: data.id ?? "" }));
    const summary = el("span", { className: "work-row-summary" });
    const toggle = el("button", {
      type: "button",
      className: "btn btn-sm btn-outline-secondary work-row-toggle",
      "aria-expanded": "true",
      text: "Close",
    });
    const removeHead = el("button", {
      type: "button",
      className: "btn btn-sm btn-outline-danger remove-work",
      title: "Remove project work",
      "aria-label": "Remove project work",
      "data-confirm": data.id ? "Remove this saved project work when you save the entry?" : undefined,
    }, [el("i", { className: "bi bi-trash", "aria-hidden": "true" })]);
    row.append(el("div", { className: "work-row-head" }, [
      summary,
      el("div", { className: "work-row-actions" }, [toggle, removeHead]),
    ]));
    const grid = el("div", { className: "row g-3" });
    const project = projectSelectControl(data.project_id);
    const phase = selectControl("phase_id", [], "", "Select a project first");
    populatePhases(phase, data.project_id, data.phase_id);
    const activity = selectControl("activity_type_id", (options.activityTypes || []).map((a) => [a.id, a.label]), data.activity_type_id, "Select an activity type");
    grid.append(field("Project", project, "col-md-6", true));
    grid.append(field("Project phase", phase, "col-md-6"));
    grid.append(field("Activity type", activity, "col-md-6", true));
    grid.append(field("Activity title", inputControl("title", data.title, "text", { maxlength: 200, placeholder: "Short task summary" }), "col-md-6", true));

    const hoursInput = inputControl("hours", data.hours ?? "0", "number", { min: 0, max: 24, step: options.step || 0.25 });
    const quickHours = el("div", { className: "d-flex flex-wrap gap-1 mt-1" },
      ["1", "2", "4", "8"].map((h) => el("button", {
        type: "button",
        className: "btn btn-sm btn-outline-secondary py-0 px-2 quick-hours-btn",
        "data-hours": h,
        text: `${h}h`,
      }))
    );
    const hoursCol = field("Hours", hoursInput, "col-6 col-md-4", true);
    hoursCol.append(quickHours);
    grid.append(hoursCol);
    grid.append(field("Status", selectControl("status", options.workStatuses || [], data.status || "in_progress"), "col-6 col-md-4"));
    grid.append(field("Work-item progress (%)", inputControl("work_item_progress_pct", data.work_item_progress_pct, "number", { min: 0, max: 100, step: 1 }), "col-12 col-md-4"));
    grid.append(field("Summary / description", inputControl("description", data.description, "textarea", { placeholder: "What was worked on today?" }), "col-12"));

    grid.append(el("div", { className: "col-12 d-flex flex-wrap gap-3" }, [
      checkControl("has_blocker", "Blocker", data.has_blocker),
      checkControl("has_risk", "Risk", data.has_risk),
      checkControl("has_dependency", "Dependency", data.has_dependency),
    ]));
    const blockerBox = el("div", { className: "col-12 row g-2 blocker-fields" });
    blockerBox.append(field("Blocker title", inputControl("blocker_title", data.blocker_title, "text", { maxlength: 200 }), "col-md-8"));
    blockerBox.append(field("Blocker severity", selectControl("blocker_severity", options.severities || [], data.blocker_severity || "medium"), "col-md-4"));
    grid.append(blockerBox);

    const riskBox = el("div", { className: "col-12 row g-2 risk-fields" });
    riskBox.append(field("Risk title (creates linked risk)", inputControl("risk_title", data.risk_title, "text", { maxlength: 200, placeholder: "Optional: log a new risk" }), "col-md-8"));
    riskBox.append(field("Risk impact (1–5)", selectControl("risk_impact", [[1,"1 — Minimal"],[2,"2 — Minor"],[3,"3 — Moderate"],[4,"4 — Major"],[5,"5 — Severe"]], data.risk_impact || "3"), "col-md-4"));
    grid.append(riskBox);

    const depBox = el("div", { className: "col-12 row g-2 dependency-fields" });
    depBox.append(field("Dependency description (creates linked item)", inputControl("dependency_title", data.dependency_title, "text", { maxlength: 500, placeholder: "Optional: log a new dependency" }), "col-md-8"));
    depBox.append(field("Required by", inputControl("dependency_required_by", data.dependency_required_by, "date"), "col-md-4"));
    grid.append(depBox);

    const hasMoreWork = ["workstream", "module", "feature_component", "work_completed", "work_pending",
      "next_planned_activity", "progress_made", "comments"].some((k) => Boolean(data[k]));
    const moreGrid = el("div", { className: "row g-3 mt-1" });
    moreGrid.append(field("Workstream", inputControl("workstream", data.workstream, "text", { maxlength: 120 }), "col-md-4"));
    moreGrid.append(field("Module", inputControl("module", data.module, "text", { maxlength: 120 }), "col-md-4"));
    moreGrid.append(field("Feature or component", inputControl("feature_component", data.feature_component, "text", { maxlength: 120 }), "col-md-4"));
    moreGrid.append(field("Work completed", inputControl("work_completed", data.work_completed, "textarea"), "col-md-6"));
    moreGrid.append(field("Work pending", inputControl("work_pending", data.work_pending, "textarea"), "col-md-6"));
    moreGrid.append(field("Next planned activity", inputControl("next_planned_activity", data.next_planned_activity, "textarea"), "col-md-6"));
    moreGrid.append(field("Progress made today", inputControl("progress_made", data.progress_made, "textarea"), "col-md-6"));
    moreGrid.append(field("Task notes", inputControl("comments", data.comments, "textarea"), "col-12"));
    grid.append(el("details", { className: "col-12 work-extra-details", open: hasMoreWork }, [
      el("summary", { className: "small fw-semibold text-primary", text: "Detailed breakdown & task notes (optional)" }),
      moreGrid,
    ]));

    const metrics = el("div", { className: "vstack gap-2 metric-list" });
    const addMetric = el("button", { type: "button", className: "btn btn-sm btn-outline-secondary add-metric" }, [
      el("i", { className: "bi bi-plus", "aria-hidden": "true" }), document.createTextNode(" Add test-metric group"),
    ]);
    const details = el("details", { className: "col-12 metric-details" }, [
      el("summary", { className: "fw-semibold", text: "Test metrics (optional — add one group per testing category)" }),
      el("div", { className: "mt-2 vstack gap-2" }, [
        el("p", { className: "form-text mb-0", text: "Enter counts for testing completed today. Leave fields blank if they do not apply." }),
        metrics,
        el("div", {}, [addMetric]),
      ]),
    ]);
    grid.append(details);
    const body = el("div", { className: "work-row-body" }, [grid]);
    row.append(body);
    list.append(row);
    (data.metrics || []).forEach((metric) => buildMetric(metrics, metric));
    if ((data.metrics || []).length) details.open = true;
    syncWorkRow(row);
    renumber();
    return row;
  };

  const isEmptyRow = (row) => {
    const value = (name) => ownValue(row, name);
    return (
      !value("id") &&
      !value("project_id") &&
      !value("activity_type_id") &&
      !value("title") &&
      (!value("hours") || value("hours") === "0") &&
      !row.querySelector(".metric-group") &&
      !value("description") &&
      !value("has_blocker") &&
      !value("has_risk") &&
      !value("has_dependency")
    );
  };

  const updateSummary = (row) => {
    const summary = row.querySelector(".work-row-summary");
    if (!summary) return;
    const projectId = ownValue(row, "project_id");
    const project = (options.projects || []).find((item) => String(item.id) === String(projectId));
    if (!project) {
      summary.replaceChildren(el("span", { className: "work-row-empty text-secondary", text: "New project work" }));
      return;
    }
    const [code, ...nameParts] = String(project.label).split(" — ");
    const projectName = nameParts.join(" — ") || code;
    const title = ownValue(row, "title") || projectName;
    const statusCode = ownValue(row, "status") || "";
    const statusEntry = (options.workStatuses || []).find(([value]) => String(value) === statusCode);
    const statusText = statusEntry ? statusEntry[1] : statusCode;
    const hours = ownValue(row, "hours") || "0";
    const markers = [];
    if (ownValue(row, "has_blocker") || statusCode === "blocked") markers.push(["Blocker", "marker-danger"]);
    if (ownValue(row, "has_risk")) markers.push(["Risk", "marker-warning"]);
    if (ownValue(row, "has_dependency")) markers.push(["Dependency", "marker-info"]);
    const nodes = [
      el("span", { className: "work-row-index font-monospace", "aria-hidden": "true", text: row.dataset.indexLabel || "01" }),
      el("span", { className: "work-row-code tag-primary", text: code }),
      el("span", { className: "work-row-title", text: title }),
    ];
    if (statusText) nodes.push(el("span", { className: "work-row-status small text-secondary", text: statusText }));
    markers.forEach(([label, cls]) => nodes.push(el("span", { className: `ledger-marker ${cls}`, text: label })));
    nodes.push(el("span", { className: "work-row-hours font-monospace", text: `${hours} h` }));
    summary.replaceChildren(...nodes);
  };

  const setCollapsed = (row, collapsed) => {
    row.classList.toggle("is-collapsed", collapsed);
    const toggle = row.querySelector(".work-row-toggle");
    if (toggle) {
      toggle.textContent = collapsed ? "Edit" : "Close";
      toggle.setAttribute("aria-expanded", collapsed ? "false" : "true");
    }
  };

  const expandRow = (row) => {
    list.querySelectorAll(".work-row").forEach((other) => {
      if (other !== row) setCollapsed(other, true);
    });
    setCollapsed(row, false);
  };

  const syncWorkRow = (row) => {
    const status = row.querySelector('[data-field="status"]').value;
    const blocker = row.querySelector('[data-field="has_blocker"]').checked || status === "blocked";
    row.querySelector(".blocker-fields").hidden = !blocker;
    const riskBox = row.querySelector(".risk-fields");
    if (riskBox) riskBox.hidden = !row.querySelector('[data-field="has_risk"]').checked;
    const depBox = row.querySelector(".dependency-fields");
    if (depBox) depBox.hidden = !row.querySelector('[data-field="has_dependency"]').checked;
    const activityId = row.querySelector('[data-field="activity_type_id"]').value;
    const activity = (options.activityTypes || []).find((a) => String(a.id) === activityId);
    const details = row.querySelector(".metric-details");
    if (activity && activity.testing && !details.dataset.autoOpened) {
      details.open = true;
      details.dataset.autoOpened = "1";
    }
  };

  const renumber = () => {
    const rows = [...list.querySelectorAll(".work-row")];
    rows.forEach((row, index) => {
      row.dataset.indexLabel = String(index + 1).padStart(2, "0");
      const legend = row.querySelector("legend");
      if (legend) legend.textContent = `Project work ${index + 1}`;
      row.querySelectorAll(".metric-group").forEach((group, mIndex) => {
        group.querySelector("legend").textContent = `Test-metric group ${mIndex + 1}`;
      });
      updateSummary(row);
    });
    emptyNote.hidden = rows.length > 0;
  };

  const own = (scope, name) => [...scope.querySelectorAll(`[data-field="${name}"]`)]
    .find((node) => node.closest(".metric-group") === (scope.classList.contains("metric-group") ? scope : null));

  const ownValue = (scope, name) => {
    const node = own(scope, name);
    if (!node) return null;
    return node.type === "checkbox" ? node.checked : node.value.trim();
  };

  const toInt = (text) => (text === "" || text === null ? null : Number(text));

  const collect = () => [...list.querySelectorAll(".work-row")]
    .filter((row) => !isEmptyRow(row))
    .map((row) => {
    const work = {
      id: toInt(ownValue(row, "id")),
      project_id: toInt(ownValue(row, "project_id")) || 0,
      phase_id: toInt(ownValue(row, "phase_id")),
      activity_type_id: toInt(ownValue(row, "activity_type_id")) || 0,
      title: ownValue(row, "title"),
      hours: ownValue(row, "hours") || "0",
      status: ownValue(row, "status"),
      work_item_progress_pct: ownValue(row, "work_item_progress_pct") || null,
      has_blocker: ownValue(row, "has_blocker"),
      has_risk: ownValue(row, "has_risk"),
      has_dependency: ownValue(row, "has_dependency"),
      blocker_severity: ownValue(row, "blocker_severity"),
      risk_impact: toInt(ownValue(row, "risk_impact")) || 3,
      metrics: [...row.querySelectorAll(".metric-group")].map((group) => {
        const metric = {
          id: toInt(ownValue(group, "id")),
          testing_category_id: toInt(ownValue(group, "testing_category_id")) || 0,
          execution_type: ownValue(group, "execution_type"),
        };
        ["test_suite", "module", "feature", "component", "notes", "variance_explanation"].forEach((name) => {
          metric[name] = ownValue(group, name) || null;
        });
        (options.countFields || []).forEach((name) => {
          const raw = ownValue(group, name);
          metric[name] = raw === "" ? 0 : Number(raw);
        });
        return metric;
      }),
    };
    ["workstream", "module", "feature_component", "description", "work_completed", "work_pending",
      "next_planned_activity", "progress_made", "comments", "blocker_title", "risk_title",
      "dependency_title", "dependency_required_by"].forEach((name) => {
      work[name] = ownValue(row, name) || null;
    });
    return work;
  });

  function checkMetric(group) {
    const n = (name) => Number(ownValue(group, name) || 0);
    const problems = [];
    const executed = n("executed");
    ["passed", "failed", "blocked", "skipped"].forEach((name) => {
      if (n(name) > executed) {
        problems.push(`${countLabels[name]} (${n(name)}) cannot exceed executed (${executed}).`);
      }
    });
    const recordedOutcomes = n("passed") + n("failed") + n("blocked") + n("skipped");
    if (recordedOutcomes > executed) {
      problems.push(
        `Passed, failed, blocked and skipped combined (${recordedOutcomes}) cannot exceed executed (${executed}).`
      );
    }
    (options.countFields || []).forEach((name) => {
      const raw = ownValue(group, name);
      if (raw !== "" && (!Number.isInteger(Number(raw)) || Number(raw) < 0 || Number(raw) > 1_000_000)) {
        problems.push(`${countLabels[name]} must be a whole number from 0 to 1,000,000.`);
      }
    });
    group.querySelector(".metric-check").textContent = problems.join(" ");
    return problems;
  }

  const sync = () => {
    const complete = collect().filter((w) => w.project_id || w.activity_type_id || w.title || Number(w.hours || 0) > 0);
    hidden.value = JSON.stringify(complete);
    if (window.htmx) window.htmx.trigger(form, "recalc");
  };

  const showServerErrors = () => {
    Object.entries(serverErrors || {}).forEach(([key, messages]) => {
      const match = key.match(/^works\[(\d+)\](?:\.metrics\[(\d+)\])?(?:\.(\w+))?$/);
      if (!match) return;
      const row = list.querySelectorAll(".work-row")[Number(match[1])];
      if (!row) return;
      setCollapsed(row, false);
      let scope = row;
      if (match[2] !== undefined) {
        scope = row.querySelectorAll(".metric-group")[Number(match[2])] || row;
        row.querySelector(".metric-details").open = true;
      }
      const target = match[3] ? own(scope, match[3]) : null;
      const message = el("div", { className: "invalid-feedback d-block", text: messages.join(" ") });
      if (target) {
        target.classList.add("is-invalid");
        target.setAttribute("aria-invalid", "true");
        target.insertAdjacentElement("afterend", message);
      } else {
        scope.prepend(message);
      }
    });
  };

  document.getElementById("add-work").addEventListener("click", () => {
    const rows = [...list.querySelectorAll(".work-row")];
    const editor = rows.find((row) => !row.classList.contains("is-collapsed")) || null;
    if (editor && isEmptyRow(editor)) {
      editor.querySelector('[data-field="project_id"]').focus();
      return;
    }
    if (editor) {
      const missing = [];
      ["project_id", "activity_type_id", "title"].forEach((name) => {
        const node = own(editor, name);
        const invalid = !node.value.trim();
        node.classList.toggle("is-invalid", invalid);
        if (invalid) missing.push(node);
      });
      if (missing.length) {
        let hint = editor.querySelector(".work-row-add-hint");
        if (!hint) {
          hint = el("div", { className: "alert alert-warning small py-2 mb-2 work-row-add-hint", role: "status" });
          editor.prepend(hint);
        }
        hint.textContent = "Choose a project and activity type, then enter an activity title before adding another row.";
        missing[0].focus();
        return;
      }
      const existingHint = editor.querySelector(".work-row-add-hint");
      if (existingHint) existingHint.remove();
      setCollapsed(editor, true);
      updateSummary(editor);
    }
    const row = buildWork({});
    expandRow(row);
    announceWork(`Project work ${Number(row.dataset.indexLabel || rows.length + 1)} added`);
    row.querySelector('[data-field="project_id"]').focus();
    sync();
  });

  list.addEventListener("click", (event) => {
    const rowToggle = event.target.closest(".work-row-toggle");
    const quickHours = event.target.closest(".quick-hours-btn");
    const removeWork = event.target.closest(".remove-work");
    const removeMetric = event.target.closest(".remove-metric");
    const addMetric = event.target.closest(".add-metric");
    if (rowToggle) {
      const row = rowToggle.closest(".work-row");
      if (row.classList.contains("is-collapsed")) {
        expandRow(row);
      } else {
        setCollapsed(row, true);
        updateSummary(row);
      }
    } else if (quickHours) {
      const row = quickHours.closest(".work-row");
      const hoursNode = own(row, "hours");
      if (hoursNode) {
        hoursNode.value = quickHours.dataset.hours || "0";
        hoursNode.dispatchEvent(new Event("input", { bubbles: true }));
        hoursNode.dispatchEvent(new Event("change", { bubbles: true }));
        sync();
      }
    } else if (removeWork) {
      const row = removeWork.closest(".work-row");
      const removedIndex = Number(row.dataset.indexLabel || 0);
      row.remove();
      renumber();
      sync();
      announceWork(`Project work ${removedIndex} removed`);
    } else if (removeMetric) {
      removeMetric.closest(".metric-group").remove();
      renumber();
      sync();
    } else if (addMetric) {
      const group = buildMetric(addMetric.closest(".work-row").querySelector(".metric-list"), {});
      renumber();
      group.querySelector('[data-field="testing_category_id"]').focus();
      sync();
    }
  });

  list.addEventListener("change", (event) => {
    const row = event.target.closest(".work-row");
    if (row && event.target.dataset.field === "project_id") {
      populatePhases(own(row, "phase_id"), event.target.value);
    }
    if (row) {
      syncWorkRow(row);
      updateSummary(row);
    }
  });

  form.addEventListener("input", (event) => {
    const group = event.target.closest(".metric-group");
    if (group) checkMetric(group);
    const row = event.target.closest(".work-row");
    if (row) updateSummary(row);
    sync();
  });
  form.addEventListener("change", (event) => {
    const row = event.target.closest(".work-row");
    if (row) updateSummary(row);
    sync();
  });

  const validateEntryForm = () => {
    const complete = collect().filter((w) => w.project_id && w.activity_type_id && w.title);
    hidden.value = JSON.stringify(complete);
    const problems = [];
    const capacityInput = document.getElementById("f-standard_capacity_hours");
    if (capacityInput) {
      const capMissing = !capacityInput.value.trim();
      capacityInput.classList.toggle("is-invalid", capMissing);
      if (capMissing) problems.push("Enter available capacity in hours.");
    }
    const fieldPrompts = {
      project_id: "choose a project",
      activity_type_id: "choose an activity type",
      title: "enter an activity title",
    };
    [...list.querySelectorAll(".work-row")]
      .filter((row) => !isEmptyRow(row))
      .forEach((row, index) => {
      ["project_id", "activity_type_id", "title"].forEach((name) => {
        const node = own(row, name);
        const missing = !node.value.trim();
        node.classList.toggle("is-invalid", missing);
        if (missing) problems.push(`Project work ${index + 1}: ${fieldPrompts[name]}.`);
      });
      const blockerCheck = own(row, "has_blocker");
      const blockerTitle = own(row, "blocker_title");
      if (blockerCheck && blockerCheck.checked && blockerTitle && !blockerTitle.value.trim()) {
        blockerTitle.classList.add("is-invalid");
        problems.push(`Project work ${index + 1}: add a blocker title or clear the Blocker checkbox.`);
      } else if (blockerTitle) {
        blockerTitle.classList.remove("is-invalid");
      }
      row.querySelectorAll(".metric-group").forEach((group, mIndex) => {
        const category = own(group, "testing_category_id");
        category.classList.toggle("is-invalid", !category.value);
        if (!category.value) {
          problems.push(`Project work ${index + 1}, test-metric group ${mIndex + 1}: choose a testing category.`);
        }
        checkMetric(group).forEach((text) => {
          problems.push(`Project work ${index + 1}, test-metric group ${mIndex + 1}: ${text}`);
        });
      });
    });
    if (problems.length) {
      let summary = document.getElementById("client-errors");
      if (!summary) {
        summary = el("div", { className: "alert alert-danger", role: "alert", id: "client-errors", tabindex: "-1" });
        form.prepend(summary);
      }
      summary.replaceChildren(el("strong", { text: "Please fix these issues:" }),
        el("ul", { className: "mb-0" }, problems.map((text) => el("li", { text }))));
      summary.focus();
      return false;
    }
    return true;
  };

  form.addEventListener("dt:validate", (event) => {
    if (!validateEntryForm()) {
      event.preventDefault();
    }
  });

  form.addEventListener("submit", (event) => {
    if (!validateEntryForm()) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);

  initial.forEach((work) => {
    const row = buildWork(work);
    setCollapsed(row, true);
  });
  if (initial.length === 0) {
    const editor = buildWork({});
    expandRow(editor);
  }
  renumber();
  showServerErrors();
  hidden.value = JSON.stringify(collect());
})();
