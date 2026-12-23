"""Mini App JSON API. Money changes go through market.services only."""
from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.http.response import HttpResponseBase
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt

from .. import chats, services
from ..access import visible_questions
from ..miniapp_auth import api_view
from ..models import Challenge, FeedDismissal, Friendship, Group, LedgerEntry, MarketComplaint, MarketSubscription, Position, Question, Trade, Trader
from ..services import MarketError
from . import serializers as s
from ..evidence import evidence_response

PAGE = 20


class BadRequest(Exception):
    pass


class Unavailable(Exception):
    """An outside service (Telegram, the AI model) failed: 503, the client has a fallback."""


class LimitReached(Exception):
    """A per-user daily limit (the AI helper's) is used up: 429."""


def endpoint(*methods, create: bool = False):
    """Authenticated JSON view; MarketError/BadRequest become 400, unknown market 404.

    A view returns a dict or list (sent as JSON) or a ready response.
    """
    def decorate(view):
        @csrf_exempt
        @api_view(create=create)
        def wrapper(request, *args, **kwargs):
            if request.method not in methods:
                return JsonResponse({"error": "Метод не поддерживается."}, status=405)
            try:
                result = view(request, *args, **kwargs)
            except (MarketError, BadRequest) as exc:
                return JsonResponse({"error": str(exc)}, status=400)
            except LimitReached as exc:
                return JsonResponse({"error": str(exc)}, status=429)
            except Unavailable as exc:
                return JsonResponse({"error": str(exc)}, status=503)
            except Question.DoesNotExist:
                return JsonResponse({"error": "Рынок не найден."}, status=404)
            except Challenge.DoesNotExist:
                # Someone else's challenge looks like one that never existed (spec E11).
                return JsonResponse({"error": "Вызов не найден."}, status=404)
            except Group.DoesNotExist:
                # An unknown chat code and someone else's chat look the same (spec E8.2).
                return JsonResponse({"error": "Чат не найден."}, status=404)
            return result if isinstance(result, HttpResponseBase) else JsonResponse(result, safe=False)
        wrapper.__name__ = view.__name__
        return wrapper
    return decorate


def body(request) -> dict:
    try:
        data = json.loads(request.body or b"{}")
    except ValueError:
        raise BadRequest("Неверный запрос.") from None
    if not isinstance(data, dict):
        raise BadRequest("Неверный запрос.")
    return data


def amount_of(value) -> Decimal:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise BadRequest("Укажите сумму числом.") from None
    if not amount.is_finite():
        raise BadRequest("Укажите сумму числом.")
    return amount


def side_of(value) -> str:
    if value not in ("yes", "no"):
        raise BadRequest("Выберите ДА или НЕТ.")
    return value


def feed_markets(trader: Trader):
    """Markets the Mini App lists: visible, top-level LMSR, not hidden by complaints.

    Default feeds and similar markets exclude private chats. «Новые» checks access separately.
    """
    return (visible_questions(trader).filter(kind=Question.Kind.LMSR, hidden_at__isnull=True, parent__isnull=True)
            .exclude(group__kind="chat").select_related("group"))


def get_market(trader: Trader, pk: int) -> Question:
    """A market the trader may open; someone else's private market is indistinguishable from a missing one.

    A chat market asks Telegram whether the trader is still in the chat (cached, `chats.check_member`):
    who left loses access at once, and a member opening a chat market link for the first time gets in.
    """
    question = Question.objects.filter(kind=Question.Kind.LMSR, publication_state="approved").select_related("group").get(pk=pk)
    group = question.group
    if group is not None and group.is_chat:
        if not chats.check_member(trader, group):
            raise Question.DoesNotExist
        return question
    return visible_questions(trader).filter(kind=Question.Kind.LMSR).select_related("group").get(pk=pk)


def chat_for(trader: Trader, code) -> Group:
    """The chat named by a link code if the trader is in it now; otherwise Group.DoesNotExist (404)."""
    if not isinstance(code, str):
        raise BadRequest("Неверный код чата.")
    group = chats.by_code(code)
    if group is None or not chats.check_member(trader, group):
        raise Group.DoesNotExist
    return group


