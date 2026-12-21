"""Feed drafts (spec E9.6, T57). The model and both Telegram bots are always mocked."""
import json
from datetime import datetime, timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
import requests
from django.core.management import CommandError, call_command
from django.utils import timezone

from market import feed_drafts as fd, moderation_bot as bot, services
from market.events import FEED_DRAFT_CREATED, FEED_DRAFT_OFFERED, FEED_DRAFT_SKIPPED
from market.models import Event, LedgerEntry, MarketDraft, Question, Trader
from market.tests.test_moderation_bot import callback
from sources import news, news_inputs

pytestmark = pytest.mark.django_db

MSK = ZoneInfo("Europe/Moscow")
NOW = datetime(2026, 11, 20, 10, 0, tzinfo=MSK)
URL = "https://liga.example/match/1"
TITLES = [
    ("Выйдет ли обновление 2.0 для Cyberpunk до 26 ноября?", "games"),
    ("Победит ли Спартак ЦСКА в матче 26 ноября?", "sport"),
    ("Покажет ли Apple новый iPad на презентации 26 ноября?", "tech"),
    ("Опубликует ли МГУ расписание зимней сессии до 26 ноября?", "study"),
    ("Наберёт ли трейлер Marvel 50 млн просмотров за сутки?", "fun"),
    ("Превысит ли онлайн Dota 2 в Steam миллион игроков 26 ноября?", "games"),
]


def url(i: int) -> str:
    return f"https://news{i}.example/page"


def item(i: int = 0, **changes) -> dict:
    title, category = TITLES[i]
    base = {"article": i + 1, "question": title, "category": category, "source": url(i),
            "rules": "ДА — если событие случится по данным источника.\nНЕТ — если не случится.",
            "closes_at": "2026-11-25T23:59", "resolves_at": "2026-11-26T23:59"}
    base.update(changes)
    return base


def message(items, cited=None, content=None) -> dict:
    cited = [url(i) for i in range(len(TITLES))] if cited is None else cited
    return {"content": content if content is not None else json.dumps({"markets": items}, ensure_ascii=False),
            "annotations": [{"type": "url_citation", "url_citation": {"url": u, "title": "t"}} for u in cited]}


def http(msg):
    response = MagicMock()
    response.json.return_value = {"choices": [{"message": msg}]}
    return patch("market.feed_drafts.requests.post", return_value=response)


@pytest.fixture(autouse=True)
def articles(monkeypatch):
    # All integration tests enter through the real collector with dated source articles.
    # A new day has different URLs, even when the subject of an article comes back.
    names = ("Cyberpunk", "Спартак", "Apple", "МГУ", "Marvel", "Dota")
    def collect(now):
        return [news.Story(f"Подробности о {name}", "", f"https://paper{i}.example/{now.date()}",
                           now - timedelta(minutes=i)) for i, name in enumerate(names)]
    monkeypatch.setattr(news, "collect", collect)


@pytest.fixture(autouse=True)
def config(settings):
    settings.FEED_DRAFTS_ENABLED = True
    settings.AI_RESOLVE_API_KEY = "k"
    settings.AI_RESOLVE_MODEL = "m"
    settings.AI_RESOLVE_URL = "https://llm.example/api/v1"
    settings.MODERATION_BOT_TOKEN = "555:MODERATION-TEST"
    settings.TELEGRAM_BOT_TOKEN = "111:PUBLIC-TEST"
    settings.MODERATION_ADMIN_IDS = ("123", "456")
    fd._retry.clear()
    with patch("django.utils.timezone.now", return_value=NOW):
        yield


@pytest.fixture(autouse=True)
def no_public_bot():
    with patch("market.bot_resolution.announce_created", return_value=False) as announce:
        yield announce


def run(msg, now=NOW):
    with patch("django.utils.timezone.now", return_value=now), http(msg) as post:
        count = fd.tick(now)
    return count, post


def drafts():
    return list(MarketDraft.objects.filter(feed=True).order_by("pk"))


def last_run() -> Event:
    return Event.objects.filter(name=fd.RUN_EVENT).latest("pk")


# --- the daily request --------------------------------------------------------------------------

def test_eight_drafts_a_day_by_default():
    from django.conf import settings as conf
    assert conf.FEED_DRAFTS_PER_DAY == 8


