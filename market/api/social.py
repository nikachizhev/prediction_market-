"""Only explicit friendships can see voluntarily shared public-market purchases."""
from django.db import transaction
from django.db.models import Max, Q
from django.http import JsonResponse
from django.utils import timezone

from .. import bot_notifications, chats
from ..statistics import calibration
from ..access import visible_questions
from ..friends import (accepted_ids, capped_recipients, hidden_avatars, lock_contacts, manual_notices,
                       pause_requests, request_paused, visible_bettors)
from ..models import AuthorSubscription, BotMessage, ContactRestriction, Friendship, Notification, MarketInvitation, Question, Trade, Trader
from ..notifications import notify
from . import serializers as s
from .views import BadRequest, body, endpoint


def people():
    return Trader.objects.filter(
        Q(user__is_active=True) | Q(user__isnull=True, telegram_chat_id__isnull=False)
    )


def public():
    return visible_questions().filter(kind=Question.Kind.LMSR, parent=None)


def purchases():
    return Trade.objects.filter(cost__gt=0, question__in=visible_questions().filter(Q(parent=None) | Q(parent__in=public()), kind=Question.Kind.LMSR)).select_related("question", "trader")


def card(t):
    return {"id": t.pk, "name": t.display_name}


def activity(rows, own=False):
    return [{"id": t.pk, "author": card(t.trader), "market": t.question_id, "title": t.question.title,
             "side": t.side, "amount": s.money(t.cost), "at": s.iso(t.created_at),
             "shared": t.friends_shared_at is not None, **({"counted": t.friends_counted} if own else {})}
            for t in (rows.order_by("-pk") if own else rows.order_by("-friends_shared_at", "-pk")[:50])]


def eligible(me):
    return purchases().filter(trader__in=people().filter(pk__in=visible_bettors(me))).filter(
        Q(friends_counted=True) | Q(friends_shared_at__isnull=False))


def friend_markets(me):
    """Only the market is listed. Never attach the buyer or a side to the feed."""
    from django.db.models import OuterRef, Subquery
    from django.db.models.functions import Coalesce

    visible = visible_questions(me).filter(kind=Question.Kind.LMSR, hidden_at=None)
    buyers = people().filter(pk__in=visible_bettors(me))
    buys = Trade.objects.filter(trader__in=buyers, cost__gt=0, question__in=visible).filter(
        Q(friends_counted=True) | Q(friends_shared_at__isnull=False)
    ).annotate(root=Coalesce("question__parent_id", "question_id"))
    candidates = visible.filter(parent=None, pk__in=buys.values("root"))
    groups = chats.chats_of(me).filter(pk__in=candidates.values("group_id"))
    allowed = [g.pk for g in groups if chats.check_member(me, g, require_fresh=True)]
    latest = buys.filter(root=OuterRef("pk")).order_by("-created_at", "-id")
    return candidates.filter(Q(group=None) | Q(group_id__in=allowed)).annotate(
        last_friend_trade=Subquery(latest.values("created_at")[:1])
    ).select_related("group")


@endpoint("GET")
def social(request):
    me = request.trader
    pairs = Friendship.objects.filter(Q(first=me) | Q(second=me))
    section = request.GET.get("list")
    if section in ("friends", "requests"):
        pairs = pairs.filter(accepted=section == "friends")
    states, views, unseen = {}, {}, {}
    for pair in pairs:
        first = pair.first_id == me.pk
        other = pair.second_id if first else pair.first_id
        states[other] = "friends" if pair.accepted else "sent" if pair.requested_by_id == me.pk else "received"
        if states[other] == "received" and not pair.request_seen:
            unseen[other] = pair.pk
        views[other] = pair.views_by_first if first else pair.views_by_second
    contacts = sorted(people().filter(pk__in=states),
                      key=lambda t: (-views[t.pk], t.display_name.casefold(), t.pk))
    unread = [unseen[t.pk] for t in contacts if t.pk in unseen]
    hidden_photos = hidden_avatars(me)

    def contact(t):
        return {**card(t), "photo_url": None if t.pk in hidden_photos else t.photo_url or None, "state": states[t.pk]}

    if section == "friends":
        return {"people": [contact(t) for t in contacts]}
    if section == "requests":
        return {"people": [contact(t) for t in contacts], "unread_requests": unread}

    blocked = Trader.objects.filter(restricted_by__owner=me, restricted_by__blocked=True).order_by("pk")
    if request.GET.get("preview") == "1":
        friends = [t for t in contacts if states[t.pk] == "friends"]
        return {"people": [contact(t) for t in friends[:3]], "friend_count": len(friends),
                "has_new_requests": bool(unread), "blocked": [card(t) for t in blocked]}
    # No names, sides, timestamps or purchase counts in the friends feed.
    from django.db.models.functions import Coalesce
    ids = eligible(me).annotate(root=Coalesce("question__parent_id", "question_id")).values(
        "root").annotate(last=Max("created_at")).order_by("-last").values_list("root", flat=True)[:50]
    markets = public().in_bulk(list(ids))
    return {"blocked": [card(t) for t in blocked],
            "people": [contact(t) for t in contacts], "unread_requests": unread,
            "markets": [{"id": i, "title": markets[i].title} for i in ids if i in markets]}


