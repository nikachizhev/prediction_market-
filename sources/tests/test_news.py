from datetime import timedelta
from unittest.mock import Mock

import pytest
import requests
from django.utils import timezone

from market import resolution
from market.models import Question
from market.access import visible_questions
from sources import news
from sources.models import NewsArticle


NOW = timezone.now().replace(second=0, microsecond=0)
URL = "https://example.org/release"
FEED = "https://example.org/rss"
RSS = f"""<rss version="2.0"><channel>
<item><title>Example Studio announced a future release</title>
<link>{URL}?utm_source=test</link><description><![CDATA[<p>A release is planned.</p>]]></description>
<pubDate>{NOW.strftime('%a, %d %b %Y %H:%M:%S %z')}</pubDate></item>
</channel></rss>""".encode()


def proposal(now=NOW):
    return {"market": {
        "question": "Выйдет ли игра Example в указанный срок?",
        "rules": "ДА — если выйдет полная версия.\nНЕТ — если не выйдет, включая перенос.\nЧем подтвердить: официальный магазин.",
        "category": "games",
        "closes_at": (now + timedelta(days=1)).astimezone(news.MSK).strftime("%Y-%m-%dT%H:%M"),
        "resolves_at": (now + timedelta(days=2)).astimezone(news.MSK).strftime("%Y-%m-%dT%H:%M"),
    }}


@pytest.fixture
def configured(settings, monkeypatch):
    settings.NEWS_ENABLED = True
    settings.AUTO_MARKET_TOPIC = "general"  # regression coverage for explicitly selected legacy mode
    settings.NEWS_FEEDS = (FEED,)
    settings.LLM_API_KEY = "test-key"
    settings.PREMODERATION_ENABLED = True
    monkeypatch.setattr(news, "fetch_feed", lambda url: RSS)
    model = Mock(return_value=proposal())
    monkeypatch.setattr(news, "ask_model", model)
    return model


