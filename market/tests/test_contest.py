"""Contest 18–20.12.2026: the «Пригласили» board and the feed banner state in `Me`."""
from datetime import datetime, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.test import override_settings
from django.utils import timezone

from market import rating, services
from market.api.serializers import contest
from market.models import Question, Trader
from market.tests.test_api import Api, bot_token, trader  # noqa: F401 - fixture
from market.tests.test_multi_market import make_multi

pytestmark = pytest.mark.django_db
MSK = ZoneInfo("Europe/Moscow")


def make(name, chat, **kw):
    return Trader.objects.create(name=name, pseudonym=name, balance=D(1000), telegram_chat_id=chat, **kw)


def market(title):
    return Question.objects.create(title=title, resolution_criteria="c", kind=Question.Kind.LMSR, b=144)


def forecast(who, n):
    for i in range(n):
        services.buy(who, market(f"{who.name} {i}"), "yes", 10)


# --- invite_counts ------------------------------------------------------------------------------

def test_friend_counts_after_reward_threshold():
    inviter = make("Ёж", 1)
    active, idle, silent = (make(n, c, referred_by=inviter) for n, c in (("Енот", 2), ("Лис", 3), ("Бобр", 4)))
    forecast(active, 2)
    forecast(idle, 1)
    assert rating.invite_counts() == {inviter.pk: (3, 1)}


def test_one_multi_choice_market_is_one_market():
    inviter, author = make("Ёж", 1), make("Автор", 9)
    friend = make("Енот", 2, referred_by=inviter)
    _, subs = make_multi(author)
    services.buy(friend, subs[0], "yes", 10)
    services.buy(friend, subs[1], "yes", 10)
    assert rating.invite_counts()[inviter.pk] == (1, 0)
    forecast(friend, 1)
    assert rating.invite_counts()[inviter.pk] == (1, 1)


def test_self_referral_and_old_friends_do_not_count_for_the_week():
    me = make("Ёж", 1)
    Trader.objects.filter(pk=me.pk).update(referred_by=me)
    old = make("Енот", 2, referred_by=me)
    Trader.objects.filter(pk=old.pk).update(created_at=rating.week_start() - timedelta(minutes=1))
    forecast(old, 2)
    assert rating.invite_counts() == {me.pk: (1, 1)}
    assert rating.invite_counts(rating.week_start()) == {}


# --- GET /api/rating?by=invites -----------------------------------------------------------------

def test_invites_board_orders_by_counted_then_joined(client, bot_token):  # noqa: F811
    anya = Api(client, 1001, first_name="Аня")
    anya.post("session")
    me = trader(1001)
    boris, vera = make("Борис", 2), make("Вера", 3)
    forecast(make("Друг Бориса 1", 21, referred_by=boris), 2)
    make("Друг Бориса 2", 22, referred_by=boris)
    forecast(make("Друг Веры", 31, referred_by=vera), 2)
    for i in range(3):
        make(f"Друг Ани {i}", 40 + i, referred_by=me)

    code, board = anya.get("rating", by="invites", period="week")
    assert code == 200
    assert [(r["display_name"], r["value"], r["invited"], r["counted"]) for r in board["items"]] == [
        ("Борис", "1", 2, 1), ("Вера", "1", 1, 1), (me.display_name, "0", 3, 0)]
    assert board["me"]["rank"] == 3 and board["me"]["invited"] == 3
    assert board["items"][2]["is_me"] and "honor" in board
    assert board["predictions_needed"] == 2 and board["reward"] == "300.00"
    # Friends' names never appear, only the inviters.
    assert all("Друг" not in r["display_name"] for r in board["items"])


def test_invites_board_among_friends_and_without_invites(client, bot_token):  # noqa: F811
    anya = Api(client, 1001, first_name="Аня")
    anya.post("session")
    me = trader(1001)
    stranger = make("Чужой", 5)
    forecast(make("Друг Чужого", 51, referred_by=stranger), 2)
    code, board = anya.get("rating", by="invites", scope="friends")
    assert code == 200 and board["items"] == [] and board["me"] is None
    friend = make("Енот", 2, referred_by=me)
    forecast(friend, 2)
    _, board = anya.get("rating", by="invites", scope="friends")
    assert [(r["display_name"], r["counted"]) for r in board["items"]] == [(me.display_name, 1)]


# --- Me.contest ---------------------------------------------------------------------------------

def test_contest_shows_until_the_end():
    ends = datetime(2026, 12, 20, 23, 59, 59, tzinfo=MSK)
    with override_settings(CONTEST_ENDS_AT="2026-12-20T23:59:59+03:00", REFERRAL_PREDICTIONS=2):
        state = contest(now=ends - timedelta(hours=1))
        assert state == {"ends_at": "2026-12-20T23:59:59+03:00", "predictions_needed": 2, "reward": "300.00"}
        assert contest(now=ends) is None
    with override_settings(CONTEST_ENDS_AT=""):
        assert contest(now=ends - timedelta(days=1)) is None


def test_me_carries_the_contest(client, bot_token):  # noqa: F811
    later = (timezone.now() + timedelta(days=1)).isoformat()
    with override_settings(CONTEST_ENDS_AT=later):
        code, body = Api(client, 1001, first_name="Аня").post("session")
    assert code == 200 and body["me"]["contest"]["ends_at"] == datetime.fromisoformat(later).isoformat()
    with override_settings(CONTEST_ENDS_AT=(timezone.now() - timedelta(minutes=1)).isoformat()):
        _, body = Api(client, 1001, first_name="Аня").post("session")
    assert body["me"]["contest"] is None