def test_a_good_answer_gives_at_most_the_daily_number_of_drafts(settings):
    settings.FEED_DRAFTS_PER_DAY = 5
    count, post = run(message([item(i) for i in range(6)]))
    assert count == 5
    rows = drafts()
    assert [d.title for d in rows] == [t for t, _ in TITLES[:5]]
    first = rows[0]
    assert first.feed and first.trader is None and first.group is None and first.assisted
    assert first.category == "games" and first.source_url == url(0) and first.ai_source == "news0.example"
    assert first.closes_at == datetime(2026, 11, 25, 23, 59, tzinfo=MSK)
    assert first.expires_at == NOW + news.MAX_AGE and first.shown_cost == 100
    assert all(0 < d.news_interest["total"] <= 100 and d.news_url for d in rows)
    assert first.offered == {} and first.question is None
    assert Event.objects.filter(name=FEED_DRAFT_OFFERED).count() == 5
    assert last_run().props == {"result": "ok", "offered": 5, "dropped": {"limit": 1}, "trends": 0, "youtube": 0,
                                "rss": 6, "eligible": 6, "shortlist": 6, "proposed": 6, "selected": {"rss": 6}}
    assert post.call_count == 1


def test_the_model_gets_public_stories_rules_and_feed_titles_without_private_data():
    creator = Trader.objects.create(name="Секретный Иван", pseudonym="Ваня", balance=Decimal(1000),
                                    telegram_chat_id=987654321)
    services.create_market(creator, title="Сдаст ли поток матанализ без пересдач?", criteria="ДА — если все сдадут",
                           category="study", closes_at=NOW + timedelta(days=3), resolves_at=NOW + timedelta(days=4))
    _, post = run(message([item(0)]))
    body = post.call_args.kwargs["json"]
    sent = json.dumps(body, ensure_ascii=False)
    assert "Сдаст ли поток матанализ без пересдач?" in sent
    assert "Секретный" not in sent and "Ваня" not in sent and "987654321" not in sent and "1000" not in sent
    assert body["model"] == "m" and body["tools"][0]["type"] == "openrouter:web_search"
    assert body["reasoning"] == {"effort": "low"} and body["max_tokens"] == 32000
    system = body["messages"][0]["content"]
    assert "2026-11-20" in system and "политику" in system and "games (Игры)" in system
    assert post.call_args.args[0] == "https://llm.example/api/v1/chat/completions"


@pytest.mark.parametrize("bad", [
    item(0, extra="лишнее"),
    {k: v for k, v in item(0).items() if k != "rules"},
    item(0, question="Коротко?"),
    item(0, rules="ДА и всё"),
    item(0, question=123),
    item(0, category="politics"),
    item(0, category="новости"),
    item(0, closes_at="2026-11-20T10:30"),                                 # less than an hour
    item(0, closes_at="2026-11-19T10:00"),                                 # past
    item(0, resolves_at="2026-11-24T23:59"),                               # before the end of trading
    item(0, closes_at="2026-12-04T10:00", resolves_at="2026-12-05T00:00"),  # past the news horizon
    item(0, closes_at="25.11.2026"),
    item(0, source="https://made-up.example/"),                            # not from the search results
    item(0, source="http://news0.example/page"),
    item(0, source=None),
    item(0, question="Умрёт ли известный актёр до конца года?"),
    item(0, question="Победит ли Трамп на праймериз в Айове?"),
    item(0, rules="ДА — если начнётся война.\nНЕТ — если нет."),
])
def test_a_bad_proposal_is_dropped_and_the_good_one_kept(bad):
    count, _ = run(message([bad, item(1)]))
    assert count == 1
    assert [d.title for d in drafts()] == [TITLES[1][0]]


def test_celebrity_gossip_is_allowed(monkeypatch):
    monkeypatch.setattr(news, "collect", lambda now: [
        news.Story("Блогер и певица на сцене", "", URL, now),
        news.Story("Афиша выступлений певицы", "", url(1), now - timedelta(hours=1))])
    # Spec «Запрещённые темы», 18.12.2026: celebrities' private life is fine, their health is not.
    gossip = item(0, question="Объявят ли о свадьбе блогер и певица до декабря?",
                  rules="ДА — если пара объявит о свадьбе в соцсетях.\nНЕТ — если не объявит до срока.")
    count, _ = run(message([gossip, item(1, question="Попадёт ли певица в больницу до декабря?")]))
    assert count == 1
    assert [d.title for d in drafts()] == ["Объявят ли о свадьбе блогер и певица до декабря?"]