def positive(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise BadRequest("Неверный номер.")
    return value


@endpoint("POST")
def requests_seen(request):
    ids = body(request).get("ids")
    if not isinstance(ids, list):
        raise BadRequest("Нужен список заявок.")
    me = request.trader
    # Match the displayed requests only. A replacement from the same person stays unread.
    changed = Friendship.objects.filter(
        Q(first=me) | Q(second=me), pk__in=[positive(i) for i in ids], accepted=False, request_seen=False,
    ).exclude(requested_by=me).update(request_seen=True)
    return {"updated": changed}


def active_public(now):
    return visible_questions().filter(
        Q(deadline=None) | Q(deadline__gt=now),
        hidden_at=None, kind=Question.Kind.LMSR, status=Question.Status.OPEN,
    )


@endpoint("GET")
def active_bets(request, pk):
    """One entry per explicitly shared side still held on an active public market."""
    if positive(pk) not in visible_bettors(request.trader) or not people().filter(pk=pk).exists():
        return JsonResponse({"error": "Ставки доступны только друзьям."}, status=404)

    active = active_public(timezone.now())
    roots = active.filter(parent=None)
    questions = active.filter(Q(parent=None) | Q(parent__in=roots))
    trades = Trade.objects.filter(trader_id=pk, question__in=questions)
    shared_questions = trades.filter(friends_shared_at__isnull=False).values("question_id")
    history = trades.filter(question_id__in=shared_questions).order_by("pk")

    # A full sale ends the disclosure for that side, even after a later private buy.
    held = {}
    disclosed = {}
    for question_id, side, shares, shared_at, trade_id in history.values_list(
            "question_id", "side", "shares", "friends_shared_at", "pk"):
        key = (question_id, side)
        held[key] = held.get(key, 0) + shares
        if held[key] <= 0:
            disclosed.pop(key, None)
        elif shares > 0 and shared_at is not None:
            disclosed[key] = trade_id

    rows = (trades.filter(pk__in=disclosed.values(), friends_shared_at__isnull=False)
            .select_related("question__parent").order_by("-pk"))
    items = []
    for trade in rows:
        question = trade.question
        root = question.parent or question
        items.append({"id": trade.pk, "market": root.pk, "title": root.title, "side": trade.side,
                      "option": (question.option_label or question.title) if question.parent_id else None,
                      "closes_at": s.iso(root.deadline)})
    return {"items": items}


PERMISSIONS = ("allow_invites", "allow_bets", "allow_markets", "allow_avatar")


def cancel_alerts(sender, recipient):
    BotMessage.objects.filter(trader=recipient, status=BotMessage.Status.QUEUED).filter(
        Q(kind="friend_market", key__startswith=f"friends:{sender.pk}:") |
        Q(kind="author_market", question__creator=sender)
    ).update(status=BotMessage.Status.SKIPPED)


@endpoint("GET", "POST")
@transaction.atomic
def person(request, pk):
    me = request.trader
    other = people().filter(pk=positive(pk)).first()
    if not other or other == me:
        return JsonResponse({"error": "Профиль недоступен."}, status=404)
    a, b = sorted((me.pk, pk))
    if request.method == "POST":
        lock_contacts(a, b)
    pairs = Friendship.objects.select_for_update().filter(first_id=a, second_id=b)
    pair = pairs.first()
    subscriptions = AuthorSubscription.objects.filter(subscriber=me, author=other)
    mine = ContactRestriction.objects.filter(owner=me, target=other)
    theirs = ContactRestriction.objects.filter(owner=other, target=me, blocked=True)
    data = body(request) if request.method == "POST" else {}
    action = data.get("action")
    if action == "block":
        ContactRestriction.objects.update_or_create(owner=me, target=other, defaults={"blocked": True})
        cancel_alerts(me, other)
        cancel_alerts(other, me)
        pairs.delete()
        pair = None
        AuthorSubscription.objects.filter(Q(subscriber=me, author=other) | Q(subscriber=other, author=me)).delete()
    elif action == "unblock":
        mine.filter(blocked=True).update(blocked=False)
    blocked = mine.filter(blocked=True).exists()
    if blocked or theirs.exists():
        if request.method == "POST" and action not in ("block", "unblock"):
            raise BadRequest("Взаимодействие недоступно.")
        return {"state": "none", "subscribed": False, "restricted": True, "blocked": blocked, "created": []}
    if request.method == "POST" and action != "unblock":
        if action == "permission":
            name, allow = data.get("name"), data.get("allow")
            if not pair or not pair.accepted or name not in PERMISSIONS or type(allow) is not bool:
                raise BadRequest("Проверь настройки доступа и статус дружбы.")
            ContactRestriction.objects.update_or_create(owner=me, target=other, defaults={name: allow})
            if name == "allow_markets" and not allow:
                BotMessage.objects.filter(trader=other, question__creator=me, status=BotMessage.Status.QUEUED).filter(
                    Q(kind="author_market") | Q(kind="friend_market", key__startswith=f"friends:{me.pk}:")
                ).update(status=BotMessage.Status.SKIPPED)
        elif action == "subscribe":
            subscriptions.get_or_create(subscriber=me, author=other)
        elif action == "unsubscribe":
            subscriptions.delete()
            cancel_alerts(other, me)
        elif action in ("decline", "remove") and pair and not pair.accepted and pair.requested_by_id == pk:
            pause_requests(me, other)
            pair.delete()
            pair = None
        elif action == "request":
            if not pair and request_paused(me, other):
                raise BadRequest("После отклонения заявки нужно подождать 24 часа.")
            pair, created = pairs.get_or_create(first_id=a, second_id=b, defaults={"requested_by": me})
            if created:
                notify(other, f"{me.display_name} хочет добавить тебя в друзья. Открой «Друзья» в профиле.",
                       kind="friend_request", key=f"social-request:{a}:{b}:{me.pk}:{timezone.now().date()}")
        elif action == "accept" and pair and pair.requested_by_id == pk and not pair.accepted:
            pair.accepted = True
            pair.save(update_fields=["accepted"])
            notify(other, f"{me.display_name} теперь в твоём списке друзей.", kind="friend_accepted")
        elif action == "remove" and pair:
            pair.delete()
            pair = None
        else:
            raise BadRequest("Обнови список друзей.")
    access = ContactRestriction.objects.filter(owner=other, target=me).first() or ContactRestriction()
    permissions = mine.values(*PERMISSIONS).first() or dict.fromkeys(PERMISSIONS, True)
    stats = {}
    if pair and pair.accepted and access.allow_bets:
        buckets = calibration(other, public_only=True)
        stats = {"calibration": buckets, "correct": sum(b["hits"] for b in buckets),
                 "count": sum(b["count"] for b in buckets)}
    return {"state": "none" if not pair else "friends" if pair.accepted else
            "sent" if pair.requested_by_id == me.pk else "received",
            "subscribed": subscriptions.exists(), "restricted": False, "blocked": False, **stats,
            "permissions": permissions, "bets_visible": access.allow_bets, "markets_visible": access.allow_markets,
            "created": [{"id": q.pk, "title": q.title, "closes_at": s.iso(q.deadline)}
                        for q in active_public(timezone.now()).filter(parent=None, creator=other)
                        .only("title", "deadline").order_by("-pk")] if access.allow_markets else []}


@endpoint("GET", "POST")
@transaction.atomic
def market(request, pk):
    me = request.trader
    q = public().get(pk=positive(pk))
    mine = purchases().filter(Q(question=q) | Q(question__parent=q), trader=me)
    data = body(request) if request.method == "POST" else {}
    if data.get("broadcast") is True or "invite" in data:
        if not q.accepting_entries or q.hidden_at:
            raise BadRequest("Поделиться можно только открытым рынком.")
        # Serialize sends from this account, including simultaneous clicks in two tabs.
        Trader.objects.select_for_update().get(pk=me.pk)
    friends = people().filter(pk__in=accepted_ids(me))
    if q.creator_id == me.pk:
        friends = friends.exclude(pk__in=ContactRestriction.objects.filter(
            owner=me, allow_markets=False).values("target_id"))
    refused = set(ContactRestriction.objects.filter(target=me, allow_invites=False).values_list("owner_id", flat=True))
    notices = manual_notices(me)
    previous = notices.filter(question=q)
    if q.creator_id == me.pk:
        previous = previous | Notification.objects.filter(question=q, kind="author_market")
    invited = set(MarketInvitation.objects.filter(question=q, sender=me).values_list("recipient_id", flat=True))
    invited.update(previous.values_list("recipient_id", flat=True))
    eligible_friends = friends.exclude(pk__in=capped_recipients(me))

    def recipients():
        if not q.accepting_entries or q.hidden_at:
            return friends.none()
        return eligible_friends.filter(author_subscriptions__author=me).exclude(pk__in=invited)

    queued = None
    delivered = 0
    if request.method == "POST":
        if data.get("broadcast") is True:
            queued = 0
            for friend in recipients():
                key = f"friends:{me.pk}:{q.pk}:{friend.pk}"
                _, message = bot_notifications.enqueue(
                    friend, "friend_market", key, f"{me.display_name} рекомендует рынок",
                    f"«{q.title}»", question=q, payload={"reply_markup": bot_notifications.market_button(q)})
                invited.add(friend.pk)
                delivered += 1
                queued += int(message is not None)
        elif "invite" in data:
            friend = positive(data["invite"])
            recipient = friends.filter(pk=friend).first()
            if not recipient or friend in refused:
                raise BadRequest("Приглашение недоступно.")
            if friend not in invited:
                if not eligible_friends.filter(pk=friend).exists():
                    raise BadRequest("Этому другу уже отправлены три рынка за последние 24 часа.")
                _, created = MarketInvitation.objects.get_or_create(sender=me, recipient=recipient, question=q)
                if created:
                    notify(recipient, f"{me.display_name} приглашает тебя на рынок «{q.title}»",
                           kind="market_invite", question=q, key=f"friends:{me.pk}:{q.pk}:{friend}")
                invited.add(friend)
        elif type(data.get("share")) is bool:
            trade = mine.filter(pk=positive(data.get("trade")))
            if not trade.exists():
                raise BadRequest("Покупка не найдена.")
            if data["share"]:
                trade.filter(friends_shared_at=None).update(friends_shared_at=timezone.now())
            else:
                trade.update(friends_shared_at=None)
        else:
            raise BadRequest("Неизвестное действие.")
    return {"people": [{**card(t), "invited": t.pk in invited} for t in friends if t.pk not in refused],
            "has_friends": friends.exists(), "recipients": recipients().count(), "delivered": delivered, "queued": queued, "mine": activity(mine, own=True)}


@endpoint("GET")
def votes(request, pk):
    root = public().get(pk=positive(pk))
    rows = eligible(request.trader).filter(Q(question=root) | Q(question__parent=root))
    latest = {}
    for question, author, side in rows.filter(friends_counted=True).order_by("pk").values_list(
            "question_id", "trader_id", "side"):
        latest.setdefault(question, {})[author] = side
    stats = []
    for q in visible_questions().filter(pk__in=latest).order_by("pk"):
        sides = latest[q.pk].values()
        if len(sides) >= 3:
            stats.append({"title": q.option_label or q.title, "count": len(sides),
                          "yes": round(100 * sum(side == "yes" for side in sides) / len(sides))})
    return {"stats": stats, "activity": activity(rows.filter(friends_shared_at__isnull=False))}
