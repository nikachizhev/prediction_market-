"""Web site views for the Zen-style personalized news feed (/news/)."""
from __future__ import annotations

from django.contrib import messages
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from sources.models import NewsArticle, NewsInteraction
from sources.news import VALID_CATEGORIES
from sources.news_feed import (
    CATEGORY_LABELS,
    NEWS_SORTS,
    dismiss_article,
    hidden_summary,
    mark_opened,
    rank_articles,
    reset_hidden,
    set_reaction,
)
from .identity import get_trader
from .models import CATEGORIES


def _wants_json(request: HttpRequest) -> bool:
    return request.headers.get("X-Requested-With") == "fetch" or "application/json" in (request.headers.get("Accept") or "")


def _next_url(request: HttpRequest) -> str:
    target = request.POST.get("next") or request.META.get("HTTP_REFERER") or ""
    if target.startswith("/") and not target.startswith("//"):
        return target
    return reverse("market:news")


def _countdown_label(deadline, now) -> str:
    if deadline is None:
        return ""
    diff = deadline - now
    seconds = int(diff.total_seconds())
    if seconds <= 0:
        return "Приём прогнозов закрыт"
    days = seconds // 86400
    if days >= 1:
        mod10, mod100 = days % 10, days % 100
        word = "день" if mod10 == 1 and mod100 != 11 else ("дня" if 2 <= mod10 <= 4 and not 12 <= mod100 <= 14 else "дней")
        return f"На прогноз осталось {days} {word}"
    hours = max(1, seconds // 3600)
    mod10, mod100 = hours % 10, hours % 100
    word = "час" if mod10 == 1 and mod100 != 11 else ("часа" if 2 <= mod10 <= 4 and not 12 <= mod100 <= 14 else "часов")
    return f"На прогноз осталось {hours} {word}"


def news_list(request: HttpRequest) -> HttpResponse:
    trader = get_trader(request)
    category = request.GET.get("category", "").strip()
    if category not in VALID_CATEGORIES:
        category = ""
    sort = request.GET.get("sort", "recommended").strip()
    if sort not in NEWS_SORTS:
        sort = "recommended"
    query = request.GET.get("q", "").strip()[:200]

    now = timezone.now()
    ranked = rank_articles(trader, category=category, query=query, sort=sort, now=now)
    cards = []
    for idx, item in enumerate(ranked[:40]):
        art = item.article
        cat = art.category if art.category in VALID_CATEGORIES else (item.market.category if item.market else "tech")
        pct_yes = round(item.market.prob * 100) if item.market else 50
        cards.append({
            "article": art,
            "vibe": art.pk % 6,
            "is_tall": idx % 3 == 0,
            "category": cat,
            "category_label": CATEGORY_LABELS.get(cat, cat),
            "source_initial": (art.display_source or "Н")[0].upper(),
            "reason": item.reason,
            "reaction": item.reaction,
            "likes_count": item.likes_count,
            "market": item.market,
            "market_pct": pct_yes,
            "market_no_pct": 100 - pct_yes,
            "countdown": _countdown_label(item.market.deadline, now) if item.market else "",
        })

    hidden = hidden_summary(trader)
    return render(
        request,
        "market/news_feed.html",
        {
            "cards": cards,
            "categories": CATEGORIES,
            "sorts": (
                ("recommended", "Для тебя"),
                ("fresh", "Свежие"),
                ("soon", "Скоро итог"),
            ),
            "filters": {"category": category, "sort": sort, "q": query},
            "hidden_count": hidden["hidden_count"],
            "muted_sources": hidden["muted_sources"],
            "trader": trader,
            "trader_interests": [CATEGORY_LABELS.get(c, c) for c in (trader.interests or [])] if trader else [],
        },
    )


@require_POST
def news_react(request: HttpRequest, pk: int) -> HttpResponse:
    trader = get_trader(request)
    if trader is None:
        if _wants_json(request):
            return JsonResponse({"error": "Войдите, чтобы оценивать новости."}, status=401)
        messages.info(request, "Войдите в аккаунт, чтобы настраивать ленту реакциями.")
        return redirect(f"{reverse('market:login')}?next={reverse('market:news')}")
    article = get_object_or_404(NewsArticle.objects.exclude(reason="forbidden"), pk=pk)
    raw = (request.POST.get("reaction") or "").strip().lower()
    if raw not in ("", "like", "dislike"):
        return JsonResponse({"error": "Неверная реакция."}, status=400) if _wants_json(request) else redirect(_next_url(request))
    inter = set_reaction(trader, article, raw)
    likes_count = NewsInteraction.objects.filter(article=article, reaction=NewsInteraction.Reaction.LIKE).count()
    if _wants_json(request):
        return JsonResponse({"id": article.pk, "reaction": inter.reaction, "likes_count": likes_count})
    return redirect(_next_url(request))


@require_POST
def news_open(request: HttpRequest, pk: int) -> HttpResponse:
    trader = get_trader(request)
    article = get_object_or_404(NewsArticle.objects.exclude(reason="forbidden"), pk=pk)
    if trader is not None:
        mark_opened(trader, article)
    return JsonResponse({"ok": True})


@require_POST
def news_dismiss(request: HttpRequest, pk: int) -> HttpResponse:
    trader = get_trader(request)
    if trader is None:
        if _wants_json(request):
            return JsonResponse({"error": "Войдите, чтобы скрывать новости."}, status=401)
        return redirect(f"{reverse('market:login')}?next={reverse('market:news')}")
    article = get_object_or_404(NewsArticle.objects.exclude(reason="forbidden"), pk=pk)
    mute = request.POST.get("mute_source") in ("1", "true", "on")
    dismiss_article(trader, article, mute_source=mute)
    if _wants_json(request):
        return JsonResponse({"id": article.pk, "dismissed": True, "muted_source": article.source_host if mute else None, **hidden_summary(trader)})
    messages.info(request, f"Источник «{article.display_source}» скрыт." if mute else "Новость скрыта из ленты.")
    return redirect(_next_url(request))


@require_POST
def news_reset(request: HttpRequest) -> HttpResponse:
    trader = get_trader(request)
    if trader is not None:
        reset_hidden(trader)
        messages.success(request, "Скрытые новости и источники возвращены.")
    return redirect(reverse("market:news"))
