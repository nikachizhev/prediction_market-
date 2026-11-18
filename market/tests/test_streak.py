"""Spec E12.1 (T56): the daily bonus is a flat 20; the run of Moscow days pays for the first forecast of the day."""
import uuid
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal as D
from unittest.mock import patch

import pytest

from market import services
from market.models import DailyReward, Event, ForecastBonus, LedgerEntry, Question, Trader
from market.tests.test_api import Api, bot_token, market_by, trader  # noqa: F401 - fixture

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("bot_token"), pytest.mark.forecast_bonus]

NOON_UTC = datetime(2026, 11, 10, 9, 0, tzinfo=dt_timezone.utc)  # 12:00 Moscow


def at(day_offset: int, moment: datetime = NOON_UTC):
    return patch("django.utils.timezone.now", return_value=moment + timedelta(days=day_offset))


def person(name="Аня", **fields):
    return Trader.objects.create(name=name, pseudonym=name, **fields)


def market(title="Будет снег?"):
    return Question.objects.create(title=title)


def buy(who, amount, q=None, *, side="yes", key=None):
    return services.buy(who, q or market(), side, amount, request_key=key)


def bonus_of(trade):
    return services.forecast_bonus_of(trade)


# --- the daily bonus (rewritten from T45: no run of days any more) ---------------------------------

def test_daily_bonus_is_flat_whatever_the_run():
    anya = person()
    for offset in range(9):
        with at(offset):
            reward = services.claim_daily_reward(anya)
            assert reward and reward.coins == 20
            assert services.claim_daily_reward(anya) is None
    anya.refresh_from_db()
    assert anya.balance == 1000 + 20 * 9
    assert services.profit(anya) == 0  # bonus coins never count as profit
    assert anya.ledger.filter(kind=LedgerEntry.Kind.DAILY).count() == 9


def test_opening_the_app_does_not_extend_the_run():
    anya = person()
    with at(0):
        buy(anya, 10)
    with at(1):  # opened the app, made no forecast
        services.claim_daily_reward(anya)
        assert services.forecast_streak_state(anya) == {"days": 1, "tomorrow": D(10)}  # yesterday's run is alive
    with at(2):
        services.claim_daily_reward(anya)
        assert services.forecast_streak_state(anya) == {"days": 0, "tomorrow": D(5)}
        assert bonus_of(buy(anya, 10)).amount == 5  # the run starts over


def test_old_daily_records_are_left_alone():
    anya = person()
    with at(-1):
        DailyReward.objects.create(trader=anya, day=(NOON_UTC - timedelta(days=1)).date(), coins=D(45))
    with at(0):
        assert services.claim_daily_reward(anya).coins == 20
        assert services.forecast_streak_state(anya) == {"days": 0, "tomorrow": D(5)}  # daily records are no run
    assert DailyReward.objects.get(trader=anya, day=(NOON_UTC - timedelta(days=1)).date()).coins == 45


# --- the forecast bonus ------------------------------------------------------------------------------

def test_bonus_grows_by_the_table_and_stays_at_the_top():
    anya = person(balance=D(5000))
    expected = [5, 10, 15, 20, 25, 30, 30, 30]
    for offset, coins in enumerate(expected):
        with at(offset):
            trade = buy(anya, 10)
            bonus = bonus_of(trade)
            assert bonus and bonus.amount == coins and bonus.streak == offset + 1
            assert services.forecast_streak_state(anya) == {"days": offset + 1, "tomorrow": D(min(30, coins + 5))}
            assert bonus_of(buy(anya, 50)) is None  # the second purchase of the day earns nothing
    assert ForecastBonus.objects.filter(trader=anya).count() == len(expected)
    assert sum(b.amount for b in ForecastBonus.objects.filter(trader=anya)) == sum(expected)


def test_bonus_table_is_read_from_settings(settings):
    settings.FORECAST_BONUS_STREAK = (1, 7)
    assert services.forecast_bonus_for(1) == 1
    assert services.forecast_bonus_for(2) == services.forecast_bonus_for(9) == 7
    assert services.forecast_bonus_for(0) == 1


def test_ledger_balance_and_record_agree_and_profit_ignores_the_bonus():
    anya = person()
    q = market()
    with at(0):
        trade = buy(anya, 100, q)
    anya.refresh_from_db()
    bonus = ForecastBonus.objects.get(trader=anya)
    entry = anya.ledger.get(kind=LedgerEntry.Kind.FORECAST)
    assert bonus.trade == trade and bonus.amount == entry.amount == 5 and bonus.day == NOON_UTC.date()
    assert entry.question is None
    assert entry.balance_after == anya.balance == 1000 - trade.cost + 5
    assert anya.balance == 1000 + sum(anya.ledger.values_list("amount", flat=True))
    # Profit is what the forecast is worth, as if no bonus had been paid.
    without_bonus = person("Без бонуса")
    with patch.object(services, "_grant_forecast_bonus", lambda trader, trade: None):
        twin = market("Двойник")
        buy(without_bonus, 100, twin)
    assert services.profit(anya) == services.profit(without_bonus)
    assert services.profit(anya, feed_only=True) == services.profit(without_bonus, feed_only=True)
    event = Event.objects.get(name="forecast_bonus")
    assert event.trader == anya and event.props == {"amount": "5.00", "streak": 1}


def test_small_purchase_gives_nothing_then_ten_coins_do():
    anya = person()
    q = market()
    with at(0):
        small = buy(anya, 9, q)
        assert small.cost < 10 and bonus_of(small) is None
        assert services.forecast_streak_state(anya) == {"days": 0, "tomorrow": D(5)}
        ten = buy(anya, 10, q)
        assert ten.cost == 10 and bonus_of(ten).amount == 5
    assert not anya.ledger.filter(kind=LedgerEntry.Kind.FORECAST).exclude(amount=5).exists()


