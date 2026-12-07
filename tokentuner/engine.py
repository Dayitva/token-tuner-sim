"""Agent-based simulation of one Token Tuner pool-day.

Kept deliberately dependency-free and written in a simple imperative style so it
can be mirrored line-for-line by web/engine.js (parity is tested).

Timeline (tick = 1/ticks_per_candle of a candle):
  ticks [0, open_tick)       presale: buy-only at the scheduled curve price
  tick  open_tick            AMM opens with (S-Q tokens, Y native); open check
  ticks (open_tick, N)       AMM: keeper check at tick start, then agents trade
  end                        unsold tokens are worthless (token is single-day)
"""

import math
from .rng import Rng
from .curve import curve_price, vertex_x

DELTA_CAP = 5.0  # cap on |log(price/target)| so a zero price doesn't blow up scores

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

DEFAULTS = {
    # --- curve (winner knobs) ---
    "L": 96,                  # candles per day: 96 / 144 / 288
    "H": 96,                  # curve height in price units (see h_sequence)
    "rho": 1.0,               # shape: 1 parabola, >1 pointy, <1 flat
    "alpha": 0.0,             # skew: <0 peak left, >0 peak right
    "d": 4,                   # AMM opens at candle L/d
    "ticks_per_candle": 4,
    "interpolate": False,     # spec: target steps per candle (uses next candle, like the contract)
    # --- protocol knobs ---
    "S": 1_000_000.0,         # token supply
    "price_unit": 1e-6,       # native per token per unit of H  (peak price = H * price_unit)
    "tau": 0.10,              # deviation tolerance
    "tau_mode": "fixed",      # "fixed" | "dynamic"  (dynamic: tau* = max(tau_min, 1 - T/H))
    "tau_min": 0.0,           # floor for dynamic tau (spec has none -> zero tolerance at peak)
    "lock_mult": 1.0,         # lock band = tau_eff * lock_mult (fees still scale with tau_eff)
    "out_of_band_trade": "lock",  # "lock" (spec) | "revert" (trade that would break band is rejected)
    "keeper": True,           # keeper checks price vs target at the start of every AMM tick
    "end_grace_candles": 0,   # stop lock checks this many candles before the end
    "presale_cap": "none",    # "none" (spec) | "linear": cumulative presale supply released linearly up to Q*
    "floor_clamp": False,     # clamp target to the CPMM floor * (1 + floor_margin)
    "floor_margin": 0.25,
    # --- fees (added on top of the lock) ---
    "base_fee": 0.003,
    "drift_fee_slope": 0.05,  # fee = base + slope * (delta_post / tau_eff)^2
    "max_fee": 0.10,
    "keeper_share": 0.10,     # share of fee pot paid to the keeper that triggers a lock (rest burned)
    "winner_share": 0.90,     # share of fee pot paid to the winner if the pool survives
    "winner_prize": 0.0,      # exogenous prize (knobs + Zora coin value), in native
    "residual_to": "stranded",  # native left in a surviving pool at day end: "stranded" | "winner" | "correctors"
    # --- tournament extensions (not in the spec) ---
    "entry_fee": 0.0,         # native every agent pays into the prize pool up front (lost on lock)
    "prize_split": "winner",  # "winner": one winner takes pot share + prize pool | "pro_rata": split by positive corrective score
    "presale_price": "curve", # "curve" (spec): pay the scheduled price | "uniform": every presale buy pays the presale's average price
    "presale_fail": "burn",   # "burn" (spec) | "refund": if the AMM can't open in band, presale buys and entry fees are returned
    "presale_vest": "none",   # "none" | "peak": presale-bought tokens can't be sold before the curve's peak
    "payout_eligibility": "any",  # "any" | "held_to_peak": prizes/residual only to agents still holding >= half their max bag at the peak
    "bounded_knobs": False,   # clamp winner knobs (rho, alpha, d) to KNOB_BOUNDS
    # --- scoring ---
    "punisher": 2.0,
    "winner_rule": "drift",   # "drift" | "survival" | "corrective"
    # --- agents ---
    "n_followers": 30, "follower_budget": 3.0, "follower_participation": 0.7, "follower_noise": 0.3,
    "n_exiters": 0, "exiter_budget": 3.0, "exiter_presale_frac": 0.8, "exiter_presale_ticks": 4,
    "exiter_lead": 4.0, "exiter_sell_rate": 0.25,
    "n_frontrunners": 0, "frontrunner_budget": 3.0, "frontrunner_threshold": 0.02,
    "n_griefers": 0, "griefer_budget": 1.0, "griefer_start_candle": 0,
    "n_noise": 5, "noise_budget": 1.0, "noise_prob": 0.2, "noise_size": 0.05,
    "n_dust": 0, "dust_size": 1e-6,
    "n_snipers": 0, "sniper_budget": 3.0, "sniper_ticks": 4, "sniper_sell_rate": 0.25,
    "seed": 1,
}

