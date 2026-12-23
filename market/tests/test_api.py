import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.test import override_settings
from django.utils import timezone

from market import services
from market.telegram import TelegramError
from market.models import Event, Group, GroupMembership, LedgerEntry, Question, Trader
from market.tests.test_miniapp_auth import TOKEN, init_data

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("bot_token")]


@pytest.fixture
def bot_token():
    with override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_BOT_USERNAME="predbot"):
        yield


@pytest.fixture(autouse=True)
def bot_send():
    """Bot messages the API sends on its own (the note after creating a market) never reach Telegram."""
    with patch("market.telegram.send", return_value={"message_id": 1}) as send:
        yield send


class Api:
    def __init__(self, client, user_id, **user):
        self.client, self.header = client, f"tma {init_data(user_id, **user)}"

    def _call(self, method, path, data=None, **params):
        kwargs = {"HTTP_AUTHORIZATION": self.header}
        fn = getattr(self.client, method)
        if method == "get":
            response = fn(f"/api/{path}", params, **kwargs)
        else:
            response = fn(f"/api/{path}", json.dumps(data or {}), content_type="application/json", **kwargs)
        return response.status_code, response.json()

    def get(self, path, **params):
        return self._call("get", path, **params)

    def post(self, path, data=None):
        return self._call("post", path, data)

    def patch(self, path, data=None):
        return self._call("patch", path, data)


@pytest.fixture
def anya(client):
    api = Api(client, 1001, first_name="Аня", username="anya")
    api.post("session")
    return api


@pytest.fixture
def boris(client):
    api = Api(client, 1002, first_name="Борис")
    api.post("session")
    return api


def trader(user_id):
    return Trader.objects.get(telegram_chat_id=user_id)


def market_by(creator_id, **kw):
    now = timezone.now()
    args = dict(title="Будет снег?", criteria="Росгидромет", category="fun",
                closes_at=now + timedelta(days=2), resolves_at=now + timedelta(days=3))
    args.update(kw)
    return services.create_market(trader(creator_id), **args)


def test_only_session_creates_accounts(client):
    api = Api(client, 4242)
    code, data = api.get("me")
    assert code == 401 and not Trader.objects.filter(telegram_chat_id=4242).exists()
    assert api.post("session")[0] == 200 and api.get("me")[0] == 200


def test_trade_block_reason_and_my_side(anya, boris):
    m = market_by(1002)
    _, mine = boris.get(f"markets/{m.pk}")
    assert not mine["can_trade"] and "Создатель" in mine["trade_block"]
    anya.post(f"markets/{m.pk}/buy", {"side": "no", "amount": 20, "request_key": str(uuid.uuid4())})
    _, feed = anya.get("markets")
    assert feed["total"] == 1 and feed["items"][0]["my_side"] == "no"
    _, detail = anya.get(f"markets/{m.pk}")
    assert detail["can_trade"] and detail["trade_block"] is None and detail["my_side"] == "no"


def test_unsigned_requests_rejected(client):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", HTTP_AUTHORIZATION="tma user=%7B%22id%22%3A1%7D").status_code == 401


def test_session_creates_account_once(client):
    api = Api(client, 7, first_name="Саша")
    code, data = api.post("session", {"start_param": ""})
    assert code == 200 and data["new_account"] and data["me"]["balance"] == "1000.00"
    assert data["granted"] == [{"kind": "starter", "amount": "1000.00"}]
    assert data["me"]["referral_link"].startswith("https://t.me/predbot/app?startapp=ref_")
    code, data = api.post("session")
    assert not data["new_account"] and data["granted"] == [] and data["me"]["balance"] == "1000.00"
    assert Event.objects.filter(name="app_open").count() == 2


def test_daily_bonus_on_next_day(anya):
    t = trader(1001)
    t.daily_rewards.update(day=timezone.localdate() - timedelta(days=1))
    _, data = anya.post("session")
    # A flat 20 without a run: the run pays for forecasts now (spec E12.1, T56).
    assert data["granted"] == [{"kind": "daily", "amount": "20.00"}]


