"""Spec E12.6 (T51): one message to everyone through the bot outbox. Telegram is always mocked."""
from datetime import timedelta
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings

from market import bot_notifications as notices
from market import telegram
from market.events import BROADCAST_OPEN, BROADCAST_OPTOUT, BROADCAST_QUEUED, BROADCAST_SENT
from market.miniapp_auth import broadcast_from_start_param
from market.models import BotMessage, Event, Group, Notification, Question, Trader
from market.telegram import TelegramError, handle_update
from market.tests.test_api import Api, bot_token  # noqa: F401 - fixture
from market.tests.test_notifications_phase2 import NOON, make, market

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("bot_settings")]


@pytest.fixture
def bot_settings():
    with override_settings(TELEGRAM_BOT_USERNAME="predbot", TELEGRAM_APP_NAME="app"):
        yield


@pytest.fixture
def send():
    with patch("market.telegram.send", return_value={"message_id": 1}) as mock:
        yield mock


@pytest.fixture
def api():
    with patch("market.telegram.api", return_value={}) as mock:
        yield mock


@pytest.fixture(autouse=True)
def no_sleep():
    """Pacing is checked through the mock; tests never wait for real."""
    with patch("market.bot_notifications.clock.sleep") as sleep:
        yield sleep


@pytest.fixture
def text_file(tmp_path):
    path = tmp_path / "text.txt"
    path.write_text("В ленте 12 новых рынков — загляни!\n", encoding="utf-8")
    return str(path)


def run(text_file, *args):
    out = StringIO()
    call_command("broadcast", "--text-file", text_file, *args, stdout=out)
    return out.getvalue()


def broadcasts(**kw):
    return BotMessage.objects.filter(kind="broadcast", **kw)


# --- the command -------------------------------------------------------------------------------

def test_queues_everyone_with_the_bot_once_per_name(text_file):
    anya, boris, _nobot = make("Аня", chat=1), make("Борис", chat=2), make("Без бота")
    out = run(text_file, "--name", "back-1")
    assert "в очереди 2 сообщения" in out
    assert set(broadcasts().values_list("key", flat=True)) == {f"broadcast:back-1:{anya.pk}",
                                                              f"broadcast:back-1:{boris.pk}"}
    message = broadcasts().get(trader=anya)
    assert message.text == "В ленте 12 новых рынков — загляни!" and message.question is None
    rows = message.payload["reply_markup"]["inline_keyboard"]
    assert rows == [[{"text": "Открыть ленту", "url": "https://t.me/predbot/app?startapp=bc_back-1"}],
                    [{"text": "Не присылать", "callback_data": "bcast:off"}]]
    # Bot only: nothing lands in the inbox.
    assert not Notification.objects.exists()
    # The same name again writes to nobody twice; a newcomer still gets it.
    vera = make("Вера", chat=3)
    out = run(text_file, "--name", "back-1")
    assert "в очереди 1 сообщение" in out and "уже было раньше: 2" in out
    assert broadcasts().count() == 3 and broadcasts().filter(trader=vera).exists()
    # A new name is a new broadcast.
    run(text_file, "--name", "back-2")
    assert broadcasts().count() == 6


def test_opted_out_and_quiet_mode_not_queued(text_file):
    make("Аня", chat=1)
    make("Отказ", chat=2, notify_prefs={"broadcast": False})
    make("Тихий", chat=3, notify_prefs={"quiet": True})
    # Other switches off do not matter.
    make("Без сдвигов", chat=4, notify_prefs={"moves": False, "broadcast": True})
    run(text_file, "--name", "x")
    assert set(broadcasts().values_list("trader__name", flat=True)) == {"Аня", "Без сдвигов"}


def test_queued_event_once_per_run_with_count(text_file):
    make("Аня", chat=1), make("Борис", chat=2)
    q = market()
    run(text_file, "--name", "x", "--market", str(q.pk))
    run(text_file, "--name", "x", "--market", str(q.pk))
    events = list(Event.objects.filter(name=BROADCAST_QUEUED).order_by("pk").values_list("props", flat=True))
    assert events == [{"name": "x", "queued": 2, "market": q.pk}, {"name": "x", "queued": 0, "market": q.pk}]


