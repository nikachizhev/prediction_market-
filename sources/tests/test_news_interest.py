from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.utils import timezone as clock

from market import feed_drafts as fd
from market.models import Event, FeedDismissal, Group, MarketDraft, Question, Trade, Trader
from sources import news, news_audience, news_drafts, news_interest
from sources.news_interest import AudienceSample

NOW = datetime(2026, 12, 19, 9, tzinfo=timezone.utc)  # noon in Moscow
GAME = news.Story("Завтра «Волга» сыграет с «Зенитом»", "", "https://liga.example/1", NOW)


def evaluate(title, summary="", **kwargs):
    story = replace(GAME, title=title, summary=summary, **kwargs)
    return news.shortlist([story], now=NOW)[0].interest


def test_six_bounded_factors_can_reach_100_and_reposts_from_one_site_do_not_inflate():
    stories = [replace(GAME, url=f"https://{domain}.example/{i}")
               for i, domain in enumerate(["sport", "sport", "world", "football", "sport", "football"])]
    hot = AudienceSample(news.subject("Зенит"), 20, 20, 0)
    cold = AudienceSample(news.subject("Теннис"), 60, 0, 0)
    [only] = news.shortlist(stories, now=NOW, history=[hot, cold])
    assert only.publishers == 3
    assert only.interest == {"total": 100, **{k: limit for k, _, limit in news_interest.FACTORS}}
    [repeated] = news.shortlist(stories[:2], now=NOW)
    assert repeated.publishers == 1
    assert repeated.interest["momentum"] == 15
    assert repeated.interest["recognition"] == 5
    assert repeated.interest["audience"] == 8


@pytest.mark.parametrize(("title", "summary"), [
    ("Дубль Холанда помог «Сити» обыграть «Халл»", "Встреча 16-го тура английской Премьер-лиги."),
    ("«Сити» обыграл «Халл»", "Завтра состоится матч других команд."),
    ("Названы лучшие игроки английской Премьер-лиги", ""),
    ("Для Nioh вышло дополнение с финальным испытанием", ""),
    ("Актёр ведёт финальные переговоры об экранизации", ""),
    ("Премьера песни состоялась 18 декабря", "Анонсировали её неделю назад."),
    ("Новый фильм покажут в июле 2027 года", ""),
    ("Матч «Волги» и «Зенита» начнётся сегодня в 13:15 мск", ""),
    ("Матч «Волги» и «Зенита» начнётся 18 декабря", ""),
])
def test_stale_or_incidental_mentions_do_not_get_upcoming_points(title, summary):
    result = evaluate(title, summary)
    assert result["intrigue"] == result["proximity"] == 0


@pytest.mark.parametrize(("phrase", "points"), [
    ("сегодня в 14:30", 15), ("завтра", 15), ("22 декабря", 15), ("23 декабря", 8),
    ("26 декабря", 8), ("27 декабря", 0), ("30 февраля", 0), ("в Лиможе", 6),
])
def test_time_until_event_is_an_independent_signal(phrase, points):
    assert evaluate(f"Финал турнира в Париже состоится {phrase}")["proximity"] == points


def test_relative_day_starts_at_publication_and_handles_new_year():
    yesterday = NOW - timedelta(hours=15)
    assert evaluate("Сегодня «Волга» сыграет с «Зенитом»", published=yesterday)["proximity"] == 0
    assert evaluate("Завтра «Волга» сыграет с «Зенитом»", published=yesterday)["proximity"] == 15
    year_end = NOW.replace(day=31)
    next_year = replace(GAME, title="«Волга» сыграет с «Зенитом» 2 января", published=year_end)
    assert news.shortlist([next_year], now=year_end)[0].interest["proximity"] == 15


def test_semifinal_result_can_open_a_real_question():
    advanced = evaluate("Александрова обыграла соперницу и вышла в финал в Лиможе")
    assert advanced["intrigue"] == 25 and advanced["proximity"] == 6
    trailer = evaluate("Трейлер фильма установил рекорд просмотров")
    assert 0 < trailer["intrigue"] < advanced["intrigue"]


def test_score_applied_before_publisher_cap_and_stable_across_input_orders():
    titles = ["Новая аркада", "Интервью режиссёра", "Звёзды на ковре", "Подборка роликов", "Певец в отпуске"]
    items = [replace(GAME, url=f"https://liga.example/n{i}", title=title) for i, title in enumerate(titles)]
    older = replace(GAME, published=NOW - timedelta(hours=10))
    candidates = [*items, older, replace(GAME, published=NOW + timedelta(seconds=1)),
                  replace(GAME, published=NOW - timedelta(hours=24))]
    ranked = news.shortlist(candidates, now=NOW)
    assert ranked == news.shortlist(candidates[::-1], now=NOW)
    assert len(ranked) == news.PER_SITE and ranked[0].url == older.url
    assert ranked[0].published == older.published
    totals = [s.interest["total"] for s in ranked]
    assert totals == sorted(totals, reverse=True)


