"""Mini App JSON API for the Zen-style personalized news feed."""
from __future__ import annotations

from django.http import JsonResponse
from django.utils import timezone

from sources.models import NewsArticle, NewsInteraction
from sources.news import VALID_CATEGORIES
from sources.news_feed import (
    NEWS_SORTS,
    RankedArticle,
    dismiss_article,
    hidden_summary,
    mark_opened,
    rank_articles,
    reset_hidden,
    set_reaction,
)
from . import serializers as s
from .views import BadRequest, body, endpoint

NEWS_PAGE = 15


def _get_article(pk: int) -> NewsArticle | None:
    return NewsArticle.objects.exclude(reason="forbidden").filter(pk=pk).first()


def _not_found() -> JsonResponse:
    return JsonResponse({"error": "Новость не найдена."}, status=404)


def _serialize_news(item: RankedArticle, *, trader, starred: set[int], sides: dict[int, str], now) -> dict:
    article = item.article
    market_card = None
    if item.market is not None:
        market_card = s.card(
            item.market,
            starred=starred,
            now=now,
            my_side=sides.get(item.market.pk),
            trader=trader,
        )
    cat = article.category if article.category in VALID_CATEGORIES else (item.market.category if item.market else "tech")
    return {
        "id": article.pk,
        "title": article.title,
        "summary": article.summary[:400],
        "ai_summary": article.ai_summary or "",
        "tags": list(article.ai_tags or [])[:4],
        "category": cat,
        "source_name": article.display_source,
        "source_host": article.source_host,
        "url": article.url,
        "image_url": article.image_url or None,
        "published_at": s.iso(article.published_at),
        "reason": item.reason,
        "reaction": item.reaction or None,
        "opened": item.opened,
        "likes_count": item.likes_count,
        "market": market_card,
    }


@endpoint("GET")
def news_feed(request):
    trader = request.trader
    category = request.GET.get("category", "")
    if category and category not in VALID_CATEGORIES:
        raise BadRequest("Неизвестная категория.")
    sort = request.GET.get("sort", "recommended")
    if sort not in NEWS_SORTS:
        raise BadRequest("Неизвестная сортировка.")
    query = request.GET.get("q", "").strip()[:200]
    try:
        page = max(1, int(request.GET.get("page", 1)))
    except ValueError:
        raise BadRequest("Неверный номер страницы.") from None

    now = timezone.now()
    ranked = rank_articles(trader, category=category, query=query, sort=sort, now=now)
    offset = (page - 1) * NEWS_PAGE
    chunk = ranked[offset:offset + NEWS_PAGE + 1]
    has_more = len(chunk) > NEWS_PAGE
    chunk = chunk[:NEWS_PAGE]

    market_ids = [item.market.pk for item in chunk if item.market is not None]
    starred = s.starred_ids(trader) if market_ids else set()
    sides = s.my_sides(trader, market_ids) if market_ids else {}

    hidden = hidden_summary(trader)
    return {
        "items": [_serialize_news(item, trader=trader, starred=starred, sides=sides, now=now) for item in chunk],
        "next_page": page + 1 if has_more else None,
        "hidden_count": hidden["hidden_count"],
        "muted_sources": hidden["muted_sources"],
    }


@endpoint("POST")
def news_react(request, pk: int):
    article = _get_article(pk)
    if article is None:
        return _not_found()
    data = body(request)
    raw = data.get("reaction")
    reaction = "" if raw is None else str(raw).strip().lower()
    if reaction not in (NewsInteraction.Reaction.NONE, NewsInteraction.Reaction.LIKE, NewsInteraction.Reaction.DISLIKE):
        raise BadRequest("Реакция должна быть like, dislike или пустой.")
    inter = set_reaction(request.trader, article, reaction)
    likes_count = NewsInteraction.objects.filter(article=article, reaction=NewsInteraction.Reaction.LIKE).count()
    return {"id": article.pk, "reaction": inter.reaction or None, "likes_count": likes_count}


@endpoint("POST")
def news_open(request, pk: int):
    article = _get_article(pk)
    if article is None:
        return _not_found()
    mark_opened(request.trader, article)
    return {"id": article.pk, "opened": True}


@endpoint("POST")
def news_dismiss(request, pk: int):
    article = _get_article(pk)
    if article is None:
        return _not_found()
    data = body(request)
    mute_source = bool(data.get("mute_source"))
    dismiss_article(request.trader, article, mute_source=mute_source)
    hidden = hidden_summary(request.trader)
    return {"id": article.pk, "dismissed": True, "muted_source": article.source_host if mute_source else None, **hidden}


@endpoint("POST")
def news_reset_hidden(request):
    stats = reset_hidden(request.trader)
    return {"ok": True, **stats}
