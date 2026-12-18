"""The bot in closed chats (spec E8.1, E8.4, E8.5): joining a chat, membership updates, commands,
admin settings and the chat outbox (`ChatPost`).

Privacy mode stays on: in a chat the bot sees only commands, service messages and replies to itself.
Buttons in groups are plain URLs (Telegram has no web_app buttons there). Texts never say who bet how:
only the question, the probability, the number of participants and the outcome.
"""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, IntegerField, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from . import chats, rating, telegram
from .bot_notifications import MSK, _day_bounds, _quiet_until, coins, plural
from .models import CHAT_POST_MODES, ChatPost, Group, GroupMembership, MarketDraft, Question, Trade, Trader
from .share import market_link
from .telegram import TelegramError

log = logging.getLogger(__name__)

CALLBACK_PREFIX = "chat:"
GROUP_TYPES = ("group", "supergroup")
COMMANDS = ("markets", "top", "settings", "market")
# Own creation price buttons in /settings (spec E5, decisions of phase 3b); clipped to CHAT_CREATION_COST_MIN..MAX.
COST_CHOICES = (30, 40, 50, 70, 100, 150, 200)
MARKETS_SHOWN = 10
TOP_SHOWN = 10
WEEKLY_TOP = 3
MAX_ATTEMPTS = 3
LEASE = timedelta(minutes=5)

OPEN_CHAT_BUTTON = "Открыть рынки чата"
WELCOME = ("Привет! Теперь у чата есть свои рынки прогнозов на виртуальные монеты. Их видят только участники "
           "чата: создавайте рынки, делайте прогнозы и соревнуйтесь в рейтинге чата.\n"
           "/markets — открытые рынки, /top — рейтинг чата, /settings — настройки для админов.")
REVIVED = "Я снова администратор — рынки чата работают, можно создавать новые."
NOT_ADMIN = ("Чтобы у чата появились свои рынки, сделай меня администратором — особые права не нужны. "
             "Только админам Telegram сообщает, кто в чате и кто из него вышел: без этого я не смогу "
             "пускать на рынки чата только своих.")
FROZEN = "Пока я не администратор, новые рынки в чате создать нельзя. Открытые доживут до итога."
UNKNOWN_CHAT = "У этого чата пока нет своих рынков: сначала сделай меня администратором чата."
# A chat the database lost (the move to a new server, 17.12.2026) where the bot is still an admin.
RETURNED = ("Я снова работаю в этом чате. Создавайте рынки прогнозов про жизнь чата и соревнуйтесь в рейтинге — "
            "на виртуальные монеты.\n/markets — открытые рынки, /top — рейтинг чата.")
RETURNED_CONTEST = "А до воскресенья в приложении идёт конкурс — открой @{bot}, на старте {coins} монет."
SETTINGS_ADMINS_ONLY = "Настройки бота в чате меняют только админы."
ANONYMOUS = ("Ты пишешь анонимно, от имени чата, — так я не могу проверить, что ты админ. "
             "Напиши /settings от своего имени.")
ALERT_ADMINS_ONLY = "Настройки меняют только админы чата."
SAVED = "Сохранено"
STALE = "Эти настройки устарели. Набери /settings ещё раз."
NO_SUCH = "Такой настройки нет."
# What each bot message mode does (spec E8.4), shown in /settings.
MODE_HINTS = {
    "quiet": "только ответы на команды",
    "important": "объявленные рынки, их итоги и топ-3 недели",
    "all": "каждый новый рынок, каждый итог и топ-3 недели",
}
ANNOUNCED_HINT = ("Рынок объявляется, если создатель отметил «Объявить в чате», если он создан из сообщения "
                  "в чате или когда в нём сделали прогноз {people} чата.")
PRICE_HINT = ("Ставка размером с цену создания сдвигает вероятность с 50% до 75%: "
              "чем дешевле рынок, тем легче он двигается.")


def owns(data: str) -> bool:
    return data.startswith(CALLBACK_PREFIX)


# --- helpers ------------------------------------------------------------------------------------

def _open_chat_markup(group: Group) -> dict:
    return {"inline_keyboard": [[{"text": OPEN_CHAT_BUTTON, "url": chats.link(group)}]]}


def _market_markup(question: Question) -> dict:
    return {"inline_keyboard": [[{"text": "Открыть рынок", "url": market_link(None, question)}]]}


