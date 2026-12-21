import json
from datetime import datetime, timedelta, timezone
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest
import requests
from django.core.management import call_command, CommandError
from django.db import IntegrityError

from market import feed_drafts as fd
from market.models import Event, MarketDraft, Question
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


@pytest.mark.parametrize("body", [b"<!DOCTYPE x><rss/>", b"<rss>\0", b" " * (news.MAX_BYTES + 1)],
                         ids=['doctype', 'nul-byte', 'oversize'])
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
    # Two proposals for the same story. Prefer more categories when scores tie.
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


def edition(model, *rows):
    """Newer articles score higher. The model returns the weakest first."""
    stories, items = [], []
    for i, (name, site, category) in enumerate(rows):
        stories.append(news.Story(f"{name} в финале", "", f"https://{site}.example/{i}", NOW - timedelta(hours=2 * i)))
        items.append(proposal(article=i + 1, question=f"Победит ли {name}?", category=category))
    assert news.shortlist(stories, now=NOW) == stories
    model.return_value = reply(*reversed(items))
    return stories


@pytest.mark.django_db
def test_default_edition_uses_one_request_and_finds_five_compatible_drafts(model):
    # Taking Atlas consumes alpha and prevents either Portal or Tetris from getting a games slot.
    stories = edition(model, ("Atlas", "alpha", "games"), ("Portal", "beta", "games"), ("Tetris", "gamma", "games"),
                      ("Zenit", "alpha", "sport"), ("Aurora", "delta", "fun"), ("Orion", "epsilon", "tech"),
                      ("Vector", "delta", "sport"), ("Mario", "beta", "games"), ("Mars", "delta", "fun"),
                      ("Helios", "epsilon", "tech"))
    with patch.object(news, "collect", return_value=stories):
        call_command("sync_news")
    model.assert_called_once()
    prompt = model.call_args.args[0]["messages"][0]["content"]
    assert "8–10" in prompt and "4–5" in prompt
    assert list(MarketDraft.objects.order_by("pk").values_list("news_url", flat=True)) == [s.url for s in stories[1:6]]
    stats = Event.objects.get(name="news_drafts_request").props
    assert stats == {"eligible": 10, "shortlist": 10, "proposed": 10, "offered": 5, "dropped": {"repeat": 5},
                     "rss": 10, "trends": 0, "youtube": 0, "selected": {"rss": 10}}
    assert not Question.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(("args", "expected"), [([], 2), (["--count", "1"], 1)])
def test_same_category_keeps_two_strongest_and_honours_smaller_runs(model, args, expected):
    stories = edition(model, ("Atlas", "alpha", "games"), ("Portal", "beta", "games"), ("Tetris", "gamma", "games"))
    with patch.object(news, "collect", return_value=stories):
        call_command("sync_news", *args)
    model.assert_called_once()
    assert "до 3" in model.call_args.args[0]["messages"][0]["content"]
    urls = MarketDraft.objects.order_by("pk").values_list("news_url", flat=True)
    assert list(urls) == [s.url for s in stories[:expected]]


@pytest.mark.django_db
def test_full_edition_stops_at_five_and_keeps_highest_scores(model):
    stories = edition(model, ("Atlas", "alpha", "games"), ("Portal", "beta", "games"), ("Zenit", "gamma", "sport"),
                      ("Orion", "delta", "tech"), ("Aurora", "epsilon", "fun"), ("Vector", "zeta", "study"))
    stats = news_drafts.generate(stories)
    assert stats["offered"] == 5 and stats["dropped"] == {"limit": 1}
    assert not MarketDraft.objects.filter(news_url=stories[-1].url).exists()


@pytest.mark.parametrize("count", [0, 6])
def test_invalid_edition_size_never_calls_model(model, count):
    with pytest.raises(ValueError):
        news_drafts.generate([STORY], count)
    model.assert_not_called()


@pytest.mark.django_db
def test_concurrent_url_claim_refills_from_reserves_without_duplicate_offers(model):
    stories = edition(model, ("Atlas", "alpha", "games"), ("Zenit", "beta", "sport"), ("Aurora", "gamma", "fun"))
    # Simulate another run inserting the second URL after shortlisting, before saving this edition.
    MarketDraft.objects.create(news_url=stories[1].url, expires_at=NOW + timedelta(hours=1), code="existing")
    stats = news_drafts.generate(stories, 2)
    assert stats["offered"] == 2 and stats["dropped"] == {"duplicate": 1}
    assert MarketDraft.objects.count() == 3
    assert Event.objects.filter(name=fd.FEED_DRAFT_OFFERED).count() == 2
    model.assert_called_once()


@pytest.mark.django_db
def test_unrelated_integrity_errors_are_not_retried_as_duplicates(model):
    model.return_value = reply(proposal())
    with patch.object(fd, "offer", side_effect=IntegrityError), pytest.raises(IntegrityError):
        news_drafts.generate([STORY])
    model.assert_called_once()


@pytest.mark.django_db
def test_repeated_topic_filtered_across_publishers_and_against_existing_markets(model):
    other = news.Story("Показали новую версию Half-Life", "", "https://other.example/x", NOW)
    model.return_value = reply(proposal(), proposal(article=2, category="fun"))
    stats = news_drafts.generate([STORY, other])
    assert stats["offered"] == 1 and stats["dropped"] == {"similar": 1}
    model.return_value = reply(proposal())
    stats = news_drafts.generate([STORY, other])
    assert stats["offered"] == 0 and stats["dropped"] == {"similar": 1}


@pytest.mark.django_db
def test_oversized_reply_is_bounded_and_all_items_are_accounted_for(model):
    model.return_value = reply(*[proposal() for _ in range(12)])
    stats = news_drafts.generate([STORY])
    assert stats["proposed"] == 12 and stats["offered"] == 1
    assert stats["dropped"] == {"limit": 2, "similar": 9}
