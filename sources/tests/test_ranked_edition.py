"""Exercise the daily path with the same inputs and repeated patterns seen in moderation."""
import json
from datetime import datetime, timedelta
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import call_command

from market import feed_drafts as fd
from market.models import Event, MarketDraft, Question
from sources import news, news_drafts, news_inputs

NOW = datetime(2026, 12, 21, 9, 0, tzinfo=fd.MSK)
PROOF = "https://results.example/report"
VIDEO = "https://www.youtube.com/watch?v=abcDEF12345"
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def editor(settings):
    settings.FEED_DRAFTS_ENABLED = True
    settings.AI_RESOLVE_API_KEY = "test"
    settings.AI_RESOLVE_MODEL = "test"
    with patch("django.utils.timezone.now", return_value=NOW):
        yield


def answer(article, question, category, source=PROOF):
    return {"article": article, "question": question, "category": category,
            "rules": "ДА — если событие случится. НЕТ — если не случится.",
            "closes_at": "2026-12-22T12:00", "resolves_at": "2026-12-24T18:00", "source": source}


def reply(items):
    return {"content": json.dumps({"markets": items}),
            "annotations": [{"type": "url_citation", "url_citation": {"url": PROOF}}]}


def test_morning_edition_combines_all_sources_and_filters_the_december_21_chart_run(monkeypatch):
    rss = [
        news.Story("Сингл MACAN и «ДИНАСТИЯ» в чарте", "", "https://hits.example/a", NOW),
        news.Story("OG Buda выпустил dogs over people", "", "https://rap.example/b", NOW),
        news.Story("Звук запустил эфир о группе Династия", "", "https://radio.example/c", NOW),
        news.Story("Завтра ЦСКА сыграет с «Сочи»", "", "https://league.example/game", NOW),
    ]
    trends = [news.Story("Компания Nintendo покажет консоль", "Google Trends · консоль",
                         "https://console.example/d", NOW, origin="trends", trend="консоль")]
    youtube = [news.Story("ONE PIECE FILM GOD VALLEY", "Тизер", VIDEO, NOW, origin="youtube", views=1700000)]
    monkeypatch.setattr(news, "collect", lambda now: rss)
    monkeypatch.setattr(news_inputs, "trends", lambda now: trends)
    monkeypatch.setattr(news_inputs, "youtube", lambda now: youtube)
    scores = {}

    def respond(payload):
        stories = json.loads(payload["messages"][1]["content"])["stories"]
        assert len(stories) == 6 and {s["origin"] for s in stories} == {"rss", "trends", "youtube"}
        assert [s["interest"] for s in stories] == sorted((s["interest"] for s in stories), reverse=True)
        scores.update({s["title"]: s["interest"] for s in stories})
        ids = {s["publisher"]: s["id"] for s in stories}
        # Weaker chart proposals arrive first. Two use different charts for the same song.
        return reply([
            answer(ids["radio.example"], "Удержит ли «ДИНАСТИЯ» первое место в чарте Звука до 24 декабря?", "fun"),
            answer(ids["rap.example"], "Попадёт ли клип OG Buda «dogs over people» в топ-10 чарта Яндекс Музыки к 24 декабря?", "fun"),
            answer(ids["hits.example"], "Обгонит ли «ДИНАСТИЯ» трек MACAN «Без названия 2» в чарте Яндекс Музыки к 24 декабря?", "fun"),
            answer(ids["youtube.com"], "Наберёт ли тизер «ONE PIECE FILM GOD VALLEY» 7 млн просмотров?", "fun", VIDEO),
            answer(ids["console.example"], "Покажет ли Nintendo новую приставку?", "games"),
            answer(ids["league.example"], "Выиграет ли ЦСКА у «Сочи»?", "sport"),
        ])

    with patch.object(fd, "send_request", side_effect=respond) as ask:
        assert fd.tick(NOW) == 4
        assert fd.tick(NOW + timedelta(hours=5)) == 0
    ask.assert_called_once()
    drafts = list(MarketDraft.objects.order_by("pk"))
    assert {d.news_url for d in drafts} == {rss[0].url, rss[3].url, trends[0].url, VIDEO}
    assert [d.news_interest["total"] for d in drafts] == sorted(
        (scores[d.news_headline] for d in drafts), reverse=True)
    for draft in drafts:
        assert f"Интересность {scores[draft.news_headline]}/100" in fd.preview(draft)
        assert f"Актуальность {draft.news_interest['momentum']}/25" in fd.preview(draft)
    event = Event.objects.get(name=fd.RUN_EVENT)
    assert event.props["selected"] == {"rss": 4, "trends": 1, "youtube": 1}
    assert event.props["dropped"] == {"similar": 1, "format": 1}
    assert not Question.objects.exists()


