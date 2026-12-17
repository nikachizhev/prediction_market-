"""Tests for the Zen-style personalized news feed (ranking, AI enrichment, Mini App API, and /news/ web page)."""
from __future__ import annotations

import hashlib
from datetime import timedelta
from unittest.mock import Mock

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from market import services
from market.models import Question, Trader
from market.tests.test_api import Api, bot_token  # noqa: F401
from sources import news, news_feed
from sources.models import NewsArticle, NewsInteraction, NewsSourceMute

pytestmark = pytest.mark.django_db


def make_article(
    title: str,
    *,
    slug: str,
    category: str = "tech",
    source_name: str = "Habr",
    url: str | None = None,
    summary: str = "Короткое описание новости.",
    ai_summary: str = "",
    ai_tags: list[str] | None = None,
    hours_ago: float = 2.0,
    question: Question | None = None,
    with_market: bool = False,
    closes_days: int = 3,
    reason: str = "",
) -> NewsArticle:
    full_url = url or f"https://{source_name.lower()}.example/{slug}"
    fp = hashlib.sha256(full_url.encode()).hexdigest()
    if with_market and question is None:
        now = timezone.now()
        question = services.create_question(
            title=f"{title}?"[:120],
            resolution_criteria="ДА — если событие случится.\nНЕТ — если нет.",
            deadline=now + timedelta(days=closes_days),
            resolves_at=now + timedelta(days=closes_days + 1),
            category=category or "tech",
            source_type=Question.Source.NEWS,
            source_ref=f"news:{fp}",
        )
    return NewsArticle.objects.create(
        fingerprint=fp,
        url=full_url,
        feed_url=f"https://{source_name.lower()}.example/rss",
        source_name=source_name,
        category=category,
        title=title,
        summary=summary,
        ai_summary=ai_summary,
        ai_tags=ai_tags or [],
        published_at=timezone.now() - timedelta(hours=hours_ago),
        question=question,
        reason=reason,
    )


def test_parse_feed_extracts_image_and_source_name():
    now = timezone.now().replace(second=0, microsecond=0)
    xml = f"""<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
    <channel>
      <title>Tech Daily</title>
      <item>
        <title>Open-source AI model released</title>
        <link>https://techdaily.example/ai-1</link>
        <description>Compact neural network runs locally.</description>
        <pubDate>{now.strftime('%a, %d %b %Y %H:%M:%S %z')}</pubDate>
        <media:content url="https://cdn.techdaily.example/cover.jpg" medium="image" />
      </item>
    </channel></rss>""".encode()
    article, = news.parse_feed(xml, now)
    assert article.source_name == "Tech Daily"
    assert article.image_url == "https://cdn.techdaily.example/cover.jpg"
    assert news.infer_category(article.title, article.summary) == "tech"


def test_enrich_article_populates_ai_summary_and_tags(settings, monkeypatch):
    settings.LLM_API_KEY = "demo-key"
    art = make_article("Team Spirit reaches Major final", slug="spirit-1", category="", source_name="HLTV")
    monkeypatch.setattr(
        news,
        "ask_enrich_model",
        Mock(return_value={
            "summary": "Team Spirit вышла в финал турнира по CS2 без поражений в плей-офф.",
            "category": "games",
            "tags": ["#CS2", "Team Spirit", "Major", "cs2"],
        }),
    )
    assert news.enrich_article(art) is True
    art.refresh_from_db()
    assert "Team Spirit" in art.ai_summary
    assert art.category == "games"
    assert art.ai_tags == ["CS2", "Team Spirit", "Major"]
    assert art.ai_enriched_at is not None


def test_zen_ranking_respects_interests_likes_dislikes_and_diversity():
    trader = Trader.objects.create(name="Ника", pseudonym="Ника", interests=["games"])
    a_sport = make_article("Матч футбольной лиги завершился вничью", slug="sport-1", category="sport", source_name="Sport", hours_ago=1, with_market=True)
    a_games_1 = make_article("NAVI сыграют на турнире CS2 Major", slug="games-1", category="games", source_name="HLTV", ai_tags=["CS2", "NAVI"], hours_ago=2, with_market=True)
    a_games_2 = make_article("Новый патч CS2 изменил экономику", slug="games-2", category="games", source_name="DTF", ai_tags=["CS2", "Патч"], hours_ago=3, with_market=True)
    a_forbidden = make_article("Запрещённая тема", slug="bad-1", category="tech", reason="forbidden", with_market=True)
    a_unlinked = make_article("Новость без прогноза", slug="no-market-1", category="games", with_market=False)

    ranked = news_feed.rank_articles(trader)
    ids = [r.article.pk for r in ranked]
    assert a_forbidden.pk not in ids
    assert a_unlinked.pk not in ids
    # Explicit interest in "games" ranks games above fresher sport.
    assert ids[0] in (a_games_1.pk, a_games_2.pk)
    assert ranked[0].reason == "По вашим интересам"

    # Liking a_sport boosts sport; disliking a_games_1 pushes it down.
    news_feed.set_reaction(trader, a_sport, "like")
    news_feed.set_reaction(trader, a_games_1, "dislike")
    ranked_after = news_feed.rank_articles(trader)
    assert ranked_after[0].article.pk == a_sport.pk
    assert ranked_after[-1].article.pk == a_games_1.pk