def test_the_last_day_of_the_horizon_is_fine():
    count, _ = run(message([item(0, closes_at="2026-11-26T10:00", resolves_at="2026-11-27T10:00")]))
    assert count == 1


@pytest.mark.parametrize("msg", [
    message([], content="не JSON"),
    message([], content=json.dumps([item(0)])),
    message([], content=json.dumps({"markets": [item(0)], "note": "x"})),
    message([], content=json.dumps({"markets": "много"})),
    {"content": None},
])
def test_a_broken_answer_gives_nothing(msg):
    count, _ = run(msg)
    assert count == 0 and drafts() == []
    assert last_run().props["result"] == "error"


def test_a_fenced_answer_is_read():
    count, _ = run(message([], content="```json\n" + json.dumps({"markets": [item(0)]}) + "\n```"))
    assert count == 1


def test_similar_to_an_open_market_or_to_each_other_is_dropped():
    creator = Trader.objects.create(name="A", pseudonym="A", balance=Decimal(1000))
    services.create_market(creator, title="Выйдет ли обновление 2.0 для Cyberpunk в ноябре?", criteria="ДА — если выйдет",
                           category="games", closes_at=NOW + timedelta(days=3), resolves_at=NOW + timedelta(days=4))
    twin = item(2, question="Покажет ли Apple новый iPad на презентации?", source=url(3))
    count, _ = run(message([item(0), item(2), twin, item(1)]))
    assert count == 2
    assert [d.title for d in drafts()] == [TITLES[2][0], TITLES[1][0]]
    assert last_run().props["dropped"] == {"similar": 2}


def test_a_skipped_draft_does_not_come_back():
    run(message([item(0)]))
    MarketDraft.objects.update(skipped_at=NOW, news_published_at=None)  # previous unscored edition
    later = NOW + timedelta(days=1)
    count, post = run(message([item(0, question="Выйдет ли обновление 2.0 для Cyberpunk до конца ноября?"), item(1)]),
                      now=later)
    assert count == 1 and last_run().props["dropped"] == {"similar": 1}
    # The model is told about it too, so it doesn't spend an answer on it.
    data = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])
    assert TITLES[0][0] in data["open_markets"]


def test_a_draft_whose_market_waits_for_its_check_does_not_come_back():
    run(message([item(2)]))
    creator = Trader.objects.create(name="A", pseudonym="A", balance=Decimal(1000))
    q = services.create_market(creator, title=TITLES[2][0], criteria="ДА — если покажет", category="tech",
                               closes_at=NOW + timedelta(days=3), resolves_at=NOW + timedelta(days=4))
    Question.objects.filter(pk=q.pk).update(publication_state=Question.Publication.REVIEW)
    MarketDraft.objects.update(question=q, news_published_at=None)
    count, _ = run(message([item(2), item(1)]), now=NOW + timedelta(days=1))
    assert count == 1 and last_run().props["dropped"] == {"similar": 1}


def test_an_unchecked_market_is_compared_locally_but_never_sent_to_the_model():
    creator = Trader.objects.create(name="A", pseudonym="A", balance=Decimal(1000))
    q = services.create_market(creator, title=TITLES[3][0], criteria="ДА — если опубликует", category="study",
                               closes_at=NOW + timedelta(days=3), resolves_at=NOW + timedelta(days=4))
    Question.objects.filter(pk=q.pk).update(publication_state=Question.Publication.PENDING)
    count, post = run(message([item(3), item(1)]))
    assert count == 1 and last_run().props["dropped"] == {"similar": 1}
    data = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])
    assert TITLES[3][0] not in data["open_markets"]


def test_an_old_used_draft_no_longer_blocks_a_new_one():
    run(message([item(0)]))
    MarketDraft.objects.update(skipped_at=NOW)
    later = NOW + timedelta(hours=49)
    with patch("django.utils.timezone.now", return_value=later):
        count, _ = run(message([item(0)]), now=later)
    assert count == 1


def test_a_live_draft_is_not_offered_again():
    run(message([item(0)]))
    count, post = run(message([item(1, article=1)]), now=NOW + timedelta(days=1))
    assert count == 1
    assert "Cyberpunk" not in str(json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])["stories"])


