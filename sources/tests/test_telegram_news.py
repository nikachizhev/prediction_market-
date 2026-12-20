from datetime import datetime, timedelta, timezone
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import call_command

from market import feed_drafts, moderation_bot
from market.models import Event, MarketDraft, ModerationBotState, ModerationContact, Question
from sources import news, news_drafts, telegram_news
from sources.models import TelegramNewsPost
from sources.tests.test_news import ARTICLE, PROOF, STORY, TITLE, proposal, reply, rss

pytestmark = pytest.mark.django_db
NOW = datetime(2026, 12, 19, 9, tzinfo=timezone.utc)
STAMP = int(NOW.timestamp()) - 3600
CHANNEL, SECOND = -1001234567890, -1009876543210
POST_URL = "https://t.me/portal_games/42"


@pytest.fixture(autouse=True)
def config(settings):
    settings.MODERATION_ADMIN_IDS = ("123",)
    settings.MODERATION_BOT_TOKEN = "test-moderation"
    settings.NEWS_TELEGRAM_CHANNEL_IDS = {CHANNEL, SECOND}
    settings.NEWS_TELEGRAM_AI_CHANNEL_IDS = {CHANNEL}
    settings.FEED_DRAFTS_ENABLED = True
    settings.AI_RESOLVE_API_KEY = "test"
    settings.AI_RESOLVE_MODEL = "test"
    with patch("django.utils.timezone.now", return_value=NOW):
        yield


def channel(channel_id=CHANNEL, username="Portal_Games"):
    return {"type": "channel", "id": channel_id, "username": username}


def post(**changes):
    return {"chat": channel(), "message_id": 42, "date": STAMP, "text": TITLE, **changes}


def forward(user=123, **changes):
    origin = {"type": "channel", "chat": channel(), "date": STAMP, "message_id": 42}
    return {"chat": {"type": "private", "id": user}, "from": {"id": user}, "message_id": 99,
            "date": STAMP + 1800, "text": TITLE, "forward_origin": origin, **changes}


def command(*args):
    result = StringIO()
    call_command("sync_news", *args, stdout=result)
    return result.getvalue()


def test_poller_accepts_captions_preserves_offset_and_never_responds_in_channel():
    msg = post(text=None, caption=f"🎮 {TITLE}\n\nИгроки выбирают победителя.\nПодписаться @Portal_Games")
    update = {"update_id": 52, "channel_post": msg}
    def api(method, **kwargs):
        if method == "getWebhookInfo":
            return {}
        assert method == "getUpdates"
        assert set(kwargs["allowed_updates"]) >= {"message", "callback_query", "channel_post", "edited_channel_post"}
        return [update]
    with patch.object(moderation_bot, "api", side_effect=api), patch.object(moderation_bot, "flush_notifications"):
        for _ in range(2):
            call_command("run_moderation_bot", once=True, stdout=StringIO())
    assert ModerationBotState.objects.get().offset == 53
    assert not ModerationContact.objects.exists()
    [item] = telegram_news.collect(NOW)
    assert item.url == POST_URL and item.publisher == "@portal_games"
    assert item.title == TITLE and item.summary == "Игроки выбирают победителя."
    assert item.published == NOW - timedelta(hours=1)
    assert item.can_generate


@pytest.mark.parametrize("changes", [
    {"chat": channel(-1009999999999)}, {"chat": channel(username=None)}, {"chat": channel(username="../path")},
    {"chat": {**channel(), "type": "supergroup"}}, {"chat": {**channel(), "has_protected_content": True}},
    {"date": STAMP - 23 * 3600}, {"date": STAMP + 3601}, {"date": 10**40}, {"date": True},
    {"message_id": 0}, {"message_id": False}, {"has_protected_content": True}, {"is_paid_post": True},
    {"paid_media": {"star_count": 1}}, {"forward_origin": {"type": "channel", "chat": channel(SECOND)}},
    {"text": "Рекламная акция в Telegram"}, {"text": "⚡ Дайджест дня о музыке"}, {"text": "Госпитализация игрока"},
    {"text": TITLE + " " * 1200 + " erid:123"}, {"text": TITLE + "\n#рек\u200bлама"},
    {"entities": [{"type": "phone_number"}]}, {"entities": [{"type": "text_mention"}]},
    {"caption_entities": [{"type": "text_link", "url": "https://ads.example/?erid=abc"}]},
    {"text": TITLE + "\nКод скидки, промо-код бонуса"}, {"text": None}, {"text": "Коротко"},
    {"text": "https://t.me/another/123"}, {"text": "A" * 4097},
])
def test_non_news_never_enters_inbox(changes):
    moderation_bot.handle_update({"channel_post": post(**changes)})
    assert not TelegramNewsPost.objects.exists()


