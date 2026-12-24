"""Pure float LMSR math for a binary market. No Django imports."""
from __future__ import annotations

import math


def cost(q_yes: float, q_no: float, b: float) -> float:
    """C(q) = b * ln(exp(q_yes/b) + exp(q_no/b)), via log-sum-exp."""
    m = max(q_yes, q_no)
    return m + b * math.log(math.exp((q_yes - m) / b) + math.exp((q_no - m) / b))


def price_yes(q_yes: float, q_no: float, b: float) -> float:
    """Current YES price (probability). Overflow-safe."""
    d = (q_no - q_yes) / b
    if d > 700:
        return 0.0
    if d < -700:
        return 1.0
    return 1.0 / (1.0 + math.exp(d))


def price_no(q_yes: float, q_no: float, b: float) -> float:
    """Computed on its own: `1 - price_yes` loses every digit of a tiny price and turns it into zero."""
    return price_yes(q_no, q_yes, b)


def _log_add(x: float, y: float) -> float:
    """ln(exp(x) + exp(y)) without overflow."""
    return max(x, y) + math.log1p(math.exp(-abs(x - y)))


def _log_prices(side: str, q_yes: float, q_no: float, b: float) -> tuple[float, float]:
    """(ln price of `side`, ln price of the other side): exact however close to 0 or 1 the prices are."""
    if side not in ("yes", "no"):
        raise ValueError(f"unknown side: {side!r}")
    d = (q_no - q_yes) / b if side == "yes" else (q_yes - q_no) / b
    return -_log_add(0.0, d), -_log_add(0.0, -d)


def trade_cost(side: str, delta: float, q_yes: float, q_no: float, b: float) -> float:
    """Cost of buying `delta` shares of `side` (negative delta = sell, result negative).

    C(q + delta) - C(q) = b * ln(p_other + p * exp(delta/b)), without subtracting two large costs.
    """
    log_p, log_other = _log_prices(side, q_yes, q_no, b)
    return b * _log_add(log_other, log_p + delta / b)


def shares_for_amount(side: str, amount: float, q_yes: float, q_no: float, b: float) -> float:
    """Shares of `side` bought for `amount` coins: b * (ln(expm1(m/b) + p) - ln(p))."""
    log_p, _ = _log_prices(side, q_yes, q_no, b)
    return b * (math.log(math.expm1(amount / b) + math.exp(log_p)) - log_p)


def initial_q(p0: float, b: float) -> tuple[float, float]:
    """(q_yes, q_no) giving initial YES price p0."""
    if not 0.0 < p0 < 1.0:
        raise ValueError("p0 must be in (0, 1)")
    return b * math.log(p0 / (1.0 - p0)), 0.0


def max_loss(p0: float, b: float) -> float:
    """Worst-case market-maker loss: b * ln(1 / min(p0, 1-p0))."""
    return b * math.log(1.0 / min(p0, 1.0 - p0))