def interests_of(value) -> list[str]:
    """Category slugs from the onboarding picker, deduplicated, in the categories' order."""
    from ..models import CATEGORIES
    slugs = [slug for slug, _ in CATEGORIES]
    if not isinstance(value, list) or any(not isinstance(v, str) or v not in slugs for v in value):
        raise BadRequest("Выберите темы из списка.")
    return [slug for slug in slugs if slug in value]


def notify_of(value) -> dict[str, bool]:
    """Partial bot notification switches: known kinds only, true/false only."""
    from ..bot_notifications import KINDS
    if not isinstance(value, dict):
        raise BadRequest("Настройки уведомлений — неверный формат.")
    if any(key not in KINDS for key in value):
        raise BadRequest("Неизвестный тип уведомлений.")
    if any(not isinstance(v, bool) for v in value.values()):
        raise BadRequest("Уведомление можно только включить или выключить.")
    return dict(value)


# --- account -------------------------------------------------------------------------

@endpoint("POST", create=True)
def session(request):
    trader = request.trader
    granted = []
    if request.trader_created:
        starter = trader.ledger.filter(kind=LedgerEntry.Kind.STARTER).first()
        if starter:
            granted.append({"kind": "starter", "amount": s.money(starter.amount)})
        services.skip_daily_reward_today(trader)
    reward = services.claim_daily_reward(trader)
    if reward:
        granted.append({"kind": "daily", "amount": s.money(reward.coins)})
    insurance = services.claim_insurance(trader)
    if insurance:
        granted.append({"kind": "insurance", "amount": s.money(insurance.amount)})
    from ..events import log_event
    log_event(trader, "app_open", {"start_param": request.telegram.start_param, "new": request.trader_created})
    from ..miniapp_auth import broadcast_from_start_param
    opened = broadcast_from_start_param(request.telegram.start_param)
    if opened:
        from ..events import BROADCAST_OPEN
        log_event(trader, BROADCAST_OPEN, {"name": opened[0], "market": opened[1]})
    trader.refresh_from_db()
    return {"me": s.me(trader), "new_account": request.trader_created, "granted": granted}


@endpoint("GET", "PATCH")
def me(request):
    trader = request.trader
    if request.method == "PATCH":
        data = body(request)
        fields = []
        if "pseudonym" in data:
            pseudonym = str(data["pseudonym"] or "").strip()
            if not 2 <= len(pseudonym) <= 32:
                raise BadRequest("Псевдоним — от 2 до 32 символов.")
            trader.pseudonym = pseudonym
            fields.append("pseudonym")
        if "show_real_name" in data:
            trader.show_real_name = bool(data["show_real_name"])
            fields.append("show_real_name")
        if "interests" in data:
            trader.interests = interests_of(data["interests"])
            fields.append("interests")
        if "notify" in data:
            trader.notify_prefs = {**(trader.notify_prefs or {}), **notify_of(data["notify"])}
            fields.append("notify_prefs")
        if "notify_quiet" in data:
            if not isinstance(data["notify_quiet"], bool):
                raise BadRequest("Тихий режим можно только включить или выключить.")
            trader.notify_prefs = {**(trader.notify_prefs or {}), "quiet": data["notify_quiet"]}
            if "notify_prefs" not in fields:
                fields.append("notify_prefs")
        if data.get("onboarded") and not trader.onboarded_at:
            trader.onboarded_at = timezone.now()
            fields.append("onboarded_at")
        if fields:
            trader.save(update_fields=fields)
            if "interests" in fields:
                from ..events import log_event
                log_event(trader, "interests_update", {"categories": trader.interests})
    return s.me(trader)


@endpoint("GET")
def categories(request):
    return s.categories()


# --- markets -------------------------------------------------------------------------

