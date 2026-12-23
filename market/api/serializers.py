"""Plain-dict serializers for the Mini App API (shapes are documented in docs/api.md)."""
from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timedelta
from decimal import ROUND_FLOOR, Decimal

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.utils import timezone

from .. import assist, notify_levels, services
from ..bot_notifications import group_of, notify_settings, quiet_mode
from ..hold_comparison import compare_hold
from ..honor import frame as honor_frame
from ..models import CATEGORIES, LedgerEntry, MarketSubscription, Position, Question, Trade, Trader
from ..notifications import visible_notifications
from ..settlement import Statement, statement

CENT = Decimal("0.01")


def money(value) -> str:
    return f"{Decimal(value or 0).quantize(CENT, rounding=ROUND_FLOOR):.2f}"


def shares(value) -> str:
    return f"{Decimal(value or 0):.6f}"


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def market_status(question: Question) -> str:
    if question.status == Question.Status.ANNULLED:
        return "annulled"
    if question.status == Question.Status.RESOLVED:
        return "resolved"
    resolution = getattr(question, "resolution_state", None)
    if resolution in ("pending", "disputed"):
        return resolution
    return "open" if question.accepting_entries else "closed"


def referral_link(trader: Trader) -> str:
    return f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}/{settings.TELEGRAM_APP_NAME}?startapp=ref_{trader.referral_code}"


def limits() -> dict:
    return {
        "max_trade": money(settings.MAX_TRADE), "market_cap": money(settings.MARKET_CAP),
        "fee_rate": float(Decimal(settings.TRADE_FEE)), "creation_cost": money(settings.MARKET_CREATION_COST),
        "dispute_cost": money(settings.DISPUTE_COST), "b": settings.LMSR_DEFAULT_B,
        "trade_limit_share": float(Decimal(settings.TRADE_LIMIT_SHARE)),
    }


def me(trader: Trader) -> dict:
    open_positions = Position.objects.filter(
        trader=trader, spent__gt=0, question__status__in=[Question.Status.OPEN, Question.Status.CLOSED])
    return {
        "id": trader.pk, "name": trader.name, "pseudonym": trader.pseudonym,
        "show_real_name": trader.show_real_name, "display_name": trader.display_name,
        "photo_url": trader.photo_url or None, "balance": money(trader.balance),
        "onboarded": trader.onboarded_at is not None,
        "interests": list(trader.interests or []),
        "referral_link": referral_link(trader),
        "referred_by": trader.referred_by.display_name if trader.referred_by_id else None,
        "invested": {str(p.question_id): money(p.spent) for p in open_positions},
        "limits": limits(),
        "notify": notify_settings(trader),
        "notify_quiet": quiet_mode(trader),
        "unread_notifications": visible_notifications(trader).filter(read_at__isnull=True).count(),
        "assist": assist.state(trader),
        "streak": streak(trader),
        "frame": honor_frame(trader),
        "badges": list(trader.badges.order_by("awarded_at", "id").values_list("kind", flat=True)),
        "contest": contest(),
        "giveaway": giveaway_announcement(),
    }


def giveaway_announcement() -> dict | None:
    from .giveaway_views import announcement
    return announcement()


def contest(now=None) -> dict | None:
    """The running contest for the feed banner (see `market.contest`)."""
    from .. import contest as contest_state
    return contest_state.state(now)


def streak(trader: Trader) -> dict:
    """Run of days with a forecast (spec E12.1, T56): days so far and the bonus for the next forecast."""
    state = services.forecast_streak_state(trader)
    return {"days": state["days"], "tomorrow": money(state["tomorrow"])}