def test_only_private_moderator_forwards_with_a_public_origin_are_ingested():
    with patch.object(moderation_bot, "send") as send:
        for msg in [forward(789), forward(chat={"type": "group", "id": -1}),
                    forward(forward_origin={"type": "hidden_user"}), forward(has_protected_content=True)]:
            moderation_bot.handle_update({"message": msg})
        assert not TelegramNewsPost.objects.exists()
        msg = forward()
        moderation_bot.handle_update({"message": msg})
        assert "принят" in send.call_args.args[1]
        moderation_bot.handle_update({"message": msg})
        assert "уже обработан" in send.call_args.args[1]
    [story] = telegram_news.collect(NOW)
    assert story.url == POST_URL and story.published.timestamp() == STAMP
    assert TelegramNewsPost.objects.get().channel_id == CHANNEL
    assert not Event.objects.exists()


def test_unlisted_channel_discovery_never_stores_post_or_echoes_text(settings):
    settings.NEWS_TELEGRAM_CHANNEL_IDS = set()
    with patch.object(moderation_bot, "send") as send:
        moderation_bot.handle_update({"message": forward()})
    assert str(CHANNEL) in send.call_args.args[1] and TITLE not in send.call_args.args[1]
    assert not TelegramNewsPost.objects.exists()


def test_edited_post_replaces_original_and_advertising_edit_removes_it():
    moderation_bot.handle_update({"channel_post": post()})
    title = "Объявлены участники голосования Steam"
    moderation_bot.handle_update({"edited_channel_post": post(text=title, edit_date=STAMP + 4)})
    moderation_bot.handle_update({"edited_channel_post": post(edit_date=STAMP + 1)})
    assert [s.title for s in telegram_news.collect(NOW)] == [title]
    moderation_bot.handle_update({"edited_channel_post": post(text=TITLE + "\nРеклама", edit_date=STAMP + 6)})
    telegram_news.receive(forward(), forwarded=True)
    assert not telegram_news.collect(NOW, preview=True)
    assert not TelegramNewsPost.objects.exclude(title="", summary="").exists()


def test_public_to_private_and_bot_removal_drop_the_channel():
    telegram_news.receive(post())
    moderation_bot.handle_update({"edited_channel_post": post(chat=channel(username=None))})
    assert not TelegramNewsPost.objects.exists()
    telegram_news.receive(post())
    moderation_bot.handle_update({"my_chat_member": {"chat": channel(), "new_chat_member": {"status": "kicked"}}})
    assert not TelegramNewsPost.objects.exists()


def test_no_ai_without_both_permissions_even_when_status_changes(settings):
    settings.NEWS_TELEGRAM_AI_CHANNEL_IDS = set()
    telegram_news.receive(post())
    settings.NEWS_TELEGRAM_AI_CHANNEL_IDS = {CHANNEL}
    telegram_news.receive(post(edit_date=STAMP + 4), edited=True)
    [preview] = telegram_news.collect(NOW, preview=True)
    assert not preview.can_generate and not telegram_news.collect(NOW)
    with patch.object(feed_drafts, "send_request") as ask:
        assert news_drafts.generate([preview])["offered"] == 0
        ask.assert_not_called()
    with pytest.raises(ValueError):
        news_drafts.request_body([preview], NOW, 1)
    telegram_news.receive(post(message_id=55))
    [current] = telegram_news.collect(NOW)
    assert current.can_generate
    settings.NEWS_TELEGRAM_AI_CHANNEL_IDS = set()
    assert not current.can_generate and not telegram_news.collect(NOW)
    telegram_news.purge(NOW)
    settings.NEWS_TELEGRAM_AI_CHANNEL_IDS = {CHANNEL}
    assert not telegram_news.collect(NOW)
    settings.NEWS_TELEGRAM_CHANNEL_IDS = set()
    assert not telegram_news.collect(NOW, preview=True)
    telegram_news.purge(NOW)
    assert not TelegramNewsPost.objects.exists()


