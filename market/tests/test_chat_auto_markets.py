import json
from datetime import timedelta
from unittest.mock import Mock, patch

import pytest
from django.utils import timezone

from market import bot_chats, chat_auto_markets as auto, resolution
from market.access import visible_questions
from market.models import ChatMarketMessage, Group, GroupMembership, Question, Trader

pytestmark = pytest.mark.django_db


@pytest.fixture
def config(settings, monkeypatch):
    settings.CHAT_AUTO_MARKETS_ENABLED = True
    settings.PREMODERATION_ENABLED = True
    settings.LLM_API_KEY = "test-key"
    settings.CHAT_AUTO_MARKETS_HOUR = 0
    settings.CHAT_AUTO_MARKETS_MIN_MESSAGES = 3
    settings.CHAT_AUTO_MARKETS_MAX_STORED = 4
    now = timezone.now().replace(microsecond=0)
    monkeypatch.setattr(timezone, "now", lambda: now)
    data = {"market": {"question": "Победит ли NAVI в ближайшем матче CS2?",
                       "rules": "ДА — если NAVI выиграет матч.\nНЕТ — если проиграет или матч отменят.\nЧем подтвердить: официальный протокол.",
                       "category": "games",
                       "closes_at": (now + timedelta(days=1)).astimezone(auto.MSK).strftime("%Y-%m-%dT%H:%M"),
                       "resolves_at": (now + timedelta(days=2)).astimezone(auto.MSK).strftime("%Y-%m-%dT%H:%M")}}
    model = Mock(return_value=data)
    monkeypatch.setattr(auto, "ask_model", model)
    return now, model


def group(chat_id, code):
    return Group.objects.create(name="Приватный чат", kind="chat", telegram_chat_id=chat_id, code=code, bot_active=True)


def message(chat, i, now, text=None, **extra):
    return {"chat": {"id": chat.telegram_chat_id, "type": "supergroup"}, "from": {"id": 123, "first_name": "Private Name"},
            "message_id": i, "date": int(now.timestamp()), "text": text or f"NAVI и Vitality обсуждают матч номер {i}", **extra}


def seed(chat, now, start=1):
    for i in range(start, start+3):
        assert auto.observe_message(message(chat, i, now), now)


def test_opt_in_and_message_filters(config):
    now, _ = config
    chat = group(-100, "chat1")
    assert not auto.observe_message(message(chat, 1, now), now)
    auto.set_enabled(chat.pk, True, now=now)
    assert not auto.observe_message(message(chat, 2, now-timedelta(seconds=1)), now)
    assert not auto.observe_message(message(chat, 3, now, "Пароль моего аккаунта secret"), now)
    assert not auto.observe_message(message(chat, 4, now, "Вот мой контакт @person"), now)
    assert not auto.observe_message(message(chat, 5, now, "/settings"), now)
    assert not auto.observe_message(message(chat, 6, now, forward_origin={"type": "user"}), now)
    for i in range(10, 16):
        auto.observe_message(message(chat, i, now), now)
    assert ChatMarketMessage.objects.filter(group=chat).count() == 4
    assert not auto.observe_message(message(chat, 15, now), now)
    auto.set_enabled(chat.pk, False)
    assert not ChatMarketMessage.objects.exists()
    assert not auto.observe_message(message(chat, 18, now), now)


