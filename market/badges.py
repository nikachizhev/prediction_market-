"""Badges (spec E12.4): one rules function for the past and for new ones, given once, never for coins.

`rules(trader)` is the only place that decides a badge: the worker gives what it says is earned, the profile
shows its progress as hints. Thresholds are the BADGE_* settings.

A prediction for badges is a market (a multi-option market is one) where the trader still had at least
BADGE_MIN_STAKE coins of cost basis (`Position.spent`) and shares when it was paid out. A YES/NO prediction is
correct when the side with more shares won; a multi-option one when the trader is in plus on the whole market
(payouts minus purchases plus sales). Cancelled markets count neither way. «In a row» goes by the payout time.

`tick` checks only people touched by markets paid out and challenges finished since the previous tick of this
process; the first tick of a process checks everyone, which gives badges for the past after a deploy. A badge
completed by a market or challenge settled before BADGES_NOTIFY_FROM is silent: no inbox entry, no bot message.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .events import BADGE_AWARDED, log_event
from .models import Badge, Challenge, Dispute, Payout, Position, Question, Trade, Trader

log = logging.getLogger(__name__)

KINDS = list(Badge.Kind.values)  # first, prophet, against, judge, leader, duel, optimist
TRADING = (Question.Kind.LMSR, Question.Kind.LS, Question.Kind.CPMM)
EPOCH = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)
# Markets are paid out inside a transaction that commits a moment after `resolved_at`.
MARGIN = timedelta(minutes=10)

# When this process last looked; None — not yet, so the next tick checks everyone.
_checked_at: datetime | None = None


@dataclass
class Progress:
    """Where a trader stands on one badge: `at` and `question_id` — what completed it, when earned."""
    earned: bool = False
    have: int = 0
    need: int = 1
    at: datetime | None = None
    question_id: int | None = None
    # «Дуэлянт»: different opponents beaten, the second condition after the number of wins.
    opponents: int = 0


@dataclass
class Prediction:
    root_id: int
    at: datetime
    correct: bool


def _stake() -> Decimal:
    return Decimal(settings.BADGE_MIN_STAKE)


def notify_from() -> datetime:
    value = settings.BADGES_NOTIFY_FROM
    moment = value if isinstance(value, datetime) else parse_datetime(str(value))
    if moment is None:
        raise ValueError(f"BADGES_NOTIFY_FROM is not an ISO datetime: {value!r}")
    return moment if timezone.is_aware(moment) else timezone.make_aware(moment)


# --- predictions -------------------------------------------------------------------------------

def _resolved_positions(trader: Trader) -> list[Position]:
    """The trader's positions in paid-out markets, YES/NO ones and options of multi-option ones."""
    single = Q(question__parent__isnull=True, question__status=Question.Status.RESOLVED, question__kind__in=TRADING)
    option = Q(question__parent__status=Question.Status.RESOLVED, question__parent__kind__in=TRADING)
    return list(Position.objects.filter(trader=trader).filter(single | option)
                .select_related("question", "question__parent"))


def _when(root: Question) -> datetime:
    return root.resolved_at or EPOCH


def _multi_results(trader: Trader, root_ids: list[int]) -> dict[int, Decimal]:
    """Net result on each multi-option market: payouts minus purchases plus sales (Trade.cost is signed)."""
    if not root_ids:
        return {}
    net: dict[int, Decimal] = {rid: Decimal(0) for rid in root_ids}
    paid = (Payout.objects.filter(trader=trader, kind=Payout.Kind.PAYOUT, question__parent_id__in=root_ids)
            .values("question__parent_id").annotate(total=Sum("amount")))
    for row in paid:
        net[row["question__parent_id"]] += row["total"] or 0
    spent = (Trade.objects.filter(trader=trader, question__parent_id__in=root_ids)
             .values("question__parent_id").annotate(total=Sum("cost")))
    for row in spent:
        net[row["question__parent_id"]] -= row["total"] or 0
    return net