def _participants(question: Question) -> int:
    return (Trade.objects.filter(Q(question=question) | Q(question__parent=question))
            .values("trader").distinct().count())


def _member_trade():
    """For an outer `Trade` query: the trader is an active member of the trade's chat."""
    return GroupMembership.objects.filter(group_id=OuterRef("question__group_id"), trader_id=OuterRef("trader_id"),
                                          status="active")


def _chat_participants(question: Question) -> int:
    """Different chat members (active membership) who bet on the market or any of its options."""
    return (Trade.objects.filter(Q(question=question) | Q(question__parent=question)).filter(Exists(_member_trade()))
            .values("trader").distinct().count())


def _crowd():
    """Subquery for an outer `Question`: `_chat_participants` of that market."""
    return (Trade.objects.annotate(root_id=Coalesce("question__parent_id", "question_id"))
            .filter(root_id=OuterRef("pk")).filter(Exists(_member_trade()))
            .order_by().values("root_id").annotate(c=Count("trader_id", distinct=True)).values("c"))


def _people(n: int) -> str:
    return f"{n} {plural(n, 'участник', 'участника', 'участников')}"


def _percent(question: Question) -> int:
    return round(question.prob * 100)


def _signed(value: str) -> str:
    amount = Decimal(value)
    return f"+{coins(amount)}" if amount > 0 else coins(amount)


def _say(chat_id: int, text: str, *, thread: int | None = None, markup: dict | None = None) -> dict | None:
    """A direct answer outside the outbox (greeting, command replies): not counted in the daily cap."""
    extra = {}
    if thread:
        extra["message_thread_id"] = thread
    if markup:
        extra["reply_markup"] = markup
    try:
        return telegram.api("sendMessage", chat_id=chat_id, text=text, **extra)
    except TelegramError:
        log.warning("message to chat %s failed", chat_id, exc_info=True)
        return None


def _chat_of(chat_id: int) -> Group | None:
    return Group.objects.filter(kind="chat", telegram_chat_id=chat_id).first()


def _trader(user: dict | None) -> Trader | None:
    if not user or user.get("is_bot") or not user.get("id"):
        return None
    return Trader.objects.filter(telegram_chat_id=user["id"]).first()


# --- updates ------------------------------------------------------------------------------------

def handle_update(update: dict) -> bool:
    """Updates from groups and supergroups (`my_chat_member`, `chat_member`, group messages).

    Returns True when the update belonged to a group chat and was handled here.
    """
    for key, handler in (("my_chat_member", _bot_status), ("chat_member", _member_status), ("message", _message)):
        if key in update:
            event = update[key] or {}
            break
    else:
        return False
    if (event.get("chat") or {}).get("type") not in GROUP_TYPES:
        return False
    try:
        if key != "my_chat_member" and not (event.get("migrate_to_chat_id") or event.get("migrate_from_chat_id")):
            _revive_lost_chat(event)
        handler(event)
    except Exception:  # noqa: BLE001 - one broken group update must not stop the poller or repeat forever
        log.exception("group update failed: %s", key)
    return True


# --- chats the database lost -------------------------------------------------------------------------
# The database of the old server is gone, the chats are not: where the bot stayed an admin Telegram still sends
# their updates. At the first one the bot checks its own status (once per REVIVE_RECHECK per chat and process)
# and, if it is an admin, reconnects the chat itself with a greeting — nobody has to re-promote it.

REVIVE_RECHECK = timedelta(hours=6)
_revive_checked: dict[int, datetime] = {}


def _bot_user_id() -> int | None:
    """The bot's own Telegram ID is the number before the colon in its token."""
    head = (settings.TELEGRAM_BOT_TOKEN or "").split(":", 1)[0]
    return int(head) if head.isdigit() else None


def _returned_text(now: datetime | None = None) -> str:
    from . import contest
    if not contest.running(now):
        return RETURNED
    return RETURNED + "\n" + RETURNED_CONTEST.format(bot=settings.TELEGRAM_BOT_USERNAME,
                                                     coins=coins(Decimal(settings.START_BALANCE)))