@endpoint("GET", "POST")
def markets(request):
    if request.method == "POST":
        return create_market(request)
    trader = request.trader
    now = timezone.now()
    from ..recommendations import exclude_dismissed, recommended, reason
    sort = request.GET.get("sort", "hot")
    accepting = Q(status=Question.Status.OPEN) & (Q(deadline=None) | Q(deadline__gt=now))
    if sort in ("archive", "new"):
        qs = visible_questions(trader).filter(
            kind=Question.Kind.LMSR, parent=None, hidden_at=None,
        ).select_related("group")
        if sort == "archive":
            qs = qs.exclude(accepting)
    elif sort == "friends":
        from .social import friend_markets
        qs = friend_markets(trader)
    else:
        qs = feed_markets(trader)
    if sort in ("recommended", "new"):
        qs = qs.exclude(creator=trader)
    if sort != "archive":
        qs = exclude_dismissed(qs, trader).filter(accepting)
    category = request.GET.get("category", "")
    if category:
        qs = qs.filter(category=category)
    query = request.GET.get("q", "").strip()
    if query:
        qs = qs.filter(title__icontains=query)
    if sort in ("archive", "new"):
        groups = chats.chats_of(trader).filter(pk__in=qs.values("group_id"))
        allowed = [g.pk for g in groups if chats.check_member(trader, g, require_fresh=True)]
        qs = qs.filter(~Q(group__kind="chat") | Q(group_id__in=allowed))
    if sort == "archive":
        qs = qs.order_by(Coalesce("deadline", "resolved_at", "created_at").desc(), "-id")
    elif sort == "friends":
        qs = qs.order_by("-last_friend_trade", "-id")
    elif sort == "recommended":
        qs = recommended(qs, trader, now)
    elif sort == "new":
        qs = qs.order_by("-created_at", "-id")
    elif sort == "soon":
        qs = qs.filter(deadline__gt=now).order_by("deadline", "id")
    else:
        qs = qs.annotate(recent=Count("trades", filter=Q(trades__created_at__gte=now - timedelta(days=1)))) \
               .order_by("-recent", "-created_at", "-id")
    try:
        page = max(1, int(request.GET.get("page", 1)))
    except ValueError:
        page = 1
    total = qs.count()
    items = list(qs[(page - 1) * PAGE: page * PAGE])
    starred = s.starred_ids(trader)
    sides = {} if sort == "friends" else s.my_sides(trader, [q.pk for q in items])
    cards = [s.card(q, starred=starred, now=now, my_side=sides.get(q.pk),
                    trader=None if sort == "friends" else trader) for q in items]
    if sort == "recommended":
        for card, question in zip(cards, items):
            card["recommendation_reason"] = reason(question)
    return {"items": cards,
            "next_page": page + 1 if page * PAGE < total else None, "total": total}


@endpoint("POST")
def dismiss_market(request, pk):
    question = get_market(request.trader, pk)
    dismissed = body(request).get("dismissed")
    if not isinstance(dismissed, bool):
        raise BadRequest("Укажите dismissed: true или false.")
    from ..events import log_event
    if dismissed:
        _, created = FeedDismissal.objects.get_or_create(trader=request.trader, question=question)
        if created:
            log_event(request.trader, "market_dismiss", {"market": question.pk})
    else:
        deleted, _ = FeedDismissal.objects.filter(trader=request.trader, question=question).delete()
        if deleted:
            log_event(request.trader, "market_restore", {"market": question.pk})
    return {"dismissed": dismissed}


@endpoint("POST")
def reset_dismissals(request):
    deleted, _ = FeedDismissal.objects.filter(trader=request.trader).delete()
    if deleted:
        from ..events import log_event
        log_event(request.trader, "feed_restore_all", {"count": deleted})
    return {"restored": deleted}


# `assist` in POST /api/markets (docs/api.md «Фаза 3a», «Фаза 3d»): the wizard's card and the one-line screen.
ASSIST_VALUES = ("accepted", "edited", "undone", "oneline", "oneline_edited")


def _same_key(stored, sent) -> bool:
    """Is `sent` the request key the draft's market was created with (a replay of that request)?"""
    import uuid
    try:
        return stored is not None and uuid.UUID(str(sent)) == stored
    except (ValueError, TypeError, AttributeError):
        return False


