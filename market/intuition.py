"""Public forecast rating reconstructed from immutable purchase history."""
from collections import defaultdict
from decimal import Decimal
from fractions import Fraction

from django.db.models import F, Q

from .models import Question, Trade

MIN_PURCHASE = Decimal("10")
PRIOR_FORECASTS = 20


def scored_forecasts(since=None, until=None, trader_ids=None):
    """One qualifying purchase per trader and market, scored in the period of settlement."""
    trades = Trade.objects.filter(
        shares__gt=0, question__kind=Question.Kind.LMSR, question__group=None,
        question__parent=None, question__submarkets__isnull=True,
        question__status=Question.Status.RESOLVED, question__outcome__in=("yes", "no"),
        question__publication_state=Question.Publication.APPROVED,
        question__hidden_at__isnull=True, question__resolved_at__isnull=False,
        created_at__lte=F("question__resolved_at"),
    ).filter(
        Q(requested_amount__gte=MIN_PURCHASE) |
        Q(requested_amount__isnull=True, cost__gte=MIN_PURCHASE),
        Q(question__deadline__isnull=True) | Q(created_at__lte=F("question__deadline")),
    ).exclude(trader_id=F("question__creator_id"), question__creator_id__isnull=False)
    if since is not None:
        trades = trades.filter(question__resolved_at__gte=since)
    if until is not None:
        trades = trades.filter(question__resolved_at__lt=until)
    if trader_ids is not None:
        trades = trades.filter(trader_id__in=trader_ids)
    rows = trades.order_by("trader_id", "question_id", "created_at", "pk").values_list(
        "trader_id", "question_id", "side", "prob_before", "question__outcome"
    )
    previous = None
    for trader_id, market_id, side, yes_price, outcome in rows.iterator():
        key = trader_id, market_id
        if key == previous:
            continue
        previous = key
        price = Fraction(str(yes_price))
        if side == "no":
            price = 1 - price
        yield trader_id, 100 * (int(side == outcome) - price)


def ratings(since=None, until=None, trader_ids=None):
    counts = defaultdict(int)
    totals = defaultdict(Fraction)
    for trader_id, score in scored_forecasts(since, until, trader_ids):
        counts[trader_id] += 1
        totals[trader_id] += score
    return {
        pk: (1000 + 10 * totals[pk] / (count + PRIOR_FORECASTS), count)
        for pk, count in counts.items()
    }
