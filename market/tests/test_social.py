from decimal import Decimal

import pytest

from market import services
from market.models import BotMessage, Friendship, Trader, Group, MarketInvitation, Notification
from market.tests.test_api import anya, boris, bot_token, trader  # noqa: F401
from market.tests.test_profile_rating_api import team_market

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("bot_token")]


def connect(anya, boris):
    target = f"social/people/{trader(1002).pk}"
    assert anya.post(target, {"action": "request"})[1]["state"] == "sent"
    assert anya.post(target, {"action": "accept"})[0] == 400
    assert boris.post(f"social/people/{trader(1001).pk}", {"action": "accept"})[1]["state"] == "friends"


def test_purchase_visibility(anya, boris):
    q = team_market()
    services.buy(trader(1001), q, "yes", Decimal(20))
    url = f"social/markets/{q.pk}"
    data = {"trade": q.trades.get().pk, "share": True}
    assert boris.post(url, data)[0] == 400
    assert anya.post(url, data)[0] == 200
    assert not boris.get("social")[1]["markets"]
    connect(anya, boris)
    assert boris.get(url + "/votes")[1]["activity"][0]["side"] == "yes"
    assert boris.get(url + "/votes")[1]["activity"][0]["amount"] == "20.00"
    assert anya.post(url, {**data, "share": False})[0] == 200
    assert not boris.get(url + "/votes")[1]["activity"]
    anya.post(url, data)
    boris.post(f"social/people/{trader(1001).pk}", {"action": "remove"})
    assert not boris.get("social")[1]["markets"]


def test_invite_requires_friend_and_is_unique(anya, boris):
    q = team_market()
    url = f"social/markets/{q.pk}"
    data = {"invite": trader(1002).pk}
    assert anya.post(url, data)[0] == 400
    connect(anya, boris)
    for _ in range(2):
        assert anya.post(url, data)[0] == 200
    assert MarketInvitation.objects.count() == 1
    assert Notification.objects.filter(question=q, kind="market_invite").count() == 1
    q.publication_state = "rejected"
    q.save(update_fields=["publication_state"])
    assert anya.get(url)[0] == 404


def test_referral_does_not_grant_access_and_closed_chat_is_excluded(anya, boris):
    a, b = trader(1001), trader(1002)
    b.referred_by = a
    b.save(update_fields=["referred_by"])
    q = team_market()
    services.buy(a, q, "no", Decimal(30))
    url = f"social/markets/{q.pk}"
    assert not anya.get(url)[1]["mine"][0]["shared"]
    anya.post(url, {"trade": q.trades.get().pk, "share": True})
    assert not boris.get("social")[1]["markets"]
    connect(anya, boris)
    assert boris.get("social")[1]["markets"]
    q.group = Group.objects.create(name="Закрытый чат", kind="chat")
    q.save(update_fields=["group"])
    assert boris.get(url)[0] == 404
    assert not boris.get("social")[1]["markets"]
    assert not boris.get("social")[1]["markets"]


def test_anonymous_stats_threshold_latest_and_opt_out(anya, boris):
    from uuid import uuid4
    connect(anya, boris)
    q = team_market()
    url = f"social/markets/{q.pk}"
    for side, counted in [("yes", True), ("no", True), ("yes", False)]:
        assert anya.post(f"markets/{q.pk}/buy", {"side": side, "amount": 10,
                         "request_key": str(uuid4()), "friends_counted": counted, "friends_shared": False})[0] == 200
    assert boris.get("social")[1]["markets"] == [{"id": q.pk, "title": q.title}]
    assert "activity" not in boris.get(url)[1]
    assert "activity" not in boris.get(f"social/people/{trader(1001).pk}")[1]
    for i in range(2):
        assert boris.get(url + "/votes")[1] == {"stats": [], "activity": []}
        other = Trader.objects.create(telegram_chat_id=3000+i, name=str(i), pseudonym=str(i), balance=1000)
        Friendship.objects.create(first=trader(1002), second=other, requested_by=other, accepted=True)
        services.buy(other, q, "yes", 10, friends_counted=True)
    assert boris.get(url + "/votes")[1] == {
        "stats": [{"title": q.title, "count": 3, "yes": 67}], "activity": []}


