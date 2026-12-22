"""Rank market prices by absolute movement over the last 24 hours."""
from datetime import timedelta

from django.db import connections
from django.db.models import Count, F, OuterRef, Q, Subquery
from django.db.models.functions import Abs
from django.utils import timezone

from .models import Question, Trade
from .public_mcp import public_markets, summary


def list_movers(category, min_trades, limit):
    try:
        now = timezone.now()
        since = now - timedelta(days=1)
        active = public_markets().filter(status=Question.Status.OPEN).filter(
            Q(deadline__isnull=True) | Q(deadline__gt=now)
        )
        roots = active.filter(parent=None)
        if category:
            roots = roots.filter(category=category)
        # A multi-option parent has no single price. Each visible option can rank separately.
        markets = active.filter(Q(pk__in=roots.filter(submarkets__isnull=True)) | Q(parent__in=roots))
        window = Trade.objects.filter(question_id=OuterRef("pk"), created_at__gt=since, created_at__lte=now)
        rows = (markets.select_related("parent")
                .annotate(trade_count=Count("trades", filter=Q(trades__created_at__gt=since, trades__created_at__lte=now)))
                .filter(trade_count__gte=min_trades)
                .annotate(start_price=Subquery(window.order_by("created_at", "pk").values("prob_before")[:1]),
                          end_price=Subquery(window.order_by("-created_at", "-pk").values("prob_after")[:1]))
                .annotate(change=(F("end_price") - F("start_price")) * 100)
                .exclude(change=0)
                .order_by(Abs("change").desc(), "-trade_count", "pk")[:limit])
        movers = []
        for market in rows:
            root = market.parent or market
            movers.append({
                **summary(root), "category": root.category,
                "option_id": market.pk if market.parent_id else None,
                "option_label": (market.option_label or market.title) if market.parent_id else None,
                "probability_yes": round(market.end_price, 6),
                "change_24h_percentage_points": round(market.change, 2),
                "trade_count_24h": market.trade_count,
            })
        return {"as_of": now.isoformat(), "window_starts_at": since.isoformat(), "markets": movers}
    finally:
        connections.close_all()
