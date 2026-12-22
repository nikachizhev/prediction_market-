"""Read-only public outcome and forecast quality tools."""
from datetime import timedelta

from django.db import connections
from django.db.models import F, OuterRef, Subquery
from django.utils import timezone

from .models import Question, Trade
from .public_mcp import public_markets, published_source, summary


def recent_resolutions(days, category, limit):
    try:
        now = timezone.now()
        markets = public_markets().filter(parent=None, status=Question.Status.RESOLVED,
                                          resolved_at__gt=now - timedelta(days=days), resolved_at__lte=now)
        if category:
            markets = markets.filter(category=category)
        return {"markets": [
            {**summary(market), "outcome": market.outcome, "resolved_at": market.resolved_at.isoformat(),
             "source_url": published_source(market),
             "options": list(public_markets().filter(parent=market, status=Question.Status.RESOLVED)
                             .order_by("pk").values("id", "option_label", "outcome"))}
            for market in markets.order_by("-resolved_at", "-pk")[:limit]
        ]}
    finally:
        connections.close_all()


def calibration(days, category):
    try:
        now = timezone.now()
        markets = public_markets().filter(
            parent=None, submarkets__isnull=True, status=Question.Status.RESOLVED,
            outcome__in=("yes", "no"), deadline__lte=F("resolved_at"),
            resolved_at__gt=now-timedelta(days=days), resolved_at__lte=now,
        )
        if category:
            markets = markets.filter(category=category)
        before_close = Trade.objects.filter(question_id=OuterRef("pk"), created_at__lte=OuterRef("deadline"))
        rows = (markets.annotate(price=Subquery(before_close.order_by("-created_at", "-pk").values("prob_after")[:1]))
                .filter(price__isnull=False).values_list("price", "outcome"))
        buckets = [{"lower": i/5, "upper": (i+1)/5, "count": 0, "yes_count": 0} for i in range(5)]
        n, squared_error = 0, 0.0
        for price, outcome in rows.iterator():
            bucket = buckets[min(int(price * 5), 4)]
            yes = outcome == "yes"
            bucket["count"] += 1
            bucket["yes_count"] += int(yes)
            squared_error += (price - yes) ** 2
            n += 1
        for bucket in buckets:
            count = bucket["count"]
            bucket["observed_yes_rate"] = round(bucket["yes_count"]/count, 4) if count else None
        return {"market_count": n, "brier_score": round(squared_error/n, 6) if n else None,
                "snapshot": "last_trade_at_or_before_deadline", "buckets": buckets}
    finally:
        connections.close_all()
