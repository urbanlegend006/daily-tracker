(() => {
  "use strict";
  // Colour-blind-safe palette (Okabe-Ito); series are also distinguished by legend labels.
  const palette = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#000000"];
  const healthColours = {
    green: "#1b7f3b", amber: "#b26b00", red: "#b3261e", not_assessed: "#6b7280", on_hold: "#8a6d00", completed: "#2f6fb0",
  };

  const isEmpty = (spec) => {
    if (spec.type === "pie") return !(spec.data || []).some((item) => item.value > 0);
    return !(spec.categories || []).length
      || !(spec.series || []).some((series) => (series.data || []).some((value) => value !== null && value !== 0));
  };

  const optionFor = (spec) => {
    const base = {
      color: palette,
      title: { text: spec.title, left: 0, textStyle: { fontSize: 14, fontWeight: 600 } },
      tooltip: { trigger: spec.type === "pie" ? "item" : "axis", confine: true },
      legend: { bottom: 0, type: "scroll" },
      aria: { enabled: true, decal: { show: true } },
      animation: false,
    };
    if (spec.type === "pie") {
      return {
        ...base,
        series: [{
          type: "pie", radius: ["35%", "65%"], top: 24, bottom: 24,
          label: { formatter: "{b}: {c}" },
          data: (spec.data || []).map((item) => ({
            name: item.name, value: item.value,
            itemStyle: item.key && healthColours[item.key] ? { color: healthColours[item.key] } : undefined,
          })),
        }],
      };
    }
    const stacked = spec.type === "stacked";
    const line = spec.type === "line";
    return {
      ...base,
      grid: { left: 56, right: 16, top: 48, bottom: 64 },
      xAxis: { type: "category", data: spec.categories, name: spec.x_label, nameLocation: "middle", nameGap: 28 },
      yAxis: { type: "value", name: spec.y_label, nameLocation: "middle", nameGap: 40, max: spec.y_max },
      series: (spec.series || []).map((series) => ({
        name: series.name,
        type: line ? "line" : "bar",
        stack: stacked ? "total" : undefined,
        data: series.data,
        connectNulls: true,
        symbolSize: 7,
        emphasis: { focus: "series" },
      })),
    };
  };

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
      const existing = window.echarts.getInstanceByDom(node);
      if (existing) existing.dispose();
      const chart = window.echarts.init(node, null, { renderer: "svg" });
      chart.setOption(optionFor(spec));
      new ResizeObserver(() => chart.resize()).observe(node);
    });
  };

  render(document);
  document.addEventListener("htmx:afterSwap", (event) => render(event.target));
})();