def test_rss_atom_and_filtering():
    article, = news.parse_feed(RSS, NOW)
    assert article.url == URL
    assert article.summary == "A release is planned."
    atom = f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
      <title>New game</title><link href="{URL}"/><summary>Release planned</summary>
      <published>{NOW.isoformat()}</published></entry>
      <entry><title>Old story</title><link href="{URL}/old"/><published>2000-01-01T00:00:00Z</published></entry>
      <entry><title>No date</title><link href="{URL}/no-date"/></entry></feed>"""
    assert len(news.parse_feed(atom.encode(), NOW)) == 1
    assert news.parse_feed(RSS, NOW + timedelta(days=10)) == []
    with pytest.raises(ValueError):
        news.parse_feed(b'<!DOCTYPE rss [<!ENTITY x "x">]><rss>&x;</rss>', NOW)


def test_create_and_deduplicate(db, configured):
    assert news.sync_news(NOW) == {"imported": 1, "created": 1, "skipped": 0, "errors": 0}
    article = NewsArticle.objects.get()
    question = Question.objects.get()
    assert article.question == question
    assert question.source_type == Question.Source.NEWS
    assert question.publication_state == "pending"
    assert question.group_id is None and question.creator_id is None
    assert question.category == "games"
    assert question.deadline < question.resolves_at
    assert question.initial_prob == 0.5
    assert URL in question.resolution_criteria
    assert not visible_questions().filter(pk=question.pk).exists()
    assert news.sync_news(NOW)["created"] == 0
    assert configured.call_count == 1


def test_model_skip_and_retry(db, configured):
    configured.side_effect = [requests.Timeout(), {"market": None}]
    assert news.sync_news(NOW)["errors"] == 1
    assert news.sync_news(NOW)["errors"] == 0
    assert configured.call_count == 1
    assert news.sync_news(NOW + timedelta(minutes=31))["skipped"] == 1
    assert NewsArticle.objects.get().status == "skipped"
    assert not Question.objects.exists()


@pytest.mark.parametrize("change", [
    {"category": "wrong"},
    {"closes_at": "2000-01-01T00:00"},
    {"rules": "Неопределённый ответ"},
    {"question": "Неверный вопрос без знака"},
])
def test_invalid_proposal(change):
    data = proposal()
    data["market"].update(change)
    with pytest.raises((ValueError, news.services.MarketError)):
        news.validate(data, NOW)


def test_forbidden_topic_is_skipped(db, configured, monkeypatch):
    monkeypatch.setattr(news, "fetch_feed", lambda url: RSS.replace(b"Example Studio announced a future release", "Выборы президента".encode()))
    assert news.sync_news(NOW)["skipped"] == 1
    configured.assert_not_called()


def test_disabled_and_missing_key(db, configured, settings):
    settings.NEWS_ENABLED = False
    assert news.sync_news(NOW)["imported"] == 0
    settings.NEWS_ENABLED = True
    settings.LLM_API_KEY = ""
    assert news.sync_news(NOW)["imported"] == 1
    configured.assert_not_called()
    assert not Question.objects.exists()


def test_feed_failure_isolation(db, configured, monkeypatch, settings):
    settings.NEWS_FEEDS = ("https://broken.example/feed", FEED)
    def fetch(url):
        if url != FEED:
            raise requests.Timeout()
        return RSS
    monkeypatch.setattr(news, "fetch_feed", fetch)
    assert news.sync_news(NOW)["created"] == 1


def test_close_platform_news_on_deadline(db, configured):
    news.sync_news(NOW)
    question = Question.objects.get()
    Question.objects.filter(pk=question.pk).update(publication_state="approved")
    resolution.tick(now=question.deadline + timedelta(seconds=1))
    question.refresh_from_db()
    assert question.status == "closed"
    assert question.outcome is None


def test_different_article_same_market(db, configured, monkeypatch):
    news.sync_news(NOW)
    monkeypatch.setattr(news, "fetch_feed", lambda url: RSS.replace(URL.encode(), (URL + "/other").encode()))
    assert news.sync_news(NOW)["skipped"] == 1
    assert Question.objects.count() == 1
    assert NewsArticle.objects.filter(reason="duplicate_market").count() == 1


def cs_proposal(now=NOW):
    data = proposal(now)
    data["market"].update(
        question="Победит ли NAVI в матче CS2 на IEM 20 декабря?",
        rules="ДА — если NAVI выиграет серию.\nНЕТ — если проиграет или матч отменят.\nЧем подтвердить: официальный протокол IEM.",
        category="games",
    )
    return data


def cs_rss(title="NAVI to play Vitality in IEM CS2 match"):
    return RSS.replace(b"Example Studio announced a future release", title.encode())


def test_cs2_tournament_news_creates_market(db, configured, settings, monkeypatch):
    settings.AUTO_MARKET_TOPIC = "cs2"
    monkeypatch.setattr(news, "fetch_feed", lambda url: cs_rss())
    configured.return_value = cs_proposal()
    assert news.sync_news(NOW)["created"] == 1
    assert Question.objects.get().category == "games"
    assert "CS2" in Question.objects.get().title


@pytest.mark.parametrize("title", ["Football tournament final tomorrow", "Хоккейный матч в четверг",
                                    "CS2 released a new patch", "Dota 2 tournament final"])
def test_cs2_mode_skips_unrelated_articles_without_llm(db, configured, settings, monkeypatch, title):
    settings.AUTO_MARKET_TOPIC = "cs2"
    monkeypatch.setattr(news, "fetch_feed", lambda url: cs_rss(title))
    assert news.sync_news(NOW)["skipped"] == 1
    configured.assert_not_called()
    assert NewsArticle.objects.get().reason == "off_topic"


def test_reject_sport_hallucination_from_cs2_article(db, configured, settings, monkeypatch):
    settings.AUTO_MARKET_TOPIC = "cs2"
    monkeypatch.setattr(news, "fetch_feed", lambda url: cs_rss())
    data = cs_proposal()
    data["market"]["question"] = "Победит ли Спартак в футбольном матче?"
    data["market"]["category"] = "games"  # even a false category cannot bypass the check
    configured.return_value = data
    assert news.sync_news(NOW)["skipped"] == 1
    assert not Question.objects.exists()


def test_hltv_article_can_omit_game_name(db, configured, settings, monkeypatch):
    settings.AUTO_MARKET_TOPIC = "cs2"
    settings.NEWS_FEEDS = ("https://www.hltv.org/rss/news",)
    configured.return_value = cs_proposal()
    monkeypatch.setattr(news, "fetch_feed", lambda url: cs_rss("NAVI to play Vitality in IEM final").replace(
        URL.encode(), b"https://www.hltv.org/news/123/example"))
    assert news.sync_news(NOW)["created"] == 1


def test_esports_mode_accepts_dota_tournament(db, configured, settings, monkeypatch):
    settings.AUTO_MARKET_TOPIC = "esports"
    monkeypatch.setattr(news, "fetch_feed", lambda url: cs_rss("Dota 2 tournament final announced"))
    data = cs_proposal()
    data["market"]["question"] = "Победит ли Team Spirit в финале турнира Dota 2?"
    configured.return_value = data
    assert news.sync_news(NOW)["created"] == 1
