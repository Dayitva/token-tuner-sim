// Line-for-line mirror of tokentuner/engine.py (+ rng.py, curve.py).
// Parity with the Python engine is checked by tests/parity.mjs.
// Classic script (so index.html works from file://): exposes globalThis.TokenTuner.
// Node loads it via tests/parity.mjs.

const M32 = 0xffffffff;

class Rng {
  constructor(seed) { this.a = seed >>> 0; }
  next() {
    this.a = (this.a + 0x6d2b79f5) >>> 0;
    let t = this.a;
    t = Math.imul(t ^ (t >>> 15), t | 1) >>> 0;
    t = (((t + (Math.imul(t ^ (t >>> 7), t | 61) >>> 0)) >>> 0) ^ t) >>> 0;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }
  shuffle(items) {
    for (let i = items.length - 1; i > 0; i--) {
      const j = Math.floor(this.next() * (i + 1));
      const tmp = items[i]; items[i] = items[j]; items[j] = tmp;
    }
  }
}

function curvePrice(x, L, H, rho, alpha) {
  if (x <= 0 || x >= L) return 0;
  const p = rho * (1 + alpha), q = rho * (1 - alpha), t = x / L;
  const norm = Math.pow(4, rho) * Math.pow(1 + alpha, -p) * Math.pow(1 - alpha, -q);
  return norm * Math.pow(t, p) * Math.pow(1 - t, q) * H;
}

const vertexX = (L, alpha) => (1 + alpha) / 2 * L;

function hSequence(L, h0, n) {
  const out = [h0];
  for (let i = 0; i < n; i++) out.push(Math.floor(L * Math.sqrt(out[out.length - 1])));
  return out;
}

const DELTA_CAP = 5.0;

const DEFAULTS = {
  L: 96, H: 96, rho: 1.0, alpha: 0.0, d: 4, ticks_per_candle: 4, interpolate: false,
  S: 1_000_000, price_unit: 1e-6, tau: 0.10, tau_mode: "fixed", tau_min: 0.0, lock_mult: 1.0,
  out_of_band_trade: "lock", keeper: true, end_grace_candles: 0, presale_cap: "none", floor_clamp: false, floor_margin: 0.25,
  base_fee: 0.003, drift_fee_slope: 0.05, max_fee: 0.10, keeper_share: 0.10, winner_share: 0.90, winner_prize: 0.0, residual_to: "stranded",
  entry_fee: 0.0, prize_split: "winner", presale_price: "curve", presale_fail: "burn", presale_vest: "none",
  payout_eligibility: "any", bounded_knobs: false,
  punisher: 2.0, winner_rule: "drift",
  n_followers: 30, follower_budget: 3.0, follower_participation: 0.7, follower_noise: 0.3,
  n_exiters: 0, exiter_budget: 3.0, exiter_presale_frac: 0.8, exiter_presale_ticks: 4, exiter_lead: 4.0, exiter_sell_rate: 0.25,
  n_frontrunners: 0, frontrunner_budget: 3.0, frontrunner_threshold: 0.02,
  n_griefers: 0, griefer_budget: 1.0, griefer_start_candle: 0,
  n_noise: 5, noise_budget: 1.0, noise_prob: 0.2, noise_size: 0.05,
  n_dust: 0, dust_size: 1e-6,
  n_snipers: 0, sniper_budget: 3.0, sniper_ticks: 4, sniper_sell_rate: 0.25,
  seed: 1,
};

const KNOB_BOUNDS = { rho: [0.5, 3.0], alpha: [-0.3, 0.3], d: [2, 6] };

const AGENT_TYPES = ["follower", "exiter", "frontrunner", "griefer", "noise", "dust", "sniper"];

const PRESETS = {
  spec: {},
  recommended: {
    interpolate: true, tau_mode: "dynamic", tau_min: 0.05, lock_mult: 2.0, out_of_band_trade: "revert",
    floor_clamp: true, end_grace_candles: 4, presale_cap: "linear", drift_fee_slope: 0.10, winner_rule: "corrective",
  },
};
PRESETS.tournament = {
  ...PRESETS.recommended,
  residual_to: "correctors", presale_price: "uniform", entry_fee: 0.25, prize_split: "pro_rata",
  presale_vest: "peak", presale_fail: "refund", payout_eligibility: "held_to_peak", bounded_knobs: true,
};

