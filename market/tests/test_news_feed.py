from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.utils import timezone

from market import feed_drafts, services
from market.models import Event, FeedDismissal, Group, GroupMembership, MarketDraft, Question, Trader
from market.tests.test_api import Api
from market.tests.test_miniapp_auth import TOKEN

pytestmark = pytest.mark.django_db


@pytest.fixture
def reader(client, settings):
    settings.TELEGRAM_BOT_TOKEN = TOKEN
    user = Trader.objects.create(telegram_chat_id=123, name="Аня", pseudonym="Читатель", interests=["sport"])
    return user, Api(client, 123)


def prediction(category="fun", publisher="news.example", age=1, **values):
    now = timezone.now()
    q = Question.objects.create(title="Удастся ли побить рекорд?", resolution_criteria="По итогам турнира",
                                category=category, deadline=now + timedelta(hours=12),
                                resolves_at=now + timedelta(days=1), **values)
    MarketDraft.objects.create(feed=True, code=f"news{q.pk}", question=q, expires_at=now,
                               news_url=f"https://{publisher}/n/{q.pk}", news_published_at=now - timedelta(hours=age),
                               news_headline="Открывается турнир", source_url="https://league.example/stats",
                               source_text="private data", offered={"123": 42})
    return q


def cards(api, view="active"):
    code, data = api.get("news", view=view)
    assert code == 200
    return data["items"]


def test_endpoint_is_authenticated(client, reader):
    assert client.get("/api/news").status_code == 401
    assert reader[1].get("news", view="unknown")[0] == 400
    assert reader[1].post("news")[0] == 405


def test_public_binary_only_and_no_unapproved_or_hidden_content(reader):
    trader, api = reader
    good = prediction()
    group = Group.objects.create(name="Личное", kind="chat")
    GroupMembership.objects.create(group=group, trader=trader, status="active")
    prediction(group=group)
    prediction(hidden_at=timezone.now())
    prediction(creator=trader)
    prediction().conflicted_traders.add(trader)
    FeedDismissal.objects.create(trader=trader, question=prediction())
    Question.objects.filter(pk=prediction().pk).update(publication_state="review")
    MarketDraft.objects.filter(question=prediction()).update(feed=False)
    MarketDraft.objects.filter(question=prediction()).update(news_url="javascript:alert(1)")
    prediction(parent=prediction())
    [item] = cards(api)
    assert item["id"] == good.pk and item["publisher"] == "news.example"
    assert item["headline"] == "Открывается турнир" and item["url"] == good.chat_draft.news_url
    assert not {"offered", "source_text", "prob", "creator", "participants"}.intersection(item)


def test_telegram_source_shows_the_channel_and_links_to_its_original_post(reader):
    q = prediction()
    link = "https://t.me/portal_games/42"
    MarketDraft.objects.filter(question=q).update(news_url=link)
    [item] = cards(reader[1])
    assert item["publisher"] == "@portal_games" and item["url"] == link
    assert "channel_id" not in item and "message_id" not in item


def test_existing_web_search_drafts_can_supply_a_source_without_a_fake_headline(reader):
    q = prediction()
    MarketDraft.objects.filter(question=q).update(news_url=None, news_headline="", news_published_at=None)
    [item] = cards(reader[1])
    assert not item["headline"] and item["publisher"] == "league.example"


def test_interests_freshness_and_diversity(reader):
    first = prediction("sport", age=2)
    second = prediction("sport", age=3)
    film = prediction("fun", "film.example", age=1)
    old = prediction("sport", age=30)
    assert [i["id"] for i in cards(reader[1])] == [first.pk, film.pk, second.pk, old.pk]


def test_only_opens_shift_ranking_and_duplicate_impressions_are_suppressed(reader):
    trader, api = reader
    older = prediction("tech", age=1.5)
    newer = prediction("fun", age=1)
    props = {"market": older.pk, "sort": "news"}
    for _ in range(2):
        assert api.post("events", {"name": "feed_impression", "props": props})[0] == 200
    assert Event.objects.get(trader=trader, name="feed_impression").props == props
    assert cards(api)[0]["id"] == newer.pk
    assert api.post("events", {"name": "market_open", "props": props})[0] == 200
    assert cards(api)[0]["id"] == older.pk


def test_bet_moves_to_mine_and_outcome_is_visible_only_after_settlement(reader):
    trader, api = reader
    q = prediction()
    services.buy(trader, q, "no", Decimal(20))
    assert not cards(api) and not cards(api, "results")
    [mine] = cards(api, "mine")
    assert mine["my_side"] == "no" and mine["outcome"] is None
    services.close_betting(q)
    [waiting] = cards(api, "results")
    assert waiting["status"] == "closed" and waiting["outcome"] is None
    services.resolve(q, "yes")
    [settled] = cards(api, "mine")
    assert settled["my_side"] == "no" and settled["outcome"] == "yes"
    assert settled["yes_percent"] is None
    assert cards(api, "results") == [settled]


def test_result_split_counts_people_not_coins_and_waits_for_the_outcome(reader):
    q = prediction()
    for i in range(5):
        trader = Trader.objects.create(name=f"Игрок {i}", pseudonym=f"Тест {i}")
        services.buy(trader, q, "yes" if i < 2 else "no", 100 if i < 2 else 10)
    assert cards(reader[1])[0]["yes_percent"] is None
    services.close_betting(q)
    assert cards(reader[1], "results")[0]["yes_percent"] is None
    services.resolve(q, "yes")
    assert cards(reader[1], "results")[0]["yes_percent"] == 40


def test_deadline_is_enforced_even_before_worker_runs(reader):
    q = prediction()
    Question.objects.filter(pk=q.pk).update(deadline=timezone.now() - timedelta(seconds=1))
    assert not cards(reader[1])
    assert cards(reader[1], "results")[0]["status"] == "closed"


def test_draft_becomes_visible_only_after_publication(reader, settings):
    settings.PREMODERATION_ENABLED = True
    moderator = Trader.objects.create(telegram_chat_id=456, name="Лена", pseudonym="Модератор")
    now = timezone.now()
    draft = feed_drafts.offer({
        "title": "Станет ли новый альбом лидером чарта?", "criteria": "ДА при первом месте, иначе НЕТ",
        "category": "fun", "closes_at": now + timedelta(hours=6), "resolves_at": now + timedelta(hours=9),
        "ai_source": "chart.example", "source_url": "https://chart.example/top",
        "news_url": "https://music.example/new", "news_headline": "Вышел первый альбом",
        "news_published_at": now - timedelta(hours=2),
    }, now)
    assert not cards(reader[1])
    with patch.object(feed_drafts, "_answer"):
        feed_drafts._create(draft, moderator.telegram_chat_id, {})
    draft.refresh_from_db()
    assert draft.question_id and not cards(reader[1])
    Question.objects.filter(pk=draft.question_id).update(publication_state="approved")
    assert cards(reader[1])[0]["url"] == draft.news_url
