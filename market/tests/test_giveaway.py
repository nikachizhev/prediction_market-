"""Giveaway 18–30.12.2026: who plays, how tickets add up, the published list and the screen's API."""
from datetime import timedelta
from decimal import Decimal as D
from io import StringIO

import pytest
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from market import giveaway, services
from market.models import Group, Question, Trade, Trader
from market.tests.test_api import Api, bot_token, trader  # noqa: F401 - fixture

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def running():
    now = timezone.now()
    with override_settings(GIVEAWAY_STARTS_AT=(now - timedelta(days=3)).isoformat(),
                           GIVEAWAY_ENDS_AT=(now + timedelta(days=3)).isoformat(),
                           GIVEAWAY_DRAW_AT=(now + timedelta(days=4)).isoformat(),
                           GIVEAWAY_EXCLUDED_TELEGRAM_IDS=frozenset(), GIVEAWAY_DISQUALIFIED=frozenset()):
        yield


_ids = iter(range(10_000, 99_999))


def person(name="Аня", **kw):
    return Trader.objects.create(name=name, pseudonym=name, balance=D(5000), telegram_chat_id=next(_ids), **kw)


def market(creator=None, title=None):
    creator = creator or person("Автор")
    return Question.objects.create(title=title or f"Рынок {next(_ids)}", resolution_criteria="c",
                                   kind=Question.Kind.LMSR, b=144, creator=creator)


def play(who, markets=3, per_market=2, amount=10):
    """`markets` × `per_market` forecasts in other authors' markets; returns the markets."""
    made = [market() for _ in range(markets)]
    for q in made:
        for _ in range(per_market):
            services.buy(who, q, "yes", amount)
    return made


def table():
    return giveaway.standings()


# --- who plays ----------------------------------------------------------------------------------

def test_five_forecasts_in_three_markets_make_a_player():
    anya = person()
    play(anya, markets=3, per_market=2)  # 6 forecasts
    s = table()[anya.pk]
    assert s.plays and s.eligible and s.forecasts == 6 and len(s.markets) == 3
    assert s.parts() == {"friends": 0, "markets": 0, "days": 1} and s.tickets == 1


@pytest.mark.parametrize("markets, per_market", [(2, 3), (4, 1)])
def test_too_few_markets_or_forecasts_is_not_playing(markets, per_market):
    anya = person()
    play(anya, markets=markets, per_market=per_market)
    s = table()[anya.pk]
    assert not s.plays and s.tickets == 0


def test_small_purchases_sales_chats_and_old_forecasts_do_not_count():
    anya = person()
    play(anya, markets=3, per_market=1)
    tiny = market()
    services.buy(anya, tiny, "yes", 9)
    services.sell(anya, tiny, "yes", Trade.objects.filter(trader=anya, question=tiny).get().shares)
    chat = Group.objects.create(name="Чат", kind="chat", telegram_chat_id=-1, code="c1", bot_active=True)
    in_chat = market()
    services.buy(anya, in_chat, "yes", 10)
    Question.objects.filter(pk=in_chat.pk).update(group=chat)
    old = market()
    services.buy(anya, old, "yes", 10)
    Trade.objects.filter(question=old).update(created_at=timezone.now() - timedelta(days=10))
    assert table()[anya.pk].forecasts == 3


def test_days_with_a_forecast_give_tickets_up_to_the_cap():
    anya = person()
    play(anya, markets=3, per_market=2)
    trades = list(Trade.objects.filter(trader=anya).order_by("pk"))
    for i, t in enumerate(trades[:3]):
        Trade.objects.filter(pk=t.pk).update(created_at=timezone.now() - timedelta(days=i))
    assert table()[anya.pk].parts()["days"] == 3
    with override_settings(GIVEAWAY_DAYS_CAP=2):
        assert table()[anya.pk].parts()["days"] == 2


# --- friends and markets -------------------------------------------------------------------------

def test_a_friend_who_plays_gives_the_inviter_two_tickets():
    anya = person()
    play(anya)
    playing, idle = person("Друг", referred_by=anya), person("Тихий", referred_by=anya)
    play(playing)
    play(idle, markets=1, per_market=1)
    old = person("Старый", referred_by=anya)
    Trader.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=10))
    play(old)
    s = table()[anya.pk]
    assert s.friends == 1 and s.parts()["friends"] == 2


def test_an_inviter_who_does_not_play_holds_no_tickets_yet():
    anya = person()
    play(person("Друг", referred_by=anya))
    s = table()[anya.pk]
    assert s.friends == 1 and not s.eligible and s.tickets == 0


def test_friends_are_capped():
    anya = person()
    play(anya)
    for i in range(3):
        play(person(f"Друг {i}", referred_by=anya))
    with override_settings(GIVEAWAY_FRIENDS_CAP=2):
        assert table()[anya.pk].parts()["friends"] == 4


def test_own_market_with_five_playing_participants_gives_two_tickets():
    anya = person()
    play(anya)
    mine, small = market(anya), market(anya)
    for i in range(5):
        p = person(f"Игрок {i}")
        play(p)
        services.buy(p, mine, "yes", 10)
        if i < 4:
            services.buy(p, small, "yes", 10)
    lurker = person("Зевака")
    services.buy(lurker, small, "yes", 10)  # does not play: does not count
    s = table()[anya.pk]
    assert s.big_markets == 1 and s.parts()["markets"] == 2