function makeConfig(overrides = {}) {
  for (const k of Object.keys(overrides)) if (!(k in DEFAULTS)) throw new Error(`unknown config key: ${k}`);
  return { ...DEFAULTS, ...overrides };
}

function preset(name, overrides = {}) {
  return makeConfig({ ...PRESETS[name], ...overrides });
}

class Sim {
  constructor(cfg) {
    if (cfg.bounded_knobs) {
      cfg = { ...cfg };
      for (const [k, [lo, hi]] of Object.entries(KNOB_BOUNDS)) {
        if (cfg[k] < lo) cfg[k] = lo;
        if (cfg[k] > hi) cfg[k] = hi;
      }
    }
    const c = (this.cfg = cfg);
    this.rng = new Rng(c.seed);
    this.tpc = c.ticks_per_candle;
    this.N = c.L * this.tpc;
    this.open_tick = Math.ceil(c.L / c.d * this.tpc);
    this.H_price = c.H * c.price_unit;
    this.vertex_x = vertexX(c.L, c.alpha);
    this.check_until = this.N - c.end_grace_candles * this.tpc;
    this.peak_tick = Math.ceil(this.vertex_x * this.tpc) - 1;
    if (this.peak_tick < 0) this.peak_tick = 0;
    this.raw_target = [];
    for (let i = 0; i <= this.N; i++) this.raw_target.push(this._rawTarget(i));
    let pbar = 0;
    for (let j = 0; j < this.open_tick; j++) pbar += this.raw_target[j];
    pbar /= this.open_tick;
    const pd0 = this.raw_target[this.open_tick];
    this.q_star = pd0 / (pbar + pd0);
    this.presale_avg = pbar;
    this.Q = 0; this.Y = 0;
    this.amm_open = false; this.X = 0; this.Yn = 0; this.k = 0; this.floor_price = 0; this.pot = 0;
    this.locked = false; this.lock_tick = null; this.lock_reason = null; this.lock_agent = null;
    this.burned = 0; this.keeper_paid = 0; this.protocol_paid = 0; this.residual_pool = 0; this.residual_paid = 0;
    this.reverts = 0; this.tick = 0; this.followers_left = 0;
    this.prize_pool = 0; this.prize_paid = 0; this.prize_rollover = 0;
    this.agents = [];
    this._makeAgents();
    this.trades = [];
    this.series = { tick: [], target: [], price: [], band_lo: [], band_hi: [], pot: [], lock_cost_up: [], phase: [] };
    this.winners = null;
  }

  _rawTarget(i) {
    const c = this.cfg;
    const x = c.interpolate ? (i + 1) / this.tpc : Math.floor(i / this.tpc) + 1;
    return curvePrice(x, c.L, c.H, c.rho, c.alpha) * c.price_unit;
  }
  target(i) {
    let t = this.raw_target[i];
    if (this.cfg.floor_clamp && this.amm_open) {
      const f = this.floor_price * (1 + this.cfg.floor_margin);
      if (t < f) t = f;
    }
    return t;
  }
  tauEff(T) {
    const c = this.cfg;
    let tau;
    if (c.tau_mode === "dynamic") { tau = 1 - T / this.H_price; if (tau < c.tau_min) tau = c.tau_min; }
    else tau = c.tau;
    if (tau > 0.99) tau = 0.99;
    return tau;
  }
  lockTau(T) { const t = this.tauEff(T) * this.cfg.lock_mult; return t > 0.99 ? 0.99 : t; }
  delta(price, T) {
    if (price <= 0 || T <= 0) return price < T ? -DELTA_CAP : DELTA_CAP;
    const d = Math.log(price) - Math.log(T);
    if (d > DELTA_CAP) return DELTA_CAP;
    if (d < -DELTA_CAP) return -DELTA_CAP;
    return d;
  }
  inBand(price, T) {
    if (this.tick >= this.check_until) return true;
    const lt = this.lockTau(T), d = this.delta(price, T);
    return Math.log(1 - lt) <= d && d <= Math.log(1 + lt);
  }
  feeRate(absDeltaPost, T) {
    const c = this.cfg, x = absDeltaPost / this.tauEff(T);
    const r = c.base_fee + c.drift_fee_slope * x * x;
    return r > c.max_fee ? c.max_fee : r;
  }
  price() { return this.X > 0 ? this.Yn / this.X : 0; }

