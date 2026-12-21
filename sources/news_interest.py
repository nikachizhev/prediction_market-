"""Editorial score for a news story, independent of any one reader and of the LLM."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from market.similar import similarity, stems

if TYPE_CHECKING:
    from .news import Story

MSK = ZoneInfo("Europe/Moscow")
FACTORS = (
    ("momentum", "Актуальность", 25),
    ("intrigue", "Интрига", 25),
    ("recognition", "Узнаваемость", 15),
    ("proximity", "Срок", 15),
    ("audience", "Аудитория", 15),
    ("novelty", "Новизна", 5),
)


def describe(score: dict[str, int]) -> str:
    return " · ".join(f"{label} {score[key]}/{limit}" for key, label, limit in FACTORS)


# Require an open contest, not a generic noun like «финал» or «премьер-лига».
_CONTEST = re.compile(
    r"\b(?:выш(?:ла|ел|ли|ло) в (?:полу|четверть)?финал|побороться за|побор(?:ется|ются) за|"
    r"сраз(?:ится|ятся)|(?:сыгра(?:ет|ют)|встрет(?:ится|ятся)) (?:в (?:полу)?финале|с|против)|"
    r"(?:открыт[оаы]?|стартовал[оаи]?|ид[её]т|началось) голосовани\w*|"
    r"(?:номинанты|претенденты) на|(?:матч\w*|финал\w*|гонк\w*|турнир\w*)[^.!?]{0,80}"
    r"(?:начн[её]тся|пройд[её]т|состоится)|(?:состоится|пройд[её]т|предстоит) (?:матч|финал|гонка))\b", re.I)
_SETTLED = re.compile(
    r"\b(?:обыгра(?:л[аио]?|в)|выиграл[аио]?|победил[аио]?|разгромил[аио]?|проиграл[аио]?|"
    r"завершил(?:ся|ась|ись|ось)|состоял(?:ся|ись|ась|ось)|итоги|результат[ыа]? матча|"
    r"стал[аи]? победител\w*|назван[ыа]? победител\w*)\b", re.I)
_TRACKABLE = re.compile(
    r"\b(?:рекорд\w*|сбор(?:ы|ов|ам|ами)|чарт\w*|кассов\w*|просмотр(?:ов|а)|"
    r"спис(?:ок|ке|ка) желаемого|загрузок|одновременных игроков)\b", re.I)
_SCHEDULED = re.compile(
    r"\b(?:покаж(?:ет|ут)|выйд(?:ет|ут)|объявят|стартует|откро(?:ют|ется)|состоится|"
    r"пройд[её]т|начн[её]тся|представ(?:ит|ят)|запуст(?:ят|ит)|запланирован[аоы]?)\b", re.I)
_SOON = re.compile(r"\b(сегодня|завтра|послезавтра)\b", re.I)
_MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
_DATE = re.compile(r"\b(\d{1,2}) (" + "|".join(_MONTHS) + r")(?: (\d{4}))?\b", re.I)
_CLOCK = re.compile(r"\b(?:в |к )([01]?\d|2[0-3]):([0-5]\d)\b", re.I)
_YEAR = re.compile(r"\b(20\d{2}) (?:год[уа]|г\.)", re.I)
_NAME = re.compile(r"«([^»]+)»|\"([^\"]+)\"|\b([A-ZА-ЯЁ][\w-]{2,}|[a-z][A-Z]\w+)\b")


def names(title: str) -> frozenset[str]:
    """Rough proxy for a person, team or product. Ignore an ordinary sentence-initial capital."""
    result = set()
    for match in _NAME.finditer(title):
        value = next(group for group in match.groups() if group)
        if match.start() == 0 and match[3] and not value.isascii() and not value.isupper():
            continue
        result.update(stems(value))
    return frozenset(result)


def _proximity(text: str, published: datetime, now: datetime) -> int:
    # Resolve relative dates from the article, not the batch (e.g. «завтра» across midnight).
    origin = published.astimezone(MSK).date()
    today = now.astimezone(MSK).date()
    date = _DATE.search(text)
    relative = _SOON.search(text)
    clock = _CLOCK.search(text)
    explicit_year = _YEAR.search(text)
    if date:
        month = _MONTHS.index(date[2].lower()) + 1
        year = int(date[3]) if date[3] else origin.year + (origin.month == 12 and month == 1)
        try:
            when = origin.replace(year=year, month=month, day=int(date[1]))
        except ValueError:
            return 0
    elif relative:
        days = {"сегодня": 0, "завтра": 1, "послезавтра": 2}
        when = origin + timedelta(days=days[relative[1].lower()])
    elif explicit_year and int(explicit_year[1]) != today.year:
        return 0
    elif clock:
        when = origin
    else:
        return 6  # There is a next step, but its date still needs checking.
    days_left = (when - today).days
    if clock:
        starts = datetime(when.year, when.month, when.day, int(clock[1]), int(clock[2]), tzinfo=MSK)
        if starts < now + timedelta(minutes=90):
            return 0
    return 15 if 0 <= days_left <= 3 else 8 if 4 <= days_left <= 7 else 0


def _event(story: Story, now: datetime) -> tuple[int, int]:
    text = f"{story.title}. {story.summary}"
    # A semifinal result can also be the announcement of a final.
    if _CONTEST.search(story.title):
        intrigue = 25
    elif _SETTLED.search(story.title):
        return 0, 0
    elif _CONTEST.search(story.summary):
        intrigue = 25
    elif _TRACKABLE.search(story.title) or story.views is not None:
        intrigue = 19
    elif _SCHEDULED.search(text):
        intrigue = 10
    else:
        return 0, 0
    proximity = _proximity(text, story.published, now)
    # A distant release may still have a measurable short-term milestone such as trailer views.
    if not proximity and not (_TRACKABLE.search(story.title) or story.views is not None):
        return 0, 0
    return intrigue, proximity


@dataclass(frozen=True)
class AudienceSample:
    """Counts of distinct reader/market pairs. No user identifiers leave the aggregation."""
    topics: frozenset[str]
    views: int
    buyers: int
    hides: int


def _audience(entities: frozenset[str], history: list[AudienceSample]) -> int:
    related = [s for s in history if s.topics & entities]
    views = sum(s.views for s in related)
    if views < 5:
        return 8
    # Compare conversion with the feed average. Ten prior impressions dampen small samples.
    baseline = (1 + sum(s.buyers for s in history)) / (2 + sum(s.views for s in history))
    net = sum(s.buyers - s.hides for s in related)
    rate = (net + 10 * baseline) / (views + 10)
    return max(0, min(15, round(7.5 * rate / baseline)))


def score(story: Story, now: datetime, *, sites: dict[str, datetime], topic: frozenset[str],
          mentions: Counter[str], previous: list[frozenset[str]], history: list[AudienceSample]) -> dict[str, int]:
    """0–100 points. Reposts from the same domain count once."""
    age = max(0, (now - story.published).total_seconds() / 3600)
    freshness = max(0, round(15 * (1 - age / 24)))
    coverage = sum(5 if now - stamp <= timedelta(hours=6) else 2
                   for site, stamp in sites.items() if site != story.publisher)
    intrigue, proximity = _event(story, now)
    entities = names(story.title) & topic
    familiarity = max((mentions[name] for name in entities), default=0)
    overlap = max((similarity(topic, old) for old in previous), default=0)
    points = {
        "momentum": freshness + min(10, coverage),
        "intrigue": intrigue,
        "recognition": min(15, 5 * familiarity),
        "proximity": proximity,
        "audience": _audience(entities, history),
        "novelty": round(5 * (1 - overlap)),
    }
    return {"total": sum(points.values()), **points}