def test_referral_via_start_param(client, anya):
    code = trader(1001).referral_code
    friend = Api(client, 1003, start_param=f"ref_{code}")
    _, data = friend.post("session")
    assert data["me"]["referred_by"] == trader(1001).display_name


def test_patch_me(anya):
    code, data = anya.patch("me", {"pseudonym": "Капибара", "show_real_name": True, "onboarded": True})
    assert code == 200 and data["display_name"] == "Аня" and data["onboarded"]
    assert anya.patch("me", {"pseudonym": "x"})[0] == 400


def test_feed_filters_and_hides_private(anya, boris):
    market_by(1002)
    market_by(1002, title="Выиграет Спартак?", category="sport")
    group = Group.objects.create(name="Закрытая", owner=trader(1002))
    GroupMembership.objects.create(group=group, trader=trader(1002), status="active")
    private = services.create_question(title="Секрет", resolution_criteria="c", group_id=group.pk)
    _, data = anya.get("markets")
    titles = {m["title"] for m in data["items"]}
    assert titles == {"Будет снег?", "Выиграет Спартак?"}
    assert [m["title"] for m in anya.get("markets", category="sport")[1]["items"]] == ["Выиграет Спартак?"]
    assert [m["title"] for m in anya.get("markets", q="снег")[1]["items"]] == ["Будет снег?"]
    card = data["items"][0]
    assert len(card["spark"]) == 7 and card["prob"] == 0.5 and card["status"] == "open"
    assert anya.get(f"markets/{private.pk}")[0] == 404
    assert anya.post(f"markets/{private.pk}/buy", {"side": "yes", "amount": 10, "request_key": str(uuid.uuid4())})[0] == 404


def test_quote_buy_idempotent_and_anonymous_feed(anya, boris):
    m = market_by(1002)
    code, q = anya.post(f"markets/{m.pk}/quote", {"side": "yes", "amount": 100})
    assert code == 200 and q["fee"] == "2.00" and q["prob_after"] > 0.7
    key = str(uuid.uuid4())
    code, r1 = anya.post(f"markets/{m.pk}/buy", {"side": "yes", "amount": 100, "request_key": key})
    code2, r2 = anya.post(f"markets/{m.pk}/buy", {"side": "yes", "amount": 100, "request_key": key})
    assert code == code2 == 200 and r1["balance"] == r2["balance"]
    assert trader(1001).trades.count() == 1
    assert r1["market"]["my_position"]["spent"] == q["cost"]
    # Others see the trade in the feed but not who made it.
    _, seen = boris.get(f"markets/{m.pk}")
    assert seen["my_position"] is None and seen["participants"] == 1
    assert set(seen["trades"][0]) == {"side", "amount", "prob_before", "prob_after", "at", "sell"}
    assert "Аня" not in json.dumps(seen, ensure_ascii=False)


def test_creator_cannot_buy_and_limits_are_400(anya, boris):
    m = market_by(1002)
    code, data = boris.post(f"markets/{m.pk}/buy", {"side": "yes", "amount": 10, "request_key": str(uuid.uuid4())})
    assert code == 400 and "Создатель" in data["error"]
    code, data = anya.post(f"markets/{m.pk}/buy", {"side": "yes", "amount": 201, "request_key": str(uuid.uuid4())})
    assert code == 400 and "Максимум" in data["error"]
    assert anya.post(f"markets/{m.pk}/buy", {"side": "maybe", "amount": 1, "request_key": str(uuid.uuid4())})[0] == 400
    assert anya.post(f"markets/{m.pk}/buy", {"side": "yes", "amount": "abc", "request_key": str(uuid.uuid4())})[0] == 400


def test_sell(anya, boris):
    m = market_by(1002)
    _, r = anya.post(f"markets/{m.pk}/buy", {"side": "no", "amount": 50, "request_key": str(uuid.uuid4())})
    shares = r["market"]["my_position"]["no_shares"]
    code, s = anya.post(f"markets/{m.pk}/sell", {"side": "no", "shares": shares})
    assert code == 200 and Decimal(s["balance"]) < Decimal(1000) and s["market"]["my_position"] is None