def create_market(request):
    data = body(request)
    # «Объявить в чате» (spec E8.4): only with a chat, ignored for the public feed.
    announce = data.get("announce")
    if announce is not None and not isinstance(announce, bool):
        raise BadRequest("Укажите announce: true или false.")
    ai_check, ai_source = data.get("ai_check"), data.get("ai_source")
    if ai_check is not None and not isinstance(ai_check, bool):
        raise BadRequest("Укажите ai_check: true или false.")
    if ai_source is not None and not isinstance(ai_source, str):
        raise BadRequest("Укажите ai_source строкой.")
    group = None
    if data.get("chat") not in (None, ""):
        group = chat_for(request.trader, data["chat"])
        # The price by chat size is taken now and fixed in the market (spec E5).
        chats.refresh_member_count(group)
    draft = None
    if data.get("draft") not in (None, ""):
        # A draft from /market in a chat (spec E9.4): only one's own, live, of the same chat; else 404.
        from ..models import MarketDraft
        from .draft_views import find_draft, not_found
        draft = find_draft(request.trader, data["draft"])
        if draft is None or group is None or draft.group_id != group.pk:
            return not_found()
    closes_at = parse_datetime(str(data.get("closes_at") or ""))
    resolves_at = parse_datetime(str(data.get("resolves_at") or ""))
    for value in (closes_at, resolves_at):
        if value is not None and timezone.is_naive(value):
            raise BadRequest("Укажите дату с часовым поясом.")
    expected_cost = data.get("expected_cost")
    if expected_cost is not None and (isinstance(expected_cost, bool) or not isinstance(expected_cost, int)):
        raise BadRequest("Укажите expected_cost числом.")
    try:
        with transaction.atomic():
            if draft is not None:
                # The lock keeps the chat's `Создать` button and this request from making two markets of one draft.
                draft = MarketDraft.objects.select_for_update().get(pk=draft.pk)
                if draft.question_id and not _same_key(draft.question.request_key, data.get("request_key")):
                    raise BadRequest("Рынок по этому черновику уже создан.")
            question = services.create_market(
                request.trader, title=str(data.get("title") or ""), criteria=str(data.get("criteria") or ""),
                category=str(data.get("category") or ""), closes_at=closes_at, resolves_at=resolves_at,
                request_key=data.get("request_key") or None, group=group, options=data.get("options"),
                announce=(bool(announce) and group is not None) or draft is not None, expected_cost=expected_cost,
                ai_check=bool(ai_check), ai_source=ai_source or "")
            if draft is not None and not draft.question_id:
                draft.question = question
                draft.save(update_fields=["question"])
    except services.PriceChanged as exc:
        return JsonResponse({"error": str(exc), "creation_cost": s.money(exc.cost)}, status=409)
    if question.publication_state != "approved":
        request.trader.refresh_from_db()
        return {"market": None, "publication": question.publication_state, "draft_id": question.pk,
                "balance": s.money(request.trader.balance), "bot_notified": None}
    # null on a replayed request: the message went out with the first one.
    bot_notified = None
    if not question.replayed:
        import re
        from ..bot_resolution import announce_created
        from ..events import log_event
        props = {"market": question.pk, "category": question.category}
        if group is not None:
            # Only the fact: no chat ID or link code in analytics.
            props["chat"] = True
            props["announce"] = question.announce
        # Analytics only (docs/api.md «Фаза 3a»): unknown values are dropped, the market is created anyway.
        if data.get("assist") in ASSIST_VALUES:
            props["assist"] = data["assist"]
        if draft is not None:
            props["draft"] = True
            props["announce"] = True
        template = data.get("template")
        if isinstance(template, str) and re.fullmatch(r"[a-z0-9_-]{1,40}", template):
            props["template"] = template
        log_event(request.trader, "market_create", props)
        bot_notified = announce_created(question)
    request.trader.refresh_from_db()
    return {"market": s.detail(question, request.trader), "balance": s.money(request.trader.balance),
            "bot_notified": bot_notified}


OPEN_NOW = 3  # «Сейчас открыто» on a finished market (spec E12.5)


