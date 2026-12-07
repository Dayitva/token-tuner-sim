"""Generates notebooks/analysis.ipynb. Run:  .venv/bin/python notebooks/build_notebook.py
then execute it with:  .venv/bin/jupyter nbconvert --to notebook --execute --inplace notebooks/analysis.ipynb
"""
import nbformat as nbf
from pathlib import Path

cells = []
md = lambda s: cells.append(nbf.v4.new_markdown_cell(s.strip()))
code = lambda s: cells.append(nbf.v4.new_code_cell(s.strip()))

md(r"""
# Token Tuner: mechanism viability analysis

Agent-based simulation of the mechanism in
[discussion #2](https://github.com/thisispalash/tits-dot-fun/discussions/2). Each run is one pool-day.
The engine (`tokentuner/engine.py`) matches the browser simulator (`web/index.html`) exactly: the same
seed and config produce the same run.

**Assumptions (from the Q&A, plus defaults I chose):**

| Topic | Assumption |
|---|---|
| Lock | Pool native and pool tokens are burned. Held tokens become worthless. A keeper that triggers a lock gets a share of the fee pot; the rest is burned. |
| Checks | On every trade (post-trade price) **and** by a keeper at the start of every tick |
| Token | New each day. Unsold tokens are worth 0 at day end, so holders must dump back. |
| Fees | Added **on top of** the lock: `fee = base + slope·(δ/τ)²`, capped. Paid into a pot. |
| Presale | Buy-only at the scheduled curve price. AMM opens at `L/d` with `(S−Q, Y)`. Open check: `Y/(S−Q)` vs `P(D)`. |
| Stepped target | Spec/contract uses the *next* candle's value, constant within a candle |
| Scoring | Drift and survival (spec) are computed over AMM trades (presale trades are on-curve by construction). Only agents with ≥1 AMM trade can win. |
| Scale | `S = 1M` tokens, `H = 96`, 1 curve unit = 1e-6 native, so peak market cap ≈ 96 native. 30 followers × 3 native, plus 5 noise traders × 1. |
""")

code(r"""
import sys, math
sys.path.insert(0, "..")
import matplotlib.pyplot as plt
import numpy as np
import tokentuner as tt
from tokentuner.curve import curve_price, h_sequence, required_presale_fraction
from tokentuner.experiments import monte_carlo, ABLATION

# palette shared with the web page (categorical slots in fixed order; color follows agent type)
C = {"follower": "#2a78d6", "exiter": "#eb6834", "frontrunner": "#1baf7a", "griefer": "#eda100",
     "noise": "#e87ba4", "dust": "#008300", "sniper": "#6250d6"}
INK, INK2, MUTED, GRID = "#0b0b0b", "#52514e", "#898781", "#e1e0d9"
GOOD, CRIT = "#0ca30c", "#d03b3b"
plt.rcParams.update({
    "figure.dpi": 110, "figure.facecolor": "#fcfcfb", "axes.facecolor": "#fcfcfb",
    "axes.edgecolor": "#c3c2b7", "axes.labelcolor": INK2, "axes.titlecolor": INK, "axes.titleweight": "bold",
    "axes.titlesize": 11, "axes.titlelocation": "left", "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "xtick.color": MUTED, "ytick.color": MUTED,
    "font.size": 9.5, "legend.frameon": False, "lines.linewidth": 2,
})
SEEDS = 30
""")

md(r"""
## 1. The curve

The Beta-kernel normalisation is correct: the peak is exactly `H` at `x = (1+α)L/2` for every `(ρ, α)`.
Small ρ gives a flat, semicircle-like top with near-vertical walls. Large ρ gives a narrow bell.
""")

code(r"""
fig, axes = plt.subplots(1, 2, figsize=(11, 3.4))
x = np.linspace(0, 96, 400)
for rho, col in [(1/3, "#2a78d6"), (1, "#eb6834"), (3, "#1baf7a")]:
    axes[0].plot(x, [curve_price(v, 96, 1, rho, 0) for v in x], color=col, label=f"ρ = {rho:.2g}")
axes[0].set_title("Shape ρ (α = 0)"); axes[0].set_xlabel("candle"); axes[0].legend()
for a, col in [(-1/3, "#2a78d6"), (0, "#eb6834"), (1/3, "#1baf7a")]:
    axes[1].plot(x, [curve_price(v, 96, 1, 1, a) for v in x], color=col, label=f"α = {a:+.2g}")
axes[1].set_title("Skew α (ρ = 1)"); axes[1].set_xlabel("candle"); axes[1].legend()
for ax in axes: ax.set_ylabel("price / H")
plt.tight_layout()

print("H sequence  H_n = floor(L·sqrt(H_{n-1})):")
for L in (96, 144, 288):
    print(f"  L={L:3d}  H0=0 -> {h_sequence(L, 0, 4)}   H0=1 -> {h_sequence(L, 1, 8)}  (fixed point L² = {L*L})")
""")