def predictions(trader: Trader, positions: list[Position] | None = None) -> list[Prediction]:
    """Counted predictions in payout order (time, then market id)."""
    positions = _resolved_positions(trader) if positions is None else positions
    families: dict[int, list[Position]] = {}
    roots: dict[int, Question] = {}
    for pos in positions:
        root = pos.question.parent or pos.question
        families.setdefault(root.pk, []).append(pos)
        roots[root.pk] = root
    multi_ids = [rid for rid, items in families.items() if any(p.question.parent_id for p in items)]
    net = _multi_results(trader, multi_ids)
    result = []
    for rid, items in families.items():
        held = any(p.yes_shares > 0 or p.no_shares > 0 for p in items)
        if not held or sum((p.spent for p in items), Decimal(0)) < _stake():
            continue
        if rid in net:
            correct = net[rid] > 0
        else:
            pos = items[0]
            if pos.yes_shares == pos.no_shares:
                continue  # no side: neither right nor wrong
            correct = ("yes" if pos.yes_shares > pos.no_shares else "no") == roots[rid].outcome
        result.append(Prediction(rid, _when(roots[rid]), correct))
    result.sort(key=lambda p: (p.at, p.root_id))
    return result


def _run(items: list[Prediction], correct: bool, need: int) -> Progress:
    """`need` predictions in a row that are all `correct` (or all wrong); progress is the current run."""
    progress, run = Progress(need=need), 0
    for item in items:
        run = run + 1 if item.correct == correct else 0
        if run >= need and not progress.earned:
            progress.earned, progress.at, progress.question_id = True, item.at, item.root_id
    progress.have = need if progress.earned else run
    return progress


def _first(items: list[Prediction]) -> Progress:
    for item in items:
        if item.correct:
            return Progress(earned=True, have=1, at=item.at, question_id=item.root_id)
    return Progress()


def _against(trader: Trader, positions: list[Position], items: list[Prediction]) -> Progress:
    """Won with a side bought below BADGE_AGAINST_PROB for BADGE_AGAINST_MIN_TRADE+ coins, held to the outcome."""
    counted = {p.root_id: p.at for p in items}
    by_question = {p.question_id: p for p in positions}
    limit = float(Decimal(str(settings.BADGE_AGAINST_PROB)))
    best: tuple[datetime, int] | None = None
    trades = Trade.objects.filter(trader=trader, question_id__in=list(by_question),
                                  cost__gte=Decimal(settings.BADGE_AGAINST_MIN_TRADE))
    for trade in trades.only("question_id", "side", "prob_before"):
        pos = by_question[trade.question_id]
        question = pos.question
        root_id = question.parent_id or question.pk
        price = trade.prob_before if trade.side == "yes" else 1 - trade.prob_before
        held = pos.yes_shares if trade.side == "yes" else pos.no_shares
        if root_id not in counted or question.outcome != trade.side or price >= limit or held <= 0:
            continue
        key = (counted[root_id], root_id)
        best = key if best is None or key < best else best
    if best is None:
        return Progress()
    return Progress(earned=True, have=1, at=best[0], question_id=best[1])


# --- own markets -------------------------------------------------------------------------------

def _participants(root_ids: list[int], exclude: int) -> dict[int, int]:
    """People who bought BADGE_MIN_STAKE+ coins in each market (all options together), the creator aside."""
    if not root_ids:
        return {}
    rows = (Trade.objects.filter(cost__gt=0).filter(Q(question_id__in=root_ids) | Q(question__parent_id__in=root_ids))
            .exclude(trader_id=exclude)
            .annotate(root=Coalesce("question__parent_id", "question_id"))
            .values("root", "trader_id").annotate(total=Sum("cost")))
    counts: dict[int, int] = {rid: 0 for rid in root_ids}
    for row in rows:
        if row["total"] >= _stake():
            counts[row["root"]] += 1
    return counts