def _revive_lost_chat(event: dict) -> Group | None:
    """Reconnect an unknown chat where the bot is an admin; None when the chat is known or the bot is not an admin."""
    chat = event.get("chat") or {}
    chat_id, bot_id = chat.get("id"), _bot_user_id()
    if chat_id is None or bot_id is None or Group.objects.filter(telegram_chat_id=chat_id).exists():
        return None
    now = timezone.now()
    checked = _revive_checked.get(chat_id)
    if checked and now - checked < REVIVE_RECHECK:
        return None
    _revive_checked[chat_id] = now
    try:
        status = (telegram.api("getChatMember", http_timeout=10, chat_id=chat_id, user_id=bot_id) or {}).get("status")
    except TelegramError:
        return None
    if status != "administrator":
        return None
    log.info("reconnecting a chat the database lost: %s", chat_id)
    _activate(chat, None, event.get("from"), welcome=_returned_text(now))
    return _chat_of(chat_id)


def _bot_status(event: dict) -> None:
    """The bot itself was added, promoted, demoted or removed."""
    chat = event["chat"]
    status = (event.get("new_chat_member") or {}).get("status")
    old_status = (event.get("old_chat_member") or {}).get("status")
    group = _chat_of(chat["id"])
    if status == "administrator":
        _activate(chat, group, event.get("from"))
        return
    was_active = bool(group and group.bot_active)
    if was_active:
        # Frozen: no new markets, open ones live to their outcome, members stay as last known.
        group.bot_active = False
        group.save(update_fields=["bot_active"])
    if status in ("member", "restricted") and old_status not in ("member", "restricted"):
        _say(chat["id"], f"{NOT_ADMIN}\n{FROZEN}" if was_active else NOT_ADMIN)


def _activate(chat: dict, group: Group | None, adder: dict | None, *, welcome: str = WELCOME) -> None:
    title = (chat.get("title") or "Чат")[:120]
    is_forum = bool(chat.get("is_forum"))
    greeting = None
    if group is None:
        try:
            with transaction.atomic():
                group = Group.objects.create(name=title, kind="chat", telegram_chat_id=chat["id"],
                                             code=chats.new_code(), bot_active=True, is_forum=is_forum)
        except IntegrityError:
            # The same update twice: the space already exists.
            group = Group.objects.get(telegram_chat_id=chat["id"])
        else:
            greeting = welcome
    if not group.bot_active:
        greeting = REVIVED
    group.name, group.bot_active, group.is_forum = title, True, is_forum
    fields = ["name", "bot_active", "is_forum"]
    if not group.code:
        group.code = chats.new_code()
        fields.append("code")
    group.save(update_fields=fields)
    chats.refresh_member_count(group)
    trader = _trader(adder)
    if trader is not None:
        chats.set_membership(group, trader, True)
    if greeting:
        _greet(group, greeting)


def _greet(group: Group, text: str) -> None:
    """Greeting with «Открыть рынки чата», pinned silently if the bot may pin (optional right)."""
    sent = _say(group.telegram_chat_id, text, markup=_open_chat_markup(group))
    if not sent or not sent.get("message_id"):
        return
    try:
        telegram.api("pinChatMessage", chat_id=group.telegram_chat_id, message_id=sent["message_id"],
                     disable_notification=True)
    except TelegramError:
        return
    group.pinned_message_id = sent["message_id"]
    group.save(update_fields=["pinned_message_id"])


def _member_status(event: dict) -> None:
    """`chat_member`: left or removed -> access closed at once; joined -> a member."""
    group = _chat_of(event["chat"]["id"])
    new = event.get("new_chat_member") or {}
    trader = _trader(new.get("user"))
    if group is not None and trader is not None:
        chats.set_membership(group, trader, chats.is_member_status(new))


def _message(message: dict) -> None:
    chat_id = message["chat"]["id"]
    if message.get("migrate_to_chat_id"):
        _migrate(chat_id, message["migrate_to_chat_id"])
        return
    if message.get("migrate_from_chat_id"):
        _migrate(message["migrate_from_chat_id"], chat_id)
        return
    # Service messages are a fallback for `chat_member`, which Telegram may not send in every chat.
    group = None
    if message.get("left_chat_member") or message.get("new_chat_members"):
        group = _chat_of(chat_id)
    if group is not None:
        left = _trader(message.get("left_chat_member"))
        if left is not None:
            chats.set_membership(group, left, False)
        for user in message.get("new_chat_members") or []:
            joined = _trader(user)
            if joined is not None:
                chats.set_membership(group, joined, True)
        return
    _command(message)