@pytest.mark.parametrize("setting,value", [("FEED_DRAFTS_ENABLED", False), ("AI_RESOLVE_API_KEY", ""),
                                           ("AI_RESOLVE_MODEL", "")])
def test_off_or_no_key_means_no_request(settings, setting, value):
    setattr(settings, setting, value)
    count, post = run(message([item(0)]))
    assert count == 0 and not post.called and not Event.objects.filter(name=fd.RUN_EVENT).exists()


def test_no_request_before_the_hour():
    count, post = run(message([item(0)]), now=NOW.replace(hour=8, minute=59))
    assert count == 0 and not post.called


def test_one_request_a_day_even_after_a_failure():
    with patch("market.feed_drafts.requests.post", side_effect=requests.Timeout("secret")) as post:
        assert fd.tick(NOW) == 0
        assert fd.tick(NOW + timedelta(hours=1)) == 0
    assert post.call_count == 1
    assert last_run().props == {"result": "error", "reason": "Timeout", "rss": 6, "trends": 0,
                                "youtube": 0, "eligible": 6}
    _, post = run(message([item(0)]), now=NOW + timedelta(hours=2))
    assert not post.called
    tomorrow = NOW + timedelta(days=1)
    with patch("django.utils.timezone.now", return_value=tomorrow):
        count, post = run(message([item(0)]), now=tomorrow)
    assert count == 1 and post.call_count == 1


@pytest.fixture
def keep_connection():
    """The worker loop closes stale connections; inside a test transaction on PostgreSQL that kills it."""
    with patch("market.management.commands.run_premoderation.close_old_connections"):
        yield


@pytest.mark.usefixtures("keep_connection")
def test_run_premoderation_survives_a_failing_step():
    with patch("market.feed_drafts.tick", side_effect=RuntimeError("boom")):
        out = StringIO()
        call_command("run_premoderation", "--once", stdout=out)
    assert "feed drafts: error" in out.getvalue()


@pytest.mark.usefixtures("keep_connection")
def test_run_premoderation_makes_the_drafts():
    with http(message([item(0)])):
        call_command("run_premoderation", "--once", stdout=StringIO())
    assert len(drafts()) == 1


# --- the moderation bot -------------------------------------------------------------------------

class FakeTelegram:
    def __init__(self):
        self.calls = []
        self.next_id = 100

    def __call__(self, method, **data):
        self.calls.append((method, data))
        if method == "sendMessage":
            self.next_id += 1
            return {"message_id": self.next_id}
        return {}

    def of(self, method):
        return [data for m, data in self.calls if m == method]


@pytest.fixture
def telegram():
    fake = FakeTelegram()
    with patch.object(bot, "api", side_effect=fake):
        yield fake


@pytest.fixture
def anya():
    return Trader.objects.create(name="Аня", pseudonym="Аня", balance=Decimal(1000), telegram_chat_id=123)


@pytest.fixture
def boris():
    return Trader.objects.create(name="Борис", pseudonym="Борис", balance=Decimal(1000), telegram_chat_id=456)


@pytest.fixture
def draft(telegram):
    run(message([item(0)]))
    fd.deliver()
    return MarketDraft.objects.get(feed=True)


def press(action, draft, user=123):
    bot.handle_update(callback(f"fd:{action}:{draft.code}", user))


def alerts(telegram):
    return [data.get("text", "") for data in telegram.of("answerCallbackQuery")]


def test_every_moderator_gets_a_preview_once(telegram, draft):
    sent = telegram.of("sendMessage")
    assert sorted(d["chat_id"] for d in sent) == [123, 456]
    text = sent[0]["text"]
    for part in (TITLES[0][0], f"Интересность {draft.news_interest['total']}/100", "Новизна", "Как определяем результат:", "Приём прогнозов — до 25.11 23:59 МСК",
                 "Итог — 26.11 23:59 МСК", "Категория: Игры", f"Источник: news0.example — {url(0)}",
                 "Итог проверит ИИ."):
        assert part in text
    buttons = sent[0]["reply_markup"]["inline_keyboard"][0]
    assert [b["text"] for b in buttons] == ["Создать за 100", "Пропустить"]
    assert [b["callback_data"] for b in buttons] == [f"fd:create:{draft.code}", f"fd:skip:{draft.code}"]
    assert draft.offered == {"123": 101, "456": 102}
    assert fd.deliver() == 0 and len(telegram.of("sendMessage")) == 2


