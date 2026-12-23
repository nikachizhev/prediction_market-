"""T49: «Карточка-хвастовство» (spec E12.5) — net result, chance, can_brag, POST brag, `-b<id>` links, open_now."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.test import override_settings
from django.utils import timezone

from market import services, share
from market.events import BRAG_OPEN, BRAG_SHARE
from market.miniapp_auth import _referrer, brag_market
from market.models import Event, Group, GroupMembership, LedgerEntry, Question, Trade, Trader
from market.telegram import TelegramError
from market.tests.test_api import Api, bot_send, bot_token  # noqa: F401 - fixtures
from market.tests.test_chats_base import chat, join

D = Decimal
pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("bot_token")]
ANYA, BORIS, VERA, NEWBIE = 3001, 3002, 3003, 3004


@pytest.fixture(autouse=True)
def app_name():
    with override_settings(TELEGRAM_APP_NAME="app"):
        yield


@pytest.fixture(autouse=True)
def no_network():
    """Telegram is never reached; a test that needs an answer patches it again."""
    with patch("market.telegram.api", side_effect=TelegramError("offline")):
        yield


@pytest.fixture
def anya(client):
    api = Api(client, ANYA, first_name="Аня")
    api.post("session")
    return api


@pytest.fixture
def boris(client):
    api = Api(client, BORIS, first_name="Борис")
    api.post("session")
    return api


@pytest.fixture
def vera(client):
    api = Api(client, VERA, first_name="Вера")
    api.post("session")
    return api


def person(tg_id) -> Trader:
    return Trader.objects.get(telegram_chat_id=tg_id)


def new_market(creator: Trader, **kw) -> Question:
    now = timezone.now()
    args = dict(title="Будет снег до декабря?", criteria="Росгидромет", category="fun",
                closes_at=now + timedelta(days=2), resolves_at=now + timedelta(days=3))
    args.update(kw)
    return services.create_market(creator, **args)


def direct_market(creator: Trader, title: str, group: Group | None = None) -> Question:
    """A market made directly (no daily limit); with an old-site private group only its members see it."""
    return Question.objects.create(title=title, resolution_criteria="Росгидромет", creator=creator, group=group,
                                   deadline=timezone.now() + timedelta(days=2))


def balance(trader: Trader) -> Decimal:
    trader.refresh_from_db()
    return trader.balance


def fresh(q: Question) -> Question:
    return Question.objects.select_related("group").get(pk=q.pk)


# --- net result and chance ------------------------------------------------------------------------------

def test_net_result_counts_purchases_sales_and_payout(anya, boris):
    a = person(ANYA)
    q = new_market(person(BORIS))
    before = balance(a)
    services.buy(a, q, "yes", D(100))
    services.buy(a, q, "no", D(30))
    held = q.positions.get(trader=a).yes_shares
    services.sell(a, q, "yes", held / 2)
    services.resolve(q, "yes")
    net = share.net_result(a, fresh(q))
    assert net == balance(a) - before
    kinds = set(LedgerEntry.objects.filter(trader=a, question=q).values_list("kind", flat=True))
    assert kinds == {"buy", "sell", "payout"}


def test_net_result_sums_all_options(anya, boris):
    a = person(ANYA)
    root = new_market(person(BORIS), options=["Аня", "Борис", "Вера"])
    first, second, third = root.submarkets.order_by("id")
    before = balance(a)
    services.buy(a, first, "yes", D(60))
    services.buy(a, second, "no", D(40))
    services.buy(a, third, "yes", D(20))
    services.close_betting(fresh(root))
    services._resolve_family(fresh(root), [fresh(first), fresh(second), fresh(third)],
                             {first.pk: "yes", second.pk: "no", third.pk: "no"})
    root = fresh(root)
    assert share.net_result(a, root) == balance(a) - before
    # An option opens the same result as the whole market.
    assert share.net_result(a, fresh(first)) == share.net_result(a, root)
    assert share.can_brag(a, root)


def test_low_chance_is_shown(anya, boris, vera):
    a, v = person(ANYA), person(VERA)
    q = new_market(person(BORIS))
    for _ in range(2):
        services.buy(v, q, "no", D(150))
    trade = services.buy(a, q, "yes", D(40))
    services.resolve(q, "yes")
    q = fresh(q)
    price = (trade.cost - trade.fee) / trade.shares
    assert share.win_chance(a, q) == pytest.approx(float(price))
    assert price < D("0.5")
    net = share.net_result(a, q)
    text = share.brag_text(a, q)
    headline, title = text.split("\n")
    assert headline.startswith(f"Угадал с шансом {round(price * 100)}%, +")
    assert headline.endswith(" монет") or headline.endswith(" монеты") or headline.endswith(" монета")
    assert title == q.title
    assert net > 0


def test_high_chance_is_not_shown(anya, boris, vera):
    a, v = person(ANYA), person(VERA)
    q = new_market(person(BORIS))
    services.buy(v, q, "yes", D(150))
    services.buy(a, q, "yes", D(50))
    services.resolve(q, "yes")
    q = fresh(q)
    assert share.win_chance(a, q) >= 0.5
    assert share.brag_text(a, q).split("\n")[0].startswith("Угадал: +")


@pytest.mark.parametrize("net, chance, text", [
    (D("340"), 0.12, "Угадал с шансом 12%, +340 монет"),
    (D("12"), 0.5, "Угадал: +12 монет"),
    (D("12"), 0.495, "Угадал: +12 монет"),  # 50% when rounded: no chance from 50% on
    (D("21"), 0.3, "Угадал с шансом 30%, +21 монета"),
    (D("3"), None, "Заработал: +3 монеты"),
    (D("12.5"), 0.2, "Угадал с шансом 20%, +12,5 монеты"),
    (D("5"), 0.001, "Угадал с шансом 1%, +5 монет"),
])
def test_headline(net, chance, text):
    assert share.brag_headline(net, chance) == text


def test_chance_is_average_price_of_held_winning_shares(anya, boris, vera):
    a, v = person(ANYA), person(VERA)
    q = new_market(person(BORIS))
    first = services.buy(a, q, "yes", D(40))
    services.buy(v, q, "no", D(150))
    second = services.buy(a, q, "yes", D(40))
    # A sale at the average price leaves the average of what is held as it was.
    services.sell(a, q, "yes", (first.shares + second.shares) / 3)
    services.buy(a, q, "no", D(20))  # the losing side does not change the chance
    services.resolve(q, "yes")
    expected = (first.cost - first.fee + second.cost - second.fee) / (first.shares + second.shares)
    assert share.win_chance(a, fresh(q)) == pytest.approx(float(expected), rel=1e-6)


def test_chance_starts_anew_after_selling_everything(anya, boris, vera):
    a, v = person(ANYA), person(VERA)
    q = new_market(person(BORIS))
    first = services.buy(a, q, "yes", D(40))
    services.sell(a, q, "yes", first.shares)
    services.buy(v, q, "no", D(150))
    again = services.buy(a, q, "yes", D(40))
    services.resolve(q, "yes")
    assert share.win_chance(a, fresh(q)) == pytest.approx(float((again.cost - again.fee) / again.shares))


@pytest.mark.parametrize("remainder", [D(0), D("0.000001")])
def test_sale_profit_is_not_a_winning_prediction_without_a_payout(anya, boris, vera, remainder):
    a = person(ANYA)
    q = new_market(person(BORIS))
    bought = services.buy(a, q, "yes", 50)
    services.buy(person(VERA), q, "yes", 100)
    sale = services.sell(a, q, "yes", bought.shares - remainder)
    if not remainder:
        # A worker's wall clock can lag behind the one that recorded the buy.
        Trade.objects.filter(pk=sale.pk).update(created_at=bought.created_at - timedelta(seconds=1))
    q = services.resolve(q, "yes")
    assert not q.payouts.filter(trader=a).exists()
    assert share.brag_text(a, q).startswith("Заработал: +14,54 ")


@pytest.mark.parametrize("sell,outcome,settled_before_journal,expected", [
    (True, "yes", False, D("-1.99")),
    (False, "yes", False, D("35.49")),
    (False, "no", False, D("-50.00")),
    (False, "yes", True, D("35.49")),
])
def test_purchases_predating_the_journal_count_in_both_card_and_receipt(
    anya, boris, sell, outcome, settled_before_journal, expected,
):
    a = person(ANYA)
    q = new_market(person(BORIS))
    bought = services.buy(a, q, "yes", 50)
    a.ledger.filter(question=q, kind="buy").delete()
    if sell:
        services.sell(a, q, "yes", bought.shares)
    q = services.resolve(q, outcome)
    if settled_before_journal:
        a.ledger.filter(question=q, kind="payout").delete()
    assert share.net_result(a, q) == expected
    data = anya.get(f"markets/{q.pk}")[1]
    assert data["can_brag"] == (expected > 0)
    assert D(data["settlement_receipt"]["total"]) == expected


def test_no_winning_shares_held_means_no_chance(anya, boris):
    a = person(ANYA)
    q = new_market(person(BORIS))
    trade = services.buy(a, q, "yes", D(40))
    services.sell(a, q, "yes", trade.shares)
    services.resolve(q, "yes")
    assert share.win_chance(a, fresh(q)) is None


# --- can_brag ---------------------------------------------------------------------------------------------

def test_can_brag_only_for_a_win(anya, boris, vera):
    a, v = person(ANYA), person(VERA)
    q = new_market(person(BORIS))
    services.buy(a, q, "yes", D(50))
    services.buy(v, q, "no", D(50))
    code, data = anya.get(f"markets/{q.pk}")
    assert code == 200 and data["can_brag"] is False  # still open
    assert "open_now" not in data
    services.resolve(q, "yes")
    assert anya.get(f"markets/{q.pk}")[1]["can_brag"] is True
    assert vera.get(f"markets/{q.pk}")[1]["can_brag"] is False   # lost
    assert boris.get(f"markets/{q.pk}")[1]["can_brag"] is False  # no trades: zero


def test_can_brag_false_when_net_is_zero_or_below(anya, boris, vera):
    a = person(ANYA)
    q = new_market(person(BORIS))
    # Bought the winner, then sold it at a loss: net below zero though the side was right.
    trade = services.buy(a, q, "yes", D(100))
    services.buy(person(VERA), q, "no", D(150))
    services.sell(a, q, "yes", trade.shares)
    services.resolve(q, "yes")
    assert share.net_result(a, fresh(q)) < 0
    assert anya.get(f"markets/{q.pk}")[1]["can_brag"] is False


def test_can_brag_false_for_annulled(anya, boris):
    a = person(ANYA)
    q = new_market(person(BORIS))
    services.buy(a, q, "yes", D(50))
    services.annul(q)
    code, data = anya.get(f"markets/{q.pk}")
    assert code == 200 and data["can_brag"] is False
    assert "open_now" in data


def test_can_brag_false_for_chat_market(anya, boris):
    a, b = person(ANYA), person(BORIS)
    group = chat()
    join(group, a)
    join(group, b)
    q = new_market(b, group=group)
    services.buy(a, q, "yes", D(50))
    services.resolve(q, "yes")
    assert share.net_result(a, fresh(q)) > 0
    code, data = anya.get(f"markets/{q.pk}")
    assert code == 200 and data["can_brag"] is False
    with patch("market.telegram.api") as api:
        code, data = anya.post(f"markets/{q.pk}/brag")
    assert code == 400 and data["error"]
    api.assert_not_called()


# --- POST /brag --------------------------------------------------------------------------------------------

@pytest.fixture
def won(anya, boris, vera):
    a, v = person(ANYA), person(VERA)
    q = new_market(person(BORIS))
    for _ in range(2):
        services.buy(v, q, "no", D(150))
    services.buy(a, q, "yes", D(40))
    services.resolve(q, "yes")
    return fresh(q)


def test_brag_prepares_message_with_referral_link(anya, won):
    a = person(ANYA)
    with patch("market.telegram.api", return_value={"id": "prep-7"}) as api:
        code, data = anya.post(f"markets/{won.pk}/brag")
    assert code == 200 and data["prepared_message_id"] == "prep-7"
    assert data["text"] == share.brag_text(a, won)
    assert data["text"].startswith("Угадал с шансом ") and data["text"].endswith(f"\n{won.title}")
    method = api.call_args.args[0]
    kwargs = api.call_args.kwargs
    assert method == "savePreparedInlineMessage" and kwargs["user_id"] == ANYA
    result = kwargs["result"]
    assert result["input_message_content"]["message_text"] == data["text"]
    button = result["reply_markup"]["inline_keyboard"][0][0]
    assert button["url"] == f"https://t.me/predbot/app?startapp=ref_{a.referral_code}-b{won.pk}"
    assert Event.objects.filter(trader=a, name=BRAG_SHARE, props__market=won.pk).exists()


@pytest.mark.parametrize("options", [None, ["Первый", "Второй"]])
def test_brag_from_profitable_sale_has_neutral_headline(anya, boris, vera, options):
    a, v = person(ANYA), person(VERA)
    q = new_market(person(BORIS), options=options)
    subs = list(q.submarkets.order_by("id"))
    traded = subs[0] if subs else q
    trade = services.buy(a, traded, "yes", D(40))
    services.buy(v, traded, "yes", D(150))
    services.sell(a, traded, "yes", trade.shares)
    if subs:
        services.close_betting(q)
        services._resolve_family(fresh(q), [fresh(sub) for sub in subs], {sub.pk: "no" for sub in subs})
    else:
        services.resolve(q, "no")

    assert share.net_result(a, fresh(q)) > 0
    assert anya.get(f"markets/{q.pk}")[1]["can_brag"] is True
    with patch("market.telegram.api", return_value={"id": "prep-sale"}) as api:
        code, data = anya.post(f"markets/{q.pk}/brag")
    assert code == 200 and data["prepared_message_id"] == "prep-sale"
    headline, title = data["text"].split("\n")
    assert headline.startswith("Заработал: +")
    assert title == q.title
    message = api.call_args.kwargs["result"]
    assert message["title"] == headline
    assert message["input_message_content"]["message_text"] == data["text"]

    fallback_code, fallback = anya.post(f"markets/{q.pk}/brag")
    assert fallback_code == 503 and fallback["text"] == data["text"]


def test_brag_503_keeps_text_for_the_fallback(anya, won):
    with patch("market.telegram.api", side_effect=TelegramError("нет связи")):
        code, data = anya.post(f"markets/{won.pk}/brag")
    assert code == 503 and data["error"]
    assert data["text"] == share.brag_text(person(ANYA), won)


def test_brag_400_for_loser_and_open_market(anya, boris, vera, won):
    with patch("market.telegram.api") as api:
        assert vera.post(f"markets/{won.pk}/brag")[0] == 400
        assert boris.post(f"markets/{won.pk}/brag")[0] == 400
        open_market = new_market(person(BORIS), title="Откроют каток?")
        assert anya.post(f"markets/{open_market.pk}/brag")[0] == 400
    api.assert_not_called()
    assert not Event.objects.filter(name=BRAG_SHARE).exists()


def test_brag_only_post_and_404_for_private(anya, boris, won):
    assert anya.get(f"markets/{won.pk}/brag")[0] == 405
    group = Group.objects.create(name="Закрытая", owner=person(BORIS))
    secret = direct_market(person(BORIS), "Секрет", group)
    assert anya.post(f"markets/{secret.pk}/brag")[0] == 404


def test_side_does_not_leak_into_market_detail(anya, boris, won):
    code, data = boris.get(f"markets/{won.pk}")
    assert code == 200 and data["can_brag"] is False and data["my_position"] is None and data["my_side"] is None
    assert all(set(t) == {"side", "amount", "prob_before", "prob_after", "at", "sell"} for t in data["trades"])
    for card in data["open_now"]:
        assert card["my_side"] is None
    flat = str(data)
    assert "Аня" not in flat and str(ANYA) not in flat and person(ANYA).referral_code not in flat


# --- links `ref_<code>-b<id>` --------------------------------------------------------------------------------

def test_referrer_from_brag_link(anya):
    code = person(ANYA).referral_code
    assert _referrer(f"ref_{code}-b5") == person(ANYA)
    assert _referrer(f"ref_{code}-m5") == person(ANYA)
    assert _referrer(f"ref_{code}-bx") is None
    assert _referrer(f"ref_{code}-x5") is None
    assert _referrer("ref_-b5") is None
    assert brag_market(f"ref_{code}-b5") == 5
    assert brag_market(f"ref_{code}-m5") is None
    assert brag_market(f"ref_{code}") is None
    assert brag_market("b5") is None
    assert brag_market(f"ref_{code}-b0") is None


def test_brag_link_invites_only_a_newcomer(client, anya, boris, won):
    code = person(ANYA).referral_code
    start = f"ref_{code}-b{won.pk}"
    newbie = Api(client, NEWBIE, first_name="Новичок", start_param=start)
    status, data = newbie.post("session")
    assert status == 200 and data["new_account"]
    assert person(NEWBIE).referred_by == person(ANYA)
    assert Event.objects.filter(trader=person(NEWBIE), name=BRAG_OPEN, props={"market": won.pk, "new": True}).exists()
    # The market opens as with `-m<id>`.
    assert newbie.get(f"markets/{won.pk}")[0] == 200

    old = Api(client, BORIS, first_name="Борис", start_param=start)
    old.post("session")
    assert person(BORIS).referred_by is None
    assert Event.objects.filter(trader=person(BORIS), name=BRAG_OPEN, props={"market": won.pk, "new": False}).exists()


def test_market_link_does_not_log_brag_open(client, anya, won):
    code = person(ANYA).referral_code
    Api(client, NEWBIE, first_name="Новичок", start_param=f"ref_{code}-m{won.pk}").post("session")
    assert person(NEWBIE).referred_by == person(ANYA)
    assert not Event.objects.filter(name=BRAG_OPEN).exists()


# --- open_now ------------------------------------------------------------------------------------------------

def test_open_now_lists_open_feed_markets_only(anya, boris, won):
    a, b = person(ANYA), person(BORIS)
    publics = [direct_market(b, f"Открытый {i}") for i in range(4)]
    # Made later and traded in, so the feed's order would put them first if they were not filtered out.
    group = chat()
    join(group, a)
    join(group, b)
    in_chat = direct_market(b, "Рынок чата", group)
    private = Group.objects.create(name="Закрытая", owner=b)
    GroupMembership.objects.create(group=private, trader=b, status="active")
    secret = direct_market(b, "Чужой приватный", private)
    mine = new_market(a, title="Мой рынок")
    closed = direct_market(b, "Закрытый приём")
    expired = direct_market(b, "Приём истёк")
    for q in (in_chat, secret, mine, closed, expired):
        Trade.objects.create(trader=person(VERA), question=q, side="yes", shares=D(1), cost=D(1),
                             prob_before=0.5, prob_after=0.5)
    services.close_betting(closed)
    Question.objects.filter(pk=expired.pk).update(deadline=timezone.now() - timedelta(hours=1))
    code, data = anya.get(f"markets/{won.pk}")
    assert code == 200
    titles = [c["title"] for c in data["open_now"]]
    assert len(titles) == 3 and all(t.startswith("Открытый ") for t in titles)
    assert {c["id"] for c in data["open_now"]} <= {q.pk for q in publics}
    assert all(c["status"] == "open" and c["chat"] is None for c in data["open_now"])


def test_open_now_empty_when_nothing_is_open(anya, won):
    code, data = anya.get(f"markets/{won.pk}")
    assert code == 200 and data["open_now"] == []