def test_same_named_song_in_another_format_does_not_repeat_yesterdays_unscored_draft():
    MarketDraft.objects.create(feed=True, code="legacy", title="Удержит ли «ДИНАСТИЯ» первое место в чарте Звука?",
                               expires_at=NOW + timedelta(hours=1))
    other = news.Story("Клип Династия доступен в сети", "", VIDEO, NOW, origin="youtube", views=650)
    with patch.object(fd, "send_request", return_value=reply([
        answer(1, 'Наберёт ли клип "Династия" на YouTube 2 млн просмотров?', "fun", VIDEO)])):
        assert news_drafts.prepare([other], 8)["dropped"] == {"similar": 1}


def test_empty_morning_spends_nothing_sends_nothing_and_makes_one_daily_mark():
    with patch.object(news_inputs, "collect", return_value=[]) as collect, patch.object(fd, "send_request") as ask:
        assert fd.tick() == fd.tick() == 0
        collect.assert_called_once()
        ask.assert_not_called()
    assert not MarketDraft.objects.exists()
    assert Event.objects.get(name=fd.RUN_EVENT).props["offered"] == 0


def test_only_the_specific_videos_counter_can_be_a_source_without_a_citation():
    video = news.Story("Напиток Буратино", "", VIDEO, NOW, origin="youtube", views=50)
    rss = news.Story("Буратино готовится к премьере фильма", "", PROOF, NOW)
    proposal = answer(1, "Наберёт ли Буратино миллион просмотров?", "fun", VIDEO)
    for story, item in [(rss, proposal), (video, {**proposal, "question": "Выйдет ли Буратино в финал?"}),
                        (video, {**proposal, "source": VIDEO + "f"})]:
        with patch.object(fd, "send_request", return_value=reply([item])):
            assert news_drafts.prepare([story], 8)["dropped"] == {"source": 1}


def test_available_sources_are_represented_even_if_one_has_a_lower_score():
    rss = [news.Story(f"Завтра A{i:02}Team сыграет с B{i:02}Club", "", f"https://rss{i}.example/game", NOW)
           for i in range(25)]
    trends = news.Story("Сериал Пингвин в эфире", "", PROOF, NOW - timedelta(hours=15), origin="trends", trend="пингвин")
    youtube = news.Story("Танцы на льду", "", VIDEO, NOW - timedelta(hours=19), origin="youtube", views=17)
    chosen = news.shortlist([*rss, trends, youtube], now=NOW)
    assert len(chosen) == news.MAX_STORIES
    assert trends in chosen and youtube in chosen
    assert [s.interest["total"] for s in chosen] == sorted((s.interest["total"] for s in chosen), reverse=True)


def test_combined_preview_has_no_side_effects():
    video = news.Story("Итоги Кубка России", "", VIDEO, NOW, origin="youtube", views=3750)
    with patch.object(news_inputs, "youtube", return_value=[video]), patch.object(fd, "send_request") as ask:
        output = StringIO()
        call_command("sync_news", "--preview", "--with-history", stdout=output)
    assert "youtube" in output.getvalue() and "/100" in output.getvalue()
    ask.assert_not_called()
    assert not Event.objects.exists() and not MarketDraft.objects.exists()