@endpoint("GET")
def market(request, pk):
    trader = request.trader
    question = get_market(trader, pk)
    data = s.detail(question, trader)
    if not question.parent_id and question.status in (Question.Status.RESOLVED, Question.Status.ANNULLED):
        # Who came by a brag card's link finds a finished market: offer open markets of the general feed.
        from ..recommendations import exclude_dismissed
        now = timezone.now()
        open_now = (exclude_dismissed(feed_markets(trader), trader)
                    .filter(Q(deadline__isnull=True) | Q(deadline__gt=now), status=Question.Status.OPEN)
                    .exclude(pk=question.pk)
                    .exclude(creator=trader)
                    .annotate(recent=Count("trades", filter=Q(trades__created_at__gte=now - timedelta(days=1))))
                    .order_by("-recent", "-created_at", "-id")[:OPEN_NOW])
        items = list(open_now)
        sides = s.my_sides(trader, [q.pk for q in items])
        starred = s.starred_ids(trader)
        data["open_now"] = [s.card(q, starred=starred, now=now, my_side=sides.get(q.pk), trader=trader) for q in items]
    return data


@endpoint("GET")
def market_evidence(request, pk):
    # The development identity fallback must not serve evidence to an anonymous request.
    scheme, _, init_data = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "tma" or not init_data.strip():
        return JsonResponse({"error": "Откройте приложение из Telegram."}, status=401)
    market = get_market(request.trader, pk)
    root = get_market(request.trader, market.parent_id) if market.parent_id else market
    if not root.resolution_state:
        raise Question.DoesNotExist
    return evidence_response(root.evidence)


@endpoint("GET")
def publication_drafts(request):
    # Only the author can read unapproved texts, including rejected personal drafts.
    qs = Question.objects.filter(creator=request.trader, parent__isnull=True).exclude(publication_state="approved")
    return {"items": [{"id": q.pk, "title": q.title, "state": q.publication_state,
                       "label": q.get_publication_state_display(), "at": s.iso(q.created_at)}
                      for q in qs.order_by("-created_at", "-pk")[:100]]}


@endpoint("GET")
def history(request, pk):
    question = get_market(request.trader, pk)
    now = timezone.now()
    spans = {"d": timedelta(days=1), "w": timedelta(days=7), "m": timedelta(days=30)}
    period = request.GET.get("period", "w")
    since = now - spans[period] if period in spans else question.created_at
    since = max(since, question.created_at)
    return {"points": s.History(question, since=since).points(since, now)}


@endpoint("POST")
def quote(request, pk):
    question = get_market(request.trader, pk)
    data = body(request)
    side, amount = side_of(data.get("side")), amount_of(data.get("amount"))
    services.check_can_trade(request.trader, question)
    q = services.quote(question, side, amount)
    return {"side": side, "amount": s.money(amount), "fee": s.money(q["fee"]), "cost": s.money(q["cost"]),
            "shares": s.shares(q["shares"]), "payout_if_win": s.money(q["payout_if_win"]),
            "prob_before": round(q["prob_before"], 4), "prob_after": round(q["new_prob"], 4),
            "max_amount": s.money(services.max_buy_amount(request.trader, question))}


def trade_result(request, question, trade):
    from ..events import log_event
    log_event(request.trader, "trade", {"market": question.pk, "side": trade.side, "sell": trade.shares < 0})
    # A position makes the market tracked by itself (spec E6.1) — no star: starred → «Всё»,
    # a position alone → «Только итог» (spec E6.3, phase 3d).
    request.trader.refresh_from_db()
    question.refresh_from_db()
    return {"balance": s.money(request.trader.balance), "market": s.detail(question, request.trader),
            "trade": {"side": trade.side, "shares": s.shares(abs(trade.shares)), "cost": s.money(abs(trade.cost)),
                      "fee": s.money(trade.fee)}}


@endpoint("POST")
def buy(request, pk):
    question = get_market(request.trader, pk)
    data = body(request)
    if not data.get("request_key"):
        raise BadRequest("Нет идентификатора покупки.")
    shared = data.get("friends_shared", True)
    if type(shared) is not bool:
        raise BadRequest("Уточни видимость ставки для друзей.")
    counted = data.get("friends_counted", False)
    if type(counted) is not bool:
        raise BadRequest("Уточни участие в статистике друзей.")
    trade = services.buy(request.trader, question, side_of(data.get("side")), amount_of(data.get("amount")),
                         request_key=data["request_key"], friends_counted=counted, friends_shared=shared)
    result = trade_result(request, question, trade)
    bonus = services.forecast_bonus_of(trade)
    if bonus:  # the first forecast of the day (spec E12.1); a repeated request reports the same bonus
        grant = services.forecast_grant(bonus)
        result["granted"] = {"kind": "forecast", "amount": s.money(grant["amount"]), "streak": grant["streak"],
                             "tomorrow": s.money(grant["tomorrow"])}
    return result


