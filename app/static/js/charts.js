(() => {
  "use strict";
  // Accessible categorical palette: distinct hue and luminance, with semantic overrides below.
  const lightPalette = [
    "#0000C9", "#006EB2", "#187D5A", "#A96508", "#6B4FBB", "#9C3D7A",
    "#005E5E", "#B23A48", "#3F6C9E", "#7A5A2E", "#4E7D3A", "#7B4B94",
  ];
  const darkPalette = [
    "#6397FF", "#68D1FF", "#58C99A", "#E7B45A", "#B9A6FF", "#F39AC7",
    "#5ED6C8", "#F07888", "#A8C7FF", "#D7C48C", "#9FD17A", "#D2A8F0",
  ];

  const healthLight = {
    green: "#16A34A",
    amber: "#D97706",
    red: "#DC2626",
    not_assessed: "#707382",
    on_hold: "#D97706",
    completed: "#2563B8",
  };
  const healthDark = {
    green: "#4ADE80",
    amber: "#FBBF24",
    red: "#F87171",
    not_assessed: "#9698A7",
    on_hold: "#FBBF24",
    completed: "#72A8F5",
  };

  const getChartTheme = () => {
    const dark = document.documentElement.dataset.theme === "dark";
    const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    return {
      dark,
      palette: dark ? darkPalette : lightPalette,
      health: dark ? healthDark : healthLight,
      titleColor: dark ? "#FFFFFF" : "#0A0A0A",
      textColor: dark ? "#CFDFFF" : "#525252",
      axisLineColor: dark ? "#2b3044" : "#C9C9C9",
      splitLineColor: dark ? "#2b3044" : "#E0E0E0",
      tooltipBg: dark ? "#181b26" : "#FFFFFF",
      tooltipBorder: dark ? "#3e4663" : "#E0E0E0",
      pieBorder: dark ? "#11131b" : "#FFFFFF",
      animate: !reducedMotion,
    };
  };

  const isEmpty = (spec) => {
    if (spec.type === "pie") return !(spec.data || []).some((item) => item.value > 0);
    return !(spec.categories || []).length
      || !(spec.series || []).some((series) =>
        (series.data || []).some((value) => value !== null && value !== undefined)
      );
  };

  const semanticSeriesColor = (name, dark) => {
    const key = String(name || "").trim().toLowerCase();
    if (key === "planned" || key.startsWith("planned ")) {
      return dark ? "#AEB7D6" : "#525252";
    }
    if (key === "actual" || key.startsWith("actual ")) {
      return dark ? "#35B6FF" : "#0000C9";
    }
    if (
      key === "passed" ||
      key === "pass rate" ||
      key === "closed" ||
      key === "defects closed"
    ) {
      return dark ? "#58C99A" : "#187D5A";
    }
    if (
      key === "failed" ||
      key === "failure rate" ||
      key === "raised" ||
      key === "defects raised"
    ) {
      return dark ? "#F07888" : "#C3384A";
    }
    if (key === "blocked") return dark ? "#E7B45A" : "#A96508";
    if (key === "skipped") return dark ? "#9698A7" : "#707382";
    if (key === "designed") return dark ? "#9698A7" : "#707382";
    if (key === "reviewed") return dark ? "#68D1FF" : "#006EB2";
    if (key === "automated") return dark ? "#58C99A" : "#187D5A";
    if (key === "manual") return dark ? "#72A8F5" : "#3578FF";
    if (key === "project work") return dark ? "#35B6FF" : "#0000C9";
    if (key === "non-project") return dark ? "#E7B45A" : "#A96508";
    if (key === "automated executed") return dark ? "#58C99A" : "#187D5A";
    if (key === "scripts created") return dark ? "#E7B45A" : "#A96508";
    if (key === "scripts updated") return dark ? "#68D1FF" : "#006EB2";
    if (key === "other work" || key === "other projects") {
      return dark ? "#9698A7" : "#707382";
    }
    return undefined;
  };

  const semanticPieColor = (name, dark) => {
    const key = String(name || "").trim().toLowerCase();
    if (key === "critical" || key === "high" || key === "red") {
      return dark ? "#F07888" : "#C3384A";
    }
    if (key === "medium" || key === "amber" || key === "in progress") {
      return dark ? "#E7B45A" : "#A96508";
    }
    if (key === "low" || key === "green" || key === "closed") {
      return dark ? "#58C99A" : "#187D5A";
    }
    if (key === "open" || key === "blue") return dark ? "#72A8F5" : "#0000C9";
    if (key === "pending" || key === "skipped" || key === "not assessed") {
      return dark ? "#9698A7" : "#707382";
    }
    return undefined;
  };

  const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const formatShortDate = (raw) => {
    const str = String(raw || "");
    const m = str.match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (!m) return str;
    const month = MONTH_NAMES[Number(m[2]) - 1];
    return month ? `${m[3]} ${month}` : str;
  };
  const formatAxisLabel = (raw, maxLen = 18) => {
    const formatted = formatShortDate(raw);
    return formatted.length > maxLen ? `${formatted.slice(0, maxLen - 1)}…` : formatted;
  };
  const escHtml = (value) => String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

  const tooltipRow = (label, value, { marker = "", indent = false, bold = false } = {}) => {
    const padLeft = indent ? "padding-left:14px;" : "";
    const weight = bold ? "font-weight:600;" : "";
    return `<tr><td style="padding:2px 12px 2px 0;${padLeft}${weight}white-space:nowrap;">${marker}${escHtml(label)}</td><td style="padding:2px 0;text-align:right;font-variant-numeric:tabular-nums;${weight}white-space:nowrap;">${value}</td></tr>`;
  };

  const tooltipShell = (title, bodyHtml, theme) => (
    `<div style="font-family:Inter,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;font-size:12px;line-height:1.4;color:${theme.titleColor};">`
    + (title ? `<div style="font-weight:600;margin-bottom:4px;padding-bottom:4px;border-bottom:1px solid ${theme.tooltipBorder};">${escHtml(title)}</div>` : "")
    + `<table style="border-collapse:collapse;width:100%;">${bodyHtml}</table></div>`
  );

  const axisTooltipFormatter = (params) => {
    const rows = Array.isArray(params) ? params : [params];
    if (!rows.length) return "";
    const t = getChartTheme();
    const title = rows[0].axisValueLabel ?? rows[0].name ?? "";
    const body = rows.map((item) => {
      const value = Array.isArray(item.value) ? item.value.join(" – ") : item.value;
      const displayVal = value === null || value === undefined ? "—" : escHtml(value);
      return tooltipRow(item.seriesName, displayVal, { marker: item.marker || "", bold: true });
    }).join("");
    return tooltipShell(title, body, t);
  };

  const optionFor = (spec, chartId) => {
    const t = getChartTheme();
    const base = {
      color: t.palette,
      backgroundColor: "transparent",
      textStyle: {
        fontFamily: "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
        color: t.textColor,
      },
      title: {
        show: false,
        text: spec.title,
      },
      tooltip: {
        trigger: spec.type === "pie" ? "item" : "axis",
        confine: true,
        backgroundColor: t.tooltipBg,
        borderColor: t.tooltipBorder,
        textStyle: { color: t.titleColor },
        formatter: spec.type === "pie" ? undefined : axisTooltipFormatter,
      },
      legend: {
        bottom: 0,
        type: "plain",
        textStyle: { color: t.textColor },
      },
      aria: { enabled: true, decal: { show: true, decals: { color: t.dark ? "rgba(255, 255, 255, 0.14)" : "rgba(0, 0, 0, 0.14)" } } },
      animation: t.animate,
      animationDuration: 360,
      animationEasing: "cubicOut",
    };
    if (spec.type === "pie") {
      return {
        ...base,
        tooltip: {
          ...base.tooltip,
          formatter: "{b}: {c} ({d}%)",
        },
        series: [{
          type: "pie",
          radius: ["38%", "66%"],
          top: 28,
          bottom: 28,
          label: { formatter: "{b}: {c}", color: t.textColor },
          itemStyle: { borderRadius: 4, borderColor: t.pieBorder, borderWidth: 2 },
          data: (spec.data || []).map((item) => {
            const color = item.key && t.health[item.key]
              ? t.health[item.key]
              : semanticPieColor(item.name, t.dark);
            return {
              name: item.name,
              value: item.value,
              itemStyle: color ? { color } : undefined,
            };
          }),
        }],
      };
    }
    if (spec.type === "effort_combo") {
      const categories = spec.categories || [];
      const daily = spec.daily_hours || [];
      const breakdown = spec.daily_breakdown || [];
      const est = spec.estimated_cumulative || [];
      const act = spec.actual_cumulative || [];
      const amberLine = spec.amber_line || [];
      const redLine = spec.red_line || [];
      const rag = spec.rag || [];
      const hasEstimate = Boolean(spec.has_estimate);
      const amberPct = spec.amber_threshold_pct ?? 10;
      const redPct = spec.red_threshold_pct ?? 15;
      const ragColors = {
        green: t.health.green,
        amber: t.health.amber,
        red: t.health.red,
        not_evaluated: t.dark ? "#35B6FF" : "#0000C9",
      };
      const barColor = t.dark ? "rgba(99, 151, 255, 0.45)" : "rgba(0, 110, 178, 0.35)";
      const barBorder = t.dark ? "#6397FF" : "#006EB2";
      const estColor = t.dark ? "#AEB7D6" : "#525252";
      const showZoom = categories.length > 35;

      // Build RAG-colored actual line segments (one series per status for crisp crossing transitions).
      const segData = {
        green: new Array(categories.length).fill(null),
        amber: new Array(categories.length).fill(null),
        red: new Array(categories.length).fill(null),
      };
      for (let i = 0; i < categories.length; i += 1) {
        const state = rag[i] || "not_evaluated";
        if (state in segData) segData[state][i] = act[i];
        if (i > 0) {
          const prev = rag[i - 1] || "not_evaluated";
          if (prev !== state && prev in segData && state in segData) {
            // Bridge the transition vertex so the line never has a gap at color changes.
            segData[state][i - 1] = act[i - 1];
          }
        }
      }

      const series = [
        {
          name: "Daily effort (all users)",
          type: "bar",
          yAxisIndex: 1,
          barMaxWidth: 28,
          data: daily,
          itemStyle: {
            color: barColor,
            borderColor: barBorder,
            borderWidth: 1,
            borderRadius: [3, 3, 0, 0],
          },
          z: 1,
        },
      ];

      if (hasEstimate) {
        series.push({
          name: "Estimated effort",
          type: "line",
          yAxisIndex: 0,
          data: est,
          symbol: "none",
          smooth: false,
          lineStyle: { color: estColor, width: 2, type: [6, 4] },
          itemStyle: { color: estColor },
          z: 2,
        });
        series.push({
          name: `+${amberPct}% Amber threshold`,
          type: "line",
          yAxisIndex: 0,
          data: amberLine,
          symbol: "none",
          smooth: false,
          lineStyle: { color: t.health.amber, width: 1.75, type: [5, 3], opacity: 0.95 },
          itemStyle: { color: t.health.amber },
          z: 2,
        });
        series.push({
          name: `+${redPct}% Red threshold`,
          type: "line",
          yAxisIndex: 0,
          data: redLine,
          symbol: "none",
          smooth: false,
          lineStyle: { color: t.health.red, width: 2, type: [2, 2], opacity: 0.95 },
          itemStyle: { color: t.health.red },
          z: 3,
        });
        [
          ["green", `Actual (≤ +${amberPct}% Green)`],
          ["amber", `Actual (+${amberPct}–${redPct}% Amber)`],
          ["red", `Actual (> +${redPct}% Red)`],
        ].forEach(([state, label]) => {
          if (segData[state].some((v) => v !== null)) {
            series.push({
              name: label,
              type: "line",
              yAxisIndex: 0,
              data: segData[state],
              connectNulls: false,
              showSymbol: true,
              symbol: "circle",
              symbolSize: 5,
              lineStyle: { color: ragColors[state], width: 2.5 },
              itemStyle: { color: ragColors[state] },
              z: 4,
            });
          }
        });
      } else {
        series.push({
          name: "Cumulative actual effort",
          type: "line",
          yAxisIndex: 0,
          data: act,
          showSymbol: true,
          symbol: "circle",
          symbolSize: 5,
          lineStyle: { color: ragColors.not_evaluated, width: 2.5 },
          itemStyle: { color: ragColors.not_evaluated },
          z: 4,
        });
      }

      const rotateLabels = categories.length > 7 ? 30 : 0;
      const denseAxis = categories.length > 12;
      return {
        ...base,
        grid: {
          left: 60,
          right: 60,
          top: 20,
          bottom: showZoom ? 128 : (rotateLabels ? 96 : 74),
          containLabel: true,
        },
        legend: {
          bottom: showZoom ? 44 : 6,
          type: "scroll",
          textStyle: { color: t.textColor, fontSize: 11 },
        },
        dataZoom: showZoom
          ? [
              { type: "inside", xAxisIndex: 0, zoomOnMouseWheel: "shift", moveOnMouseWheel: false },
              {
                type: "slider",
                xAxisIndex: 0,
                bottom: 8,
                height: 22,
                borderColor: t.axisLineColor,
                textStyle: { color: t.textColor, fontSize: 10 },
                fillerColor: t.dark ? "rgba(99, 151, 255, 0.2)" : "rgba(0, 110, 178, 0.14)",
                handleStyle: {
                  color: t.dark ? "#6397FF" : "#006EB2",
                  borderColor: t.dark ? "#CFDFFF" : "#004C7A",
                },
              },
            ]
          : undefined,
        tooltip: {
          ...base.tooltip,
          trigger: "axis",
          padding: [10, 12],
          extraCssText: "box-shadow:0 6px 20px rgba(0,0,0,0.16);border-radius:8px;",
          formatter: (params) => {
            const rows = Array.isArray(params) ? params : [params];
            if (!rows.length) return "";
            const idx = rows[0].dataIndex;
            const dateLabel = categories[idx] || "";
            const dailyH = daily[idx] ?? 0;
            let body = tooltipRow("Daily total", `${dailyH} h`, {
              marker: `<span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${barBorder};margin-right:6px;vertical-align:middle;"></span>`,
              bold: true,
            });
            const users = breakdown[idx] || [];
            users.forEach((u) => {
              body += tooltipRow(u.user, `${u.hours} h`, { indent: true });
            });
            const actH = act[idx];
            const state = rag[idx] || "not_evaluated";
            const dot = `<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${ragColors[state]};margin-right:6px;vertical-align:middle;"></span>`;
            body += `<tr><td colspan="2" style="padding:3px 0;"><div style="border-top:1px solid ${t.tooltipBorder};"></div></td></tr>`;
            body += tooltipRow("Cumulative actual", `${actH} h`, { marker: dot, bold: true });
            if (hasEstimate && est[idx] !== null && est[idx] !== undefined) {
              const estH = est[idx];
              const diffPct = estH > 0 ? (((actH - estH) / estH) * 100).toFixed(1) : null;
              const statusText = state === "red" ? "Red" : state === "amber" ? "Amber" : "Green";
              body += tooltipRow("Estimated to date", `${estH} h`);
              if (diffPct !== null) {
                const pill = `<span style="display:inline-block;padding:1px 6px;border-radius:999px;font-size:10px;font-weight:600;color:#fff;background:${ragColors[state]};margin-left:6px;">${escHtml(statusText)}</span>`;
                body += tooltipRow("Variance", `${Number(diffPct) > 0 ? "+" : ""}${diffPct}%${pill}`, { bold: true });
              }
            } else {
              body += `<tr><td colspan="2" style="padding-top:3px;color:${t.textColor};font-style:italic;">No effort estimate set — not evaluated</td></tr>`;
            }
            return tooltipShell(dateLabel, body, t);
          },
        },
        xAxis: {
          type: "category",
          data: categories,
          name: spec.x_label,
          nameLocation: "middle",
          nameGap: rotateLabels ? 48 : 30,
          nameTextStyle: { color: t.textColor, fontSize: 11 },
          axisLine: { lineStyle: { color: t.axisLineColor } },
          axisLabel: {
            color: t.textColor,
            fontSize: 11,
            interval: denseAxis ? "auto" : 0,
            rotate: rotateLabels,
            hideOverlap: true,
            formatter: (val) => formatShortDate(val),
          },
        },
        yAxis: [
          {
            type: "value",
            name: spec.y_label || "Cumulative hours",
            nameLocation: "middle",
            nameGap: 46,
            nameTextStyle: { color: t.textColor, fontSize: 11 },
            splitLine: { lineStyle: { color: t.splitLineColor } },
            axisLabel: { color: t.textColor, fontSize: 11 },
          },
          {
            type: "value",
            name: spec.y_right_label || "Daily hours",
            nameLocation: "middle",
            nameGap: 40,
            nameTextStyle: { color: t.textColor, fontSize: 11 },
            splitLine: { show: false },
            axisLabel: { color: t.textColor, fontSize: 11 },
          },
        ],
        series,
      };
    }
    const stacked = spec.type === "stacked";
    const line = spec.type === "line";
    const categories = spec.categories || [];
    const rotateLabels = categories.length > 5 ? 30 : 0;
    const denseAxis = categories.length > 10;
    const isHealthLevel = chartId === "c-health";
    return {
      ...base,
      grid: {
        left: 60,
        right: 24,
        top: 20,
        bottom: rotateLabels ? 104 : 78,
        containLabel: true,
      },
      legend: {
        bottom: 4,
        type: "scroll",
        textStyle: { color: t.textColor, fontSize: 11 },
      },
      xAxis: {
        type: "category",
        data: categories,
        name: spec.x_label,
        nameLocation: "middle",
        nameGap: rotateLabels ? 50 : 32,
        nameTextStyle: { color: t.textColor, fontSize: 11 },
        axisLine: { lineStyle: { color: t.axisLineColor } },
        axisLabel: {
          color: t.textColor,
          fontSize: 11,
          interval: denseAxis ? "auto" : 0,
          rotate: rotateLabels,
          hideOverlap: true,
          formatter: (val) => formatAxisLabel(val, 18),
        },
      },
      yAxis: {
        type: "value",
        name: spec.y_label,
        nameLocation: "middle",
        nameGap: isHealthLevel ? 58 : 46,
        max: spec.y_max,
        nameTextStyle: { color: t.textColor, fontSize: 11 },
        axisLabel: {
          color: t.textColor,
          fontSize: 11,
          ...(isHealthLevel
            ? {
                formatter: (value) => ({ 1: "Red", 2: "Amber", 3: "Green" })[value] ?? value,
              }
            : {}),
        },
        ...(isHealthLevel ? { min: 1, max: 3, interval: 1, minInterval: 1 } : {}),
        splitLine: { lineStyle: { color: t.splitLineColor } },
      },
      series: (spec.series || []).map((series) => {
        const key = String(series.name || "").trim().toLowerCase();
        const color = semanticSeriesColor(series.name, t.dark);
        if (isHealthLevel && line) {
          const levelColor = (val) => (val === 3 ? t.health.green : val === 2 ? t.health.amber : val === 1 ? t.health.red : color);
          const coloredData = (series.data || []).map((val) => ({
            value: val,
            itemStyle: { color: levelColor(val) },
          }));
          return {
            name: series.name,
            type: "line",
            data: coloredData,
            connectNulls: false,
            smooth: false,
            symbol: "circle",
            symbolSize: 9,
            lineStyle: { color: t.axisLineColor, width: 2 },
            emphasis: { focus: "series" },
          };
        }
        return {
          name: series.name,
          type: line ? "line" : "bar",
          stack: stacked ? "total" : undefined,
          barMaxWidth: !line ? 44 : undefined,
          data: series.data,
          connectNulls: false,
          smooth: line ? 0.2 : false,
          symbol: line ? (key === "planned" || key.startsWith("planned ") ? "diamond" : "circle") : undefined,
          symbolSize: 7,
          itemStyle: !line
            ? { borderRadius: stacked ? 0 : [4, 4, 0, 0], ...(color ? { color } : {}) }
            : (color ? { color } : undefined),
          lineStyle: line
            ? {
                color,
                width: 2,
                type: key === "planned" || key.startsWith("planned ") ? "dashed" : "solid",
              }
            : undefined,
          emphasis: { focus: "series" },
        };
      }),
    };
  };

  const observers = new WeakMap();

  const render = (root) => {
    if (!window.echarts) {
      root.querySelectorAll("[data-chart]").forEach((node) => {
        node.classList.add("empty-state", "d-flex", "align-items-center", "justify-content-center", "text-secondary");
        node.textContent = "Chart unavailable — open the data table below.";
      });
      return;
    }
    root.querySelectorAll("[data-chart]").forEach((node) => {
      const source = document.getElementById(`${node.id}-data`);
      if (!source) return;
      let spec;
      try { spec = JSON.parse(source.textContent); } catch (_) { return; }
      if (isEmpty(spec)) {
        node.classList.add("empty-state", "d-flex", "align-items-center", "justify-content-center", "text-secondary");
        node.textContent = `${spec.title}: no data for the selected filters.`;
        return;
      }
      node.classList.remove("empty-state", "d-flex", "align-items-center", "justify-content-center", "text-secondary");
      const existing = window.echarts.getInstanceByDom(node);
      if (existing) existing.dispose();
      const chart = window.echarts.init(node, null, { renderer: "svg" });
      chart.setOption(optionFor(spec, node.id));
      if (!observers.has(node)) {
        const ro = new ResizeObserver(() => {
          const inst = window.echarts.getInstanceByDom(node);
          if (inst) inst.resize();
        });
        ro.observe(node);
        observers.set(node, ro);
      }
    });
  };

  const disposeAll = (root) => {
    if (!window.echarts || !root || !root.querySelectorAll) return;
    root.querySelectorAll("[data-chart]").forEach((node) => {
      const existing = window.echarts.getInstanceByDom(node);
      if (existing) existing.dispose();
    });
  };

  render(document);
  document.addEventListener("htmx:beforeSwap", (event) => disposeAll(event.detail && event.detail.target));
  document.addEventListener("htmx:afterSwap", (event) => render(event.target));
  window.addEventListener("dt:themechange", () => render(document));
})();
