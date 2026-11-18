"""Analytics events for funnels and retention (spec E7). Never stores names or Telegram IDs in props."""
from __future__ import annotations

import json

from .models import Event, Trader

# Events the Mini App may report itself; server-side ones (app_open, trade, market_create) are logged by views.
CLIENT_EVENTS = {"share", "onboarding_done", "onboarding_skip", "open_bot", "feed_impression", "market_open"}
MAX_PROPS_BYTES = 2000

# Phase 3f (spec E12, E9.6): which reward brought people back. Server-side only.
FORECAST_BONUS = "forecast_bonus"          # {amount, streak}
BADGE_AWARDED = "badge_awarded"            # {kind, past}
HONOR_SNAPSHOT = "honor_snapshot"          # {week_start, places}
BRAG_SHARE = "brag_share"                  # {market}
BRAG_OPEN = "brag_open"                    # {market, new}
BROADCAST_QUEUED = "broadcast_queued"      # {name}
BROADCAST_SENT = "broadcast_sent"          # {name}
BROADCAST_OPTOUT = "broadcast_optout"      # {}
BROADCAST_OPEN = "broadcast_open"          # {name, market}
FEED_DRAFT_OFFERED = "feed_draft_offered"  # {draft, category}
FEED_DRAFT_CREATED = "feed_draft_created"  # {draft, market}
FEED_DRAFT_SKIPPED = "feed_draft_skipped"  # {draft}


def log_event(trader: Trader | None, name: str, props: dict | None = None) -> Event:
    props = props or {}
    if len(json.dumps(props, ensure_ascii=False, default=str)) > MAX_PROPS_BYTES:
        props = {"truncated": True}
    return Event.objects.create(trader=trader, name=name[:40], props=props)
