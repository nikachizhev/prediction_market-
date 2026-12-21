"""Drafts of markets for the public feed (spec E9.6, phase 3f): AI prepares, a person on the team publishes.

The daily worker and manual command delegate to the same ranked news generator.
Every new draft links to a dated story. Only a moderator can create a market.

Today's request is remembered by a `feed_drafts_request` event written before the HTTP call, so a failed or
crashed request is not repeated the same day. The call runs outside transactions in `run_premoderation`.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, time, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import bot_draft, moderation, services
from . import moderation_bot as bot
from .access import visible_questions
from .ai_resolution import _safe_url
from .events import FEED_DRAFT_CREATED, FEED_DRAFT_OFFERED, FEED_DRAFT_SKIPPED, log_event
from .models import CATEGORIES, Event, MarketDraft, ModerationContact, Question, Trader
from .services import MarketError
from .similar import stems

log = logging.getLogger(__name__)

MSK = ZoneInfo("Europe/Moscow")
RUN_EVENT = "feed_drafts_request"   # one per Moscow day: {result: pending|ok|error, offered, dropped, reason}
MANUAL_EVENT = "feed_drafts_manual"  # `manage.py feed_drafts_now`: same props, never blocks the daily request
MANUAL_MAX = 20
TITLE_MIN, TITLE_MAX = 10, 120
RULES_MIN, RULES_MAX = 15, 1000
SOURCE_NAME_MAX = 120               # Question.ai_source
PROMPT_TITLES = 100                 # open feed markets named to the model
COMPARE_TITLES = 500                # open feed markets compared locally, as in similar.py
# DeepSeek V4.1 thinks before answering; unbounded, it spent 3–9k tokens on thinking and left no answer
# (finish_reason "length", 17.12.2026). With thinking off it writes its notes into the answer before the JSON.
# So: short thinking and room for it — 8 markets took ~4k thinking + ~1k answer tokens, 15 markets ~12k + ~2k
# and sometimes more than 16k (18.12.2026). Tokens are cheap here: a run is ~$0.045, mostly the web search.
REASONING = {"effort": "low"}
MAX_TOKENS = 32000
SEARCH_RESULTS = 10
ITEM_KEYS = {"question", "rules", "category", "closes_at", "resolves_at", "source"}
TEMPERATURE = 0.7                   # livelier questions; every answer is still checked strictly
# Words of the question templates the prompt asks for. Two drafts on one template are not the same market:
# «Наберёт ли клип A 20 млн просмотров к вечеру?» and «Наберёт ли ролик B 3 млн просмотров к вечеру?» share half
# their stems. So drafts are compared by what is left — names and titles; similar.py is left as it is.
_TEMPLATE_STEMS = stems(
    "наберёт наберет наберут просмотров просмотры просмотра миллионов миллиона тысяч тысячи млн тыс "
    "вечеру утру вечера утра конца победит победят обыграет обыграют выиграет выиграют проиграет сыграет "
    "забьёт забьет забьют матче матча матч гола голов голы мяча мячей разницей счётом счетом "
    "минимум максимум более менее чарте чарта топе первое место войдёт войдет выйдет")


def topic(title: str) -> frozenset[str]:
    return stems(title) - _TEMPLATE_STEMS


_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)
_MOMENT = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?$")

# Forbidden topics (spec E3, decided 25.10.2026), checked on the question and the rules before anyone sees them.
# A rough word filter, not a judge: the usual check before publication still runs on the created market.
_FORBIDDEN = {
    "health": r"здоров|болезн|болеет|заболе|больниц|госпитализ|травм|умер(ла|ли|ло)?\b|умрет|смерт|скончал|скончает|погиб|"
              r"похорон|диагноз|инсульт|инфаркт|реанимац|died\b|dies\b|death",
    "violence": r"убий|убьет|убит|нападени|напал|теракт|террор|войн|военн|обстрел|взрыв|стрельб|насили|драк[аиеуо]\b|"
                r"дракой|драках|бомбеж|бомбардировк|мобилизац|сво\b|killed|war\b",
    "politics": r"выбор(ы|ах|ов|ам)\b|президент|министр|депутат|госдум|парламент|сенат|полити|санкци|митинг|"
                r"протест(ы|ов|ах|а|ам)?\b|правительств|губернатор|мэр(а|ом|у|ия|ии)?\b|кремл|путин|трамп|зеленск|байден|нато\b|"
                r"оон\b|референдум|импичмент|законопроект|election|president|trump|putin",
}
# No "private" here: celebrities' private life is allowed (spec, «Запрещённые темы», 18.12.2026), and drafts
# come from public web search, not about private people. Premoderation still checks every created market.
_FORBIDDEN_RE = {topic: re.compile(r"\b(?:" + pattern + ")", re.IGNORECASE) for topic, pattern in _FORBIDDEN.items()}


class NoAnswer(Exception):
    """The model gave nothing usable: no drafts today."""


def enabled() -> bool:
    return bool(settings.FEED_DRAFTS_ENABLED and settings.AI_RESOLVE_API_KEY and settings.AI_RESOLVE_MODEL)


def _midnight(now: datetime) -> datetime:
    return datetime.combine(timezone.localtime(now, MSK).date(), time.min, tzinfo=MSK)


def due(now: datetime) -> bool:
    """On, past FEED_DRAFTS_HOUR in Moscow, and no request yet today (a failed one counts too)."""
    if not enabled() or timezone.localtime(now, MSK).hour < settings.FEED_DRAFTS_HOUR:
        return False
    return not Event.objects.filter(name=RUN_EVENT, created_at__gte=_midnight(now)).exists()


# --- what the model gets ------------------------------------------------------------------------

def open_feed(now: datetime):
    """Open markets of the public feed anyone may bet on, newest first (never a chat's)."""
    return (visible_questions().filter(kind=Question.Kind.LMSR, hidden_at__isnull=True, parent__isnull=True,
                                       status=Question.Status.OPEN)
            .exclude(group__kind="chat").filter(Q(deadline__isnull=True) | Q(deadline__gt=now))
            .order_by("-created_at", "-id"))


def live_drafts(now: datetime):
    """Feed drafts still waiting for a moderator."""
    return MarketDraft.objects.filter(feed=True, question__isnull=True, skipped_at__isnull=True, expires_at__gt=now)


def recent_drafts(now: datetime):
    """Feed drafts of the last FEED_DRAFTS_HOURS in any state, and every live one.

    Not only live ones: a draft a moderator skipped must not come back, and one turned into a market may still
    wait for its check, so neither `live_drafts` nor `open_feed` lists it.
    """
    since = now - timedelta(hours=settings.FEED_DRAFTS_HOURS)
    return MarketDraft.objects.filter(feed=True).filter(
        Q(created_at__gte=since) | Q(question__isnull=True, skipped_at__isnull=True, expires_at__gt=now))


def unpublished_feed(now: datetime):
    """Public-feed markets still waiting for (or failing) their check: taken already, yet not in `open_feed`.

    Compared locally only — a title nobody has checked yet never goes to the model.
    """
    return (Question.objects.filter(kind=Question.Kind.LMSR, parent__isnull=True, status=Question.Status.OPEN)
            .exclude(publication_state=Question.Publication.APPROVED).exclude(group__kind="chat")
            .filter(Q(deadline__isnull=True) | Q(deadline__gt=now)))


def search_payload(prompt: str, data: dict) -> dict:
    return {
        "model": settings.AI_RESOLVE_MODEL,
        "messages": [{"role": "system", "content": prompt},
                     {"role": "user", "content": json.dumps(data, ensure_ascii=False)}],
        "tools": [{"type": "openrouter:web_search",
                   "parameters": {"engine": settings.AI_RESOLVE_ENGINE, "max_results": SEARCH_RESULTS}}],
        "temperature": TEMPERATURE,
        "reasoning": REASONING,
        "max_tokens": MAX_TOKENS,
    }


def send_request(payload: dict) -> dict:
    """One request with web search. Never retry a paid call here."""
    try:
        response = requests.post(f"{settings.AI_RESOLVE_URL.rstrip('/')}/chat/completions",
                                 json=payload, timeout=(5, settings.FEED_DRAFTS_TIMEOUT),
                                 headers={"Authorization": f"Bearer {settings.AI_RESOLVE_API_KEY}"})
        response.raise_for_status()
        message = response.json()["choices"][0]["message"]
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
        # Never log the exception text: it may hold the request's headers.
        raise NoAnswer(type(exc).__name__) from None
    if not isinstance(message, dict):
        raise NoAnswer("message")
    return message


# --- checking the answer ------------------------------------------------------------------------

def _moment(value) -> datetime | None:
    """YYYY-MM-DDTHH:MM, Moscow time when no zone is given."""
    if not isinstance(value, str) or not _MOMENT.match(value.strip()):
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if timezone.is_naive(moment):
        moment = moment.replace(tzinfo=MSK)
    return moment.replace(second=0, microsecond=0)


def _category(value) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip().casefold()
    for slug, label in CATEGORIES:
        if value in (slug, label.casefold()):
            return slug
    return None


def forbidden_topic(text: str) -> str | None:
    text = (text or "").lower().replace("ё", "е")
    for topic, pattern in _FORBIDDEN_RE.items():
        if pattern.search(text):
            return topic
    return None


def source_name(url: str) -> str:
    """`Question.ai_source`: the site's name, without a link (create_market refuses «://»)."""
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return host[:SOURCE_NAME_MAX]


def check_item(item, cited: set[str], now: datetime) -> tuple[dict | None, str]:
    """One proposed market: (fields, "") or (None, why it was dropped)."""
    if not isinstance(item, dict) or set(item) != ITEM_KEYS:
        return None, "schema"
    title, rules = item["question"], item["rules"]
    if not isinstance(title, str) or not isinstance(rules, str):
        return None, "schema"
    title = " ".join(title.split())
    rules = "\n".join(line.strip() for line in rules.strip().splitlines() if line.strip())
    if not TITLE_MIN <= len(title) <= TITLE_MAX or not RULES_MIN <= len(rules) <= RULES_MAX:
        return None, "length"
    category = _category(item["category"])
    if category is None:
        return None, "category"
    closes_at, resolves_at = _moment(item["closes_at"]), _moment(item["resolves_at"])
    if closes_at is None or resolves_at is None:
        return None, "dates"
    try:
        services.check_market_fields(title=title, criteria=rules, category=category, closes_at=closes_at,
                                     resolves_at=resolves_at, now=now)
    except MarketError:
        return None, "dates"
    url = item["source"]
    # Only a page the search really returned: the model can't make up a source, and a page can't plant one.
    if not _safe_url(url) or url not in cited or not source_name(url):
        return None, "source"
    if forbidden_topic(f"{title}\n{rules}"):
        return None, "forbidden"
    return {"title": title, "criteria": rules, "category": category, "closes_at": closes_at.astimezone(MSK),
            "resolves_at": resolves_at.astimezone(MSK), "source_url": url, "ai_source": source_name(url)}, ""


def proposed_items(message: dict) -> list:
    content = message.get("content")
    if not isinstance(content, str):
        raise NoAnswer("content")
    match = _FENCE.match(content)
    try:
        data = json.loads(match.group(1) if match else content)
    except ValueError:
        raise NoAnswer("json") from None
    if not isinstance(data, dict) or set(data) != {"markets"} or not isinstance(data["markets"], list):
        raise NoAnswer("schema")
    return data["markets"]


def taken_titles(now: datetime) -> list[str]:
    """These include unchecked markets and must stay local."""
    titles = list(open_feed(now).values_list("title", flat=True)[:COMPARE_TITLES])
    titles.extend(recent_drafts(now).values_list("title", flat=True))
    titles.extend(unpublished_feed(now).values_list("title", flat=True)[:COMPARE_TITLES])
    return titles


# --- the daily step -----------------------------------------------------------------------------

def _claim(now: datetime) -> Event | None:
    """Today's mark, written before the HTTP call. `run_premoderation` is one process (pm-premoderation)."""
    if Event.objects.filter(name=RUN_EVENT, created_at__gte=_midnight(now)).exists():
        return None
    return log_event(None, RUN_EVENT, {"result": "pending"})


def _save(event: Event, **props) -> None:
    event.props = {**event.props, **props}
    event.save(update_fields=["props"])


def tick(now: datetime | None = None) -> int:
    """One step of `run_premoderation`: today's drafts if it's time; returns how many were offered."""
    now = now or timezone.now()
    if not due(now):
        return 0
    event = _claim(now)
    if event is None:
        return 0
    return _generate(event, now)


def run_now(count: int, now: datetime | None = None) -> dict:
    """An extra request right now, for the team to see what the model offers (`manage.py feed_drafts_now`).

    Keeps at most `count` ranked drafts. Moderators get the usual previews. Recorded
    as MANUAL_EVENT, so the daily request still runs. Returns the event's props.
    """
    if not enabled():
        raise NoAnswer("disabled")
    count = max(1, min(int(count), MANUAL_MAX))
    now = now or timezone.now()
    event = log_event(None, MANUAL_EVENT, {"result": "pending", "wanted": count})
    _generate(event, now, count)
    event.refresh_from_db()
    return event.props


def _generate(event: Event, now: datetime, count: int | None = None) -> int:
    from sources import news_drafts, news_inputs

    stories = []
    try:
        stories = news_inputs.collect(now)
        stats = news_drafts.prepare(stories, count or settings.FEED_DRAFTS_PER_DAY)
    except NoAnswer as exc:
        log.warning("Feed drafts: no usable answer (%s)", exc)
        _save(event, result="error", reason=str(exc), **news_drafts.source_counts(stories))
        return 0
    except Exception as exc:
        _save(event, result="error", reason=type(exc).__name__)
        raise
    _save(event, result="ok", **stats)
    return stats["offered"]


def offer(fields: dict, created: datetime, *, expires_by: datetime | None = None) -> MarketDraft:
    """Persist only validated fields from check_item and optional publisher metadata."""
    expires_at = min(created + timedelta(hours=settings.FEED_DRAFTS_HOURS),
                     fields["closes_at"] - timedelta(hours=settings.MARKET_MIN_HOURS))
    draft = MarketDraft.objects.create(
        code=bot_draft.new_code(), feed=True, assisted=True, shown_cost=settings.MARKET_CREATION_COST,
        expires_at=min(expires_at, expires_by) if expires_by else expires_at, **fields)
    log_event(None, FEED_DRAFT_OFFERED, {"draft": draft.pk, "category": draft.category})
    return draft


# --- the moderation bot -------------------------------------------------------------------------
# Texts outside the spec (E9.6 has no mockups) — shown to the user before merging.

CALLBACK_PREFIX = "fd:"
HEADING = "🗞 ЧЕРНОВИК ДЛЯ ЛЕНТЫ"
CREATE_BUTTON = "Создать за {cost}"
SKIP_BUTTON = "Пропустить"
AI_NOTE = "Итог проверит ИИ."
WHO_PAYS = "Рынок создаётся от вашего имени и за ваши монеты, проходит обычную проверку перед публикацией."
CREATED = "✅ Создан: «{title}»\nАвтор: {who}, рынок #{market}."
SKIPPED = "Пропущен: «{title}»\nРешение: {who}."
EXPIRED = "Устарел: «{title}»"
ALERT_NOT_FOUND = "Черновик не найден."
ALERT_ALREADY = "Рынок уже создан: {who}, рынок #{market}."
ALERT_SKIPPED = "Черновик уже пропущен: {who}."
ALERT_EXPIRED = "Черновик устарел."
ALERT_NO_ACCOUNT = "У вас нет аккаунта в приложении: откройте Mini App основного бота и нажмите ещё раз."
ALERT_CREATED = "Рынок создан. Он появится в ленте после проверки."
ALERT_CREATED_LIVE = "Рынок создан и опубликован."
ALERT_SKIP_DONE = "Черновик пропущен."
ALERT_FAILED = "Не получилось — попробуйте ещё раз."
RETRY_AFTER = timedelta(minutes=10)

# Failed deliveries in this process: (draft, admin) -> not before. The moderation bot is one process per token.
_retry: dict[tuple[int, int], datetime] = {}


def _moment_text(value: datetime) -> str:
    return timezone.localtime(value, MSK).strftime("%d.%m %H:%M")


def preview(draft: MarketDraft) -> str:
    label = dict(CATEGORIES).get(draft.category, draft.category)
    rating = ["Интересность не оценивалась. Черновик из старой подборки."]
    stamp = {"trends": "В Google Trends с", "youtube": "Видео на YouTube от"}.get(
        draft.news_interest.get("origin"), "Новость от")
    if draft.news_interest:
        from sources.news_interest import describe
        rating = [f"Интересность {draft.news_interest['total']}/100", describe(draft.news_interest)]
    return "\n".join([
        HEADING, f"«{draft.title}»", "",
        *rating,
        *([f"{stamp} {_moment_text(draft.news_published_at)} МСК", draft.news_headline, draft.news_url, ""]
          if draft.news_url and draft.news_published_at else []),
        "Как определяем результат:", draft.criteria, "",
        f"Приём прогнозов — до {_moment_text(draft.closes_at)} МСК",
        f"Итог — {_moment_text(draft.resolves_at)} МСК",
        f"Категория: {label}",
        f"Источник: {draft.ai_source} — {draft.source_url}",
        AI_NOTE, "", WHO_PAYS,
        f"Черновик действует до {_moment_text(draft.expires_at)} МСК.",
    ])


def markup(draft: MarketDraft) -> list:
    return [[{"text": CREATE_BUTTON.format(cost=draft.shown_cost), "callback_data": f"{CALLBACK_PREFIX}create:{draft.code}"},
             {"text": SKIP_BUTTON, "callback_data": f"{CALLBACK_PREFIX}skip:{draft.code}"}]]


def deliver(limit: int = 10, now: datetime | None = None) -> int:
    """Send each live draft to every moderator who hasn't got it; called from the moderation bot's loop."""
    now = now or timezone.now()
    ids = sorted(moderation.admin_ids())
    sent = 0
    for draft in live_drafts(now).order_by("pk"):
        for admin_id in ids:
            if sent >= limit:
                return sent
            if str(admin_id) in draft.offered or _retry.get((draft.pk, admin_id), now) > now:
                continue
            try:
                result = bot.send(admin_id, preview(draft), markup(draft))
            except bot.ModerationTelegramError:
                _retry[(draft.pk, admin_id)] = now + RETRY_AFTER
                log.warning("Feed draft %s not delivered to a moderator; retry later", draft.pk)
                continue
            message_id = result.get("message_id") if isinstance(result, dict) else None
            with transaction.atomic():
                draft = MarketDraft.objects.select_for_update().get(pk=draft.pk)
                draft.offered = {**draft.offered, str(admin_id): message_id}
                draft.save(update_fields=["offered"])
            sent += 1
    return sent


def _answer(callback: dict, text: str = "", alert: bool = False) -> None:
    try:
        bot.api("answerCallbackQuery", callback_query_id=callback["id"], text=text[:180], show_alert=alert)
    except bot.ModerationTelegramError:
        pass


def _who(trader: Trader | None, telegram_id: int | None = None) -> str:
    """A moderator's name for the other moderators; `telegram_id` only of the one who acted, if they have no account."""
    if trader is not None:
        return trader.name or trader.display_name
    contact = ModerationContact.objects.filter(telegram_id=telegram_id).first() if telegram_id else None
    return (contact.name or contact.username or "модератор") if contact else "модератор"


def _final_text(draft: MarketDraft, skipper_id: int | None = None) -> str:
    if draft.question_id:
        return CREATED.format(title=draft.title, who=_who(draft.question.creator), market=draft.question_id)
    if draft.skipped_at:
        return SKIPPED.format(title=draft.title, who=_who(draft.skipped_by, skipper_id))
    return EXPIRED.format(title=draft.title)


def refresh_previews(draft: MarketDraft, text: str, buttons: list | None = None) -> None:
    """Every moderator's preview shows the same state; a gone message is no reason to fail."""
    for chat_id, message_id in (draft.offered or {}).items():
        if not message_id:
            continue
        try:
            bot.api("editMessageText", chat_id=int(chat_id), message_id=message_id, text=text,
                    disable_web_page_preview=True, reply_markup={"inline_keyboard": buttons or []})
        except (bot.ModerationTelegramError, ValueError):
            log.warning("Feed draft %s preview not updated", draft.pk)


def handle_callback(telegram_id: int, callback: dict) -> None:
    """`Создать за 100` / `Пропустить` from a moderator (the moderation bot checked the allowlist)."""
    try:
        _press(telegram_id, callback)
    except Exception:  # noqa: BLE001 - never let a button crash the poller
        log.exception("feed draft button failed")
        _answer(callback, ALERT_FAILED, alert=True)


def _press(telegram_id: int, callback: dict) -> None:
    match = re.fullmatch(r"fd:(create|skip):([A-Za-z0-9]{1,16})", callback.get("data") or "")
    draft = None
    if match:
        draft = (MarketDraft.objects.select_related("question__creator", "skipped_by")
                 .filter(feed=True, code=match[2]).first())
    if draft is None:
        _answer(callback, ALERT_NOT_FOUND, alert=True)
        return
    if draft.question_id or draft.skipped_at:
        _answer(callback, _decided_alert(draft), alert=True)
        refresh_previews(draft, _final_text(draft))
        return
    if draft.expires_at <= timezone.now():
        _answer(callback, ALERT_EXPIRED, alert=True)
        refresh_previews(draft, _final_text(draft))
        return
    if match[1] == "skip":
        _skip(draft, telegram_id, callback)
    else:
        _create(draft, telegram_id, callback)


def _decided_alert(draft: MarketDraft) -> str:
    if draft.question_id:
        return ALERT_ALREADY.format(who=_who(draft.question.creator), market=draft.question_id)
    return ALERT_SKIPPED.format(who=_who(draft.skipped_by))


def _create(draft: MarketDraft, telegram_id: int, callback: dict) -> None:
    trader = Trader.objects.filter(telegram_chat_id=telegram_id).first()
    if trader is None:
        _answer(callback, ALERT_NO_ACCOUNT, alert=True)
        return
    try:
        with transaction.atomic():
            draft = MarketDraft.objects.select_for_update().get(pk=draft.pk)
            if draft.question_id or draft.skipped_at:
                decided = draft
                question = None
            else:
                decided = None
                question = services.create_market(
                    trader, title=draft.title, criteria=draft.criteria, category=draft.category,
                    closes_at=draft.closes_at, resolves_at=draft.resolves_at,
                    request_key=bot_draft.request_key(draft.code), expected_cost=draft.shown_cost,
                    ai_check=True, ai_source=draft.ai_source)
                draft.question, draft.trader = question, trader
                draft.save(update_fields=["question", "trader"])
    except services.PriceChanged as exc:
        MarketDraft.objects.filter(pk=draft.pk).update(shown_cost=exc.cost)
        draft.shown_cost = exc.cost
        refresh_previews(draft, preview(draft), markup(draft))
        _answer(callback, str(exc), alert=True)
        return
    except MarketError as exc:
        # Nothing was charged: the transaction rolled back.
        _answer(callback, str(exc), alert=True)
        return
    if decided is not None:
        decided = MarketDraft.objects.select_related("question__creator", "skipped_by").get(pk=decided.pk)
        _answer(callback, _decided_alert(decided), alert=True)
        refresh_previews(decided, _final_text(decided))
        return
    log_event(trader, FEED_DRAFT_CREATED, {"draft": draft.pk, "market": question.pk})
    live = question.publication_state == "approved"
    if live and not question.replayed:
        from .bot_resolution import announce_created
        log_event(trader, "market_create", {"market": question.pk, "category": question.category,
                                            "draft": True, "via": "feed"})
        announce_created(question)
    _answer(callback, ALERT_CREATED_LIVE if live else ALERT_CREATED)
    refresh_previews(draft, CREATED.format(title=draft.title, who=_who(trader), market=question.pk))


def _skip(draft: MarketDraft, telegram_id: int, callback: dict) -> None:
    trader = Trader.objects.filter(telegram_chat_id=telegram_id).first()
    with transaction.atomic():
        draft = MarketDraft.objects.select_for_update().get(pk=draft.pk)
        if draft.question_id or draft.skipped_at:
            decided = True
        else:
            decided = False
            draft.skipped_at, draft.skipped_by = timezone.now(), trader
            draft.save(update_fields=["skipped_at", "skipped_by"])
    draft = MarketDraft.objects.select_related("question__creator", "skipped_by").get(pk=draft.pk)
    if decided:
        _answer(callback, _decided_alert(draft), alert=True)
        refresh_previews(draft, _final_text(draft))
        return
    log_event(trader, FEED_DRAFT_SKIPPED, {"draft": draft.pk})
    _answer(callback, ALERT_SKIP_DONE)
    refresh_previews(draft, _final_text(draft, telegram_id))