def test_a_failed_delivery_is_retried_later(telegram):
    run(message([item(0)]))
    with patch.object(bot, "api", side_effect=bot.ModerationTelegramError("x")):
        assert fd.deliver() == 0
    assert fd.deliver() == 0          # backing off
    fd._retry.clear()
    assert fd.deliver() == 2


def test_create_makes_one_market_for_the_pressers_coins(telegram, draft, anya, boris, no_public_bot):
    press("create", draft, 123)
    draft.refresh_from_db()
    market = draft.question
    assert market is not None and market.creator == anya and draft.trader == anya
    assert market.ai_check and market.ai_source == "news0.example" and market.group is None
    assert market.title == TITLES[0][0] and market.category == "games"
    anya.refresh_from_db()
    assert anya.balance == Decimal(900)
    assert Event.objects.filter(name=FEED_DRAFT_CREATED, trader=anya,
                                props={"draft": draft.pk, "market": market.pk}).exists()
    edits = telegram.of("editMessageText")
    assert sorted((e["chat_id"], e["message_id"]) for e in edits) == [(123, 101), (456, 102)]
    assert all(e["text"].startswith("✅ Создан:") and "Аня" in e["text"] and e["reply_markup"]["inline_keyboard"] == []
               for e in edits)
    no_public_bot.assert_called_once()

    # A repeat and the second moderator: no second market, no second charge.
    press("create", draft, 123)
    press("create", draft, 456)
    assert Question.objects.filter(creator__in=[anya, boris]).count() == 1
    anya.refresh_from_db()
    boris.refresh_from_db()
    assert anya.balance == Decimal(900) and boris.balance == Decimal(1000)
    assert LedgerEntry.objects.filter(kind=LedgerEntry.Kind.CREATION).count() == 1
    assert sum("Рынок уже создан: Аня" in text for text in alerts(telegram)) == 2
    assert Event.objects.filter(name=FEED_DRAFT_CREATED).count() == 1


def test_create_goes_through_the_check_before_publication(settings, telegram, draft, anya, no_public_bot):
    settings.PREMODERATION_ENABLED = True
    press("create", draft, 123)
    draft.refresh_from_db()
    assert draft.question.publication_state == "pending"
    assert not no_public_bot.called
    assert "после проверки" in alerts(telegram)[-1]


def test_without_an_account_nothing_happens(telegram, draft):
    press("create", draft, 456)
    draft.refresh_from_db()
    assert draft.question is None and Question.objects.count() == 0
    assert "нет аккаунта" in alerts(telegram)[-1]


def test_without_coins_nothing_is_charged(telegram, draft, anya):
    Trader.objects.filter(pk=anya.pk).update(balance=Decimal(50))
    press("create", draft, 123)
    draft.refresh_from_db()
    anya.refresh_from_db()
    assert draft.question is None and anya.balance == Decimal(50) and Question.objects.count() == 0
    assert "не хватает" in alerts(telegram)[-1]
    assert not telegram.of("editMessageText")


def test_over_the_daily_limit_nothing_is_charged(telegram, draft, anya):
    for n in range(3):
        services.create_market(anya, title=f"Свой рынок номер {n} про погоду?", criteria="ДА — если так",
                               category="fun", closes_at=NOW + timedelta(days=2), resolves_at=NOW + timedelta(days=3))
    press("create", draft, 123)
    draft.refresh_from_db()
    anya.refresh_from_db()
    assert draft.question is None and anya.balance == Decimal(700)
    assert "Не больше 3" in alerts(telegram)[-1]


def test_an_expired_draft_is_not_created(telegram, draft, anya):
    later = NOW + timedelta(hours=49)
    with patch("django.utils.timezone.now", return_value=later):
        press("create", draft, 123)
    draft.refresh_from_db()
    anya.refresh_from_db()
    assert draft.question is None and anya.balance == Decimal(1000)
    assert alerts(telegram)[-1] == fd.ALERT_EXPIRED
    assert all(e["text"].startswith("Устарел:") for e in telegram.of("editMessageText"))


