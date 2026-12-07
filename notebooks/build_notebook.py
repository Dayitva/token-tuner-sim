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
Because the winner sets tomorrow's knobs, **a winner can choose an unplayable day**. Section 13 bounds them.

---

# Part II: Incentives

Part I made the mechanism *survive*. Part II asks whether anyone would *choose* to cooperate.
The engine now has these extra levers (all off by default, so Part I is unchanged):

| Config key | Options | What it does |
|---|---|---|
| `presale_price` | `curve` (spec) / `uniform` | Uniform: every presale buy pays the presale's average price, so buying first is no longer cheaper |
| `entry_fee` | native | Every player pays it into a prize pool up front |
| `winner_prize` | native | External subsidy added to the prize pool |
| `prize_split` | `winner` / `pro_rata` | Pro-rata: prize pool and fee-pot share split by positive corrective score |
| `presale_vest` | `none` / `peak` | Presale tokens can't be sold before the curve's peak |
| `payout_eligibility` | `any` / `held_to_peak` | Only players still holding ≥ ½ their max bag at the peak can be paid |
| `presale_fail` | `burn` (spec) / `refund` | If the AMM can't open in band, presale buys and entry fees are returned |
| `bounded_knobs` | bool | Winner knobs clamped to `KNOB_BOUNDS` |

The `tournament` preset is `recommended` plus: leftover pool native → correctors, uniform presale price,
entry fee 0.25, pro-rata prize split, vesting to the peak, holder-only payouts, refund on presale failure,
bounded knobs. **No external money.**

## 10. Strategic play: where does the player mix settle?

The agents follow fixed scripts, so Part I's defection sweeps take the share of exiters as given.
Here it evolves. Thirty players choose between following and exiting. Each generation plays the current
mix over 12 seeds, then shares move toward the strategy that paid more (replicator dynamics:
`x_i ← x_i · exp(4·(PnL_i − mean PnL))`). Noise traders stay fixed at 5.
""")

code(r"""
from tokentuner.experiments import replicator, best_response
GENS, RSEEDS = 10, 12
def settle(tr):
    last = tr[-3:]
    return (np.mean([g["counts"]["exiter"] for g in last]), np.mean([g["pnl"]["follower"] for g in last]),
            np.mean([g["pnl"]["exiter"] for g in last]), max(g["lock_rate"] for g in last))
runs10 = {
    "recommended, leftover → correctors": tt.preset("recommended", residual_to="correctors"),
    "tournament": tt.preset("tournament"),
}
traj10 = {k: replicator(v, generations=GENS, seeds=RSEEDS) for k, v in runs10.items()}
fig, axes = plt.subplots(1, 2, figsize=(11, 3.4))
for (name, tr), color in zip(traj10.items(), (INK2, C["follower"])):
    g = [t["gen"] + 1 for t in tr]
    axes[0].plot(g, [t["counts"]["exiter"] for t in tr], "o-", color=color, label=name)
    axes[1].plot(g, [t["lock_rate"] for t in tr], "o-", color=color, label=name)
axes[0].set_ylim(-1, 31); axes[0].set_xlabel("generation"); axes[0].set_ylabel("exiters (of 30)"); axes[0].set_title("Exiters per generation"); axes[0].legend(fontsize=8.5)
axes[1].set_ylim(-0.05, 1.05); axes[1].set_xlabel("generation"); axes[1].set_title("Lock rate"); plt.tight_layout()
for name, tr in traj10.items():
    e, f, x, l = settle(tr)
    print(f"{name:38s} settles at {e:4.1f}/30 exiters | follower {f:+.3f} | exiter {x:+.3f} | lock {l:.0%}")
""")

md(r"""
**Under the recommended rules, cooperation unravels.** Exiting pays more, so players switch. Once about
22 of 30 are exiting, too few players are left to fund the presale at the right price, every pool locks,
and everyone loses their stake. That is a tragedy of the commons, not an equilibrium anyone wants.

**Under the tournament rules, play settles at a few exiters (about 3 of 30), and every pool survives.**
At that point the two strategies pay about the same, so nobody has a reason to switch.

## 11. Which lever does the work?

