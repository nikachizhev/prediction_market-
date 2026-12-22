"""Notifications (spec E6.3): in-app inbox for everything, bot messages through the `BotMessage` outbox.

`enqueue` records a notification; the worker (`resolution.tick`) runs the detectors and `flush`,
which sends due bot messages honouring the user's switches, the market's notify level, the quiet
mode, quiet hours and the daily cap. Texts follow docs/mockups/Notifications.dc.html.

Phase 3d: a market notice carries `🔕 Не присылать про этот рынок` (callback `mute:<id>`), which sets
the market's level to `none`; `Вернуть` (`mute:back:<id>:<previous>`) puts the previous choice back.
"""
from __future__ import annotations

import logging
import math
import re
import time as clock
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from . import notify_levels, telegram
from .access import can_access
from .models import (NOTIFY_KINDS, BotMessage, MarketNotifyLevel, MarketSubscription, Notification, Position,
                     Question, Trade, Trader)

log = logging.getLogger(__name__)

MSK = ZoneInfo("Europe/Moscow")
KINDS = [kind for kind, _ in NOTIFY_KINDS]
# Sent even over the daily cap: the outcome of a market and the payout.
MANDATORY_KINDS = ("results", "challenge")
MAX_ATTEMPTS = 5

# Market notices gated by the market's notify level (spec E6.3, phase 3d): kind -> levels that reach the bot.
LEVEL_GATES = {"moves": ("all",), "closing": ("all",), "results": ("all", "result")}
# Resolution steps (spec E4): the creator's outcome question, the participants' question, reminders,
# disputes and the decision on them, the request for evidence. Neither the market level nor the quiet
# mode mutes them. Today only `creator` (dispute opened, decision) goes through this outbox; `resolve` is
# the inbox kind of «Чем закончилось?» and its reminders, which `bot_resolution` sends directly.
# A resolution step queued here later must use one of these kinds.
RESOLUTION_KINDS = ("creator", "resolve", "challenge")
# The quiet mode lets through only results with payouts and resolution steps; the rest stays in the inbox.
QUIET_KINDS = ("results", *RESOLUTION_KINDS)
# Notices that get the 🔕 button: the ones the market level can mute while the market is still running.
MUTE_KINDS = ("moves", "closing")
MUTE_PREFIX = "mute:"
MUTE_LABEL = "🔕 Не присылать про этот рынок"
MUTED_LINE = "Больше не пишу про этот рынок"

# One message to everyone (spec E12.6, T51): a bot-only kind, no profile switch, not in `Me.notify`; the quiet
# mode mutes it, quiet hours and the daily cap apply. `notify_prefs["broadcast"] = False` — opted out for good.
BROADCAST_KIND = "broadcast"
# Broadcast sending per flush call, in seconds at BROADCAST_RATE; the worker calls flush once a minute.
BROADCAST_FLUSH_SECONDS = 40

# Filters of the «Уведомления» screen. Everything else (creator events, outcome asks, groups) is «Мои рынки».
LEASE = timedelta(minutes=5)
PAY_KINDS = ("results", "referral", "daily", "insurance", "market_result")
MARKETS_KINDS = ("moves", "closing", "market_change", "market_invite", "author_market", "friend_market")


def group_of(kind: str) -> str:
    if kind in PAY_KINDS:
        return "pay"
    if kind in MARKETS_KINDS:
        return "markets"
    return "mine"


def kind_enabled(trader: Trader, kind: str) -> bool:
    """Bot switch from the profile; a missing key means «on»."""
    return (trader.notify_prefs or {}).get(kind, True) is not False


def notify_settings(trader: Trader) -> dict[str, bool]:
    return {kind: kind_enabled(trader, kind) for kind in KINDS}


def quiet_mode(trader: Trader) -> bool:
    return (trader.notify_prefs or {}).get("quiet") is True