def test_all_eight_slots_can_be_filled_from_a_single_response():
    examples = [
        ("Релиз Portal", "Будет ли Portal доступна в Steam?", "games"),
        ("Конференция Apple", "Покажет ли Apple новую модель планшета?", "tech"),
        ("Баскетбол ЦСКА", "Выиграет ли ЦСКА матч у УНИКСа?", "sport"),
        ("Премьера фильма Баста", "Превысят ли сборы фильма «Баста» 30 млн рублей?", "fun"),
        ("Анонс турнира Dota", "Будет ли Dota в программе фестиваля?", "games"),
        ("Старт продаж Samsung", "Объявит ли Samsung цену до выходных?", "tech"),
        ("Зенит готовится к финалу", "Забьёт ли Зенит три гола?", "sport"),
        ("Альбом Бейонсе", "Возглавит ли Бейонсе чарт Billboard?", "fun"),
    ]
    stories = [news.Story(headline, "", f"https://site{i}.example/a", NOW)
               for i, (headline, _, _) in enumerate(examples)]

    def respond(payload):
        batch = json.loads(payload["messages"][1]["content"])["stories"]
        ids = {s["title"]: s["id"] for s in batch}
        return reply([answer(ids[headline], question, cat) for headline, question, cat in examples])

    with patch.object(news_inputs, "collect", return_value=stories), \
            patch.object(fd, "send_request", side_effect=respond) as ask:
        assert fd.tick() == 8
    ask.assert_called_once()
    assert MarketDraft.objects.filter(feed=True).exclude(news_interest={}).count() == 8


@pytest.mark.parametrize("stamp", ["", "not-a-date", "2026-12-21T09:30:00+03:00", "2026-12-20T09:00:00+03:00"])
def test_trend_and_video_require_valid_fresh_timestamps(settings, stamp):
    settings.YOUTUBE_API_KEY = "test"
    settings.FEED_DRAFTS_TRENDS_URL = "https://trends.example"
    feed = f"""<rss xmlns:ht="https://trends.google.com/trending/rss"><channel><item>
      <title>Соревнования</title><pubDate>{stamp}</pubDate>
      <ht:news_item><ht:news_item_title>Финал соревнований</ht:news_item_title>
      <ht:news_item_url>{PROOF}</ht:news_item_url></ht:news_item></item></channel></rss>"""
    with patch.object(news, "fetch", return_value=feed.encode()), patch.object(news_inputs.requests, "get") as get:
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"items": [{"id": "abcDEF12345", "snippet": {
            "title": "Подробности матча", "publishedAt": stamp}}]}
        assert news_inputs.collect(NOW) == []


@pytest.mark.parametrize("title,url", [("Реклама сервиса подкастов", PROOF), ("Самые любимые фильмы", "javascript:x"),
                                      ("Начались выборы президента", PROOF), ("Самые любимые фильмы", "")])
def test_trend_uses_the_same_content_and_url_filters_as_rss(settings, title, url):
    settings.FEED_DRAFTS_TRENDS_URL = "https://trends.example"
    feed = f"""<rss xmlns:ht="https://trends.google.com/trending/rss"><channel><item>
      <title>Новости</title><pubDate>{NOW.isoformat()}</pubDate>
      <ht:news_item><ht:news_item_title>{title}</ht:news_item_title>
      <ht:news_item_url>{url}</ht:news_item_url></ht:news_item></item></channel></rss>"""
    with patch.object(news, "fetch", return_value=feed.encode()):
        assert news_inputs.trends(NOW) == []


@pytest.mark.parametrize("first,second", [
    ("Превысят ли продажи игры Atlas миллион вишлистов?", "Соберёт ли Portal 3 млн в списках желаемого?"),
    ("Превысят ли сборы Atlas десять миллионов?", "Соберёт ли Portal в прокате больше 50 млн рублей?"),
])
def test_one_market_per_narrow_format_even_if_the_topics_differ(first, second):
    stories = [news.Story("Скоро премьера Atlas", "", "https://a.example/atlas", NOW),
               news.Story("Пресс-показ Portal", "", "https://b.example/portal", NOW - timedelta(hours=2))]
    with patch.object(fd, "send_request", return_value=reply([answer(2, second, "games"), answer(1, first, "fun")])):
        stats = news_drafts.prepare(stories, 8)
    assert stats["dropped"] == {"format": 1}
    assert MarketDraft.objects.get().title == first
