"""Daily numbers for the team in the moderation bot (asked for 18.12.2026): who came, from where, who played.

Once a Moscow day after DAILY_DIGEST_HOUR `run_premoderation` sends yesterday's numbers to everyone in
MODERATION_ADMIN_IDS; `manage.py daily_digest` prints or sends any day by hand. Read-only. The message goes to the
team only: inviters are named, nobody's bets are.
"""
from __future__ import annotations

import logging
import re
from collections import Counter
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from .events import log_event
from .models import Event, Group, Question, ReferralReward, Trade, Trader

log = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")
RUN_EVENT = "daily_digest"
WEEKDAYS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")
MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
          "ноября", "декабря")
TOP_INVITERS = 3

# Where a newcomer came from, by the Mini App's start_param (miniapp_auth.py, share.py).
SOURCES = (
    ("invite", "по приглашениям"), ("market", "по ссылкам на рынки"), ("brag", "по карточкам выигрыша"),
    ("challenge", "по вызовам"), ("chat", "из чатов"), ("broadcast", "из рассылки"), ("direct", "напрямую"),
    ("other", "по другим ссылкам"),
)
_REF_MARKET = re.compile(r"^ref_[^-]+-m\d+$")
_REF_BRAG = re.compile(r"^ref_[^-]+-b\d+$")


def source(start_param: str | None) -> str:
    p = (start_param or "").strip()
    if not p:
        return "direct"
    if _REF_MARKET.match(p):
        return "market"
    if _REF_BRAG.match(p):
        return "brag"
    if p.startswith("ref_"):
        return "invite"
    for prefix, kind in (("ch_", "challenge"), ("chat_", "chat"), ("bc_", "broadcast")):
        if p.startswith(prefix):
            return kind
    return "other"


def bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=MSK)
    return start, start + timedelta(days=1)


def numbers(day: date) -> dict:
    """The day's numbers (Moscow) and the state of the feed at the moment of the call."""
    start, end = bounds(day)
    in_day = {"created_at__gte": start, "created_at__lt": end}
    players = Trader.objects.filter(telegram_chat_id__isnull=False)
    new = players.filter(**in_day)

    opens = list(Event.objects.filter(name="app_open", **in_day).values_list("trader_id", "props"))
    sources = Counter(source((props or {}).get("start_param")) for _, props in opens if (props or {}).get("new"))
    visitors = {pk for pk, _ in opens if pk}
    new_ids = set(new.values_list("pk", flat=True))

    buys = Trade.objects.filter(shares__gt=0, **in_day)
    markets = Question.objects.filter(parent__isnull=True, creator__isnull=False, **in_day)
    in_chats = markets.filter(group__kind="chat").count()

    inviters = Counter(new.filter(referred_by__isnull=False).values_list("referred_by_id", flat=True))
    shown = {t.pk: t.display_name for t in Trader.objects.filter(pk__in=list(inviters))}
    top = [(shown.get(pk) or f"#{pk}", n) for pk, n in inviters.most_common(TOP_INVITERS)]

    return {
        "day": day,
        "new": len(new_ids),
        "sources": sources,
        "visitors": len(visitors),
        "returning": len(visitors - new_ids),
        "forecasters": buys.values("trader").distinct().count(),
        "forecasts": buys.count(),
        "markets": markets.count(),
        "markets_chat": in_chats,
        "top_inviters": top,
        "shares": Event.objects.filter(name__in=("share", "brag_share"), **in_day).count(),
        "link_opens": sum(1 for _, props in opens if source((props or {}).get("start_param")) not in ("direct",)),
        "referral_rewards": ReferralReward.objects.filter(granted=True, **in_day).count(),
        "chats_new": Group.objects.filter(kind="chat", **in_day).count(),
    }


def state() -> dict:
    """What is in the feed and the queues right now, plus totals."""
    from . import feed_drafts, giveaway
    now = timezone.now()
    feed = feed_drafts.open_feed(now)
    public = Question.objects.filter(parent__isnull=True).exclude(group__kind="chat")
    result = {
        "open": feed.count(),
        "closing": feed.filter(deadline__gt=now, deadline__lte=now + timedelta(days=1)).count(),
        "waiting_outcome": public.filter(status=Question.Status.CLOSED, resolution_state="").count(),
        "waiting_moderator": public.filter(status=Question.Status.OPEN,
                                           publication_state=Question.Publication.REVIEW).count(),
        "drafts": feed_drafts.live_drafts(now).count(),
        "chats": Group.objects.filter(kind="chat", bot_active=True).count(),
        "accounts": Trader.objects.filter(telegram_chat_id__isnull=False).count(),
        "ever_forecasted": Trade.objects.filter(shares__gt=0).values("trader").distinct().count(),
        "giveaway": None,
    }
    if giveaway.visible(now):
        table = giveaway.standings()
        rows = giveaway.ticket_list(table)
        result["giveaway"] = {
            "participants": len(rows),
            "tickets": rows[-1][3] if rows else 0,
            "almost": sum(1 for s in table.values() if s.forecasts and not s.plays and not s.excluded),
        }
    return result