def _migrate(old_id: int, new_id: int) -> None:
    """A group became a supergroup: the space moves to the new chat ID without losses. Idempotent."""
    with transaction.atomic():
        source = Group.objects.select_for_update().filter(telegram_chat_id=old_id).first()
        if source is None:
            return
        target = Group.objects.select_for_update().filter(telegram_chat_id=new_id).first()
        if target is not None:
            if target.questions.exists():
                log.warning("chat %s migrated to %s, both have markets; left as is", old_id, new_id)
                return
            # A space made for the new supergroup before the migration message: the old one wins.
            for membership in target.memberships.filter(status="active"):
                GroupMembership.objects.get_or_create(group=source, trader_id=membership.trader_id, defaults={
                    "status": "active", "checked_at": membership.checked_at})
            source.bot_active = source.bot_active or target.bot_active
            target.delete()
        source.telegram_chat_id = new_id
        source.save(update_fields=["telegram_chat_id", "bot_active"])


# --- commands -----------------------------------------------------------------------------------

def _parse_command(text: str) -> str | None:
    if not text.startswith("/"):
        return None
    name, _, bot = text.split(maxsplit=1)[0][1:].partition("@")
    if bot and bot.lower() != settings.TELEGRAM_BOT_USERNAME.lower():
        return None  # addressed to another bot
    name = name.lower()
    return name if name in COMMANDS else None


def _command(message: dict) -> None:
    name = _parse_command(message.get("text") or "")
    if name is None:
        return
    chat_id = message["chat"]["id"]
    thread = message.get("message_thread_id") if message.get("is_topic_message") else None
    group = _chat_of(chat_id)
    if group is None:
        _say(chat_id, UNKNOWN_CHAT, thread=thread)
        return
    if name == "market":
        from . import bot_draft
        bot_draft.handle_command(message, group)
        return
    if name == "markets":
        text, markup = markets_text(group), _open_chat_markup(group)
    elif name == "top":
        text, markup = top_text(group), _open_chat_markup(group)
    else:
        sender = message.get("from") or {}
        if sender.get("id") == chats.ANONYMOUS_ADMIN_ID or (message.get("sender_chat") or {}).get("id") == chat_id:
            text, markup = ANONYMOUS, None
        elif not chats.is_admin(group, sender.get("id") or 0):
            text, markup = SETTINGS_ADMINS_ONLY, None
        else:
            text, markup = settings_text(group), settings_keyboard(group)
    _say(chat_id, text, thread=thread, markup=markup)


def open_markets(group: Group, now: datetime | None = None):
    now = now or timezone.now()
    family_people = (Trade.objects.annotate(root_id=Coalesce("question__parent_id", "question_id"))
                     .filter(root_id=OuterRef("pk")).order_by().values("root_id")
                     .annotate(c=Count("trader_id", distinct=True)).values("c"))
    return (Question.objects.filter(group=group, parent__isnull=True, status=Question.Status.OPEN,
                                    hidden_at__isnull=True, publication_state="approved")
            .filter(Q(deadline__isnull=True) | Q(deadline__gt=now))
            .annotate(people=Coalesce(Subquery(family_people, output_field=IntegerField()), 0))
            .order_by("-people", "-created_at", "-id"))


def markets_text(group: Group) -> str:
    markets = list(open_markets(group)[:MARKETS_SHOWN + 1])
    if not markets:
        return "Открытых рынков в чате пока нет — создай первый в приложении."
    lines = ["Открытые рынки чата:"]
    for q in markets[:MARKETS_SHOWN]:
        subs = list(q.submarkets.all().order_by("id"))
        if subs:
            opts = ", ".join(f"{s.option_label or s.title} {_percent(s)}%" for s in subs[:3])
            if len(subs) > 3:
                opts += f" (+{len(subs) - 3})"
            lines.append(f"• «{q.title}» ({opts}), {_people(q.people)}")
        else:
            lines.append(f"• «{q.title}» — {_percent(q)}%, {_people(q.people)}")
    if len(markets) > MARKETS_SHOWN:
        rest = open_markets(group).count() - MARKETS_SHOWN
        lines.append(f"И ещё {rest} — в приложении.")
    return "\n".join(lines)


def _ranked(board: dict, limit: int) -> list[dict]:
    """Only people with a result: a settled prediction or a non-zero profit on the chat's markets."""
    rows = [row for row in board["items"] if row["predictions"] or Decimal(row["profit"]) != 0]
    return rows[:limit]