@endpoint("POST")
def sell(request, pk):
    question = get_market(request.trader, pk)
    data = body(request)
    side = side_of(data.get("side"))
    try:
        amount = Decimal(str(data.get("shares")))
    except (InvalidOperation, ValueError):
        raise BadRequest("Укажите количество.") from None
    trade = services.sell(request.trader, question, side, amount)
    return trade_result(request, question, trade)


@endpoint("POST")
def star(request, pk):
    """The star follows the market and sets its bell to «Всё»; taking it off drops the explicit level (phase 3d)."""
    from .. import notify_levels
    from ..notify_levels import forget_level
    from ..models import MarketNotifyLevel
    question = get_market(request.trader, pk)
    root = question.parent or question
    starred = bool(body(request).get("starred"))
    if starred:
        MarketSubscription.objects.get_or_create(trader=request.trader, question=root,
                                                 defaults={"last_probability": root.prob})
        notify_levels.set_level(request.trader, root, MarketNotifyLevel.Level.ALL)
    else:
        MarketSubscription.objects.filter(trader=request.trader).filter(
            Q(question=root) | Q(question__parent=root)).delete()
        forget_level(request.trader, root)
    return {"starred": starred, "notify_level": notify_levels.level(request.trader, root)}


@endpoint("POST")
def notify_level(request, pk):
    """The bell on the market card (spec E6.3, phase 3d); an option's level is the whole market's."""
    from .. import notify_levels
    question = get_market(request.trader, pk)
    value = body(request).get("level")
    if not isinstance(value, str) or value not in notify_levels.LEVELS:
        raise BadRequest("Неизвестный уровень уведомлений.")
    return {"level": notify_levels.set_level(request.trader, question, value)}


@endpoint("POST")
def share(request, pk):
    """Prepared inline message for Telegram.WebApp.shareMessage (spec E6.4)."""
    from .. import share as sharing
    from ..events import log_event
    from ..telegram import TelegramError
    question = get_market(request.trader, pk)
    try:
        prepared_id = sharing.prepare(request.trader, question)
    except TelegramError:
        raise Unavailable("Telegram сейчас недоступен. Поделитесь ссылкой.") from None
    log_event(request.trader, "share", {"market": question.pk, "via": "prepared_message"})
    return {"prepared_message_id": prepared_id}


@endpoint("POST")
def report(request, pk):
    question = get_market(request.trader, pk)
    root_id = question.parent_id or question.pk
    reason = str(body(request).get("reason") or "")[:300]
    with transaction.atomic():
        question = Question.objects.select_for_update().get(pk=root_id)
        try:
            with transaction.atomic():
                MarketComplaint.objects.create(question=question, trader=request.trader, reason=reason)
        except IntegrityError:
            return {"ok": True}
        if not question.hidden_at and question.complaints.filter(status=MarketComplaint.Status.PENDING).count() >= settings.COMPLAINTS_TO_HIDE:
            question.hidden_at = timezone.now()
            question.save(update_fields=["hidden_at"])
            question.submarkets.update(hidden_at=question.hidden_at)
    return {"ok": True}


# --- personal ------------------------------------------------------------------------