def _was(today: int, before: int) -> str:
    return f"{today} (накануне {before})"


def title(day: date) -> str:
    return f"📊 Сводка за {day.day} {MONTHS[day.month - 1]}, {WEEKDAYS[day.weekday()]}"


def text(day: date, *, partial: bool = False) -> str:
    n, prev, s = numbers(day), numbers(day - timedelta(days=1)), state()
    lines = [title(day) + (" — пока неполная" if partial else ""), ""]
    came = ", ".join(f"{label} {n['sources'][key]}" for key, label in SOURCES if n["sources"].get(key))
    lines += [
        "Люди",
        f"• Новых: {_was(n['new'], prev['new'])}" + (f" — {came}" if came else ""),
        f"• Заходили: {_was(n['visitors'], prev['visitors'])}, из них вернулись {n['returning']}",
        f"• Сделали прогноз: {_was(n['forecasters'], prev['forecasters'])}, прогнозов {n['forecasts']}",
        f"• Создали рынков: {n['markets']}" + (f" (в чатах {n['markets_chat']})" if n["markets_chat"] else ""),
        "",
        "Рост",
        "• Пригласили больше всех: " + (", ".join(f"{name} — {k}" for name, k in n["top_inviters"]) or "никто"),
        f"• Нажали «Поделиться»: {n['shares']}, открыли приложение по ссылкам: {n['link_opens']}",
        f"• Наград за друзей: {n['referral_rewards']}",
    ]
    if s["giveaway"]:
        g = s["giveaway"]
        lines += ["", "Розыгрыш",
                  f"• Участвуют: {g['participants']}, билетов: {g['tickets']}",
                  f"• Начали, но не дотянули до порога: {g['almost']}"]
    lines += [
        "",
        "Лента сейчас",
        f"• Открытых рынков: {s['open']}, закроются за сутки: {s['closing']}",
        f"• Ждут итога от авторов: {s['waiting_outcome']}, ждут модератора: {s['waiting_moderator']}, "
        f"черновиков ИИ: {s['drafts']}",
        f"• Чатов с ботом: {s['chats']}" + (f" (+{n['chats_new']})" if n["chats_new"] else ""),
        "",
        f"Всего: аккаунтов {s['accounts']}, хоть раз сделали прогноз {s['ever_forecasted']}.",
    ]
    return "\n".join(lines)


def send(body: str) -> int:
    """To everyone in MODERATION_ADMIN_IDS; returns how many got it. A failure for one admin never stops the rest."""
    from . import moderation_bot as bot
    sent = 0
    for admin in settings.MODERATION_ADMIN_IDS:
        try:
            bot.send(int(admin), body)
            sent += 1
        except (bot.ModerationTelegramError, ValueError):
            log.warning("daily digest: not delivered to one admin")
    return sent


def enabled() -> bool:
    return bool(settings.DAILY_DIGEST_ENABLED and settings.MODERATION_BOT_TOKEN and settings.MODERATION_ADMIN_IDS)


def tick(now: datetime | None = None) -> int:
    """One step of `run_premoderation`: yesterday's numbers once a Moscow day after DAILY_DIGEST_HOUR."""
    now = now or timezone.now()
    local = timezone.localtime(now, MSK)
    if not enabled() or local.hour < settings.DAILY_DIGEST_HOUR:
        return 0
    midnight = datetime.combine(local.date(), time.min, tzinfo=MSK)
    if Event.objects.filter(name=RUN_EVENT, created_at__gte=midnight).exists():
        return 0
    day = local.date() - timedelta(days=1)
    # Mark first: a crash after sending must not send it again in ten seconds.
    event = log_event(None, RUN_EVENT, {"day": day.isoformat()})
    sent = send(text(day))
    event.props = {**event.props, "sent": sent}
    event.save(update_fields=["props"])
    return sent