def test_skip_updates_every_preview(telegram, draft, anya, boris):
    press("skip", draft, 456)
    draft.refresh_from_db()
    assert draft.skipped_at == NOW and draft.skipped_by == boris
    assert Event.objects.filter(name=FEED_DRAFT_SKIPPED, trader=boris, props={"draft": draft.pk}).exists()
    edits = telegram.of("editMessageText")
    assert len(edits) == 2 and all(e["text"] == f"Пропущен: «{draft.title}»\nРешение: Борис." for e in edits)
    press("create", draft, 123)
    draft.refresh_from_db()
    anya.refresh_from_db()
    assert draft.question is None and anya.balance == Decimal(1000)
    assert "уже пропущен: Борис" in alerts(telegram)[-1]
    assert fd.deliver() == 0


def test_only_moderators_and_only_feed_drafts(telegram, draft, anya):
    Trader.objects.create(name="Чужой", pseudonym="Чужой", balance=Decimal(1000), telegram_chat_id=999)
    press("create", draft, 999)
    draft.refresh_from_db()
    assert draft.question is None
    bot.handle_update(callback("fd:create:nope", 123))
    assert alerts(telegram)[-1] == fd.ALERT_NOT_FOUND
    MarketDraft.objects.filter(pk=draft.pk).update(feed=False)
    press("create", draft, 123)
    assert alerts(telegram)[-1] == fd.ALERT_NOT_FOUND and Question.objects.count() == 0


# --- trends of the day (Google Trends RSS) ------------------------------------------------------

TRENDS_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0"><channel><title>Daily Search Trends</title>
<item><title>новый клип моргенштерна</title><ht:approx_traffic>50000+</ht:approx_traffic>
<pubDate>Fri, 20 Nov 2026 06:00:00 +0000</pubDate>
<ht:news_item><ht:news_item_title>Клип набрал 5 млн за ночь</ht:news_item_title>
<ht:news_item_url>https://music.example/video?utm_source=google</ht:news_item_url></ht:news_item>
<ht:news_item><ht:news_item_title>Фанаты  ждут
 продолжения</ht:news_item_title>
<ht:news_item_url>https://music.example/second</ht:news_item_url></ht:news_item>
<ht:news_item><ht:news_item_title>Третий заголовок</ht:news_item_title>
<ht:news_item_url>https://music.example/third</ht:news_item_url></ht:news_item></item>
<item><title>   </title></item>
<item><title>финал лиги чемпионов</title><ht:approx_traffic>10000+</ht:approx_traffic></item>
</channel></rss>""".encode()


def page(body: bytes, status: int = 200):
    response = MagicMock(status_code=status)
    response.__enter__.return_value = response
    response.iter_content.return_value = [body]
    return patch("market.feed_drafts.requests.get", return_value=response)


@pytest.fixture
def trends_on(settings):
    settings.FEED_DRAFTS_TRENDS_URL = "https://trends.example/rss?geo=RU"


def test_trends_go_to_the_model_as_ranked_articles(trends_on, monkeypatch):
    monkeypatch.setattr(news, "collect", lambda now: [])
    with page(TRENDS_RSS) as get:
        count, post = run(message([item(0, question="Выстрелит ли новый трек Моргенштерна?")]))
    assert count == 1 and get.call_args.args[0] == "https://trends.example/rss?geo=RU"
    [story] = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])["stories"]
    assert story["origin"] == "trends" and story["title"] == "Клип набрал 5 млн за ночь"
    assert "50000+" in story["summary"] and "моргенштерна" in story["summary"]
    assert story["published"] == "2026-11-20T06:00:00+00:00"
    assert last_run().props["trends"] == 2 and last_run().props["selected"] == {"trends": 1}
    [draft] = drafts()
    assert draft.news_url == "https://music.example/video"
    assert draft.news_interest["total"] == story["interest"]
    assert "В Google Trends с 20.11 09:00" in fd.preview(draft)


@pytest.mark.parametrize("trouble", [
    lambda: patch("market.feed_drafts.requests.get", side_effect=requests.Timeout("t")),
    lambda: page(b"", status=503),
    lambda: page(b"<rss><channel><item><title>oops"),
    lambda: page(b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa">]><rss><item><title>&a;</title></item></rss>'),
    lambda: page(b"<rss>" + b" " * 1_000_001 + b"</rss>"),
])
def test_no_trends_still_asks_the_model(trends_on, trouble):
    with trouble():
        count, post = run(message([item(0)]))
    assert count == 1 and post.call_count == 1
    assert last_run().props["selected"] == {"rss": 6}
    assert last_run().props["trends"] == 0


def test_no_trends_url_means_no_fetch(settings):
    settings.FEED_DRAFTS_TRENDS_URL = ""
    with patch("market.feed_drafts.requests.get") as get:
        run(message([item(0)]))
    assert not get.called


def test_trends_are_capped(trends_on):
    items = "".join(f"""<item><title>тренд {i}</title><pubDate>2026-11-20T09:00:00+03:00</pubDate>
        <ht:news_item><ht:news_item_title>Интересный заголовок {i}</ht:news_item_title>
        <ht:news_item_url>https://news.example/{i}</ht:news_item_url></ht:news_item></item>""" for i in range(40))
    with page(f'<rss xmlns:ht="https://trends.google.com/trending/rss"><channel>{items}</channel></rss>'.encode()):
        assert len(news_inputs.trends(NOW)) == news_inputs.TRENDS_MAX