def bot_allowed(trader: Trader, kind: str, question: Question | None = None) -> bool:
    """Whether a notice of this kind goes to the bot; the inbox gets it regardless."""
    if not kind_enabled(trader, kind):
        return False
    if kind in RESOLUTION_KINDS:
        return True
    if quiet_mode(trader) and kind not in QUIET_KINDS:
        return False
    if question is not None and kind in LEVEL_GATES:
        return notify_levels.level(trader, question) in LEVEL_GATES[kind]
    return True


def _mute_row(root_id: int) -> list[dict]:
    return [{"text": MUTE_LABEL, "callback_data": f"{MUTE_PREFIX}{root_id}"}]


def _with_mute_button(payload: dict, question: Question) -> dict:
    markup = dict(payload.get("reply_markup") or {})
    rows = [list(row) for row in markup.get("inline_keyboard") or []]
    markup["inline_keyboard"] = [*rows, _mute_row(question.parent_id or question.pk)]
    return {**payload, "reply_markup": markup}


def market_button(question: Question) -> dict:
    from .bot_resolution import app_button
    target_id = question.parent_id or question.pk
    return {"inline_keyboard": [[app_button("Открыть рынок", f"market/{target_id}")]]}


def coins(value: Decimal) -> str:
    """218 or 218,5 — as on the screens."""
    value = Decimal(value).quantize(Decimal("0.01"))
    return f"{value.normalize():f}".replace(".", ",")


def plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def short(text: str, limit: int = 100) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _join(title: str, text: str) -> str:
    if not title:
        return text
    # «Снег до 1 декабря: вероятность…» reads as one sentence; «Ты угадал! +218» stands on its own line.
    return f"{title}\n{text}" if title[-1].isdigit() or title[-1] in ".!?" else f"{title} {text}"


def enqueue(trader: Trader, kind: str, key: str, title: str, text: str, *, question: Question | None = None,
            payload: dict | None = None, bot_text: str | None = None, now: datetime | None = None):
    """Inbox notice always; a bot message too if the user has Telegram and `bot_allowed`. Idempotent by `key`."""
    notice, created = Notification.objects.get_or_create(key=key, defaults={
        "recipient": trader, "kind": kind, "title": title[:120], "text": text[:500], "question": question})
    if not created and notice.kind != kind:
        # An older plain notice under the same key (e.g. market_finished) becomes the full one.
        notice.kind, notice.title, notice.text = kind, title[:120], text[:500]
        notice.save(update_fields=["kind", "title", "text"])
    message = None
    if trader.telegram_chat_id and bot_allowed(trader, kind, question):
        payload = payload or {}
        if question is not None and kind in MUTE_KINDS:
            payload = _with_mute_button(payload, question)
        message, _ = BotMessage.objects.get_or_create(key=key, defaults={
            "trader": trader, "kind": kind, "text": bot_text or _join(title, text), "payload": payload,
            "question": question, "send_after": now or timezone.now()})
    return notice, message


# --- sending -----------------------------------------------------------------------------------

def _quiet_until(now: datetime) -> datetime | None:
    """End of the quiet hours if `now` falls inside them (Moscow time)."""
    start, end = settings.NOTIFY_QUIET_HOURS
    local = timezone.localtime(now, MSK)
    if start <= local.hour or local.hour < end:
        day = local.date() + timedelta(days=1) if local.hour >= start else local.date()
        return datetime.combine(day, time(end), tzinfo=MSK)
    return None


def _day_bounds(now: datetime) -> tuple[datetime, datetime]:
    day = timezone.localtime(now, MSK).date()
    start = datetime.combine(day, time(0), tzinfo=MSK)
    return start, start + timedelta(days=1)


def sent_today(trader_id: int, now: datetime) -> int:
    start, end = _day_bounds(now)
    return BotMessage.objects.filter(trader_id=trader_id, status=BotMessage.Status.SENT,
                                     sent_at__gte=start, sent_at__lt=end).count()


def _finish(message: BotMessage, status: str, now: datetime | None = None) -> None:
    message.status = status
    message.sent_at = now
    message.save(update_fields=["status", "sent_at", "attempts", "send_after"])


