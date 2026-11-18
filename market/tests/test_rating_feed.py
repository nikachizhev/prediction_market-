"""T55: the general rating counts only the general feed; «Неделя» is a calendar week (spec E5, E12.3)."""
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from market import rating, resolution, services
from market.models import LedgerEntry, Question
from market.tests.test_api import Api, bot_send, bot_token  # noqa: F401 - fixtures
from market.tests.test_chats_base import chat, join, make, new_market

D = Decimal
MSK = ZoneInfo("Europe/Moscow")
pytestmark = pytest.mark.django_db


@pytest.fixture
def people():
    """Сова and Ёж pump each other in their own chat; Лиса plays only on the general feed."""
    group, author, feed_author = chat(), make("Автор"), make("Автор ленты")
    sova, ezh, lisa = make("Сова"), make("Ёж"), make("Лиса")
    for t in (author, sova, ezh):
        join(group, t)
    in_chat = new_market(author, group=group)
    public = new_market(feed_author, title="Выпадет ли снег до декабря?")
    services.buy(sova, in_chat, "yes", D(150))
    services.buy(ezh, in_chat, "no", D(150))
    services.buy(lisa, public, "yes", D(20))
    services.buy(sova, public, "no", D(10))
    services.resolve(in_chat, "yes")
    services.resolve(public, "yes")
    return dict(group=group, sova=sova, ezh=ezh, lisa=lisa, in_chat=in_chat, public=public, author=author)


def row(board, name):
    return next((r for r in board["items"] if r["display_name"] == name), None)


@pytest.mark.parametrize("period", ["all", "week", "month"])
def test_general_rating_leaves_chat_markets_out(people, period):
    board = rating.leaderboard(None, period=period)
    sova = row(board, "Сова")
    # Сова won 150 → about +100 in the chat but lost 10 on the feed: only the loss counts here.
    assert D(sova["profit"]) < 0
    assert board["items"][0]["display_name"] == "Лиса"
    assert D(row(board, "Лиса")["profit"]) > 0
    assert sova["predictions"] == 1  # the chat market is not a prediction of the general board


def test_friends_rating_leaves_chat_markets_out(people):
    sova, ezh = people["sova"], people["ezh"]
    ezh.referred_by = sova
    ezh.save(update_fields=["referred_by"])
    board = rating.leaderboard(sova, scope="friends")
    assert D(board["me"]["profit"]) < 0
    assert row(board, "Ёж")["predictions"] == 0


def test_chat_rating_still_counts_its_own_markets(people):
    board = rating.leaderboard(None, group=people["group"])
    assert D(row(board, "Сова")["profit"]) > 0
    assert D(row(board, "Сова")["profit"]) == rating.realized_profit(people["sova"], None, people["group"])


def test_accuracy_board_leaves_chat_markets_out(people):
    assert rating.accuracy(people["sova"]) == (0, 1)
    assert rating.accuracy(people["sova"], group=people["group"]) == (1, 1)


def test_feed_profit_subtracts_chat_entries_positions_and_subsidy(people):
    sova, author, group = people["sova"], people["author"], people["group"]
    total, feed = services.profit(sova), services.profit(sova, feed_only=True)
    assert feed == -D(10) * 1  # bought NO for 10 (fee included) on the feed, the feed market resolved YES
    assert total - feed == rating.realized_profit(sova, None, group) > 0
    # An open chat market: the position and the frozen subsidy stay out of the feed profit too.
    open_chat = new_market(author, group=group, title="Будет ли пара в субботу?")
    services.buy(sova, open_chat, "yes", D(30))
    assert services.profit(sova, feed_only=True) == feed
    # The author runs markets only in the chat: fee income and the frozen subsidy are not general-feed profit.
    assert services.profit(author) > 0 and services.profit(author, feed_only=True) == D(0)


def test_feed_profit_ignores_bonuses_and_counts_feed_creator_income(people):
    lisa = people["lisa"]
    before = services.profit(lisa, feed_only=True)
    services._record(lisa, LedgerEntry.Kind.FORECAST, D(5))
    lisa.balance += D(5)
    lisa.save(update_fields=["balance"])
    assert services.profit(lisa, feed_only=True) == before
    assert services.profit(lisa) == services.profit(lisa, feed_only=True)


def test_week_is_the_calendar_week_in_moscow():
    wednesday = datetime(2026, 11, 18, 15, 0, tzinfo=MSK)
    assert rating.week_start(wednesday) == datetime(2026, 11, 16, 0, 0, tzinfo=MSK)
    assert rating.week_ends_in_days(wednesday) == 4
    monday_midnight = datetime(2026, 11, 16, 0, 0, tzinfo=MSK)
    assert rating.week_start(monday_midnight) == monday_midnight
    assert rating.week_ends_in_days(monday_midnight) == 7
    sunday_late = datetime(2026, 11, 22, 23, 30, tzinfo=MSK)
    assert rating.week_start(sunday_late) == monday_midnight and rating.week_ends_in_days(sunday_late) == 0
    # Sunday 23:30 UTC is already Monday in Moscow.
    utc_sunday = datetime(2026, 11, 22, 22, 30, tzinfo=ZoneInfo("UTC"))
    assert rating.week_start(utc_sunday) == datetime(2026, 11, 23, 0, 0, tzinfo=MSK)


def test_week_tab_counts_only_this_calendar_week(people):
    last_week = rating.week_start() - timedelta(hours=1)
    Question.objects.filter(pk=people["public"].pk).update(resolved_at=last_week)
    board = rating.leaderboard(None, period="week")
    assert D(row(board, "Лиса")["profit"]) == 0
    assert row(board, "Лиса")["predictions"] == 0


def test_window_profits_has_both_bounds_and_one_query(people):
    public, lisa = people["public"], people["lisa"]
    start = rating.week_start(timezone.now()) - timedelta(days=7)
    end = start + timedelta(days=7)
    Question.objects.filter(pk=public.pk).update(resolved_at=start + timedelta(days=2))
    with CaptureQueriesContext(connection) as queries:
        profits = rating.window_profits(start, end)
    assert len(queries) == 1
    assert profits[lisa.pk] > 0 and profits[lisa.pk] == rating.realized_profit(lisa, start, until=end)
    assert people["sova"].pk in profits and profits[people["sova"].pk] == -D(10)
    # The chat market resolved now: outside the window, and never on the general board anyway.
    assert rating.window_profits(end, end + timedelta(days=30)).get(lisa.pk) is None
    assert rating.window_profits(None, group=people["group"])[people["sova"].pk] > 0


@pytest.mark.usefixtures("bot_token")
def test_rating_api_tells_how_many_days_the_week_has_left(client):
    api = Api(client, 1001, first_name="Аня")
    api.post("session")
    code, board = api.get("rating", period="week")
    assert code == 200 and board["week_ends_in_days"] == rating.week_ends_in_days()


@pytest.mark.usefixtures("bot_token")
def test_brag_route_exists(client):
    api = Api(client, 1001, first_name="Аня")
    api.post("session")
    code, _ = api.post("markets/999999/brag")
    assert code == 404  # T49: the route works; an unknown market is 404


def test_worker_calls_badges_and_honor(monkeypatch):
    from market import badges, honor
    monkeypatch.setattr(badges, "tick", lambda now=None: {"given": 2})
    monkeypatch.setattr(honor, "tick", lambda now=None: {"snapshots": 1})
    monkeypatch.setattr(resolution, "_bot", lambda: type("Bot", (), {})())
    done = resolution.tick()
    assert done["badges_given"] == 2 and done["honor_snapshots"] == 1