def _own_markets(trader: Trader) -> tuple[Progress, Progress]:
    """(«Честный судья», «Заводила»)."""
    own = list(Question.objects.filter(creator=trader, parent__isnull=True, kind__in=TRADING)
               .exclude(status=Question.Status.ANNULLED)
               .only("pk", "status", "resolved_at", "resolution_state", "proposed_by_id", "proposed_by_ai",
                     "proposed_at", "creator_at_fault", "creator_id"))
    counts = _participants([q.pk for q in own], trader.pk)
    paid = sorted((q for q in own if q.status == Question.Status.RESOLVED), key=lambda q: (_when(q), q.pk))

    leader = Progress(need=settings.BADGE_LEADER_PARTICIPANTS)
    for q in paid:
        if counts[q.pk] >= leader.need:
            leader.earned, leader.at, leader.question_id = True, _when(q), q.pk
            break
    leader.have = leader.need if leader.earned else max(counts.values(), default=0)

    # The author stated the outcome (not participants, not AI) and no dispute against it was upheld.
    upheld = set(Dispute.objects.filter(question_id__in=[q.pk for q in paid], upheld=True)
                 .values_list("question_id", flat=True))
    judge = Progress(need=settings.BADGE_JUDGE_MARKETS)
    for q in paid:
        by_author = (q.resolution_state == Question.Resolution.FINAL and q.proposed_at is not None
                     and not q.proposed_by_ai and q.proposed_by_id in (None, trader.pk))
        if (not by_author or q.creator_at_fault or q.pk in upheld
                or counts[q.pk] < settings.BADGE_JUDGE_MIN_PARTICIPANTS):
            continue
        judge.have += 1
        if judge.have >= judge.need:
            judge.earned, judge.at, judge.question_id = True, _when(q), q.pk
            break
    return judge, leader


def _duel(trader: Trader) -> Progress:
    """BADGE_DUELIST_WINS challenges won against at least BADGE_DUELIST_OPPONENTS different people."""
    progress = Progress(need=settings.BADGE_DUELIST_WINS)
    rivals: set[int] = set()
    won = (Challenge.objects.filter(status=Challenge.Status.FINISHED, winner=trader)
           .order_by("finished_at", "pk").only("pk", "author_id", "opponent_id", "finished_at"))
    for challenge in won:
        progress.have += 1
        rivals.add(challenge.opponent_id if challenge.author_id == trader.pk else challenge.author_id)
        if progress.have >= progress.need and len(rivals) >= settings.BADGE_DUELIST_OPPONENTS:
            progress.earned, progress.at = True, challenge.finished_at or EPOCH
            break
    progress.opponents = len(rivals)
    return progress


def rules(trader: Trader) -> dict[str, Progress]:
    """The badge rules: for each kind, whether it is earned, by what and when, and the progress so far."""
    positions = _resolved_positions(trader)
    items = predictions(trader, positions)
    judge, leader = _own_markets(trader)
    return {
        Badge.Kind.FIRST: _first(items),
        Badge.Kind.PROPHET: _run(items, True, settings.BADGE_PROPHET_STREAK),
        Badge.Kind.AGAINST: _against(trader, positions, items),
        Badge.Kind.JUDGE: judge,
        Badge.Kind.LEADER: leader,
        Badge.Kind.DUEL: _duel(trader),
        Badge.Kind.OPTIMIST: _run(items, False, settings.BADGE_OPTIMIST_STREAK),
    }


# --- texts (docs/mockups/oracle/ArtBadges) -----------------------------------------------------

def _percent() -> str:
    return f"{(Decimal(str(settings.BADGE_AGAINST_PROB)) * 100).normalize():f}%"


def title(kind: str) -> str:
    return Badge.Kind(kind).label


def described(kind: str) -> str:
    """What the badge is for, as an earned card says it."""
    return {
        Badge.Kind.FIRST: "первый верный прогноз",
        Badge.Kind.PROPHET: f"{settings.BADGE_PROPHET_STREAK} верных прогнозов подряд",
        Badge.Kind.AGAINST: f"угадал при шансе ниже {_percent()}",
        Badge.Kind.JUDGE: f"{settings.BADGE_JUDGE_MARKETS} своих рынков без признанных споров",
        Badge.Kind.LEADER: f"{settings.BADGE_LEADER_PARTICIPANTS} участников в твоём рынке",
        Badge.Kind.DUEL: f"выиграл {settings.BADGE_DUELIST_WINS} вызовов",
        Badge.Kind.OPTIMIST: f"{settings.BADGE_OPTIMIST_STREAK} неверных прогнозов подряд",
    }[kind]