  _makeAgents() {
    const c = this.cfg;
    const spec = [
      ["follower", c.n_followers, c.follower_budget], ["exiter", c.n_exiters, c.exiter_budget],
      ["frontrunner", c.n_frontrunners, c.frontrunner_budget], ["griefer", c.n_griefers, c.griefer_budget],
      ["noise", c.n_noise, c.noise_budget], ["dust", c.n_dust, c.dust_size * 1000],
      ["sniper", c.n_snipers, c.sniper_budget],
    ];
    for (const [type, n, budget] of spec)
      for (let i = 0; i < n; i++)
        this.agents.push({ id: this.agents.length, type, budget, native: budget, tokens: 0, bag: 0, pos: 0,
          amm_trades: 0, volume: 0, fees: 0, drift: 0, survival: 0, corrective: 0, prize: 0,
          vested: 0, max_tokens: 0, eligible: true, presale_spent: 0, entry_paid: 0 });
    const fee = c.entry_fee;
    for (const a of this.agents) {
      const paid = fee < a.native ? fee : a.native;
      a.native -= paid; a.entry_paid = paid; this.prize_pool += paid;
    }
    this.prize_pool += c.winner_prize;
  }

  presalePrice(i) { return this.cfg.presale_price === "uniform" ? this.presale_avg : this.raw_target[i]; }
  presaleBuy(a, native) {
    if (native <= 1e-15) return;
    if (native > a.native) native = a.native;
    const p = this.presalePrice(this.tick);
    let tokens = native / p;
    let left = this.cfg.S - this.Q;
    if (this.cfg.presale_cap === "linear") {
      const released = this.q_star * this.cfg.S * (this.tick + 1) / this.open_tick;
      if (released - this.Q < left) left = released - this.Q;
    }
    if (tokens > left) { tokens = left; native = tokens * p; }
    if (tokens <= 0) return;
    a.native -= native; a.tokens += tokens; this.Q += tokens; this.Y += native; a.volume += native;
    a.vested += tokens; a.presale_spent += native;
    if (a.tokens > a.max_tokens) a.max_tokens = a.tokens;
    this.trades.push([this.tick, a.id, 1, native, tokens, p, p, 0, 0, 0]);
  }
  ammBuy(a, native) {
    if (native > a.native) native = a.native;
    if (native <= 1e-15) return false;
    const T = this.target(this.tick), p0 = this.price();
    const postEst = (this.Yn + native) * (this.Yn + native) / this.k;
    const f = this.feeRate(Math.abs(this.delta(postEst, T)), T);
    const fee = native * f, net = native - fee;
    const newYn = this.Yn + net, newX = this.k / newYn;
    return this._commit(a, 1, native, this.X - newX, fee, newX, newYn, p0, T);
  }
  sellable(a) {
    if (this.cfg.presale_vest === "peak" && this.tick < this.peak_tick) {
      const free = a.tokens - a.vested;
      return free > 0 ? free : 0;
    }
    return a.tokens;
  }
  ammSell(a, tokens) {
    const cap = this.sellable(a);
    if (tokens > cap) tokens = cap;
    if (tokens <= 1e-12) return false;
    const T = this.target(this.tick), p0 = this.price();
    const newX = this.X + tokens, newYn = this.k / newX, out = this.Yn - newYn;
    const f = this.feeRate(Math.abs(this.delta(newYn / newX, T)), T);
    const fee = out * f;
    return this._commit(a, -1, out - fee, tokens, fee, newX, newYn, p0, T);
  }
  _commit(a, side, native, tokens, fee, newX, newYn, p0, T) {
    const p1 = newYn / newX;
    const ok = this.inBand(p1, T);
    if (!ok && this.cfg.out_of_band_trade === "revert") { this.reverts += 1; return false; }
    if (side === 1) { a.native -= native; a.tokens += tokens; }
    else { a.native += native; a.tokens -= tokens; }
    this.X = newX; this.Yn = newYn; this.pot += fee;
    const vol = native + (side === -1 ? fee : 0);
    const d0 = Math.abs(this.delta(p0, T)), d1 = Math.abs(this.delta(p1, T));
    const tau = this.tauEff(T), pp = this.cfg.punisher;
    a.amm_trades += 1; a.volume += vol; a.fees += fee;
    a.drift += vol * Math.pow(d1, pp);
    let ratio = Math.pow(d1 / tau, pp);
    if (ratio > 0.999999) ratio = 0.999999;
    a.survival += -vol * Math.log(1 - ratio);
    a.corrective += d0 - d1;
    if (this.tick < this.peak_tick && a.tokens > a.max_tokens) a.max_tokens = a.tokens;
    this.trades.push([this.tick, a.id, side, native, tokens, p0, p1, d0, d1, fee]);
    if (!ok) this._lock("trade_" + (p1 > T ? "high" : "low"), a.id);
    return true;
  }
  _lock(reason, agentId = null) {
    this.locked = true; this.lock_tick = this.tick; this.lock_reason = reason; this.lock_agent = agentId;
    if (reason.startsWith("keeper")) this.keeper_paid = this.pot * this.cfg.keeper_share;
    if (reason.startsWith("presale") && this.cfg.presale_fail === "refund") {
      for (const a of this.agents) {
        a.native += a.presale_spent + a.entry_paid;
        a.tokens = 0;
        this.prize_pool -= a.entry_paid;
      }
      this.Yn = 0;
    }
    this.burned = this.Yn + this.pot - this.keeper_paid;
    this.Yn = 0; this.pot = 0;
    this.prize_rollover = this.prize_pool; this.prize_pool = 0;
  }