def top_text(group: Group) -> str:
    rows = _ranked(rating.leaderboard(None, group=group), TOP_SHOWN)
    if not rows:
        return "В рейтинге чата пока пусто: он появится после первых итогов."
    lines = ["Рейтинг чата по прибыли:"]
    lines += [f"{i}. {row['display_name']} — {_signed(row['profit'])}" for i, row in enumerate(rows, start=1)]
    return "\n".join(lines)


# --- settings -----------------------------------------------------------------------------------

def _cost_choices() -> list[int]:
    return [c for c in COST_CHOICES if settings.CHAT_CREATION_COST_MIN <= c <= settings.CHAT_CREATION_COST_MAX]


def settings_text(group: Group) -> str:
    cost = chats.creation_cost(group)
    if group.creation_cost:
        how = "своя цена чата"
    else:
        how = f"по размеру чата ({_people(group.member_count)})"
    mode = chats.post_mode(group)
    label = dict(CHAT_POST_MODES)[mode]
    return (f"Настройки бота в чате «{group.name}».\n\n"
            f"Сообщения бота: «{label}» — {MODE_HINTS[mode]}.\n"
            f"{ANNOUNCED_HINT.format(people=_people(settings.CHAT_ANNOUNCE_PARTICIPANTS))}\n\n"
            f"Цена создания рынка: {cost} {plural(cost, 'монета', 'монеты', 'монет')} — {how}.\n"
            f"{PRICE_HINT}\n\n"
            "Кнопками ниже выбирай режим сообщений и цену, включай и выключай ИИ-помощника.")


def settings_keyboard(group: Group) -> dict:
    base = f"{CALLBACK_PREFIX}{group.pk}"

    def switch(label: str, on: bool, data: str) -> list[dict]:
        return [{"text": f"{label}: {'вкл' if on else 'выкл'}", "callback_data": data}]

    current = chats.post_mode(group)
    rows = [[{"text": f"✓ {label}" if mode == current else label, "callback_data": f"{base}:mode:{mode}"}
             for mode, label in CHAT_POST_MODES]]
    rows.append(switch("ИИ-помощник", group.assist_enabled, f"{base}:assist"))
    prices = [{"text": f"✓ {c}" if group.creation_cost == c else str(c), "callback_data": f"{base}:cost:{c}"}
              for c in _cost_choices()]
    rows += [prices[i:i + 4] for i in range(0, len(prices), 4)]
    rows.append([{"text": ("✓ " if not group.creation_cost else "") + "По размеру чата",
                  "callback_data": f"{base}:cost:auto"}])
    return {"inline_keyboard": rows}


def _answer(callback: dict, text: str = "", alert: bool = False) -> None:
    try:
        telegram.api("answerCallbackQuery", callback_query_id=callback["id"], text=text, show_alert=alert)
    except TelegramError:
        pass


def _change(group_id: int, action: str, value: str) -> Group | None:
    """Apply one settings button; None when the button is unknown or the price is out of bounds."""
    modes = {mode for mode, _ in CHAT_POST_MODES}
    with transaction.atomic():
        group = Group.objects.select_for_update().get(pk=group_id)
        if action == "mode" and value in modes:
            group.post_settings = {**(group.post_settings or {}), "mode": value}
            group.save(update_fields=["post_settings"])
        elif action == "assist":
            group.assist_enabled = not group.assist_enabled
            group.save(update_fields=["assist_enabled"])
        elif action == "cost" and value == "auto":
            group.creation_cost = None
            group.save(update_fields=["creation_cost"])
        elif action == "cost" and value.isdigit() and int(value) in _cost_choices():
            group.creation_cost = int(value)
            group.save(update_fields=["creation_cost"])
        else:
            return None
    return group


def handle_callback(callback: dict) -> None:
    """`chat:<group_id>:<action>[:<value>]` from the /settings message; admin rights checked on every press."""
    try:
        _settings_press(callback)
    except Exception:  # noqa: BLE001 - never let a button crash the poller
        log.exception("chat settings button failed")


