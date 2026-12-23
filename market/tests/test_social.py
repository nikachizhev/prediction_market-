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
    assert anya.post(url, {"broadcast": True})[1]["queued"] == 0
    assert not Notification.objects.filter(kind="friend_market").exists()
    boris.post(f"social/people/{trader(1001).pk}", {"action": "subscribe"})
    for n in [1, 0]:
        assert anya.post(url, {"broadcast": True})[1]["queued"] == n
    msg = BotMessage.objects.get(kind="friend_market", trader=trader(1002))
    assert "рекомендует рынок" in msg.text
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
    assert anya.post(target, {"action": "request"})[0] == 400
    assert boris.post(url, {"action": "request"})[0] == 200
    assert anya.post(target, {"action": "accept"})[0] == 200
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
    assert preview(boris) == {"people": [], "friend_count": 0, "has_new_requests": True, "blocked": []}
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


def test_block_clears_both_directions_and_queue(anya, boris):
    from market.models import AuthorSubscription
    connect(anya, boris)
    a, b = trader(1001), trader(1002)
    aa, bb = f"social/people/{a.pk}", f"social/people/{b.pk}"
    anya.post(bb, {"action": "subscribe"})
    boris.post(aa, {"action": "subscribe"})
    url = f"social/markets/{team_market().pk}"
    assert anya.post(url, {"broadcast": True})[1]["queued"] == 1
    assert boris.post(aa, {"action": "block"})[1]["blocked"]
    assert not AuthorSubscription.objects.exists() and not Friendship.objects.exists()
    assert BotMessage.objects.get(kind="friend_market").status == "skipped"
    assert boris.get("social")[1]["blocked"][0]["id"] == a.pk
    for action in ("subscribe", "request", "accept"):
        assert anya.post(bb, {"action": action})[0] == 400
    assert anya.post(url, {"invite": b.pk})[0] == 400
    assert anya.post(bb, {"action": "unblock"})[1]["restricted"]
    assert not boris.post(aa, {"action": "unblock"})[1]["restricted"]
    assert not AuthorSubscription.objects.exists() and not Friendship.objects.exists()


def test_per_friend_visibility_and_invites(anya, boris):
    a, b = trader(1001), trader(1002)
    aa, bb = f"social/people/{a.pk}", f"social/people/{b.pk}"
    def change(name, allow=False):
        return anya.post(bb, {"action": "permission", "name": name, "allow": allow})
    assert change("allow_avatar")[0] == 400
    connect(anya, boris)
    assert change("blocked")[0] == 400
    a.photo_url = "https://example.org/a.jpg"
    a.save(update_fields=["photo_url"])
    q = team_market()
    url = f"social/markets/{q.pk}"
    services.buy(a, q, "yes", 10, friends_shared=True, friends_counted=True)
    for name in ("allow_invites", "allow_avatar", "allow_bets", "allow_markets"):
        assert change(name)[1]["permissions"][name] is False
    assert boris.get(aa + "/bets")[0] == 404
    assert "calibration" not in boris.get(aa)[1]
    assert not boris.get(url + "/votes")[1]["activity"]
    assert not boris.get("markets", sort="friends")[1]["items"]
    assert boris.get("social")[1]["people"][0]["photo_url"] is None
    assert boris.get(f"traders/{a.pk}")[1]["photo_url"] is None
    assert boris.post(url, {"invite": a.pk})[0] == 400
    boris.post(aa, {"action": "subscribe"})
    authored = services.create_question(creator=a, title="Турнир", resolution_criteria="Итог")
    assert not boris.get(aa)[1]["created"]
    assert not Notification.objects.filter(kind="author_market").exists()
    assert boris.get(f"markets/{authored.pk}")[1]["author"]["photo_url"] is None
    assert authored.pk in [item["id"] for item in boris.get("markets", sort="new")[1]["items"]]
    for name in ("allow_invites", "allow_avatar", "allow_bets", "allow_markets"):
        assert change(name, True)[0] == 200
    assert boris.get(aa + "/bets")[1]["items"]
    assert boris.get(aa)[1]["created"]
    assert boris.get(f"traders/{a.pk}")[1]["photo_url"] == a.photo_url
    assert boris.post(url, {"invite": a.pk})[0] == 200


def test_recommendations_rate_limit_and_author_dedup(anya, boris):
    from market.bot_notifications import _friend_message_allowed
    connect(anya, boris)
    a = trader(1001)
    target = f"social/people/{a.pk}"
    boris.post(target, {"action": "subscribe"})
    root = services.create_question(creator=a, title="Пример", resolution_criteria="Итог")
    assert anya.post(f"social/markets/{root.pk}", {"broadcast": True})[1]["queued"] == 0
    for expected in [1, 1, 1, 0]:
        assert anya.post(f"social/markets/{team_market().pk}", {"broadcast": True})[1]["queued"] == expected
    msg = BotMessage.objects.filter(kind="friend_market").first()
    boris.post(target, {"action": "unsubscribe"})
    assert not _friend_message_allowed(msg)
    assert not BotMessage.objects.filter(kind="friend_market", status="queued").exists()