def test_dry_run_queues_nothing_and_prints_count(text_file):
    make("Аня", chat=1), make("Борис", chat=2), make("Отказ", chat=3, notify_prefs={"broadcast": False})
    out = run(text_file, "--name", "x", "--dry-run")
    assert "ушло бы 2 сообщения" in out
    assert not BotMessage.objects.exists() and not Event.objects.filter(name=BROADCAST_QUEUED).exists()


def test_only_queues_one_preview_that_does_not_use_up_the_real_one(text_file, send):
    anya, _boris = make("Аня", chat=1), make("Борис", chat=2)
    run(text_file, "--name", "x", "--only", "1")
    preview = broadcasts().get()
    assert preview.trader == anya and preview.key.startswith(f"broadcast-preview:x:{anya.pk}:")
    assert not Event.objects.filter(name=BROADCAST_QUEUED).exists()
    BotMessage.objects.update(send_after=NOON)
    notices.flush(NOON)
    assert send.call_count == 1
    # A preview is not counted as sent.
    assert not Event.objects.filter(name=BROADCAST_SENT).exists()
    # The real run still reaches the tester.
    run(text_file, "--name", "x")
    assert broadcasts().filter(key=f"broadcast:x:{anya.pk}").exists() and broadcasts().count() == 3


def test_only_unknown_or_opted_out_person_rejected(text_file):
    make("Отказ", chat=2, notify_prefs={"broadcast": False})
    with pytest.raises(CommandError):
        run(text_file, "--name", "x", "--only", "99")
    with pytest.raises(CommandError):
        run(text_file, "--name", "x", "--only", "2")
    assert not BotMessage.objects.exists()


@pytest.mark.parametrize("name", ["", "с-кириллицей", "under_score", "a:b", "x" * 33, "back-m12"])
def test_bad_name_rejected(text_file, name):
    make("Аня", chat=1)
    with pytest.raises(CommandError):
        run(text_file, "--name", name)
    assert not BotMessage.objects.exists()


def test_empty_or_missing_text_rejected(tmp_path):
    make("Аня", chat=1)
    empty = tmp_path / "empty.txt"
    empty.write_text("  \n", encoding="utf-8")
    for path in (str(empty), str(tmp_path / "missing.txt")):
        with pytest.raises(CommandError):
            run(path, "--name", "x")
    assert not BotMessage.objects.exists()


def test_market_button_leads_to_the_market(text_file):
    anya = make("Аня", chat=1)
    q = market()
    run(text_file, "--name", "x", "--market", str(q.pk))
    rows = broadcasts().get(trader=anya).payload["reply_markup"]["inline_keyboard"]
    assert rows[0] == [{"text": "Открыть рынок", "url": f"https://t.me/predbot/app?startapp=bc_x-m{q.pk}"}]


def test_market_must_be_an_open_public_feed_market(text_file):
    make("Аня", chat=1)
    group = Group.objects.create(name="Свои")
    chat = Group.objects.create(name="Чат", kind="chat", telegram_chat_id=-100)
    closed = market(status=Question.Status.CLOSED)
    past = market(deadline=NOON - timedelta(days=1))
    pending = market()
    Question.objects.filter(pk=pending.pk).update(publication_state="pending")
    private = market(group=group)
    in_chat = market(group=chat)
    option = market(parent=market())
    for bad in (closed, past, pending, private, in_chat, option):
        with pytest.raises(CommandError):
            run(text_file, "--name", "x", "--market", str(bad.pk))
    with pytest.raises(CommandError):
        run(text_file, "--name", "x", "--market", "999999")
    assert not BotMessage.objects.exists()


# --- sending -----------------------------------------------------------------------------------

def test_sent_event_and_daily_cap(text_file, send):
    anya, boris = make("Аня", chat=1), make("Борис", chat=2)
    for i in range(5):
        notices.enqueue(boris, "moves", f"m{i}", "А:", "б", now=NOON)
    notices.flush(NOON)
    run(text_file, "--name", "x")
    BotMessage.objects.filter(kind="broadcast").update(send_after=NOON)
    done = notices.flush(NOON)
    assert done["sent"] == 1 and done["skipped"] == 1
    assert broadcasts().get(trader=anya).status == "sent"
    # Boris already had 5 messages today: over the cap the broadcast is dropped.
    assert broadcasts().get(trader=boris).status == "skipped"
    assert list(Event.objects.filter(name=BROADCAST_SENT).values_list("trader", "props")) == [
        (anya.pk, {"name": "x"})]