def test_one_headline_from_two_sites_counts_recent_coverage_more():
    def momentum(age):
        copy = replace(GAME, url="https://elsewhere.example/x", published=NOW - timedelta(hours=age))
        return news.shortlist([copy, GAME], now=NOW)[0].interest["momentum"]
    assert momentum(1) > momentum(10) > evaluate(GAME.title)["momentum"]
    assert evaluate(GAME.title, published=NOW-timedelta(hours=17))["momentum"] < evaluate(GAME.title)["momentum"]


def test_originality_discounts_related_stories_but_excludes_identical_ones():
    neighbor = "«Зенит» объявил стартовый состав полузащитников"
    [discounted] = news.shortlist([GAME], now=NOW, previous=[("https://old.example/", neighbor)])
    assert 0 < discounted.interest["novelty"] < 5
    assert news.shortlist([GAME], now=NOW, previous=[("https://other.example/", GAME.title)]) == []


def test_readers_can_promote_and_demote_topics_with_no_prior_for_unknown_names():
    hot = AudienceSample(news.subject("Зенит"), 25, 16, 0)
    cold = AudienceSample(news.subject("Челси"), 25, 0, 10)
    unknown = replace(GAME, title="Завтра «Магнит» сыграет с «Иртышом»", url="https://xx.example/a")
    hidden = replace(GAME, title="Завтра «Челси» сыграет с «Арсеналом»", url="https://yy.example/a")
    results = news.shortlist([hidden, GAME, unknown], now=NOW, history=[hot, cold])
    # 16/25 vs 16/50 across the feed yields 13 points after smoothing.
    assert [s.interest["audience"] for s in results] == [13, 8, 0]
    assert [s.url for s in results] == [GAME.url, unknown.url, hidden.url]


def market(title="Победит ли «Зенит» в следующем матче?", **changes):
    q = Question.objects.create(title=title, deadline=clock.now() + timedelta(days=1), **changes)
    MarketDraft.objects.create(feed=True, code=f"score{q.pk}", question=q, expires_at=clock.now())
    return q


def impression(reader, q):
    return Event.objects.create(trader=reader, name="feed_impression", props={"market": q.pk, "sort": "news"})


def trade(reader, q, shares=10):
    return Trade.objects.create(question=q, trader=reader, side="yes", shares=shares, cost=10,
                                prob_before=0.5, prob_after=0.6)


@pytest.fixture
def readers(db):
    return [Trader.objects.create(name=f"reader-{i}", pseudonym=f"Игрок {i}") for i in range(8)]


def test_history_counts_people_after_first_view_and_ignores_private_and_hidden_data(readers, django_assert_num_queries):
    q = market()
    chat = Group.objects.create(name="Приватный", kind="chat")
    private = market(group=chat)
    hidden = market(hidden_at=clock.now())
    unpublished = market()
    Question.objects.filter(pk=unpublished.pk).update(publication_state="review")
    old = market()
    Question.objects.filter(pk=old.pk).update(created_at=clock.now()-timedelta(days=31))
    ordinary = market()
    MarketDraft.objects.filter(question=ordinary).update(feed=False)
    tiny = market()
    for reader in readers[:6]:
        for question in (q, private, hidden, unpublished, old, ordinary):
            impression(reader, question)
    for reader in readers[:4]:
        impression(reader, tiny)
    trade(readers[0], q)
    trade(readers[0], q, shares=100)
    impression(readers[0], q)
    trade(readers[1], q, shares=-1)
    FeedDismissal.objects.create(trader=readers[2], question=q)
    trade(readers[6], q)
    impression(readers[6], q)  # already bought
    trade(readers[7], q)  # no prior exposure
    with django_assert_num_queries(4):
        [sample] = news_audience.history(clock.now())
    assert sample.views == 6 and sample.buyers == 1 and sample.hides == 1
    assert sample.topics == news.subject("Зенит")


def test_preview_with_history_uses_real_signal_and_does_not_write(readers, settings):
    settings.FEED_DRAFTS_ENABLED = False
    q = market()
    ignored = market("Победит ли «Челси» в следующем матче?")
    for reader in readers:
        impression(reader, q)
        impression(reader, ignored)
        trade(reader, q)
    story = replace(GAME, published=clock.now())
    before = Event.objects.count(), MarketDraft.objects.count()
    text = StringIO()
    with patch.object(news, "collect", return_value=[story]), patch.object(fd, "send_request") as ask:
        call_command("sync_news", "--preview", "--with-history", stdout=text)
        ask.assert_not_called()
    full = news_drafts.candidates([story], clock.now())[0]
    assert full.interest["audience"] > 8
    assert f"{full.interest['total']}/100" in text.getvalue()
    assert f"Аудитория {full.interest['audience']}/15" in text.getvalue()
    assert (Event.objects.count(), MarketDraft.objects.count()) == before