def badges(trader: Trader, *, own: bool = True) -> list[dict]:
    """BadgeView list (spec E12.4). Own profile: all seven, earned first in the order received, then the rest
    with progress hints. Someone else's: only earned ones, in the fixed order, without the time — by the time
    of «Против толпы» one could tell how they bet. The market behind a badge is never shown."""
    from .. import badges as rules
    earned = list(trader.badges.order_by("awarded_at", "id"))
    if not own:
        got = {b.kind for b in earned}
        return [{"kind": kind, "title": rules.title(kind), "hint": rules.described(kind), "earned": True,
                 "awarded_at": None} for kind in rules.KINDS if kind in got]
    views = [{"kind": b.kind, "title": rules.title(b.kind), "hint": rules.described(b.kind), "earned": True,
              "awarded_at": iso(b.awarded_at)} for b in earned]
    got = {b.kind for b in earned}
    if len(got) < len(rules.KINDS):
        progress = rules.rules(trader)
        views += [{"kind": kind, "title": rules.title(kind), "hint": rules.hint(kind, progress[kind]),
                   "earned": False, "awarded_at": None} for kind in rules.KINDS if kind not in got]
    return views


def notice(item) -> dict:
    """One row of the «Уведомления» screen."""
    action = "resolve" if item.kind == "resolve" else ("market" if item.question_id else None)
    if item.kind == "resolve" and item.question_id and item.key == f"proposer-result:{item.question_id}":
        action = "receipt"
    return {
        "id": item.pk, "kind": item.kind, "group": group_of(item.kind),
        "title": item.title, "text": item.text, "at": iso(item.created_at), "read": item.read_at is not None,
        "market": ({"id": item.question.parent_id or item.question_id, "title": item.question.title}
                   if item.question_id else None),
        "action": action,
    }


class History:
    """Probability over time from trades; one query per market."""

    def __init__(self, question: Question, since: datetime | None = None):
        trades = Trade.objects.filter(question=question).order_by("created_at", "id")
        start_prob = question.initial_prob
        if since is not None:
            before = trades.filter(created_at__lt=since).values_list("prob_after", flat=True).last()
            if before is not None:
                start_prob = before
            trades = trades.filter(created_at__gte=since)
        rows = list(trades.values_list("created_at", "prob_after"))
        self.start_prob = start_prob
        self.times = [t for t, _ in rows]
        self.probs = [p for _, p in rows]
        self.current = question.prob

    def at(self, moment: datetime) -> float:
        i = bisect_right(self.times, moment)
        return self.probs[i - 1] if i else self.start_prob

    def points(self, since: datetime, until: datetime, limit: int = 200) -> list[dict]:
        pts = [(since, self.at(since))] + [(t, p) for t, p in zip(self.times, self.probs) if since <= t <= until]
        pts.append((until, self.current))
        if len(pts) > limit:
            step = len(pts) / limit
            pts = [pts[int(i * step)] for i in range(limit - 1)] + [pts[-1]]
        return [{"t": iso(t), "p": round(p, 4)} for t, p in pts]


def my_sides(trader: Trader, question_ids: list[int]) -> dict[int, str]:
    """The side a trader leans to in each market (by shares held), for the feed's «Твой прогноз»."""
    sides = {}
    for pos in Position.objects.filter(trader=trader, question_id__in=question_ids):
        if pos.yes_shares > pos.no_shares:
            sides[pos.question_id] = "yes"
        elif pos.no_shares > pos.yes_shares:
            sides[pos.question_id] = "no"
    return sides


def trade_block(question: Question, trader: Trader) -> str | None:
    """Why this trader cannot buy here, in Russian; None when trading is allowed."""
    from .. import services
    if question.status == Question.Status.RESOLVED or question.status == Question.Status.ANNULLED:
        return "Рынок завершён."
    if question.hidden_at:
        return "Рынок скрыт до решения модератора."
    if not question.accepting_entries:
        return "Приём прогнозов закрыт."
    if question.creator_id == trader.pk:
        return "Создатель рынка не может делать прогнозы на свой рынок."
    if question.conflicted_traders.filter(pk=trader.pk).exists():
        return "Конфликт интересов: вы не можете ставить на этот рынок."
    if services.max_buy_amount(trader, question) <= 0:
        room = Decimal(settings.MARKET_CAP) - services.invested(trader, question)
        if room <= 0:
            return services.cap_message(question)
        return "На балансе не хватает монет."
    if services.is_option_root(question):
        return services.OPTION_ROOT_BLOCK
    return None