def test_personal_invites_and_broadcast_share_one_limit(anya, boris):
    connect(anya, boris)
    a, b = trader(1001), trader(1002)
    url = f"social/markets/{team_market().pk}"
    assert anya.post(url, {"invite": b.pk})[0] == 200
    boris.post(f"social/people/{a.pk}", {"action": "subscribe"})
    assert anya.post(url, {"broadcast": True})[1]["delivered"] == 0
    for _ in range(2):
        url = f"social/markets/{team_market().pk}"
        assert anya.post(url, {"broadcast": True})[1]["delivered"] == 1
        assert anya.post(url, {"invite": b.pk})[0] == 200
    assert MarketInvitation.objects.count() == 1
    assert anya.post(f"social/markets/{team_market().pk}", {"invite": b.pk})[0] == 400


def test_block_pending_request_and_nonfriend_notifications(anya, boris):
    a, b = trader(1001), trader(1002)
    aa, bb = f"social/people/{a.pk}", f"social/people/{b.pk}"
    assert anya.post(bb, {"action": "request"})[1]["state"] == "sent"
    assert boris.post(aa, {"action": "block"})[1]["blocked"]
    assert not Friendship.objects.exists()
    assert not boris.get("social", preview=1)[1]["has_new_requests"]
    assert anya.post(bb, {"action": "request"})[0] == 400
    assert not boris.post(aa, {"action": "unblock"})[1]["restricted"]
    assert boris.post(aa, {"action": "subscribe"})[1]["subscribed"]
    assert anya.post(f"social/markets/{team_market().pk}", {"broadcast": True})[1]["delivered"] == 0


def test_separate_friends_and_requests(anya, boris):
    connect(anya, boris)
    a, b = trader(1001), trader(1002)
    incoming = Trader.objects.create(telegram_chat_id=12301, pseudonym="In")
    outgoing = Trader.objects.create(telegram_chat_id=12302, pseudonym="Out")
    pair = Friendship.objects.create(first=a, second=incoming, requested_by=incoming)
    Friendship.objects.create(first=a, second=outgoing, requested_by=a)
    friends = anya.get("social", list="friends")[1]
    assert [row["id"] for row in friends["people"]] == [b.pk]
    assert "unread_requests" not in friends
    assert anya.get("social", preview=1)[1]["has_new_requests"]
    requests = anya.get("social", list="requests")[1]
    assert {row["id"]: row["state"] for row in requests["people"]} == {incoming.pk: "received", outgoing.pk: "sent"}
    assert requests["unread_requests"] == [pair.pk]


def test_web_friend_request_is_visible_and_can_be_accepted(boris, client, django_user_model):
    user = django_user_model.objects.create_user(username="web")
    sender = Trader.objects.create(user=user, pseudonym="Web")
    recipient = trader(1002)
    client.force_login(user)
    response = client.post(f"/api/social/people/{recipient.pk}", {"action": "request"},
                           content_type="application/json", headers={"X-Market-Client": "web"})
    assert response.status_code == 200 and response.json()["state"] == "sent"
    incoming = boris.get("social", list="requests")[1]
    assert [(p["id"], p["state"]) for p in incoming["people"]] == [(sender.pk, "received")]
    assert incoming["unread_requests"]
    assert boris.post(f"social/people/{sender.pk}", {"action": "accept"})[1]["state"] == "friends"
    assert [p["id"] for p in boris.get("social", list="friends")[1]["people"]] == [sender.pk]


@pytest.mark.parametrize("linked", [False, True])
def test_inactive_accounts_are_excluded_from_social(boris, django_user_model, linked):
    user = django_user_model.objects.create_user(username="inactive", is_active=False)
    inactive = Trader.objects.create(user=user, telegram_chat_id=1234 if linked else None)
    assert boris.get(f"social/people/{inactive.pk}")[0] == 404
    assert boris.get(f"traders/{inactive.pk}")[0] == 404


def test_new_web_profile_opens_by_game_id_before_first_trade(boris, django_user_model):
    user = django_user_model.objects.create_user(username="newcomer")
    newcomer = Trader.objects.create(user=user, pseudonym="Newcomer")
    assert boris.get(f"traders/{newcomer.pk}")[0] == 200
    assert boris.post(f"social/people/{newcomer.pk}", {"action": "request"})[1]["state"] == "sent"
