"""Giveaway 18–30.12.2026 (decided 18.12.2026): the «Розыгрыш» screen — my tickets, the rules, the totals.

Only numbers about me and the totals: who else holds tickets stays private until the published list.
"""
from __future__ import annotations

from django.conf import settings
from django.http import JsonResponse

from .. import giveaway
from .serializers import iso, money
from .views import endpoint


def announcement() -> dict | None:
    """`Me.giveaway` for the feed banner: dates and prizes while the giveaway is shown, else None."""
    if not giveaway.visible():
        return None
    start, end = giveaway.window()
    return {"starts_at": iso(start), "ends_at": iso(end), "draw_at": iso(giveaway.draw_at()),
            "prizes": list(settings.GIVEAWAY_PRIZES)}


def rules() -> dict:
    return {
        "min_stake": money(settings.GIVEAWAY_MIN_STAKE), "min_forecasts": settings.GIVEAWAY_MIN_FORECASTS,
        "min_markets": settings.GIVEAWAY_MIN_MARKETS,
        "friend_tickets": settings.GIVEAWAY_FRIEND_TICKETS, "friends_cap": settings.GIVEAWAY_FRIENDS_CAP,
        "market_tickets": settings.GIVEAWAY_MARKET_TICKETS, "markets_cap": settings.GIVEAWAY_MARKETS_CAP,
        "market_participants": settings.GIVEAWAY_MARKET_PARTICIPANTS,
        "day_tickets": settings.GIVEAWAY_DAY_TICKETS, "days_cap": settings.GIVEAWAY_DAYS_CAP,
    }


@endpoint("GET")
def giveaway_state(request):
    if not giveaway.visible():
        return JsonResponse({"error": "Розыгрыша сейчас нет."}, status=404)
    table = giveaway.standings()
    s = giveaway.standing(request.trader, table)
    rows = giveaway.ticket_list(table)
    return {
        **announcement(),
        "collecting": giveaway.collecting(),
        "organizer": settings.GIVEAWAY_ORGANIZER,
        "prizes_note": settings.GIVEAWAY_PRIZES_NOTE,
        "rules": rules(),
        "me": {"plays": s.plays, "eligible": s.eligible, "excluded": s.excluded, "forecasts": s.forecasts,
               "markets": len(s.markets), "days": len(s.days), "friends": s.friends, "big_markets": s.big_markets,
               "tickets": s.tickets, "parts": s.parts()},
        "participants": len(rows),
        "tickets_total": rows[-1][3] if rows else 0,
    }
