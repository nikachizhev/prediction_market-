"""Populate realistic demo news-backed prediction cards for the Zen Predictions feed."""
from __future__ import annotations

import hashlib
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from market import services
from market.models import Question
from sources.models import NewsArticle

DEMO_NEWS = (
    {
        "url": "https://www.hltv.org/news/demo-major-playoffs-spirit",
        "feed_url": "https://www.hltv.org/rss/news",
        "source_name": "HLTV",
        "category": "games",
        "title": "Team Spirit и NAVI вышли в финал верхней сетки CS2 Major",
        "summary": "Обе команды прошли групповой этап без поражений и сразятся за прямой слот в полуфинале турнира.",
        "ai_summary": "Team Spirit и NAVI прошли группу без поражений и встретятся за слот в полуфинале CS2 Major. Аналитики оценивают шансы почти поровну — решающей может стать Mirage.",
        "ai_tags": ["CS2", "Major", "Team Spirit", "NAVI"],
        "hours_ago": 1,
        "closes_days": 2,
        "market_title": "Победит ли Team Spirit в матче против NAVI на CS2 Major?",
        "market_criteria": "ДА — если Team Spirit выиграет серию Bo3.\nНЕТ — если победит NAVI или матч отменят.\nЧем подтвердить: страница матча на HLTV.",
        "market_prob": 0.56,
    },
    {
        "url": "https://habr.com/ru/news/demo-open-weights-llm-2026",
        "feed_url": "https://habr.com/ru/rss/news/",
        "source_name": "Хабр",
        "category": "tech",
        "title": "Новая открытая нейросеть побила бенчмарки кода на ноутбуке без GPU",
        "summary": "Исследователи выложили 12B-модель с квантизацией, которая работает локально с 45 токенами в секунду.",
        "ai_summary": "Вышла компактная open-weights модель на 12B параметров, догоняющая флагманов в задачах кода на обычном ноутбуке. За сутки репозиторий уже набрал 18 тысяч звёзд на GitHub.",
        "ai_tags": ["ИИ", "Open Source", "LLM", "GitHub"],
        "hours_ago": 2,
        "closes_days": 7,
        "market_title": "Наберёт ли новая 12B-модель 50 000 звёзд на GitHub до конца месяца?",
        "market_criteria": "ДА — если на счётчике GitHub будет >= 50 000 звёзд к сроку итога.\nНЕТ — в противном случае.\nЧем подтвердить: официальный репозиторий GitHub.",
        "market_prob": 0.64,
    },
    {
        "url": "https://www.championat.com/football/news-demo-champions-league",
        "feed_url": "https://www.championat.com/rss/news/",
        "source_name": "Чемпионат",
        "category": "sport",
        "title": "Перед четвертьфиналом Лиги чемпионов лидер атаки вернулся в общую группу",
        "summary": "Медицинский штаб подтвердил готовность форварда к ответной встрече после двух недель восстановления.",
        "ai_summary": "Главный бомбардир команды полностью восстановился к ответному четвертьфиналу Лиги чемпионов и провёл тренировку в общей группе.",
        "ai_tags": ["Футбол", "Лига чемпионов", "Плей-офф"],
        "hours_ago": 3,
        "closes_days": 1,
        "market_title": "Забьют ли обе команды в ответном четвертьфинале Лиги чемпионов?",
        "market_criteria": "ДА — если в основное время забьют оба клуба.\nНЕТ — если хотя бы одна команда не забьёт.\nЧем подтвердить: официальный протокол УЕФА.",
        "market_prob": 0.61,
    },
    {
        "url": "https://www.kinopoisk.ru/media/news/demo-sci-fi-premiere",
        "feed_url": "https://www.kinopoisk.ru/rss/news.rss",
        "source_name": "Кинопоиск",
        "category": "fun",
        "title": "Главный фантастический блокбастер сезона собрал рекордные предпродажи билетов",
        "summary": "За первую неделю предпродаж картина обошла прошлогоднего лидера проката на 18%.",
        "ai_summary": "Новый научно-фантастический блокбастер бьёт рекорды по предпродажам за неделю до премьеры. Зрители спорят, удержит ли фильм оценку выше 8.0 после первых выходных.",
        "ai_tags": ["Кино", "Премьера", "Фантастика"],
        "hours_ago": 4,
        "closes_days": 3,
        "market_title": "Удержит ли главная премьера сезона рейтинг выше 8.0 после первых выходных?",
        "market_criteria": "ДА — если рейтинг на Кинопоиске >= 8.0 через 7 дней после премьеры.\nНЕТ — если ниже 8.0.\nЧем подтвердить: карточка фильма на Кинопоиске.",
        "market_prob": 0.48,
    },
    {
        "url": "https://nplus1.ru/news/demo-university-ai-grants",
        "feed_url": "https://nplus1.ru/rss",
        "source_name": "N + 1",
        "category": "study",
        "title": "Вузы объявили грантовый конкурс студенческих ИИ-проектов с призовым фондом",
        "summary": "Команды бакалавров и магистрантов смогут подать прототипы прикладных сервисов до конца семестра.",
        "ai_summary": "Открылся межвузовский грантовый конкурс для студенческих команд с прикладными ИИ-проектами. Финалисты получат облачные гранты и оплачиваемые стажировки.",
        "ai_tags": ["Учёба", "Гранты", "Студенты"],
        "hours_ago": 5,
        "closes_days": 10,
        "market_title": "Подадут ли на студенческий ИИ-конкурс больше 300 заявок до дедлайна?",
        "market_criteria": "ДА — если организаторы объявят о 300+ поданных проектах.\nНЕТ — если меньше 300.\nЧем подтвердить: итоги приёма заявок на сайте конкурса.",
        "market_prob": 0.72,
    },
    {
        "url": "https://dtf.ru/games/demo-indie-rpg-release-window",
        "feed_url": "https://dtf.ru/rss/all",
        "source_name": "DTF",
        "category": "games",
        "title": "Разработчики долгожданной инди-RPG показали 20 минут геймплея",
        "summary": "В новом трейлере авторы продемонстрировали боевую систему и пообещали назвать дату выхода в этом месяце.",
        "ai_summary": "Студия показала большой геймплейный ролик кооперативной инди-RPG. Игроки спорят, успеют ли авторы выпустить ранний доступ без переноса.",
        "ai_tags": ["Инди-игры", "RPG", "Steam"],
        "hours_ago": 7,
        "closes_days": 5,
        "market_title": "Выйдет ли новая инди-RPG в ранний доступ в Steam без переноса?",
        "market_criteria": "ДА — если игра станет доступна для покупки в Steam до конца квартала.\nНЕТ — при переносе.\nЧем подтвердить: страница игры в Steam.",
        "market_prob": 0.42,
    },
    {
        "url": "https://vc.ru/tech/demo-telegram-miniapps-update",
        "feed_url": "https://vc.ru/rss/all",
        "source_name": "vc.ru",
        "category": "tech",
        "title": "Telegram анонсировал ускоренную загрузку Mini Apps и новые виджеты",
        "summary": "Обновление позволит мини-приложениям кешировать экраны и быстрее открываться прямо из чатов.",
        "ai_summary": "В бете Telegram тестируют быстрый холодный старт Mini Apps и новые виджеты на главный экран. Релиз ожидается в ближайшем апдейте клиента.",
        "ai_tags": ["Telegram", "Mini Apps", "Продукт"],
        "hours_ago": 9,
        "closes_days": 6,
        "market_title": "Выпустит ли Telegram обновление с виджетами Mini Apps в ближайшие 2 недели?",
        "market_criteria": "ДА — если фича выйдет в стабильном обновлении Telegram.\nНЕТ — если задержится.\nЧем подтвердить: официальный блог Telegram.",
        "market_prob": 0.68,
    },
    {
        "url": "https://www.sports.ru/basketball/demo-playoff-series",
        "feed_url": "https://www.sports.ru/rss/main.xml",
        "source_name": "Sports.ru",
        "category": "sport",
        "title": "Решающий седьмой матч баскетбольной серии пройдёт при полном аншлаге",
        "summary": "Все билеты на арену раскупили за три часа после победы гостей в шестой игре.",
        "ai_summary": "Баскетбольная серия дошла до седьмого матча после камбэка в четвёртой четверти. Обе команды подходят к игре без ключевых травм.",
        "ai_tags": ["Баскетбол", "Плей-офф", "Матч"],
        "hours_ago": 11,
        "closes_days": 2,
        "market_title": "Пробьют ли команды тотал больше 210 очков в седьмом матче серии?",
        "market_criteria": "ДА — если суммарный счёт матча составит 211+ очков (с учётом овертайма).\nНЕТ — если 210 или меньше.\nЧем подтвердить: официальный протокол лиги.",
        "market_prob": 0.53,
    },
    {
        "url": "https://habr.com/ru/news/demo-python-release-speed",
        "feed_url": "https://habr.com/ru/rss/news/",
        "source_name": "Хабр",
        "category": "study",
        "title": "Опубликован новый открытый курс по алгоритмам и системному дизайну на Python",
        "summary": "Материалы включают интерактивные задачи, разбор реальных архитектур и тесты производительности.",
        "ai_summary": "Вышел бесплатный практический курс по алгоритмам и распределённым системам на Python — за первые два дня на него записались больше 6 тысяч студентов.",
        "ai_tags": ["Python", "Обучение", "Алгоритмы"],
        "hours_ago": 15,
        "closes_days": 8,
        "market_title": "Наберёт ли открытый курс по Python 15 000 участников за первую неделю?",
        "market_criteria": "ДА — если число записавшихся достигнет 15 000+.\nНЕТ — если меньше.\nЧем подтвердить: счётчик участников на странице курса.",
        "market_prob": 0.59,
    },
    {
        "url": "https://dtf.ru/music/demo-summer-festival-lineup",
        "feed_url": "https://dtf.ru/rss/all",
        "source_name": "DTF",
        "category": "fun",
        "title": "Организаторы крупного музыкального фестиваля раскрыли первую волну хедлайнеров",
        "summary": "В лайнап вошли инди-группы и электронные артисты, вторая волна имён выйдет на следующей неделе.",
        "ai_summary": "Стали известны первые хедлайнеры крупного музыкального фестиваля — фанаты гадают, раскупят ли билеты ранней волны за 48 часов.",
        "ai_tags": ["Музыка", "Фестиваль", "Афиша"],
        "hours_ago": 19,
        "closes_days": 4,
        "market_title": "Раскупят ли билеты первой волны фестиваля за 48 часов?",
        "market_criteria": "ДА — если организаторы объявят sold-out первой волны в течение 48 часов.\nНЕТ — если билеты останутся в продаже.\nЧем подтвердить: официальный канал фестиваля.",
        "market_prob": 0.39,
    },
)