def test_hidden_annulled_and_chat_markets_do_not_count():
    anya = person()
    play(anya)
    markets = [market(anya) for _ in range(3)]
    for i in range(5):
        p = person(f"Игрок {i}")
        play(p)
        for q in markets:
            services.buy(p, q, "yes", 10)
    assert table()[anya.pk].big_markets == 3
    chat = Group.objects.create(name="Чат", kind="chat", telegram_chat_id=-1, code="c1", bot_active=True)
    Question.objects.filter(pk=markets[0].pk).update(hidden_at=timezone.now())
    Question.objects.filter(pk=markets[1].pk).update(status=Question.Status.ANNULLED)
    Question.objects.filter(pk=markets[2].pk).update(group=chat)
    assert table()[anya.pk].big_markets == 0


def test_the_team_plays_without_tickets_and_still_counts_for_others():
    anya = person()
    play(anya)
    teammate = person("Кирилл", referred_by=anya)
    play(teammate)
    with override_settings(GIVEAWAY_EXCLUDED_TELEGRAM_IDS=frozenset({teammate.telegram_chat_id})):
        t = table()
        assert t[teammate.pk].plays and not t[teammate.pk].eligible and t[teammate.pk].tickets == 0
        assert t[anya.pk].friends == 1


def test_a_disqualified_account_holds_nothing_and_counts_for_nobody():
    anya = person()
    play(anya)
    farm = person("Ферма", referred_by=anya)
    play(farm)
    with override_settings(GIVEAWAY_DISQUALIFIED=frozenset({farm.pk})):
        t = table()
        assert t[farm.pk].tickets == 0 and t[anya.pk].friends == 0


def test_nothing_when_the_giveaway_is_off():
    anya = person()
    play(anya)
    with override_settings(GIVEAWAY_ENDS_AT=""):
        assert giveaway.standings() == {} and not giveaway.visible()


# --- the published list and the draw -------------------------------------------------------------

def test_ticket_numbers_run_in_order_of_registration():
    a, b, c = person("А"), person("Б"), person("В")
    play(a)
    play(c)
    play(b, markets=1, per_market=1)  # does not play
    first = Trade.objects.filter(trader=c).order_by("pk").first()
    Trade.objects.filter(pk=first.pk).update(created_at=timezone.now() - timedelta(days=1))
    rows = giveaway.ticket_list()
    assert [(n, s.trader_id, first, last) for n, s, first, last in rows] == [(1, a.pk, 1, 1), (2, c.pk, 2, 3)]
    assert giveaway.holder(3, rows)[1].trader_id == c.pk and giveaway.holder(4, rows) is None


def test_report_public_list_has_no_names_and_pick_finds_the_holder():
    a = person("Секретное Имя")
    play(a)
    out = StringIO()
    call_command("giveaway_report", "--public", stdout=out)
    assert "Секретное Имя" not in out.getvalue() and "№1" in out.getvalue() and "всего билетов: 1" in out.getvalue()
    out = StringIO()
    call_command("giveaway_report", "--pick", "1", stdout=out)
    assert "Секретное Имя" in out.getvalue() and str(a.telegram_chat_id) in out.getvalue()


def test_report_flags_friends_who_bet_on_the_inviter():
    anya = person("Аня")
    play(anya)
    mine = [market(anya) for _ in range(3)]
    for i in range(2):
        f = person(f"Друг {i}", referred_by=anya)
        for q in mine:
            services.buy(f, q, "yes", 10)
            services.buy(f, q, "yes", 10)
    out = StringIO()
    call_command("giveaway_report", stdout=out)
    assert "друзья ставят на автора: 100%" in out.getvalue()


# --- API -----------------------------------------------------------------------------------------

def test_api_shows_my_tickets_and_the_rules(client, bot_token):  # noqa: F811
    api = Api(client, 1001, first_name="Аня")
    api.post("session")
    me = trader(1001)
    Trader.objects.filter(pk=me.pk).update(balance=D(5000))
    me.refresh_from_db()
    play(me, markets=2, per_market=2)
    code, body = api.get("giveaway")
    assert code == 200
    assert body["prizes"] == ["iPhone SE", "GTA: San Andreas", "Motorola RAZR V3"]
    assert "первого поколения (2016)" in body["prizes_note"] and "раскладушка" in body["prizes_note"]
    assert body["me"] == {"plays": False, "eligible": False, "excluded": False, "forecasts": 4, "markets": 2,
                          "days": 1, "friends": 0, "big_markets": 0, "tickets": 0,
                          "parts": {"friends": 0, "markets": 0, "days": 0}}
    assert body["rules"]["min_forecasts"] == 5 and body["rules"]["min_markets"] == 3
    play(me, markets=1, per_market=1)
    _, body = api.get("giveaway")
    assert body["me"]["plays"] and body["me"]["tickets"] == 1
    assert body["participants"] == 1 and body["tickets_total"] == 1 and body["collecting"]


def test_me_announces_the_giveaway_only_while_visible(client, bot_token):  # noqa: F811
    _, body = Api(client, 1001, first_name="Аня").post("session")
    assert body["me"]["giveaway"]["prizes"][0] == "iPhone SE"
    past = timezone.now() - timedelta(days=5)
    with override_settings(GIVEAWAY_STARTS_AT=(past - timedelta(days=9)).isoformat(),
                           GIVEAWAY_ENDS_AT=(past - timedelta(days=2)).isoformat(), GIVEAWAY_DRAW_AT=past.isoformat()):
        _, body = Api(client, 1001, first_name="Аня").post("session")
        assert body["me"]["giveaway"] is None
        code, _ = Api(client, 1001, first_name="Аня").get("giveaway")
        assert code == 404
