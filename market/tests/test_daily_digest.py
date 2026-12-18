"""The team's daily numbers in the moderation bot. The bot is always mocked."""
from datetime import datetime, time, timedelta
from decimal import Decimal as D
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from market import daily_digest as digest, services
from market.events import log_event
from market.models import Event, Group, Question, Trader

pytestmark = pytest.mark.django_db
MSK = digest.MSK


@pytest.fixture(autouse=True)
def config(settings):
    settings.DAILY_DIGEST_ENABLED = True
    settings.MODERATION_BOT_TOKEN = "555:MODERATION-TEST"
    settings.TELEGRAM_BOT_TOKEN = "111:PUBLIC-TEST"
    settings.MODERATION_ADMIN_IDS = ("123", "456")
    settings.GIVEAWAY_ENDS_AT = ""  # the giveaway block has its own test


@pytest.fixture
def bot():
    with patch("market.moderation_bot.send") as send:
        yield send


_ids = iter(range(70_000, 99_999))


def person(name, *, days_ago=0, **kw):
    t = Trader.objects.create(name=name, pseudonym=name, balance=D(1000), telegram_chat_id=next(_ids), **kw)
    if days_ago:
        Trader.objects.filter(pk=t.pk).update(created_at=timezone.now() - timedelta(days=days_ago))
    return t


def opened(trader, start_param="", new=False):
    log_event(trader, "app_open", {"start_param": start_param, "new": new})


def today():
    return timezone.localtime(timezone.now(), MSK).date()


@pytest.mark.parametrize("param, kind", [
    ("", "direct"), (None, "direct"), ("ref_ab12", "invite"), ("ref_ab12-m5", "market"), ("ref_ab12-b7", "brag"),
    ("ch_xyz", "challenge"), ("chat_q1w2", "chat"), ("bc_dec-m3", "broadcast"), ("weird", "other"),
])
def test_where_a_newcomer_came_from(param, kind):
    assert digest.source(param) == kind


def test_the_days_numbers():
    anya = person("Аня", days_ago=3)
    returning = person("Старый", days_ago=2)
    friend1, friend2 = person("Друг 1", referred_by=anya), person("Друг 2", referred_by=anya)
    stranger = person("Сам")
    opened(friend1, "ref_abc", new=True)
    opened(friend2, "ref_abc-m5", new=True)
    opened(stranger, "", new=True)
    opened(returning, "chat_q1", new=False)
    opened(returning, "", new=False)
    author = person("Автор", days_ago=5)
    q = Question.objects.create(title="Снег?", resolution_criteria="c", kind=Question.Kind.LMSR, b=144, creator=author)
    services.buy(friend1, q, "yes", 10)
    services.buy(friend1, q, "no", 10)
    services.buy(returning, q, "yes", 10)
    chat = Group.objects.create(name="Чат", kind="chat", telegram_chat_id=-5, code="c5", bot_active=True)
    Question.objects.create(title="В чате?", resolution_criteria="c", kind=Question.Kind.LMSR, b=144, creator=anya,
                            group=chat)
    log_event(friend1, "share", {"what": "invite"})

    n = digest.numbers(today())
    assert n["new"] == 3
    assert n["sources"] == {"invite": 1, "market": 1, "direct": 1}
    assert n["visitors"] == 4 and n["returning"] == 1
    assert n["forecasters"] == 2 and n["forecasts"] == 3
    assert n["markets"] == 2 and n["markets_chat"] == 1 and n["chats_new"] == 1
    assert n["top_inviters"] == [(anya.display_name, 2)]
    assert n["shares"] == 1 and n["link_opens"] == 3

    body = digest.text(today(), partial=True)
    assert body.startswith(digest.title(today()) + " — пока неполная")
    assert "• Новых: 3 (накануне 0) — по приглашениям 1, по ссылкам на рынки 1, напрямую 1" in body
    assert f"• Пригласили больше всех: {anya.display_name} — 2" in body
    assert "Чатов с ботом: 1 (+1)" in body
    assert "Розыгрыш" not in body


def test_the_giveaway_block_shows_while_it_runs(settings):
    now = timezone.now()
    settings.GIVEAWAY_STARTS_AT = (now - timedelta(days=1)).isoformat()
    settings.GIVEAWAY_ENDS_AT = (now + timedelta(days=1)).isoformat()
    settings.GIVEAWAY_DRAW_AT = (now + timedelta(days=2)).isoformat()
    starter = person("Начал")
    author = person("Автор")
    q = Question.objects.create(title="Снег?", resolution_criteria="c", kind=Question.Kind.LMSR, b=144, creator=author)
    services.buy(starter, q, "yes", 10)
    body = digest.text(today())
    assert "Розыгрыш\n• Участвуют: 0, билетов: 0\n• Начали, но не дотянули до порога: 1" in body


def at(hour):
    return datetime.combine(today(), time(hour, 5), tzinfo=MSK)


def test_sent_once_a_day_after_nine_with_yesterdays_numbers(bot):
    assert digest.tick(at(8)) == 0 and not bot.called
    assert digest.tick(at(9)) == 2
    assert [c.args[0] for c in bot.call_args_list] == [123, 456]
    assert bot.call_args.args[1].startswith(digest.title(today() - timedelta(days=1)) + "\n")
    assert digest.tick(at(15)) == 0 and bot.call_count == 2
    assert Event.objects.get(name=digest.RUN_EVENT).props == {"day": (today() - timedelta(days=1)).isoformat(),
                                                              "sent": 2}


def test_one_admin_failing_does_not_stop_the_others(bot):
    from market.moderation_bot import ModerationTelegramError
    bot.side_effect = [ModerationTelegramError("nope"), {"message_id": 1}]
    assert digest.tick(at(10)) == 1 and bot.call_count == 2


@pytest.mark.parametrize("change", [{"DAILY_DIGEST_ENABLED": False}, {"MODERATION_ADMIN_IDS": ()},
                                    {"MODERATION_BOT_TOKEN": ""}])
def test_off_or_without_the_bot_nothing_is_sent(bot, settings, change):
    for key, value in change.items():
        setattr(settings, key, value)
    assert digest.tick(at(10)) == 0 and not bot.called and not Event.objects.filter(name=digest.RUN_EVENT).exists()


def test_command_prints_and_sends_by_hand(bot):
    out = StringIO()
    call_command("daily_digest", "--today", stdout=out)
    assert "пока неполная" in out.getvalue() and not bot.called
    out = StringIO()
    call_command("daily_digest", "--send", stdout=out)
    assert digest.title(today() - timedelta(days=1)) in out.getvalue() and "Отправлено админам: 2." in out.getvalue()
    # A hand-sent digest does not replace the daily one.
    assert not Event.objects.filter(name=digest.RUN_EVENT).exists()
    with pytest.raises(CommandError):
        call_command("daily_digest", "--day", "18.12.2026")


def test_premoderation_loop_runs_the_digest(bot):
    with patch("market.management.commands.run_premoderation.close_old_connections"), \
         patch("market.daily_digest.tick", return_value=2) as tick:
        out = StringIO()
        call_command("run_premoderation", "--once", stdout=out)
    assert tick.called and "digest: 2" in out.getvalue()
