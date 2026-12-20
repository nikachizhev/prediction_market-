from uuid import uuid4
import pytest
from .concurrency import race
from market import services
from market.models import ForecastBonus, LedgerEntry, Trader, Question, Trade


@pytest.mark.django_db(transaction=True)
@pytest.mark.forecast_bonus
@pytest.mark.parametrize('same_request', [True, False])
def test_simultaneous_purchase_requests(same_request):
    trader = Trader.objects.create(name='Concurrent', pseudonym='Concurrent')
    market = Question.objects.create(title='Concurrent')
    keys = [uuid4(), uuid4()]
    if same_request:
        keys[1] = keys[0]

    def purchase(key):
        return services.buy(trader, market, 'yes', 10, request_key=key).pk

    results = race(lambda: purchase(keys[0]), lambda: purchase(keys[1]))
    count = 1 if same_request else 2
    assert len(set(results)) == Trade.objects.count() == count
    trader.refresh_from_db()
    # One forecast bonus (T56) for the day, whichever purchase got the lock first.
    assert ForecastBonus.objects.count() == trader.ledger.filter(kind=LedgerEntry.Kind.FORECAST).count() == 1
    assert trader.balance == 1000-10*count+5


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("kind", ["lmsr", "ls_lmsr", "cpmm"])
def test_two_buyers_use_successive_prices(kind):
    market = Question.objects.create(title="Concurrent", kind=kind)
    a, b = [Trader.objects.create(name=name, pseudonym=name) for name in ("A", "B")]
    race(lambda: services.buy(a, market, "yes", 10), lambda: services.buy(b, market, "no", 10))
    first, second = Trade.objects.filter(question=market).order_by("pk")
    market.refresh_from_db()
    assert first.prob_before == pytest.approx(0.5)
    assert second.prob_before == pytest.approx(first.prob_after)
    assert market.prob == pytest.approx(second.prob_after)
    for trade in (first, second):
        assert trade.trader.balance == 1000 - trade.cost
        assert getattr(market, "q_" + trade.side) == pytest.approx(float(trade.shares))


@pytest.mark.django_db(transaction=True)
def test_buy_racing_close_is_all_or_nothing():
    trader = Trader.objects.create(name="Buyer", pseudonym="Buyer")
    market = Question.objects.create(title="Closing")

    def buy():
        try:
            return services.buy(trader, market, "yes", 10)
        except services.MarketError:
            return None

    trade, _ = race(buy, lambda: services.close_betting(market))
    trader.refresh_from_db()
    market.refresh_from_db()
    assert market.status == Question.Status.CLOSED
    assert Trade.objects.filter(question=market).count() == int(trade is not None)
    assert trader.balance == 1000 - (trade.cost if trade else 0)
    assert market.q_yes == pytest.approx(float(trade.shares) if trade else 0)