Equilibrium of the same dynamics with each lever added on its own to `recommended` (leftover → correctors).
""")

code(r"""
R = {"residual_to": "correctors"}
levers = [
    ("none", {}),
    ("vest to peak", {"presale_vest": "peak"}),
    ("vest + held_to_peak + pro_rata", {"presale_vest": "peak", "payout_eligibility": "held_to_peak", "prize_split": "pro_rata"}),
    ("uniform presale price", {"presale_price": "uniform"}),
    ("uniform + vest + held + pro_rata", {"presale_price": "uniform", "presale_vest": "peak", "payout_eligibility": "held_to_peak", "prize_split": "pro_rata"}),
    ("… + entry fee 0.25 (tournament)", {"presale_price": "uniform", "presale_vest": "peak", "payout_eligibility": "held_to_peak", "prize_split": "pro_rata", "entry_fee": 0.25}),
]
print(f"{'lever':36s} {'exiters/30':>10s} {'follower':>9s} {'exiter':>8s} {'lock':>6s}")
for name, ov in levers:
    e, f, x, l = settle(replicator(tt.preset("recommended", **R, **ov), generations=GENS, seeds=RSEEDS))
    print(f"{name:36s} {e:10.1f} {f:+9.3f} {x:+8.3f} {l:6.0%}")
""")

md(r"""
**Uniform presale pricing is the lever that stops the collapse.** The exiter's edge was never mainly
*when it sells*. It was buying the first presale ticks at near-zero curve prices. Charging every presale
buyer the same average price removes that edge, and play settles at about half exiters with no locks.

Vesting and holder-only payouts change almost nothing on their own: exiters already earn no prize, because
selling into a rising curve gives them a negative corrective score. They are still worth keeping as
defences. Vesting stops snipers dumping at the open, and holder-only payouts stop a player selling at the top
and then collecting prizes for a few corrective trades.

What remains is structural. **Somebody has to hold the token while the curve falls, and selling at the top
always beats that.** The only way to close the gap is to pay the people who carry the decline.

## 12. Who pays for cooperation?

Equilibrium as a function of the entry fee (paid by everyone and redistributed to correctors) versus an
external prize (outside money). Both are added to uniform + vest + held + pro-rata.
""")

code(r"""
T = {k: v for k, v in tt.PRESETS["tournament"].items() if k not in ("entry_fee",)}
rows12 = []
for fee, prize in [(0, 0), (0.1, 0), (0.25, 0), (0.5, 0), (0, 1), (0, 2), (0, 4)]:
    e, f, x, l = settle(replicator(tt.preset("recommended", **{**T, "entry_fee": fee, "winner_prize": prize}), generations=GENS, seeds=RSEEDS))
    rows12.append((fee, prize, e, f, x, l))
    print(f"entry fee {fee:4.2f} | external prize {prize:3.0f} → exiters {e:4.1f}/30 | follower {f:+.3f} | exiter {x:+.3f} | lock {l:.0%}")
fig, ax = plt.subplots(figsize=(8, 3.2))
fee_rows = [r for r in rows12 if r[1] == 0]; prize_rows = [r for r in rows12 if r[0] == 0]
ax.plot([r[0] * 35 for r in fee_rows], [r[2] for r in fee_rows], "o-", color=C["follower"], label="entry fee (self-funded)")
ax.plot([r[1] for r in prize_rows], [r[2] for r in prize_rows], "o--", color=INK2, label="external prize")
ax.set_xlabel("native added to the prize pool per pool-day"); ax.set_ylabel("exiters at equilibrium (of 30)")
ax.set_title("A self-funded entry fee beats an external prize of the same size"); ax.legend(); plt.tight_layout()
""")

code(r"""
mc = monte_carlo(tt.preset("tournament", n_exiters=3, n_followers=27), SEEDS)
r0 = mc["runs"][0]
print("Flows per pool-day, tournament with 3 exiters (mean over seeds):")
for t in ("follower", "exiter", "noise"):
    pnl = np.mean([x["pnl_by_type"][t] for x in mc["runs"]])
    print(f"  {t:9s} total PnL {pnl:+7.2f}  per agent {mc['mean_pnl_per_agent'][t]:+.3f}")
