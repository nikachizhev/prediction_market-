import json
from datetime import datetime, timedelta, timezone
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest
import requests
from django.core.management import call_command, CommandError

from market import feed_drafts as fd
from market.models import MarketDraft, Question
from sources import news, news_drafts

NOW = datetime(2026, 12, 19, 9, tzinfo=timezone.utc)
ARTICLE = "https://games.example/news/123"
PROOF = "https://store.example/charts"
TITLE = "Стартовало голосование за лучшую игру в Steam"
STORY = news.Story(TITLE, "Игроки выбирают победителя.", ARTICLE, NOW - timedelta(hours=5))


def rss(title=TITLE, link=ARTICLE, pub_date="Sat, 19 Dec 2026 09:00:00 +0300", summary="Коротко"):
    return f"""<rss><channel><item><title>{title}</title><link>{link}</link><pubDate>{pub_date}</pubDate>
        <description><![CDATA[<em>{summary}</em>]]></description></item></channel></rss>""".encode()


def test_rss_atom_and_link_cleanup():
    [story] = news.parse_feed(rss(link=ARTICLE + "?id=42&amp;utm_medium=rss#comments"), NOW)
    assert story == news.Story(TITLE, "Коротко", ARTICLE + "?id=42", NOW - timedelta(hours=3))
    atom = f"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>{TITLE}</title>
        <link rel="self" href="https://games.example/atom"/><link href="{ARTICLE}"/>
        <summary>Игроки выбирают победителя.</summary>
        <published>2026-12-19T04:00:00Z</published></entry></feed>"""
    assert news.parse_feed(atom.encode(), NOW) == [STORY]


@pytest.mark.parametrize("changes", [
    {"pub_date": ""}, {"pub_date": "bad"}, {"pub_date": "2026-12-19T09:00:01Z"},
    {"pub_date": "2026-12-18T09:00:00Z"}, {"pub_date": "2026-12-19T09:00:00"},
    {"link": "javascript:alert(1)"}, {"link": "https://evil@news.example"},
    {"link": "https://127.0.0.1/x"}, {"link": "https://example.org\\@evil.com/"},
    {"title": ""}, {"title": "Скоро выборы президента"}, {"summary": "Реклама казино"},
    {"title": "Сегодня родились известные артисты"}, {"title": "Дайджест дня в кино"},
    {"summary": "Госпитализация игрока"},
])
def test_bad_story_is_excluded(changes):
    assert not news.parse_feed(rss(**changes), NOW)


@pytest.mark.parametrize("body", [b"<!DOCTYPE x><rss/>", b"<rss>\0", b" " * (news.MAX_BYTES + 1)])
def test_unsafe_document_is_rejected(body):
    with pytest.raises(ValueError):
        news.parse_feed(body, NOW)


def test_failed_sources_do_not_block_the_rest(settings):
    settings.NEWS_FEEDS = ["https://rss.example/" + str(i) for i in range(5)]
    def response(data, status=200):
        r = MagicMock(status_code=status)
        r.__enter__.return_value = r
        r.iter_content.return_value = [data]
        return r
    with patch.object(news.requests, "get", side_effect=[requests.Timeout(), response(b"<"),
                      response(b"x" * (news.MAX_BYTES + 1)), response(b"", 301), response(rss())]) as get:
        assert [s.url for s in news.collect(NOW)] == [ARTICLE]
    assert get.call_count == 5
    assert get.call_args.kwargs["allow_redirects"] is False


def test_reposts_merge_and_each_publisher_has_a_limit():
    duplicate = news.Story("Лучшие игры в Steam — стартовало голосование", "", "https://other.example/x", NOW)
    titles = ["Новый трейлер фильма", "Обзор консолей Atari", "Спектакль Мариинки", "Сериал про космос",
              "Футбол в клубе", "Архитектура зданий"]
    stories = [news.Story(t, "", ARTICLE + str(i), NOW) for i, t in enumerate(titles)]
    selected = news.shortlist([STORY, duplicate, duplicate, *stories], now=NOW)
    assert len(selected) == news.PER_SITE + 1
    assert selected[0].url == duplicate.url and selected[0].publishers == 2
    assert STORY not in selected
    assert not news.shortlist([duplicate, STORY], now=NOW, previous=[(ARTICLE, TITLE)])


def test_preview_is_read_only_and_needs_no_key(settings):
    settings.FEED_DRAFTS_ENABLED = False
    output = StringIO()
    with patch.object(news, "collect", return_value=[STORY]), patch.object(fd, "send_request") as ask, \
            patch("django.utils.timezone.now", return_value=NOW):
        call_command("sync_news", "--preview", stdout=output)
        assert TITLE in output.getvalue() and ARTICLE in output.getvalue()
        assert "/100" in output.getvalue() and "Аудитория 8/15" in output.getvalue()
        with pytest.raises(CommandError):
            call_command("sync_news", "--with-history")
        with pytest.raises(CommandError):
            call_command("sync_news")
        ask.assert_not_called()


def proposal(**kwargs):
    return {"question": "Победит ли Half-Life в голосовании Steam?", "article": 1, "category": "games",
            "source": PROOF, "rules": "ДА — первое место на сайте Steam. НЕТ — любой другой исход.",
            "closes_at": "2026-12-20T14:00", "resolves_at": "2026-12-20T18:00", **kwargs}


def reply(*items):
    return {"content": json.dumps({"markets": items}),
            "annotations": [{"type": "url_citation", "url_citation": {"url": PROOF}}]}


@pytest.fixture
def model(settings):
    settings.FEED_DRAFTS_ENABLED = True
    settings.AI_RESOLVE_API_KEY = "test"
    settings.AI_RESOLVE_MODEL = "test"
    with patch("django.utils.timezone.now", return_value=NOW), patch.object(fd, "send_request") as ask:
        yield ask


@pytest.mark.django_db
def test_news_is_grounded_and_only_offered_once(model):
    model.return_value = reply(proposal())
    with patch.object(news, "collect", return_value=[STORY]):
        call_command("sync_news")
        call_command("sync_news")
    model.assert_called_once()
    request = model.call_args.args[0]
    assert request["tools"][0]["type"] == "openrouter:web_search"
    story = json.loads(request["messages"][1]["content"])["stories"][0]
    assert story["title"] == TITLE
    draft = MarketDraft.objects.get()
    assert 0 < draft.news_interest["total"] == story["interest"] <= 100
    assert f"Интересность {story['interest']}/100" in fd.preview(draft)
    assert "Интрига 25/25" in fd.preview(draft)
    assert draft.feed and not draft.trader_id and not Question.objects.exists()
    assert draft.news_url == ARTICLE and draft.news_headline == TITLE and draft.source_url == PROOF
    assert draft.expires_at == STORY.published + news.MAX_AGE
    assert all(text in fd.preview(draft) for text in (TITLE, ARTICLE, PROOF))


@pytest.mark.django_db
@pytest.mark.parametrize(("changes", "reason"), [
    ({"article": True}, "article"), ({"article": 2}, "article"), ({"article": 0}, "article"),
    ({"news_url": ARTICLE}, "schema"), ({"source": "https://invented.example"}, "source"),
    ({"question": "Выиграет ли Спартак следующий матч?"}, "unrelated"),
    ({"question": "Победит ли певица в голосовании за лучший клип?"}, "unrelated"),
    ({"question": "Выиграет ли президент голосование Steam?"}, "forbidden"),
    ({"rules": "Решает лично автор голосования."}, "criteria"),
    ({"resolves_at": "2026-12-31T12:00"}, "stale"), ({"closes_at": "2026-12-19T13:05"}, "too_soon"),
])
def test_generator_rejects_bad_items(model, changes, reason):
    model.return_value = reply(proposal(**changes))
    stats = news_drafts.generate([STORY], 2)
    assert stats["dropped"] == {reason: 1}
    assert not MarketDraft.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("annotations", [1, [{"type": "url_citation", "url_citation": PROOF}]])
def test_missing_or_malformed_citations_cannot_supply_a_source(model, annotations):
    model.return_value = {**reply(proposal()), "annotations": annotations}
    assert news_drafts.generate([STORY], 2)["dropped"] == {"source": 1}
    assert not MarketDraft.objects.exists()


@pytest.mark.django_db
def test_one_batch_with_a_topic_and_source_cap(model):
    other = news.Story("Выйдет новый трейлер фильма про космос", "", "https://movies.example/a", NOW)
    # An open vote beats a newer release. Reply order cannot consume the games slot.
    assert news.shortlist([other, STORY], now=NOW) == [STORY, other]
    model.return_value = reply(proposal(article=2, question="Наберёт ли трейлер про космос 50 тысяч просмотров?",
                                        category="games"),
                               proposal(article=1),
                               proposal(article=2, question="Наберёт ли трейлер про космос 50 тысяч просмотров?",
                                        category="fun"))
    assert news_drafts.generate([other, STORY], 2)["offered"] == 2
    assert set(MarketDraft.objects.values_list("category", flat=True)) == {"games", "fun"}
    assert MarketDraft.objects.get(category="games").news_url == STORY.url
    model.assert_called_once()