@endpoint("GET")
def mine(request):
    trader = request.trader
    now = timezone.now()
    starred = s.starred_ids(trader)
    visible = visible_questions(trader).filter(kind=Question.Kind.LMSR)
    positions = (Position.objects.filter(trader=trader, question__in=visible)
                 .filter(Q(yes_shares__gt=0) | Q(no_shares__gt=0))
                 .exclude(question__status__in=[Question.Status.RESOLVED, Question.Status.ANNULLED])
                 .select_related("question__group").order_by("-question__created_at"))
    held = []
    for pos in positions:
        item = s.card(pos.question, starred=starred, now=now)
        item["position"] = s.position(pos, pos.question)
        held.append(item)
    watched_ids: list[int] = []
    seen_watched: set[int] = set()
    for qid, pid in (MarketSubscription.objects.filter(trader=trader)
                     .order_by("-created_at", "-id")
                     .values_list("question_id", "question__parent_id")):
        rid = pid or qid
        if rid not in seen_watched:
            seen_watched.add(rid)
            watched_ids.append(rid)
    # A position makes the market tracked by itself, without a star (spec E6.1).
    for pos in positions:
        rid = pos.question.parent_id or pos.question_id
        if rid not in seen_watched:
            seen_watched.add(rid)
            watched_ids.append(rid)
    watched_map = {q.pk: q for q in visible.filter(pk__in=watched_ids, parent__isnull=True).select_related("group")}
    watched = [watched_map[rid] for rid in watched_ids if rid in watched_map]
    created = []
    for q in visible.filter(creator=trader, parent__isnull=True).select_related("group").order_by("-created_at"):
        item = s.card(q, starred=starred, now=now, trader=trader)
        pool = q.fee_pool + sum((sub.fee_pool for sub in q.submarkets.all()), Decimal(0))
        item["fee_expected"] = s.money(0 if q.status == Question.Status.ANNULLED else pool * Decimal(settings.CREATOR_FEE_SHARE))
        item["needs_resolution"] = (q.status in (Question.Status.OPEN, Question.Status.CLOSED)
                                    and not q.accepting_entries and s.market_status(q) == "closed")
        item["resolve_link"] = f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start=resolve_{q.pk}"
        created.append(item)
    return {"positions": held, "watched": [s.card(q, starred=starred, now=now, trader=trader) for q in watched],
            "created": created}


@endpoint("GET")
def rating(request):
    from ..honor import board
    from ..rating import leaderboard
    from ..rating import invites_leaderboard
    trader = request.trader
    scope, by, period = request.GET.get("scope", "all"), request.GET.get("by", "profit"), request.GET.get("period", "all")
    if by == "intuition":
        from ..rating import intuition_leaderboard
        return {**intuition_leaderboard(trader, scope=scope, period=period), "honor": board(trader)}
    if by == "invites":
        # «Пригласили» (contest 18–20.12.2026): friends who started forecasting, not money.
        return {**invites_leaderboard(trader, scope=scope, period=period), "honor": board(trader)}
    return {**leaderboard(trader, scope=scope, by=by, period=period),
            # «Топ-3 прошлой недели» (spec E12.3): the same block on the general and the friends board.
            "honor": board(trader)}


@endpoint("GET")
def trader_profile(request, pk: int):
    """Someone else's profile from the rating (spec E12): name, photo, frame and earned badges only.

    No balance, positions or dates: who bet how stays private (CLAUDE.md), the time of a badge could tell it.
    """
    from ..honor import frame
    from ..rating import participants
    # A new web account can send a friend request before it qualifies for the rating.
    trader = Trader.objects.filter(pk=pk).exclude(user__is_active=False).filter(
        Q(user__is_active=True) | Q(pk__in=participants())
    ).first()
    if trader is None:
        return JsonResponse({"error": "Профиль не найден."}, status=404)
    # Only profile opens count, not social refreshes or subscription changes.
    first, second = sorted((request.trader.pk, trader.pk))
    field = "views_by_first" if first == request.trader.pk else "views_by_second"
    Friendship.objects.filter(first_id=first, second_id=second, accepted=True).update(**{field: F(field) + 1})
    from ..friends import hidden_avatars
    photo = None if trader.pk in hidden_avatars(request.trader) else trader.photo_url or None
    return {"id": trader.pk, "display_name": trader.display_name, "photo_url": photo,
            "frame": frame(trader), "badges": s.badges(trader, own=False)}


