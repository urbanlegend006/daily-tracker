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
    if (key === "other work") {
      return dark ? "#9698A7" : "#707382";
    }
    if (key === "other projects") {
      return dark ? "#8FA8C8" : "#4E6785";
    }
    return undefined;
  };

  const semanticPieColor = (name, dark) => {
    const key = String(name || "").trim().toLowerCase();
    if (key === "critical") {
      return dark ? "#FF5C72" : "#8F1D2C";
    }
    if (key === "high" || key === "red" || key === "failed") {
      return dark ? "#F07888" : "#C3384A";
    }
    if (key === "medium" || key === "amber" || key === "in progress" || key === "blocked") {
      return dark ? "#E7B45A" : "#A96508";
    }
    if (key === "low" || key === "green" || key === "closed" || key === "passed") {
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

  const unitForSpec = (spec) => {
    const label = `${spec.y_label || ""} ${spec.y_right_label || ""}`.toLowerCase();
    if (label.includes("%") || label.includes("rate")) return "%";
    if (label.includes("hour")) return " h";
    return "";
  };

  const tooltipRow = (label, value, { marker = "", indent = false, bold = false } = {}) => {
    const classes = ["dt-chart-tip-row"];
    if (indent) classes.push("dt-chart-tip-indent");
    if (bold) classes.push("dt-chart-tip-strong");
    return `<tr class="${classes.join(" ")}"><td class="dt-chart-tip-label">${marker}${escHtml(label)}:</td><td class="dt-chart-tip-value">${value}</td></tr>`;
  };

  const tooltipShell = (title, bodyHtml) => (
    `<div class="dt-chart-tip">`
    + (title ? `<div class="dt-chart-tip-title">${escHtml(title)}</div>` : "")
    + `<table class="dt-chart-tip-table">${bodyHtml}</table></div>`
  );

  const formatLongDate = (raw) => {
    const str = String(raw || "");
    const m = str.match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (!m) return str;
    const month = MONTH_NAMES[Number(m[2]) - 1];
    return month ? `${m[3]} ${month} ${m[1]}` : str;
  };
  const HEALTH_LEVEL_LABELS = { 1: "Red", 2: "Amber", 3: "Green" };

  const axisTooltipFormatter = (params, spec, chartId) => {
    const rows = Array.isArray(params) ? params : [params];
    if (!rows.length) return "";
    const title = formatLongDate(rows[0].axisValueLabel ?? rows[0].name ?? "");
    const unit = unitForSpec(spec || {});
    const isHealth = chartId === "c-health";
    const body = rows.map((item) => {
      const value = Array.isArray(item.value) ? item.value.join(" – ") : item.value;
      let displayVal = "—";
      if (value !== null && value !== undefined) {
        if (isHealth && value in HEALTH_LEVEL_LABELS) {
          displayVal = escHtml(HEALTH_LEVEL_LABELS[value]);
        } else {
          const numeric = typeof value === "number" || (typeof value === "string" && value.trim() !== "" && !Number.isNaN(Number(value)));
          displayVal = `${escHtml(value)}${numeric && unit ? unit : ""}`;
        }
      }
      return tooltipRow(item.seriesName, displayVal, { marker: item.marker || "", bold: true });
    }).join("");
    let footer = "";
    const idx = rows[0].dataIndex;
    if (spec && Array.isArray(spec.volume) && idx !== undefined && spec.volume[idx] !== undefined) {
      footer = `<tr><td colspan="2" class="dt-chart-tip-note">Based on ${escHtml(spec.volume[idx])} executed test(s)</td></tr>`;
    }
    return tooltipShell(title, body + footer);
  };

  const optionFor = (spec, chartId, chartWidth = 600) => {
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
        formatter: spec.type === "pie" ? undefined : (params) => axisTooltipFormatter(params, spec, chartId),
      },
      legend: {
        bottom: 0,
        type: "plain",
        textStyle: { color: t.textColor },
      },
      aria: { enabled: true, decal: { show: false } },
      animation: t.animate,
      animationDuration: 360,
      animationEasing: "cubicOut",
    };
    if (spec.type === "pie") {
      const narrowPie = chartWidth < 360;
      return {
        ...base,
        tooltip: {
          ...base.tooltip,
          formatter: "{b}: {c} ({d}%)",
        },
        series: [{
          type: "pie",
          radius: narrowPie ? ["42%", "66%"] : ["40%", "64%"],
          center: ["50%", "44%"],
          top: 12,
          bottom: 38,
          minAngle: 2,
          avoidLabelOverlap: true,
          label: {
            formatter: "{b}: {c}",
            color: t.textColor,
            fontSize: narrowPie ? 10 : 11,
            overflow: "truncate",
            width: narrowPie ? 84 : 120,
          },
          labelLine: { length: narrowPie ? 6 : 10, length2: narrowPie ? 6 : 8 },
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
      const availableWidth = Math.max(220, chartWidth - 132);
      const pxPerCategory = availableWidth / Math.max(categories.length, 1);
      const showZoom = categories.length > 35 || (chartWidth < 520 && categories.length > 20);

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

      const rotateLabels = categories.length > 7 || pxPerCategory < 42 ? 30 : 0;
      const denseAxis = pxPerCategory < 26 || categories.length > 12;
      const labelWidth = Math.max(7, Math.min(12, Math.floor(pxPerCategory / (rotateLabels ? 6 : 7))));
      const sidePadding = chartWidth < 420 ? 42 : 56;
      const compactLegend = chartWidth < 520;
      const legendLabel = (name) => {
        if (name === "Daily effort (all users)") return "Daily effort";
        if (name === `+${amberPct}% Amber threshold`) return `Amber +${amberPct}%`;
        if (name === `+${redPct}% Red threshold`) return `Red +${redPct}%`;
        if (name === `Actual (≤ +${amberPct}% Green)`) return "Actual (within budget)";
        if (name === `Actual (+${amberPct}–${redPct}% Amber)`) return "Actual — Amber";
        if (name === `Actual (> +${redPct}% Red)`) return "Actual — Red";
        return name;
      };
      return {
        ...base,
        grid: {
          left: sidePadding,
          right: sidePadding,
          top: 16,
          bottom: showZoom
            ? (compactLegend ? 172 : (rotateLabels ? 132 : 118))
            : (rotateLabels ? 96 : 72),
          containLabel: true,
        },
        legend: {
          bottom: showZoom ? (compactLegend ? 48 : 44) : 4,
          type: compactLegend ? "plain" : "scroll",
          left: "center",
          width: compactLegend ? "92%" : undefined,
          itemGap: compactLegend ? 8 : 10,
          itemWidth: compactLegend ? 14 : 20,
          textStyle: { color: t.textColor, fontSize: compactLegend ? 10 : 11 },
          formatter: legendLabel,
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
            const dateLabel = formatLongDate(categories[idx] || "");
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
            const dot = `<span class="dt-chart-tip-dot" style="background:${ragColors[state]};"></span>`;
            body += `<tr class="dt-chart-tip-separator"><td colspan="2"></td></tr>`;
            body += tooltipRow("Cumulative actual", `${actH} h`, { marker: dot, bold: true });
            if (hasEstimate && est[idx] !== null && est[idx] !== undefined) {
              const estH = est[idx];
              const diffPct = estH > 0 ? (((actH - estH) / estH) * 100).toFixed(1) : null;
              const statusText =
                state === "red"
                  ? `Over +${redPct}%`
                  : state === "amber"
                    ? `Over +${amberPct}%`
                    : "Within estimate";
              body += tooltipRow("Estimated to date", `${estH} h`);
              if (diffPct !== null) {
                const pill = `<span class="dt-chart-tip-pill tone-${state}">${escHtml(statusText)}</span>`;
                body += tooltipRow("Effort variance", `${Number(diffPct) > 0 ? "+" : ""}${diffPct}%${pill}`, { bold: true });
              }
            } else {
              body += `<tr><td colspan="2" class="dt-chart-tip-note">No effort estimate set — not evaluated</td></tr>`;
            }
            return tooltipShell(dateLabel, body);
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
            width: 76,
            overflow: "truncate",
            formatter: (val) => formatAxisLabel(formatShortDate(val), labelWidth),
          },
        },
        yAxis: [
          {
            type: "value",
            name: spec.y_label || "Cumulative hours",
            nameLocation: "middle",
            nameGap: chartWidth < 420 ? 38 : 46,
            nameTextStyle: { color: t.textColor, fontSize: 11 },
            splitLine: { lineStyle: { color: t.splitLineColor } },
            axisLabel: { color: t.textColor, fontSize: 11 },
          },
          {
            type: "value",
            name: spec.y_right_label || "Daily hours",
            nameLocation: "middle",
            nameGap: chartWidth < 420 ? 34 : 40,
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
    const availableWidth = Math.max(180, chartWidth - 96);
    const pxPerCategory = availableWidth / Math.max(categories.length, 1);
    const longestLabel = Math.max(
      1,
      ...categories.map((category) => formatShortDate(String(category ?? "")).length)
    );
    const approxLabelWidth = Math.min(120, longestLabel * 6.4 + 10);
    const needsRotation = (categories.length > 5 && pxPerCategory < approxLabelWidth)
      || (chartWidth < 360 && categories.length > 3);
    const rotateLabels = needsRotation ? (pxPerCategory < 44 ? 40 : 30) : 0;
    const denseAxis = pxPerCategory < 28 || categories.length > 12;
    const labelLimit = rotateLabels
      ? 18
      : Math.max(7, Math.min(18, Math.floor(pxPerCategory / 6.5)));
    const isHealthLevel = chartId === "c-health";
    return {
      ...base,
      grid: {
        left: chartWidth < 360 ? 52 : 60,
        right: 24,
        top: 20,
        bottom: rotateLabels ? (rotateLabels === 40 ? 112 : 100) : 78,
        containLabel: true,
      },
      legend: {
        bottom: 4,
        type: chartWidth < 520 ? "plain" : "scroll",
        left: "center",
        width: chartWidth < 520 ? "92%" : undefined,
        itemGap: chartWidth < 520 ? 8 : 10,
        itemWidth: chartWidth < 520 ? 14 : 25,
        textStyle: { color: t.textColor, fontSize: chartWidth < 520 ? 10 : 11 },
      },
      xAxis: {
        type: "category",
        data: categories,
        name: spec.x_label,
        nameLocation: "middle",
        nameGap: rotateLabels ? (rotateLabels === 40 ? 62 : 50) : 32,
        nameTextStyle: { color: t.textColor, fontSize: 11 },
        axisLine: { lineStyle: { color: t.axisLineColor } },
        axisLabel: {
          color: t.textColor,
          fontSize: 11,
          interval: denseAxis ? "auto" : 0,
          rotate: rotateLabels,
          hideOverlap: true,
          width: rotateLabels ? 120 : 90,
          overflow: "truncate",
          formatter: (val) => formatAxisLabel(val, labelLimit),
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
      series: (spec.series || []).map((series, seriesIndex) => {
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
        const isUtilization = chartId === "personal-utilization" || chartId === "chart-utilization-trend";
        const isPctSeries = String(spec.y_label || "").includes("%") || String(spec.y_label || "").toLowerCase().includes("rate");
        return {
          name: series.name,
          type: line ? "line" : "bar",
          stack: stacked ? "total" : undefined,
          barMaxWidth: !line ? 44 : undefined,
          data: series.data,
          connectNulls: false,
          smooth: line && !isPctSeries ? 0.2 : false,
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
          markLine: isUtilization && seriesIndex === 0
            ? {
                silent: true,
                symbol: "none",
                lineStyle: { type: "dashed", color: t.textColor, opacity: 0.55, width: 1.5 },
                label: { formatter: "100% target", color: t.textColor, fontSize: 10, position: "insideEndTop" },
                data: [{ yAxis: 100 }],
              }
            : undefined,
          emphasis: { focus: "series" },
        };
      }),
    };
  };

  const observers = new WeakMap();

  const loadSpec = (node) => {
    const source = document.getElementById(`${node.id}-data`);
    if (!source) return null;
    try { return JSON.parse(source.textContent); } catch (_) { return null; }
  };

  const widthFor = (node) => Math.max(240, Math.round(node.clientWidth || 600));

  const render = (root) => {
    if (!window.echarts) {
      root.querySelectorAll("[data-chart]").forEach((node) => {
        node.classList.add("empty-state", "d-flex", "align-items-center", "justify-content-center", "text-secondary");
        node.textContent = "Chart unavailable — open the data table below.";
      });
      return;
    }
    root.querySelectorAll("[data-chart]").forEach((node) => {
      if (node.closest("details:not([open])")) return;
      const spec = loadSpec(node);
      if (!spec) return;
      if (isEmpty(spec)) {
        node.classList.add("empty-state", "d-flex", "align-items-center", "justify-content-center", "text-secondary");
        node.textContent = "Chart has no data for the selected filters.";
        const detailsEl = node.closest("figure")?.querySelector("details");
        if (detailsEl) detailsEl.hidden = true;
        return;
      }
      const detailsEl = node.closest("figure")?.querySelector("details");
      if (detailsEl) detailsEl.hidden = false;
      node.classList.remove("empty-state", "d-flex", "align-items-center", "justify-content-center", "text-secondary");
      const existing = window.echarts.getInstanceByDom(node);
      if (existing) existing.dispose();
      const chart = window.echarts.init(node, null, { renderer: "svg" });
      chart.setOption(optionFor(spec, node.id, widthFor(node)));
      if (!observers.has(node)) {
        let lastWidth = widthFor(node);
        let frame = 0;
        const ro = new ResizeObserver(() => {
          window.cancelAnimationFrame(frame);
          frame = window.requestAnimationFrame(() => {
            const inst = window.echarts.getInstanceByDom(node);
            if (!inst) return;
            const nextWidth = widthFor(node);
            inst.resize();
            if (Math.abs(nextWidth - lastWidth) > 8) {
              lastWidth = nextWidth;
              const fresh = loadSpec(node);
              if (fresh) inst.setOption(optionFor(fresh, node.id, nextWidth), true);
            }
          });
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
  document.addEventListener("toggle", (event) => {
    const target = event.target;
    if (target instanceof HTMLDetailsElement && target.open) render(target);
  }, true);
  window.addEventListener("dt:themechange", () => render(document));
})();