print(f"  prize pool paid {np.mean([x['prize_paid'] for x in mc['runs']]):.2f} | leftover paid {np.mean([x['residual_paid'] for x in mc['runs']]):.2f}")
""")

md(r"""
An entry fee works better than an outside prize of the same size, because it does two things at once:
it adds to the cooperators' reward *and* it taxes the defectors. A fee of 0.25 (8% of a 3-native budget)
puts about 9 native per day into the pool, and that alone takes exiters from about 14 to about 3. A fee of
0.5 removes them entirely.

**The catch is in the flows above.** The game is still close to zero-sum, so cooperators' profit is somebody
else's loss. That is mostly the **noise traders**: casual players who trade randomly and are still holding
tokens when they expire. Their entry fee and their losses fund everyone else. A real launch needs a steady
supply of them, or outside money, or both. Think of it as the rake in a poker room: the game works if
players value the fun more than what it costs them.

## 13. Bounded knobs

Under the tournament rules (with 5 exiters, knobs unbounded), how does the winner's choice affect the day?
""")

code(r"""
base13 = tt.preset("tournament", n_exiters=5, bounded_knobs=False)
rhos = [0.5, 1, 2, 3, 5, 7]; alphas = [-0.6, -0.3, 0, 0.3, 0.6]; ds = [2, 3, 4, 6, 8, 12]
F = np.array([[monte_carlo({**base13, "rho": r, "alpha": a}, 8)["mean_pnl_per_agent"]["follower"] for a in alphas] for r in rhos])
Y = np.array([[np.mean([x["presale_Y"] for x in monte_carlo({**base13, "rho": r, "d": d}, 4)["runs"]]) for d in ds] for r in rhos])
fig, axes = plt.subplots(1, 2, figsize=(11, 3.4))
for ax, M, xs, xl, title, fmt, cmap in [
    (axes[0], F, alphas, "α", "Follower PnL per agent (d = 4)", "{:+.2f}", "Blues"),
    (axes[1], Y, ds, "d", "Native raised in the presale (α = 0)", "{:.0f}", "Blues")]:
    im = ax.imshow(M, cmap=cmap, aspect="auto"); ax.grid(False)
    ax.set_xticks(range(len(xs)), [f"{xl}={v:+.2g}" if xl == "α" else f"{xl}={v}" for v in xs]); ax.set_yticks(range(len(rhos)), [f"ρ={v:g}" for v in rhos])
    for i in range(len(rhos)):
        for j in range(len(xs)):
            ax.text(j, i, fmt.format(M[i, j]), ha="center", va="center", color="white" if M[i, j] > M.max() * 0.6 else INK, fontsize=8.5)
    ax.set_title(title); plt.colorbar(im, ax=ax, shrink=0.8)
plt.tight_layout()
print("KNOB_BOUNDS =", tt.KNOB_BOUNDS)
""")

md(r"""
Under the tournament rules, pools rarely lock anywhere on the grid. Bad knobs make the day **thin**
instead of fatal: pointy curves (large ρ) and a late AMM open (large d) shrink the presale raise from about 38
native to under 1, and follower PnL shrinks toward zero. Strong right skew (α = +0.6) also cuts follower PnL,
because the price climbs for longer before anyone is paid to carry the decline.

The engine's `KNOB_BOUNDS` keep the winner inside the region where the day is still worth playing:
**ρ ∈ [0.5, 3], α ∈ [−0.3, 0.3], d ∈ [2, 6]**.

## 14. Robustness of the tournament rules

Each adversary type is added to the tournament preset, at the default knobs and at the two worst corners of
the bounds.
""")

code(r"""
advs = [("griefer ×1 (10 native)", {"n_griefers": 1, "griefer_budget": 10}), ("snipers ×5", {"n_snipers": 5}),
        ("front-runners ×5", {"n_frontrunners": 5}), ("dust bots ×5", {"n_dust": 5}), ("exiters ×10", {"n_exiters": 10})]
corners = [("default", {}), ("ρ=3 α=+0.3 d=6", {"rho": 3, "alpha": 0.3, "d": 6}), ("ρ=3 α=−0.3 d=6", {"rho": 3, "alpha": -0.3, "d": 6})]
print(f"{'':24s}" + "".join(f"{c:>34s}" for c, _ in corners))
for an, ao in advs:
    cells = []
    for cn, co in corners:
        mc = monte_carlo(tt.preset("tournament", **co, **ao), 20); m = mc["mean_pnl_per_agent"]
        adv = [t for t in m if t not in ("follower", "noise")][0]
        cells.append(f"lock {mc['lock_rate']:.0%} fol {m['follower']:+.2f} {adv[:5]} {m[adv]:+.2f}")
    print(f"{an:24s}" + "".join(f"{c:>34s}" for c in cells))