def _claim(message: BotMessage, now: datetime) -> bool:
    """Lease a queued row so a second worker process cannot send it too; released by _finish or a retry."""
    claimed = BotMessage.objects.filter(pk=message.pk, status=BotMessage.Status.QUEUED,
                                        send_after=message.send_after).update(send_after=now + LEASE)
    if claimed:
        message.send_after = now + LEASE
    return bool(claimed)


def _pace(last: float | None) -> float:
    """At most BROADCAST_RATE sends a second (spec E12.6): sleeps off the rest of the interval since `last`."""
    if last is not None:
        wait = last + 1 / settings.BROADCAST_RATE - clock.monotonic()
        if wait > 0:
            clock.sleep(wait)
    return clock.monotonic()


def author_market(question):
    """Called inside the transaction that first publishes a public market."""
    if (not question.creator_id or question.parent_id or question.group_id or question.hidden_at
            or question.kind != Question.Kind.LMSR or not question.accepting_entries):
        return
    from .models import ContactRestriction
    denied = ContactRestriction.objects.filter(owner_id=question.creator_id, allow_markets=False).values("target_id")
    followers = Trader.objects.filter(author_subscriptions__author_id=question.creator_id).exclude(
        user__is_active=False).exclude(pk__in=denied)
    for follower in followers.iterator():
        enqueue(follower, "author_market", f"author:{question.pk}:{follower.pk}",
                f"Новый рынок · {question.creator.display_name}", f"«{question.title}»",
                question=question, payload={"reply_markup": market_button(question)})


def _friend_message_allowed(message):
    if message.kind in ("author_market", "friend_market") and message.question:
        creator = message.question.creator_id
        if (message.kind == "author_market" or message.key.startswith(f"friends:{creator}:")) and (
                message.trader.restricted_by.filter(owner_id=creator, allow_markets=False).exists()):
            return False
    if message.kind == "author_market":
        q = message.question
        return bool(q and q.accepting_entries and not q.group_id and not q.hidden_at
                    and message.trader.author_subscriptions.filter(author_id=q.creator_id).exists())
    if message.kind != "friend_market":
        return True
    from .friends import accepted_ids
    sender = int(message.key.split(":")[1])
    return (message.question is not None and message.question.group_id is None
            and not message.question.hidden_at and message.question.accepting_entries
            and sender in accepted_ids(message.trader)
            and message.trader.author_subscriptions.filter(author_id=sender).exists())


def flush(now: datetime | None = None) -> dict:
    """Send due queued bot messages. Telegram errors are retried on later ticks, never raised.

    A 403 (the bot is blocked, the account is deleted) fails the message at once, without retries.
    Sends are paced to BROADCAST_RATE a second; broadcast messages take at most BROADCAST_FLUSH_SECONDS of
    sending per call, the rest waits for the next worker tick, so one call stays shorter than the tick.
    """
    now = now or timezone.now()
    done = {"sent": 0, "skipped": 0, "failed": 0, "postponed": 0}
    due = BotMessage.objects.filter(status=BotMessage.Status.QUEUED, send_after__lte=now)
    wake = _quiet_until(now)
    if wake is not None:
        done["postponed"] = due.update(send_after=wake)
        return done
    broadcast_budget = settings.BROADCAST_RATE * BROADCAST_FLUSH_SECONDS
    last_send = None
    for message in due.select_related("trader", "question").order_by("send_after", "id"):
        if message.kind == BROADCAST_KIND and broadcast_budget <= 0:
            continue
        if not _claim(message, now):
            continue
        trader = message.trader
        # Switches, the level and the quiet mode are checked again: they may have changed since queueing.
        if (not trader.telegram_chat_id or not _friend_message_allowed(message)
                or not bot_allowed(trader, message.kind, message.question)
                or (message.question and not can_access(trader, message.question))):
            _finish(message, BotMessage.Status.SKIPPED)
            done["skipped"] += 1
            continue
        if message.kind not in MANDATORY_KINDS and sent_today(trader.pk, now) >= settings.NOTIFY_DAILY_CAP:
            # Over the cap optional notices are dropped, not piled up for tomorrow.
            _finish(message, BotMessage.Status.SKIPPED)
            done["skipped"] += 1
            continue
        if message.kind == BROADCAST_KIND:
            broadcast_budget -= 1
        last_send = _pace(last_send)
        try:
            telegram.send(trader.telegram_chat_id, message.text, **(message.payload or {}))
        except telegram.TelegramError as exc:
            if exc.status != 403:
                _retry_later(message, now, done)
                continue
            # Blocked or deleted: Telegram will say the same next time, so no retries.
            log.info("bot message %s: trader %s is unreachable (403)", message.pk, trader.pk)
            message.attempts += 1
            _finish(message, BotMessage.Status.FAILED)
            done["failed"] += 1
            continue
        except Exception:  # noqa: BLE001 - Telegram may be down; retried next tick
            _retry_later(message, now, done)
            continue
        _finish(message, BotMessage.Status.SENT, now)
        done["sent"] += 1
        if message.kind == BROADCAST_KIND:
            _broadcast_sent(message)
    return done


