"""Public market comparisons and retrospective queries."""
from django.db import connections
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
