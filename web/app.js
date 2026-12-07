/* global TokenTuner */
(() => {
  const TT = globalThis.TokenTuner;
  const $ = (id) => document.getElementById(id);
  const SVGNS = "http://www.w3.org/2000/svg";

  // ---------- agent types: fixed categorical order, color follows the type ----------
  const TYPE_META = {
    follower: { slot: 1, label: "Follower", help: "Cooperative. In the presale, spreads buying so the AMM opens on the curve; afterwards, trades to pull the price toward the target." },
    exiter: { slot: 2, label: "Exiter", help: "Rational defector. Buys cheap early in the presale, then sells its bag starting a few candles before the peak." },
    frontrunner: { slot: 3, label: "Front-runner", help: "When the target is about to step up (stepped candles), buys just inside the band and sells the next tick into followers' buying." },
    griefer: { slot: 4, label: "Griefer", help: "Spends its budget pushing the price past the upper band the moment that's affordable, to lock and burn the pool." },
    noise: { slot: 5, label: "Noise", help: "Random small buys and sells after the AMM opens. Often still holding tokens at day end." },
    dust: { slot: 6, label: "Dust bot", help: "Makes tiny trades whenever the price sits near the target, to game per-trade scoring." },
    sniper: { slot: 7, label: "Sniper", help: "Spends its whole budget in the first presale ticks, when tokens are cheapest, then dumps once the AMM opens (or at the peak, if presale tokens vest)." },
  };
  const typeColor = (t) => `var(--s${TYPE_META[t].slot})`;

  // ---------- settings schema ----------
  const frac = (v) => {
    const known = { 0: "0", 0.5: "1/2", [1 / 3]: "1/3", 0.25: "1/4", 0.2: "1/5", [1 / 7]: "1/7", 2: "2", 3: "3", 5: "5", 7: "7", 1: "1" };
    const s = known[Math.abs(v)];
    return s ? (v < 0 ? "−" : v > 0 && v < 1 ? "+" : "") + s : String(v);
  };
  const RHO = [1 / 7, 1 / 5, 1 / 3, 1 / 2, 1, 2, 3, 5, 7];
  const ALPHA = [-1 / 2, -1 / 3, -1 / 4, -1 / 5, -1 / 7, 0, 1 / 7, 1 / 5, 1 / 4, 1 / 3, 1 / 2];
  const GROUPS = [
    { title: "Curve knobs (winner sets these)", open: true, fields: [
      ["L", "Candles per day (L)", "select", [[96, "96 · 15 min"], [144, "144 · 10 min"], [288, "288 · 5 min"]]],
      ["d", "AMM opens at L/d", "select", [2, 3, 4, 6, 8].map((v) => [v, `d = ${v}`])],
      ["rho", "Shape ρ", "select", RHO.map((v) => [v, frac(v) + (v === 1 ? " parabola" : v > 1 ? " pointy" : " flat")])],
      ["alpha", "Skew α", "select", ALPHA.map((v) => [v, frac(v)])],
      ["H", "Height H", "number", { min: 1, step: 1 }],
    ] },
    { title: "Bands, locks & end of day", open: true, fields: [
      ["interpolate", "Continuous target (not stepped)", "check"],
      ["tau", "Tolerance τ (fixed mode)", "number", { min: 0.005, max: 0.9, step: 0.005 }],
      ["tau_mode", "τ mode", "select", [["fixed", "fixed τ"], ["dynamic", "τ* = 1 − T/H"]]],
      ["tau_min", "τ* floor", "number", { min: 0, max: 0.5, step: 0.01 }],
      ["lock_mult", "Lock band = τ ×", "number", { min: 1, max: 5, step: 0.25 }],
      ["out_of_band_trade", "Out-of-band trade", "select", [["lock", "locks pool"], ["revert", "reverts"]]],
      ["keeper", "Keeper checks each tick", "check"],
      ["presale_cap", "Presale supply", "select", [["none", "uncapped"], ["linear", "linear release to Q*"]]],
      ["floor_clamp", "Clamp target to AMM floor", "check"],
      ["end_grace_candles", "Stop checks N candles early", "number", { min: 0, max: 48, step: 1 }],
    ] },
    { title: "Fees, rewards & scoring", open: false, fields: [
      ["base_fee", "Base fee", "number", { min: 0, max: 0.1, step: 0.001 }],
      ["drift_fee_slope", "Drift fee slope", "number", { min: 0, max: 1, step: 0.01 }],
      ["max_fee", "Max fee", "number", { min: 0, max: 0.5, step: 0.01 }],
      ["winner_rule", "Winner rule", "select", [["drift", "drift (spec)"], ["survival", "survival (spec)"], ["corrective", "corrective"]]],
      ["winner_prize", "External prize (native)", "number", { min: 0, step: 0.5 }],
      ["residual_to", "Leftover pool native goes to", "select", [["stranded", "nobody (stranded)"], ["winner", "the winner"], ["correctors", "correctors, pro-rata"]]],
      ["winner_share", "Fee pot share to winner", "number", { min: 0, max: 1, step: 0.05 }],
      ["keeper_share", "Fee pot share to keeper on lock", "number", { min: 0, max: 1, step: 0.05 }],
      ["punisher", "Punisher p", "number", { min: 1, max: 4, step: 0.5 }],
    ] },
    { title: "Incentives (tournament)", open: true, fields: [
      ["presale_price", "Presale price", "select", [["curve", "follows the curve"], ["uniform", "uniform (presale average)"]]],
      ["entry_fee", "Entry fee per player", "number", { min: 0, step: 0.05 }],
      ["prize_split", "Prize pool paid to", "select", [["winner", "one winner"], ["pro_rata", "correctors, pro-rata"]]],
      ["payout_eligibility", "Payout eligibility", "select", [["any", "anyone"], ["held_to_peak", "held ≥ ½ bag at peak"]]],
      ["presale_vest", "Presale tokens vest", "select", [["none", "immediately"], ["peak", "at the peak"]]],
      ["presale_fail", "If presale fails", "select", [["burn", "burn"], ["refund", "refund buyers"]]],
      ["bounded_knobs", "Bound winner knobs", "check"],
    ] },
    { title: "Agents", open: true, fields: [
      ["n_followers", "Followers", "number", { min: 0, max: 200, step: 1 }],
      ["follower_budget", "  budget each", "number", { min: 0, step: 0.5 }],
      ["follower_participation", "  act prob / tick", "number", { min: 0.05, max: 1, step: 0.05 }],
      ["n_exiters", "Exiters", "number", { min: 0, max: 200, step: 1 }],
      ["exiter_budget", "  budget each", "number", { min: 0, step: 0.5 }],
      ["exiter_lead", "  sell starts N candles pre-peak", "number", { min: 0, max: 96, step: 1 }],
      ["exiter_sell_rate", "  bag sold per tick", "number", { min: 0.01, max: 1, step: 0.05 }],
      ["n_snipers", "Snipers", "number", { min: 0, max: 50, step: 1 }],
      ["sniper_budget", "  budget each", "number", { min: 0, step: 0.5 }],
      ["n_griefers", "Griefers", "number", { min: 0, max: 10, step: 1 }],
      ["griefer_budget", "  budget each", "number", { min: 0, step: 0.25 }],
      ["n_frontrunners", "Front-runners", "number", { min: 0, max: 50, step: 1 }],
      ["n_dust", "Dust bots", "number", { min: 0, max: 50, step: 1 }],
      ["n_noise", "Noise traders", "number", { min: 0, max: 200, step: 1 }],
      ["noise_budget", "  budget each", "number", { min: 0, step: 0.5 }],
    ] },
    { title: "Advanced", open: false, fields: [
      ["S", "Token supply S", "number", { min: 1000, step: 1000 }],
      ["price_unit", "Native per unit of H", "number", { min: 1e-12, step: 1e-7 }],
      ["ticks_per_candle", "Ticks per candle", "number", { min: 1, max: 12, step: 1 }],
      ["floor_margin", "Floor clamp margin", "number", { min: 0, max: 2, step: 0.05 }],
      ["seed", "Seed", "number", { min: 1, step: 1 }],
    ] },
  ];

  let cfg = TT.preset("spec");
  let activePreset = "spec";
  let sim = null;
  let scrubTick = null;
  let playing = null;

  function buildFields() {
    const root = $("fields");
    root.innerHTML = "";
    for (const g of GROUPS) {
      const det = document.createElement("details");
      det.open = g.open;
      const sum = document.createElement("summary");
      sum.textContent = g.title;
      det.appendChild(sum);
      for (const [key, label, kind, opts] of g.fields) {
        const row = document.createElement("div");
        row.className = "field";
        row.dataset.key = key;
        const id = "f-" + key;
        const lab = document.createElement("label");
        lab.htmlFor = id;
        lab.innerHTML = `<span class="mod" aria-hidden="true"></span><span></span>`;
        lab.lastChild.textContent = label.trim();
        if (label.startsWith("  ")) lab.style.paddingLeft = "12px";
        let input;
        if (kind === "select") {
          input = document.createElement("select");
          for (const [v, text] of opts) {
            const o = document.createElement("option");
            o.value = String(v);
            o.textContent = text;
            input.appendChild(o);
          }
        } else if (kind === "check") {
          input = document.createElement("input");
          input.type = "checkbox";
        } else {
          input = document.createElement("input");
          input.type = "number";
          Object.assign(input, opts);
        }
        input.id = id;
        input.addEventListener("change", () => {
          cfg[key] = readInput(input, kind, opts);
          activePreset = null;
          if (key === "L" || key === "ticks_per_candle") scrubTick = null;
          syncFields();
          rerun();
        });
        row.append(lab, input);
        det.appendChild(row);
      }
      root.appendChild(det);
    }
  }
  function readInput(input, kind, opts) {
    if (kind === "check") return input.checked;
    if (kind === "select") {
      const n = Number(input.value);
      return Number.isNaN(n) ? input.value : opts.map(([v]) => v).find((v) => String(v) === input.value);
    }
    const n = Number(input.value);
    return Number.isFinite(n) ? n : 0;
  }
  function syncFields() {
    const spec = TT.preset("spec");
    for (const row of document.querySelectorAll(".field")) {
      const key = row.dataset.key;
      const input = row.querySelector("input, select");
      if (input.type === "checkbox") input.checked = !!cfg[key];
      else if (input.tagName === "SELECT") {
        // pick the option closest to the value (fractions)
        let best = null, bestD = Infinity;
        for (const o of input.options) {
          const n = Number(o.value);
          const d = Number.isNaN(n) ? (o.value === cfg[key] ? 0 : Infinity) : Math.abs(n - cfg[key]);
          if (d < bestD) { bestD = d; best = o.value; }
        }
        input.value = best;
      } else input.value = cfg[key];
      row.classList.toggle("changed", cfg[key] !== spec[key] && key !== "seed");
    }
    for (const b of document.querySelectorAll("[data-preset]")) b.classList.toggle("on", b.dataset.preset === activePreset);
  }

  // ---------- formatting ----------
  const fmt = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v) ? "—" : Number(v).toFixed(d));
  const fmtSigned = (v, d = 2) => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d);
  const pct = (v, d = 0) => (v * 100).toFixed(d) + "%";
  const REASONS = {
    presale_low: "presale undersubscribed", presale_high: "presale overshot",
    trade_high: "a trade pushed price above band", trade_low: "a trade pushed price below band",
    keeper_high: "keeper: price stuck above band", keeper_low: "keeper: price stuck below band",
  };

  // ---------- icons ----------
  const icon = (ok) => ok
    ? `<svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="var(--good)"/><path d="M6 10.5l2.6 2.6L14 7.6" stroke="#fff" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>`
    : `<svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="9" fill="var(--critical)"/><path d="M7 7l6 6M13 7l-6 6" stroke="#fff" stroke-width="2" stroke-linecap="round"/></svg>`;

  // ---------- SVG helpers ----------
  function el(name, attrs = {}, parent) {
    const e = document.createElementNS(SVGNS, name);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (parent) parent.appendChild(e);
    return e;
  }
  function niceTicks(lo, hi, n = 5) {
    const span = hi - lo || 1;
    const step0 = span / n;
    const mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n) || 10 * mag;
    const out = [];
    for (let k = Math.ceil(lo / step); k * step <= hi + step * 1e-9; k++) {
      const v = k * step;
      out.push(Math.abs(v) < step * 1e-9 ? 0 : +v.toPrecision(12));
    }
    return out;
  }
  function fmtAxis(v) {
    const a = Math.abs(v);
    if (a === 0) return "0";
    if (a >= 1000) return (v / 1000).toFixed(a >= 10000 ? 0 : 1) + "k";
    if (a >= 10) return v.toFixed(0);
    if (a >= 1) return v.toFixed(1).replace(/\.0$/, "");
    return v.toPrecision(2);
  }

  // ---------- price chart ----------
  function drawPriceChart() {
    const host = $("price-chart");
    host.innerHTML = "";
    const s = sim.series, c = sim.cfg, unit = c.price_unit;
    const W = Math.max(320, host.clientWidth), Hh = Math.round(Math.min(380, Math.max(240, W * 0.42)));
    const m = { l: 44, r: 12, t: 10, b: 28 };
    const svg = el("svg", { viewBox: `0 0 ${W} ${Hh}`, role: "img", "aria-label": "Price versus target curve over the day" }, host);
    const N = sim.N, tpc = sim.tpc;
    const xOf = (i) => m.l + ((i + 1) / tpc) / c.L * (W - m.l - m.r);
    // y domain: in curve units (price / price_unit)
    let ymax = c.H * 1.15;
    for (let i = 0; i < s.tick.length; i++) {
      const p = s.price[i] / unit;
      if (Number.isFinite(p) && p > ymax) ymax = Math.min(p * 1.05, c.H * 3);
    }
    const yOf = (v) => {
      const cl = Math.max(0, Math.min(ymax, v));
      return m.t + (1 - cl / ymax) * (Hh - m.t - m.b);
    };
    // grid + y axis
    for (const v of niceTicks(0, ymax, 5)) {
      el("line", { x1: m.l, x2: W - m.r, y1: yOf(v), y2: yOf(v), stroke: "var(--grid)", "stroke-width": 1 }, svg);
      const t = el("text", { x: m.l - 6, y: yOf(v) + 3.5, "text-anchor": "end" }, svg);
      t.textContent = fmtAxis(v);
    }
    // x axis
    el("line", { x1: m.l, x2: W - m.r, y1: Hh - m.b, y2: Hh - m.b, stroke: "var(--axis)" }, svg);
    for (const v of niceTicks(0, c.L, Math.min(8, Math.floor(W / 80)))) {
      const x = m.l + v / c.L * (W - m.l - m.r);
      el("line", { x1: x, x2: x, y1: Hh - m.b, y2: Hh - m.b + 4, stroke: "var(--axis)" }, svg);
      const t = el("text", { x, y: Hh - m.b + 16, "text-anchor": "middle" }, svg);
      t.textContent = v;
    }
    const xl = el("text", { x: W - m.r, y: Hh - 2, "text-anchor": "end" }, svg);
    xl.textContent = "candle";
    const yl = el("text", { x: 4, y: m.t + 2, "text-anchor": "start", transform: `rotate(0)` }, svg);
    yl.textContent = "";
    // presale shading
    const openX = m.l + (sim.open_tick / tpc) / c.L * (W - m.l - m.r);
    el("rect", { x: m.l, y: m.t, width: openX - m.l, height: Hh - m.t - m.b, fill: "var(--presale)" }, svg);
    const pl = el("text", { x: m.l + 6, y: m.t + 14 }, svg);
    pl.textContent = "presale";
    el("line", { x1: openX, x2: openX, y1: m.t, y2: Hh - m.b, stroke: "var(--axis)", "stroke-dasharray": "3 3" }, svg);
    const ol = el("text", { x: openX + 4, y: m.t + 14 }, svg);
    ol.textContent = "AMM opens";
    // full scheduled curve (faint) for the whole day
    let dFull = "";
    for (let i = 0; i < N; i++) dFull += (i ? "L" : "M") + xOf(i).toFixed(1) + "," + yOf(sim.raw_target[i] / unit).toFixed(1);
    el("path", { d: dFull, fill: "none", stroke: "var(--muted)", "stroke-width": 1, "stroke-dasharray": "2 3", opacity: 0.6 }, svg);
    // band (AMM portion)
    const upto = scrubTick === null ? s.tick.length - 1 : Math.min(scrubTick, s.tick.length - 1);
    const ammIdx = [];
    for (let j = 0; j <= upto; j++) if (s.phase[j] === "amm") ammIdx.push(j);
    if (ammIdx.length) {
      let top = "", bot = "";
      ammIdx.forEach((j, n) => { top += (n ? "L" : "M") + xOf(s.tick[j]).toFixed(1) + "," + yOf(s.band_hi[j] / unit).toFixed(1); });
      for (let n = ammIdx.length - 1; n >= 0; n--) { const j = ammIdx[n]; bot += "L" + xOf(s.tick[j]).toFixed(1) + "," + yOf(s.band_lo[j] / unit).toFixed(1); }
      el("path", { d: top + bot + "Z", fill: "var(--band)" }, svg);
    }
    // target line
    let dT = "";
    for (let j = 0; j <= upto; j++) dT += (j ? "L" : "M") + xOf(s.tick[j]).toFixed(1) + "," + yOf(s.target[j] / unit).toFixed(1);
    el("path", { d: dT, fill: "none", stroke: "var(--ink-2)", "stroke-width": 1.5, "stroke-dasharray": "5 4" }, svg);
    // price line
    let dP = "", pen = false;
    for (let j = 0; j <= upto; j++) {
      const v = s.price[j];
      if (!Number.isFinite(v)) { pen = false; continue; }
      dP += (pen ? "L" : "M") + xOf(s.tick[j]).toFixed(1) + "," + yOf(v / unit).toFixed(1);
      pen = true;
    }
    el("path", { d: dP, fill: "none", stroke: "var(--s1)", "stroke-width": 2, "stroke-linejoin": "round" }, svg);
    // lock marker
    if (sim.locked && (scrubTick === null || scrubTick >= s.tick.length - 1)) {
      const x = xOf(sim.lock_tick);
      el("line", { x1: x, x2: x, y1: m.t, y2: Hh - m.b, stroke: "var(--critical)", "stroke-width": 1.5 }, svg);
      const t = el("text", { x: Math.min(x - 4, W - m.r - 4), y: m.t + 28, "text-anchor": "end" }, svg);
      t.textContent = "locked";
      t.style.fill = "var(--critical)";
      t.style.fontWeight = "600";
    }
    // hover
    const cross = el("line", { y1: m.t, y2: Hh - m.b, stroke: "var(--axis)", visibility: "hidden" }, svg);
    const dot = el("circle", { r: 4.5, fill: "var(--s1)", stroke: "var(--surface)", "stroke-width": 2, visibility: "hidden" }, svg);
    const hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: Hh - m.t - m.b, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", (ev) => {
      const r = svg.getBoundingClientRect();
      const px = (ev.clientX - r.left) * (W / r.width);
      const cand = (px - m.l) / (W - m.l - m.r) * c.L;
      let j = Math.round(cand * tpc - 1);
      j = Math.max(0, Math.min(upto, j));
      const x = xOf(s.tick[j]);
      cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.setAttribute("visibility", "visible");
      const p = s.price[j], T = s.target[j];
      if (Number.isFinite(p)) { dot.setAttribute("cx", x); dot.setAttribute("cy", yOf(p / unit)); dot.setAttribute("visibility", "visible"); }
      else dot.setAttribute("visibility", "hidden");
      const dev = Number.isFinite(p) && T > 0 ? (p / T - 1) : NaN;
      showTip(ev, `<div style="font-weight:600;margin-bottom:4px">Candle ${((s.tick[j] + 1) / tpc).toFixed(2)} · ${s.phase[j] === "amm" ? "AMM" : "presale"}</div>
        <div class="row"><span>${s.phase[j] === "amm" ? "Price" : "Implied open price"}</span><span>${fmt(p / unit)}</span></div>
        <div class="row"><span>Target</span><span>${fmt(T / unit)}</span></div>
        <div class="row"><span>Lock band</span><span>${fmt(s.band_lo[j] / unit)} – ${fmt(s.band_hi[j] / unit)}</span></div>
        <div class="row"><span>Deviation</span><span>${Number.isFinite(dev) ? fmtSigned(dev * 100, 1) + "%" : "—"}</span></div>
        <div class="row"><span>Fee pot</span><span>${fmt(s.pot[j], 3)}</span></div>`);
    });
    hit.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); hideTip(); });

    $("price-legend").innerHTML = `
      <span><i style="border-color:var(--s1)"></i>Price (implied open price during presale)</span>
      <span><i style="border-color:var(--ink-2);border-top-style:dashed"></i>Target</span>
      <span><i class="box" style="background:var(--band)"></i>Lock band</span>
      <span class="muted">Prices in curve units (peak = H = ${c.H}; 1 unit = ${c.price_unit} native)</span>`;
  }

  // ---------- small line chart (lock cost) ----------
  function drawCostChart() {
    const host = $("cost-chart");
    host.innerHTML = "";
    const s = sim.series, c = sim.cfg, tpc = sim.tpc;
    const pts = [];
    for (let j = 0; j < s.tick.length; j++) if (Number.isFinite(s.lock_cost_up[j])) pts.push([s.tick[j], s.lock_cost_up[j]]);
    if (!pts.length) { host.innerHTML = `<p class="muted">No AMM phase with active checks in this run.</p>`; return; }
    const W = Math.max(280, host.clientWidth), Hh = 200, m = { l: 44, r: 10, t: 8, b: 26 };
    const svg = el("svg", { viewBox: `0 0 ${W} ${Hh}`, role: "img", "aria-label": "Native needed to force a lock over time" }, host);
    const ymax = Math.max(...pts.map((p) => p[1])) * 1.1 || 1;
    const xOf = (i) => m.l + ((i + 1) / tpc) / c.L * (W - m.l - m.r);
    const yOf = (v) => m.t + (1 - v / ymax) * (Hh - m.t - m.b);
    for (const v of niceTicks(0, ymax, 4)) {
      el("line", { x1: m.l, x2: W - m.r, y1: yOf(v), y2: yOf(v), stroke: "var(--grid)" }, svg);
      el("text", { x: m.l - 6, y: yOf(v) + 3.5, "text-anchor": "end" }, svg).textContent = fmtAxis(v);
    }
    el("line", { x1: m.l, x2: W - m.r, y1: Hh - m.b, y2: Hh - m.b, stroke: "var(--axis)" }, svg);
    for (const v of niceTicks(0, c.L, Math.min(6, Math.floor(W / 70)))) {
      const x = m.l + v / c.L * (W - m.l - m.r);
      el("text", { x, y: Hh - m.b + 15, "text-anchor": "middle" }, svg).textContent = v;
    }
    let d = "";
    pts.forEach(([i, v], n) => { d += (n ? "L" : "M") + xOf(i).toFixed(1) + "," + yOf(v).toFixed(1); });
    el("path", { d, fill: "none", stroke: "var(--s4)", "stroke-width": 2 }, svg);
    const minP = pts.reduce((a, b) => (b[1] < a[1] ? b : a));
    el("circle", { cx: xOf(minP[0]), cy: yOf(minP[1]), r: 4.5, fill: "var(--s4)", stroke: "var(--surface)", "stroke-width": 2 }, svg);
    const right = xOf(minP[0]) > W / 2;
    const below = yOf(minP[1]) + 18 < Hh - m.b - 2;
    const lbl = el("text", { x: xOf(minP[0]) + (right ? 6 : -6), y: below ? yOf(minP[1]) + 18 : yOf(minP[1]) - 10, "text-anchor": right ? "end" : "start" }, svg);
    lbl.textContent = `min ${fmt(minP[1], 3)} native`;
    lbl.style.fill = "var(--ink-2)";
    const dot = el("circle", { r: 4, fill: "var(--s4)", stroke: "var(--surface)", "stroke-width": 2, visibility: "hidden" }, svg);
    const hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: Hh - m.t - m.b, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", (ev) => {
      const r = svg.getBoundingClientRect();
      const px = (ev.clientX - r.left) * (W / r.width);
      const cand = (px - m.l) / (W - m.l - m.r) * c.L * tpc - 1;
      const p = pts.reduce((a, b) => (Math.abs(b[0] - cand) < Math.abs(a[0] - cand) ? b : a));
      dot.setAttribute("cx", xOf(p[0])); dot.setAttribute("cy", yOf(p[1])); dot.setAttribute("visibility", "visible");
      showTip(ev, `<div class="row"><span>Candle</span><span>${((p[0] + 1) / tpc).toFixed(2)}</span></div><div class="row"><span>Cost to lock</span><span>${fmt(p[1], 3)} native</span></div><div class="row"><span>Presale raised</span><span>${fmt(sim.Y, 2)}</span></div>`);
    });
    hit.addEventListener("mouseleave", () => { dot.setAttribute("visibility", "hidden"); hideTip(); });
  }

  // ---------- horizontal bar chart (diverging around 0) ----------
  function barChart(host, rows, { valueFmt = (v) => fmtSigned(v, 3), title = "" } = {}) {
    host.innerHTML = "";
    if (!rows.length) { host.innerHTML = `<p class="muted">No agents.</p>`; return; }
    const W = Math.max(280, host.clientWidth), rowH = 30, m = { l: 96, r: 70, t: 6, b: 22 };
    const Hh = m.t + m.b + rows.length * rowH;
    const svg = el("svg", { viewBox: `0 0 ${W} ${Hh}`, role: "img", "aria-label": title }, host);
    let lo = Math.min(0, ...rows.map((r) => Math.min(r.v, r.lo ?? r.v)));
    let hi = Math.max(0, ...rows.map((r) => Math.max(r.v, r.hi ?? r.v)));
    if (hi - lo < 1e-9) { hi = 1; lo = -1; }
    const pad = (hi - lo) * 0.05; lo -= lo < 0 ? pad : 0; hi += hi > 0 ? pad : 0;
    const xOf = (v) => m.l + (v - lo) / (hi - lo) * (W - m.l - m.r);
    for (const v of niceTicks(lo, hi, Math.min(6, Math.floor(W / 80)))) {
      el("line", { x1: xOf(v), x2: xOf(v), y1: m.t, y2: Hh - m.b, stroke: "var(--grid)" }, svg);
      el("text", { x: xOf(v), y: Hh - 6, "text-anchor": "middle" }, svg).textContent = fmtAxis(v);
    }
    el("line", { x1: xOf(0), x2: xOf(0), y1: m.t, y2: Hh - m.b, stroke: "var(--axis)", "stroke-width": 1.5 }, svg);
    rows.forEach((r, i) => {
      const y = m.t + i * rowH + 7, h = rowH - 14;
      const name = el("text", { x: m.l - 8, y: y + h / 2 + 4, "text-anchor": "end" }, svg);
      name.textContent = r.label; name.style.fill = "var(--ink-2)"; name.style.fontSize = "12px";
      const x0 = xOf(Math.min(0, r.v)), x1 = xOf(Math.max(0, r.v));
      const w = Math.max(1.5, x1 - x0);
      // rounded data-end, square at the baseline
      const rr = Math.min(4, w / 2);
      const pos = r.v >= 0;
      const path = pos
        ? `M${x0},${y}H${x0 + w - rr}Q${x0 + w},${y} ${x0 + w},${y + rr}V${y + h - rr}Q${x0 + w},${y + h} ${x0 + w - rr},${y + h}H${x0}Z`
        : `M${x1},${y}H${x1 - w + rr}Q${x1 - w},${y} ${x1 - w},${y + rr}V${y + h - rr}Q${x1 - w},${y + h} ${x1 - w + rr},${y + h}H${x1}Z`;
      el("path", { d: path, fill: r.color }, svg);
      if (r.lo !== undefined && r.hi !== undefined) {
        el("line", { x1: xOf(r.lo), x2: xOf(r.hi), y1: y + h / 2, y2: y + h / 2, stroke: "var(--ink-2)", "stroke-width": 1.5 }, svg);
        for (const v of [r.lo, r.hi]) el("line", { x1: xOf(v), x2: xOf(v), y1: y + 3, y2: y + h - 3, stroke: "var(--ink-2)", "stroke-width": 1.5 }, svg);
      }
      const vt = el("text", { x: W - 4, y: y + h / 2 + 4, "text-anchor": "end" }, svg);
      vt.textContent = valueFmt(r.v); vt.style.fill = "var(--ink)";
      const hitR = el("rect", { x: m.l, y: y - 5, width: W - m.l - m.r, height: h + 10, fill: "transparent" }, svg);
      hitR.addEventListener("mousemove", (ev) => showTip(ev, r.tip));
      hitR.addEventListener("mouseleave", hideTip);
    });
  }

  function drawPnl() {
    const by = {};
    for (const a of sim.agents) {
      (by[a.type] ||= { n: 0, pnl: 0, prize: 0, budget: 0, tokens: 0, fees: 0 });
      const b = by[a.type];
      b.n++; b.pnl += a.native - a.budget; b.prize += a.prize; b.budget += a.budget; b.tokens += a.tokens; b.fees += a.fees;
    }
    const rows = TT.AGENT_TYPES.filter((t) => by[t]).map((t) => {
      const b = by[t];
      return { label: TYPE_META[t].label, v: b.pnl / b.n, color: typeColor(t),
        tip: `<div style="font-weight:600;margin-bottom:4px"><span class="swatch" style="background:${typeColor(t)}"></span>${TYPE_META[t].label} × ${b.n}</div>
          <div class="row"><span>PnL per agent</span><span>${fmtSigned(b.pnl / b.n, 3)}</span></div>
          <div class="row"><span>Total PnL</span><span>${fmtSigned(b.pnl, 3)}</span></div>
          <div class="row"><span>Prizes received</span><span>${fmt(b.prize, 3)}</span></div>
          <div class="row"><span>Fees paid</span><span>${fmt(b.fees, 3)}</span></div>
          <div class="row"><span>Unsold tokens</span><span>${pct(b.tokens / sim.cfg.S, 1)} of supply</span></div>` };
    });
    barChart($("pnl-chart"), rows, { title: "PnL per agent by type" });
  }

  function drawScores() {
    const rules = [["drift", "Drift (spec)", 1], ["survival", "Survival (spec)", 1], ["corrective", "Corrective (proposed)", -1]];
    const elig = sim.agents.filter((a) => a.amm_trades > 0);
    if (!elig.length) { $("scores").innerHTML = `<p class="muted">No agent traded on the AMM, so there's no winner.</p>`; return; }
    let html = `<table><thead><tr><th>Rule</th><th>1st</th><th class="num">score</th><th>2nd</th><th>3rd</th><th>Prize rule</th></tr></thead><tbody>`;
    for (const [rule, name, dir] of rules) {
      const top = [...elig].sort((a, b) => dir * (a[rule] - b[rule]) || a.id - b.id).slice(0, 3);
      const cell = (a) => a ? `<span class="swatch" style="background:${typeColor(a.type)}"></span>${TYPE_META[a.type].label} #${a.id}` : "—";
      html += `<tr><td>${name}</td><td>${cell(top[0])}</td><td class="num">${top[0][rule].toExponential(2)}</td><td>${cell(top[1])}</td><td>${cell(top[2])}</td><td>${sim.cfg.winner_rule === rule ? (sim.locked ? "would pay (pool locked)" : "pays prize") : ""}</td></tr>`;
    }
    html += `</tbody></table>`;
    $("scores").innerHTML = html;
  }

  function drawBanner() {
    const sm = sim.summary();
    const ok = !sm.locked;
    $("status").innerHTML = icon(ok) + (ok ? "Pool survived the day" : `Locked at candle ${fmt(sm.lock_candle, 2)} · ${REASONS[sm.lock_reason] || sm.lock_reason}`);
    const refunded = sm.locked && sm.lock_reason.startsWith("presale") && sim.cfg.presale_fail === "refund";
    const clamped = ["rho", "alpha", "d"].filter((k) => sim.cfg[k] !== cfg[k]);
    const items = [
      ["Presale sold", pct(sm.presale_Q_frac, 1) + " of supply"],
      ["Raised", fmt(sm.presale_Y, 2) + " native"],
      ["Fees", fmt(sm.fees, 3)],
      ok ? ["Leftover in pool", fmt(sm.residual_pool, 2) + (sm.residual_paid > 0 ? " (paid out)" : " (stranded)")]
        : refunded ? ["Refunded", "all presale buys"] : ["Burned", fmt(sm.burned, 2) + " native"],
      ...(sm.prize_paid > 0 ? [["Prize pool paid", fmt(sm.prize_paid, 2)]] : sm.prize_rollover > 0 ? [["Prize pool rolled over", fmt(sm.prize_rollover, 2)]] : []),
      ...(clamped.length ? [["Knobs clamped", clamped.map((k) => `${k} → ${+sim.cfg[k].toFixed(3)}`).join(", ")]] : []),
      ["Trades", sm.n_trades],
      ["Reverted", sm.reverts],
    ];
    $("kv").innerHTML = items.map(([k, v]) => `<span>${k} <b>${v}</b></span>`).join("");
  }

  // ---------- tooltip ----------
  function showTip(ev, html) {
    const tip = $("tip");
    tip.innerHTML = html;
    tip.style.display = "block";
    const pad = 14, w = tip.offsetWidth, h = tip.offsetHeight;
    let x = ev.pageX + pad, y = ev.pageY + pad;
    if (x + w > window.scrollX + window.innerWidth - 8) x = ev.pageX - w - pad;
    if (y + h > window.scrollY + window.innerHeight - 8) y = ev.pageY - h - pad;
    tip.style.left = x + "px"; tip.style.top = y + "px";
  }
  function hideTip() { $("tip").style.display = "none"; }

  // ---------- run ----------
  function rerun() {
    stopPlay();
    try {
      sim = new TT.Sim({ ...cfg }).run();
    } catch (e) {
      $("status").textContent = "Error: " + e.message;
      return;
    }
    const scrub = $("scrub");
    scrub.max = sim.series.tick.length - 1;
    if (scrubTick === null || scrubTick > scrub.max) scrubTick = null;
    scrub.value = scrubTick === null ? scrub.max : scrubTick;
    updateScrubOut();
    renderAll();
  }
  function renderAll() {
    drawBanner();
    drawPriceChart();
    drawPnl();
    drawCostChart();
    drawScores();
  }
  function updateScrubOut() {
    const j = scrubTick === null ? sim.series.tick.length - 1 : scrubTick;
    $("scrub-out").textContent = `candle ${((sim.series.tick[j] + 1) / sim.tpc).toFixed(2)} / ${sim.cfg.L}`;
  }
  function stopPlay() { if (playing) { clearInterval(playing); playing = null; $("play").textContent = "Play"; } }

  // ---------- Monte Carlo ----------
  function runMonteCarlo() {
    const n = Math.max(5, Math.min(1000, Number($("mc-n").value) || 100));
    const base = { ...cfg };
    const runs = [];
    const prog = $("mc-prog");
    prog.hidden = false; prog.max = n; prog.value = 0;
    $("mc-run").disabled = true;
    $("mc-note").textContent = "Running…";
    let s = 0;
    const step = () => {
      const t0 = performance.now();
      while (s < n && performance.now() - t0 < 30) {
        runs.push(new TT.Sim({ ...base, seed: s + 1 }).run().summary());
        s++;
      }
      prog.value = s;
      if (s < n) setTimeout(step, 0);
      else { $("mc-run").disabled = false; prog.hidden = true; $("mc-note").textContent = `${n} seeds of the settings at the time you pressed Run.`; drawMonteCarlo(runs); }
    };
    step();
  }
  function drawMonteCarlo(runs) {
    const n = runs.length;
    const locked = runs.filter((r) => r.locked);
    const reasons = {};
    for (const r of locked) reasons[r.lock_reason] = (reasons[r.lock_reason] || 0) + 1;
    const mean = (xs) => xs.reduce((a, b) => a + b, 0) / (xs.length || 1);
    const pctile = (xs, q) => { const s = [...xs].sort((a, b) => a - b); return s[Math.min(s.length - 1, Math.max(0, Math.round(q * (s.length - 1))))]; };
    const out = $("mc-out");
    const costs = runs.map((r) => r.min_lock_cost).filter((v) => v !== null);
    out.innerHTML = `
      <div class="tiles">
        <div class="tile"><div class="v">${pct(locked.length / n)}</div><div class="l">of pools locked</div></div>
        <div class="tile"><div class="v">${locked.length ? fmt(mean(locked.map((r) => r.lock_candle)), 1) : "—"}</div><div class="l">mean lock candle</div></div>
        <div class="tile"><div class="v">${fmt(mean(runs.map((r) => r.presale_Y)), 1)}</div><div class="l">mean native raised</div></div>
        <div class="tile"><div class="v">${costs.length ? fmt(mean(costs), 2) : "—"}</div><div class="l">mean min cost to force a lock</div></div>
      </div>
      <div class="grid2">
        <div><h3>Lock reasons</h3><div id="mc-reasons"></div></div>
        <div><h3>PnL per agent (mean, 10th–90th pct across seeds)</h3><div class="chart" id="mc-pnl"></div></div>
      </div>
      <h3>Winner's agent type, by scoring rule (surviving pools only)</h3>
      <div id="mc-winners"></div>`;
    // reasons table
    const rk = Object.entries(reasons).sort((a, b) => b[1] - a[1]);
    $("mc-reasons").innerHTML = rk.length
      ? `<table><tbody>${rk.map(([k, v]) => `<tr><td>${REASONS[k] || k}</td><td class="num">${v}</td><td class="num">${pct(v / n)}</td></tr>`).join("")}</tbody></table>`
      : `<p class="muted">No pool locked.</p>`;
    // pnl bars with ranges
    const types = TT.AGENT_TYPES.filter((t) => runs[0].count_by_type[t]);
    const rows = types.map((t) => {
      const per = runs.map((r) => r.pnl_by_type[t] / r.count_by_type[t]);
      const v = mean(per), lo = pctile(per, 0.1), hi = pctile(per, 0.9);
      return { label: TYPE_META[t].label, v, lo, hi, color: typeColor(t),
        tip: `<div style="font-weight:600;margin-bottom:4px"><span class="swatch" style="background:${typeColor(t)}"></span>${TYPE_META[t].label}</div>
          <div class="row"><span>Mean PnL/agent</span><span>${fmtSigned(v, 3)}</span></div>
          <div class="row"><span>10th pct</span><span>${fmtSigned(lo, 3)}</span></div><div class="row"><span>90th pct</span><span>${fmtSigned(hi, 3)}</span></div>` };
    });
    barChart($("mc-pnl"), rows, { title: "Monte Carlo PnL per agent by type" });
    // winners: 100% stacked bars per rule
    const surv = runs.filter((r) => !r.locked);
    const host = $("mc-winners");
    if (!surv.length) { host.innerHTML = `<p class="muted">No pool survived, so nobody won.</p>`; return; }
    let html = `<div class="legend">${types.map((t) => `<span><i class="box" style="background:${typeColor(t)}"></i>${TYPE_META[t].label}</span>`).join("")}</div>`;
    for (const [rule, name] of [["drift", "Drift (spec)"], ["survival", "Survival (spec)"], ["corrective", "Corrective (proposed)"]]) {
      const cnt = {};
      for (const r of surv) { const w = r.winner_type[rule]; if (w) cnt[w] = (cnt[w] || 0) + 1; }
      const segs = types.filter((t) => cnt[t]).map((t) => {
        const share = cnt[t] / surv.length;
        return `<div title="${TYPE_META[t].label}: ${pct(share)}" style="flex:${share} 0 0;background:${typeColor(t)};min-width:2px;border-radius:3px;color:${t === "griefer" ? "#0b0b0b" : "#fff"};font-size:11px;padding:0 6px;white-space:nowrap;overflow:hidden;line-height:22px">${share >= 0.12 ? TYPE_META[t].label + " " + pct(share) : ""}</div>`;
      }).join("");
      html += `<div style="display:grid;grid-template-columns:150px 1fr;gap:10px;align-items:center;margin:6px 0"><span style="color:var(--ink-2);font-size:13px">${name}</span><div style="display:flex;gap:2px;height:22px">${segs || '<span class="muted">no eligible winner</span>'}</div></div>`;
    }
    host.innerHTML = html;
  }

  // ---------- strategic play (replicator dynamics; mirrors experiments.replicator) ----------
  const RP_TYPES = ["follower", "exiter"];
  const RP_KEY = { follower: "n_followers", exiter: "n_exiters" };
  function rpCounts(shares, total) {
    const raw = shares.map((x) => x * total), out = raw.map(Math.floor);
    const rest = raw.map((_, i) => i).sort((i, j) => (raw[j] - out[j]) - (raw[i] - out[i]));
    for (const i of rest.slice(0, total - out.reduce((a, b) => a + b, 0))) out[i]++;
    return out;
  }
  function runReplicator() {
    const total = Math.max(4, Math.min(100, Number($("rp-n").value) || 30));
    const gens = Math.max(2, Math.min(40, Number($("rp-g").value) || 10));
    const seeds = Math.max(2, Math.min(100, Number($("rp-s").value) || 12));
    const base = { ...cfg }, eta = 4, k = RP_TYPES.length;
    let shares = RP_TYPES.map(() => 1 / k);
    const traj = [];
    const prog = $("rp-prog");
    prog.hidden = false; prog.max = gens * k * seeds; prog.value = 0;
    $("rp-run").disabled = true;
    $("rp-note").textContent = "Running…";
    let g = 0, i = 0, s = 0, counts = rpCounts(shares, total), acc = [], lock = 0, locks = 0, c = null;
    const setup = () => {
      c = { ...base };
      RP_TYPES.forEach((u, j) => { c[RP_KEY[u]] = counts[j]; });
      if (counts[i] === 0) { c[RP_KEY[RP_TYPES[i]]] = 1; const o = RP_TYPES[(i + 1) % k]; if (c[RP_KEY[o]] > 0) c[RP_KEY[o]] -= 1; }
      acc[i] = 0; locks = 0;
    };
    setup();
    const step = () => {
      const t0 = performance.now();
      while (g < gens && performance.now() - t0 < 30) {
        const sm = new TT.Sim({ ...c, seed: s + 1 }).run().summary();
        const t = RP_TYPES[i];
        acc[i] += sm.count_by_type[t] ? sm.pnl_by_type[t] / sm.count_by_type[t] : 0;
        if (sm.locked) locks++;
        s++; prog.value++;
        if (s < seeds) continue;
        acc[i] /= seeds; if (counts[i] > 0) lock = locks / seeds;
        s = 0; i++;
        if (i < k) { setup(); continue; }
        const pnl = acc.slice(), avg = shares.reduce((a, x, j) => a + x * pnl[j], 0);
        traj.push({ gen: g, counts: counts.slice(), pnl, lock });
        const w = shares.map((x, j) => x * Math.exp(eta * (pnl[j] - avg))), tot = w.reduce((a, b) => a + b, 0);
        shares = w.map((x) => x / tot);
        g++; i = 0; counts = rpCounts(shares, total); acc = [];
        if (g < gens) setup();
      }
      if (g < gens) setTimeout(step, 0);
      else { $("rp-run").disabled = false; prog.hidden = true; $("rp-note").textContent = `${total} players, ${seeds} seeds per generation, settings at the time you pressed Run.`; drawReplicator(traj, total); }
    };
    step();
  }
  function lineChart(host, xs, series, { ymin, ymax, yfmt = fmtAxis, label, xname = "Generation", ref = null }) {
    host.innerHTML = "";
    const W = Math.max(280, host.clientWidth), Hh = 200, m = { l: 44, r: 12, t: 8, b: 28 };
    const svg = el("svg", { viewBox: `0 0 ${W} ${Hh}`, role: "img", "aria-label": label }, host);
    const xOf = (j) => m.l + (xs.length > 1 ? j / (xs.length - 1) : 0.5) * (W - m.l - m.r);
    const yOf = (v) => m.t + (1 - (v - ymin) / (ymax - ymin || 1)) * (Hh - m.t - m.b);
    for (const v of niceTicks(ymin, ymax, 4)) {
      el("line", { x1: m.l, x2: W - m.r, y1: yOf(v), y2: yOf(v), stroke: v === 0 && ymin < 0 ? "var(--axis)" : "var(--grid)" }, svg);
      el("text", { x: m.l - 6, y: yOf(v) + 3.5, "text-anchor": "end" }, svg).textContent = yfmt(v);
    }
    el("line", { x1: m.l, x2: W - m.r, y1: Hh - m.b, y2: Hh - m.b, stroke: "var(--axis)" }, svg);
    const every = Math.max(1, Math.ceil(xs.length / Math.floor(W / 40)));
    xs.forEach((x, j) => { if (j % every === 0) el("text", { x: xOf(j), y: Hh - m.b + 15, "text-anchor": "middle" }, svg).textContent = x; });
    if (ref !== null) el("line", { x1: m.l, x2: W - m.r, y1: yOf(ref), y2: yOf(ref), stroke: "var(--muted)", "stroke-dasharray": "4 4" }, svg);
    for (const sr of series) {
      let d = "";
      sr.v.forEach((v, j) => { d += (j ? "L" : "M") + xOf(j).toFixed(1) + "," + yOf(v).toFixed(1); });
      el("path", { d, fill: "none", stroke: sr.color, "stroke-width": 2, "stroke-linejoin": "round" }, svg);
      sr.v.forEach((v, j) => el("circle", { cx: xOf(j), cy: yOf(v), r: 3, fill: sr.color, stroke: "var(--surface)", "stroke-width": 1.5 }, svg));
    }
    const guide = el("line", { y1: m.t, y2: Hh - m.b, stroke: "var(--axis)", visibility: "hidden" }, svg);
    const hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: Hh - m.t - m.b, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", (ev) => {
      const r = svg.getBoundingClientRect();
      const px = (ev.clientX - r.left) * (W / r.width);
      const j = Math.max(0, Math.min(xs.length - 1, Math.round((px - m.l) / (W - m.l - m.r) * (xs.length - 1))));
      guide.setAttribute("x1", xOf(j)); guide.setAttribute("x2", xOf(j)); guide.setAttribute("visibility", "visible");
      showTip(ev, `<div style="font-weight:600;margin-bottom:4px">${xname} ${xs[j]}</div>` + series.map((sr) => `<div class="row"><span><span class="swatch" style="background:${sr.color}"></span>${sr.name}</span><span>${sr.fmt ? sr.fmt(sr.v[j]) : sr.v[j]}</span></div>`).join(""));
    });
    hit.addEventListener("mouseleave", () => { guide.setAttribute("visibility", "hidden"); hideTip(); });
  }
  function drawReplicator(traj, total) {
    const last = traj.slice(-3);
    const mean = (xs) => xs.reduce((a, b) => a + b, 0) / xs.length;
    const exEnd = mean(last.map((t) => t.counts[1])), lockEnd = Math.max(...last.map((t) => t.lock));
    const folEnd = mean(last.map((t) => t.pnl[0]));
    $("rp-out").innerHTML = `
      <div class="tiles">
        <div class="tile"><div class="v">${fmt(exEnd, 1)} / ${total}</div><div class="l">exiters where play settles (last 3 generations)</div></div>
        <div class="tile"><div class="v">${fmtSigned(folEnd, 3)}</div><div class="l">follower PnL per agent at the end</div></div>
        <div class="tile"><div class="v">${pct(lockEnd)}</div><div class="l">pools locked at the end</div></div>
      </div>
      <div class="grid2">
        <div><h3>Exiters out of ${total} players</h3><div class="chart" id="rp-mix"></div></div>
        <div><h3>PnL per agent by strategy</h3><div class="legend"><span><i style="border-color:${typeColor("follower")}"></i>Follower</span><span><i style="border-color:${typeColor("exiter")}"></i>Exiter</span></div><div class="chart" id="rp-pnl"></div></div>
      </div>`;
    const xs = traj.map((t) => t.gen + 1);
    lineChart($("rp-mix"), xs, [{ name: "Exiters", v: traj.map((t) => t.counts[1]), color: typeColor("exiter") }],
      { ymin: 0, ymax: total, label: "Exiter count per generation", yfmt: (v) => String(v) });
    const all = traj.flatMap((t) => t.pnl);
    const lo = Math.min(0, ...all), hi = Math.max(0, ...all);
    const pad = (hi - lo) * 0.1 || 0.1;
    lineChart($("rp-pnl"), xs, RP_TYPES.map((t, j) => ({ name: TYPE_META[t].label, v: traj.map((r) => r.pnl[j]), color: typeColor(t), fmt: (v) => fmtSigned(v, 3) })),
      { ymin: lo - pad, ymax: hi + pad, label: "PnL per agent per generation", yfmt: (v) => fmtAxis(v), ref: 0 });
  }

  // ---------- wire up ----------
  function init() {
    buildFields();
    syncFields();
    $("agents-help").innerHTML = TT.AGENT_TYPES.map((t) => `<dt><span class="swatch" style="background:${typeColor(t)}"></span>${TYPE_META[t].label}</dt><dd>${TYPE_META[t].help}</dd>`).join("");
    for (const b of document.querySelectorAll("[data-preset]")) {
      b.addEventListener("click", () => {
        const keepAgents = {};
        cfg = TT.preset(b.dataset.preset, { seed: cfg.seed });
        activePreset = b.dataset.preset;
        Object.assign(cfg, keepAgents);
        scrubTick = null;
        syncFields();
        rerun();
      });
    }
    $("scrub").addEventListener("input", (e) => {
      stopPlay();
      const v = Number(e.target.value);
      scrubTick = v >= Number(e.target.max) ? null : v;
      updateScrubOut();
      drawPriceChart();
    });
    $("play").addEventListener("click", () => {
      if (playing) return stopPlay();
      const max = sim.series.tick.length - 1;
      if (scrubTick === null) scrubTick = 0;
      $("play").textContent = "Pause";
      const stepTicks = Math.max(1, Math.round(max / 240));
      playing = setInterval(() => {
        scrubTick = Math.min(max, scrubTick + stepTicks);
        $("scrub").value = scrubTick;
        if (scrubTick >= max) { scrubTick = null; stopPlay(); }
        updateScrubOut();
        drawPriceChart();
      }, 30);
    });
    $("mc-run").addEventListener("click", runMonteCarlo);
    $("rp-run").addEventListener("click", runReplicator);
    $("theme").addEventListener("click", () => {
      const root = document.documentElement;
      const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
      root.dataset.theme = dark ? "light" : "dark";
      try { localStorage.setItem("tt-theme", root.dataset.theme); } catch (e) { /* storage unavailable */ }
    });
    try { const t = localStorage.getItem("tt-theme"); if (t) document.documentElement.dataset.theme = t; } catch (e) { /* storage unavailable */ }
    // URL hash: #preset=recommended&n_exiters=10&mc=100&rp=1
    const hp = new URLSearchParams(location.hash.slice(1));
    if (hp.get("preset") && TT.PRESETS[hp.get("preset")]) { cfg = TT.preset(hp.get("preset")); activePreset = hp.get("preset"); }
    for (const [k, v] of hp) {
      if (!(k in TT.DEFAULTS)) continue;
      const d = TT.DEFAULTS[k];
      cfg[k] = typeof d === "number" ? Number(v) : typeof d === "boolean" ? v === "true" || v === "1" : v;
      activePreset = null;
    }
    syncFields();
    let rt;
    window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(renderAll, 120); });
    rerun();
    if (hp.get("mc")) { $("mc-n").value = hp.get("mc"); runMonteCarlo(); }
    if (hp.get("rp")) runReplicator();
  }
  init();
})();
