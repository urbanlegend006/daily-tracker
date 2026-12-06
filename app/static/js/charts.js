(() => {
  "use strict";
  // Pfizer-derived 6-colour categorical palette plus theme-aware semantic colours.
  const lightPalette = ["#0000C9", "#2E29FF", "#3578FF", "#0095FF", "#68D1FF", "#006EB2"];
  const darkPalette  = ["#6397FF", "#35B6FF", "#9CC0FF", "#68D1FF", "#3578FF", "#E8F2FF"];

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
      axisLineColor: dark ? "#000067" : "#C9C9C9",
      splitLineColor: dark ? "#000067" : "#E0E0E0",
      tooltipBg: dark ? "#00003A" : "#FFFFFF",
      tooltipBorder: dark ? "#000067" : "#E0E0E0",
      pieBorder: dark ? "#000024" : "#FFFFFF",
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
    if (key === "passed" || key === "pass rate" || key === "defects closed") {
      return dark ? "#58C99A" : "#187D5A";
    }
    if (key === "failed" || key === "failure rate" || key === "defects raised") {
      return dark ? "#F07888" : "#C3384A";
    }
    if (key === "blocked") return dark ? "#E7B45A" : "#A96508";
    if (key === "skipped") return dark ? "#9698A7" : "#707382";
    return undefined;
  };

  const optionFor = (spec) => {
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
      },
      legend: {
        bottom: 0,
        type: "scroll",
        textStyle: { color: t.textColor },
        pageTextStyle: { color: t.textColor },
      },
      aria: { enabled: true, decal: { show: true } },
      animation: t.animate,
      animationDuration: 360,
      animationEasing: "cubicOut",
    };
    if (spec.type === "pie") {
      return {
        ...base,
        series: [{
          type: "pie",
          radius: ["38%", "66%"],
          top: 28,
          bottom: 28,
          label: { formatter: "{b}: {c}", color: t.textColor },
          itemStyle: { borderRadius: 4, borderColor: t.pieBorder, borderWidth: 2 },
          data: (spec.data || []).map((item) => ({
            name: item.name,
            value: item.value,
            itemStyle: item.key && t.health[item.key] ? { color: t.health[item.key] } : undefined,
          })),
        }],
      };
    }
    const stacked = spec.type === "stacked";
    const line = spec.type === "line";
    return {
      ...base,
      grid: { left: 56, right: 16, top: 48, bottom: 84 },
      xAxis: {
        type: "category",
        data: spec.categories,
        name: spec.x_label,
        nameLocation: "middle",
        nameGap: 32,
        nameTextStyle: { color: t.textColor },
        axisLine: { lineStyle: { color: t.axisLineColor } },
        axisLabel: { color: t.textColor },
      },
      yAxis: {
        type: "value",
        name: spec.y_label,
        nameLocation: "middle",
        nameGap: 40,
        max: spec.y_max,
        nameTextStyle: { color: t.textColor },
        axisLabel: { color: t.textColor },
        splitLine: { lineStyle: { color: t.splitLineColor } },
      },
      series: (spec.series || []).map((series) => {
        const color = semanticSeriesColor(series.name, t.dark);
        return {
          name: series.name,
          type: line ? "line" : "bar",
          stack: stacked ? "total" : undefined,
          barMaxWidth: !line ? 44 : undefined,
          data: series.data,
          connectNulls: true,
          smooth: line ? 0.2 : false,
          symbol: line ? "circle" : undefined,
          symbolSize: 7,
          itemStyle: !line
            ? { borderRadius: stacked ? 0 : [4, 4, 0, 0], ...(color ? { color } : {}) }
            : (color ? { color } : undefined),
          lineStyle: line && color ? { color } : undefined,
          emphasis: { focus: "series" },
        };
      }),
    };
  };

  const observers = new WeakMap();

  const render = (root) => {
    if (!window.echarts) return;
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
      chart.setOption(optionFor(spec));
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
