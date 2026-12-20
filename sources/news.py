"""Filter and rank public stories from configured RSS/Atom feeds and the Telegram inbox."""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests
from django.conf import settings
from django.core.exceptions import SuspiciousOperation, ValidationError
from django.core.validators import URLValidator
from django.utils import timezone
from django.utils.html import strip_tags

from market.feed_drafts import forbidden_topic
from market.similar import stems
from . import news_interest

log = logging.getLogger(__name__)
MAX_AGE = timedelta(hours=24)
MAX_BYTES = 2_000_000
MAX_STORIES = 20
PER_SITE = 4
_https = URLValidator(schemes=["https"])
_PROMO = re.compile(r"\b(?:реклама|промокод\w*|партн[её]рский материал|вебинар\w*|букмекер\w*|казино)\b", re.I)
_ROUNDUP = re.compile(
    r"^(?:сегодня родил(?:[иа]сь|ся)|в этот день|дайджест|гороскоп|главные новости|итоги дня|куда сходить)\b", re.I)
_CHANNEL_POST = re.compile(r"https://t\.me/([a-zA-Z][a-zA-Z0-9_]{3,31})/[1-9][0-9]*")


def publisher_name(url: str) -> str:
    post = _CHANNEL_POST.fullmatch(url)
    if post:
        return "@" + post[1].lower()
    return urlsplit(url).hostname.removeprefix("www.")


def telegram_link(url: str) -> bool:
    host = (urlsplit(url).hostname or "").rstrip(".")
    return any(host == domain or host.endswith("." + domain)
               for domain in ("t.me", "telegram.me", "telegram.dog", "telegram.org"))


@dataclass(frozen=True)
class Story:
    title: str
    summary: str
    url: str
    published: datetime
    publishers: int = 1
    interest: dict[str, int] = field(default_factory=dict, compare=False)
    telegram_channel_id: int | None = None
    telegram_ai_allowed: bool = False

    @property
    def publisher(self) -> str:
        return publisher_name(self.url)

    @property
    def can_generate(self) -> bool:
        if self.telegram_channel_id is None:
            return not telegram_link(self.url)
        # Revocation applies immediately. Enabling generation does not release older preview-only posts.
        return (self.telegram_ai_allowed and _CHANNEL_POST.fullmatch(self.url) is not None
                and self.telegram_channel_id in settings.NEWS_TELEGRAM_CHANNEL_IDS
                and self.telegram_channel_id in settings.NEWS_TELEGRAM_AI_CHANNEL_IDS)


def public_link(url: str) -> bool:
    """Only links suitable for a public HTTPS anchor. No credentials, ports or ambiguous separators."""
    if not isinstance(url, str) or not url.startswith("https://") or len(url) > 500 or "\\" in url:
        return False
    try:
        _https(url)
        parts = urlsplit(url)
        return bool(parts.hostname and "." in parts.hostname and not parts.hostname[-1].isdigit()
                    and parts.username is None and parts.port in (None, 443))
    except (ValueError, ValidationError):
        return False


def canonical_url(url: str) -> str:
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid", "yclid")]
    return urlunsplit(("https", parts.hostname, parts.path, urlencode(query), ""))


def _date(value: str) -> datetime | None:
    try:
        try:
            stamp = datetime.fromisoformat(value)
        except ValueError:
            stamp = parsedate_to_datetime(value)
        return stamp if stamp and timezone.is_aware(stamp) else None
    except (ValueError, OverflowError, TypeError):
        return None


def _text(entry, *names) -> str:
    for name in names:
        node = entry.find("{*}" + name)
        if node is not None:
            raw = " ".join(node.itertext())[:4000]
            return " ".join(unescape(strip_tags(raw)).split())
    return ""


def eligible_text(title: str, text: str) -> bool:
    return (10 <= len(title) <= 240 and not _ROUNDUP.search(title)
            and not forbidden_topic(text) and not _PROMO.search(text))


