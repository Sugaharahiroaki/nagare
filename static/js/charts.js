/* NAGARE グラフ共通設定（Chart.js） */
window.nagareCharts = (function () {
  "use strict";
  var MAIN = "#234B42", SUB = "#8FB3A7", GRID = "#E2E8E4", TEXT = "#25332E", MUTED = "#64748B";
  var PALETTE = ["#234B42", "#5E9485", "#D9A441", "#9AA9A2", "#B8D0C7"];

  if (window.Chart) {
    Chart.defaults.font.family = '"Noto Sans JP", "Hiragino Kaku Gothic ProN", "Yu Gothic UI", "Meiryo", sans-serif';
    Chart.defaults.font.size = 14;
    Chart.defaults.color = MUTED;
    Chart.defaults.animation.duration = 400;
  }

  function yenShort(value) {
    if (Math.abs(value) >= 10000) { return (value / 10000).toLocaleString("ja-JP", { maximumFractionDigits: 1 }) + "万円"; }
    return value.toLocaleString("ja-JP") + "円";
  }

  function scales(options) {
    return {
      x: { grid: { display: false }, ticks: { color: TEXT } },
      y: {
        beginAtZero: true, grid: { color: GRID }, border: { display: false },
        ticks: { precision: 0, callback: function (v) { return options.yen ? yenShort(v) : v + (options.unit || ""); } }
      }
    };
  }

  function tooltip(options) {
    return {
      callbacks: {
        label: function (ctx) {
          var v = ctx.parsed.y != null ? ctx.parsed.y : ctx.parsed;
          var text = options.yen ? v.toLocaleString("ja-JP") + "円" : v + (options.unit || "");
          return (ctx.dataset.label ? ctx.dataset.label + "：" : "") + text;
        }
      }
    };
  }

  function make(type, id, labels, datasets, options) {
    var canvas = document.getElementById(id);
    if (!canvas || !window.Chart) { return null; }
    options = options || {};
    datasets = datasets.map(function (set, index) {
      var color = index === 0 ? MAIN : SUB;
      return Object.assign({
        backgroundColor: type === "line" ? color : color, borderColor: color, borderWidth: type === "line" ? 3 : 0,
        borderRadius: type === "bar" ? 6 : 0, maxBarThickness: 46, pointRadius: 4, pointBackgroundColor: color, tension: 0.25
      }, set);
    });
    return new Chart(canvas, {
      type: type,
      data: { labels: labels, datasets: datasets },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: datasets.length > 1, position: "bottom", labels: { color: TEXT, boxWidth: 14, padding: 16 } }, tooltip: tooltip(options) },
        scales: scales(options)
      }
    });
  }

  return {
    bar: function (id, labels, datasets, options) { return make("bar", id, labels, datasets, options); },
    line: function (id, labels, datasets, options) { return make("line", id, labels, datasets, options); },
    doughnut: function (id, labels, values) {
      var canvas = document.getElementById(id);
      if (!canvas || !window.Chart) { return null; }
      return new Chart(canvas, {
        type: "doughnut",
        data: { labels: labels, datasets: [{ data: values, backgroundColor: PALETTE, borderColor: "#fff", borderWidth: 3 }] },
        options: {
          responsive: true, maintainAspectRatio: false, cutout: "58%",
          plugins: {
            legend: { position: "bottom", labels: { color: TEXT, boxWidth: 14, padding: 14 } },
            tooltip: { callbacks: { label: function (ctx) {
              var total = ctx.dataset.data.reduce(function (a, b) { return a + b; }, 0);
              var share = total ? Math.round(ctx.parsed / total * 1000) / 10 : 0;
              return ctx.label + "：" + ctx.parsed.toLocaleString("ja-JP") + "円（" + share + "%）";
            } } }
          }
        }
      });
    }
  };
})();