def _submarket_card(sub: Question, *, now: datetime, my_side: str | None = None) -> dict:
    history = History(sub, since=now - timedelta(days=7))
    spark = [history.at(now - timedelta(days=6 - i)) for i in range(6)] + [sub.prob]
    stats = Trade.objects.filter(question=sub).aggregate(
        volume=Sum("cost", filter=Q(cost__gt=0)), traders=Count("trader", distinct=True))
    return {
        "id": sub.pk, "label": sub.option_label or sub.title, "title": sub.title,
        "category": sub.category, "prob": round(sub.prob, 4),
        "change_24h": round((sub.prob - history.at(now - timedelta(days=1))) * 100, 1),
        "spark": [round(p, 4) for p in spark],
        "participants": stats["traders"] or 0, "volume": money(stats["volume"]),
        "closes_at": iso(sub.deadline), "resolves_at": iso(sub.resolves_at),
        "status": market_status(sub), "outcome": sub.outcome, "starred": False, "my_side": my_side,
    }


def card(question: Question, *, starred: set[int] | None = None, now: datetime | None = None,
         my_side: str | None = None, trader: Trader | None = None) -> dict:
    now = now or timezone.now()
    history = History(question, since=now - timedelta(days=7))
    spark = [history.at(now - timedelta(days=6 - i)) for i in range(6)] + [question.prob]
    submarkets = list(question.submarkets.all().order_by("id"))
    q_ids = [question.pk, *[s.pk for s in submarkets]]
    stats = Trade.objects.filter(question_id__in=q_ids).aggregate(
        volume=Sum("cost", filter=Q(cost__gt=0)), traders=Count("trader", distinct=True))
    result = {
        "id": question.pk, "title": question.title, "category": question.category,
        "prob": round(question.prob, 4),
        "change_24h": round((question.prob - history.at(now - timedelta(days=1))) * 100, 1),
        "spark": [round(p, 4) for p in spark],
        "participants": stats["traders"] or 0, "volume": money(stats["volume"]),
        "closes_at": iso(question.deadline), "resolves_at": iso(question.resolves_at),
        "status": market_status(question),
        "outcome": question.outcome,
        "starred": (question.parent_id or question.pk) in (starred or set()),
        "my_side": my_side,
        "chat": chat_ref(question), "created_at": iso(question.created_at),
        # Market depth: a chat market has its own (spec E5), the sell estimate needs it.
        "b": question.b,
    }
    if question.parent_id:
        result["parent_id"] = question.parent_id
    if submarkets:
        sub_sides = my_sides(trader, [s.pk for s in submarkets]) if trader else {}
        result["submarkets"] = [_submarket_card(s, now=now, my_side=sub_sides.get(s.pk)) for s in submarkets]
    return result


def chat_ref(question: Question) -> dict | None:
    """The closed chat a market belongs to; old site groups are not chats. Lists select_related("group")."""
    if not question.group_id or question.group.kind != "chat":
        return None
    return {"code": question.group.code, "title": question.group.name}


def chat_space(group, trader: Trader) -> dict:
    """`ChatSpace` in docs/api.md «Фаза 3b»: the chat's header for one of its members."""
    from .. import chats
    from ..rating import chat_rank
    markets = Question.objects.filter(group=group, kind=Question.Kind.LMSR, parent__isnull=True, hidden_at__isnull=True,
                                      publication_state="approved",
                                      status__in=[Question.Status.OPEN, Question.Status.CLOSED]).count()
    volume = Trade.objects.filter(question__group=group, cost__gt=0).aggregate(v=Sum("cost"))["v"]
    cost = chats.creation_cost(group)
    return {
        "code": group.code, "title": group.name, "members": group.member_count, "frozen": not group.bot_active,
        "markets": markets, "volume": money(volume), "my_rank": chat_rank(trader, group),
        "creation_cost": money(cost), "b": int(chats.depth(cost)),
        "assist": bool(group.assist_enabled and assist.enabled()), "link": chats.link(group),
    }