def _retry_later(message: BotMessage, now: datetime, done: dict) -> None:
    """A failed send: retried with a growing delay, failed after MAX_ATTEMPTS."""
    from .worker_metrics import record_telegram_failure
    record_telegram_failure('notifications')
    log.warning("bot message %s to trader %s failed", message.pk, message.trader_id, exc_info=True)
    message.attempts += 1
    if message.attempts >= MAX_ATTEMPTS:
        _finish(message, BotMessage.Status.FAILED)
        done["failed"] += 1
    else:
        message.send_after = now + timedelta(minutes=message.attempts)
        message.save(update_fields=["attempts", "send_after"])


# --- detectors run by the worker ---------------------------------------------------------------

def _position_text(trader: Trader, question: Question) -> str:
    pos = Position.objects.filter(trader=trader, question=question).first()
    if not pos:
        return ""
    sides = [f"{label} на {coins(spent)}" for label, shares, spent in
             (("ДА", pos.yes_shares, pos.yes_spent), ("НЕТ", pos.no_shares, pos.no_spent)) if shares > 0]
    return f" У тебя {' и '.join(sides)}." if sides else ""


def _open_markets(now: datetime):
    return Question.objects.filter(kind=Question.Kind.LMSR, status=Question.Status.OPEN, hidden_at__isnull=True, publication_state="approved").filter(
        Q(deadline__isnull=True) | Q(deadline__gt=now))


def _explicit_all(root: Question):
    return MarketNotifyLevel.objects.filter(question=root, level=MarketNotifyLevel.Level.ALL).values_list(
        "trader_id", flat=True)


def detect_moves(now: datetime | None = None) -> int:
    """Tracked market moved NOTIFY_MOVE_POINTS+ p.p. in 24 h: one notice per user, market and Moscow day."""
    now = now or timezone.now()
    since = now - timedelta(hours=24)
    day = timezone.localtime(now, MSK).date().isoformat()
    created = 0
    markets = (_open_markets(now).select_related("parent")
               .filter(pk__in=Trade.objects.filter(created_at__gte=since).values("question_id")))
    for question in markets:
        before = (Trade.objects.filter(question=question, created_at__lt=since).order_by("created_at", "id")
                  .values_list("prob_after", flat=True).last())
        if before is None:
            before = question.initial_prob
        current = question.prob
        points = round(abs(current - before) * 100, 6)
        if points < settings.NOTIFY_MOVE_POINTS:
            continue
        root = question.parent or question
        verb, arrow = ("выросла", "▲") if current > before else ("упала", "▼")
        # Followers (the star) and whoever set the bell to «Всё» without one.
        ids = set(MarketSubscription.objects.filter(question__in=[question, root]).values_list("trader_id", flat=True))
        ids.update(_explicit_all(root))
        for trader in Trader.objects.filter(pk__in=ids).order_by("pk"):
            key = f"moves:{root.pk}:{trader.pk}:{day}"
            if Notification.objects.filter(key=key).exists() or not can_access(trader, root):
                continue
            text = (f"вероятность {verb} до {round(current * 100)}% ({arrow} {round(points)} за сутки)."
                    + _position_text(trader, question))
            enqueue(trader, "moves", key, f"{short(question.title)}:", text, question=root,
                    payload={"reply_markup": market_button(root)}, now=now)
            created += 1
    return created