md(r"""
**H is not "slightly higher each week".** It jumps by orders of magnitude, then levels off just under `L²`.
`H₀ = 0` (epoch 0) stays at 0 forever. And because the winner picks `L`, the winner also changes the price
scale by up to 9×.

## 2. Analytic constraints (no agents needed)

**Presale threshold.** Presale buyers pay the scheduled price, which is rising up to `D`. So
`Y/(S−Q) = P(D)` can only hold if more than half of the supply is sold before the AMM opens:
""")

code(r"""
rhos = [1/5, 1/3, 1/2, 1, 2, 3, 5]
ds = [2, 3, 4, 6, 8]
M = np.array([[required_presale_fraction(96, 1, r, 0, d) for d in ds] for r in rhos])
fig, ax = plt.subplots(figsize=(6, 3.6))
im = ax.imshow(M, cmap="Blues", vmin=0.4, vmax=0.85, aspect="auto")
ax.set_xticks(range(len(ds)), [f"d={d}" for d in ds]); ax.set_yticks(range(len(rhos)), [f"ρ={r:.2g}" for r in rhos])
ax.grid(False)
for i in range(len(rhos)):
    for j in range(len(ds)):
        ax.text(j, i, f"{M[i,j]:.0%}", ha="center", va="center", color="white" if M[i,j] > 0.68 else INK, fontsize=9)
ax.set_title("Share of supply that must sell in the presale (α = 0)")
plt.colorbar(im, ax=ax, shrink=0.8); plt.tight_layout()
""")

md(r"""
**Unreachable tail.** In a constant-product pool the lowest reachable price is reached when *every* token
sold in the presale has been sold back: `k/S²`. Once the curve target drops below that, no sequence of
trades can follow it. Followers alone can't fix this:
""")

code(r"""
for d in (2, 4, 8):
    s = tt.Sim(tt.make_config(d=d)); s.run()
    floor = s.k / s.cfg["S"]**2 if s.k else float("nan")
    first = next((i / s.tpc for i in range(s.open_tick, s.N) if s.raw_target[i] < floor), None)
    print(f"d={d}: floor = {floor / s.H_price:.1%} of peak; the target falls below it from candle {first}")
""")

md(r"""
## 3. The spec as written

Honest followers and a few noise traders only: no adversaries.
""")

code(r"""
def plot_run(sim, title, ax):
    s = sim.series; u = sim.cfg["price_unit"]; tpc = sim.tpc
    x = (np.array(s["tick"]) + 1) / tpc
    amm = np.array([p == "amm" for p in s["phase"]])
    ax.axvspan(0, sim.open_tick / tpc, color="#000", alpha=0.035, lw=0)
    ax.fill_between(x[amm], np.array(s["band_lo"])[amm] / u, np.array(s["band_hi"])[amm] / u, color="#2a78d6", alpha=0.15, lw=0, label="lock band")
    ax.plot(x, np.array(s["target"]) / u, color=INK2, lw=1.4, ls="--", label="target")
    ax.plot(x, np.array(s["price"]) / u, color="#2a78d6", lw=2, label="price")
    if sim.locked:
        ax.axvline(sim.lock_tick / tpc, color=CRIT, lw=1.4)
        ax.text(sim.lock_tick / tpc, ax.get_ylim()[1] * 0.95, f" locked: {sim.lock_reason}", color=CRIT, fontsize=8.5, ha="right" if sim.lock_tick > sim.N * 0.6 else "left")
    ax.set_title(title); ax.set_xlabel("candle"); ax.set_ylabel("price (curve units)")
    ax.set_ylim(0, sim.cfg["H"] * 1.4)

fig, axes = plt.subplots(1, 2, figsize=(12, 3.6))
plot_run(tt.Sim(tt.make_config(seed=3)).run(), "Spec as written (seed 3)", axes[0])
plot_run(tt.Sim(tt.preset("recommended", seed=3)).run(), "Recommended fixes (seed 3)", axes[1])
axes[0].legend(loc="upper left", bbox_to_anchor=(0.0, 0.93)); plt.tight_layout()
""")