  act(a) {
    switch (a.type) {
      case "follower": return this.actFollower(a);
      case "exiter": return this.actExiter(a);
      case "frontrunner": return this.actFrontrunner(a);
      case "griefer": return this.actGriefer(a);
      case "noise": return this.actNoise(a);
      case "dust": return this.actDust(a);
      case "sniper": return this.actSniper(a);
    }
  }
  actFollower(a) {
    const c = this.cfg;
    const uPart = this.rng.next(), uNoise = this.rng.next();
    let rem = this.followers_left * c.follower_participation;
    this.followers_left -= 1;
    if (uPart >= c.follower_participation) return;
    if (rem < 1) rem = 1;
    const mult = 1 + c.follower_noise * (2 * uNoise - 1);
    if (!this.amm_open) {
      const r = this.open_tick - this.tick;
      let pbar = 0;
      for (let j = this.tick; j < this.open_tick; j++) pbar += this.presalePrice(j);
      pbar /= r;
      const pd = this.raw_target[this.open_tick];
      const dq = (pd * (c.S - this.Q) - this.Y) / (pbar + pd);
      if (dq <= 0) return;
      this.presaleBuy(a, dq / r / rem * mult * this.presalePrice(this.tick));
      return;
    }
    const T0 = this.target(this.tick);
    const T1 = this.tick + 1 < this.N ? this.target(this.tick + 1) : T0;
    const aim = Math.sqrt(T0 * T1);
    if (aim <= 0) { this.ammSell(a, a.tokens); return; }
    const dn = Math.sqrt(this.k * aim) - this.Yn;
    if (dn > 0) this.ammBuy(a, dn / rem * mult);
    else this.ammSell(a, (Math.sqrt(this.k / aim) - this.X) / rem * mult);
  }
  actExiter(a) {
    const c = this.cfg;
    if (!this.amm_open) {
      if (this.tick < c.exiter_presale_ticks)
        this.presaleBuy(a, a.budget * c.exiter_presale_frac / c.exiter_presale_ticks);
      a.bag = a.tokens;
      return;
    }
    if ((this.tick + 1) / this.tpc >= this.vertex_x - c.exiter_lead) this.ammSell(a, a.bag * c.exiter_sell_rate);
  }
  actFrontrunner(a) {
    const c = this.cfg;
    if (!this.amm_open) return;
    if (a.pos > 0) {
      const before = a.tokens;
      this.ammSell(a, a.pos);
      a.pos -= before - a.tokens;
      if (a.pos < 1e-9) a.pos = 0;
      return;
    }
    if (this.tick + 1 >= this.N) return;
    const T0 = this.target(this.tick), T1 = this.target(this.tick + 1);
    if (T0 <= 0 || T1 / T0 - 1 < c.frontrunner_threshold) return;
    const cap = Math.sqrt(this.k * T0 * (1 + this.lockTau(T0)) * 0.98) - this.Yn;
    if (cap <= 0) return;
    const before = a.tokens;
    this.ammBuy(a, cap < a.native ? cap : a.native);
    a.pos += a.tokens - before;
  }
  actGriefer(a) {
    const c = this.cfg;
    if (!this.amm_open || this.tick < c.griefer_start_candle * this.tpc) return;
    if (this.tick >= this.check_until) return;
    const gross = this.lockCostUp() * 1.05 / (1 - c.max_fee);
    if (gross <= a.native) this.ammBuy(a, gross);
  }
  actNoise(a) {
    const c = this.cfg;
    const uGo = this.rng.next(), uSide = this.rng.next(), uSize = this.rng.next();
    if (uGo >= c.noise_prob) return;
    if (!this.amm_open) return;
    if (uSide < 0.5) this.ammBuy(a, uSize * c.noise_size * a.budget);
    else this.ammSell(a, uSize * c.noise_size * a.tokens);
  }
  actSniper(a) {
    const c = this.cfg;
    if (!this.amm_open) {
      if (this.tick < c.sniper_ticks) this.presaleBuy(a, a.budget / c.sniper_ticks);
      a.bag = a.tokens;
      return;
    }
    this.ammSell(a, a.bag * c.sniper_sell_rate);
  }
  actDust(a) {
    if (!this.amm_open) return;
    const T = this.target(this.tick);
    if (Math.abs(this.delta(this.price(), T)) > this.tauEff(T) / 2) return;
    if (a.tokens > 0) this.ammSell(a, a.tokens);
    else this.ammBuy(a, this.cfg.dust_size);
  }

