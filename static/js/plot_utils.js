function drawPlaceholderPlot(divId, title, xTitle = "x", yTitle = "y") {
  const div = byId(divId);
  if (!div || !window.Plotly) return;
  Plotly.react(divId, [], {
    ...layoutBase(xTitle, yTitle),
    annotations: [{
      text: title,
      xref: "paper",
      yref: "paper",
      x: 0.5,
      y: 0.5,
      showarrow: false,
      font: {size: 18, color: "#667085"}
    }]
  }, {responsive: true});
  markPlotReady(divId);
}

const plotColorway = [
  "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd",
  "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf"
];

function detectorColor(index) {
  return plotColorway[index % plotColorway.length];
}


function plotHeatmap(divId, x, y, z, title, colorbarTitle) {
  const base = layoutBase("x [cm]", "y [cm]", {margin: {r: 104}});
  Plotly.react(divId, [{
    x, y, z,
    type: "heatmap",
    colorscale: "Jet",
    colorbar: {
      title: {text: colorbarTitle || ""},
      tickfont: {size: 14}
    }
  }], {
    ...base,
    title: {text: title, font: {size: 14}},
    yaxis: mergePlotAxis(base.yaxis, {scaleanchor: "x", scaleratio: 1})
  }, {responsive: true});
  markPlotReady(divId);
}
