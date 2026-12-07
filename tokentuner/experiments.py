"""Monte Carlo helpers used by the notebook. Pure Python; returns plain dicts/lists."""

from collections import Counter
from .engine import Sim, preset, make_config


def monte_carlo(cfg, seeds=50):
    """Run one config over many seeds and aggregate."""
    runs = []
    for s in range(seeds):
        c = dict(cfg)
        c["seed"] = s + 1
        runs.append(Sim(c).run().summary())
    n = len(runs)
    locked = [r for r in runs if r["locked"]]
    types = sorted({t for r in runs for t in r["count_by_type"]})
    pnl = {t: [r["pnl_by_type"].get(t, 0.0) / r["count_by_type"][t] for r in runs if t in r["count_by_type"]]
           for t in types}
    return {
        "runs": runs,
        "lock_rate": len(locked) / n,
        "lock_reasons": Counter(r["lock_reason"] for r in locked),
        "lock_candles": [r["lock_candle"] for r in locked],
        "pnl_per_agent": pnl,  # type -> list (per run) of mean pnl per agent of that type
        "mean_pnl_per_agent": {t: sum(v) / len(v) for t, v in pnl.items()},
        "winner_types": {rule: Counter(r["winner_type"][rule] for r in runs if not r["locked"])
                         for rule in ("drift", "survival", "corrective")},
        "mean_fees": sum(r["fees"] for r in runs) / n,
        "min_lock_cost": [r["min_lock_cost"] for r in runs if r["min_lock_cost"] is not None],
        "presale_Q": [r["presale_Q_frac"] for r in runs],
    }


def sweep(base_cfg, param, values, seeds=30, extra=None):
    out = []
    for v in values:
        cfg = dict(base_cfg)
        cfg[param] = v
        if extra:
            cfg.update(extra(v))
        mc = monte_carlo(cfg, seeds)
        out.append((v, mc))
    return out


def grid(base_cfg, p1, v1, p2, v2, seeds=20):
    """Returns matrix[i][j] of lock rate for p1=v1[i], p2=v2[j]."""
    m = []
    for a in v1:
        row = []
        for b in v2:
            cfg = dict(base_cfg)
            cfg[p1] = a
            cfg[p2] = b
            row.append(monte_carlo(cfg, seeds)["lock_rate"])
        m.append(row)
    return m


ABLATION = [
    ("spec as written", {}),
    ("+ continuous target", {"interpolate": True}),
    ("+ floor clamp at tail", {"interpolate": True, "floor_clamp": True}),
    ("+ revert instead of lock", {"interpolate": True, "floor_clamp": True, "out_of_band_trade": "revert"}),
    ("+ dynamic tau (floor 5%)", {"interpolate": True, "floor_clamp": True, "out_of_band_trade": "revert",
                                  "tau_mode": "dynamic", "tau_min": 0.05}),
    ("+ stop checks 4 candles early", {"interpolate": True, "floor_clamp": True, "out_of_band_trade": "revert",
                                       "tau_mode": "dynamic", "tau_min": 0.05, "end_grace_candles": 4}),
    ("+ lock band 2x tau", {"end_grace_candles": 4, "interpolate": True, "floor_clamp": True, "out_of_band_trade": "revert",
                            "tau_mode": "dynamic", "tau_min": 0.05, "lock_mult": 2.0}),
]


# ---------------------------------------------------------------------------
# Strategic play: replicator dynamics over agent types
# ---------------------------------------------------------------------------

COUNT_KEY = {"follower": "n_followers", "exiter": "n_exiters", "sniper": "n_snipers",
             "frontrunner": "n_frontrunners", "griefer": "n_griefers", "dust": "n_dust", "noise": "n_noise"}


def _counts(shares, total):
    """Round shares to integer counts summing to total (largest remainder)."""
    raw = [s * total for s in shares]
    out = [int(r) for r in raw]
    rest = sorted(range(len(raw)), key=lambda i: raw[i] - out[i], reverse=True)
    for i in rest[: total - sum(out)]:
        out[i] += 1
    return out


def replicator(cfg, types=("follower", "exiter"), total=30, start=None, generations=15, seeds=20, eta=4.0):
    """Players switch toward strategies that paid more last generation.

    Each generation runs the pool-day with the current mix, measures mean PnL per agent of
    each type, and updates shares x_i <- x_i * exp(eta * (pnl_i - mean_pnl)). A strategy
    with 0 players is scored with one 'mutant' so it can re-enter. Returns the trajectory.
    """
    k = len(types)
    shares = list(start) if start else [1.0 / k] * k
    traj = []
    for g in range(generations):
        counts = _counts(shares, total)
        pnl = []
        lock = 0.0
        for i, t in enumerate(types):
            c = dict(cfg)
            for j, u in enumerate(types):
                c[COUNT_KEY[u]] = counts[j]
            if counts[i] == 0:  # probe with a single mutant
                c[COUNT_KEY[t]] = 1
                if counts[(i + 1) % k] > 0:
                    c[COUNT_KEY[types[(i + 1) % k]]] -= 1
            mc = monte_carlo(c, seeds)
            pnl.append(mc["mean_pnl_per_agent"].get(t, 0.0))
            if counts[i] > 0:
                lock = mc["lock_rate"]
        avg = sum(s * p for s, p in zip(shares, pnl))
        traj.append({"gen": g, "counts": dict(zip(types, counts)), "pnl": dict(zip(types, pnl)), "lock_rate": lock})
        w = [s * pow(2.718281828459045, eta * (p - avg)) for s, p in zip(shares, pnl)]
        tot = sum(w)
        shares = [x / tot for x in w]
    return traj


def best_response(cfg, param, values, seeds=30, deviant="exiter"):
    """PnL of a single deviant agent against an otherwise cooperative pool, per parameter value."""
    out = []
    key = COUNT_KEY[deviant]
    for v in values:
        c = dict(cfg)
        c[key] = 1
        c[param] = v
        mc = monte_carlo(c, seeds)
        out.append((v, mc["mean_pnl_per_agent"].get(deviant, 0.0), mc["mean_pnl_per_agent"].get("follower", 0.0)))
    return out