def test_quiet_hours_postpone_broadcast(text_file, send):
    make("Аня", chat=1)
    run(text_file, "--name", "x")
    night = NOON.replace(hour=23, minute=30)
    BotMessage.objects.update(send_after=night)
    assert notices.flush(night)["postponed"] == 1 and not send.called
    assert broadcasts().get().send_after == (night + timedelta(days=1)).replace(hour=9, minute=0)


def test_opted_out_or_quiet_after_queueing_skipped(text_file, send):
    anya, boris = make("Аня", chat=1), make("Борис", chat=2)
    run(text_file, "--name", "x")
    BotMessage.objects.update(send_after=NOON)
    Trader.objects.filter(pk=anya.pk).update(notify_prefs={"broadcast": False})
    Trader.objects.filter(pk=boris.pk).update(notify_prefs={"quiet": True})
    assert notices.flush(NOON)["skipped"] == 2 and not send.called


def test_sends_are_paced_to_the_rate(text_file, send, no_sleep):
    for i in range(3):
        make(f"N{i}", chat=i + 1)
    run(text_file, "--name", "x")
    BotMessage.objects.update(send_after=NOON)
    with override_settings(BROADCAST_RATE=20):
        assert notices.flush(NOON)["sent"] == 3
    # Instant mocked sends: each one after the first waits out the rest of 1/20 s.
    assert no_sleep.call_count == 2
    assert all(0 < c.args[0] <= 0.05 for c in no_sleep.call_args_list)


def test_one_flush_sends_a_bounded_part_of_a_broadcast(text_file, send):
    for i in range(5):
        make(f"N{i}", chat=i + 1)
    other = make("Другой", chat=99, notify_prefs={"broadcast": False})
    run(text_file, "--name", "x")
    notices.enqueue(other, "results", "r", "Ты угадал! +5", "итог", now=NOON)
    BotMessage.objects.update(send_after=NOON)
    with override_settings(BROADCAST_RATE=2), patch.object(notices, "BROADCAST_FLUSH_SECONDS", 1):
        done = notices.flush(NOON)
        # Two broadcast messages and the other notice; the rest of the broadcast waits untouched.
        assert done["sent"] == 3 and BotMessage.objects.get(key="r").status == "sent"
        assert broadcasts(status="queued").count() == 3
        assert notices.flush(NOON + timedelta(minutes=1))["sent"] == 2
        assert notices.flush(NOON + timedelta(minutes=2))["sent"] == 1
    assert not broadcasts(status="queued").exists()


# --- 403 for every kind ------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["broadcast", "moves", "results"])
def test_403_fails_at_once_without_retries(send, kind):
    anya, boris = make("Аня", chat=1), make("Борис", chat=2)
    for who in (anya, boris):
        BotMessage.objects.create(trader=who, kind=kind, key=f"{kind}:{who.pk}", text="т", send_after=NOON)

    def blocked(chat_id, text, **kw):
        if chat_id == 1:
            raise TelegramError("Telegram отклонил запрос.", status=403)
        return {"message_id": 1}
    send.side_effect = blocked
    done = notices.flush(NOON)
    # Delivery errors do not stop the queue: Boris still gets his.
    assert done == {"sent": 1, "skipped": 0, "failed": 1, "postponed": 0}
    message = BotMessage.objects.get(trader=anya)
    assert message.status == "failed" and message.attempts == 1
    notices.flush(NOON + timedelta(hours=1))
    assert send.call_count == 2


@pytest.mark.parametrize("error", [TelegramError("Telegram отклонил запрос.", status=429),
                                   TelegramError("Не удалось связаться с Telegram."), RuntimeError("down")])