def test_create_market(anya):
    now = timezone.now()
    code, data = anya.post("markets", {"title": "Сдадим матан?", "criteria": "Ведомость", "category": "study",
                                       "closes_at": (now + timedelta(days=5)).isoformat(),
                                       "resolves_at": (now + timedelta(days=6)).isoformat()})
    assert code == 200 and data["balance"] == "900.00" and data["market"]["is_creator"]
    assert not data["market"]["can_trade"]
    code, data = anya.post("markets", {"title": "Без даты", "criteria": "c", "category": "study"})
    assert code == 400


def create_payload(**kw):
    now = timezone.now()
    data = {"title": "Сдадим матан?", "criteria": "Ведомость", "category": "study",
            "closes_at": (now + timedelta(days=5)).isoformat(), "resolves_at": (now + timedelta(days=6)).isoformat()}
    data.update(kw)
    return data


def test_create_market_idempotent(anya):
    key = str(uuid.uuid4())
    code, first = anya.post("markets", create_payload(request_key=key))
    assert code == 200 and first["balance"] == "900.00"
    code, again = anya.post("markets", create_payload(request_key=key))
    assert code == 200 and again["market"]["id"] == first["market"]["id"] and again["balance"] == "900.00"
    t = trader(1001)
    assert Question.objects.filter(creator=t).count() == 1
    assert t.ledger.filter(kind=LedgerEntry.Kind.CREATION).count() == 1
    assert Event.objects.filter(name="market_create").count() == 1
    # Same key with another question is a client bug, not a second market.
    code, data = anya.post("markets", create_payload(request_key=key, title="Другой вопрос?"))
    assert code == 400 and Question.objects.filter(creator=t).count() == 1


@override_settings(MARKETS_PER_DAY=1)
def test_create_market_repeat_ignores_daily_limit(anya):
    key = str(uuid.uuid4())
    assert anya.post("markets", create_payload(request_key=key))[0] == 200
    code, data = anya.post("markets", create_payload(request_key=key))
    assert code == 200 and data["balance"] == "900.00"
    code, data = anya.post("markets", create_payload(request_key=str(uuid.uuid4())))
    assert code == 400 and "в день" in data["error"]


def test_create_market_key_of_another_trader_rejected(anya, boris):
    key = str(uuid.uuid4())
    _, first = anya.post("markets", create_payload(request_key=key))
    code, data = boris.post("markets", create_payload(request_key=key))
    assert code == 400 and "market" not in data and first["market"]["title"] not in data["error"]
    b = trader(1002)
    assert b.balance == Decimal("1000.00") and not Question.objects.filter(creator=b).exists()


def test_create_market_tells_the_creator_in_the_bot(anya, bot_send):
    # Relative to the clock: a fixed date stops being in the future and the market is refused.
    resolves = (timezone.now() + timedelta(days=5)).replace(hour=12, minute=0, second=0, microsecond=0)
    from market.bot_resolution import day_month
    key = str(uuid.uuid4())
    code, data = anya.post("markets", create_payload(request_key=key, title="Сдам сессию без троек?",
                                                     closes_at=(resolves - timedelta(days=1)).isoformat(),
                                                     resolves_at=resolves.isoformat()))
    assert code == 200 and data["bot_notified"] is True
    chat_id, text = bot_send.call_args.args
    assert chat_id == 1001
    assert "«Сдам сессию без троек?»" in text and f"{day_month(resolves)} напишу тебе здесь" in text and "фото по желанию" in text
    button = bot_send.call_args.kwargs["reply_markup"]["inline_keyboard"][0][0]
    assert button["text"] == "Открыть рынок" and button["web_app"]["url"].endswith(f"/app/market/{data['market']['id']}")
    # The repeat of a lost response does not write again.
    code, again = anya.post("markets", create_payload(request_key=key, title="Сдам сессию без троек?",
                                                      closes_at=(resolves - timedelta(days=1)).isoformat(),
                                                      resolves_at=resolves.isoformat()))
    assert code == 200 and again["bot_notified"] is None and bot_send.call_count == 1


