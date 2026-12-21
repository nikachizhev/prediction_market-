"""Public probability history using the same graph as the Mini App."""
from datetime import timedelta

from django.db import connections
from django.utils import timezone

from .api.serializers import History
from .public_mcp import public_markets, summary


def get_history(market_id, period):
    try:
        markets = public_markets()
        market = markets.filter(parent=None, pk=market_id).first()
        if market is None:
            return {"market": None}
        now = timezone.now()
        spans = {"d": 1, "w": 7, "m": 30}
        start = now - timedelta(days=spans[period]) if period in spans else market.created_at

        def series(question):
            since = max(start, question.created_at)
            return History(question, since=since).points(since, now)

        result = {**summary(market), "period": period, "as_of": now.isoformat()}
        if market.submarkets.exists():
            result["options"] = [
                {"market_id": option.pk, "label": option.option_label or option.title, "points": series(option)}
                for option in markets.filter(parent=market).order_by("pk")
            ]
        else:
            result["points"] = series(market)
        return {"market": result}
    finally:
        connections.close_all()
