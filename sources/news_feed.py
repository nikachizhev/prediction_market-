"""Zen-style personalized news feed ranking and user feedback signals."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

from market.access import visible_questions
from market.models import CATEGORIES, Event, FeedDismissal, MarketSubscription, Question, Trade, Trader
from market.recommendations import behavioral_scores
from market.text_recommendations import title_scores
from .models import NewsArticle, NewsInteraction, NewsSourceMute
from .news import VALID_CATEGORIES, infer_category

NEWS_SORTS = ("recommended", "fresh", "soon", "markets")
CATEGORY_LABELS = dict(CATEGORIES)
CANDIDATE_LIMIT = 200


@dataclass(frozen=True)
class RankedArticle:
    article: NewsArticle
    score: float
    reason: str
    reaction: str
    opened: bool
    likes_count: int
    market: Question | None


def _article_text(article: NewsArticle) -> str:
    tags = " ".join(str(t) for t in (article.ai_tags or []))
    return f"{article.title} {article.ai_summary or article.summary[:240]} {tags}".strip()


def _article_category(article: NewsArticle) -> str:
    if article.category in VALID_CATEGORIES:
        return article.category
    if article.question_id and article.question and article.question.category in VALID_CATEGORIES:
        return article.question.category
    return infer_category(article.title, article.summary, article.feed_url)


def _article_tags_lower(article: NewsArticle) -> set[str]:
    return {str(t).strip().lower() for t in (article.ai_tags or []) if str(t).strip()}


def _diversity_rerank(entries: list[tuple[RankedArticle, str, str]]) -> list[RankedArticle]:
    """Zen-style diversity pass: discourage back-to-back items from the same source or category."""
    pool = list(entries)
    ordered: list[RankedArticle] = []
    recent_hosts: list[str] = []
    recent_cats: list[str] = []
    while pool:
        best_idx = 0
        best_val = -1e9
        for idx, (item, host, cat) in enumerate(pool):
            penalty = 0.0
            if recent_hosts:
                if host and host == recent_hosts[-1]:
                    penalty += 12.0
                elif host and host in recent_hosts[-3:]:
                    penalty += 5.0
            if recent_cats and cat == recent_cats[-1]:
                penalty += 6.0
            val = item.score - penalty
            if val > best_val:
                best_val = val
                best_idx = idx
        chosen, host, cat = pool.pop(best_idx)
        ordered.append(chosen)
        recent_hosts.append(host)
        recent_cats.append(cat)
    return ordered


def hidden_summary(trader: Trader | None) -> dict:
    if trader is None:
        return {"hidden_count": 0, "muted_sources": []}
    hidden_count = NewsInteraction.objects.filter(trader=trader, dismissed=True).count()
    muted_sources = list(
        NewsSourceMute.objects.filter(trader=trader).order_by("source_host").values_list("source_host", flat=True)
    )
    return {"hidden_count": hidden_count, "muted_sources": muted_sources}


def rank_articles(
    trader: Trader | None = None,
    *,
    category: str = "",
    query: str = "",
    sort: str = "recommended",
    only_with_market: bool = True,
    now=None,
) -> list[RankedArticle]:
    """Return personalized Zen-ranked news prediction cards visible to `trader` (or guest)."""
    now = now or timezone.now()
    if sort not in NEWS_SORTS:
        sort = "recommended"
    category = category if category in VALID_CATEGORIES else ""
    query_clean = (query or "").strip().lower()

    qs = (
        NewsArticle.objects.exclude(reason="forbidden")
        .select_related("question", "question__group")
        .annotate(likes_total=Count("interactions", filter=Q(interactions__reaction=NewsInteraction.Reaction.LIKE)))
        .order_by("-published_at", "-pk")
    )
    if only_with_market:
        qs = qs.filter(question__isnull=False)

    interactions_by_article: dict[int, NewsInteraction] = {}
    muted_hosts: set[str] = set()
    dismissed_ids: set[int] = set()

    if trader is not None:
        all_interactions = list(
            NewsInteraction.objects.filter(trader=trader).select_related("article")
        )
        for inter in all_interactions:
            interactions_by_article[inter.article_id] = inter
            if inter.dismissed:
                dismissed_ids.add(inter.article_id)
        muted_hosts = set(
            NewsSourceMute.objects.filter(trader=trader).values_list("source_host", flat=True)
        )
        if dismissed_ids:
            qs = qs.exclude(pk__in=dismissed_ids)

    raw_articles = list(qs[:CANDIDATE_LIMIT])

    # Determine which linked questions are accessible to this user (never expose hidden/pending/private markets).
    linked_q_ids = [a.question_id for a in raw_articles if a.question_id]
    visible_q_map: dict[int, Question] = {}
    if linked_q_ids:
        for q in visible_questions(trader).filter(pk__in=linked_q_ids, parent__isnull=True).select_related("group"):
            visible_q_map[q.pk] = q

    filtered: list[tuple[NewsArticle, str, str, Question | None]] = []
    for article in raw_articles:
        host = article.source_host
        if host and host in muted_hosts:
            continue
        cat = _article_category(article)
        if category and cat != category:
            continue
        market = visible_q_map.get(article.question_id) if article.question_id else None
        if (only_with_market or sort in ("markets", "soon")) and market is None:
            continue
        if sort == "soon" and (market is None or not market.accepting_entries or market.deadline is None):
            continue
        if query_clean:
            haystack = " ".join((
                article.title,
                article.summary,
                article.ai_summary,
                article.display_source,
                " ".join(str(t) for t in (article.ai_tags or [])),
                market.title if market else "",
            )).lower()
            if query_clean not in haystack:
                continue
        filtered.append((article, host, cat, market))

    if not filtered:
        return []

    if sort == "fresh":
        return [
            RankedArticle(
                article=article,
                score=float(article.published_at.timestamp()),
                reason="Свежее в ленте",
                reaction=interactions_by_article[article.pk].reaction if article.pk in interactions_by_article else "",
                opened=bool(interactions_by_article[article.pk].opened_at) if article.pk in interactions_by_article else False,
                likes_count=int(getattr(article, "likes_total", 0) or 0),
                market=market,
            )
            for article, _, _, market in filtered
        ]

    if sort == "soon":
        filtered.sort(key=lambda row: (row[3].deadline, -row[0].published_at.timestamp()))
        return [
            RankedArticle(
                article=article,
                score=float(-market.deadline.timestamp()),
                reason="Скоро закрытие",
                reaction=interactions_by_article[article.pk].reaction if article.pk in interactions_by_article else "",
                opened=bool(interactions_by_article[article.pk].opened_at) if article.pk in interactions_by_article else False,
                likes_count=int(getattr(article, "likes_total", 0) or 0),
                market=market,
            )
            for article, _, _, market in filtered
        ]

    # Build user preference profile for Zen personalization.
    explicit_interests: set[str] = set()
    market_cat_scores: dict[str, int] = {}
    news_cat_scores: dict[str, int] = {}
    host_affinity: dict[str, int] = {}
    liked_tags: set[str] = set()
    disliked_tags: set[str] = set()
    text_affinity: dict[int, int] = {}

    if trader is not None:
        explicit_interests = set(trader.interests or [])
        market_cat_scores = behavioral_scores(trader, now)

        pos_texts: list[str] = []
        neg_texts: list[str] = []

        for inter in interactions_by_article.values():
            art = inter.article
            art_cat = _article_category(art)
            art_host = art.source_host
            art_tags = _article_tags_lower(art)
            if inter.reaction == NewsInteraction.Reaction.LIKE:
                news_cat_scores[art_cat] = min(18, news_cat_scores.get(art_cat, 0) + 6)
                if art_host:
                    host_affinity[art_host] = min(12, host_affinity.get(art_host, 0) + 8)
                liked_tags.update(art_tags)
                pos_texts.append(_article_text(art))
            elif inter.reaction == NewsInteraction.Reaction.DISLIKE or inter.dismissed:
                news_cat_scores[art_cat] = max(-18, news_cat_scores.get(art_cat, 0) - 7)
                if art_host:
                    host_affinity[art_host] = max(-16, host_affinity.get(art_host, 0) - 10)
                disliked_tags.update(art_tags)
                neg_texts.append(_article_text(art))
            elif inter.opened_at is not None:
                news_cat_scores[art_cat] = min(18, news_cat_scores.get(art_cat, 0) + 2)
                liked_tags.update(art_tags)
                pos_texts.append(_article_text(art))

        # Cross-signal from prediction market activity (last 30 days).
        since = now - timedelta(days=30)
        opened_q = {
            pk for pk in Event.objects.filter(trader=trader, name="market_open", created_at__gte=since)
            .values_list("props__market", flat=True)
            if type(pk) is int
        }
        traded_q = set(
            Trade.objects.filter(trader=trader, shares__gt=0, created_at__gte=since).values_list("question_id", flat=True)
        )
        starred_q = set(MarketSubscription.objects.filter(trader=trader).values_list("question_id", flat=True))
        dismissed_q = set(FeedDismissal.objects.filter(trader=trader).values_list("question_id", flat=True))
        pos_q = (opened_q | traded_q | starred_q) - dismissed_q
        if pos_q or dismissed_q:
            vis = visible_questions(trader)
            if pos_q:
                pos_texts.extend(vis.filter(pk__in=pos_q).values_list("title", flat=True))
            if dismissed_q:
                neg_texts.extend(vis.filter(pk__in=dismissed_q).values_list("title", flat=True))

        if pos_texts or neg_texts:
            candidates = [(article.pk, _article_text(article)) for article, _, _, _ in filtered]
            text_affinity = title_scores(candidates, pos_texts, neg_texts)

    scored: list[tuple[RankedArticle, str, str]] = []
    for article, host, cat, market in filtered:
        inter = interactions_by_article.get(article.pk)
        reaction = inter.reaction if inter else ""
        opened = bool(inter and inter.opened_at)
        likes_count = int(getattr(article, "likes_total", 0) or 0)

        age_hours = max(0.0, (now - article.published_at).total_seconds() / 3600.0)
        freshness = 24.0 * math.exp(-age_hours / 36.0)

        interest_pts = 28.0 if cat in explicit_interests else 0.0
        market_behavior_pts = min(18.0, float(market_cat_scores.get(cat, 0)) * 3.0)
        news_cat_pts = float(news_cat_scores.get(cat, 0))
        host_pts = float(host_affinity.get(host, 0))

        tags = _article_tags_lower(article)
        tag_pos = min(15.0, float(len(tags & liked_tags)) * 5.0)
        tag_neg = min(15.0, float(len(tags & disliked_tags)) * 6.0)
        tag_pts = tag_pos - tag_neg

        text_pts = max(-25.0, min(35.0, float(text_affinity.get(article.pk, 0)) * 0.35))
        market_pts = 14.0 if (market and market.accepting_entries) else (5.0 if market else 0.0)
        social_pts = min(8.0, likes_count * 2.0)

        already_penalty = 0.0
        if reaction == NewsInteraction.Reaction.DISLIKE:
            already_penalty -= 24.0
        elif opened:
            already_penalty -= 4.0

        total = (
            freshness
            + interest_pts
            + market_behavior_pts
            + news_cat_pts
            + host_pts
            + tag_pts
            + text_pts
            + market_pts
            + social_pts
            + already_penalty
        )

        # Explainable Zen recommendation badge.
        if text_pts >= 8.0 or tag_pos >= 5.0 or news_cat_pts >= 6.0 or host_pts >= 8.0:
            reason = "Похоже на ваши лайки"
        elif interest_pts > 0:
            reason = "По вашим интересам"
        elif market_behavior_pts >= 6.0:
            reason = "Вы ставили на эту тему"
        elif market and market.accepting_entries:
            reason = "Есть открытый рынок"
        elif age_hours <= 12.0:
            reason = "Свежее по теме"
        else:
            reason = "Выбор ленты"

        scored.append((
            RankedArticle(
                article=article,
                score=round(total, 2),
                reason=reason,
                reaction=reaction,
                opened=opened,
                likes_count=likes_count,
                market=market,
            ),
            host,
            cat,
        ))

    if sort == "markets":
        scored.sort(key=lambda pair: (-pair[0].score, -pair[0].article.published_at.timestamp(), -pair[0].article.pk))
        return [item for item, _, _ in scored]

    scored.sort(key=lambda pair: (-pair[0].score, -pair[0].article.published_at.timestamp(), -pair[0].article.pk))
    return _diversity_rerank(scored)


def set_reaction(trader: Trader, article: NewsArticle, reaction: str) -> NewsInteraction:
    if reaction not in (NewsInteraction.Reaction.NONE, NewsInteraction.Reaction.LIKE, NewsInteraction.Reaction.DISLIKE):
        raise ValueError("invalid_reaction")
    inter, _ = NewsInteraction.objects.update_or_create(
        trader=trader,
        article=article,
        defaults={"reaction": reaction},
    )
    return inter


def mark_opened(trader: Trader, article: NewsArticle, now=None) -> NewsInteraction:
    now = now or timezone.now()
    inter, created = NewsInteraction.objects.get_or_create(
        trader=trader,
        article=article,
        defaults={"opened_at": now},
    )
    if not created and inter.opened_at is None:
        inter.opened_at = now
        inter.save(update_fields=["opened_at", "updated_at"])
    return inter


def dismiss_article(trader: Trader, article: NewsArticle, *, mute_source: bool = False) -> NewsInteraction:
    inter, _ = NewsInteraction.objects.update_or_create(
        trader=trader,
        article=article,
        defaults={"dismissed": True},
    )
    if mute_source and article.source_host:
        NewsSourceMute.objects.get_or_create(trader=trader, source_host=article.source_host)
    return inter


def reset_hidden(trader: Trader) -> dict:
    restored = NewsInteraction.objects.filter(trader=trader, dismissed=True).update(dismissed=False)
    unmuted, _ = NewsSourceMute.objects.filter(trader=trader).delete()
    return {"restored": restored, "unmuted": unmuted}