def _settings_press(callback: dict) -> None:
    parts = (callback.get("data") or "").split(":")
    message = callback.get("message") or {}
    group = None
    if len(parts) >= 3 and parts[1].isdigit():
        group = Group.objects.filter(kind="chat", pk=int(parts[1])).first()
    # parts[2] == "post": a per-kind switch from a /settings message sent before the modes (phase 3d).
    if group is None or (message.get("chat") or {}).get("id") != group.telegram_chat_id or parts[2] == "post":
        _answer(callback, STALE)
        return
    if not chats.is_admin(group, (callback.get("from") or {}).get("id") or 0):
        _answer(callback, ALERT_ADMINS_ONLY, alert=True)
        return
    group = _change(group.pk, parts[2], parts[3] if len(parts) > 3 else "")
    if group is None:
        _answer(callback, NO_SUCH)
        return
    _answer(callback, SAVED)
    try:
        telegram.api("editMessageText", chat_id=group.telegram_chat_id, message_id=message.get("message_id"),
                     text=settings_text(group), reply_markup=settings_keyboard(group))
    except TelegramError:
        log.warning("settings message in chat %s not updated", group.telegram_chat_id, exc_info=True)


# --- outbox -------------------------------------------------------------------------------------

def _market_text(head: str, question: Question, tail: str = "") -> str:
    subs = list(question.submarkets.all().order_by("id"))
    if subs:
        opts = "\n".join(f"• {s.option_label or s.title} — {_percent(s)}%" for s in subs[:5])
        if len(subs) > 5:
            opts += f"\n• и ещё {len(subs) - 5}"
        return f"{head}\n«{question.title}»{tail}\n{opts}"
    return f"{head}\n«{question.title}»\nВероятность ДА: {_percent(question)}%{tail}"


def new_market_text(question: Question) -> str:
    n = _participants(question)
    return _market_text("Новый рынок в чате:", question, f" · {_people(n)}" if n else "")


def crowd_text(question: Question) -> str:
    """An unannounced market that CHAT_ANNOUNCE_PARTICIPANTS chat members bet on (spec E8.4)."""
    n = max(_chat_participants(question), settings.CHAT_ANNOUNCE_PARTICIPANTS)
    return _market_text(f"В рынке уже {_people(n)}:", question)


def result_text(question: Question) -> str:
    if question.status == Question.Status.ANNULLED:
        return f"Рынок чата отменён:\n«{question.title}»\nМонеты вернули участникам."
    subs = list(question.submarkets.all().order_by("id"))
    if subs:
        opts = "\n".join(f"• {s.option_label or s.title}: {'ДА' if s.outcome == Question.Outcome.YES else 'НЕТ'}"
                         for s in subs)
        return (f"Итоги рынка чата:\n«{question.title}»\n{opts}\n"
                f"Участников: {_participants(question)}. Выплаты уже на балансах.")
    label = "ДА" if question.outcome == Question.Outcome.YES else "НЕТ"
    return (f"Итог рынка чата:\n«{question.title}» — {label}.\n"
            f"Участников: {_participants(question)}. Выплаты уже на балансах.")


def weekly_top_text(rows: list[dict]) -> str:
    lines = ["Топ-3 недели в чате по прибыли:"]
    lines += [f"{i}. {row['display_name']} — {_signed(row['profit'])}" for i, row in enumerate(rows, start=1)]
    lines.append("Считаем только рынки этого чата.")
    return "\n".join(lines)


def _post(group: Group, kind: str, key: str, text: str, now: datetime, *, question: Question | None = None,
          method: str = "sendMessage", payload: dict | None = None, status: str = ChatPost.Status.QUEUED) -> bool:
    _, created = ChatPost.objects.get_or_create(key=key, defaults={
        "group": group, "kind": kind, "text": text, "question": question, "method": method,
        "payload": payload or {}, "send_after": now, "status": status})
    return created and status == ChatPost.Status.QUEUED


def _draft(question: Question) -> MarketDraft | None:
    try:
        return question.chat_draft
    except MarketDraft.DoesNotExist:
        return None


def _asked(question: Question) -> bool:
    """The creator asked for an announcement: «Объявить в чате» or a market made from a chat message (E9.4)."""
    return question.announce or _draft(question) is not None


def _was_announced(question: Question) -> bool:
    # Before phase 3d `announced_at` did not exist: a `new_market` post was the announcement.
    return question.announced_at is not None or question.chat_posts.filter(kind="new_market").exists()


def _thread(group: Group, draft: MarketDraft | None) -> dict:
    """Into the topic the market came from; outside forums there are no topics to post into."""
    if draft is not None and draft.thread_id and group.is_forum:
        return {"message_thread_id": draft.thread_id}
    return {}


def _announce_payload(group: Group, question: Question) -> dict:
    payload = {"reply_markup": _market_markup(question)}
    draft = _draft(question)
    if draft is not None and draft.source_message_id:
        # A market made from a chat message is announced as a reply to it, even if the message is gone.
        payload["reply_parameters"] = {"message_id": draft.source_message_id, "allow_sending_without_reply": True}
    payload.update(_thread(group, draft))
    return payload


