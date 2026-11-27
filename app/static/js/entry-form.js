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
  const list = document.getElementById("work-list");
  const emptyNote = document.getElementById("work-empty");
  const hidden = document.getElementById("works-json");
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

  const populatePhases = (select, projectId, selectedId = "") => {
    if (!projectId) {
      select.replaceChildren(el("option", { value: "", text: "Select a project first" }));
      select.disabled = true;
      return;
    }
    const items = phaseOptions(projectId);
    if (!items.length) {
      select.replaceChildren(el("option", { value: "", text: "No phases configured for this project" }));
      select.disabled = true;
      return;
    }
    select.disabled = false;
    select.replaceChildren(el("option", { value: "", text: "No phase" }));
    items.forEach(([id, name]) => {
      const option = el("option", { value: id, text: name });
      if (String(selectedId ?? "") === String(id)) option.selected = true;
      select.append(option);
    });
  };

  const buildMetric = (container, data = {}) => {
    const group = el("fieldset", { className: "metric-group border rounded p-3" });
    group.append(el("legend", { className: "float-none w-auto px-2 fs-6", text: "Test-metric group" }));
    group.append(el("input", { type: "hidden", "data-field": "id", value: data.id ?? "" }));
    const row = el("div", { className: "row g-2" });
    row.append(field("Testing category", selectControl("testing_category_id",
      (options.categories || []).map((c) => [c.id, c.label]), data.testing_category_id, "Select…"), "col-sm-4", true));
    row.append(field("Execution type", selectControl("execution_type", options.executionTypes || [], data.execution_type || "manual"), "col-sm-4"));
    row.append(field("Test suite", inputControl("test_suite", data.test_suite, "text", { maxlength: 120 }), "col-sm-4"));
    row.append(field("Module", inputControl("module", data.module, "text", { maxlength: 120 }), "col-sm-4"));
    row.append(field("Feature", inputControl("feature", data.feature, "text", { maxlength: 120 }), "col-sm-4"));
    row.append(field("Component", inputControl("component", data.component, "text", { maxlength: 120 }), "col-sm-4"));
    (options.countFields || []).forEach((name) => {
      const input = inputControl(name, data[name] ?? 0, "number", { min: 0, step: 1, inputmode: "numeric" });
      input.classList.add("metric-count");
      row.append(field(countLabels[name] || name, input, "col-6 col-md-3"));
    });
    row.append(field("Variance explanation", inputControl("variance_explanation", data.variance_explanation, "textarea", { maxlength: 1000 }), "col-md-6"));
    row.append(field("Notes", inputControl("notes", data.notes, "textarea", { maxlength: 4000 }), "col-md-6"));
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
    const row = el("fieldset", { className: "work-row border rounded p-3" });
    const legend = el("legend", { className: "float-none w-auto px-2 fs-6 fw-semibold", text: "Project work" });
    row.append(legend, el("input", { type: "hidden", "data-field": "id", value: data.id ?? "" }));
    const grid = el("div", { className: "row g-3" });
    const project = selectControl("project_id", (options.projects || []).map((p) => [p.id, p.label]), data.project_id, "Select a project");
    const phase = selectControl("phase_id", [], "", "Select a project first");
    populatePhases(phase, data.project_id, data.phase_id);
    const activity = selectControl("activity_type_id", (options.activityTypes || []).map((a) => [a.id, a.label]), data.activity_type_id, "Select an activity type");
    grid.append(field("Project", project, "col-md-6", true));
    grid.append(field("Project phase", phase, "col-md-6"));
    grid.append(field("Activity type", activity, "col-md-6", true));
    grid.append(field("Activity title", inputControl("title", data.title, "text", { maxlength: 200 }), "col-md-6", true));
    grid.append(field("Hours", inputControl("hours", data.hours ?? "0", "number", { min: 0, max: 24, step: options.step || 0.25 }), "col-6 col-md-3", true));
    grid.append(field("Status", selectControl("status", options.workStatuses || [], data.status || "in_progress"), "col-6 col-md-3"));
    grid.append(field("Work-item progress (%)", inputControl("work_item_progress_pct", data.work_item_progress_pct, "number", { min: 0, max: 100, step: 1 }), "col-6 col-md-3"));
    grid.append(field("Workstream", inputControl("workstream", data.workstream, "text", { maxlength: 120 }), "col-6 col-md-3"));
    grid.append(field("Module", inputControl("module", data.module, "text", { maxlength: 120 }), "col-md-6"));
    grid.append(field("Feature or component", inputControl("feature_component", data.feature_component, "text", { maxlength: 120 }), "col-md-6"));
    grid.append(field("Activity description", inputControl("description", data.description, "textarea"), "col-12"));
    grid.append(field("Work completed", inputControl("work_completed", data.work_completed, "textarea"), "col-md-6"));
    grid.append(field("Work pending", inputControl("work_pending", data.work_pending, "textarea"), "col-md-6"));
    grid.append(field("Next planned activity", inputControl("next_planned_activity", data.next_planned_activity, "textarea"), "col-md-6"));
    grid.append(field("Progress made today", inputControl("progress_made", data.progress_made, "textarea"), "col-md-6"));
    grid.append(el("div", { className: "col-12" }, [
      checkControl("has_blocker", "Blocker", data.has_blocker),
      checkControl("has_risk", "Risk", data.has_risk),
      checkControl("has_dependency", "Dependency", data.has_dependency),
    ]));
    const blockerBox = el("div", { className: "col-12 row g-2 blocker-fields" });
    blockerBox.append(field("Blocker title", inputControl("blocker_title", data.blocker_title, "text", { maxlength: 200 }), "col-md-8"));
    blockerBox.append(field("Blocker severity", selectControl("blocker_severity", options.severities || [], data.blocker_severity || "medium"), "col-md-4"));
    grid.append(blockerBox);
    grid.append(field("Comments", inputControl("comments", data.comments, "textarea"), "col-12"));

    const metrics = el("div", { className: "vstack gap-2 metric-list" });
    const addMetric = el("button", { type: "button", className: "btn btn-sm btn-outline-secondary add-metric" }, [
      el("i", { className: "bi bi-plus", "aria-hidden": "true" }), document.createTextNode(" Add test-metric group"),
    ]);
    const details = el("details", { className: "col-12 metric-details" }, [
      el("summary", { className: "fw-semibold", text: "Test metrics (optional — use separate groups for UI, API, etc.)" }),
      el("div", { className: "mt-2 vstack gap-2" }, [metrics, el("div", {}, [addMetric])]),
    ]);
    grid.append(details);
    const remove = el("button", { type: "button", className: "btn btn-sm btn-outline-danger remove-work" }, [
      el("i", { className: "bi bi-trash", "aria-hidden": "true" }), document.createTextNode(" Remove project work"),
    ]);
    grid.append(el("div", { className: "col-12 text-end" }, [remove]));
    row.append(grid);
    list.append(row);
    (data.metrics || []).forEach((metric) => buildMetric(metrics, metric));
    if ((data.metrics || []).length) details.open = true;
    syncWorkRow(row);
    renumber();
    return row;
  };

  const syncWorkRow = (row) => {
    const status = row.querySelector('[data-field="status"]').value;
    const blocker = row.querySelector('[data-field="has_blocker"]').checked || status === "blocked";
    row.querySelector(".blocker-fields").hidden = !blocker;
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
      row.querySelector("legend").textContent = `Project work ${index + 1}`;
      row.querySelectorAll(".metric-group").forEach((group, mIndex) => {
        group.querySelector("legend").textContent = `Test-metric group ${mIndex + 1}`;
      });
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

  const collect = () => [...list.querySelectorAll(".work-row")].map((row) => {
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
      "next_planned_activity", "progress_made", "comments", "blocker_title"].forEach((name) => {
      work[name] = ownValue(row, name) || null;
    });
    return work;
  });

  function checkMetric(group) {
    const n = (name) => Number(ownValue(group, name) || 0);
    const problems = [];
    const executed = n("executed");
    ["passed", "failed", "blocked", "skipped"].forEach((name) => {
      if (n(name) > executed) problems.push(`${countLabels[name]} cannot exceed executed.`);
    });
    if (n("passed") + n("failed") + n("blocked") + n("skipped") > executed) {
      problems.push("Passed + failed + blocked + skipped cannot exceed executed.");
    }
    (options.countFields || []).forEach((name) => {
      const raw = ownValue(group, name);
      if (raw !== "" && (!Number.isInteger(Number(raw)) || Number(raw) < 0)) {
        problems.push(`${countLabels[name]} must be a whole number of zero or more.`);
      }
    });
    group.querySelector(".metric-check").textContent = problems.join(" ");
    return problems;
  }

  const sync = () => {
    hidden.value = JSON.stringify(collect());
    if (window.htmx) window.htmx.trigger(form, "recalc");
  };

  const showServerErrors = () => {
    Object.entries(serverErrors || {}).forEach(([key, messages]) => {
      const match = key.match(/^works\[(\d+)\](?:\.metrics\[(\d+)\])?(?:\.(\w+))?$/);
      if (!match) return;
      const row = list.querySelectorAll(".work-row")[Number(match[1])];
      if (!row) return;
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
    const row = buildWork({});
    row.querySelector('[data-field="project_id"]').focus();
    sync();
  });

  list.addEventListener("click", (event) => {
    const removeWork = event.target.closest(".remove-work");
    const removeMetric = event.target.closest(".remove-metric");
    const addMetric = event.target.closest(".add-metric");
    if (removeWork) {
      const row = removeWork.closest(".work-row");
      const saved = ownValue(row, "id");
      if (saved && !window.confirm("Remove this saved project-work section when you save?")) return;
      row.remove();
      renumber();
      sync();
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
    if (row) syncWorkRow(row);
  });

  form.addEventListener("input", (event) => {
    const group = event.target.closest(".metric-group");
    if (group) checkMetric(group);
    sync();
  });
  form.addEventListener("change", sync);

  form.addEventListener("submit", (event) => {
    hidden.value = JSON.stringify(collect());
    const problems = [];
    list.querySelectorAll(".work-row").forEach((row, index) => {
      ["project_id", "activity_type_id", "title"].forEach((name) => {
        const node = own(row, name);
        const missing = !node.value.trim();
        node.classList.toggle("is-invalid", missing);
        if (missing) problems.push(`Project work ${index + 1}: ${node.closest("div").querySelector("label").firstChild.textContent} is required.`);
      });
      row.querySelectorAll(".metric-group").forEach((group, mIndex) => {
        const category = own(group, "testing_category_id");
        category.classList.toggle("is-invalid", !category.value);
        if (!category.value) problems.push(`Project work ${index + 1}, group ${mIndex + 1}: choose a testing category.`);
        checkMetric(group).forEach((text) => problems.push(`Project work ${index + 1}, group ${mIndex + 1}: ${text}`));
      });
    });
    if (problems.length) {
      event.preventDefault();
      event.stopImmediatePropagation();
      let summary = document.getElementById("client-errors");
      if (!summary) {
        summary = el("div", { className: "alert alert-danger", role: "alert", id: "client-errors", tabindex: "-1" });
        form.prepend(summary);
      }
      summary.replaceChildren(el("strong", { text: "Please correct the following:" }),
        el("ul", { className: "mb-0" }, problems.map((text) => el("li", { text }))));
      summary.focus();
    }
  }, true);

  initial.forEach((work) => buildWork(work));
  renumber();
  showServerErrors();
  hidden.value = JSON.stringify(collect());
})();