def detect_closing(now: datetime | None = None) -> int:
    """Betting ends within NOTIFY_CLOSING_HOURS: once per user and market, for followers and holders, not the creator."""
    now = now or timezone.now()
    window = now + timedelta(hours=settings.NOTIFY_CLOSING_HOURS)
    created = 0
    for question in _open_markets(now).filter(parent__isnull=True, deadline__lte=window):
        family_q = Q(question=question) | Q(question__parent=question)
        ids = set(MarketSubscription.objects.filter(family_q).values_list("trader_id", flat=True))
        ids.update(Position.objects.filter(family_q).filter(Q(yes_shares__gt=0) | Q(no_shares__gt=0))
                   .values_list("trader_id", flat=True))
        ids.update(_explicit_all(question))
        ids.discard(question.creator_id)
        hours = max(1, math.ceil((question.deadline - now).total_seconds() / 3600))
        title = f"Через {hours} {plural(hours, 'час', 'часа', 'часов')}"
        for trader in Trader.objects.filter(pk__in=ids):
            key = f"closing:{question.pk}:{trader.pk}"
            if Notification.objects.filter(key=key).exists() or not can_access(trader, question):
                continue
            enqueue(trader, "closing", key, title, f"закрывается приём прогнозов: «{question.title}»",
                    question=question, payload={"reply_markup": market_button(question)}, now=now)
            created += 1
    return created


# --- events from services (called via transaction.on_commit) ---------------------------------

def _chat_dispute_stage(question: Question) -> str:
    """Who decides the dispute: "moderator" (ordinary market), "admins" (chat market) or "team" (escalated)."""
    if not (question.group_id and question.group.is_chat):
        return "moderator"
    from .models import ChatDisputeReview
    review = ChatDisputeReview.objects.filter(question=question).first()
    return "team" if review and review.escalated_at else "admins"


def dispute_opened(question_id: int) -> None:
    question = Question.objects.select_related("creator", "group").get(pk=question_id)
    if not question.creator:
        return
    who = {"moderator": "модератор разберёт спор", "admins": "спор решат админы чата",
           "team": "спор разберёт команда проекта"}[_chat_dispute_stage(question)]
    enqueue(question.creator, "creator", f"dispute-opened:{question.pk}", "Итог оспорили:",
            f"«{question.title}» — {who}.", question=question,
            payload={"reply_markup": market_button(question)})


def moderator_decided(question_id: int, decision: str, upheld: bool) -> None:
    question = Question.objects.select_related("creator", "group").get(pk=question_id)
    if not question.creator:
        return
    if decision == "cancel":
        verdict = "рынок отменён"
    elif question.submarkets.exists():
        verdict = "итоги по вариантам обновлены" if upheld else "итоги по вариантам подтверждены"
    else:
        verdict = f"итог {'ДА' if decision == 'yes' else 'НЕТ'}"
    if upheld:
        text = f"«{question.title}» — спор признан: {verdict}. Монеты за создание рынка не возвращаются."
    else:
        text = f"«{question.title}» — спор отклонён: {verdict}, как ты и указал."
    title = {"moderator": "Решение модератора:", "admins": "Решение админов чата:",
             "team": "Решение команды проекта:"}[_chat_dispute_stage(question)]
    enqueue(question.creator, "creator", f"moderator:{question.pk}", title, text,
            question=question, payload={"reply_markup": market_button(question)})


def referral_granted(friend_id: int, referrer_id: int) -> None:
    friend, referrer = Trader.objects.get(pk=friend_id), Trader.objects.get(pk=referrer_id)
    n = settings.REFERRAL_PREDICTIONS
    reward = coins(Decimal(settings.REFERRAL_REWARD))
    predictions = f"{n} {plural(n, 'прогноз', 'прогноза', 'прогнозов')}"
    enqueue(referrer, "referral", f"referral:{friend.pk}:referrer", f"{friend.display_name} сделал {predictions} —",
            f"вам обоим по +{reward} монет за приглашение.")
    enqueue(friend, "referral", f"referral:{friend.pk}:friend", f"Ты сделал {predictions} —",
            f"тебе и {referrer.display_name} по +{reward} монет за приглашение.")


