"""T47: «Доска почёта» — last calendar week's top-3 on the general feed, frames and the bot message (spec E12.3)."""
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext

from market import bot_notifications as notices
from market import honor, rating, services
from market.events import HONOR_SNAPSHOT
from market.models import BotMessage, Event, HonorWeek, LedgerEntry, Notification, Question, Trader, WeeklyTop
from market.tests.test_api import Api, bot_send, bot_token  # noqa: F401 - fixtures
from market.tests.test_chats_base import chat, join, make, new_market

D = Decimal
MSK = ZoneInfo("Europe/Moscow")
pytestmark = pytest.mark.django_db

WEEK = datetime(2026, 11, 9, tzinfo=MSK)             # the ranked week: Monday 9 – Sunday 15 November
MONDAY = datetime(2026, 11, 16, 0, 5, tzinfo=MSK)     # the snapshot runs right after midnight
SUNDAY_LAST_MINUTE = datetime(2026, 11, 15, 23, 59, tzinfo=MSK)
MONDAY_MIDNIGHT = datetime(2026, 11, 16, 0, 0, tzinfo=MSK)


def settle(market, outcome, at):
    services.resolve(market, outcome)
    Question.objects.filter(pk=market.pk).update(resolved_at=at)


def board_of(week=WEEK):
    return [(t.place, t.trader.name) for t in WeeklyTop.objects.filter(week_start=week.date()).select_related("trader")
            .order_by("place")]


@pytest.fixture
def feed():
    """Лиса wins on the feed on Sunday 23:59; Ёж wins a market settled at Monday 00:00 — next week already."""
    author = make("Автор ленты")
    lisa, sova, ezh = make("Лиса", tg=501), make("Сова", tg=502), make("Ёж", tg=503)
    sunday = new_market(author, title="Выпадет ли снег до декабря?")
    monday = new_market(author, title="Сдадут ли мост к зиме?")
    services.buy(lisa, sunday, "yes", D(20))
    services.buy(sova, sunday, "no", D(10))
    services.buy(ezh, monday, "yes", D(30))
    settle(sunday, "yes", SUNDAY_LAST_MINUTE)
    settle(monday, "yes", MONDAY_MIDNIGHT)
    return dict(author=author, lisa=lisa, sova=sova, ezh=ezh, sunday=sunday, monday=monday)


def test_snapshot_takes_last_calendar_week_by_payout_time(feed):
    done = honor.tick(MONDAY)
    assert done["snapshot"] == 1 and done["places"] == 1
    # Сова lost, Ёж's market was paid out at Monday 00:00: only Лиса, and fewer than three places.
    assert board_of() == [(1, "Лиса")]
    top = WeeklyTop.objects.get(week_start=WEEK.date())
    assert top.profit == rating.window_profits(WEEK, MONDAY_MIDNIGHT)[feed["lisa"].pk].quantize(D("0.01")) > 0
    assert top.resolved == 1
    assert HonorWeek.objects.get(week_start=WEEK.date()).places == 1
    event = Event.objects.get(name=HONOR_SNAPSHOT)
    assert event.trader is None and event.props == {"week_start": "2026-11-09", "places": 1}
    # The next week's board counts Ёж's Monday market.
    honor.tick(MONDAY + timedelta(days=7))
    assert board_of(WEEK + timedelta(days=7)) == [(1, "Ёж")]


def test_no_snapshot_before_the_week_is_over(feed):
    honor.tick(datetime(2026, 11, 15, 23, 58, tzinfo=MSK))
    assert not WeeklyTop.objects.filter(week_start=WEEK.date()).exists()
    assert not HonorWeek.objects.filter(week_start=WEEK.date()).exists()


def test_chat_markets_bonuses_and_challenges_do_not_count(feed):
    sova, ezh = feed["sova"], feed["ezh"]
    group, chat_author = chat(), make("Автор чата")
    for t in (chat_author, sova, ezh):
        join(group, t)
    in_chat = new_market(chat_author, group=group)
    services.buy(sova, in_chat, "yes", D(150))
    services.buy(ezh, in_chat, "no", D(150))
    settle(in_chat, "yes", datetime(2026, 11, 12, 12, 0, tzinfo=MSK))
    # Ёж also loses a little on the feed this week, then gets a bonus and a challenge prize tied to that market.
    loss = new_market(feed["author"], title="Будет ли гроза в среду?")
    services.buy(ezh, loss, "yes", D(5))
    settle(loss, "no", datetime(2026, 11, 13, 12, 0, tzinfo=MSK))
    services._record(ezh, LedgerEntry.Kind.FORECAST, D(500), question=loss)
    services._record(ezh, LedgerEntry.Kind.CHALLENGE_PAYOUT, D(500), question=loss)
    honor.tick(MONDAY)
    assert board_of() == [(1, "Лиса")]