def test_broadcast_deduplicated_and_anonymous(anya, boris):
    from market.bot_notifications import _friend_message_allowed
    connect(anya, boris)
    q = team_market()
    services.buy(trader(1001), q, "yes", 10, friends_counted=True)
    url = f"social/markets/{q.pk}"
    for n in [1, 0]:
        assert anya.post(url, {"broadcast": True})[1]["queued"] == n
    msg = BotMessage.objects.get(kind="friend_market", trader=trader(1002))
    assert "нашёл интересный рынок" in msg.text
    assert _friend_message_allowed(msg)
    Friendship.objects.all().delete()
    assert not _friend_message_allowed(msg)


def test_created_by_friend_ranked_before_equivalent_market(anya, boris):
    connect(anya, boris)
    first = team_market("Первый вопрос от друга")
    first.creator = trader(1002)
    first.save(update_fields=["creator"])
    second = team_market("Второй похожий вопрос")
    code, feed = anya.get("markets", sort="recommended")
    assert code == 200
    ids = [m["id"] for m in feed["items"]]
    assert ids.index(first.pk) < ids.index(second.pk)
    assert not anya.get("social")[1]["markets"]


def test_friend_feed_distinct_filtered_and_anonymous(anya, boris):
    q = team_market("Финал")
    a = trader(1001)
    services.buy(a, q, "yes", 10, friends_counted=True)
    assert not boris.get("markets", sort="friends")[1]["items"]
    connect(anya, boris)
    services.buy(a, q, "no", 10, friends_counted=True)
    services.buy(a, team_market("Скрытый"), "yes", 10, friends_counted=False)
    response = boris.get("markets", sort="friends")[1]
    assert response["total"] == 1
    row, = response["items"]
    assert row["id"] == q.pk and row["my_side"] is None
    assert not {"trades", "friends", "stats", "activity", "last_friend_trade"} & row.keys()
    assert not boris.get("markets", sort="friends", q="12345")[1]["items"]
    q.publication_state = "rejected"
    q.save(update_fields=["publication_state"])
    assert not boris.get("markets", sort="friends")[1]["items"]


def test_friend_feed_chat_requires_access(anya, boris):
    from market import chats
    connect(anya, boris)
    a, b = trader(1001), trader(1002)
    g = Group.objects.create(kind="chat", name="Команда", code="team", telegram_chat_id=-111)
    chats.set_membership(g, a, True)
    q = team_market()
    q.group = g
    q.save(update_fields=["group"])
    services.buy(a, q, "yes", 10, friends_counted=True)
    assert not boris.get("markets", sort="friends")[1]["items"]
    chats.set_membership(g, b, True)
    item, = boris.get("markets", sort="friends")[1]["items"]
    assert item["id"] == q.pk and item["chat"]["code"] == "team"
    assert not boris.get("markets", sort="recommended")[1]["items"]
    assert boris.get(f"social/markets/{q.pk}/votes")[0] == 404
    q.status = "closed"
    q.save(update_fields=["status"])
    assert not boris.get("markets", sort="friends")[1]["items"]
    assert boris.get("markets", sort="archive")[1]["items"][0]["id"] == q.pk
    b.memberships.filter(group=g).update(checked_at=None)
    g.bot_active = False
    g.save(update_fields=["bot_active"])
    assert not boris.get("markets", sort="friends")[1]["items"]
    assert not boris.get("markets", sort="archive")[1]["items"]
    chats.set_membership(g, b, False)
    assert not boris.get("markets", sort="archive")[1]["items"]


def test_profile_accuracy_and_active_authored_markets(anya, boris):
    connect(anya, boris)
    from django.utils import timezone
    a = trader(1001)
    url = f"social/people/{a.pk}"
    assert boris.get(url)[1]["count"] == 0
    assert boris.get(url)[1]["calibration"] == []
    for side in ("yes", "no"):
        q = team_market()
        services.buy(a, q, side, 10, friends_counted=True)
        services.resolve(q, "yes")
    active = team_market()
    expired = team_market()
    active.creator = expired.creator = a
    expired.deadline = timezone.now()
    active.save()
    expired.save()
    data = boris.get(url)[1]
    assert (data["correct"], data["count"]) == (1, 2)
    assert data["calibration"] == [{"price": 50, "count": 2, "hits": 1}]
    assert "profit" not in data
    assert [row["id"] for row in data["created"]] == [active.pk]