# --- «Доска почёта» (spec E12.3, T47); text outside the spec and the mockups --------------------

HONOR_MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}
HONOR_FRAMES = {1: "золотая", 2: "серебряная", 3: "бронзовая"}


def honor_place(top, now: datetime | None = None):
    """Tell one of last week's top-3 about the place: kind `honor`, no switch, muted by the quiet mode.

    Queued at once; the outbox holds it until the quiet hours end (09:00 Moscow).
    """
    from .bot_resolution import app_button
    title = f"{HONOR_MEDALS.get(top.place, '')} Ты на доске почёта!".strip()
    text = (f"{top.place}-е место за прошлую неделю: +{coins(top.profit)} монет прибыли. "
            f"До воскресенья у твоего имени {HONOR_FRAMES.get(top.place, '')} рамка — "
            f"в рейтинге и на карточках твоих рынков.")
    return enqueue(top.trader, "honor", f"honor:{top.week_start.isoformat()}:{top.trader_id}", title, text,
                   payload={"reply_markup": {"inline_keyboard": [[app_button("Открыть рейтинг", "rating")]]}},
                   now=now)


def badge_awarded(badge) -> None:
    """A new badge (spec E12.4): inbox and the bot under the `badges` switch; no market, it would show a side."""
    from .badges import described, title
    from .bot_resolution import app_button
    enqueue(badge.trader, "badges", f"badge:{badge.trader_id}:{badge.kind}", "Новый значок:",
            f"«{title(badge.kind)}» — {described(badge.kind)}.",
            payload={"reply_markup": {"inline_keyboard": [[app_button("Мои значки", "profile")]]}})


# --- 🔕 under a market notice (spec E6.3, phase 3d) ---------------------------------------------

STALE_BUTTON = "Кнопка устарела."
NOT_YOURS = "Эта кнопка не для тебя."
RESTORE_LABEL = "Вернуть"
# In `mute:back:<id>:<previous>`: there was no explicit choice, so `Вернуть` drops ours.
NO_CHOICE = "default"


def owns(data: str) -> bool:
    return data.startswith(MUTE_PREFIX)


def _answer(callback: dict, text: str | None = None) -> None:
    data = {"callback_query_id": callback.get("id")}
    if text:
        data["text"] = text
    try:
        telegram.api("answerCallbackQuery", **data)
    except telegram.TelegramError:
        log.warning("answerCallbackQuery failed")


def _parse(data: str) -> tuple[int, str | None] | None:
    """`mute:<id>` -> (id, None); `mute:back:<id>:<previous>` -> (id, previous); anything else -> None."""
    parts = data[len(MUTE_PREFIX):].split(":")
    if len(parts) == 1 and parts[0].isdigit():
        return int(parts[0]), None
    if (len(parts) == 3 and parts[0] == "back" and parts[1].isdigit()
            and parts[2] in (*notify_levels.LEVELS, NO_CHOICE)):
        return int(parts[1]), parts[2]
    return None


def _rows_without_mute(markup: dict | None) -> list[list[dict]]:
    rows = []
    for row in (markup or {}).get("inline_keyboard") or []:
        kept = [b for b in row if not str(b.get("callback_data") or "").startswith(MUTE_PREFIX)]
        if kept:
            rows.append(kept)
    return rows