md(r"""
## 4. Which fixes matter? (ablation)

Starting from the spec, add one fix at a time and measure the lock rate across seeds. The proposed
`τ* = 1 − y/H` without a floor is included for comparison.
""")

code(r"""
rows = list(ABLATION) + [("spec + τ* (no floor)", {"tau_mode": "dynamic", "tau_min": 0.0}),
                         ("spec + stop checks 8 candles early", {"end_grace_candles": 8})]
abl = []
for name, ov in rows:
    mc = monte_carlo(tt.make_config(**ov), SEEDS)
    abl.append((name, mc["lock_rate"], dict(mc["lock_reasons"])))
    print(f"{name:36s} lock rate {mc['lock_rate']:5.0%}   reasons {dict(mc['lock_reasons'])}")
fig, ax = plt.subplots(figsize=(8, 3.4))
names = [a[0] for a in abl][::-1]; vals = [a[1] for a in abl][::-1]
ax.barh(names, vals, color=[CRIT if v > 0.5 else ("#eda100" if v > 0 else GOOD) for v in vals], height=0.6)
for i, v in enumerate(vals): ax.text(v + 0.01, i, f"{v:.0%}", va="center", color=INK, fontsize=9)
ax.set_xlim(0, 1.12); ax.set_title("Lock rate, honest players only"); ax.grid(axis="y", visible=False); plt.tight_layout()
""")

md(r"""
## 5. Presale sniping

At the scheduled price, the first candle costs about 4% of peak (stepped) or about 1% (continuous). One wallet
with a few native can buy most or all of the supply and corner the token. A **linear supply release**
(at most `Q*·S·(t+1)/T_open` tokens sold by tick t) rations the cheap tokens.
""")

code(r"""
base = tt.preset("recommended")
res = {}
for cap in ("none", "linear"):
    for n in (0, 1, 3):
        mc = monte_carlo({**base, "presale_cap": cap, "n_snipers": n}, 20)
        res[(cap, n)] = mc
        p = mc["mean_pnl_per_agent"]
        sp = f"{p['sniper']:+.2f}" if "sniper" in p else "  — "
        print(f"presale_cap={cap:6s} snipers={n}: lock {mc['lock_rate']:4.0%} {str(dict(mc['lock_reasons'])):22s} "
              f"sniper pnl/agent {sp}   follower {p['follower']:+.2f}")
""")

md(r"""
## 6. Defection: what if some players are rational?

Exiters buy early in the presale and sell before the peak. We swap followers for exiters (30 agents in
total) under the recommended rules.
""")

code(r"""
ns = [0, 5, 10, 15, 20, 25]
def defect_sweep(extra):
    out = []
    for n in ns:
        mc = monte_carlo({**tt.preset("recommended"), **extra, "n_exiters": n, "n_followers": 30 - n}, 20)
        out.append(mc)
    return out
stranded = defect_sweep({})
fig, axes = plt.subplots(1, 2, figsize=(11, 3.4))
axes[0].plot(ns, [m["mean_pnl_per_agent"]["follower"] for m in stranded], "o-", color=C["follower"], label="follower")
axes[0].plot(ns[1:], [m["mean_pnl_per_agent"]["exiter"] for m in stranded[1:]], "o-", color=C["exiter"], label="exiter")
axes[0].axhline(0, color="#c3c2b7", lw=1); axes[0].set_xlabel("number of exiters (of 30)"); axes[0].set_ylabel("PnL per agent (native)")
axes[0].set_title("Leftover pool native stranded (spec is silent)"); axes[0].legend()
axes[1].plot(ns, [m["lock_rate"] for m in stranded], "o-", color=INK2)
axes[1].set_ylim(-0.05, 1.05); axes[1].set_xlabel("number of exiters (of 30)"); axes[1].set_title("Lock rate"); plt.tight_layout()
""")