# Knob ranges a winner may pick from when bounded_knobs is on (see notebook section 12).
KNOB_BOUNDS = {"rho": (0.5, 3.0), "alpha": (-0.3, 0.3), "d": (2, 6)}

AGENT_TYPES = ["follower", "exiter", "frontrunner", "griefer", "noise", "dust", "sniper"]


def make_config(**overrides):
    cfg = dict(DEFAULTS)
    for k, v in overrides.items():
        if k not in DEFAULTS:
            raise KeyError(f"unknown config key: {k}")
        cfg[k] = v
    return cfg


# Presets used by the notebook and the web page.
PRESETS = {
    "spec": {},
    "recommended": {
        "interpolate": True,
        "tau_mode": "dynamic",
        "tau_min": 0.05,
        "lock_mult": 2.0,
        "out_of_band_trade": "revert",
        "floor_clamp": True,
        "end_grace_candles": 4,
        "presale_cap": "linear",
        "drift_fee_slope": 0.10,
        "winner_rule": "corrective",
    },
}
# Recommended fixes + incentive changes: uniform presale price, an entry-fee prize pool
# split by corrective score, presale vesting to the peak, payouts only to holders,
# bounded knobs. Self-funded: no external prize.
PRESETS["tournament"] = {
    **PRESETS["recommended"],
    "residual_to": "correctors",
    "presale_price": "uniform",
    "entry_fee": 0.25,
    "prize_split": "pro_rata",
    "presale_vest": "peak",
    "presale_fail": "refund",
    "payout_eligibility": "held_to_peak",
    "bounded_knobs": True,
}


def preset(name, **overrides):
    cfg = make_config(**PRESETS[name])
    for k, v in overrides.items():
        if k not in DEFAULTS:
            raise KeyError(f"unknown config key: {k}")
        cfg[k] = v
    return cfg


# ---------------------------------------------------------------------------
# Simulation
# ---------------------------------------------------------------------------