def test_zero_and_negative_profit_never_make_the_board(feed):
    lisa, sova = feed["lisa"], feed["sova"]
    with patch("market.rating.window_profits", return_value={lisa.pk: D(0), sova.pk: D("-5")}):
        honor.tick(MONDAY)
    assert board_of() == []
    assert HonorWeek.objects.get(week_start=WEEK.date()).places == 0


@pytest.fixture
def tied():
    """Four people with the same profit: Аня has two resolved predictions, the rest one each."""
    author = make("Автор ленты")
    anya, boris, vera, gleb = (make(n) for n in ("Аня", "Борис", "Вера", "Глеб"))
    first = new_market(author, title="Выпадет ли снег до декабря?")
    second = new_market(author, title="Сдадут ли мост к зиме?")
    for t in (anya, boris, vera, gleb):
        services.buy(t, first, "yes", D(10))
    services.buy(anya, second, "no", D(10))
    settle(first, "yes", datetime(2026, 11, 10, 12, 0, tzinfo=MSK))
    settle(second, "yes", datetime(2026, 11, 11, 12, 0, tzinfo=MSK))
    # Registration: Глеб first, then Вера, then Борис.
    for days, t in ((30, gleb), (20, vera), (10, boris)):
        Trader.objects.filter(pk=t.pk).update(created_at=MONDAY - timedelta(days=days))
    profits = {t.pk: D(50) for t in (anya, boris, vera, gleb)}
    profits[author.pk] = D(80)   # creator income alone: no resolved prediction, so no place
    return profits


def test_ties_go_to_more_resolved_predictions_then_earlier_registration(tied):
    with patch("market.rating.window_profits", return_value=tied):
        honor.tick(MONDAY)
    assert board_of() == [(1, "Аня"), (2, "Глеб"), (3, "Вера")]
    assert [t.resolved for t in WeeklyTop.objects.filter(week_start=WEEK.date())] == [2, 1, 1]


def test_resolved_threshold_comes_from_settings(tied):
    with override_settings(HONOR_MIN_RESOLVED=2), patch("market.rating.window_profits", return_value=tied):
        honor.tick(MONDAY)
    assert board_of() == [(1, "Аня")]


def test_empty_week_is_remembered_and_not_recomputed():
    assert honor.tick(MONDAY) == {"snapshot": 1, "places": 0}
    assert HonorWeek.objects.get(week_start=WEEK.date()).places == 0
    with patch("market.rating.window_profits") as profits, CaptureQueriesContext(connection) as queries:
        assert honor.tick(MONDAY + timedelta(minutes=1)) == {}
    profits.assert_not_called()
    assert len(queries) <= 2
    assert Event.objects.filter(name=HONOR_SNAPSHOT).count() == 1


def test_late_snapshot_gives_the_same_board(feed):
    # This week Сова wins big on Tuesday; a snapshot made on Thursday still ranks only last week.
    other = new_market(feed["author"], title="Будет ли гроза в среду?")
    services.buy(feed["sova"], other, "yes", D(100))
    settle(other, "yes", datetime(2026, 11, 17, 12, 0, tzinfo=MSK))
    honor.tick(datetime(2026, 11, 19, 12, 0, tzinfo=MSK))
    assert board_of() == [(1, "Лиса")]


def test_snapshot_is_frozen_and_never_duplicated(feed):
    honor.tick(MONDAY)
    before = list(WeeklyTop.objects.values_list("week_start", "place", "trader", "profit"))
    # A revised outcome later: the Monday market moves into the week; the board stays as it was.
    Question.objects.filter(pk=feed["monday"].pk).update(resolved_at=datetime(2026, 11, 14, tzinfo=MSK))
    honor.tick(MONDAY + timedelta(minutes=1))
    honor.tick(MONDAY + timedelta(hours=10))
    assert list(WeeklyTop.objects.values_list("week_start", "place", "trader", "profit")) == before
    assert HonorWeek.objects.count() == 1 and Event.objects.filter(name=HONOR_SNAPSHOT).count() == 1


def test_a_second_worker_writes_nothing(feed):
    real = honor.standings

    def other_worker_wins(start, end):
        rows = real(start, end)
        HonorWeek.objects.create(week_start=start.date(), places=0)   # committed by the other process meanwhile
        return rows

    with patch("market.honor.standings", side_effect=other_worker_wins):
        assert honor.snapshot(WEEK) is None
    assert not WeeklyTop.objects.exists()
    assert not Event.objects.filter(name=HONOR_SNAPSHOT).exists()


