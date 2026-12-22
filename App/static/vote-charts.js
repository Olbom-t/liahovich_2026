(() => {
  const data = document.getElementById("vote-chart-data");
  if (!data || !window.Plotly) return;
  const {sizes, means, positions: names} = JSON.parse(data.textContent);
  const groups = sizes.map((_, i) => i + 1);
  const positions = means[0].map((_, i) => i + 1);
  const height = Math.max(255, 17 * positions.length + 72);
  const axis = {
    title: {text: "Группа"}, range: [0.5, sizes.length + 0.5],
    tickmode: "linear", tick0: 1, dtick: Math.max(1, Math.ceil(sizes.length / 14)),
    fixedrange: true
  };
  const shared = {
    height, font: {family: "system-ui, sans-serif", color: "#284a70", size: 12},
    margin: {t: 18, l: 60, b: 55, r: 12}, xaxis: axis,
    plot_bgcolor: "#f6faff", separators: ", "
  };
  const options = {responsive: true, displayModeBar: false, displaylogo: false};
  performance.mark("vote-start");
  const bars = Plotly.newPlot("vote-sizes", [{
    type: "bar", x: groups, y: sizes, marker: {color: "#1761ba"},
    width: 0.68, text: groups.length <= 12 ? sizes.map(String) : undefined,
    textposition: "outside", textfont: {size: 11, color: "#174679"}, cliponaxis: false, name: "Число УИК", showlegend: true,
    hovertemplate: "Группа %{x}<br>УИК %{y}<extra></extra>"
  }], {...shared, legend: {orientation: "h", y: 1.14},
      yaxis: {title: {text: "УИК"}, range: [0, Math.max(...sizes) * 1.14], fixedrange: true, gridcolor: "#dae6f4"}},
      options);
  const heat = Plotly.newPlot("vote-means", [{
    type: "heatmap", x: groups, y: positions,
    z: positions.map(j => means.map(row => row[j - 1])),
    colorscale: [[0,"#eef6ff"], [0.25,"#8ac9f5"], [0.6,"#2372c7"], [1,"#103574"]],
    zmin: 0, zmax: 1, xgap: sizes.length < 50 ? 2 : 0, ygap: 2,
    colorbar: {thickness: 12, tickformat: ".0%", dtick: 0.25},
    customdata:names.map(n=>groups.map(()=>n)),hovertemplate: "Группа %{x} · %{customdata}<br>Средняя доля %{z:.2%}<extra></extra>"
  }], {...shared, yaxis: {tickmode: "array", tickvals: positions, ticktext: names.map(n=>n.length>22?n.slice(0,21)+"…":n), automargin:true,
      range: [positions.length + 0.5, 0.5], fixedrange: true}}, options);
  document.getElementById("vote-sizes").on("plotly_click", ev=>location.assign("?group="+ev.points[0].x+"#groups"));
  Promise.all([bars, heat]).then(() => {
    performance.mark("vote-charts");
    requestAnimationFrame(() => requestAnimationFrame(() => {
      performance.mark("vote-frame");
      data.dataset.timing = JSON.stringify([
        performance.timeOrigin, performance.getEntriesByType("navigation")[0].responseEnd,
        ...["vote-start", "vote-charts", "vote-frame"].map(n => performance.getEntriesByName(n)[0].startTime)
      ]);
    }));
  });
})();