def test_create_market_when_the_bot_cannot_write(anya, bot_send):
    bot_send.side_effect = TelegramError("Telegram отклонил запрос.")
    code, data = anya.post("markets", create_payload())
    assert code == 200 and data["bot_notified"] is False and data["balance"] == "900.00"
    assert Question.objects.filter(creator=trader(1001)).count() == 1


def test_fun_category(anya):
    code, data = anya.get("categories")
    assert code == 200 and {"slug": "fun", "label": "Фан"} in data
    code, data = anya.post("markets", create_payload(category="fun"))
    assert code == 200 and data["market"]["category"] == "fun"


def test_weather_category_is_gone(anya):
    code, data = anya.get("categories")
    assert code == 200 and "weather" not in {c["slug"] for c in data}
    before = trader(1001).balance
    code, _ = anya.post("markets", create_payload(category="weather"))
    assert code == 400 and not Question.objects.exists() and trader(1001).balance == before
    code, _ = anya.patch("me", {"interests": ["weather", "sport"]})
    assert code == 400 and trader(1001).interests == []


def test_create_market_bad_key(anya):
    code, _ = anya.post("markets", create_payload(request_key="not-a-uuid"))
    assert code == 400 and not Question.objects.exists()


def test_interests(anya, client):
    _, data = anya.get("me")
    assert data["interests"] == []
    code, data = anya.patch("me", {"interests": ["sport", "games", "sport"], "onboarded": True})
    assert code == 200 and data["interests"] == ["games", "sport"] and data["onboarded"]
    assert trader(1001).interests == ["games", "sport"]
    assert anya.get("me")[1]["interests"] == ["games", "sport"]
    assert anya.post("session")[1]["me"]["interests"] == ["games", "sport"]
    for bad in (["politics"], "games", [1], None):
        assert anya.patch("me", {"interests": bad})[0] == 400
    assert trader(1001).interests == ["games", "sport"]
    assert anya.patch("me", {"interests": []})[1]["interests"] == []


def test_interests_need_signed_init_data(client, anya):
    response = client.patch("/api/me", json.dumps({"interests": ["games"]}), content_type="application/json")
    assert response.status_code == 401
    response = client.patch("/api/me", json.dumps({"interests": ["games"]}), content_type="application/json",
                            HTTP_AUTHORIZATION="tma user=%7B%22id%22%3A1001%7D")
    assert response.status_code == 401 and trader(1001).interests == []


def test_star_and_mine(anya, boris):
    m = market_by(1002)
    other = market_by(1002, title="Другой")
    anya.post(f"markets/{other.pk}/star", {"starred": True})
    anya.post(f"markets/{m.pk}/buy", {"side": "yes", "amount": 30, "request_key": str(uuid.uuid4())})
    _, mine = anya.get("mine")
    assert [p["id"] for p in mine["positions"]] == [m.pk] and mine["positions"][0]["position"]
    assert {w["id"] for w in mine["watched"]} == {m.pk, other.pk}
    _, theirs = boris.get("mine")
    assert {c["id"] for c in theirs["created"]} == {m.pk, other.pk}
    created = next(c for c in theirs["created"] if c["id"] == m.pk)
    assert Decimal(created["fee_expected"]) > 0 and created["resolve_link"].endswith(f"resolve_{m.pk}")
    anya.post(f"markets/{other.pk}/star", {"starred": False})
    assert {w["id"] for w in anya.get("mine")[1]["watched"]} == {m.pk}


def test_trade_tracks_market_without_star(anya, boris):
    m = market_by(1002)
    _, result = anya.post(f"markets/{m.pk}/buy", {"side": "yes", "amount": 30, "request_key": str(uuid.uuid4())})
    assert result["market"]["starred"] is False
    assert result["market"]["notify_level"] == "result"
    assert [w["id"] for w in anya.get("mine")[1]["watched"]] == [m.pk]


