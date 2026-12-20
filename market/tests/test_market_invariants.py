"""Exercise real quotes over generated order histories without database I/O."""
from decimal import Decimal
from math import log

import pytest
from hypothesis import given, settings, strategies as st

from market import mechanisms, services
from market.models import Question


@pytest.mark.parametrize("kind", ["lmsr", "ls_lmsr", "cpmm"])
@settings(max_examples=100, deadline=None)
@given(orders=st.lists(st.tuples(st.sampled_from(["yes", "no"]), st.integers(2, 10000)),
                       min_size=1, max_size=15))
def test_quotes_and_liquidation_preserve_market_state(kind, orders):
    market = Question(kind=kind, publication_state="approved")
    product = market.pool_yes * market.pool_no
    # From a symmetric start the maximum maker loss is the initial reserve
    # (CPMM) or the initial log-sum-exp premium (both LMSR variants).
    reserve = market.pool_yes if kind == "cpmm" else market.b * log(2)
    collected = 0.0
    history = []
    for side, cents in orders:
        budget = Decimal(cents) / 100
        before = market.prob
        quote = services.quote(market, side, budget)
        assert market.prob == before
        assert 0 < quote["cost"] <= budget
        shares = float(quote["shares"])
        cost = quote["pool_cost"]
        assert shares > 0 and cost > 0
        assert cost <= float(budget - quote["fee"]) + 1e-9
        assert mechanisms.shares_for_amount(market, side, cost) == pytest.approx(shares, abs=1e-8)
        mechanisms.move_pool(market, side, shares, cost)
        field = "q_" + side
        setattr(market, field, getattr(market, field) + shares)
        collected += cost
        assert max(market.q_yes, market.q_no) <= collected + reserve + 1e-8
        assert 0 <= market.prob <= 1
        assert market.prob == pytest.approx(quote["new_prob"])
        assert market.prob >= before if side == "yes" else market.prob <= before
        if kind == "cpmm":
            assert min(market.pool_yes, market.pool_no) > 0
            assert market.pool_yes * market.pool_no == pytest.approx(product, rel=1e-10)
        history.append((side, shares, cost, before))

    # Undo in reverse order at maker prices, before fees and currency rounding.
    for side, shares, cost, before in reversed(history):
        refund = mechanisms.trade_cost(market, side, -shares)
        assert refund == pytest.approx(-cost, abs=1e-8)
        mechanisms.move_pool(market, side, -shares, refund)
        field = "q_" + side
        setattr(market, field, getattr(market, field) - shares)
        assert market.prob == pytest.approx(before, abs=1e-9)