def handle_callback(callback: dict) -> None:
    """🔕 sets the market's level to `none` and says so under the notice; `Вернуть` restores the previous choice."""
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    user_id = (callback.get("from") or {}).get("id")
    if user_id is None or chat.get("type") != "private" or chat.get("id") != user_id:
        _answer(callback, NOT_YOURS)
        return
    parsed = _parse(callback.get("data") or "")
    trader = Trader.objects.filter(telegram_chat_id=user_id).first()
    question = Question.objects.select_related("parent").filter(pk=parsed[0]).first() if parsed else None
    question = question and (question.parent or question)
    if trader is None or question is None or not can_access(trader, question):
        _answer(callback, STALE_BUTTON)
        return
    _, previous = parsed
    rows = _rows_without_mute(message.get("reply_markup"))
    text = message.get("text") or ""
    muted = f"\n\n{MUTED_LINE}"
    if previous is None:
        chosen = (MarketNotifyLevel.objects.filter(trader=trader, question=question)
                  .values_list("level", flat=True).first())
        notify_levels.set_level(trader, question, MarketNotifyLevel.Level.NONE)
        text = text if text.endswith(muted) else text + muted
        rows.append([{"text": RESTORE_LABEL,
                      "callback_data": f"{MUTE_PREFIX}back:{question.pk}:{chosen or NO_CHOICE}"}])
    else:
        if previous == NO_CHOICE:
            notify_levels.forget_level(trader, question)
        else:
            notify_levels.set_level(trader, question, previous)
        text = text.removesuffix(muted)
        rows.append(_mute_row(question.pk))
    _answer(callback)
    edit = {"chat_id": user_id, "message_id": message.get("message_id"), "reply_markup": {"inline_keyboard": rows}}
    try:
        if message.get("text"):
            telegram.api("editMessageText", text=text, **edit)
        else:
            telegram.api("editMessageReplyMarkup", **edit)
    except telegram.TelegramError:
        # The level is already changed; an old message Telegram will not edit any more is harmless.
        log.warning("mute: message %s not edited", message.get("message_id"))


# --- one message to everyone (spec E12.6, T51) ------------------------------------------------

# Latin letters, digits and hyphens; a trailing `-m<id>` would read as the market in `bc_<name>-m<id>`.
BROADCAST_NAME = re.compile(r"^[A-Za-z0-9-]{1,32}$")
BROADCAST_KEY = "broadcast:{name}:{trader}"
# `--only` previews never take the real message's key, so the real run still reaches the tester.
BROADCAST_PREVIEW_KEY = "broadcast-preview:{name}:{trader}:{stamp}"
BROADCAST_PREFIX = "bcast:"
BROADCAST_OFF = f"{BROADCAST_PREFIX}off"
BROADCAST_OFF_LABEL = "Не присылать"
BROADCAST_OFF_DONE = "Хорошо, больше таких сообщений не пришлю."
BROADCAST_OPEN_MARKET = "Открыть рынок"
BROADCAST_OPEN_FEED = "Открыть ленту"


def valid_broadcast_name(name: str) -> bool:
    return bool(BROADCAST_NAME.match(name)) and not re.search(r"-m\d+$", name)


def broadcast_market(pk: int, now: datetime | None = None) -> Question | None:
    """An open market of the public feed (no group, top-level, not hidden) that the button may lead to."""
    from .access import visible_questions
    now = now or timezone.now()
    return (visible_questions(None).filter(pk=pk, kind=Question.Kind.LMSR, parent__isnull=True, hidden_at__isnull=True,
                                           status=Question.Status.OPEN)
            .filter(Q(deadline__isnull=True) | Q(deadline__gt=now)).first())


def broadcast_link(name: str, question: Question | None = None) -> str:
    param = f"bc_{name}" + (f"-m{question.pk}" if question is not None else "")
    return f"https://t.me/{settings.TELEGRAM_BOT_USERNAME}/{settings.TELEGRAM_APP_NAME}?startapp={param}"


def broadcast_payload(name: str, question: Question | None = None) -> dict:
    """Two buttons under the text: open (the market or the feed, labelled for analytics) and «Не присылать»."""
    label = BROADCAST_OPEN_MARKET if question is not None else BROADCAST_OPEN_FEED
    return {"reply_markup": {"inline_keyboard": [
        [{"text": label, "url": broadcast_link(name, question)}],
        [{"text": BROADCAST_OFF_LABEL, "callback_data": BROADCAST_OFF}],
    ]}}