def test_three_complaints_hide_market(client, boris):
    m = market_by(1002)
    for uid in (2001, 2002, 2002, 2003):
        reporter = Api(client, uid)
        reporter.post("session")
        reporter.post(f"markets/{m.pk}/report", {"reason": "спам"})
    m.refresh_from_db()
    assert m.hidden_at and m.complaints.count() == 3
    assert boris.get("markets")[1]["items"] == []


def test_rating_and_profile(anya, boris):
    m = market_by(1002)
    anya.post(f"markets/{m.pk}/buy", {"side": "yes", "amount": 100, "request_key": str(uuid.uuid4())})
    services.resolve(m, "yes")
    _, rating = anya.get("rating")
    assert rating["items"][0]["display_name"] == trader(1001).display_name and rating["me"]["rank"] == 1
    _, acc = anya.get("rating", by="accuracy", period="week")
    assert acc["items"] == [] and acc["me"] is None  # one resolved prediction is below the threshold
    with override_settings(RATING_ACCURACY_MIN_RESOLVED=1):
        _, acc = anya.get("rating", by="accuracy", period="week")
    assert acc["items"][0]["value"] == "1.0000"
    _, friends = anya.get("rating", scope="friends")
    assert [i["is_me"] for i in friends["items"]] == [True]
    _, profile = anya.get("profile")
    kinds = [e["kind"] for e in profile["ledger"]]
    assert kinds[-1] == "starter" and "buy" in kinds and "payout" in kinds
    assert profile["stats"]["predictions"] == 1 and profile["stats"]["accuracy"] == 1.0
    assert Decimal(profile["stats"]["profit"]) > 0


def test_client_events(anya):
    assert anya.post("events", {"name": "share", "props": {"market": 1}})[0] == 200
    assert anya.post("events", {"name": "drop_tables"})[0] == 400
    assert Event.objects.filter(name="share").exists()


def test_create_and_trade_multi_option_market(anya, boris):
    code, created = anya.post(
        "markets",
        create_payload(
            title="Оживет ли e-mkn?",
            options=["до конца октября", "до конца ноября", "в целом"],
        ),
    )
    assert code == 200
    market = created["market"]
    assert len(market["submarkets"]) == 3
    assert [s["label"] for s in market["submarkets"]] == ["до конца октября", "до конца ноября", "в целом"]
    # Feed only lists the parent card, not the child submarkets as separate cards.
    code, feed = boris.get("markets")
    assert code == 200
    feed_ids = [item["id"] for item in feed["items"]]
    assert market["id"] in feed_ids
    for sub in market["submarkets"]:
        assert sub["id"] not in feed_ids
    # Boris can buy YES on the first option.
    first_sub_id = market["submarkets"][0]["id"]
    code, trade_res = boris.post(
        f"markets/{first_sub_id}/buy",
        {"side": "yes", "amount": "50.00", "request_key": str(uuid.uuid4())},
    )
    assert code == 200
    assert trade_res["market"]["prob"] > 0.5



def test_intuition_rating_endpoint(anya):
    player = trader(1001)
    market = Question.objects.create(title="Intuition API")
    services.buy(player, market, "yes", 10)
    services.resolve(market, "yes")
    status, data = anya.get("rating", by="intuition", scope="friends")
    assert status == 200
    assert data["me"]["value"] == "1024"
    assert data["me"]["predictions"] == 1
    assert data["items"][0]["is_me"]


def test_settlement_receipt_uses_own_actual_balance_changes(anya, boris, client):
    market = market_by(1002)
    user = trader(1001)
    start = user.balance
    path = f"markets/{market.pk}"
    purchase = services.buy(user, market, "yes", 50)
    sale = services.sell(user, market, "yes", purchase.shares / 2)
    assert anya.get(path)[1]["settlement_receipt"] is None

    services.resolve(market, "yes")
    user.refresh_from_db()
    receipt = anya.get(path)[1]["settlement_receipt"]
    assert {row["kind"]: Decimal(row["amount"]) for row in receipt["lines"]} == {
        "buy": -purchase.cost, "sell": -sale.cost,
        "payout": market.payouts.get(trader=user).amount,
    }
    assert Decimal(receipt["total"]) == user.balance - start
    assert receipt["hold_comparison"] == {
        "actual": "18.25", "if_held": "35.49", "difference": "17.24", "sales_count": 1,
    }

    author_receipt = boris.get(path)[1]["settlement_receipt"]
    assert not author_receipt.get("hold_comparison")
    assert {row["kind"] for row in author_receipt["lines"]} == {"creation", "subsidy_return", "creator_fee"}
    observer = Api(client, 1003)
    observer.post("session")
    assert observer.get(path)[1]["settlement_receipt"] is None


