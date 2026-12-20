"""Run a disposable Mini App on localhost. No PostgreSQL, bot, external feeds or model required."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import timedelta

ROOT = Path(__file__).resolve().parents[1]
# Fictional demo questions with stable links to the relevant public sites.
SAMPLES = [
    ("fun", "Возглавит ли концерт Басты чарт YouTube за сутки?",
     "Баста выложил полную версию стадионного шоу", "https://charts.youtube.com/", 5),
    ("sport", "Забьёт ли «Барселона» хотя бы три гола «Сосьедаду»?",
     "Команда возвращается на домашнее поле после двух выездных игр", "https://www.laliga.com/", 3),
    ("games", "Побьёт ли Counter-Strike 2 рекорд онлайна в выходные?",
     "В Steam стартовала зимняя распродажа", "https://store.steampowered.com/charts/", 18),
    ("tech", "Успеет ли Starship стартовать до конца недели?",
     "Открылось новое окно для запуска ракеты", "https://www.spacex.com/launches/", 29),
    ("fun", "Соберут ли новые «Ёлки» миллиард рублей за первый уикенд?",
     "В прокат вышло продолжение праздничной комедии", "https://ekinobilet.fond-kino.ru/", 30),
    ("tech", "Покажет ли Apple новый процессор на этой неделе?",
     "Компания пригласила журналистов на презентацию", "https://www.apple.com/newsroom/", 47),
    ("fun", "Выпадет ли в Москве больше 10 см снега за сутки?",
     "Синоптики предупредили о приближении циклона", "https://meteoinfo.ru/", 24),
    ("study", "Займёт ли команда МГУ первое место в финале ICPC?",
     "Определились участники финала чемпионата по программированию", "https://icpc.global/", 35),
    ("fun", "Удержится ли альбом Zivert на вершине чарта до пятницы?",
     "Релиз обошёл прошлогодний хит по числу прослушиваний", "https://music.yandex.ru/chart", 42),
    ("games", "Соберёт ли трейлер The Witcher 4 пять миллионов просмотров?",
     "Студия показала первые минуты игры", "https://www.youtube.com/gaming", 48),
    ("sport", "Завершится ли финал Лиги чемпионов в основное время?",
     "Оба полуфинала завершились по пенальти", "https://www.uefa.com/", 24),
    ("tech", "Выйдет ли обновление Chrome в срок?",
     "Разработчики подтвердили дату релиза", "https://developer.chrome.com/", 16),
]


def populate():
    from django.utils import timezone
    from market import services
    from market.models import MarketDraft, Question, Trader

    now = timezone.now()
    reader = Trader.objects.create(telegram_chat_id=12345, name="Саша", pseudonym="Читатель",
                                   onboarded_at=now, referral_code="newsdemo")
    services.skip_daily_reward_today(reader)
    for i, (category, title, headline, url, hours) in enumerate(SAMPLES):
        creator = Trader.objects.create(name=f"Редактор {i}", pseudonym=f"Редактор {i}")
        rules = ("ДА, если «Барселона» забьёт минимум три гола в основное время с учётом добавленного. "
                 "НЕТ при двух голах или меньше. Проверяем по протоколу Ла Лиги. При отмене матча вернём монеты."
                 if category == "sport" and "Барселона" in title else
                 "ДА, если источник подтвердит событие к моменту итога. Иначе НЕТ.")
        q = services.create_market(creator, title=title, category=category, closes_at=now + timedelta(hours=hours),
                                   resolves_at=now + timedelta(hours=hours + 24),
                                   criteria="Демо. " + rules)
        MarketDraft.objects.create(feed=True, trader=creator, code=f"sample{i}", question=q, title=q.title,
                                   news_url=url, news_headline=headline, news_published_at=now - timedelta(hours=i),
                                   source_url=url, expires_at=now)
        if i >= 9:
            services.buy(reader, q, "yes", 10)
        if i == 10:
            for j in range(5):
                voter = Trader.objects.create(name=f"Игрок {j}", pseudonym=f"Игрок {j}")
                services.buy(voter, q, "yes" if j < 3 else "no", 10)
        if i >= 10:
            Question.objects.filter(pk=q.pk).update(deadline=now - timedelta(hours=i))
            services.close_betting(q)
        if i == 10:
            services.resolve(q, "yes")


def serve(work: Path):
    sys.path.insert(0, str(ROOT))
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.test_settings"
    import django
    from django.conf import settings
    from django.core.management import call_command

    settings.DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": work / "demo.sqlite3"}}
    settings.ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
    settings.MEDIA_ROOT = work / "media"
    settings.MINIAPP_DIST = work / "dist"
    settings.TELEGRAM_BOT_TOKEN = secrets.token_hex(32)
    settings.AI_RESOLVE_API_KEY = ""
    settings.LEGACY_SITE_ENABLED = False
    settings.CONTEST_ENDS_AT = settings.GIVEAWAY_ENDS_AT = ""
    django.setup()
    from market.miniapp_auth import sign_init_data

    call_command("migrate", interactive=False, verbosity=0)
    populate()
    init = sign_init_data({"auth_date": str(int(time.time())), "user": json.dumps({"id": 12345, "first_name": "Саша"})},
                          settings.TELEGRAM_BOT_TOKEN)
    subprocess.run(["node", "node_modules/vite/bin/vite.js", "build", "--outDir", str(settings.MINIAPP_DIST),
                    "--emptyOutDir", "--logLevel", "warn"], cwd=ROOT / "miniapp", check=True,
                   env={**os.environ, "VITE_DEV_INIT_DATA": init, "VITE_NEWS_DEMO": "1"})
    index = settings.MINIAPP_DIST / "index.html"
    index.write_text(index.read_text(encoding="utf-8").replace(
        '<script src="https://telegram.org/js/telegram-web-app.js"></script>', '<link rel="icon" href="data:,">'),
        encoding="utf-8")
    print("Демо на тестовых данных  http://127.0.0.1:8173/app/news", flush=True)
    call_command("runserver", "127.0.0.1:8173", use_reloader=False, use_threading=False)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="prediction-news-") as directory:
        serve(Path(directory))
