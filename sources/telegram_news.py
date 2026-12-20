"""Telegram Bot API → short-lived news inbox. No channel history, media or outbound HTTP."""
from __future__ import annotations

import re
from datetime import datetime, timezone as tz

from django.conf import settings
from django.db import transaction
from django.db.models import Q, Window
from django.db.models.functions import RowNumber
from django.utils import timezone

from . import news
from .models import TelegramNewsPost

_USERNAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{3,31}")
_ADS = re.compile(r"\b(?:erid|advertisement|sponsored|реклам\w*|промо[- ]?код\w*|розыгрыш\w*)\b", re.I)
_LINK = re.compile(r"(?:https?://|(?:www\.|t\.me/|telegram\.me/))\S+|(?<!\w)@\w+", re.I)
_FOOTER = re.compile(r"^(?:подпис(?:аться|ывай\w*)|подпишись|читать (?:далее|полностью)|источник|подробнее)\b", re.I)
_UNSAFE_FIELDS = ("has_protected_content", "paid_media", "is_paid_post", "has_media_spoiler")
_PRIVATE_ENTITIES = {"email", "phone_number", "text_mention", "bank_card", "spoiler"}
_MAX_PER_CHANNEL = 100


def _excerpt(message: dict) -> tuple[str, str] | None:
    raw = message.get("text") or message.get("caption")
    if not isinstance(raw, str) or not 10 <= len(raw) <= 4096 or any(message.get(k) for k in _UNSAFE_FIELDS):
        return None
    # Inspect the complete post before cutting it down. Advertising labels are often at the end.
    for entity in message.get("entities") or message.get("caption_entities") or []:
        if entity.get("type") in _PRIVATE_ENTITIES or _ADS.search(entity.get("url", "")):
            return None
    raw = re.sub(r"[\x00-\x08\x0b-\x1f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", "", raw)
    if _ADS.search(raw):
        return None
    lines = []
    for line in _LINK.sub("", raw).splitlines():
        line = " ".join(line.split())
        line = re.sub(r"^[^\w«\"(]+", "", line).strip(" |•—")
        if line and not _FOOTER.search(line):
            lines.append(line)
    if not lines:
        return None
    first, *rest = lines
    if len(first) < 10 and rest:
        first += " " + rest.pop(0)
    # A caption can be one long paragraph, without a separate headline.
    title = re.split(r"(?<=[.!?])\s+", first, maxsplit=1)[0]
    if len(title) < 10:
        title = first
    if len(title) > 240:
        title = title[:241].rsplit(" ", 1)[0][:240]
    if not news.eligible_text(title, raw) or not news.subject(title):
        return None
    summary = " ".join([first[len(title):].strip(), *rest]).strip()[:350]
    return title, summary


def receive(message: dict, *, forwarded: bool = False, edited: bool = False) -> str:
    """Direct channel updates or a moderator's private forward, never an arbitrary chat message."""
    origin = message.get("forward_origin") if forwarded else message
    if not isinstance(origin, dict) or (forwarded and origin.get("type") != "channel"):
        return "Нужна пересылка из публичного канала с указанием источника."
    chat = origin.get("chat")
    if not isinstance(chat, dict) or chat.get("type") != "channel":
        return "Нужен пост из публичного канала."
    channel, number, stamp = chat.get("id"), origin.get("message_id"), origin.get("date")
    username = chat.get("username")
    if (type(channel) is not int or not -(2**52) < channel < 0
            or type(number) is not int or not 0 < number < 2**31 or type(stamp) is not int):
        return "Не удалось определить исходный пост."
    if not isinstance(username, str) or not _USERNAME.fullmatch(username) or chat.get("has_protected_content"):
        if not forwarded and channel in settings.NEWS_TELEGRAM_CHANNEL_IDS:
            TelegramNewsPost.objects.filter(channel_id=channel).delete()
        return "Закрытые и защищённые каналы не поддерживаются."
    if channel not in settings.NEWS_TELEGRAM_CHANNEL_IDS:
        return f"Канал @{username} не подключён. ID канала {channel}. Пост не сохранён."
    now = timezone.now()
    revision = stamp if forwarded else message.get("edit_date", stamp)
    if not (now - news.MAX_AGE).timestamp() < stamp <= now.timestamp():
        return "Пост должен быть опубликован за последние 24 часа."
    if type(revision) is not int or not stamp <= revision <= now.timestamp():
        return "Некорректное время изменения поста."
    published = datetime.fromtimestamp(stamp, tz.utc)
    version = datetime.fromtimestamp(revision, tz.utc)
    key = {"channel_id": channel, "message_id": number}
    excerpt = None if not forwarded and message.get("forward_origin") else _excerpt(message)
    if not excerpt:
        if edited:
            # Keep only a version marker so an older forward cannot restore the removed text.
            TelegramNewsPost.objects.filter(**key, version_at__lte=version).update(
                title="", summary="", ai_allowed=False, version_at=version)
        return "Пост не прошёл фильтры новостей."
    allowed = channel in settings.NEWS_TELEGRAM_AI_CHANNEL_IDS
    fields = dict(username=username.lower(), published_at=published, version_at=version,
                  title=excerpt[0], summary=excerpt[1], ai_allowed=allowed)
    with transaction.atomic():
        post, created = TelegramNewsPost.objects.select_for_update().get_or_create(**key, defaults=fields)
        if not created:
            if not edited or post.version_at > version or post.published_at != published:
                return "Пост уже обработан."
            allowed = post.ai_allowed and allowed
            fields["ai_allowed"] = allowed
            TelegramNewsPost.objects.filter(pk=post.pk).update(**fields)
    mode = "может попасть в генерацию" if allowed else "только для просмотра, без ИИ"
    return f"Пост @{username} принят ({mode}). Подборка по команде /news."


