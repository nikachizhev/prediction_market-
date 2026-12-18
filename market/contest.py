"""Contest 18–20.12.2026: the feed banner (`Me.contest`) and the line in the greeting of a reconnected chat."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from django.conf import settings
from django.utils import timezone


def ends_at() -> datetime | None:
    raw = (settings.CONTEST_ENDS_AT or "").strip()
    return datetime.fromisoformat(raw) if raw else None


def running(now: datetime | None = None) -> bool:
    end = ends_at()
    return end is not None and (now or timezone.now()) < end


def state(now: datetime | None = None) -> dict | None:
    """The running contest for the Mini App, or None once CONTEST_ENDS_AT passed or it is unset."""
    if not running(now):
        return None
    return {"ends_at": ends_at().isoformat(), "predictions_needed": settings.REFERRAL_PREDICTIONS,
            "reward": f"{Decimal(settings.REFERRAL_REWARD):.2f}"}