# --- YouTube trending ---------------------------------------------------------------------------

KEY = "AIza-SECRET-KEY"
VIDEO_URL = "https://www.youtube.com/watch?v=abcDEF12345"


def youtube_items():
    return {"items": [
        {"id": "abcDEF12345", "snippet": {"title": "Stray Kids  \"Irreplaceable\" M/V", "channelTitle": "JYP",
                                          "publishedAt": "2026-11-19T09:00:00Z", "categoryId": "10"},
         "statistics": {"viewCount": "10657919"}},
        {"id": "../../evil", "snippet": {"title": "bad id"}, "statistics": {"viewCount": "1"}},
        {"id": "zzzZZZ00000", "snippet": {"title": "Без просмотров", "categoryId": "999"}},
        {"id": "yyyYYY11111", "snippet": {"title": ""}},
        "junk",
    ]}


def api(payload=None, status=200, error=None):
    response = MagicMock(status_code=status)
    response.json.return_value = payload if payload is not None else youtube_items()
    response.raise_for_status.side_effect = None if status == 200 else requests.HTTPError(f"403 for url ...key={KEY}")
    return patch("market.feed_drafts.requests.get", return_value=response, side_effect=error)


@pytest.fixture
def youtube_on(settings):
    settings.YOUTUBE_API_KEY = KEY


def test_youtube_trending_goes_to_the_model_and_its_video_may_be_the_source(youtube_on):
    by_views = item(4, article=1, question="Наберёт ли клип Stray Kids 25 млн просмотров к 26 ноября?", source=VIDEO_URL)
    with api() as get:
        count, post = run(message([by_views], cited=[]))
    params = get.call_args.kwargs["params"]
    assert get.call_args.args[0] == news_inputs.YOUTUBE_URL
    assert params["chart"] == "mostPopular" and params["regionCode"] == "RU" and params["key"] == KEY
    data = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])
    [video] = [s for s in data["stories"] if s["origin"] == "youtube"]
    assert video["views"] == 10657919 and video["video_url"] == VIDEO_URL
    assert video["published"] == "2026-11-19T09:00:00+00:00"
    assert video["title"] == 'Stray Kids "Irreplaceable" M/V' and "JYP" in video["summary"]
    assert video["interest"] == drafts()[0].news_interest["total"]
    assert "Видео на YouTube от" in fd.preview(drafts()[0])
    assert count == 1 and drafts()[0].source_url == VIDEO_URL and drafts()[0].ai_source == "youtube.com"
    assert last_run().props["youtube"] == 1
    assert KEY not in post.call_args.kwargs["json"]["messages"][1]["content"]


def test_a_youtube_link_we_did_not_give_is_not_a_source(youtube_on):
    made_up = item(4, source="https://www.youtube.com/watch?v=madeUp99999")
    with api():
        count, _ = run(message([made_up], cited=[]))
    assert count == 0


@pytest.mark.parametrize("trouble", [
    {"status": 403}, {"error": requests.ConnectionError(f"https://x/?key={KEY}")},
    {"payload": {"error": "quota"}}, {"payload": {"items": "many"}},
])
def test_no_youtube_still_asks_the_model_and_never_logs_the_key(youtube_on, trouble, caplog):
    with api(**trouble):
        count, post = run(message([item(0)]))
    assert count == 1
    assert last_run().props["youtube"] == 0 and last_run().props["selected"] == {"rss": 6}
    assert KEY not in caplog.text


