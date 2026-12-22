"""«Доска почёта» (spec E12.3): the top-3 of last calendar week by profit on the general feed, frozen on Monday.

The worker calls `tick` every minute. Once last week (Monday 00:00 – Sunday 23:59 Moscow, by payout time) has no
`HonorWeek`, its board is computed from `rating.window_profits` and stored with the `HonorWeek` mark in one
transaction; an empty week is stored too, so it is never recomputed, and a later revised outcome never changes it.
The three get a bot message (kind `honor`, after the quiet hours) and a frame for the whole week after it.
No coins are given for a place.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import rating
from .events import HONOR_SNAPSHOT, log_event
from .models import HonorWeek, Trader, WeeklyTop

log = logging.getLogger(__name__)

FRAMES = {1: "gold", 2: "silver", 3: "bronze"}
CENT = Decimal("0.01")


def last_week_start(now: datetime | None = None) -> datetime:
    """Monday 00:00 Moscow of the calendar week before the one containing `now`."""
    return rating.week_start(now) - timedelta(days=7)


def _joined_key(trader: Trader) -> tuple:
    # Old rows without `created_at` registered before the field existed, so they come first.
    return (trader.created_at is not None, trader.created_at or datetime.min, trader.pk)


def standings(start: datetime, end: datetime) -> list[tuple[Trader, Decimal, int]]:
    """Who makes the board for [start, end): profit > 0 and at least `HONOR_MIN_RESOLVED` resolved predictions.

    Ordered by profit, then resolved predictions, then registration; at most `HONOR_TOP` places.
    """
    profits = {pk: p for pk, p in rating.window_profits(start, end).items() if p > 0}
    if not profits:
        return []
    rows = []
    for trader in Trader.objects.filter(pk__in=profits):
        resolved = rating.accuracy(trader, start, until=end)[1]
        if resolved >= max(1, settings.HONOR_MIN_RESOLVED):
            rows.append((trader, profits[trader.pk].quantize(CENT), resolved))
    rows.sort(key=lambda r: (-r[1], -r[2], _joined_key(r[0])))
    return rows[:settings.HONOR_TOP]


def snapshot(start: datetime) -> list[WeeklyTop] | None:
    """Freeze the board of the week starting at `start`; None if that week already has one (any worker)."""
    week = start.date()
    if HonorWeek.objects.filter(week_start=week).exists():
        return None
    rows = standings(start, start + timedelta(days=7))
    try:
        with transaction.atomic():
            # The unique `week_start` is the lock: a second worker fails here and writes nothing.
            HonorWeek.objects.create(week_start=week, places=len(rows))
            places = WeeklyTop.objects.bulk_create([
                WeeklyTop(week_start=week, place=place, trader=trader, profit=profit, resolved=resolved)
                for place, (trader, profit, resolved) in enumerate(rows, start=1)])
            log_event(None, HONOR_SNAPSHOT, {"week_start": week.isoformat(), "places": len(rows)})
    except IntegrityError:
        return None
    return places


def notify(week: date, now: datetime) -> int:
    """Queue the message to each of the week's places not told yet; the outbox holds it past the quiet hours."""
    from .bot_notifications import honor_place
    told = 0
    for top in WeeklyTop.objects.filter(week_start=week, notified_at__isnull=True).select_related("trader"):
        # Claim the row first, so two workers never queue it twice; the queue key is idempotent anyway.
        with transaction.atomic():
            if not WeeklyTop.objects.filter(pk=top.pk, notified_at__isnull=True).update(notified_at=now):
                continue
            honor_place(top, now=now)
        told += 1
    return told


def tick(now: datetime | None = None) -> dict:
    """Called by `resolution.tick` every minute; returns counters for the worker's log."""
    now = now or timezone.now()
    start = last_week_start(now)
    done = {}
    places = snapshot(start)
    if places is not None:
        done["snapshot"] = 1
        done["places"] = len(places)
    told = notify(start.date(), now)
    if told:
        done["notified"] = told
    return done


def current_week(now: datetime | None = None) -> date:
    """`week_start` of the board whose frames show now: last week's."""
    return last_week_start(now).date()


def frames(trader_ids=None, now: datetime | None = None) -> dict[int, str]:
    """{trader id: "gold" | "silver" | "bronze"} for last week's board, in one query."""
    places = WeeklyTop.objects.filter(week_start=current_week(now))
    if trader_ids is not None:
        places = places.filter(trader_id__in=list(trader_ids))
    return {trader_id: FRAMES[place] for trader_id, place in places.values_list("trader_id", "place")
            if place in FRAMES}


def frame(trader: Trader | None, now: datetime | None = None) -> str | None:
    if trader is None:
        return None
    return frames([trader.pk], now).get(trader.pk)


def board(me: Trader | None, now: datetime | None = None) -> dict:
    """The «Топ-3 прошлой недели» block: `places` is empty until the snapshot is made (or nobody qualified)."""
    week = current_week(now)
    from .friends import hidden_avatars
    hidden_photos = hidden_avatars(me)
    places = WeeklyTop.objects.filter(week_start=week).select_related("trader").order_by("place")
    return {"week_start": week.isoformat(), "places": [
        {"place": top.place, "display_name": top.trader.display_name, "photo_url": None if top.trader_id in hidden_photos else top.trader.photo_url or None,
         "profit": f"{top.profit.quantize(CENT):.2f}", "is_me": me is not None and top.trader_id == me.pk}
        for top in places]}