def test_hold_comparison_after_full_exit_is_personal_and_read_only(anya, boris, client):
    market = market_by(1002)
    path = f"markets/{market.pk}"
    seller = trader(1001)
    other = Api(client, 1003)
    other.post("session")
    purchase = services.buy(seller, market, "yes", 50)
    services.buy(trader(1003), market, "yes", 100)
    services.sell(seller, market, "yes", purchase.shares)
    services.resolve(market, "no")

    before = (trader(1001).balance, seller.ledger.count(), market.trades.count(), market.payouts.count())
    detail = anya.get(path)[1]
    assert detail["my_position"] is None
    assert detail["settlement_receipt"]["hold_comparison"] == {
        "actual": "14.54", "if_held": "-50.00", "difference": "-64.54", "sales_count": 1,
    }
    assert anya.get(path)[1]["settlement_receipt"] == detail["settlement_receipt"]
    assert not other.get(path)[1]["settlement_receipt"].get("hold_comparison")
    assert before == (trader(1001).balance, seller.ledger.count(), market.trades.count(), market.payouts.count())


@pytest.mark.parametrize("damage", ["missing_trade", "missing_entry", "wrong_payout", "wrong_shares"])
def test_incomplete_history_hides_only_comparison(anya, boris, damage):
    market = market_by(1002)
    player = trader(1001)
    bought = services.buy(player, market, "yes", 50)
    sale = services.sell(player, market, "yes", bought.shares / 2)
    services.resolve(market, "yes")
    path = f"markets/{market.pk}"
    assert anya.get(path)[1]["settlement_receipt"].get("hold_comparison")
    if damage == "missing_trade":
        sale.delete()
    elif damage == "missing_entry":
        player.ledger.filter(question=market, kind="buy").delete()
    elif damage == "wrong_shares":
        # The rounded final payout can agree even if the share count is wrong.
        market.trades.filter(pk=bought.pk).update(shares=bought.shares + Decimal("0.000001"))
    else:
        player.ledger.filter(question=market, kind="payout").update(amount=Decimal("10.00"))
    receipt = anya.get(path)[1]["settlement_receipt"]
    assert receipt["lines"] and not receipt.get("hold_comparison")


def test_hiding_a_market_from_the_feed_keeps_the_private_receipt(anya, boris):
    market = market_by(1002)
    player = trader(1001)
    purchase = services.buy(player, market, "yes", 50)
    services.sell(player, market, "yes", purchase.shares)
    services.resolve(market, "yes")
    path = f"markets/{market.pk}"
    receipt = anya.get(path)[1]["settlement_receipt"]
    assert receipt["hold_comparison"]
    Question.objects.filter(pk=market.pk).update(hidden_at=timezone.now())
    assert anya.get(path)[1]["settlement_receipt"] == receipt


def test_zero_proceeds_sale_is_a_sale_in_history_and_comparison(anya, boris):
    root = market_by(1002, options=["Первый", "Второй"])
    player = trader(1001)
    first, second = root.submarkets.order_by("pk")
    services.buy(player, first, "yes", 25)
    status, sold = anya.post(f"markets/{first.pk}/sell", {"side": "yes", "shares": "0.000001"})
    assert status == 200 and sold["trade"]["cost"] == "0.00"
    assert sold["market"]["trades"][0]["sell"] is True
    assert player.events.get(name="trade").props["sell"] is True
    services.close_betting(root)
    services._resolve_family(root, [first, second], {first.pk: "no", second.pk: "yes"})
    detail = anya.get(f"markets/{root.pk}")[1]
    assert detail["submarkets"][0]["trades"][0]["sell"] is True
    assert detail["settlement_receipt"]["hold_comparison"]["sales_count"] == 1
    assert not anya.get(f"markets/{first.pk}")[1]["settlement_receipt"].get("hold_comparison")