def test_the_three_hear_after_nine_and_quiet_mode_mutes(feed, bot_send):
    feed["lisa"].notify_prefs = {"quiet": True}
    feed["lisa"].save(update_fields=["notify_prefs"])
    with patch("market.rating.window_profits",
               return_value={feed["lisa"].pk: D(40), feed["sova"].pk: D("12.5")}):
        assert honor.tick(MONDAY)["notified"] == 2
    tops = {t.trader_id: t for t in WeeklyTop.objects.all()}
    assert all(t.notified_at == MONDAY for t in tops.values())
    # Both get the inbox entry; quiet Лиса gets no bot message.
    assert Notification.objects.filter(kind="honor").count() == 2
    sova_note = Notification.objects.get(kind="honor", recipient=feed["sova"])
    assert "2-е место" in sova_note.text and "+12,5 монет" in sova_note.text and "серебряная" in sova_note.text
    assert list(BotMessage.objects.filter(kind="honor").values_list("trader", flat=True)) == [feed["sova"].pk]
    # Queued after midnight: the quiet hours hold it until 09:00 Moscow.
    notices.flush(MONDAY + timedelta(minutes=1))
    bot_send.assert_not_called()
    notices.flush(datetime(2026, 11, 16, 9, 0, tzinfo=MSK))
    bot_send.assert_called_once()
    assert bot_send.call_args.args[0] == 502 and "Ты на доске почёта" in bot_send.call_args.args[1]
    # A repeat tick queues nothing new.
    assert "notified" not in honor.tick(MONDAY + timedelta(hours=10))
    assert BotMessage.objects.filter(kind="honor").count() == 1


# --- frames and the «Топ-3 прошлой недели» block -------------------------------------------------

def place(trader, number, week=None, profit="100.00"):
    week = week or honor.current_week()
    return WeeklyTop.objects.create(week_start=week, place=number, trader=trader, profit=D(profit), resolved=1)


def row(board, name):
    return next(r for r in board["items"] if r["display_name"] == name)


def test_frames_in_the_general_rating_but_not_in_a_chat(feed):
    lisa, sova, ezh = feed["lisa"], feed["sova"], feed["ezh"]
    place(lisa, 1)
    place(sova, 2)
    place(ezh, 1, week=honor.current_week() - timedelta(days=7))   # two weeks ago: the frame is gone
    board = rating.leaderboard(sova)
    assert row(board, "Лиса")["frame"] == "gold" and row(board, "Сова")["frame"] == "silver"
    assert row(board, "Ёж")["frame"] is None
    assert board["me"]["frame"] == "silver"
    group = chat()
    for t in (lisa, sova):
        join(group, t)
    in_chat = rating.leaderboard(sova, group=group)
    assert all(r["frame"] is None for r in in_chat["items"]) and in_chat["me"]["frame"] is None


@pytest.mark.usefixtures("bot_token")
def test_rating_api_has_frames_and_the_honor_block(client, feed):
    api = Api(client, 1001, first_name="Аня")
    api.post("session")
    me = Trader.objects.get(telegram_chat_id=1001)
    code, board = api.get("rating")
    assert code == 200 and board["honor"] == {"week_start": honor.current_week().isoformat(), "places": []}
    place(feed["lisa"], 1, profit="340.5")
    place(me, 2)
    for scope in ("all", "friends"):
        code, board = api.get("rating", scope=scope)
        assert code == 200
        assert board["honor"]["places"] == [
            {"place": 1, "display_name": "Лиса", "photo_url": None, "profit": "340.50", "is_me": False},
            {"place": 2, "display_name": me.display_name, "photo_url": None, "profit": "100.00", "is_me": True}]
        assert board["me"]["frame"] == "silver"
    code, board = api.get("rating")
    assert row(board, "Лиса")["frame"] == "gold"
    code, data = api.get("me")
    assert code == 200 and data["frame"] == "silver"


@pytest.mark.usefixtures("bot_token")
def test_chat_rating_api_has_no_honor_block(client, feed):
    api = Api(client, 1001, first_name="Аня")
    api.post("session")
    me = Trader.objects.get(telegram_chat_id=1001)
    group = chat()
    join(group, me)
    place(me, 1)
    code, board = api.get(f"chats/{group.code}/rating")
    assert code == 200 and "honor" not in board
    assert board["me"] is None or board["me"]["frame"] is None
    assert all(r["frame"] is None for r in board["items"])


@pytest.mark.usefixtures("bot_token")
def test_market_author_carries_the_frame(client, feed):
    api = Api(client, 1001, first_name="Аня")
    api.post("session")
    author = feed["author"]
    market = new_market(author, title="Растает ли лёд к марту?")
    Question.objects.filter(pk=market.pk).update(publication_state="approved")
    code, data = api.get(f"markets/{market.pk}")
    assert code == 200 and data["author"]["frame"] is None
    place(author, 3)
    code, data = api.get(f"markets/{market.pk}")
    assert data["author"]["frame"] == "bronze"
