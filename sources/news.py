"""Validate public stories, cluster duplicates and rank a single editorial shortlist."""
from __future__ import annotations

import logging
import re
from defusedxml import ElementTree as ET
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


@dataclass(frozen=True)
class Story:
    title: str
    summary: str
    url: str
    published: datetime
    publishers: int = 1
    interest: dict[str, int] = field(default_factory=dict, compare=False)
    origin: str = "rss"
    trend: str = ""
    views: int | None = None

    @property
    def publisher(self) -> str:
        return urlsplit(self.url).hostname.removeprefix("www.")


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


def parse_date(value: str) -> datetime | None:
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


def xml_root(body: bytes, max_bytes: int = MAX_BYTES):
    if len(body) > max_bytes or b"\0" in body or re.search(br"<!\s*(DOCTYPE|ENTITY)", body, re.I):
        raise ValueError("unsafe_xml")
    return ET.fromstring(body, forbid_dtd=True)


def story_from_entry(title: str, summary: str, link: str, published: datetime | None, now: datetime,
                     *, origin: str = "rss", trend: str = "", views: int | None = None) -> Story | None:
    if not published or not now - MAX_AGE < published <= now or not public_link(link):
        return None
    url = canonical_url(link)
    summary = summary[:350]
    text = f"{title} {summary}"
    minimum = 3 if origin == "youtube" else 10
    if not minimum <= len(title) <= 240 or len(url) > 500 or _ROUNDUP.search(title):
        return None
    if forbidden_topic(text) or _PROMO.search(text):
        return None
    return Story(title, summary, url, published, origin=origin, trend=trend, views=views)


def parse_feed(body: bytes, now: datetime) -> list[Story]:
    root = xml_root(body)
    stories = []
    for entry in root.iter():
        if entry.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        published = parse_date(_text(entry, "pubDate", "published", "date", "updated"))
        link = next(((a.get("href") or a.text or "").strip() for a in entry.findall("{*}link")
                     if a.get("rel", "alternate") == "alternate"), "")
        title = _text(entry, "title")
        story = story_from_entry(title, _text(entry, "description", "summary", "content"), link, published, now)
        if story:
            stories.append(story)
        if len(stories) >= 100:
            break
    return stories


def fetch(url: str, *, max_bytes: int = MAX_BYTES, agent: str = "PredictionMarketNews/1.0") -> bytes:
    if not public_link(url):
        raise ValueError("bad_feed")
    with requests.get(url, timeout=(3, 6), headers={"User-Agent": agent},
                      stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError("unavailable_feed")
        data = bytearray()
        for block in response.iter_content(16384):
            data.extend(block)
            if len(data) > max_bytes:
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
    trends = set()
    result = []
    # Reserve one slot per available origin before filling by score. No quota for a missing source.
    first = {}
    for story in ranked:
        first.setdefault(story.origin, story)
    for story in [*first.values(), *ranked]:
        if story in result or counts[story.publisher] >= PER_SITE:
            continue
        if story.trend and story.trend in trends:
            continue
        trends.add(story.trend)
        counts[story.publisher] += 1
        result.append(story)
        if len(result) >= MAX_STORIES:
            break
    return sorted(result, key=lambda s: (s.interest["total"], s.published, s.url), reverse=True)