@endpoint("GET")
def profile(request):
    from ..rating import trader_stats
    from ..statistics import best_predictions, calibration, category_stats, referral_summary
    trader = request.trader
    ledger = trader.ledger.select_related("question")[:50]
    history = list(trader.ledger.filter(created_at__gte=timezone.now() - timedelta(days=90))
                   .order_by("created_at", "id").values_list("created_at", "balance_after"))
    best = [{**b, "gain": s.money(b["gain"])} for b in best_predictions(trader)]
    referral = referral_summary(trader)
    joined = trader.created_at or (trader.user.date_joined if trader.user_id else None)
    return {
        "me": s.me(trader), "stats": trader_stats(trader),
        "streak": s.streak(trader),
        "badges": s.badges(trader),
        "joined_at": s.iso(joined),
        "invited": referral["invited"],
        "referral": {**referral, "earned": s.money(referral["earned"]), "reward": s.money(referral["reward"])},
        "calibration": calibration(trader), "best_prediction": best[0] if best else None,
        "best_predictions": best,
        "categories": [{**c, "profit": s.money(c["profit"])} for c in category_stats(trader)],
        "balance_history": [{"t": s.iso(t), "balance": s.money(b)} for t, b in history],
        "ledger": [{"kind": e.kind, "label": e.get_kind_display(), "amount": s.money(e.amount), "at": s.iso(e.created_at),
                    "market": ({"id": e.question.parent_id or e.question_id, "title": e.question.title}
                               if e.question_id else None)}
                   for e in ledger],
    }


NOTICE_FILTERS = ("all", "mine", "pay", "markets")


@endpoint("GET")
def notifications(request):
    from ..bot_notifications import MARKETS_KINDS, PAY_KINDS
    from ..notifications import visible_notifications
    choice = request.GET.get("filter", "all")
    if choice not in NOTICE_FILTERS:
        raise BadRequest("Неизвестный фильтр.")
    items = visible_notifications(request.trader)
    unread = items.filter(read_at__isnull=True).count()
    if choice == "pay":
        items = items.filter(kind__in=PAY_KINDS)
    elif choice == "markets":
        items = items.filter(kind__in=MARKETS_KINDS)
    elif choice == "mine":
        items = items.exclude(kind__in=PAY_KINDS + MARKETS_KINDS)
    return {"items": [s.notice(n) for n in items.select_related("question")[:50]], "unread": unread}


@endpoint("POST")
def notifications_read(request):
    from ..notifications import visible_notifications
    data = body(request)
    items = visible_notifications(request.trader).filter(read_at__isnull=True)
    if data.get("ids") is not None:
        ids = data["ids"]
        if not isinstance(ids, list) or any(isinstance(i, bool) or not isinstance(i, int) for i in ids):
            raise BadRequest("Неверный список уведомлений.")
        items.filter(pk__in=ids).update(read_at=timezone.now())
    else:
        items.update(read_at=timezone.now())
    return {"unread": visible_notifications(request.trader).filter(read_at__isnull=True).count()}


@endpoint("GET")
def profile_history(request):
    """Balance and realized profit (bonuses excluded) for `?period=d|w|m|all`; see `balance_profit_history`."""
    from ..statistics import balance_profit_history
    points = balance_profit_history(request.trader, request.GET.get("period", "w"))
    return {"points": [{"t": s.iso(p["t"]), "balance": s.money(p["balance"]), "profit": s.money(p["profit"])}
                       for p in points]}


@endpoint("POST")
def events(request):
    from ..events import CLIENT_EVENTS, log_event
    data = body(request)
    name = str(data.get("name") or "")
    props = data.get("props") if isinstance(data.get("props"), dict) else {}
    if name == "oneline_wizard":
        # «О чём спорим?» → the three-step wizard (spec E9.5): «Заполнить самому» or the helper did not answer.
        if props.get("reason") not in ("manual", "unavailable"):
            raise BadRequest("Неизвестная причина.")
        log_event(request.trader, name, {"reason": props["reason"]})
        return {"ok": True}
    if name not in CLIENT_EVENTS:
        raise BadRequest("Неизвестное событие.")
    if name in ("feed_impression", "market_open"):
        market_id = props.get("market")
        if isinstance(market_id, bool) or not isinstance(market_id, int):
            raise BadRequest("Укажите рынок.")
        question = get_market(request.trader, market_id)
        props = {"market": question.pk, "sort": props.get("sort") if props.get("sort") in ("recommended", "hot", "new", "soon", "news", "friends", "archive") else None}
        # Suppress refresh/retry bursts; these events never grant coins or rewards.
        from ..models import Event
        if Event.objects.filter(trader=request.trader, name=name, props=props,
                                created_at__gte=timezone.now()-timedelta(minutes=5)).exists():
            return {"ok": True}
    log_event(request.trader, name, props)
    return {"ok": True}