def test_no_key_means_no_youtube_request(settings):
    settings.YOUTUBE_API_KEY = ""
    with patch("market.feed_drafts.requests.get") as get:
        run(message([item(0)]))
    assert not get.called


def test_the_model_is_told_about_live_drafts_too():
    run(message([item(0)]))
    _, post = run(message([item(1, article=1)]), now=NOW + timedelta(days=1))
    data = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])
    assert TITLES[0][0] in data["open_markets"]


def test_the_prompt_asks_for_variety_and_grounding():
    _, post = run(message([]))
    system = post.call_args.kwargs["json"]["messages"][0]["content"]
    assert "максимум 2 на категорию" in system and "блогеры и мемы" in system
    assert "Не больше одного вопроса каждого типа" in system and "про чарты" in system
    assert "1–3 дня" in system and "video_url" in system and "open_markets" in system


def test_a_repeated_format_is_filtered_separately_from_duplicate_titles(monkeypatch):
    monkeypatch.setattr(news, "collect", lambda now: [
        news.Story("Подробности о " + name, "", url(i), now - timedelta(minutes=i))
        for i, name in enumerate(["Глент", "Роблокс", "Северсталь", "Металлург"])])
    views_a = item(0, question="Наберёт ли клип Глента 20 млн просмотров к вечеру воскресенья?")
    views_b = item(1, question="Наберёт ли ролик про Роблокс 3 млн просмотров к вечеру воскресенья?")
    match_a = item(2, question="Победит ли СКА «Северсталь» в матче КХЛ 20 декабря?", category="sport")
    match_b = item(3, question="Победит ли «Металлург» «Автомобилист» в матче КХЛ 20 декабря?", category="sport")
    count, _ = run(message([views_a, views_b, match_a, match_b]))
    assert count == 3 and last_run().props["dropped"] == {"format": 1}


def test_the_same_event_in_other_words_is_still_a_duplicate():
    first = item(1, question="Победит ли «Спартак» «Реал Сосьедад» 19 декабря?")
    again = item(1, question="Обыграет ли «Спартак» «Реал Сосьедад» с разницей в 2 мяча?")
    count, _ = run(message([first, again]))
    assert count == 1 and last_run().props["dropped"] == {"similar": 1}


# --- drafts on demand (manage.py feed_drafts_now) ------------------------------------------------

def test_drafts_now_keep_the_wanted_number_and_ask_for_a_few_more():
    with http(message([item(i) for i in range(6)])) as post:
        out = StringIO()
        call_command("feed_drafts_now", "--count", "3", stdout=out)
    assert len(drafts()) == 3 and "Черновиков: 3" in out.getvalue()
    assert "Число вариантов — до 6" in post.call_args.kwargs["json"]["messages"][0]["content"]
    assert all(d.news_interest and d.news_url for d in drafts())
    manual = Event.objects.get(name=fd.MANUAL_EVENT)
    assert manual.props == {"result": "ok", "wanted": 3, "offered": 3, "dropped": {"limit": 3},
                            "trends": 0, "youtube": 0, "rss": 6, "eligible": 6, "shortlist": 6,
                            "proposed": 6, "selected": {"rss": 6}}


def test_drafts_now_do_not_block_the_daily_request():
    with http(message([item(0)])):
        call_command("feed_drafts_now", "--count", "1", stdout=StringIO())
    count, post = run(message([item(1, article=1)]))
    assert count == 1 and post.call_count == 1


@pytest.mark.parametrize("count", ["0", "21"])
def test_drafts_now_count_is_bounded(count):
    with http(message([item(0)])) as post, pytest.raises(CommandError):
        call_command("feed_drafts_now", "--count", count, stdout=StringIO())
    assert not post.called


def test_drafts_now_when_off_or_broken(settings):
    with http(message([], content="не JSON")), pytest.raises(CommandError, match="годного ответа"):
        call_command("feed_drafts_now", stdout=StringIO())
    settings.FEED_DRAFTS_ENABLED = False
    with http(message([item(0)])) as post, pytest.raises(CommandError, match="выключены"):
        call_command("feed_drafts_now", stdout=StringIO())
    assert not post.called


def test_drafts_have_their_own_long_timeout(settings):
    settings.FEED_DRAFTS_TIMEOUT = 180
    _, post = run(message([item(0)]))
    assert post.call_args.kwargs["timeout"] == (5, 180)