md(r"""
### Where does the followers' money go?

Native in = native out. Followers' and noise traders' losses are exactly the native **left in the pool at
day end**. The price can't reach zero, and nobody has a claim on what remains. Who gets that leftover is
the largest incentive lever in the design.
""")

code(r"""
mc = monte_carlo(tt.preset("recommended"), SEEDS)
r = mc["runs"]; m = lambda k: np.mean([x[k] for x in r])
print(f"presale raised {m('presale_Y'):.2f} | leftover native in pool {m('residual_pool'):.2f} "
      f"({m('residual_pool')/m('presale_Y'):.0%} of raise) | follower+noise PnL "
      f"{np.mean([x['pnl_by_type']['follower'] + x['pnl_by_type']['noise'] for x in r]):.2f} | fees {m('fees'):.3f}")

fig, ax = plt.subplots(figsize=(8, 3.4))
for dest, ls in [("stranded", ":"), ("winner", "--"), ("correctors", "-")]:
    sw = stranded if dest == "stranded" else defect_sweep({"residual_to": dest})
    ax.plot(ns, [x["mean_pnl_per_agent"]["follower"] for x in sw], ls, marker="o", color=C["follower"], label=f"follower · leftover → {dest}")
    if dest == "correctors":
        ax.plot(ns[1:], [x["mean_pnl_per_agent"]["exiter"] for x in sw[1:]], ls, marker="o", color=C["exiter"], label="exiter (any destination)")
ax.axhline(0, color="#c3c2b7", lw=1); ax.set_xlabel("number of exiters (of 30)"); ax.set_ylabel("PnL per agent")
ax.set_title("Paying the leftover to players makes following worthwhile, but defection still pays more")
ax.legend(fontsize=8.5); plt.tight_layout()
""")

md(r"""
## 7. Griefing

Under the spec, an out-of-band trade **locks and burns** the pool. So a griefer only has to buy enough to
push the price past the upper band. That cost is a roughly fixed fraction of the capital raised, at every
scale. With **revert** semantics, the same trade is simply rejected.
""")

code(r"""
print("Minimum cost to force a lock over the day (lock semantics, stop checks 8 candles early):")
for scale in (0.25, 1, 4, 16):
    c = tt.make_config(end_grace_candles=8, follower_budget=3*scale, noise_budget=scale, price_unit=1e-6*scale)
    mc = monte_carlo(c, 10)
    Y = np.mean(mc["presale_Q"]) and np.mean([x["presale_Y"] for x in mc["runs"]])
    print(f"  scale ×{scale:<5} raised {Y:7.1f} native   min lock cost {np.mean(mc['min_lock_cost']):6.3f} ({np.mean(mc['min_lock_cost'])/Y:.1%} of raise)")

budgets = [0.1, 0.25, 0.5, 1, 2]
fig, ax = plt.subplots(figsize=(7, 3.2))
for name, cfg, col in [("spec semantics (lock on trade)", tt.make_config(end_grace_candles=8), CRIT),
                       ("recommended (revert)", tt.preset("recommended"), GOOD)]:
    ax.plot(budgets, [monte_carlo({**cfg, "n_griefers": 1, "griefer_budget": b}, 15)["lock_rate"] for b in budgets], "o-", color=col, label=name)
ax.set_xscale("log"); ax.set_xticks(budgets, [str(b) for b in budgets]); ax.set_xlabel("griefer budget (native)")
ax.set_ylabel("lock rate"); ax.set_title("One griefer vs. a pool that raised ~17–26 native"); ax.legend(); plt.tight_layout()
""")

md(r"""
## 8. Scoring: who actually wins?

Add 2 dust bots, 2 front-runners and 5 exiters, then count which agent type wins under each rule.
""")

code(r"""
mix = {"n_dust": 2, "n_frontrunners": 2, "n_exiters": 5, "n_followers": 25}
for name, cfg in [("recommended rules", tt.preset("recommended", **mix)),
                  ("spec scoring rules + minimal fixes (grace, revert, linear presale)",
                   tt.make_config(end_grace_candles=8, out_of_band_trade="revert", presale_cap="linear", **mix))]:
    mc = monte_carlo(cfg, SEEDS)
    print(f"{name}: lock rate {mc['lock_rate']:.0%}")
    for rule, cnt in mc["winner_types"].items():
        tot = sum(cnt.values()) or 1
        print(f"   {rule:10s} " + ", ".join(f"{k} {v/tot:.0%}" for k, v in cnt.most_common()))
""")

