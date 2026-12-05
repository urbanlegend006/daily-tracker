(() => {
  "use strict";
  // UI_Improvment_Prompt.md 6-colour categorical palette plus theme-aware semantic colours.
  const lightPalette = ["#6558D9", "#2F6FC2", "#168C84", "#187D5A", "#B8730A", "#C44E66"];
  const darkPalette  = ["#A99DF8", "#72A8F5", "#58C5BC", "#58C99A", "#E7B45A", "#F28A9A"];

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
      titleColor: dark ? "#F3F3F7" : "#20212A",
      textColor: dark ? "#C4C5CF" : "#4F5260",
      axisLineColor: dark ? "#444653" : "#CDD0DA",
      splitLineColor: dark ? "#30313D" : "#E4E5EB",
      tooltipBg: dark ? "#252631" : "#FFFFFF",
      tooltipBorder: dark ? "#30313D" : "#E4E5EB",
      pieBorder: dark ? "#191A22" : "#FFFFFF",
      animate: !reducedMotion,
    };
  };

  const isEmpty = (spec) => {
    if (spec.type === "pie") return !(spec.data || []).some((item) => item.value > 0);
    return !(spec.categories || []).length
      || !(spec.series || []).some((series) => (series.data || []).some((value) => value !== null && value !== undefined));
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
      grid: { left: 56, right: 16, top: 48, bottom: 64 },
      xAxis: {
        type: "category",
        data: spec.categories,
        name: spec.x_label,
        nameLocation: "middle",
        nameGap: 28,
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
      series: (spec.series || []).map((series) => ({
        name: series.name,
        type: line ? "line" : "bar",
        stack: stacked ? "total" : undefined,
        data: series.data,
        connectNulls: true,
        smooth: line ? 0.2 : false,
        symbolSize: 7,
        itemStyle: !line ? { borderRadius: stacked ? 0 : [4, 4, 0, 0] } : undefined,
        emphasis: { focus: "series" },
      })),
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