def test_missed_day_starts_the_run_over():
    anya = person()
    with at(0):
        assert bonus_of(buy(anya, 10)).amount == 5
    with at(1):
        assert bonus_of(buy(anya, 10)).amount == 10
    with at(3):  # day 2 missed
        assert bonus_of(buy(anya, 10)).amount == 5
        assert services.forecast_streak_state(anya) == {"days": 1, "tomorrow": D(10)}
    with at(4):
        assert bonus_of(buy(anya, 10)).amount == 10


def test_day_changes_at_moscow_midnight():
    anya = person()
    before = datetime(2026, 11, 10, 20, 59, tzinfo=dt_timezone.utc)  # 23:59 Moscow, 10 November
    with at(0, before):
        assert bonus_of(buy(anya, 10)).streak == 1
    with at(0, before + timedelta(minutes=1)):  # 00:00 Moscow, 11 November: a new day, the run goes on
        bonus = bonus_of(buy(anya, 10))
        assert bonus.streak == 2 and bonus.amount == 10 and str(bonus.day) == "2026-11-11"
    with at(1, before):  # 23:59 Moscow, 11 November: still the same day
        assert bonus_of(buy(anya, 10)) is None


def test_repeated_request_credits_once():
    anya = person()
    q = market()
    key = uuid.uuid4()
    with at(0):
        first = buy(anya, 10, q, key=key)
        again = buy(anya, 10, q, key=key)
    assert again.pk == first.pk and bonus_of(again) == bonus_of(first)
    anya.refresh_from_db()
    assert anya.balance == 1000 - first.cost + 5
    assert anya.ledger.filter(kind=LedgerEntry.Kind.FORECAST).count() == ForecastBonus.objects.count() == 1


def test_bonus_does_not_widen_the_limits(settings):
    anya = person(balance=D(50))  # one purchase: 20% of 50 = 10
    q = market()
    with at(0):
        trade = buy(anya, 10, q)
        assert bonus_of(trade).amount == 5
    anya.refresh_from_db()
    assert anya.balance == 45
    assert services.invested(anya, q) == trade.cost  # the market cap counts stakes, not bonuses
    assert services.trade_limit(anya) == 9


def test_a_failed_purchase_credits_nothing():
    anya = person()
    with at(0), pytest.raises(services.MarketError):
        buy(anya, 201)  # over the single-purchase limit
    assert not ForecastBonus.objects.exists() and not anya.ledger.filter(kind=LedgerEntry.Kind.FORECAST).exists()


def test_challenge_is_not_a_forecast():
    from market.tests.test_challenges import create
    anya, boris = person(), person("Борис")
    with at(0):
        challenge = create(anya, stake=D(50))
        services.accept_challenge(boris, challenge)
    assert not ForecastBonus.objects.exists()
    assert services.forecast_streak_state(anya)["days"] == 0


# --- API ----------------------------------------------------------------------------------------------

def test_session_grants_a_flat_daily_bonus(client):
    anya = Api(client, 1001, first_name="Аня")
    with at(0):
        _, data = anya.post("session")
        assert [g["kind"] for g in data["granted"]] == ["starter"]
        assert data["me"]["streak"] == {"days": 0, "tomorrow": "5.00"}  # the starter day is no forecast
    with at(1):
        _, data = anya.post("session")
        assert data["granted"] == [{"kind": "daily", "amount": "20.00"}]
    assert DailyReward.objects.filter(trader=trader(1001)).count() == 2


def test_purchase_reports_the_bonus_and_me_the_run(client):
    boris = Api(client, 1002, first_name="Борис")
    anya = Api(client, 1001, first_name="Аня")
    with at(0):
        boris.post("session")
        anya.post("session")
        m = market_by(1002)
        key = str(uuid.uuid4())
        code, data = anya.post(f"markets/{m.pk}/buy", {"side": "yes", "amount": 10, "request_key": key})
        assert code == 200
        assert data["granted"] == {"kind": "forecast", "amount": "5.00", "streak": 1, "tomorrow": "10.00"}
        _, again = anya.post(f"markets/{m.pk}/buy", {"side": "yes", "amount": 10, "request_key": key})
        assert again["granted"] == data["granted"] and again["balance"] == data["balance"]
        _, second = anya.post(f"markets/{m.pk}/buy", {"side": "yes", "amount": 10, "request_key": str(uuid.uuid4())})
        assert "granted" not in second
        _, sold = anya.post(f"markets/{m.pk}/sell", {"side": "yes", "shares": "1"})
        assert "granted" not in sold
        _, me = anya.get("me")
        assert me["streak"] == {"days": 1, "tomorrow": "10.00"}
        _, profile = anya.get("profile")
        assert profile["streak"] == profile["me"]["streak"] == {"days": 1, "tomorrow": "10.00"}
    with at(1):
        _, data = anya.post("session")
        assert data["granted"] == [{"kind": "daily", "amount": "20.00"}]
        assert data["me"]["streak"] == {"days": 1, "tomorrow": "10.00"}  # the live run, no forecast yet today
        _, data = anya.post(f"markets/{m.pk}/buy", {"side": "no", "amount": 10, "request_key": str(uuid.uuid4())})
        assert data["granted"] == {"kind": "forecast", "amount": "10.00", "streak": 2, "tomorrow": "15.00"}
        _, me = anya.get("me")
        assert me["streak"] == {"days": 2, "tomorrow": "15.00"}
    with at(3):
        _, me = anya.get("me")
        assert me["streak"] == {"days": 0, "tomorrow": "5.00"}