def test_miniapp_news_api_flow_reactions_dismiss_mute_and_linked_market(client, bot_token):  # noqa: F811
    api = Api(client, 9101, first_name="Ника")
    api.post("session")
    trader = Trader.objects.get(telegram_chat_id=9101)
    trader.interests = ["tech"]
    trader.save(update_fields=["interests"])

    now = timezone.now()
    open_q = services.create_question(
        title="Выйдет ли новая открытая LLM в этом месяце?",
        resolution_criteria="ДА — если выйдет.\nНЕТ — если нет.",
        deadline=now + timedelta(days=5),
        resolves_at=now + timedelta(days=6),
        category="tech",
        source_type=Question.Source.NEWS,
        source_ref="news:test-open-llm",
    )
    soon_q = services.create_question(
        title="Победит ли Team Spirit завтра?",
        resolution_criteria="ДА — если победит.\nНЕТ — если нет.",
        deadline=now + timedelta(days=1),
        resolves_at=now + timedelta(days=2),
        category="games",
        source_type=Question.Source.NEWS,
        source_ref="news:test-soon-q",
    )
    pending_q = services.create_question(
        title="Скрытый рынок на модерации?",
        resolution_criteria="ДА — да.\nНЕТ — нет.",
        deadline=now + timedelta(days=3),
        resolves_at=now + timedelta(days=4),
        category="games",
        source_type=Question.Source.NEWS,
        source_ref="news:test-pending-q",
    )
    Question.objects.filter(pk=pending_q.pk).update(publication_state="pending")

    a1 = make_article(
        "Открытая нейросеть вышла в релиз",
        slug="llm-1",
        category="tech",
        source_name="Habr",
        ai_summary="Компактная модель работает на обычном ноутбуке.",
        ai_tags=["ИИ", "LLM"],
        question=open_q,
    )
    a2 = make_article(
        "Киберспортивный турнир стартовал",
        slug="cs-1",
        category="games",
        source_name="HLTV",
        question=soon_q,
    )
    a_pending = make_article(
        "Новость с неодобренным рынком",
        slug="cs-pending",
        category="games",
        source_name="HLTV",
        question=pending_q,
    )

    code, data = api.get("news")
    assert code == 200
    # Pending market article is excluded; every returned card has an approved market.
    assert [item["id"] for item in data["items"]] == [a1.pk, a2.pk]
    assert a_pending.pk not in [item["id"] for item in data["items"]]
    assert all(item["market"] is not None for item in data["items"])

    # Sort=soon puts the earliest deadline first.
    code, soon_res = api.get("news", sort="soon")
    assert code == 200 and [item["id"] for item in soon_res["items"]] == [a2.pk, a1.pk]

    # Like & open signals.
    code, liked = api.post(f"news/{a1.pk}/react", {"reaction": "like"})
    assert code == 200 and liked == {"id": a1.pk, "reaction": "like", "likes_count": 1}
    assert api.post(f"news/{a1.pk}/open")[0] == 200
    assert NewsInteraction.objects.get(trader=trader, article=a1).opened_at is not None

    # Dismiss + mute source removes it from feed and increments hidden summary.
    code, dismissed = api.post(f"news/{a2.pk}/dismiss", {"mute_source": True})
    assert code == 200 and dismissed["dismissed"] is True and dismissed["muted_source"] == "hltv.example"
    assert NewsSourceMute.objects.filter(trader=trader, source_host="hltv.example").exists()
    _, after_dismiss = api.get("news")
    assert [item["id"] for item in after_dismiss["items"]] == [a1.pk]
    assert after_dismiss["hidden_count"] == 1 and after_dismiss["muted_sources"] == ["hltv.example"]

    # Reset restores both dismissed articles and muted sources.
    assert api.post("news/reset-hidden")[0] == 200
    _, restored = api.get("news")
    assert len(restored["items"]) == 2 and restored["hidden_count"] == 0 and restored["muted_sources"] == []


def test_web_news_page_and_seed_news_command(client):
    call_command("seed_news")
    assert NewsArticle.objects.count() == 10
    assert NewsArticle.objects.filter(question__isnull=False).count() == 10
    resp = client.get(reverse("market:news"))
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    assert "Умная лента прогнозов" in html
    assert "ИИ-выжимка" in html
    assert "Да ·" in html and "Нет ·" in html

    # Filter by category & sort=soon works cleanly for guests.
    resp_cat = client.get(reverse("market:news"), {"category": "games", "sort": "soon"})
    assert resp_cat.status_code == 200
    assert "Team Spirit" in resp_cat.content.decode("utf-8")