class Command(BaseCommand):
    help = "Seed demo Zen news prediction cards (every card has an AI summary + linked market)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Remove previously seeded demo news articles first.")

    def handle(self, *args, **opts):
        now = timezone.now()
        if opts["reset"]:
            demo_fps = [hashlib.sha256(item["url"].encode()).hexdigest() for item in DEMO_NEWS]
            deleted, _ = NewsArticle.objects.filter(fingerprint__in=demo_fps).delete()
            self.stdout.write(f"Removed {deleted} demo news articles.")

        created_news = 0
        created_markets = 0
        for item in DEMO_NEWS:
            fp = hashlib.sha256(item["url"].encode()).hexdigest()
            source_ref = f"news:{fp}"
            question = Question.objects.filter(source_ref=source_ref).first()
            closes_days = item.get("closes_days", 5)
            if question is None:
                question = services.create_question(
                    title=item["market_title"],
                    resolution_criteria=item["market_criteria"] + "\n\nНовость: " + item["url"],
                    deadline=now + timedelta(days=closes_days),
                    resolves_at=now + timedelta(days=closes_days + 1),
                    initial_prob=item.get("market_prob", 0.5),
                    category=item["category"],
                    source_type=Question.Source.NEWS,
                    source_ref=source_ref,
                )
                if question.publication_state != "approved":
                    Question.objects.filter(pk=question.pk).update(publication_state="approved")
                    question.refresh_from_db()
                created_markets += 1

            _, was_created = NewsArticle.objects.update_or_create(
                fingerprint=fp,
                defaults={
                    "url": item["url"],
                    "feed_url": item["feed_url"],
                    "source_name": item["source_name"],
                    "category": item["category"],
                    "title": item["title"],
                    "summary": item["summary"],
                    "ai_summary": item["ai_summary"],
                    "ai_tags": item["ai_tags"],
                    "ai_enriched_at": now,
                    "published_at": now - timedelta(hours=item["hours_ago"]),
                    "status": NewsArticle.Status.CREATED,
                    "reason": "",
                    "question": question,
                },
            )
            if was_created:
                created_news += 1

        self.stdout.write(self.style.SUCCESS(
            f"Seeded Zen news predictions: {created_news} new articles ({len(DEMO_NEWS)} total), {created_markets} new linked markets."
        ))
