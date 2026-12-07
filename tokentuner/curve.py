"""The normalized flex-beta arch from the mechanism doc, plus analytic helpers."""

import math


def curve_price(x: float, L: float, H: float, rho: float, alpha: float) -> float:
    """y = 4^rho (1+a)^-p (1-a)^-q (x/L)^p (1-x/L)^q H, with p=rho(1+a), q=rho(1-a).

    Peak is exactly H at x = (1+a)/2 * L. Zero at x<=0 and x>=L.
    """
    if x <= 0 or x >= L:
        return 0.0
    p = rho * (1 + alpha)
    q = rho * (1 - alpha)
    t = x / L
    norm = math.pow(4, rho) * math.pow(1 + alpha, -p) * math.pow(1 - alpha, -q)
    return norm * math.pow(t, p) * math.pow(1 - t, q) * H


def vertex_x(L: float, alpha: float) -> float:
    return (1 + alpha) / 2 * L


def h_sequence(L: int, h0: int, n: int) -> list:
    """H_n = floor(L * sqrt(H_{n-1})). Converges to L^2; H0=0 stays 0 forever."""
    out = [h0]
    for _ in range(n):
        out.append(math.floor(L * math.sqrt(out[-1])))
    return out


def required_presale_fraction(L, H, rho, alpha, d, ticks_per_candle=4, interpolate=False):
    """Fraction of supply that must be sold pre-AMM so Y/(S-Q) == P(D), assuming
    buying is spread evenly (in tokens) across presale ticks at the scheduled price."""
    open_tick = math.ceil(L / d * ticks_per_candle)
    prices = [_tick_x(i, ticks_per_candle, interpolate) for i in range(open_tick + 1)]
    prices = [curve_price(x, L, H, rho, alpha) for x in prices]
    avg = sum(prices[:-1]) / open_tick
    pd = prices[-1]
    return pd / (avg + pd)


def cpmm_floor_ratio(q_frac, avg_presale_price, open_price):
    """Lowest reachable price (all presold tokens dumped back) divided by the open price."""
    # Y = Q * avg ; k = (S-Q) * Y ; floor = k / S^2 ; open = Y/(S-Q)
    s = 1.0
    q = q_frac
    y = q * avg_presale_price
    k = (s - q) * y
    return (k / s**2) / open_price


def _tick_x(i, tpc, interpolate):
    return (i + 1) / tpc if interpolate else (i // tpc) + 1