class Sim:
    def __init__(self, cfg):
        if cfg["bounded_knobs"]:
            cfg = dict(cfg)
            for k, (lo, hi) in KNOB_BOUNDS.items():
                if cfg[k] < lo:
                    cfg[k] = lo
                if cfg[k] > hi:
                    cfg[k] = hi
        self.cfg = cfg
        c = cfg
        self.rng = Rng(c["seed"])
        self.tpc = c["ticks_per_candle"]
        self.N = c["L"] * self.tpc
        self.open_tick = math.ceil(c["L"] / c["d"] * self.tpc)
        self.H_price = c["H"] * c["price_unit"]
        self.vertex_x = vertex_x(c["L"], c["alpha"])
        self.check_until = self.N - c["end_grace_candles"] * self.tpc
        self.peak_tick = math.ceil(self.vertex_x * self.tpc) - 1
        if self.peak_tick < 0:
            self.peak_tick = 0

        # raw scheduled targets per tick (+1 for lookahead past the end)
        self.raw_target = [self._raw_target(i) for i in range(self.N + 1)]
        # Q*: presale fraction that makes Y/(S-Q) == P(D) when supply is released evenly
        pbar = 0.0
        for j in range(self.open_tick):
            pbar += self.raw_target[j]
        pbar /= self.open_tick
        pd = self.raw_target[self.open_tick]
        self.q_star = pd / (pbar + pd)
        self.presale_avg = pbar

        # presale state
        self.Q = 0.0
        self.Y = 0.0
        # AMM state
        self.amm_open = False
        self.X = 0.0
        self.Yn = 0.0
        self.k = 0.0
        self.floor_price = 0.0
        self.pot = 0.0
        # outcome
        self.locked = False
        self.lock_tick = None
        self.lock_reason = None
        self.lock_agent = None
        self.burned = 0.0
        self.keeper_paid = 0.0
        self.protocol_paid = 0.0
        self.residual_paid = 0.0
        self.residual_pool = 0.0  # native left in a surviving pool at day end (stranded; treated as protocol's)
        self.reverts = 0
        self.prize_pool = 0.0
        self.prize_paid = 0.0
        self.prize_rollover = 0.0
        self.tick = 0
        self.followers_left = 0

        self.agents = []
        self._make_agents()

        self.trades = []
        self.series = {k: [] for k in (
            "tick", "target", "price", "band_lo", "band_hi", "pot", "lock_cost_up", "phase")}

    # ----- targets & bands -------------------------------------------------
    def _raw_target(self, i):
        c = self.cfg
        x = (i + 1) / self.tpc if c["interpolate"] else (i // self.tpc) + 1
        return curve_price(x, c["L"], c["H"], c["rho"], c["alpha"]) * c["price_unit"]

    def target(self, i):
        t = self.raw_target[i]
        if self.cfg["floor_clamp"] and self.amm_open:
            f = self.floor_price * (1 + self.cfg["floor_margin"])
            if t < f:
                t = f
        return t

    def tau_eff(self, T):
        c = self.cfg
        if c["tau_mode"] == "dynamic":
            tau = 1 - T / self.H_price
            if tau < c["tau_min"]:
                tau = c["tau_min"]
        else:
            tau = c["tau"]
        if tau > 0.99:
            tau = 0.99
        return tau

    def lock_tau(self, T):
        t = self.tau_eff(T) * self.cfg["lock_mult"]
        return 0.99 if t > 0.99 else t

    def delta(self, price, T):
        """Signed log deviation, capped."""
        if price <= 0 or T <= 0:
            return -DELTA_CAP if price < T else DELTA_CAP
        d = math.log(price) - math.log(T)
        if d > DELTA_CAP:
            return DELTA_CAP
        if d < -DELTA_CAP:
            return -DELTA_CAP
        return d

    def in_band(self, price, T):
        if self.tick >= self.check_until:
            return True
        lt = self.lock_tau(T)
        d = self.delta(price, T)
        return math.log(1 - lt) <= d <= math.log(1 + lt)

    def fee_rate(self, abs_delta_post, T):
        c = self.cfg
        x = abs_delta_post / self.tau_eff(T)
        r = c["base_fee"] + c["drift_fee_slope"] * x * x
        return c["max_fee"] if r > c["max_fee"] else r

    def price(self):
        return self.Yn / self.X if self.X > 0 else 0.0

    # ----- agents -----------------------------------------------------------
    def _make_agents(self):
        c = self.cfg
        spec = [
            ("follower", c["n_followers"], c["follower_budget"]),
            ("exiter", c["n_exiters"], c["exiter_budget"]),
            ("frontrunner", c["n_frontrunners"], c["frontrunner_budget"]),
            ("griefer", c["n_griefers"], c["griefer_budget"]),
            ("noise", c["n_noise"], c["noise_budget"]),
            ("dust", c["n_dust"], c["dust_size"] * 1000),
            ("sniper", c["n_snipers"], c["sniper_budget"]),
        ]
        for typ, n, budget in spec:
            for _ in range(n):
                self.agents.append({
                    "id": len(self.agents), "type": typ, "budget": budget,
                    "native": budget, "tokens": 0.0, "bag": 0.0, "pos": 0.0,
                    "amm_trades": 0, "volume": 0.0, "fees": 0.0,
                    "drift": 0.0, "survival": 0.0, "corrective": 0.0, "prize": 0.0,
                    "vested": 0.0, "max_tokens": 0.0, "eligible": True,
                    "presale_spent": 0.0, "entry_paid": 0.0,
                })
        fee = c["entry_fee"]
        for a in self.agents:
            paid = fee if fee < a["native"] else a["native"]
            a["native"] -= paid
            a["entry_paid"] = paid
            self.prize_pool += paid
        self.prize_pool += c["winner_prize"]

    # ----- trading primitives ---------------------------------------------
    def presale_price(self, i):
        return self.presale_avg if self.cfg["presale_price"] == "uniform" else self.raw_target[i]

    def presale_buy(self, a, native):
        if native <= 1e-15:
            return
        if native > a["native"]:
            native = a["native"]
        p = self.presale_price(self.tick)
        tokens = native / p
        left = self.cfg["S"] - self.Q
        if self.cfg["presale_cap"] == "linear":
            released = self.q_star * self.cfg["S"] * (self.tick + 1) / self.open_tick
            if released - self.Q < left:
                left = released - self.Q
        if tokens > left:
            tokens = left
            native = tokens * p
        if tokens <= 0:
            return
        a["native"] -= native
        a["tokens"] += tokens
        self.Q += tokens
        self.Y += native
        a["volume"] += native
        a["vested"] += tokens
        a["presale_spent"] += native
        if a["tokens"] > a["max_tokens"]:
            a["max_tokens"] = a["tokens"]
        self.trades.append((self.tick, a["id"], 1, native, tokens, p, p, 0.0, 0.0, 0.0))

    def amm_buy(self, a, native):
        if native > a["native"]:
            native = a["native"]
        if native <= 1e-15:
            return False
        T = self.target(self.tick)
        p0 = self.price()
        post_est = (self.Yn + native) * (self.Yn + native) / self.k
        f = self.fee_rate(abs(self.delta(post_est, T)), T)
        fee = native * f
        net = native - fee
        new_Yn = self.Yn + net
        new_X = self.k / new_Yn
        return self._commit(a, 1, native, self.X - new_X, fee, new_X, new_Yn, p0, T)

    def sellable(self, a):
        if self.cfg["presale_vest"] == "peak" and self.tick < self.peak_tick:
            free = a["tokens"] - a["vested"]
            return free if free > 0 else 0.0
        return a["tokens"]

    def amm_sell(self, a, tokens):
        cap = self.sellable(a)
        if tokens > cap:
            tokens = cap
        if tokens <= 1e-12:
            return False
        T = self.target(self.tick)
        p0 = self.price()
        new_X = self.X + tokens
        new_Yn = self.k / new_X
        out = self.Yn - new_Yn
        f = self.fee_rate(abs(self.delta(new_Yn / new_X, T)), T)
        fee = out * f
        return self._commit(a, -1, out - fee, tokens, fee, new_X, new_Yn, p0, T)

    def _commit(self, a, side, native, tokens, fee, new_X, new_Yn, p0, T):
        p1 = new_Yn / new_X
        ok = self.in_band(p1, T)
        if not ok and self.cfg["out_of_band_trade"] == "revert":
            self.reverts += 1
            return False
        # execute
        if side == 1:
            a["native"] -= native
            a["tokens"] += tokens
        else:
            a["native"] += native
            a["tokens"] -= tokens
        self.X, self.Yn = new_X, new_Yn
        self.pot += fee
        vol = native + (fee if side == -1 else 0.0)  # gross native volume
        d0 = abs(self.delta(p0, T))
        d1 = abs(self.delta(p1, T))
        tau = self.tau_eff(T)
        pp = self.cfg["punisher"]
        a["amm_trades"] += 1
        a["volume"] += vol
        a["fees"] += fee
        a["drift"] += vol * math.pow(d1, pp)
        ratio = math.pow(d1 / tau, pp)
        if ratio > 0.999999:
            ratio = 0.999999
        a["survival"] += -vol * math.log(1 - ratio)
        a["corrective"] += d0 - d1
        if self.tick < self.peak_tick and a["tokens"] > a["max_tokens"]:
            a["max_tokens"] = a["tokens"]
        self.trades.append((self.tick, a["id"], side, native, tokens, p0, p1, d0, d1, fee))
        if not ok:
            self._lock("trade_" + ("high" if p1 > T else "low"), a["id"])
        return True

    def _lock(self, reason, agent_id=None):
        self.locked = True
        self.lock_tick = self.tick
        self.lock_reason = reason
        self.lock_agent = agent_id
        if reason.startswith("keeper"):
            self.keeper_paid = self.pot * self.cfg["keeper_share"]
        if reason.startswith("presale") and self.cfg["presale_fail"] == "refund":
            for a in self.agents:
                a["native"] += a["presale_spent"] + a["entry_paid"]
                a["tokens"] = 0.0
                self.prize_pool -= a["entry_paid"]
            self.Yn = 0.0
        self.burned = self.Yn + self.pot - self.keeper_paid
        self.Yn = 0.0
        self.pot = 0.0
        self.prize_rollover = self.prize_pool  # not paid out; carried to the next day (lost to these players)
        self.prize_pool = 0.0

    # ----- agent policies --------------------------------------------------
    def act(self, a):
        typ = a["type"]
        if typ == "follower":
            self.act_follower(a)
        elif typ == "exiter":
            self.act_exiter(a)
        elif typ == "frontrunner":
            self.act_frontrunner(a)
        elif typ == "griefer":
            self.act_griefer(a)
        elif typ == "noise":
            self.act_noise(a)
        elif typ == "dust":
            self.act_dust(a)
        elif typ == "sniper":
            self.act_sniper(a)

    def act_follower(self, a):
        c = self.cfg
        u_part = self.rng.next()
        u_noise = self.rng.next()
        rem = self.followers_left * c["follower_participation"]
        self.followers_left -= 1
        if u_part >= c["follower_participation"]:
            return
        if rem < 1:
            rem = 1
        mult = 1 + c["follower_noise"] * (2 * u_noise - 1)
        if not self.amm_open:
            # plan the presale so that Y/(S-Q) hits P(D) at open
            r = self.open_tick - self.tick
            pbar = 0.0
            for j in range(self.tick, self.open_tick):  # plain loop: parity with JS (sum() is compensated)
                pbar += self.presale_price(j)
            pbar /= r
            pd = self.raw_target[self.open_tick]
            dq = (pd * (self.cfg["S"] - self.Q) - self.Y) / (pbar + pd)
            if dq <= 0:
                return
            # spread the remaining token requirement evenly over remaining presale ticks
            self.presale_buy(a, dq / r / rem * mult * self.presale_price(self.tick))
            return
        T0 = self.target(self.tick)
        T1 = self.target(self.tick + 1) if self.tick + 1 < self.N else T0
        aim = math.sqrt(T0 * T1)
        if aim <= 0:  # target hit zero (last stepped candle): dump everything
            self.amm_sell(a, a["tokens"])
            return
        dn = math.sqrt(self.k * aim) - self.Yn
        if dn > 0:
            self.amm_buy(a, dn / rem * mult)
        else:
            dx = math.sqrt(self.k / aim) - self.X
            self.amm_sell(a, dx / rem * mult)

    def act_exiter(self, a):
        c = self.cfg
        if not self.amm_open:
            if self.tick < c["exiter_presale_ticks"]:
                self.presale_buy(a, a["budget"] * c["exiter_presale_frac"] / c["exiter_presale_ticks"])
            a["bag"] = a["tokens"]
            return
        if (self.tick + 1) / self.tpc >= self.vertex_x - c["exiter_lead"]:
            self.amm_sell(a, a["bag"] * c["exiter_sell_rate"])

    def act_frontrunner(self, a):
        c = self.cfg
        if not self.amm_open:
            return
        if a["pos"] > 0:
            before = a["tokens"]
            self.amm_sell(a, a["pos"])
            a["pos"] -= before - a["tokens"]
            if a["pos"] < 1e-9:
                a["pos"] = 0.0
            return
        if self.tick + 1 >= self.N:
            return
        T0 = self.target(self.tick)
        T1 = self.target(self.tick + 1)
        if T0 <= 0 or T1 / T0 - 1 < c["frontrunner_threshold"]:
            return
        # buy up to (just inside) the current upper band
        cap = math.sqrt(self.k * T0 * (1 + self.lock_tau(T0)) * 0.98) - self.Yn
        if cap <= 0:
            return
        before = a["tokens"]
        self.amm_buy(a, cap if cap < a["native"] else a["native"])
        a["pos"] += a["tokens"] - before

    def act_griefer(self, a):
        c = self.cfg
        if not self.amm_open or self.tick < c["griefer_start_candle"] * self.tpc:
            return
        if self.tick >= self.check_until:
            return
        need = self.lock_cost_up()
        gross = need * 1.05 / (1 - c["max_fee"])
        if gross <= a["native"]:
            self.amm_buy(a, gross)

    def act_noise(self, a):
        c = self.cfg
        u_go = self.rng.next()
        u_side = self.rng.next()
        u_size = self.rng.next()
        if u_go >= c["noise_prob"]:
            return
        if not self.amm_open:
            return
        if u_side < 0.5:
            self.amm_buy(a, u_size * c["noise_size"] * a["budget"])
        else:
            self.amm_sell(a, u_size * c["noise_size"] * a["tokens"])

    def act_sniper(self, a):
        """Buys its whole budget in the first presale ticks (cheapest prices), then
        sells as soon as the AMM opens."""
        c = self.cfg
        if not self.amm_open:
            if self.tick < c["sniper_ticks"]:
                self.presale_buy(a, a["budget"] / c["sniper_ticks"])
            a["bag"] = a["tokens"]
            return
        self.amm_sell(a, a["bag"] * c["sniper_sell_rate"])

    def act_dust(self, a):
        if not self.amm_open:
            return
        T = self.target(self.tick)
        if abs(self.delta(self.price(), T)) > self.tau_eff(T) / 2:
            return
        if a["tokens"] > 0:
            self.amm_sell(a, a["tokens"])
        else:
            self.amm_buy(a, self.cfg["dust_size"])

    # ----- metrics ----------------------------------------------------------
    def lock_cost_up(self):
        """Native needed (pre-fee) to push the price above the lock band right now."""
        T = self.target(self.tick)
        hi = T * (1 + self.lock_tau(T))
        need = math.sqrt(self.k * hi) - self.Yn
        return need if need > 0 else 0.0

    # ----- main loop --------------------------------------------------------
    def open_amm(self):
        c = self.cfg
        self.amm_open = True
        self.X = c["S"] - self.Q
        self.Yn = self.Y
        self.k = self.X * self.Yn
        self.floor_price = self.k / (c["S"] * c["S"])
        T = self.target(self.tick)
        p = self.price()
        if self.X <= 0 or self.Yn <= 0 or not self.in_band(p, T):
            self._lock("presale_" + ("high" if p > T else "low"))

    def record(self):
        s = self.series
        T = self.target(self.tick)
        lt = self.lock_tau(T)
        s["tick"].append(self.tick)
        s["target"].append(T)
        if self.amm_open:
            s["price"].append(self.price() if not self.locked else float("nan"))
            active = not self.locked and self.tick < self.check_until
            s["lock_cost_up"].append(self.lock_cost_up() if active else float("nan"))
            s["phase"].append("amm")
        else:
            implied = self.Y / (self.cfg["S"] - self.Q) if self.Q < self.cfg["S"] else float("nan")
            s["price"].append(implied)
            s["lock_cost_up"].append(float("nan"))
            s["phase"].append("presale")
        s["band_lo"].append(T * (1 - lt))
        s["band_hi"].append(T * (1 + lt))
        s["pot"].append(self.pot)

    def run(self):
        order = list(range(len(self.agents)))
        n_followers = self.cfg["n_followers"]
        for i in range(self.N):
            self.tick = i
            if i == self.peak_tick:
                for a in self.agents:
                    a["eligible"] = a["max_tokens"] <= 0 or a["tokens"] >= 0.5 * a["max_tokens"]
            if i == self.open_tick:
                self.open_amm()
            elif self.amm_open and self.cfg["keeper"]:
                T = self.target(i)
                if not self.in_band(self.price(), T):
                    p = self.price()
                    self._lock("keeper_" + ("high" if p > T else "low"))
            if self.locked:
                self.record()
                break
            self.rng.shuffle(order)
            self.followers_left = n_followers
            for idx in order:
                self.act(self.agents[idx])
                if self.locked:
                    break
            self.record()
            if self.locked:
                break
        self.settle()
        return self

    def is_eligible(self, a):
        return self.cfg["payout_eligibility"] == "any" or a["eligible"]

    def pay_pro_rata(self, amount):
        """Split amount by positive corrective score among eligible agents. Returns amount paid."""
        tot = 0.0
        for a in self.agents:
            if a["corrective"] > 0 and self.is_eligible(a):
                tot += a["corrective"]
        if tot <= 0:
            return 0.0
        for a in self.agents:
            if a["corrective"] > 0 and self.is_eligible(a):
                share = amount * a["corrective"] / tot
                a["native"] += share
                a["prize"] += share
        return amount

    def settle(self):
        c = self.cfg
        if self.locked:
            return
        # pool survives: unsold tokens are worthless
        self.residual_pool = self.Yn
        self.Yn = 0.0
        self.winners = self.compute_winners()
        w = self.winners[c["winner_rule"]]
        if c["residual_to"] == "correctors":
            # pro-rata to positive corrective score (rewards pulling price back to the curve)
            self.residual_paid = self.pay_pro_rata(self.residual_pool)
        elif c["residual_to"] == "winner" and w is not None:
            a = self.agents[w]
            a["native"] += self.residual_pool
            a["prize"] += self.residual_pool
            self.residual_paid = self.residual_pool
        # fee pot share + prize pool
        award = self.pot * c["winner_share"] + self.prize_pool
        paid = 0.0
        if c["prize_split"] == "pro_rata":
            paid = self.pay_pro_rata(award)
        elif w is not None:
            self.agents[w]["prize"] += award
            self.agents[w]["native"] += award
            paid = award
        if paid > 0:
            self.protocol_paid = self.pot * (1 - c["winner_share"])
            self.prize_paid = self.prize_pool
        else:
            self.protocol_paid = self.pot
            self.prize_rollover = self.prize_pool
        self.prize_pool = 0.0
        self.pot = 0.0

    def compute_winners(self):
        best = {"drift": None, "survival": None, "corrective": None}
        for a in self.agents:
            if a["amm_trades"] == 0 or not self.is_eligible(a):
                continue
            for rule in ("drift", "survival"):
                b = best[rule]
                if b is None or a[rule] < self.agents[b][rule]:
                    best[rule] = a["id"]
            b = best["corrective"]
            if b is None or a["corrective"] > self.agents[b]["corrective"]:
                best["corrective"] = a["id"]
        return best

    # ----- summary ----------------------------------------------------------
    def summary(self):
        winners = getattr(self, "winners", None) or self.compute_winners()
        pnl_by_type = {}
        count_by_type = {}
        for a in self.agents:
            pnl = a["native"] - a["budget"]
            pnl_by_type[a["type"]] = pnl_by_type.get(a["type"], 0.0) + pnl
            count_by_type[a["type"]] = count_by_type.get(a["type"], 0) + 1
        costs = [x for x in self.series["lock_cost_up"] if x == x]
        return {
            "locked": self.locked,
            "lock_reason": self.lock_reason,
            "lock_candle": None if self.lock_tick is None else self.lock_tick / self.tpc,
            "lock_frac": None if self.lock_tick is None else self.lock_tick / self.N,
            "presale_Q_frac": self.Q / self.cfg["S"],
            "presale_Y": self.Y,
            "burned": self.burned,
            "keeper_paid": self.keeper_paid,
            "protocol_paid": self.protocol_paid,
            "residual_pool": self.residual_pool,
            "residual_paid": self.residual_paid,
            "prize_paid": self.prize_paid,
            "prize_rollover": self.prize_rollover,
            "n_eligible": sum(1 for a in self.agents if self.is_eligible(a)),
            "unsold_tokens_frac": sum(a["tokens"] for a in self.agents) / self.cfg["S"],
            "fees": sum(a["fees"] for a in self.agents),
            "reverts": self.reverts,
            "n_trades": len(self.trades),
            "min_lock_cost": min(costs) if costs else None,
            "pnl_by_type": pnl_by_type,
            "count_by_type": count_by_type,
            "winner_type": {r: (None if w is None else self.agents[w]["type"]) for r, w in winners.items()},
            "winner_id": winners,
        }


def run(cfg=None, **overrides):
    cfg = make_config(**overrides) if cfg is None else {**cfg, **overrides}
    return Sim(cfg).run()
