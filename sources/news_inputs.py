"""Adapt the two trend feeds to the same validated, dated stories as RSS."""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime

import requests
from django.conf import settings

from . import news

log = logging.getLogger(__name__)
TRENDS_MAX = 25
TRENDS_NEWS = 2
TRENDS_BYTES = 1_000_000
_HT = "{https://trends.google.com/trending/rss}"
YOUTUBE_URL = "https://www.googleapis.com/youtube/v3/videos"
YOUTUBE_MAX = 25
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{6,20}")
YOUTUBE_CATEGORIES = {"1": "кино и анимация", "10": "музыка", "17": "спорт", "20": "игры", "22": "блоги",
                      "23": "юмор", "24": "развлечения", "25": "новости", "28": "наука и техника"}


def _text(value) -> str:
    return " ".join(value.split())[:240] if isinstance(value, str) else ""


def trends(now: datetime) -> list[news.Story]:
    """The timestamp belongs to the search trend. Use only its linked news items, never visit their URLs."""
    url = settings.FEED_DRAFTS_TRENDS_URL
    if not url:
        return []
    try:
        body = news.fetch(url, max_bytes=TRENDS_BYTES, agent="Mozilla/5.0")
        root = news.xml_root(body, TRENDS_BYTES)
    except (requests.RequestException, ET.ParseError, ValueError, LookupError) as exc:
        log.warning("News: Google Trends unavailable (%s)", type(exc).__name__)
        return []
    stories = []
    for item in root.findall(".//item")[:TRENDS_MAX]:
        query = _text(item.findtext("title"))
        stamp = news.parse_date(_text(item.findtext("pubDate")))
        if not query or not stamp:
            continue
        searches = _text(item.findtext(_HT + "approx_traffic"))
        summary = f"Google Trends · {query}" + (f" · запросов {searches}" if searches else "")
        for entry in item.findall(_HT + "news_item")[:TRENDS_NEWS]:
            title = _text(entry.findtext(_HT + "news_item_title"))
            link = (entry.findtext(_HT + "news_item_url") or "").strip()
            story = news.story_from_entry(title, summary, link, stamp, now, origin="trends", trend=query.casefold())
            if story:
                stories.append(story)
    return stories


def youtube(now: datetime) -> list[news.Story]:
    key = settings.YOUTUBE_API_KEY
    if not key:
        return []
    try:
        response = requests.get(YOUTUBE_URL, timeout=(5, 15), allow_redirects=False, params={
            "part": "snippet,statistics", "chart": "mostPopular", "regionCode": settings.FEED_DRAFTS_YOUTUBE_REGION,
            "maxResults": YOUTUBE_MAX, "key": key})
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("unexpected status")
        items = response.json()["items"]
        if not isinstance(items, list):
            raise ValueError("items")
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        # Never log the exception text: the request URL includes the API key.
        log.warning("News: YouTube unavailable (%s)", type(exc).__name__)
        return []
    stories = []
    for video in items[:YOUTUBE_MAX]:
        if not isinstance(video, dict) or not isinstance(video.get("snippet"), dict):
            continue
        video_id, snippet = video.get("id"), video["snippet"]
        if not isinstance(video_id, str) or not _VIDEO_ID.fullmatch(video_id):
            continue
        stats = video.get("statistics") if isinstance(video.get("statistics"), dict) else {}
        views = stats.get("viewCount")
        views = int(views) if isinstance(views, str) and re.fullmatch(r"[0-9]{1,20}", views) else None
        channel = _text(snippet.get("channelTitle"))
        category = YOUTUBE_CATEGORIES.get(str(snippet.get("categoryId")), "")
        summary = " · ".join(filter(None, (channel, category, f"просмотров {views}" if views is not None else "")))
        stamp = news.parse_date(_text(snippet.get("publishedAt")))
        story = news.story_from_entry(_text(snippet.get("title")), summary,
                                      f"https://www.youtube.com/watch?v={video_id}", stamp, now,
                                      origin="youtube", views=views)
        if story:
            stories.append(story)
    return stories


def collect(now: datetime) -> list[news.Story]:
    return news.collect(now) + trends(now) + youtube(now)