""")

md(r"""
Inside the bounds, no adversary locks a pool. Griefers can't even trade, because out-of-band trades revert;
they just lose their entry fee. Front-runners and dust bots lose money. The one strategy that still pays at
the right-skewed corner is **sniping**: buy the whole budget in the presale and sell at the peak.
Under uniform pricing that is just an exiter with a larger stake, and section 10's dynamics apply to it.

## 15. Cold start: how many players does a day need?

Tournament rules, 10% of players exiting, 5 noise traders, varying the number of followers.
""")

code(r"""
nf = [3, 5, 8, 10, 12, 20, 30]
fig, ax = plt.subplots(figsize=(8, 3.2))
for fail, ls in (("burn", "--"), ("refund", "-")):
    res = [monte_carlo(tt.preset("tournament", n_followers=n, n_exiters=round(n / 10), presale_fail=fail), 20) for n in nf]
    ax.plot(nf, [x["mean_pnl_per_agent"]["follower"] for x in res], ls, marker="o", color=C["follower"], label=f"follower PnL · failed presale → {fail}")
    if fail == "refund":
        for n, x in zip(nf, res):
            print(f"{n:3d} followers ({3*n:3d} native): lock {x['lock_rate']:.0%} {dict(x['lock_reasons'])} | follower {x['mean_pnl_per_agent']['follower']:+.3f}")
ax.axhline(0, color="#c3c2b7", lw=1); ax.set_xlabel("followers (3 native each)"); ax.set_ylabel("PnL per agent")
ax.set_title("Below ~10 players the day fails; a refund makes that free"); ax.legend(fontsize=8.5); plt.tight_layout()
""")

md(r"""
The threshold is **capital, not headcount**. At this scale the presale needs about 26 native to open on the curve.

- **Five or fewer followers:** the presale can't fill, so the AMM opens below the band. Under the spec
  that burns everything. With `presale_fail = "refund"` everyone gets their money back.
- **Eight followers:** the presale just fills, but the players have spent their capital. They can't
  keep buying as the target climbs, so the keeper locks the pool low and burns the stake. That case still
  needs a fix: for example, size the day to committed capital (set `price_unit` from yesterday's raise or
  from deposits), or require a minimum raise above the open threshold.
- **Ten or more followers:** the day works, and smaller crowds earn more per head.

## 16. Conclusions

### Mechanics (Part I)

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

With these fixes (the `recommended` preset), pools survive across most knob settings and against
snipers, griefers, front-runners and up to two-thirds of players defecting.

### Incentives (Part II)

6. **Under the recommended rules, cooperation unravels when players adapt.** Exiting pays more, and once
   enough players defect, the presale fails and every pool locks.
7. **Charge one price for the whole presale.** Curve-priced presale ticks hand the first buyers near-free
   tokens. That is the main source of the exiter's edge, and removing it stops the collapse.
8. **Fund cooperation with an entry fee, paid out to correctors.** A fee of 0.25 per player (8% of stake) keeps
   defectors to about 10% of players with no outside money. It works better than an external prize of the same
   size, because it also taxes defectors.
9. **Refund failed presales and bound the knobs.** Low-turnout days then cost nothing, and a winner can no
   longer choose an unplayable day.

The `tournament` preset implements all of this. **It is self-sustaining in simulation, but only because
noise traders lose money.** Cooperators' profits are those players' losses plus their entry fees. Whether
real casual players will keep paying that, for fun or to be part of the drawing, is the question a playtest
has to answer.

**Still not modelled:** strategies beyond follow/exit (for example, mixing a little correcting into an exit
to share the prize), Sybil teams, colluding teams, MEV and block ordering, gas costs, and day-to-day token
or Zora-coin value.
""")

nb = nbf.v4.new_notebook(cells=cells, metadata={"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}})
out = Path(__file__).with_name("analysis.ipynb")
nbf.write(nb, out)
print("wrote", out)