def test_preview_is_read_only_moderation_only_and_no_external_requests():
    telegram_news.receive(post(chat=channel(SECOND, "preview_only")))
    with patch.object(news, "fetch") as fetch, patch.object(feed_drafts, "send_request") as ask:
        preview = command("--preview", "--source", "telegram", "--with-history")
        assert "@preview_only" in preview and "[без ИИ]" in preview and "Интрига 25/25" in preview
        with patch.object(moderation_bot, "render") as render:
            moderation_bot.handle_update({"message": {"chat": {"type": "private", "id": 123},
                                                      "from": {"id": 123}, "text": "/news"}})
            assert "https://t.me/preview_only/42" in render.call_args.args[1]
        assert not Event.objects.exists() and not MarketDraft.objects.exists()
        command("--source", "telegram")
        fetch.assert_not_called()
        ask.assert_not_called()
    assert not telegram_news.collect(NOW + timedelta(hours=23), preview=True)
    telegram_news.purge(NOW + timedelta(hours=23))
    assert not TelegramNewsPost.objects.exists()


def test_telegram_draft_uses_original_link_and_existing_moderation_pipeline_once():
    telegram_news.receive(post())
    with patch.object(feed_drafts, "send_request", return_value=reply(proposal())) as ask:
        command("--source", "telegram")
        command("--source", "telegram")
        ask.assert_called_once()
    draft = MarketDraft.objects.get()
    assert draft.news_headline == TITLE and draft.news_url == POST_URL
    assert draft.source_url == PROOF and draft.news_published_at.timestamp() == STAMP
    assert draft.news_interest["intrigue"] == 25
    assert POST_URL in feed_drafts.preview(draft)
    assert not Question.objects.exists()
    assert POST_URL not in telegram_news.preview_text()


def test_post_edited_while_model_works_is_not_offered():
    telegram_news.receive(post())
    def change_during_request(payload):
        telegram_news.receive(post(text="Перенос голосования в Steam", edit_date=STAMP + 6), edited=True)
        return reply(proposal())
    with patch.object(feed_drafts, "send_request", side_effect=change_during_request):
        command("--source", "telegram")
    assert Event.objects.get(name="news_drafts_request").props["dropped"] == {"changed": 1}
    assert not MarketDraft.objects.exists()


def test_bot_removal_between_collection_and_generation_does_not_send_a_stale_post():
    telegram_news.receive(post())
    stories = telegram_news.collect(NOW)
    moderation_bot.handle_update({"my_chat_member": {"chat": channel(), "new_chat_member": {"status": "left"}}})
    with patch.object(feed_drafts, "send_request") as ask:
        assert news_drafts.generate(stories)["shortlist"] == 0
        ask.assert_not_called()


def test_telegram_cannot_be_its_own_settlement_source():
    telegram_news.receive(post())
    response = reply(proposal(source=POST_URL))
    response["annotations"][0]["url_citation"]["url"] = POST_URL
    with patch.object(feed_drafts, "send_request", return_value=response):
        stats = news_drafts.generate(telegram_news.collect(NOW))
    assert stats["dropped"] == {"source": 1}
    assert not MarketDraft.objects.exists()


def test_two_channels_can_each_supply_a_draft_in_one_batch(settings):
    settings.NEWS_TELEGRAM_AI_CHANNEL_IDS = {CHANNEL, SECOND}
    telegram_news.receive(post())
    telegram_news.receive(post(chat=channel(SECOND, "Music_News"), text="Презентация альбома группы Aurora"))
    stories = telegram_news.collect(NOW)
    assert news.shortlist(stories, now=NOW)[0].url == POST_URL
    response = reply(proposal(), proposal(article=2, question="Возглавит ли Aurora чарт альбомов?", category="fun"))
    with patch.object(feed_drafts, "send_request", return_value=response) as ask:
        assert news_drafts.generate(stories)["offered"] == 2
        ask.assert_called_once()
        assert str(CHANNEL) not in str(ask.call_args) and str(SECOND) not in str(ask.call_args)
    assert set(MarketDraft.objects.values_list("news_url", flat=True)) == {POST_URL, "https://t.me/music_news/42"}


