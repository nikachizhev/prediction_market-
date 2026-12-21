"""Public market comparisons and retrospective queries."""
from datetime import timedelta

from django.db import connections
from django.db.models import Case, Count, F, OuterRef, Q, Subquery, When
from django.utils import timezone

from .models import Question, Trade
from .public_mcp import public_markets, summary
from .similar import CANDIDATES, THRESHOLD, similarity, stems


def related(query, limit):
    wanted = stems(query)
    if not wanted:
        return {"markets": []}
    try:
        candidates = public_markets().filter(parent=None).order_by("-created_at", "-pk")
        scores = [(similarity(wanted, stems(market.title)), market) for market in candidates[:CANDIDATES]]
        hits = sorted((item for item in scores if item[0] >= THRESHOLD), key=lambda item: item[0], reverse=True)
        return {"markets": [{**summary(market), "resolution_criteria": market.resolution_criteria,
                             "similarity": round(float(score), 3)} for score, market in hits[:limit]]}
    finally:
        connections.close_all()


def surprises(days, min_trades, limit):
    try:
        now = timezone.now()
        eligible = public_markets().filter(status=Question.Status.RESOLVED, deadline__isnull=False,
                                          deadline__lte=F("resolved_at"), resolved_at__lte=now,
                                          resolved_at__gt=now - timedelta(days=days), outcome__in=("yes", "no"))
        roots = public_markets().filter(parent=None, status=Question.Status.RESOLVED)
        eligible = eligible.filter(Q(parent=None) | Q(parent__in=roots))
        trades = Trade.objects.filter(question_id=OuterRef("pk"), created_at__lte=OuterRef("deadline"))
        rows = (eligible.select_related("parent")
                .annotate(price_yes=Subquery(trades.order_by("-created_at", "-pk").values("prob_after")[:1]),
                          trade_count=Count("trades", filter=Q(trades__created_at__lte=F("deadline"))),
                          participants=Count("trades__trader_id", distinct=True,
                                             filter=Q(trades__created_at__lte=F("deadline"))))
                .filter(trade_count__gte=min_trades))
        rows = rows.annotate(winner_price=Case(When(outcome="yes", then=F("price_yes")),
                                              default=1.0 - F("price_yes")))
        return {"as_of": now.isoformat(), "markets": [
            {**summary(item.parent or item), "option_id": item.pk if item.parent_id else None,
             "option_label": (item.option_label or item.title) if item.parent_id else None,
             "outcome": item.outcome, "winning_probability_at_close": round(item.winner_price, 6),
             "trade_count_at_close": item.trade_count, "participant_count_at_close": item.participants,
             "resolved_at": item.resolved_at.isoformat()}
            for item in rows.filter(winner_price__lt=0.5).order_by("winner_price", "-trade_count", "pk")[:limit]
        ]}
    finally:
        connections.close_all()