def fill(now: datetime) -> int:
    """Queue new markets, results and the weekly top-3 for active chats. Idempotent by `ChatPost.key`.

    By the chat's mode (spec E8.4): «Тишина» — nothing; «Важное» — announced markets (asked by the creator
    or bet on by CHAT_ANNOUNCE_PARTICIPANTS chat members), their results and the weekly top-3;
    «Всё» — the same plus every new market and every result.
    """
    groups = {g.pk: g for g in Group.objects.filter(kind="chat", bot_active=True, telegram_chat_id__isnull=False)
              if chats.post_mode(g) != "quiet"}
    if not groups:
        return 0
    return _fill_new_markets(groups, now) + _fill_results(groups, now) + _fill_weekly_top(groups.values(), now)


def _fill_new_markets(groups: dict[int, Group], now: datetime) -> int:
    queued = 0
    new_since = now - timedelta(days=1)
    need = settings.CHAT_ANNOUNCE_PARTICIPANTS
    # Only approved markets (premoderation): an asked one waiting for review is announced once approved.
    candidates = (Question.objects.filter(group_id__in=groups, parent__isnull=True, announced_at__isnull=True,
                                          publication_state="approved", status=Question.Status.OPEN,
                                          hidden_at__isnull=True)
                  .filter(Q(deadline__isnull=True) | Q(deadline__gt=now))
                  .exclude(chat_posts__kind="new_market")
                  .annotate(crowd=Coalesce(Subquery(_crowd(), output_field=IntegerField()), 0))
                  .filter(Q(announce=True) | Q(chat_draft__isnull=False) | Q(crowd__gte=need)
                          | Q(created_at__gte=new_since))
                  .select_related("chat_draft").order_by("created_at", "id"))
    for q in candidates:
        group = groups[q.group_id]
        if _asked(q) or (chats.post_mode(group) == "all" and q.created_at >= new_since):
            key, text = f"new:{q.pk}", new_market_text(q)
        elif q.crowd >= need:
            key, text = f"crowd:{q.pk}", crowd_text(q)
        else:
            continue
        with transaction.atomic():
            if _post(group, "new_market", key, text, now, question=q, payload=_announce_payload(group, q)):
                Question.objects.filter(pk=q.pk, announced_at__isnull=True).update(announced_at=now)
                queued += 1
    return queued


def _fill_results(groups: dict[int, Group], now: datetime) -> int:
    queued = 0
    finished = (Question.objects.filter(group_id__in=groups, parent__isnull=True,
                                        resolution_state=Question.Resolution.FINAL, publication_state="approved",
                                        resolved_at__gte=now - timedelta(days=7), moderation_hidden=False)
                .exclude(chat_posts__kind="results").select_related("chat_draft"))
    for q in finished:
        group = groups[q.group_id]
        if chats.post_mode(group) != "all" and not _was_announced(q):
            continue  # «Важное»: results only for markets the chat heard about
        payload = {"reply_markup": _market_markup(q), **_thread(group, _draft(q))}
        method = "sendMessage"
        if q.evidence_file_id and q.status == Question.Status.RESOLVED:
            method, payload["photo"] = "sendPhoto", q.evidence_file_id
        queued += _post(group, "results", f"result:{q.pk}", result_text(q), now, question=q, method=method,
                        payload=payload)
    return queued


def _fill_weekly_top(groups, now: datetime) -> int:
    local = timezone.localtime(now, MSK)
    if local.weekday() != 0 or local.hour < settings.NOTIFY_QUIET_HOURS[1]:
        return 0
    year, week, _ = local.isocalendar()
    queued = 0
    for group in groups:
        key = f"top:{group.pk}:{year}-W{week:02d}"
        if ChatPost.objects.filter(key=key).exists():
            continue
        rows = _ranked(rating.leaderboard(None, group=group, period="week"), WEEKLY_TOP)
        if not rows:
            # Nobody has a result this week: remember that, so the board is not recounted every minute.
            _post(group, "weekly_top", key, "", now, status=ChatPost.Status.SKIPPED)
            continue
        queued += _post(group, "weekly_top", key, weekly_top_text(rows), now,
                        payload={"reply_markup": _open_chat_markup(group)})
    return queued


