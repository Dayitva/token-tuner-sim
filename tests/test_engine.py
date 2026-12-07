import math, itertools
import tokentuner as tt
from tokentuner.curve import curve_price, h_sequence

def test_curve_peak_is_H():
    for rho, a in itertools.product([1/3, 1, 3], [-1/3, 0, 0.5]):
        xv = (1 + a) / 2 * 96
        assert abs(curve_price(xv, 96, 50, rho, a) - 50) < 1e-9
        assert curve_price(xv - 1, 96, 50, rho, a) < 50 and curve_price(xv + 1, 96, 50, rho, a) < 50

def test_h_sequence_converges_to_L_squared_and_h0_zero_sticks():
    assert h_sequence(96, 0, 5) == [0] * 6
    assert 9216 - 5 <= h_sequence(96, 1, 40)[-1] <= 9216  # floor() stalls just under L^2

def _conservation(cfg):
    sim = tt.Sim(cfg).run()
    start = sum(a["budget"] for a in sim.agents) + cfg["winner_prize"]
    end = (sum(a["native"] for a in sim.agents) + sim.burned + sim.keeper_paid + sim.protocol_paid
           + sim.residual_pool - sim.residual_paid + sim.prize_rollover + sim.Yn + sim.pot)
    assert math.isclose(start, end, rel_tol=1e-9), (start, end)

def test_native_is_conserved():
    mixes = [dict(), dict(n_exiters=10), dict(n_griefers=1, griefer_budget=5), dict(n_dust=2, n_frontrunners=3),
             dict(n_snipers=2), dict(winner_prize=3.0), dict(residual_to="correctors", n_exiters=5),
             dict(residual_to="winner", winner_prize=1.0), dict(n_followers=5, n_exiters=1),
             dict(n_followers=8, n_exiters=1), dict(entry_fee=0.5, prize_split="winner")]
    for preset in ("spec", "recommended", "tournament"):
        for mix in mixes:
            for seed in range(5):
                _conservation(tt.preset(preset, seed=seed, **mix))

def test_spec_tail_is_unreachable():
    # with perfect followers and no adversaries, the spec still locks near the end
    s = tt.run(tt.preset("spec", n_noise=0)).summary()
    assert s["locked"] and s["lock_candle"] > 80

def test_revert_mode_never_locks_on_trade():
    for seed in range(10):
        s = tt.run(tt.preset("recommended", seed=seed, n_griefers=1, griefer_budget=50)).summary()
        assert not (s["lock_reason"] or "").startswith("trade")

def test_deterministic():
    a = tt.run(tt.preset("spec", seed=7, n_exiters=5)).summary()
    b = tt.run(tt.preset("spec", seed=7, n_exiters=5)).summary()
    assert a == b


def test_failed_presale_refunds_everything():
    sim = tt.run(tt.preset("tournament", n_followers=3))
    assert sim.lock_reason.startswith("presale") and sim.burned == 0
    for a in sim.agents:
        assert math.isclose(a["native"], a["budget"])


def test_vested_presale_tokens_cannot_be_sold_before_peak():
    sim = tt.run(tt.preset("tournament", n_snipers=3))
    snipers = {a["id"] for a in sim.agents if a["type"] == "sniper"}
    sells = [t for t in sim.trades if t[1] in snipers and t[2] == -1]
    assert sells and min(t[0] for t in sells) >= sim.peak_tick


def test_bounded_knobs_clamp():
    sim = tt.Sim(tt.preset("tournament", rho=7.0, alpha=0.9, d=12))
    lo_hi = tt.KNOB_BOUNDS
    assert sim.cfg["rho"] == lo_hi["rho"][1] and sim.cfg["alpha"] == lo_hi["alpha"][1] and sim.cfg["d"] == lo_hi["d"][1]


def test_uniform_presale_price_is_flat():
    sim = tt.run(tt.preset("tournament"))
    prices = {round(t[5], 15) for t in sim.trades if t[0] < sim.open_tick}
    assert len(prices) == 1
