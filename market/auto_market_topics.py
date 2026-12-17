"""Scope of automated news markets and daily public-feed proposals.

Manual creation, existing markets, private chats, and other question sources are
not governed by this policy. Lexical checks are a conservative second layer;
the LLM and existing publication review still decide whether the event is real.
"""
import re
from urllib.parse import urlsplit

from django.conf import settings

CS2 = re.compile(r"(?<!\w)(?:cs\s*2|cs\s*:\s*go|counter[\s‐‑–—-]*strike(?:\s*2)?|кс\s*2|кс\s*:\s*го|кс)(?!\w)", re.I)
OTHER_ESPORTS = re.compile(
    r"(?<!\w)(?:dota\s*2|дота\s*2|valorant|валорант|league\s+of\s+legends|lol|"
    r"overwatch\s*2?|rainbow\s+six\s+siege|rocket\s+league|starcraft\s*2|"
    r"pubg|apex\s+legends|mobile\s+legends)(?!\w)", re.I)
EVENT = re.compile(
    r"\b(?:tournament\w*|match(?:es)?|play[ -]?offs?|finals?|semifinals?|quarterfinals?|"
    r"qualif\w*|majors?|iem|esl|blast|pgl|dreamhack|grand[ -]?final|group[ -]?stage|"
    r"bo[135]|best[ -]?of[ -]?[135]|championship\w*|worlds|masters|"
    r"турнир\w*|матч\w*|плей[ -]?офф|(?:полу|четверть)?финал\w*|квалифик\w*|"
    r"мажор\w*|чемпионат\w*|группов\w*\s+этап\w*|серия\s+карт|сетка\s+турнира)\b", re.I)
OUTCOME = re.compile(
    r"\b(?:win\w*|beat\w*|advance\w*|qualif\w*|reach\w*|finish\w*|score\w*|"
    r"побед\w*|выигр\w*|обыгр\w*|проигр\w*|пройд\w*|пройт\w*|выйд\w*|"
    r"займ\w*|выбуд\w*|выбы\w*|квалифиц\w*|сч[её]т\w*|"
    r"карт\w*|станет\s+чемпион\w*|финал\w*)\b", re.I)
PHYSICAL_SPORT = re.compile(
    r"\b(?:football\w*|soccer\w*|hockey\w*|basketball\w*|baseball\w*|tennis\w*|"
    r"rugby\w*|volleyball\w*|fifa|uefa|nhl|nba|"
    r"футбол\w*|хокке\w*|баскетбол\w*|волейбол\w*|теннис\w*|"
    r"регби|чемпионат\s+мира\s+по\s+футболу)\b", re.I)
NON_EVENT = re.compile(
    r"\b(?:обновлени\w*|патч\w*|скин\w*|трансфер\w*|переход\w*|"
    r"patch\w*|update\w*|skin\w*|transfer\w*)\b", re.I)
CS_NEWS_HOSTS = {"hltv.org", "www.hltv.org", "dust2.us", "www.dust2.us"}


def topic() -> str:
    """Fail closed to CS2 on an unexpected value."""
    value = settings.AUTO_MARKET_TOPIC
    return value if value in ("cs2", "esports", "general") else "cs2"


def game_named(text: str) -> bool:
    return bool(CS2.search(text) or (topic() == "esports" and OTHER_ESPORTS.search(text)))


def _known_cs_feed(feed_url: str, article_url: str) -> bool:
    try:
        # Trust the context only when both the configured feed and article are from
        # known Counter-Strike publications, not from arbitrary URL substrings.
        return (urlsplit(feed_url).hostname in CS_NEWS_HOSTS
                and urlsplit(article_url).hostname in CS_NEWS_HOSTS)
    except ValueError:
        return False


def allows_article(title: str, summary: str, feed_url: str, article_url: str) -> bool:
    if topic() == "general":
        return True
    text = f"{title}\n{summary}"
    return (not PHYSICAL_SPORT.search(text) and bool(EVENT.search(text))
            and (game_named(text) or _known_cs_feed(feed_url, article_url)))


def allows_market(title: str, rules: str, category: str) -> bool:
    if topic() == "general":
        return True
    text = f"{title}\n{rules}"
    return (category == "games" and game_named(title) and bool(EVENT.search(title))
            and bool(OUTCOME.search(title)) and not PHYSICAL_SPORT.search(text)
            and not NON_EVENT.search(title))


def prompt_instruction() -> str:
    if topic() == "general":
        return ""
    game = ("только Counter-Strike 2 (CS2)" if topic() == "cs2" else
            "только киберспортивные дисциплины: CS2, Dota 2, Valorant, League of Legends и другие явно названные игры")
    return (
        f"ТЕМА АВТОМАТИЧЕСКИХ РЫНКОВ: {game}. "
        "Создавай вопросы исключительно о будущих официальных матчах, квалификациях, стадиях и результатах турниров. "
        "Подходят победитель серии, выход в плей-офф, победитель турнира, итоговый счёт по картам. "
        "В самом вопросе обязательно укажи игру (например CS2), название турнира/матча, команду или команды и дату, "
        "а category всегда games. Не создавай рынки про футбол, хоккей, баскетбол и любой обычный спорт, "
        "патчи, скины, трансферы, слухи или уже сыгранные матчи. "
        "Используй только подтверждённое расписание и участников; при недостатке сведений не предлагай рынок. "
        "Приём прогнозов заверши до начала матча или соответствующей стадии; "
        "для проверки результата назови официальный протокол организатора или страницу результатов турнира."
    )