def test_daily_generation_is_private_and_never_charges_users(config):
    now, model = config
    a = group(-101, "a")
    b = group(-102, "b")
    trader = Trader.objects.create(name="Тест", pseudonym="Тест", balance=100)
    GroupMembership.objects.create(group=a, trader=trader, status="active")
    auto.set_enabled(a.pk, True, now=now)
    auto.set_enabled(b.pk, True, now=now)
    seed(a, now, 10)
    seed(b, now, 20)
    assert auto.tick(now) == 2
    assert model.call_count == 2
    assert all("Private Name" not in repr(c) for c in model.call_args_list)
    assert "номер 20" not in repr(model.call_args_list[0])
    assert "номер 10" not in repr(model.call_args_list[1])
    q = Question.objects.get(group=a)
    assert q.source_type == Question.Source.CHAT_AUTO
    assert q.creator is None and q.subsidy == 40
    assert q.publication_state == "pending" and q.background_check == ""
    assert not visible_questions().exists()
    Question.objects.filter(source_type=Question.Source.CHAT_AUTO).update(publication_state="approved")
    assert list(visible_questions(trader)) == [Question.objects.get(pk=q.pk)]
    trader.refresh_from_db()
    assert trader.balance == 100
    seed(a, now, 30)
    assert auto.tick(now) == 0
    assert model.call_count == 2


def test_disable_after_claim_prevents_generation(config):
    now, model = config
    chat = group(-103, "c")
    auto.set_enabled(chat.pk, True, now=now)
    seed(chat, now)
    def turn_off(*args):
        auto.set_enabled(chat.pk, False)
        return model.return_value
    model.side_effect = turn_off
    assert auto.tick(now) == 0 and not Question.objects.exists()
    assert not ChatMarketMessage.objects.exists()


def test_expired_data_and_insufficient_messages(config):
    now, model = config
    chat = group(-104, "d")
    auto.set_enabled(chat.pk, True, now=now-timedelta(days=2))
    ChatMarketMessage.objects.create(group=chat, message_id=1, text="old enough to delete", received_at=now-timedelta(hours=25))
    auto.observe_message(message(chat, 2, now), now)
    assert auto.tick(now) == 0
    assert ChatMarketMessage.objects.count() == 1
    model.assert_not_called()


def test_generated_market_closes_and_unresolved_timeout(config, settings):
    now, _ = config
    chat = group(-105, "e")
    auto.set_enabled(chat.pk, True, now=now)
    seed(chat, now)
    auto.tick(now)
    q = Question.objects.get()
    Question.objects.filter(pk=q.pk).update(publication_state="approved")
    resolution.tick(now=q.deadline+timedelta(seconds=1))
    q.refresh_from_db()
    assert q.status == "closed"
    resolution.tick(now=q.resolves_at+timedelta(hours=settings.RESOLUTION_TIMEOUT_HOURS, seconds=1))
    q.refresh_from_db()
    assert q.status == "annulled"


def test_bot_settings_announce_then_opt_in(config):
    now, _ = config
    chat = group(-106, "f")
    callback = {"id": "test", "data": f"chat:{chat.pk}:auto", "message": {"chat": {"id": chat.telegram_chat_id}, "message_id": 1}, "from": {"id": 123}}
    with patch("market.chats.is_admin", return_value=False), patch("market.telegram.api") as api:
        bot_chats.handle_callback(callback)
        assert not Group.objects.get(pk=chat.pk).auto_markets_since
    with patch("market.chats.is_admin", return_value=True), patch("market.telegram.api", return_value={"message_id": 1}) as api:
        bot_chats.handle_callback(callback)
        assert Group.objects.get(pk=chat.pk).auto_markets_since
        assert api.call_args_list[0].args[0] == "sendMessage"
        assert "24 часа" in api.call_args_list[0].kwargs["text"]
        bot_chats.handle_callback(callback)
        assert not Group.objects.get(pk=chat.pk).auto_markets_since


def test_no_market_on_model_failure(config):
    now, model = config
    chat = group(-107, "g")
    auto.set_enabled(chat.pk, True, now=now)
    seed(chat, now)
    model.return_value = {"market": None}
    assert auto.tick(now) == 0
    assert auto.tick(now) == 0
    assert model.call_count == 1


def test_unrelated_tournament_is_not_created(config):
    now, model = config
    chat = group(-108, "h")
    auto.set_enabled(chat.pk, True, now=now)
    seed(chat, now)
    data = model.return_value
    data["market"]["question"] = "Победит ли MOUZ в турнире по Dota 2?"
    assert auto.tick(now) == 0
    assert not Question.objects.exists()
