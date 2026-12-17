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
    green: "#187D5A",
    amber: "#A96508",
    red: "#C3384A",
    not_assessed: "#707382",
    on_hold: "#A96508",
    completed: "#2563B8",
  };
  const healthDark = {
    green: "#58C99A",
    amber: "#E7B45A",
    red: "#F07888",
    not_assessed: "#9698A7",
    on_hold: "#E7B45A",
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
    if (key === "blocked" || key === "mixed") return dark ? "#E7B45A" : "#A96508";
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

  const axisTooltipFormatter = (params) => {
    const rows = Array.isArray(params) ? params : [params];
    if (!rows.length) return "";
    const title = rows[0].axisValueLabel ?? rows[0].name ?? "";
    const lines = rows.map((item) => {
      const value = Array.isArray(item.value) ? item.value.join(" – ") : item.value;
      return `${item.marker || ""}${item.seriesName}: ${value}`;
    });
    return [title, ...lines].filter(Boolean).join("<br/>");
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
        text: spec.title,
        left: 0,
        textStyle: { fontSize: 14, fontWeight: 600, color: t.titleColor },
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
    const stacked = spec.type === "stacked";
    const line = spec.type === "line";
    const categories = spec.categories || [];
    const rotateLabels = categories.length > 5 ? 30 : 0;
    const isHealthLevel = chartId === "c-health";
    return {
      ...base,
      grid: {
        left: 56,
        right: 24,
        top: 48,
        bottom: rotateLabels ? 118 : 96,
        containLabel: true,
      },
      xAxis: {
        type: "category",
        data: categories,
        name: spec.x_label,
        nameLocation: "middle",
        nameGap: 32,
        nameTextStyle: { color: t.textColor },
        axisLine: { lineStyle: { color: t.axisLineColor } },
        axisLabel: {
          color: t.textColor,
          interval: 0,
          rotate: rotateLabels,
          hideOverlap: false,
          width: 90,
          overflow: "truncate",
        },
      },
      yAxis: {
        type: "value",
        name: spec.y_label,
        nameLocation: "middle",
        nameGap: 40,
        max: spec.y_max,
        nameTextStyle: { color: t.textColor },
        axisLabel: {
          color: t.textColor,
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