def test_public_calibration_excludes_private_hidden_and_opted_out_buys(anya, boris):
    connect(anya, boris)
    from django.utils import timezone
    a = trader(1001)
    private, hidden, excluded = team_market(), team_market(), team_market()
    for q in (private, hidden, excluded):
        services.buy(a, q, "yes", 10, friends_counted=q != excluded)
        services.resolve(q, "yes")
    private.group = Group.objects.create(name="Закрытый чат", kind="chat")
    private.save(update_fields=["group"])
    hidden.hidden_at = timezone.now()
    hidden.save(update_fields=["hidden_at"])
    assert boris.get(f"social/people/{a.pk}")[1]["calibration"] == []
    assert anya.get("profile")[1]["calibration"] == [{"price": 50, "count": 3, "hits": 3}]


def test_profile_bets_visibility_sale_and_private_reentry(anya, boris):
    a = trader(1001)
    q = team_market()
    url = f"social/people/{a.pk}/bets"
    trade = services.buy(a, q, "yes", 20, friends_counted=True)
    assert boris.get(url)[0] == 404
    connect(anya, boris)
    assert not boris.get(url)[1]["items"]
    share_url = f"social/markets/{q.pk}"
    anya.post(share_url, {"trade": trade.pk, "share": True})
    item, = boris.get(url)[1]["items"]
    assert item["market"] == q.pk and item["side"] == "yes"
    assert "amount" not in item
    anya.post(share_url, {"trade": trade.pk, "share": False})
    assert not boris.get(url)[1]["items"]
    anya.post(share_url, {"trade": trade.pk, "share": True})
    services.sell(a, q, "yes", trade.shares)
    services.buy(a, q, "yes", 10)
    assert not boris.get(url)[1]["items"]
    Friendship.objects.all().delete()
    assert boris.get(url)[0] == 404


def test_profile_bet_disappears_at_deadline(anya, boris):
    from django.utils import timezone
    connect(anya, boris)
    q = team_market()
    a = trader(1001)
    trade = services.buy(a, q, "no", 20)
    anya.post(f"social/markets/{q.pk}", {"trade": trade.pk, "share": True})
    url = f"social/people/{a.pk}/bets"
    assert boris.get(url)[1]["items"]
    q.deadline = timezone.now()
    q.save(update_fields=["deadline"])
    assert not boris.get(url)[1]["items"]


@pytest.mark.parametrize("shared", [True, False])
@pytest.mark.parametrize("counted", [True, False])
def test_purchase_choices(anya, boris, shared, counted):
    from uuid import uuid4
    connect(anya, boris)
    q = team_market()
    path = f"markets/{q.pk}/buy"
    data = {"request_key": str(uuid4()), "amount": 10, "side": "yes", "friends_counted": counted}
    assert anya.post(path, {**data, "friends_shared": "false"})[0] == 400
    if not shared:
        data["friends_shared"] = False
    assert anya.post(path, data)[0] == 200
    assert anya.post(path, {**data, "friends_shared": not shared})[0] == 200
    assert q.trades.get().friends_counted == counted
    url = f"social/people/{trader(1001).pk}"
    assert bool(boris.get(url + "/bets")[1]["items"]) == shared
    assert bool(boris.get(f"social/markets/{q.pk}/votes")[1]["activity"]) == shared
    services.resolve(q, "yes")
    assert boris.get(url)[1]["count"] == int(counted)


def test_decline_and_subscription_are_separate(anya, boris):
    a, b = trader(1001), trader(1002)
    url = f"social/people/{a.pk}"
    target = f"social/people/{b.pk}"
    assert boris.post(url, {"action": "subscribe"})[1]["subscribed"]
    anya.post(target, {"action": "request"})
    assert anya.post(target, {"action": "decline"})[0] == 400
    assert boris.get(url)[1]["state"] == "received"
    result = boris.post(url, {"action": "decline"})[1]
    assert result["state"] == "none" and result["subscribed"]
    assert not boris.get("social")[1]["people"]
    connect(anya, boris)
    assert boris.post(url, {"action": "decline"})[0] == 400
    assert "calibration" in boris.get(url)[1]
    result = boris.post(url, {"action": "remove"})[1]
    assert result["subscribed"] and not {"count", "correct", "calibration"} & result.keys()
    assert boris.get(url + "/bets")[0] == 404


