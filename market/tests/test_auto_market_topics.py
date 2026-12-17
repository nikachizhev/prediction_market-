import pytest
from market import auto_market_topics as topics


@pytest.mark.parametrize("question", [
    "Победит ли NAVI в матче CS2 на IEM?",
    "Выйдет ли Team Spirit в плей-офф BLAST по Counter-Strike 2?",
    "Выиграет ли Vitality финал турнира КС2?",
])
def test_cs2_examples(settings, question):
    settings.AUTO_MARKET_TOPIC = "cs2"
    assert topics.allows_market(question, "По официальному протоколу", "games")


@pytest.mark.parametrize("question,category", [
    ("Победит ли клуб в матче NHL?", "games"),
    ("Выйдет ли патч CS2 до турнира?", "games"),
    ("Победит ли NAVI в матче CS2?", "sport"),
    ("Победит ли Team Spirit в финале Dota 2?", "games"),
    ("Будет ли CS2 популярен?", "games"),
])
def test_cs2_restrictions(settings, question, category):
    settings.AUTO_MARKET_TOPIC = "cs2"
    assert not topics.allows_market(question, "По официальному протоколу", category)


def test_unknown_topic_fails_closed(settings):
    settings.AUTO_MARKET_TOPIC = "typo"
    assert topics.topic() == "cs2"
    assert not topics.allows_market("Победит ли СКА в матче?", "Итог", "sport")


def test_hltv_host_context_is_not_based_on_substring(settings):
    settings.AUTO_MARKET_TOPIC = "cs2"
    text = "NAVI to play in IEM final"
    assert topics.allows_article(text, "", "https://www.hltv.org/rss/news", "https://www.hltv.org/news/1")
    assert not topics.allows_article(text, "", "https://hltv.org.bad.example/rss", "https://hltv.org.bad.example/news/1")