def hint(kind: str, progress: Progress) -> str:
    """A locked card: how far the trader is, «3 из 5 верных подряд»."""
    if progress.earned:
        return described(kind)
    have, need = progress.have, progress.need
    if kind == Badge.Kind.FIRST:
        return f"первый верный прогноз от {settings.BADGE_MIN_STAKE} монет"
    if kind == Badge.Kind.PROPHET:
        return f"{have} из {need} верных подряд"
    if kind == Badge.Kind.AGAINST:
        return f"угадай при шансе ниже {_percent()}, от {settings.BADGE_AGAINST_MIN_TRADE} монет"
    if kind == Badge.Kind.JUDGE:
        return f"{have} из {need} рынков"
    if kind == Badge.Kind.LEADER:
        return f"{have} из {need} участников"
    if kind == Badge.Kind.DUEL:
        if have >= need:
            return f"{progress.opponents} из {settings.BADGE_DUELIST_OPPONENTS} разных соперников"
        return f"{have} из {need} побед в вызовах"
    return f"{have} из {need} мимо подряд"


# --- giving ------------------------------------------------------------------------------------

def award(trader: Trader, kind: str, progress: Progress) -> Badge | None:
    """Give one earned badge; None if it is already there (a second worker got there first)."""
    silent = (progress.at or EPOCH) < notify_from()
    try:
        with transaction.atomic():
            badge = Badge.objects.create(trader=trader, kind=kind, question_id=progress.question_id, silent=silent)
            if not silent:
                from .bot_notifications import badge_awarded
                badge_awarded(badge)
            log_event(trader, BADGE_AWARDED, {"kind": kind, "past": silent})
    except IntegrityError:
        return None
    return badge


def check(trader: Trader) -> list[Badge]:
    held = set(trader.badges.values_list("kind", flat=True))
    if len(held) == len(KINDS):
        return []
    given = []
    for kind, progress in rules(trader).items():
        if progress.earned and kind not in held:
            badge = award(trader, kind, progress)
            if badge is not None:
                given.append(badge)
    return given


def affected(since: datetime | None) -> set[int]:
    """People whose badges may have changed: holders and creators of paid-out markets, winners of challenges."""
    roots = Question.objects.filter(parent__isnull=True, status=Question.Status.RESOLVED, kind__in=TRADING)
    challenges = Challenge.objects.filter(status=Challenge.Status.FINISHED, winner__isnull=False)
    if since is not None:
        roots = roots.filter(resolved_at__gte=since)
        challenges = challenges.filter(finished_at__gte=since)
    ids = set(Position.objects.filter(Q(question__in=roots) | Q(question__parent__in=roots))
              .values_list("trader_id", flat=True))
    ids.update(roots.exclude(creator__isnull=True).values_list("creator_id", flat=True))
    ids.update(challenges.values_list("winner_id", flat=True))
    return ids


def tick(now=None) -> dict:
    """Called by `resolution.tick` every minute; returns counters for the worker's log."""
    global _checked_at
    started = timezone.now()  # the clock `resolved_at` and `finished_at` were written with
    since = None if _checked_at is None else _checked_at - MARGIN
    done = {"checked": 0, "awarded": 0, "silent": 0}
    failed = False
    for trader in Trader.objects.filter(pk__in=affected(since)).order_by("pk"):
        try:
            badges = check(trader)
        except Exception:  # noqa: BLE001 - one person's data must not stop the others
            log.exception("badges: check failed for trader %s", trader.pk)
            failed = True
            continue
        done["checked"] += 1
        done["awarded"] += len(badges)
        done["silent"] += sum(1 for b in badges if b.silent)
    if not failed:  # otherwise the same window is looked at again next minute
        _checked_at = started
    return done


def forget_checks() -> None:
    """The next tick checks everyone again (tests; a process starts this way)."""
    global _checked_at
    _checked_at = None