@pytest.mark.parametrize("moderated", [True, False])
def test_author_alert_at_publication(anya, boris, settings, moderated):
    from market import premoderation, bot_notifications
    author = trader(1001)
    url = f"social/people/{author.pk}"
    for _ in range(2):
        data = boris.post(url, {"action": "subscribe"})[1]
        assert data["subscribed"] and data["state"] == "none"
        assert not {"correct", "count", "calibration"} & data.keys()
    settings.PREMODERATION_ENABLED = moderated
    fields = dict(creator=author, title="Финал", resolution_criteria="Результат")
    services.create_question(**fields, group_id=Group.objects.create(name="Чат", kind="chat").pk)
    root = services.create_question(**fields)
    services.create_question(**fields, parent=root, option_label="Другой")
    notices = Notification.objects.filter(kind="author_market")
    if moderated:
        assert not notices.exists()
        assert premoderation.apply_decision(root.pk, "approved", "manual", actor="test",
                                            expected_hash=premoderation.digest(premoderation.snapshot(root)))
        root.refresh_from_db()
    bot_notifications.author_market(root)
    assert notices.get().recipient == trader(1002)
    assert boris.get("notifications", filter="markets")[1]["items"][0]["market"]["id"] == root.pk
    msg = BotMessage.objects.get(kind="author_market")
    assert bot_notifications._friend_message_allowed(msg)
    assert not boris.post(url, {"action": "unsubscribe"})[1]["subscribed"]
    assert not bot_notifications._friend_message_allowed(msg)
    settings.PREMODERATION_ENABLED = False
    services.create_question(**fields)
    assert notices.count() == 1


def test_friend_order_uses_only_my_profile_opens(anya, boris):
    a, b = trader(1001), trader(1002)
    c = Trader.objects.create(telegram_chat_id=3001, name="Аарон", pseudonym="Аарон")
    b.photo_url = "https://example.org/avatar.jpg"
    b.save(update_fields=["photo_url"])
    assert anya.get(f"traders/{b.pk}")[0] == 200
    connect(anya, boris)
    for who in (a, b):
        Friendship.objects.create(first=who, second=c, requested_by=c, accepted=True)

    def ids(client):
        return [p["id"] for p in client.get("social")[1]["people"]]

    assert ids(anya) == [c.pk, b.pk]
    assert ids(boris) == [c.pk, a.pk]
    for _ in range(2):
        assert anya.get(f"traders/{b.pk}")[0] == 200
    assert anya.get(f"traders/{c.pk}")[0] == 200
    assert ids(anya) == [b.pk, c.pk]
    assert ids(boris) == [c.pk, a.pk]
    assert boris.get(f"traders/{a.pk}")[0] == 200
    assert ids(boris) == [a.pk, c.pk]
    row = anya.get("social")[1]["people"][0]
    assert row == {"id": b.pk, "state": "friends", "name": b.display_name, "photo_url": b.photo_url}
    anya.post(f"social/people/{b.pk}", {"action": "subscribe"})
    pair = Friendship.objects.get(first=a, second=b)
    assert (pair.views_by_first, pair.views_by_second) == (2, 1)


def test_request_indicator_only_clears_displayed_incoming_requests(anya, boris):
    target = f"social/people/{trader(1002).pk}"
    anya.post(target, {"action": "request"})
    def preview(client):
        return client.get("social", preview=1)[1]
    assert preview(boris) == {"people": [], "friend_count": 0, "has_new_requests": True}
    assert not preview(anya)["has_new_requests"]
    ids = boris.get("social")[1]["unread_requests"]
    assert ids == [Friendship.objects.get().pk]
    seen = "social/requests/seen"
    assert anya.post(seen, {"ids": ids})[1]["updated"] == 0
    assert preview(boris)["has_new_requests"]
    assert boris.post(seen, {"ids": ids})[1]["updated"] == 1
    assert not preview(boris)["has_new_requests"]
    assert boris.get("social")[1]["people"][0]["state"] == "received"
    anya.post(target, {"action": "remove"})
    anya.post(target, {"action": "request"})
    assert boris.post(seen, {"ids": ids})[1]["updated"] == 0
    assert preview(boris)["has_new_requests"]