def test_telegram_and_rss_share_one_request_and_do_not_repeat_a_single_story():
    telegram_news.receive(post())
    with patch.object(news, "collect", return_value=[STORY]), \
            patch.object(feed_drafts, "send_request", return_value=reply(proposal())) as ask:
        command()
        ask.assert_called_once()
    draft = MarketDraft.objects.get()
    assert draft.news_url == POST_URL and draft.news_interest["momentum"] == 19


def test_telegram_news_menu_is_admin_only():
    telegram_news.receive(post())
    callback = {"id": "test", "data": "mb:news", "from": {"id": 123},
                "message": {"chat": {"type": "private", "id": 123}, "message_id": 321}}
    with patch.object(moderation_bot, "render") as render, patch.object(moderation_bot, "api"):
        moderation_bot.handle_update({"callback_query": {**callback, "from": {"id": 999}}})
        render.assert_not_called()
        moderation_bot.handle_update({"callback_query": callback})
        assert POST_URL in render.call_args.args[1] and render.call_args.kwargs["message_id"] == 321


def test_distinct_channel_limits_and_cross_source_coverage():
    telegram_news.receive(post())
    telegram_news.receive(post(chat=channel(SECOND, "music_channel"), text="Стартует конкурс новых песен"))
    stories = telegram_news.collect(NOW, preview=True)
    output = news.shortlist([STORY, *stories], now=NOW)
    assert len(output) == 2 and {s.publisher for s in output} == {"@portal_games", "@music_channel"}
    assert next(s for s in output if s.url == POST_URL).publishers == 2


def test_busy_channel_does_not_displace_others_and_edits_are_checked_in_bulk(settings, django_assert_num_queries):
    settings.NEWS_TELEGRAM_AI_CHANNEL_IDS = {CHANNEL, SECOND}
    for channel_id, username in [(CHANNEL, "portal_games"), (SECOND, "music_channel")]:
        for number in range(1, 4):
            telegram_news.receive(post(chat=channel(channel_id, username), message_id=number))
    with patch.object(telegram_news, "_MAX_PER_CHANNEL", 2), django_assert_num_queries(1):
        stories = telegram_news.collect(NOW)
    assert {s.url for s in stories} == {f"https://t.me/{user}/{number}"
                                       for user in ("portal_games", "music_channel") for number in (2, 3)}
    telegram_news.receive(post(message_id=3, text="Победители голосования в Steam"), edited=True)
    with django_assert_num_queries(1):
        assert telegram_news.changed_urls(stories) == {"https://t.me/portal_games/3"}


def test_rss_only_preview_does_not_read_telegram_or_database(django_assert_num_queries):
    with patch.object(news, "collect", return_value=[STORY]), patch.object(telegram_news, "collect") as collect, \
            django_assert_num_queries(0):
        assert ARTICLE in command("--preview", "--source", "rss")
        collect.assert_not_called()


def test_preview_only_repost_cannot_displace_rss_or_leak_into_model():
    telegram_news.receive(post(chat=channel(SECOND, "private_preview"), text=TITLE + "\nЧужой текст."))
    with patch.object(news, "collect", return_value=[STORY]), \
            patch.object(feed_drafts, "send_request", return_value=reply(proposal())) as ask:
        command()
        assert "private_preview" not in str(ask.call_args) and "Чужой текст" not in str(ask.call_args)
    assert MarketDraft.objects.get().news_url == ARTICLE


@pytest.mark.parametrize("url", [POST_URL, "https://telegram.me/other/321", "https://portal_games.t.me/42"])
def test_rss_cannot_impersonate_an_authorised_telegram_channel(url):
    assert not news.parse_feed(rss(link=url), NOW)
    story = news.Story(TITLE, "", url, NOW)
    with patch.object(feed_drafts, "send_request") as ask:
        assert news_drafts.generate([story])["offered"] == 0
        ask.assert_not_called()