def broadcast_recipients() -> list[Trader]:
    """Everyone with the bot except who opted out of broadcasts or turned the quiet mode on."""
    traders = Trader.objects.filter(telegram_chat_id__isnull=False).order_by("pk")
    return [trader for trader in traders if bot_allowed(trader, BROADCAST_KIND)]


def broadcast_keys(traders: list[Trader], name: str, *, preview: bool = False,
                   now: datetime | None = None) -> dict[int, str]:
    if preview:
        stamp = int((now or timezone.now()).timestamp())
        return {t.pk: BROADCAST_PREVIEW_KEY.format(name=name, trader=t.pk, stamp=stamp) for t in traders}
    return {t.pk: BROADCAST_KEY.format(name=name, trader=t.pk) for t in traders}


def broadcast_pending(traders: list[Trader], name: str) -> list[Trader]:
    """Who has no message of this broadcast yet: a repeated name writes to nobody twice."""
    keys = broadcast_keys(traders, name)
    taken = set(BotMessage.objects.filter(key__in=keys.values()).values_list("key", flat=True))
    return [t for t in traders if keys[t.pk] not in taken]


def queue_broadcast(traders: list[Trader], name: str, text: str, payload: dict, *, preview: bool = False,
                    now: datetime | None = None) -> int:
    """Bot messages of the `broadcast` kind, no inbox notice; returns how many were queued now."""
    now = now or timezone.now()
    if not preview:
        traders = broadcast_pending(traders, name)
    keys = broadcast_keys(traders, name, preview=preview, now=now)
    rows = [BotMessage(trader=t, kind=BROADCAST_KIND, key=keys[t.pk], text=text, payload=payload, send_after=now)
            for t in traders]
    BotMessage.objects.bulk_create(rows, batch_size=500, ignore_conflicts=True)
    return len(rows)


def _broadcast_sent(message: BotMessage) -> None:
    prefix, _, rest = message.key.partition(":")
    if prefix == "broadcast":  # previews are not counted
        from .events import BROADCAST_SENT, log_event
        log_event(message.trader, BROADCAST_SENT, {"name": rest.rpartition(":")[0]})


def owns_broadcast(data: str) -> bool:
    return data.startswith(BROADCAST_PREFIX)


def handle_broadcast_callback(callback: dict) -> None:
    """«Не присылать»: no more broadcasts for this person, ever; the button goes away from the message."""
    from django.db import transaction
    from .events import BROADCAST_OPTOUT, log_event
    message = callback.get("message") or {}
    chat = message.get("chat") or {}
    user_id = (callback.get("from") or {}).get("id")
    if user_id is None or chat.get("type") != "private" or chat.get("id") != user_id:
        _answer(callback, NOT_YOURS)
        return
    if (callback.get("data") or "") != BROADCAST_OFF:
        _answer(callback, STALE_BUTTON)
        return
    with transaction.atomic():
        trader = Trader.objects.select_for_update().filter(telegram_chat_id=user_id).first()
        changed = trader is not None and kind_enabled(trader, BROADCAST_KIND)
        if changed:
            trader.notify_prefs = {**(trader.notify_prefs or {}), BROADCAST_KIND: False}
            trader.save(update_fields=["notify_prefs"])
    if trader is None:
        _answer(callback, STALE_BUTTON)
        return
    if changed:
        log_event(trader, BROADCAST_OPTOUT, {})
    _answer(callback, BROADCAST_OFF_DONE)
    rows = []
    for row in (message.get("reply_markup") or {}).get("inline_keyboard") or []:
        kept = [b for b in row if not str(b.get("callback_data") or "").startswith(BROADCAST_PREFIX)]
        if kept:
            rows.append(kept)
    try:
        telegram.api("editMessageReplyMarkup", chat_id=user_id, message_id=message.get("message_id"),
                     reply_markup={"inline_keyboard": rows})
    except telegram.TelegramError:
        # The opt-out is saved; an old message Telegram will not edit any more is harmless.
        log.warning("broadcast: message %s not edited", message.get("message_id"))
