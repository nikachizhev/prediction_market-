from datetime import timedelta
from decimal import Decimal, ROUND_DOWN
from unittest.mock import patch

import pytest
from django.utils import timezone

from .concurrency import race
from market import services
from market.models import LedgerEntry, Payout, Question, Trader


@pytest.fixture(params=["lmsr", "ls_lmsr", "cpmm"])
def pending_market(request):
    market = Question.objects.create(title="Settlement", kind=request.param)
    winner = Trader.objects.create(name="Winner", pseudonym="Winner")
    trade = services.buy(winner, market, "yes", 25)
    expected = trade.shares.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    market = services.close_betting(market)
    market.resolution_state = Question.Resolution.PENDING
    market.proposed_outcome = "yes"
    market.dispute_until = timezone.now() - timedelta(minutes=1)
    market.save()
    return market, winner, expected, 1000 - trade.cost


def assert_paid_once(market, winner, expected, balance):
    market.refresh_from_db()
    winner.refresh_from_db()
    assert market.status == Question.Status.RESOLVED
    assert market.resolution_state == Question.Resolution.FINAL
    assert winner.balance == balance + expected
    assert market.payouts.get(trader=winner).amount == expected
    assert winner.ledger.get(question=market, kind=LedgerEntry.Kind.PAYOUT).amount == expected


@pytest.mark.django_db
def test_failed_payout_rolls_back_then_retries_once(pending_market):
    market, winner, expected, balance = pending_market
    # Payout is inserted after crediting the balance and ledger.
    with patch.object(Payout.objects, "create", side_effect=RuntimeError("interrupted")):
        with pytest.raises(RuntimeError, match="interrupted"):
            services.finalize_resolution(market)
    winner.refresh_from_db()
    market.refresh_from_db()
    assert winner.balance == balance
    assert not winner.ledger.filter(kind=LedgerEntry.Kind.PAYOUT).exists()
    assert not market.payouts.exists()
    assert market.resolution_state == Question.Resolution.PENDING
    services.finalize_resolution(market)
    with pytest.raises(services.MarketError):
        services.finalize_resolution(market)
    assert_paid_once(*pending_market)


@pytest.mark.django_db(transaction=True)
def test_concurrent_finalizers_pay_once(pending_market):
    market = pending_market[0]

    def finalize():
        try:
            services.finalize_resolution(market)
        except services.MarketError:
            return False
        return True

    assert sorted(race(finalize, finalize)) == [False, True]
    assert_paid_once(*pending_market)