def test_other_errors_retried_as_before(send, error):
    anya = make("Аня", chat=1)
    BotMessage.objects.create(trader=anya, kind="broadcast", key="broadcast:x:1", text="т", send_after=NOON)
    send.side_effect = error
    assert notices.flush(NOON)["failed"] == 0
    message = BotMessage.objects.get()
    assert message.status == "queued" and message.attempts == 1 and message.send_after == NOON + timedelta(minutes=1)


@override_settings(TELEGRAM_BOT_TOKEN="123:abc")
def test_telegram_error_carries_the_status():
    response = MagicMock(ok=False, status_code=403)
    response.json.return_value = {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}
    with patch("market.telegram.session") as session:
        session.return_value.post.return_value = response
        with pytest.raises(TelegramError) as caught:
            telegram.send(1, "т")
    assert caught.value.status == 403
    assert TelegramError("x").status is None


# --- «Не присылать» ----------------------------------------------------------------------------

def callback(data="bcast:off", user_id=1, chat_type="private"):
    markup = notices.broadcast_payload("x")["reply_markup"]
    return {"callback_query": {
        "id": "cb", "data": data, "from": {"id": user_id},
        "message": {"message_id": 77, "chat": {"id": user_id, "type": chat_type}, "text": "т", "reply_markup": markup}}}


def calls(api, method):
    return [c.kwargs for c in api.call_args_list if c.args[0] == method]


def test_opt_out_saved_for_all_future_broadcasts(api, text_file):
    anya = make("Аня", chat=1, notify_prefs={"moves": False})
    handle_update(callback())
    anya.refresh_from_db()
    assert anya.notify_prefs == {"moves": False, "broadcast": False}
    assert calls(api, "answerCallbackQuery") == [{"callback_query_id": "cb",
                                                  "text": "Хорошо, больше таких сообщений не пришлю."}]
    # The button goes away; «Открыть ленту» stays.
    edit, = calls(api, "editMessageReplyMarkup")
    assert edit["reply_markup"]["inline_keyboard"] == [
        [{"text": "Открыть ленту", "url": "https://t.me/predbot/app?startapp=bc_x"}]]
    assert list(Event.objects.filter(name=BROADCAST_OPTOUT).values_list("trader", "props")) == [(anya.pk, {})]
    # A second press changes nothing and logs nothing new.
    handle_update(callback())
    assert Event.objects.filter(name=BROADCAST_OPTOUT).count() == 1
    run(text_file, "--name", "next")
    assert not BotMessage.objects.exists()


def test_opt_out_ignored_outside_own_private_chat_or_for_strangers(api):
    anya = make("Аня", chat=1)
    handle_update(callback(chat_type="group"))
    handle_update(callback(user_id=55))
    handle_update(callback(data="bcast:other"))
    anya.refresh_from_db()
    assert anya.notify_prefs == {} and not Event.objects.filter(name=BROADCAST_OPTOUT).exists()
    assert not calls(api, "editMessageReplyMarkup")


def test_no_profile_switch_for_broadcast(client, bot_token):  # noqa: F811
    anya = Api(client, 1001, first_name="Аня")
    _, data = anya.post("session")
    assert "broadcast" not in data["me"]["notify"]
    assert anya.patch("me", {"notify": {"broadcast": False}})[0] == 400


# --- the button's link -------------------------------------------------------------------------

@pytest.mark.parametrize("param, expected", [
    ("bc_back-1", ("back-1", None)),
    ("bc_back-1-m42", ("back-1", 42)),
    ("bc_x-m", ("x-m", None)),
    ("bc_", None), ("bc_a_b", None), ("ref_abc-m4", None), ("m4", None), ("", None),
])
def test_start_param_parsing(param, expected):
    assert broadcast_from_start_param(param) == expected


def test_session_with_broadcast_link_logs_open(client, bot_token):  # noqa: F811
    Api(client, 1001, start_param="bc_back-1").post("session")
    Api(client, 1002, start_param="bc_back-1-m42").post("session")
    Api(client, 1003, start_param="m42").post("session")
    opens = Event.objects.filter(name=BROADCAST_OPEN).order_by("pk")
    assert [(e.trader.telegram_chat_id, e.props) for e in opens] == [
        (1001, {"name": "back-1", "market": None}), (1002, {"name": "back-1", "market": 42})]