def test_only_sales_after_the_last_purchase_anywhere_in_the_market_count(anya, boris):
    root = market_by(1002, options=["Первый", "Второй"])
    player = trader(1001)
    first, second = root.submarkets.order_by("pk")
    purchase = services.buy(player, first, "yes", 50)
    services.sell(player, first, "yes", purchase.shares)
    services.buy(player, second, "no", 20)
    services.close_betting(root)
    services._resolve_family(root, [first, second], {first.pk: "yes", second.pk: "no"})
    receipt = anya.get(f"markets/{root.pk}")[1]["settlement_receipt"]
    assert "sell" in {line["kind"] for line in receipt["lines"]}
    assert not receipt.get("hold_comparison")


def test_annulled_market_never_compares_sales(anya, boris):
    market = market_by(1002)
    player = trader(1001)
    purchase = services.buy(player, market, "yes", 50)
    services.sell(player, market, "yes", purchase.shares)
    services.annul(market)
    receipt = anya.get(f"markets/{market.pk}")[1]["settlement_receipt"]
    assert receipt["total"] == "0.00" and not receipt.get("hold_comparison")


def test_annulled_multi_market_receipt_combines_options(anya, boris):
    market = market_by(1002, options=["Первый", "Второй"])
    first, second = market.submarkets.order_by("pk")
    services.buy(trader(1001), first, "yes", 25)
    services.buy(trader(1001), second, "no", 40)
    services.annul(market)

    receipt = anya.get(f"markets/{market.pk}")[1]["settlement_receipt"]
    assert {row["kind"]: row["amount"] for row in receipt["lines"]} == {"buy": "-65.00", "refund": "65.00"}
    assert receipt["total"] == "0.00"


def test_losing_receipt_includes_zero_payout(anya, boris):
    market = market_by(1002)
    services.buy(trader(1001), market, "no", 20)
    services.resolve(market, "yes")
    receipt = anya.get(f"markets/{market.pk}")[1]["settlement_receipt"]
    assert {row["kind"]: row["amount"] for row in receipt["lines"]} == {"buy": "-20.00", "payout": "0.00"}
    assert receipt["total"] == "-20.00"
    assert not receipt.get("hold_comparison")


def test_private_receipt_waits_for_dispute_resolution_and_requires_membership(anya, boris):
    author, player = trader(1002), trader(1001)
    group = Group.objects.create(name="Закрытая", owner=author)
    GroupMembership.objects.create(group=group, trader=author, status="active")
    membership = GroupMembership.objects.create(group=group, trader=player, status="active")
    market = market_by(1002)
    market.group = group
    market.save(update_fields=["group"])
    purchase = services.buy(player, market, "no", 30)
    services.sell(player, market, "no", purchase.shares / 2)
    now = timezone.now() - timedelta(minutes=1)
    Question.objects.filter(pk=market.pk).update(deadline=now, resolves_at=now)
    market.refresh_from_db()
    market = services.propose_resolution(author, market, "yes")
    services.open_dispute(player, market)
    path = f"markets/{market.pk}"
    assert anya.get(path)[1]["settlement_receipt"] is None

    services.moderator_decide(market, "no")
    receipt = anya.get(path)[1]["settlement_receipt"]
    lines = {row["kind"]: Decimal(row["amount"]) for row in receipt["lines"]}
    assert lines["dispute"] == -20 and lines["dispute_refund"] == 20
    assert lines["payout"] > 0
    comparison = receipt["hold_comparison"]
    assert Decimal(comparison["if_held"]) == services._floor_cent(purchase.shares) - purchase.cost
    membership.delete()
    assert anya.get(path)[0] == 404