def sent_today(group_id: int, now: datetime) -> int:
    start, end = _day_bounds(now)
    return ChatPost.objects.filter(group_id=group_id, status=ChatPost.Status.SENT,
                                   sent_at__gte=start, sent_at__lt=end).count()


def _next_morning(now: datetime) -> datetime:
    day = timezone.localtime(now, MSK).date() + timedelta(days=1)
    return datetime.combine(day, time(settings.NOTIFY_QUIET_HOURS[1]), tzinfo=MSK)


def _claim(post: ChatPost, now: datetime) -> bool:
    """Lease a queued row so a second worker process cannot send it too."""
    claimed = ChatPost.objects.filter(pk=post.pk, status=ChatPost.Status.QUEUED,
                                      send_after=post.send_after).update(send_after=now + LEASE)
    if claimed:
        post.send_after = now + LEASE
    return bool(claimed)


def _finish(post: ChatPost, status: str, now: datetime | None = None) -> None:
    post.status, post.sent_at = status, now
    post.save(update_fields=["status", "sent_at", "attempts", "send_after", "text"])


def _send(post: ChatPost) -> None:
    payload = dict(post.payload or {})
    chat_id = post.group.telegram_chat_id
    # In a chat with topics the outbox goes to the general topic, unless the market came from a message
    # in a topic: then `message_thread_id` is in the payload.
    if post.method == "sendPhoto":
        telegram.api("sendPhoto", chat_id=chat_id, caption=post.text, **payload)
    else:
        telegram.api("sendMessage", chat_id=chat_id, text=post.text, **payload)


def _still_wanted(group: Group, post: ChatPost) -> bool:
    """The mode may have changed since the post was queued (posts wait through the quiet hours)."""
    if not chats.post_enabled(group, post.kind):
        return False
    question = post.question
    if chats.post_mode(group) == "all" or question is None:
        return True
    if post.kind == "results":
        return _was_announced(question)
    if post.kind == "new_market" and post.key.startswith("new:"):
        # Queued in «Всё» as just a new market; in «Важное» only an asked one goes out.
        return _asked(question)
    return True


def flush(now: datetime) -> dict:
    """Send due chat posts: quiet hours, CHAT_DAILY_POSTS per chat and Moscow day, three tries."""
    done = {"sent": 0, "skipped": 0, "failed": 0, "postponed": 0}
    due = ChatPost.objects.filter(status=ChatPost.Status.QUEUED, send_after__lte=now)
    wake = _quiet_until(now)
    if wake is not None:
        done["postponed"] = due.update(send_after=wake)
        return done
    for post in due.select_related("group", "question").order_by("send_after", "id"):
        if not _claim(post, now):
            continue
        group, question = post.group, post.question
        if not group.bot_active or not group.telegram_chat_id or not _still_wanted(group, post):
            _finish(post, ChatPost.Status.SKIPPED)
            done["skipped"] += 1
            continue
        if post.kind == "new_market" and question is not None:
            if question.status != Question.Status.OPEN or question.hidden_at:
                _finish(post, ChatPost.Status.SKIPPED)
                done["skipped"] += 1
                continue
            # The probability and people as of sending.
            post.text = crowd_text(question) if post.key.startswith("crowd:") else new_market_text(question)
        if sent_today(group.pk, now) >= settings.CHAT_DAILY_POSTS:
            if post.kind == "results":
                # A result is worth waiting for; a new market and the weekly top are dropped.
                post.send_after = _next_morning(now)
                post.save(update_fields=["send_after"])
                done["postponed"] += 1
            else:
                _finish(post, ChatPost.Status.SKIPPED)
                done["skipped"] += 1
            continue
        try:
            _send(post)
        except Exception:  # noqa: BLE001 - Telegram may be down; retried next tick
            log.warning("chat post %s to group %s failed", post.pk, group.pk, exc_info=True)
            post.attempts += 1
            if post.attempts >= MAX_ATTEMPTS:
                _finish(post, ChatPost.Status.FAILED)
                done["failed"] += 1
            else:
                post.send_after = now + timedelta(minutes=post.attempts)
                post.save(update_fields=["attempts", "send_after"])
            continue
        _finish(post, ChatPost.Status.SENT, now)
        done["sent"] += 1
    return done


def tick(now) -> dict:
    """Worker step: fill the chat outbox (new markets, results, weekly top-3) and send due posts."""
    now = now or timezone.now()
    queued = fill(now)
    return {"queued": queued, **flush(now)}