  lockCostUp() {
    const T = this.target(this.tick);
    const need = Math.sqrt(this.k * T * (1 + this.lockTau(T))) - this.Yn;
    return need > 0 ? need : 0;
  }

  openAmm() {
    const c = this.cfg;
    this.amm_open = true;
    this.X = c.S - this.Q; this.Yn = this.Y; this.k = this.X * this.Yn;
    this.floor_price = this.k / (c.S * c.S);
    const T = this.target(this.tick), p = this.price();
    if (this.X <= 0 || this.Yn <= 0 || !this.inBand(p, T)) this._lock("presale_" + (p > T ? "high" : "low"));
  }
  record() {
    const s = this.series, T = this.target(this.tick), lt = this.lockTau(T);
    s.tick.push(this.tick); s.target.push(T);
    if (this.amm_open) {
      s.price.push(this.locked ? NaN : this.price());
      s.lock_cost_up.push(!this.locked && this.tick < this.check_until ? this.lockCostUp() : NaN);
      s.phase.push("amm");
    } else {
      s.price.push(this.Q < this.cfg.S ? this.Y / (this.cfg.S - this.Q) : NaN);
      s.lock_cost_up.push(NaN);
      s.phase.push("presale");
    }
    s.band_lo.push(T * (1 - lt)); s.band_hi.push(T * (1 + lt)); s.pot.push(this.pot);
  }
  run() {
    const order = this.agents.map((_, i) => i);
    for (let i = 0; i < this.N; i++) {
      this.tick = i;
      if (i === this.peak_tick)
        for (const a of this.agents) a.eligible = a.max_tokens <= 0 || a.tokens >= 0.5 * a.max_tokens;
      if (i === this.open_tick) this.openAmm();
      else if (this.amm_open && this.cfg.keeper) {
        const T = this.target(i), p = this.price();
        if (!this.inBand(p, T)) this._lock("keeper_" + (p > T ? "high" : "low"));
      }
      if (this.locked) { this.record(); break; }
      this.rng.shuffle(order);
      this.followers_left = this.cfg.n_followers;
      for (const idx of order) { this.act(this.agents[idx]); if (this.locked) break; }
      this.record();
      if (this.locked) break;
    }
    this.settle();
    return this;
  }
  isEligible(a) { return this.cfg.payout_eligibility === "any" || a.eligible; }
  payProRata(amount) {
    let tot = 0;
    for (const a of this.agents) if (a.corrective > 0 && this.isEligible(a)) tot += a.corrective;
    if (tot <= 0) return 0;
    for (const a of this.agents) if (a.corrective > 0 && this.isEligible(a)) {
      const share = amount * a.corrective / tot;
      a.native += share; a.prize += share;
    }
    return amount;
  }
  settle() {
    const c = this.cfg;
    if (this.locked) return;
    this.residual_pool = this.Yn; this.Yn = 0;
    this.winners = this.computeWinners();
    const w = this.winners[c.winner_rule];
    if (c.residual_to === "correctors") {
      this.residual_paid = this.payProRata(this.residual_pool);
    } else if (c.residual_to === "winner" && w !== null) {
      const a = this.agents[w];
      a.native += this.residual_pool; a.prize += this.residual_pool;
      this.residual_paid = this.residual_pool;
    }
    const award = this.pot * c.winner_share + this.prize_pool;
    let paid = 0;
    if (c.prize_split === "pro_rata") paid = this.payProRata(award);
    else if (w !== null) {
      this.agents[w].prize += award; this.agents[w].native += award;
      paid = award;
    }
    if (paid > 0) {
      this.protocol_paid = this.pot * (1 - c.winner_share);
      this.prize_paid = this.prize_pool;
    } else {
      this.protocol_paid = this.pot;
      this.prize_rollover = this.prize_pool;
    }
    this.prize_pool = 0;
    this.pot = 0;
  }
  computeWinners() {
    const best = { drift: null, survival: null, corrective: null };
    for (const a of this.agents) {
      if (a.amm_trades === 0 || !this.isEligible(a)) continue;
      for (const rule of ["drift", "survival"]) {
        const b = best[rule];
        if (b === null || a[rule] < this.agents[b][rule]) best[rule] = a.id;
      }
      const b = best.corrective;
      if (b === null || a.corrective > this.agents[b].corrective) best.corrective = a.id;
    }
    return best;
  }
  summary() {
    const winners = this.winners || this.computeWinners();
    const pnl_by_type = {}, count_by_type = {};
    let unsold = 0, fees = 0;
    for (const a of this.agents) {
      pnl_by_type[a.type] = (pnl_by_type[a.type] || 0) + (a.native - a.budget);
      count_by_type[a.type] = (count_by_type[a.type] || 0) + 1;
      unsold += a.tokens; fees += a.fees;
    }
    const costs = this.series.lock_cost_up.filter((x) => x === x);
    const winner_type = {};
    for (const [r, w] of Object.entries(winners)) winner_type[r] = w === null ? null : this.agents[w].type;
    return {
      locked: this.locked, lock_reason: this.lock_reason,
      lock_candle: this.lock_tick === null ? null : this.lock_tick / this.tpc,
      lock_frac: this.lock_tick === null ? null : this.lock_tick / this.N,
      presale_Q_frac: this.Q / this.cfg.S, presale_Y: this.Y, burned: this.burned,
      keeper_paid: this.keeper_paid, protocol_paid: this.protocol_paid, residual_pool: this.residual_pool, residual_paid: this.residual_paid,
      prize_paid: this.prize_paid, prize_rollover: this.prize_rollover,
      n_eligible: this.agents.filter((a) => this.isEligible(a)).length,
      unsold_tokens_frac: unsold / this.cfg.S, fees, reverts: this.reverts, n_trades: this.trades.length,
      min_lock_cost: costs.length ? Math.min(...costs) : null,
      pnl_by_type, count_by_type, winner_type, winner_id: winners,
    };
  }
}

function run(cfg) { return new Sim(cfg).run(); }

globalThis.TokenTuner = { Rng, curvePrice, vertexX, hSequence, DEFAULTS, AGENT_TYPES, KNOB_BOUNDS, PRESETS, makeConfig, preset, Sim, run };