def parse_feed(body: bytes, now: datetime) -> list[Story]:
    if len(body) > MAX_BYTES or b"\0" in body or re.search(br"<!\s*(DOCTYPE|ENTITY)", body, re.I):
        raise ValueError("unsafe_xml")
    root = ET.fromstring(body)
    stories = []
    for entry in root.iter():
        if entry.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        published = _date(_text(entry, "pubDate", "published", "date", "updated"))
        if not published or not now - MAX_AGE < published <= now:
            continue
        link = next(((a.get("href") or a.text or "").strip() for a in entry.findall("{*}link")
                     if a.get("rel", "alternate") == "alternate"), "")
        if not public_link(link) or telegram_link(link):
            continue
        url = canonical_url(link)
        title = _text(entry, "title")
        summary = _text(entry, "description", "summary", "content")[:350]
        if len(url) > 500 or not eligible_text(title, f"{title} {summary}"):
            continue
        stories.append(Story(title, summary, url, published))
        if len(stories) >= 100:
            break
    return stories


def fetch(url: str) -> bytes:
    if not public_link(url):
        raise ValueError("bad_feed")
    with requests.get(url, timeout=(3, 6), headers={"User-Agent": "PredictionMarketNews/1.0"},
                      stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError("unavailable_feed")
        data = bytearray()
        for block in response.iter_content(16384):
            data.extend(block)
            if len(data) > MAX_BYTES:
                raise ValueError("large_feed")
        return bytes(data)


def collect(now: datetime) -> list[Story]:
    stories = []
    for url in settings.NEWS_FEEDS:
        try:
            stories.extend(parse_feed(fetch(url), now))
        except (requests.RequestException, ValueError, LookupError, ET.ParseError, SuspiciousOperation) as exc:
            # URLs may include feed-specific credentials. Never include the raw exception in logs.
            site = urlsplit(url).hostname if public_link(url) else "invalid feed"
            log.warning("News feed unavailable for %s (%s)", site, type(exc).__name__)
    return stories


def same_story(a: frozenset[str], b: frozenset[str]) -> bool:
    # A longer headline can add details, leaving the same two names in the shorter one.
    overlap = len(a & b)
    return a == b or (overlap >= 2 and 2 * overlap >= min(len(a), len(b)))


_BOILERPLATE = stems("онлайн трансляция матча тура лиги начнётся новый стала видео обзор года новости "
                     "показали выпустили вышел анонсирован официально трейлер фильм фильма сериал игры "
                     "первый финал турнир рекорд голосование команда")


def subject(title: str) -> frozenset[str]:
    return stems(title) - _BOILERPLATE


def shortlist(stories: list[Story], *, now: datetime | None = None, previous: list[tuple[str, str]] | None = None,
              history: list[news_interest.AudienceSample] | None = None) -> list[Story]:
    """Score each distinct story, then apply publisher and edition limits."""
    now = now or timezone.now()
    seen_urls = {url for url, _ in previous or []}
    taken = [subject(title) for _, title in previous or []]
    clusters: list[tuple[frozenset[str], Story, dict[str, datetime]]] = []
    by_site = defaultdict(set)
    for story in sorted(stories, key=lambda s: (s.published, s.url), reverse=True):
        if not now - MAX_AGE < story.published <= now:
            continue
        if story.url in seen_urls:
            continue
        seen_urls.add(story.url)
        words = subject(story.title)
        if not words or any(same_story(words, prior) for prior in taken):
            continue
        by_site[story.publisher].update(news_interest.names(story.title) & words)
        for topic, _, sites in clusters:
            if same_story(words, topic):
                sites.setdefault(story.publisher, story.published)
                break
        else:
            clusters.append((words, story, {story.publisher: story.published}))

    mentions = Counter(name for names in by_site.values() for name in names)
    ranked = []
    for topic, story, sites in clusters:
        interest = news_interest.score(story, now, sites=sites, topic=topic, mentions=mentions,
                                       previous=taken, history=history or [])
        ranked.append(replace(story, publishers=len(sites), interest=interest))
    ranked.sort(key=lambda story: (story.interest["total"], story.published, story.url), reverse=True)

    counts = Counter()
    result = []
    for story in ranked:
        if counts[story.publisher] >= PER_SITE:
            continue
        counts[story.publisher] += 1
        result.append(story)
        if len(result) >= MAX_STORIES:
            break
    return result
