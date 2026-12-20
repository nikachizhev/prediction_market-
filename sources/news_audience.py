"""Read aggregate engagement for the news editor. Never send reader data to the model."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta

from django.db.models import Min

from market.access import visible_questions
from market.models import Event, FeedDismissal, Question, Trade
from .news import subject
from .news_interest import AudienceSample, names


def history(now: datetime) -> list[AudienceSample]:
    """One impression and at most one conversion per reader and approved public question."""
    since = now - timedelta(days=30)
    questions = (visible_questions().filter(
        kind=Question.Kind.LMSR, parent__isnull=True, submarkets__isnull=True, hidden_at__isnull=True,
        chat_draft__feed=True, chat_draft__group__isnull=True, created_at__gte=since, created_at__lte=now,
    ).order_by("-created_at", "-pk").values_list("pk", "title", "chat_draft__news_headline")[:500])
    topics = {pk: (names(title) & subject(title)) | (names(headline) & subject(headline))
              for pk, title, headline in questions}
    if not topics:
        return []
    period = {"created_at__gte": since, "created_at__lte": now}
    views = (Event.objects.filter(name="feed_impression", trader__isnull=False, props__market__in=list(topics), **period)
             .order_by().values_list("props__market", "trader_id").annotate(first=Min("created_at")))
    purchases = (Trade.objects.filter(question_id__in=topics, shares__gt=0, **period)
                 .order_by().values_list("question_id", "trader_id").annotate(first=Min("created_at")))
    hidden = FeedDismissal.objects.filter(question_id__in=topics, **period).values_list(
        "question_id", "trader_id", "created_at")
    bought = {(q, t): stamp for q, t, stamp in purchases}
    dismissed = {(q, t): stamp for q, t, stamp in hidden}
    seen, buyers, hides = Counter(), Counter(), Counter()
    for q, trader, first in views.iterator():
        if type(q) is not int or q not in topics:
            continue
        purchase = bought.get((q, trader))
        if purchase and purchase < first:  # an existing position when the card was first shown
            continue
        seen[q] += 1
        if purchase:
            buyers[q] += 1
        elif (q, trader) in dismissed and dismissed[q, trader] >= first:
            hides[q] += 1
    return [AudienceSample(topics[q], n, buyers[q], hides[q]) for q, n in seen.items() if n >= 5]
