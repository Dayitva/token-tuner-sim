"""Writes Python engine summaries for a grid of configs; tests/parity.mjs replays them in JS."""
import json, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tokentuner as tt

MIXES = [dict(), dict(n_exiters=10), dict(n_griefers=1, griefer_budget=5), dict(n_dust=2, n_frontrunners=3),
         dict(n_snipers=2), dict(d=2, rho=3.0, alpha=0.25), dict(L=144, rho=1/3, alpha=-1/3, d=3),
         dict(end_grace_candles=6, n_frontrunners=2), dict(residual_to="correctors", n_exiters=5),
         dict(residual_to="winner", n_snipers=1, presale_cap="linear"),
         dict(n_followers=5, n_exiters=1), dict(n_followers=8, n_exiters=1), dict(rho=7.0, alpha=0.6, d=12, n_exiters=3),
         dict(presale_price="uniform", presale_vest="peak", n_exiters=8, winner_prize=2.0)]
cases = []
for p in ("spec", "recommended", "tournament"):
    for m in MIXES:
        for seed in range(4):
            cfg = tt.preset(p, seed=seed, **m)
            s = tt.run(cfg).summary()
            cases.append({"cfg": cfg, "summary": s})
json.dump(cases, open(sys.argv[1], "w"))
print(len(cases), "cases")
