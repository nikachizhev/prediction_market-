"""Giveaway 18–30.12.2026, drawn on 31.12 (decided by the user 18.12.2026; an exception to spec E5).

The prizes (GIVEAWAY_PRIZES) go to random tickets. Tickets come for activity only — invited friends who play,
own markets that gathered players, days with a forecast — never for how forecasts turned out: the prize does not
depend on outcomes, so coins keep no value. Read-only: nothing here touches balances.

A forecast is one purchase of at least GIVEAWAY_MIN_STAKE coins in a public-feed market of another author, made
inside the giveaway window. Someone «plays» with GIVEAWAY_MIN_FORECASTS forecasts in GIVEAWAY_MIN_MARKETS
different markets; only players hold tickets and only players count as friends and market participants, so an
account farm has to play for real. The team (GIVEAWAY_EXCLUDED_TELEGRAM_IDS) plays without tickets; traders in
GIVEAWAY_DISQUALIFIED (found by `giveaway_report`) hold none and count for nobody.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import F
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import Question, Trade, Trader

MSK = ZoneInfo("Europe/Moscow")
SHOWN_AFTER_DRAW = timedelta(days=1)


def _moment(raw: str | None) -> datetime | None:
    raw = (raw or "").strip()
    return datetime.fromisoformat(raw) if raw else None


def window() -> tuple[datetime, datetime] | None:
    """[start, end) of ticket collection; None when the giveaway is off."""
    start, end = _moment(settings.GIVEAWAY_STARTS_AT), _moment(settings.GIVEAWAY_ENDS_AT)
    return (start, end) if start and end else None


def draw_at() -> datetime | None:
    w = window()
    return (_moment(settings.GIVEAWAY_DRAW_AT) or w[1]) if w else None


def collecting(now: datetime | None = None) -> bool:
    w = window()
    now = now or timezone.now()
    return w is not None and w[0] <= now < w[1]


def visible(now: datetime | None = None) -> bool:
    """The banner and the screen: from the start until a day after the draw."""
    w = window()
    now = now or timezone.now()
    return w is not None and w[0] <= now < draw_at() + SHOWN_AFTER_DRAW


@dataclass
class Standing:
    trader_id: int
    forecasts: int = 0
    markets: set[int] = field(default_factory=set)    # roots of other authors' markets with a forecast
    days: set[date] = field(default_factory=set)      # Moscow days with a forecast
    friends: int = 0                                  # invited during the giveaway, playing
    big_markets: int = 0                              # own markets with enough playing participants
    excluded: bool = False                            # the team: plays, never holds tickets
    disqualified: bool = False

    @property
    def plays(self) -> bool:
        return (self.forecasts >= settings.GIVEAWAY_MIN_FORECASTS
                and len(self.markets) >= settings.GIVEAWAY_MIN_MARKETS)

    @property
    def counts_for_others(self) -> bool:
        return self.plays and not self.disqualified

    @property
    def eligible(self) -> bool:
        return self.plays and not self.excluded and not self.disqualified

    def parts(self) -> dict[str, int]:
        """Tickets by kind, caps applied; all zero for someone who doesn't hold tickets."""
        if not self.eligible:
            return {"friends": 0, "markets": 0, "days": 0}
        return {
            "friends": min(self.friends, settings.GIVEAWAY_FRIENDS_CAP) * settings.GIVEAWAY_FRIEND_TICKETS,
            "markets": min(self.big_markets, settings.GIVEAWAY_MARKETS_CAP) * settings.GIVEAWAY_MARKET_TICKETS,
            "days": min(len(self.days), settings.GIVEAWAY_DAYS_CAP) * settings.GIVEAWAY_DAY_TICKETS,
        }

    @property
    def tickets(self) -> int:
        return sum(self.parts().values())


def standings() -> dict[int, Standing]:
    """Everyone with a forecast, a playing friend or a market in the giveaway, by trader id."""
    w = window()
    if w is None:
        return {}
    start, end = w
    table: dict[int, Standing] = {}

    def of(pk: int) -> Standing:
        if pk not in table:
            table[pk] = Standing(pk)
        return table[pk]

    participants: dict[int, set[int]] = defaultdict(set)
    forecasts = (Trade.objects.filter(shares__gt=0, cost__gte=settings.GIVEAWAY_MIN_STAKE,
                                      created_at__gte=start, created_at__lt=end)
                 .exclude(question__group__kind="chat")
                 .annotate(root=Coalesce("question__parent_id", "question_id"),
                           author=Coalesce("question__parent__creator_id", "question__creator_id"))
                 .values_list("trader_id", "root", "author", "created_at"))
    for trader_id, root, author, created in forecasts:
        if author == trader_id:
            continue
        s = of(trader_id)
        s.forecasts += 1
        s.markets.add(root)
        s.days.add(timezone.localtime(created, MSK).date())
        participants[root].add(trader_id)

    team = set(Trader.objects.filter(telegram_chat_id__in=settings.GIVEAWAY_EXCLUDED_TELEGRAM_IDS)
               .values_list("pk", flat=True)) if settings.GIVEAWAY_EXCLUDED_TELEGRAM_IDS else set()
    for pk in team:
        of(pk).excluded = True
    for pk in settings.GIVEAWAY_DISQUALIFIED:
        of(pk).disqualified = True
    counted = {pk for pk, s in table.items() if s.counts_for_others}

    friends = (Trader.objects.filter(referred_by__isnull=False, created_at__gte=start, created_at__lt=end)
               .exclude(referred_by_id=F("pk")).values_list("pk", "referred_by_id"))
    for friend, inviter in friends:
        if friend in counted:
            of(inviter).friends += 1

    own = (Question.objects.filter(parent__isnull=True, creator__isnull=False, created_at__gte=start,
                                   created_at__lt=end, hidden_at__isnull=True)
           .exclude(group__kind="chat").exclude(status=Question.Status.ANNULLED)
           .values_list("pk", "creator_id"))
    for pk, creator in own:
        if len(participants.get(pk, set()) & counted) >= settings.GIVEAWAY_MARKET_PARTICIPANTS:
            of(creator).big_markets += 1
    return table


def standing(trader: Trader, table: dict[int, Standing] | None = None) -> Standing:
    table = standings() if table is None else table
    return table.get(trader.pk) or Standing(trader.pk)


def ticket_list(table: dict[int, Standing] | None = None) -> list[tuple[int, Standing, int, int]]:
    """(number, standing, first ticket, last ticket) of everyone holding tickets, by trader id: the published list.

    The draw picks ticket numbers 1..total (random.org on a screen recording); `holder` maps one back.
    """
    table = standings() if table is None else table
    rows, first = [], 1
    for number, s in enumerate((s for _, s in sorted(table.items()) if s.tickets > 0), start=1):
        rows.append((number, s, first, first + s.tickets - 1))
        first += s.tickets
    return rows


def holder(ticket: int, rows: list[tuple[int, Standing, int, int]]) -> tuple[int, Standing] | None:
    for number, s, first, last in rows:
        if first <= ticket <= last:
            return number, s
    return None