md(r"""
`Σ w·loss` rewards trading *less*: a bot making dust-sized trades at the right moment beats everyone who
actually moved the price. **Corrective** scoring (`Σ (δ_before − δ_after)`) rewards pulling the price back
to the curve. It is Sybil-neutral (splitting a trade doesn't change the sum), and a push-away-then-back
wash nets to zero.

## 9. Knob robustness (recommended rules)

Lock rate across the winner's knobs, with honest followers and a few noise traders.
""")

code(r"""
rhos = [1/7, 1/3, 1, 3, 7]; alphas = [-1/2, -1/4, 0, 1/4, 1/2]
for d in (2, 4):
    G = np.array([[monte_carlo(tt.preset("recommended", rho=r, alpha=a, d=d), 8)["lock_rate"] for a in alphas] for r in rhos])
    fig, ax = plt.subplots(figsize=(5.4, 3.2))
    im = ax.imshow(G, cmap="Blues", vmin=0, vmax=1, aspect="auto"); ax.grid(False)
    ax.set_xticks(range(len(alphas)), [f"α={a:+.2g}" for a in alphas]); ax.set_yticks(range(len(rhos)), [f"ρ={r:.2g}" for r in rhos])
    for i in range(len(rhos)):
        for j in range(len(alphas)):
            ax.text(j, i, f"{G[i,j]:.0%}", ha="center", va="center", color="white" if G[i,j] > 0.6 else INK, fontsize=9)
    ax.set_title(f"Lock rate, recommended rules, d = {d}"); plt.colorbar(im, ax=ax, shrink=0.8); plt.tight_layout()
""")

md(r"""
Most knob combinations survive. The exception is **very pointy curves (ρ = 7) with an early AMM open**:
`P(D)` is close to 0, so the presale raises almost nothing and the pool is too thin to hold any band.
Because the winner sets tomorrow's knobs, **a winner can choose an unplayable day**. The protocol should
bound the knobs, e.g. require `P(D) ≥ 25%·H`, or seed liquidity.

## 10. Conclusions

**The spec as written isn't viable: 100% of pools lock even when every player cooperates.** The reasons, in order of impact:

1. **The end of the day can't be reached.** A constant-product pool can't get below `k/S²`, and passive
   holders raise that floor further. → Stop checks for the last few candles, or widen the band in the tails.
2. **Stepped targets plus a fixed τ** lock at candle boundaries. **τ\* = 1 − y/H** with no floor means zero
   tolerance at the peak, so 100% of pools lock right there. → Use a continuous target and `τ* = max(τ_min, …)`.
3. **The presale can be cornered.** The first candles are so cheap that a few native buys most of the supply.
   → Release presale supply on a schedule.
4. **Locking on an out-of-band trade turns griefing into a ~3%-of-raise attack, at every scale.** → Revert those
   trades, and let the keeper lock only when the price drifts out of band.
5. **Drift and survival scoring are won by dust bots.** → Use corrective scoring, `Σ(δ_before − δ_after)`.

**With these fixes (the "recommended" preset), pools survive across most knob settings and against
snipers, griefers, front-runners and up to two-thirds of players defecting.**

**The incentive problem remains.** An arch is a mandatory pump-and-dump. Everyone who buys must sell, so
early buyers and early sellers (exiters) gain at the expense of whoever holds through the peak:

- About 40% of presale capital is left in the pool at day end. If that leftover goes to nobody, followers lose money.
- Paying it to the winner, or to correctors pro-rata, lifts follower PnL to about break-even or slightly positive.
- **Exiting still pays more than following.** Cooperation is individually rational but not dominant.

Ideas to test next (each is a knob away in the engine):
- Make leftover/prize eligibility depend on holding through the peak.
- Vest presale tokens until the AMM opens.
- Exclude agents whose net corrective score is negative from the payout.
- Fund an external prize: how large does `winner_prize` need to be for following to beat exiting?

**Open questions for the team:**
- Who owns the leftover pool native?
- Is collusion meant to be allowed, or designed for?
- Is fee revenue meant to pay for anything beyond the winner?
""")

nb = nbf.v4.new_notebook(cells=cells, metadata={"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}})
out = Path(__file__).with_name("analysis.ipynb")
nbf.write(nb, out)
print("wrote", out)