def starred_ids(trader: Trader) -> set[int]:
    ids: set[int] = set()
    for qid, pid in MarketSubscription.objects.filter(trader=trader).values_list("question_id", "question__parent_id"):
        ids.add(pid or qid)
    return ids


def position(pos: Position | None, question: Question) -> dict | None:
    if pos is None or (pos.yes_shares <= 0 and pos.no_shares <= 0 and pos.spent <= 0):
        return None
    p = question.prob
    value = Decimal(repr(float(pos.yes_shares) * p + float(pos.no_shares) * (1 - p)))
    return {
        "yes_shares": shares(pos.yes_shares), "no_shares": shares(pos.no_shares), "spent": money(pos.spent),
        "value": money(value), "payout_if_yes": money(pos.yes_shares), "payout_if_no": money(pos.no_shares),
    }


def author(trader: Trader | None, viewer=None) -> dict:
    from ..friends import hidden_avatars
    if trader is None:
        return {"display_name": "Команда", "photo_url": None, "resolved": 0, "disputes_lost": 0,
                "resolved_by_participants": 0, "resolved_by_ai": 0, "frame": None}
    markets = trader.created_questions.filter(parent__isnull=True)
    finished = markets.filter(status=Question.Status.RESOLVED)
    resolved = finished.filter(proposed_by_ai=False)
    # Finished with a participant's outcome that stood (no dispute against it was upheld).
    by_participants = (resolved.filter(proposed_by__isnull=False).exclude(proposed_by=trader)
                       .exclude(disputes__upheld=True).distinct().count())
    return {"display_name": trader.display_name, "photo_url": None if trader.pk in hidden_avatars(viewer) else trader.photo_url or None,
            "resolved": resolved.count(),
            "disputes_lost": markets.filter(creator_at_fault=True).count(),
            "resolved_by_participants": by_participants,
            "resolved_by_ai": finished.filter(proposed_by_ai=True).exclude(disputes__upheld=True).distinct().count(),
            "frame": honor_frame(trader)}


def resolution(question: Question, trader: Trader) -> dict | None:
    from ..resolution import public_state
    return public_state(question, trader)


def _submarket_detail(sub: Question, trader: Trader, *, now: datetime, pos: Position | None) -> dict:
    from .. import services
    my_side = my_sides(trader, [sub.pk]).get(sub.pk)
    data = _submarket_card(sub, now=now, my_side=my_side)
    block = trade_block(sub, trader)
    trades = Trade.objects.filter(question=sub).order_by("-created_at", "-id")[:20]
    data.update({
        "can_trade": block is None, "trade_block": block,
        "max_amount": money(services.max_buy_amount(trader, sub)),
        "my_position": position(pos, sub),
        "b": sub.b,
        "trades": [{"side": t.side, "amount": money(abs(t.cost)), "prob_before": round(t.prob_before, 4),
                    "prob_after": round(t.prob_after, 4),
                    "at": iso(t.created_at), "sell": t.shares < 0} for t in trades],
        "resolution": resolution(sub, trader),
        "top_moves": top_moves(sub),
    })
    return data


RECEIPT_LINES = (
    (LedgerEntry.Kind.BUY, "Покупки с комиссиями"),
    (LedgerEntry.Kind.SELL, "Выручка от продаж"),
    (LedgerEntry.Kind.PAYOUT, "Выплата по исходу"),
    (LedgerEntry.Kind.REFUND, "Возврат по рынку"),
    (LedgerEntry.Kind.CREATION, "Создание рынка"),
    (LedgerEntry.Kind.SUBSIDY_RETURN, "Возврат за создание"),
    (LedgerEntry.Kind.CREATOR_FEE, "Комиссия создателю"),
    (LedgerEntry.Kind.DISPUTE, "Залог за спор"),
    (LedgerEntry.Kind.DISPUTE_REFUND, "Возврат залога за спор"),
    (LedgerEntry.Kind.PROPOSAL_BOND, "Залог за предложение итога"),
    (LedgerEntry.Kind.PROPOSAL_BOND_REFUND, "Возврат залога за предложение итога"),
    (LedgerEntry.Kind.PROPOSER_FEE, "Вознаграждение за итог"),
)