def channel_update(update: dict) -> None:
    if "my_chat_member" in update:
        membership = update["my_chat_member"]
        chat = membership.get("chat") or {}
        status = (membership.get("new_chat_member") or {}).get("status")
        if chat.get("type") == "channel" and chat.get("id") and status in ("left", "kicked"):
            TelegramNewsPost.objects.filter(channel_id=chat["id"]).delete()
        return
    edited = "edited_channel_post" in update
    message = update.get("edited_channel_post" if edited else "channel_post")
    if isinstance(message, dict):
        receive(message, edited=edited)


def purge(now: datetime) -> None:
    """Drop stale posts and disabled channels even if no editions are being generated."""
    posts = TelegramNewsPost.objects
    posts.filter(Q(published_at__lte=now - news.MAX_AGE) |
                 ~Q(channel_id__in=settings.NEWS_TELEGRAM_CHANNEL_IDS)).delete()
    posts.filter(ai_allowed=True).exclude(channel_id__in=settings.NEWS_TELEGRAM_AI_CHANNEL_IDS).update(ai_allowed=False)


def collect(now: datetime, *, preview: bool = False) -> list[news.Story]:
    if not settings.NEWS_TELEGRAM_CHANNEL_IDS:
        return []
    posts = TelegramNewsPost.objects.filter(
        channel_id__in=settings.NEWS_TELEGRAM_CHANNEL_IDS, published_at__gt=now - news.MAX_AGE, published_at__lte=now,
    ).exclude(title="")
    if not preview:
        posts = posts.filter(ai_allowed=True, channel_id__in=settings.NEWS_TELEGRAM_AI_CHANNEL_IDS)
    position = Window(RowNumber(), partition_by="channel_id", order_by=["-published_at", "-message_id"])
    posts = posts.alias(position=position).filter(position__lte=_MAX_PER_CHANNEL)
    return [news.Story(p.title, p.summary, f"https://t.me/{p.username}/{p.message_id}", p.published_at,
                       telegram_channel_id=p.channel_id, telegram_ai_allowed=p.ai_allowed) for p in posts]


def changed_urls(stories: list[news.Story]) -> set[str]:
    """Recheck the shortlist in one query before sending it and after the web search."""
    posts = [s for s in stories if s.telegram_channel_id is not None]
    if not posts:
        return set()
    matches = Q(pk__in=[])
    for story in posts:
        if story.can_generate:
            matches |= Q(channel_id=story.telegram_channel_id, message_id=story.url.rsplit("/", 1)[-1],
                         username=story.publisher[1:], published_at=story.published,
                         title=story.title, summary=story.summary)
    rows = TelegramNewsPost.objects.filter(matches, ai_allowed=True).values_list("username", "message_id")
    return {s.url for s in posts} - {f"https://t.me/{name}/{number}" for name, number in rows}


def preview_text() -> str:
    from .news_drafts import candidates

    now = timezone.now()
    stories = candidates(collect(now, preview=True), now)
    lines = ["Новости из Telegram за 24 часа", "Перешли пост публичного канала, чтобы узнать его ID "
             "или добавить его в подборку. Эта команда не запускает ИИ."]
    if not stories:
        lines.append("Подходящих постов пока нет.")
    for story in stories[:5]:
        mode = "для генерации" if story.can_generate else "без ИИ"
        lines.append(f"{story.interest['total']}/100 · {story.publisher} · {mode}\n{story.title}\n{story.url}")
    return "\n\n".join(lines)
