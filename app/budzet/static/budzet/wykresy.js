/* Wykresy (zakładka Przegląd → Wykresy). Chart.js 4 z pliku lokalnego (chart.min.js), dane z
   <script type="application/json" id="wykresy-dane"> osadzonego przez wykresy.py.
   Kolory pochodzą ze zmiennych CSS .wykresy (--w1…--w8, --w-ink…), więc tryb ciemny działa bez zmian tutaj.
   Rysowanie jest wywoływane z szablonu po każdej podmianie treści przez HTMX (rysujWykresy). */
(function () {
  "use strict";

  var wykresy = [];
  var PLN = new Intl.NumberFormat("pl-PL", { style: "currency", currency: "PLN", maximumFractionDigits: 0 });

  function zl(v) { return v === null || v === undefined ? "—" : PLN.format(v); }

  function osLiczb(v) {
    var a = Math.abs(v);
    if (a >= 1000000) { return (v / 1000000).toLocaleString("pl-PL") + " mln"; }
    if (a >= 1000) { return (v / 1000).toLocaleString("pl-PL") + " tys."; }
    return v.toLocaleString("pl-PL");
  }

  function kolory(korzen) {
    var s = getComputedStyle(korzen);
    function z(n) { return s.getPropertyValue(n).trim(); }
    return {
      s: [z("--w1"), z("--w2"), z("--w3"), z("--w4"), z("--w5"), z("--w6"), z("--w7"), z("--w8")],
      ink: z("--w-ink"), ink2: z("--w-ink2"), siatka: z("--w-siatka"), powierzchnia: z("--w-powierzchnia"),
      wyciszony: z("--w-wyciszony")
    };
  }

  /* kreskowanie 45° w kolorze serii — wartości planowane (nie kolor jako jedyny nośnik znaczenia) */
  function wzor(kolor, tlo) {
    var c = document.createElement("canvas");
    c.width = 8; c.height = 8;
    var x = c.getContext("2d");
    x.fillStyle = tlo; x.fillRect(0, 0, 8, 8);
    x.strokeStyle = kolor; x.lineWidth = 2;
    x.beginPath();
    x.moveTo(-2, 10); x.lineTo(10, -2);
    x.moveTo(-4, 6); x.lineTo(2, 0);
    x.moveTo(6, 12); x.lineTo(12, 6);
    x.stroke();
    return x.createPattern(c, "repeat");
  }

  /* wartość na końcu słupka poziomego — jedna seria, kilka słupków, więc etykiety nie tłoczą */
  function etykietyKoncowe(k) {
    return {
      id: "etykietyKoncowe",
      afterDatasetsDraw: function (chart) {
        var ctx = chart.ctx, meta = chart.getDatasetMeta(0), dane = chart.data.datasets[0].data;
        ctx.save();
        ctx.font = "600 12px " + Chart.defaults.font.family;
        ctx.fillStyle = k.ink; ctx.textBaseline = "middle"; ctx.textAlign = "left";
        meta.data.forEach(function (el, i) { ctx.fillText(zl(dane[i]), el.x + 6, el.y); });
        ctx.restore();
      }
    };
  }

  function bazowe(k, legenda) {
    return {
      responsive: true, maintainAspectRatio: false, animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: {
          display: legenda, position: "top", align: "start",
          labels: { color: k.ink2, boxWidth: 12, boxHeight: 12, usePointStyle: false, padding: 14, font: { size: 12 } }
        },
        tooltip: {
          backgroundColor: k.powierzchnia, titleColor: k.ink, bodyColor: k.ink, borderColor: k.siatka, borderWidth: 1,
          padding: 10, boxPadding: 4,
          callbacks: {
            label: function (c) {
              var v = c.chart.options.indexAxis === "y" ? c.parsed.x : c.parsed.y;
              return " " + c.dataset.label + ": " + zl(v);
            }
          }
        }
      }
    };
  }

  function skale(k, poziomo, stos) {
    var wartosci = { grid: { color: k.siatka, drawTicks: false }, border: { display: false },
                     ticks: { color: k.ink2, callback: osLiczb, padding: 6, maxTicksLimit: 6 } };
    var kategorie = { grid: { display: false }, border: { color: k.siatka }, ticks: { color: k.ink2, autoSkip: false, maxRotation: 0 } };
    if (poziomo) {
      return { x: Object.assign({ stacked: stos }, wartosci), y: Object.assign({ stacked: stos }, kategorie) };
    }
    return { x: Object.assign({ stacked: stos }, kategorie), y: Object.assign({ stacked: stos }, wartosci) };
  }

  function nowy(id, konfiguracja) {
    var el = document.getElementById(id);
    if (!el) { return; }
    wykresy.push(new Chart(el.getContext("2d"), konfiguracja));
  }

  function bezZer(item, dane) {
    var v = dane.datasets[item.datasetIndex].data;
    return v.some(function (x) { return x; });
  }

  function trend(d, k) {
    if (!d.ma_dane) { return; }
    var o = bazowe(k, true);
    o.plugins.legend.labels.filter = bezZer;
    o.plugins.tooltip.filter = function (it) { return it.parsed.y !== 0 && it.parsed.y !== null; };
    o.scales = skale(k, false, true);
    var ring = { borderColor: k.powierzchnia, borderWidth: 2, borderRadius: 3, borderSkipped: false, maxBarThickness: 20 };
    nowy("w-trend", {
      type: "bar",
      data: {
        labels: d.etykiety,
        datasets: [
          Object.assign({ label: "Przychody", data: d.przychody, backgroundColor: k.s[0], stack: "p" }, ring),
          Object.assign({ label: "Przychody – plan", data: d.przychody_plan, backgroundColor: wzor(k.s[0], k.powierzchnia), stack: "p" }, ring),
          Object.assign({ label: "Wydatki", data: d.wydatki, backgroundColor: k.s[1], stack: "w" }, ring),
          Object.assign({ label: "Wydarzenia", data: d.wydarzenia, backgroundColor: k.s[2], stack: "w" }, ring),
          Object.assign({ label: "Wydatki – plan", data: d.wydatki_plan, backgroundColor: wzor(k.s[1], k.powierzchnia), stack: "w" }, ring),
          { type: "line", label: "Wynik", data: d.wynik, borderColor: k.ink, backgroundColor: k.ink, borderWidth: 2,
            pointRadius: 4, pointBackgroundColor: k.ink, pointBorderColor: k.powierzchnia, pointBorderWidth: 2, tension: 0, order: -1 }
        ]
      },
      options: o
    });
  }

  function poziomy(id, d, k, nazwaSerii, kolor) {
    if (!d.etykiety || !d.etykiety.length) { return; }
    var o = bazowe(k, false);
    o.indexAxis = "y";
    o.scales = skale(k, true, false);
    o.layout = { padding: { right: 74 } };
    nowy(id, {
      type: "bar",
      data: { labels: d.etykiety, datasets: [{ label: nazwaSerii, data: d.wartosci, backgroundColor: kolor,
              borderRadius: { topRight: 4, bottomRight: 4 }, borderSkipped: false, maxBarThickness: 18 }] },
      options: o,
      plugins: [etykietyKoncowe(k)]
    });
  }

  function budzet(d, k) {
    if (!d.etykiety || !d.etykiety.length) { return; }
    var o = bazowe(k, true);
    o.indexAxis = "y";
    o.scales = skale(k, true, false);
    var serie = [
      { label: "Wydane", data: d.wydane, backgroundColor: k.s[0] },
      { label: "Limit", data: d.limit, backgroundColor: k.wyciszony }
    ];
    if (d.rok_wczesniej) { serie.push({ label: "Wydane rok wcześniej", data: d.rok_wczesniej, backgroundColor: k.s[1] }); }
    serie.forEach(function (s) { s.borderRadius = { topRight: 4, bottomRight: 4 }; s.borderSkipped = false; s.maxBarThickness = 14; });
    nowy("w-budzet", { type: "bar", data: { labels: d.etykiety, datasets: serie }, options: o });
  }

  function porownanie(d, k) {
    if (!d.etykiety || !d.biezacy) { return; }
    var o = bazowe(k, true);
    o.scales = skale(k, false, false);
    var serie = [{ label: d.nazwa, data: d.biezacy, backgroundColor: k.s[0] }];
    if (d.rok) { serie.push({ label: d.nazwa_rok, data: d.rok, backgroundColor: k.s[1] }); }
    if (d.poprzedni) { serie.push({ label: d.nazwa_poprzedni, data: d.poprzedni, backgroundColor: k.s[2] }); }
    serie.forEach(function (s) {
      s.borderRadius = 4; s.borderSkipped = false; s.maxBarThickness = 36;
      s.borderColor = k.powierzchnia; s.borderWidth = 2;
    });
    nowy("w-porownanie", { type: "bar", data: { labels: d.etykiety, datasets: serie }, options: o });
  }

  function salda(d, k) {
    if (!d.serie || !d.serie.length) { return; }
    var o = bazowe(k, d.serie.length > 1);
    o.scales = skale(k, false, false);
    nowy("w-salda", {
      type: "line",
      data: {
        labels: d.etykiety,
        datasets: d.serie.map(function (s, i) {
          var kolor = k.s[i % k.s.length];
          return { label: s.nazwa, data: s.wartosci, borderColor: kolor, backgroundColor: kolor, borderWidth: 2, tension: 0,
                   pointRadius: 3, pointBackgroundColor: kolor, pointBorderColor: k.powierzchnia, pointBorderWidth: 2, spanGaps: false };
        })
      },
      options: o
    });
  }

  function rysuj() {
    wykresy.forEach(function (w) { w.destroy(); });
    wykresy = [];
    var zrodlo = document.getElementById("wykresy-dane"), korzen = document.getElementById("wykresy");
    if (!zrodlo || !korzen || typeof Chart === "undefined") { return; }
    var d = JSON.parse(zrodlo.textContent), k = kolory(korzen);
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    Chart.defaults.color = k.ink2;
    trend(d.trend, k);
    poziomy("w-struktura", { etykiety: d.struktura.etykiety, wartosci: d.struktura.wartosci }, k, "Wydatki", k.s[0]);
    budzet(d.budzet, k);
    porownanie(d.porownanie, k);
    salda(d.salda, k);
    poziomy("w-wydarzenia", d.wydarzenia, k, "Koszt", k.s[2]);
  }

  window.rysujWykresy = rysuj;

  /* powrót strzałką „wstecz” przywraca DOM bez wykonania skryptów; zmiana motywu systemu zmienia kolory */
  document.addEventListener("htmx:historyRestore", function () { rysuj(); });
  if (window.matchMedia) {
    var mq = window.matchMedia("(prefers-color-scheme: dark)");
    if (mq.addEventListener) { mq.addEventListener("change", rysuj); }
  }
})();