def _market_statement(question: Question, trader: Trader, ids: list[int]) -> Statement:
    if question.status not in (Question.Status.RESOLVED, Question.Status.ANNULLED):
        return Statement({}, {})
    return statement(trader, ids, [kind for kind, _ in RECEIPT_LINES])


def settlement_receipt(question: Question, report: Statement) -> dict | None:
    amounts = report.amounts.copy()
    if not amounts:
        return None
    if LedgerEntry.Kind.BUY in amounts:
        settlement_kind = (LedgerEntry.Kind.PAYOUT if question.status == Question.Status.RESOLVED
                           else LedgerEntry.Kind.REFUND)
        amounts.setdefault(settlement_kind, Decimal(0))
    return {
        "lines": [{"kind": kind, "label": label, "amount": money(amounts[kind])}
                  for kind, label in RECEIPT_LINES if kind in amounts],
        "total": money(sum(amounts.values())),
    }


def detail(question: Question, trader: Trader) -> dict:
    from .. import services
    from ..share import can_brag
    now = timezone.now()
    data = card(question, starred=starred_ids(trader), now=now,
                my_side=my_sides(trader, [question.pk]).get(question.pk), trader=trader)
    block = trade_block(question, trader)
    is_creator = question.creator_id == trader.pk
    trades = Trade.objects.filter(question=question).order_by("-created_at", "-id")[:20]
    submarkets = list(question.submarkets.all().order_by("id"))
    ids = [question.pk, *(sub.pk for sub in submarkets if sub.group_id == question.group_id)]
    report = _market_statement(question, trader, ids)
    positions = {p.question_id: p for p in Position.objects.filter(trader=trader, question_id__in=ids)}
    receipt = settlement_receipt(question, report)
    if receipt and (comparison := compare_hold(question, submarkets, trader, report, positions)):
        receipt["hold_comparison"] = {
            "actual": money(comparison.actual), "if_held": money(comparison.if_held),
            "difference": money(comparison.if_held - comparison.actual), "sales_count": comparison.sales_count,
        }
    data.update({
        "criteria": question.resolution_criteria, "resolves_at": iso(question.resolves_at),
        "author": author(question.creator, trader),
        "is_creator": is_creator,
        "can_trade": block is None, "trade_block": block,
        "max_amount": money(services.max_buy_amount(trader, question)),
        "my_position": position(positions.get(question.pk), question),
        # Anonymous: no trader, only side, size and the price it moved to.
        "b": question.b,
        "trades": [{"side": t.side, "amount": money(abs(t.cost)), "prob_before": round(t.prob_before, 4),
                    "prob_after": round(t.prob_after, 4),
                    "at": iso(t.created_at), "sell": t.shares < 0} for t in trades],
        "resolution": resolution(question, trader),
        "top_moves": top_moves(question),
        "notify_level": notify_levels.level(trader, question),
        # Only about me: whether my own win can be shared (spec E12.5); nobody else's side shows here.
        "can_brag": can_brag(trader, question, result=report.trading_result),
        "settlement_receipt": receipt,
    })
    if is_creator and question.ai_check:
        data["ai_check"], data["ai_source"] = True, question.ai_source
    if submarkets:
        data["submarkets"] = [_submarket_detail(s, trader, now=now, pos=positions.get(s.pk)) for s in submarkets]
    return data


def top_moves(question: Question, limit: int = 3) -> list[dict]:
    """The sharpest price moves made by a single trade, anonymous; newest first among equal moves."""
    from django.db.models import F
    from django.db.models.functions import Abs
    moves = (Trade.objects.filter(question=question).annotate(move=Abs(F("prob_after") - F("prob_before")))
             .filter(move__gt=0).order_by("-move", "-created_at", "-id")[:limit])
    return [{"at": iso(t.created_at), "from": round(t.prob_before, 4), "to": round(t.prob_after, 4)} for t in moves]


def categories() -> list[dict]:
    return [{"slug": slug, "label": label} for slug, label in CATEGORIES]
