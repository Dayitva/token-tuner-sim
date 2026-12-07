# Token Tuner — mechanism simulation

An agent-based simulation of the Token Tuner mechanism described in
[thisispalash/tits-dot-fun discussion #2](https://github.com/thisispalash/tits-dot-fun/discussions/2).
It asks whether players can be incentivised to draw a target curve on a live price chart.

**Live simulator:** https://claude.ai/artifact/QzyfGRWDQds9ZyxCUcD1uR

## What's here

| Path | What it is |
|---|---|
| `web/index.html` | Interactive simulator. Open it directly in a browser; no server needed. |
| `notebooks/analysis.ipynb` | The viability analysis: charts, Monte Carlo sweeps and conclusions |
| `tokentuner/` | Python engine: `engine.py` (simulation + agents), `curve.py`, `rng.py`, `experiments.py` (Monte Carlo, replicator dynamics, best response) |
| `web/engine.js` | Line-for-line JS port of the engine. Same seed + config gives the same run as Python. |
| `tests/` | Engine tests (`pytest`) and the Python↔JS parity check |

## Running

```sh
# web simulator
open web/index.html            # optional URL hash: #preset=tournament&n_exiters=10&mc=100&rp=1

# notebook
python3 -m venv .venv && .venv/bin/pip install numpy matplotlib jupyter nbformat nbconvert pytest
.venv/bin/jupyter lab notebooks/analysis.ipynb
# (notebooks/build_notebook.py regenerates the notebook from source)

# tests
.venv/bin/python -m pytest -q tests
python3 tests/parity_gen.py /tmp/parity.json && node tests/parity.mjs /tmp/parity.json
```

## Model in one paragraph

One run is one pool-day of `L` candles × `ticks_per_candle` ticks.
- **Presale:** before candle `L/d`, players can only buy, at the scheduled curve price.
- **AMM open:** the AMM then opens with `(S−Q tokens, Y native)`. If `Y/(S−Q)` is outside the band, the pool locks.
- **AMM phase:** at the start of every tick a keeper checks the price against the target, then agents act in a random order. Every trade is checked too, and an out-of-band trade either locks (spec) or reverts (recommended). Fees are `base + slope·(δ/τ)²`, paid into a pot.
- **Lock:** pool native and the pot are burned; the keeper gets a share of the pot.
- **Survival:** the winner (under the chosen scoring rule) gets the pot share plus any external prize. Unsold tokens are worth 0.

## Presets

| Preset | What it is |
|---|---|
| `spec` | The mechanism as written in the discussion |
| `recommended` | Mechanical fixes: continuous target, dynamic τ with a 5% floor, lock band 2×τ, revert out-of-band trades, floor clamp, 4-candle end grace, linear presale release, corrective scoring |
| `tournament` | `recommended` plus incentive changes: uniform presale price, entry fee 0.25 into a prize pool, prize and leftover pool native paid to correctors pro-rata, presale tokens vest until the peak, only players who held through the peak are paid, refund on a failed presale, winner knobs bounded to ρ∈[0.5, 3], α∈[−0.3, 0.3], d∈[2, 6]. No external money. |

## Agent types

| Agent | Behaviour |
|---|---|
| Follower | Cooperative: in the presale, plans buys so the AMM opens on the curve; afterwards, trades toward the target |
| Exiter | Buys cheap in the presale, sells from a few candles before the peak |
| Sniper | Spends everything in the first presale ticks, then dumps |
| Griefer | Pays whatever it takes to push the price out of band |
| Front-runner | Exploits stepped target jumps |
| Dust bot | Makes tiny trades to game per-trade scoring |
| Noise | Random small trades |

## Assumptions (from Q&A with the team)

- On a lock, native is burned.
- Checks run on every trade and by a keeper every tick.
- The token is new each day, and holders must dump back by day end.
- Fees are added on top of the lock.
- Scoring is still open, so all three rules are computed in every run: drift (spec), survival (spec) and corrective (proposed).
- Scale: `S = 1M`, `H = 96`, 1 curve unit = 1e-6 native, 30 followers × 3 native.

## Headline findings (details in the notebook)

1. **The spec as written locks 100% of pools, even when everyone cooperates.**
   - The end of the curve is below the constant-product floor, and passive holders raise that floor further.
   - Stepped targets with a fixed τ also lock at candle boundaries.
   - The proposed `τ* = 1 − y/H` with no floor has zero tolerance at the peak.
2. **The presale can be cornered.** The opening candles are so cheap that a few native buys most of the supply. A linear supply release fixes it.
3. **Lock-on-trade makes griefing cost about 3% of the capital raised, at any scale.** Reverting out-of-band trades removes the attack.
4. **The spec's drift and survival scoring are won by dust bots 100% of the time.** Corrective scoring, `Σ(δ_before − δ_after)`, is won by real followers.
5. **With the fixes (the `recommended` preset), pools survive** across most knob settings and against adversaries, as long as at most about two-thirds of players defect.
6. **When players adapt, cooperation unravels under `recommended`.** In replicator dynamics, exiting pays more, so players switch. Once about 22 of 30 exit, the presale fails and every pool locks.
7. **Curve-priced presales are the exiter's real edge.** The first presale ticks are near-free. A uniform presale price removes the edge and stops the collapse. Vesting and holder-only payouts barely matter on their own.
8. **A self-funded entry fee sustains cooperation.** With a 0.25 fee paid out to correctors, play settles at about 3 of 30 exiters, with no locks and followers at about +0.14 per day. A 0.5 fee removes exiters entirely. A fee beats an outside prize of the same size, because it also taxes defectors.
9. **Noise traders pay for it.** The game is still close to zero-sum. Cooperators' profit comes from casual players' losses and entry fees, so a launch depends on enough people playing for fun.
10. **Cold start is a capital threshold.** At this scale, about 10 players with 3 native each are needed. With fewer, the presale fails (now refunded) or the pool can't keep up with the climb and locks.
11. **Bounded knobs stop a winner from sabotaging the next day.** Inside the bounds, no adversary in the model locks a pool.
