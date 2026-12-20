"""News predictions only expose public, approved binary markets from the moderation workflow."""
from datetime import timedelta

from django.db.models import Count, F, Q
from django.utils import timezone

from sources.news import public_link, publisher_name
from ..feed_drafts import source_name
from ..models import Position, Question, Trade
from ..recommendations import behavioral_scores, exclude_dismissed
from . import serializers as s
from .views import BadRequest, endpoint, feed_markets

EDITION_LIMIT = 100
MIN_POLL_SIZE = 5


def _settled_results(rows):
    """One vote per holder with a clear side. Never expose a live or very small group's split."""
    ids = [q.pk for q in rows if q.status == Question.Status.RESOLVED]
    votes = (Position.objects.filter(question_id__in=ids).values("question_id")
             .annotate(yes=Count("pk", filter=Q(yes_shares__gt=F("no_shares"))),
                       no=Count("pk", filter=Q(no_shares__gt=F("yes_shares")))))
    return {row["question_id"]: round(100 * row["yes"] / (row["yes"] + row["no"]))
            for row in votes if row["yes"] + row["no"] >= MIN_POLL_SIZE}


def _rank(items, trader, now):
    """Time is the unit of score. Even a popular favourite loses to a fresh story after a day."""
    behavior = behavioral_scores(trader, now)
    recent = dict(Trade.objects.filter(question_id__in=[i["id"] for i in items], shares__gt=0,
                                       created_at__gte=now - timedelta(days=1))
                  .values_list("question_id").annotate(people=Count("trader_id", distinct=True)))
    for item in items:
        category = item["category"]
        interested = category in (trader.interests or [])
        activity = min(6, recent.get(item["id"], 0))
        hours = 8 * interested + behavior.get(category, 0) + activity
        if now < item["deadline"] <= now + timedelta(hours=6):
            hours += 3
        item["priority"] = item["date"] + timedelta(hours=hours)
    items.sort(key=lambda i: (i["priority"], i["id"]), reverse=True)
    # Choose the best different topic and publisher when one is close in freshness.
    ranked = []
    while items:
        pick = 0
        if ranked:
            last = ranked[-1]
            for i, candidate in enumerate(items):
                if items[0]["priority"] - candidate["priority"] > timedelta(hours=8):
                    break
                if candidate["category"] != last["category"] and candidate["publisher"] != last["publisher"]:
                    pick = i
                    break
        ranked.append(items.pop(pick))
    return ranked


@endpoint("GET")
def news(request):
    trader, now = request.trader, timezone.now()
    view = request.GET.get("view", "active")
    if view not in ("active", "mine", "results"):
        raise BadRequest("Неизвестная подборка новостей.")
    qs = (feed_markets(trader).filter(group__isnull=True, chat_draft__feed=True, chat_draft__group__isnull=True,
                                      submarkets__isnull=True, deadline__isnull=False)
          .select_related("chat_draft"))
    positions = Position.objects.filter(trader=trader).filter(Q(yes_shares__gt=0) | Q(no_shares__gt=0))
    active = Q(status=Question.Status.OPEN, deadline__gt=now)
    if view == "mine":
        qs = qs.filter(pk__in=positions.values("question_id")).order_by("-deadline", "-pk")
    elif view == "results":
        qs = qs.exclude(active).order_by("-deadline", "-pk")
    else:
        qs = (exclude_dismissed(qs, trader).filter(active).exclude(creator=trader)
              .exclude(conflicted_traders=trader).exclude(pk__in=positions.values("question_id"))
              .order_by("-created_at", "-pk"))
    rows = list(qs[:EDITION_LIMIT])
    sides = s.my_sides(trader, [q.pk for q in rows])
    results = _settled_results(rows)
    items = []
    for q in rows:
        draft = q.chat_draft
        # Older trend-based drafts have a verification link, but no original RSS headline.
        url = draft.news_url or draft.source_url
        if not public_link(url):
            continue
        items.append({
            "id": q.pk, "title": q.title, "category": q.category,
            "deadline": q.deadline, "status": s.market_status(q), "my_side": sides.get(q.pk),
            "outcome": q.outcome if q.status == Question.Status.RESOLVED else None,
            "yes_percent": results.get(q.pk),
            "headline": draft.news_headline if draft.news_url else "",
            "url": url, "publisher": publisher_name(url) if draft.news_url else source_name(url),
            "date": draft.news_published_at or draft.created_at,
        })
    if view == "active" and items:
        items = _rank(items, trader, now)
    for item in items:
        item.pop("priority", None)
        item["closes_at"] = s.iso(item.pop("deadline"))
        item["published_at"] = s.iso(item.pop("date"))
    return {"items": items}
