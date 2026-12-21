import os
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
SITE_URL = os.environ.get("SITE_URL", "http://127.0.0.1:8000").rstrip("/")
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if DEBUG:
    SECRET_KEY = SECRET_KEY or "dev-insecure-key-change-me"
    ALLOWED_HOSTS = ["*"]
else:
    if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 5 or SECRET_KEY.startswith("django-insecure-"):
        raise ImproperlyConfigured("Set a strong, persistent DJANGO_SECRET_KEY before deployment.")
    _origin = urlsplit(SITE_URL)
    if (_origin.scheme != "https" or not _origin.hostname or _origin.username is not None
            or _origin.path or _origin.query or _origin.fragment):
        raise ImproperlyConfigured("SITE_URL must be the public HTTPS origin.")
    ALLOWED_HOSTS = [_origin.hostname, "localhost", "127.0.0.1", "[::1]"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "market",
    "sources",
    "abmock",
]

MIDDLEWARE = [
    "market.http_metrics.MetricsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "market.middleware.DailyRewardMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "market.context_processors.current_trader",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "prediction_market"),
        "USER": os.environ.get("POSTGRES_USER", "prediction_market"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "local-development-password"),
        "HOST": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
# The old server-rendered site (e-mail registration, password login, trading pages), the A/B mock and sources.
# The product signs people in through Telegram only (spec E1), so outside DEBUG the old routes are closed
# unless LEGACY_SITE_ENABLED=1; see config/urls.py.
LEGACY_SITE_ENABLED = os.environ.get("LEGACY_SITE_ENABLED", "1" if DEBUG else "0") == "1"
LOGIN_URL = "market:login"
LOGIN_REDIRECT_URL = "market:welcome"
LOGOUT_REDIRECT_URL = "market:markets"
PASSWORD_RESET_TIMEOUT = 3600

LANGUAGE_CODE = "ru"
TIME_ZONE = "Europe/Moscow"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = Path(os.environ.get("STATIC_ROOT", BASE_DIR / "staticfiles"))
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Economy (spec E5). The only place these numbers live; screens read them from the API.
START_BALANCE = 1000            # starter pack, once per Telegram ID
# First open of the day (Moscow date): flat, the run of days pays for forecasts instead (spec E12.1, T56).
DAILY_BONUS = 20
INSURANCE_AMOUNT = 200          # once a week if balance < threshold and no open positions
INSURANCE_THRESHOLD = 50
INSURANCE_PERIOD_DAYS = 7
TRADE_LIMIT_SHARE = "0.20"      # one trade: at most 20% of balance...
MAX_TRADE = 200                 # ...and at most this
MARKET_CAP = 500                # invested in one market at most
MARKET_CREATION_COST = 100      # subsidy for the market maker, covers b*ln2
LMSR_DEFAULT_B = 144            # 144 * ln 2 ~= 99.8 <= MARKET_CREATION_COST
TRADE_FEE = "0.02"              # of every trade; held in the market until it is settled
CREATOR_FEE_SHARE = "0.5"       # the creator's part of the fee; the rest burns
DISPUTE_COST = 20               # refunded if the dispute is upheld
DISPUTE_WINDOW_HOURS = 24
RESOLUTION_TIMEOUT_HOURS = 72   # creator silent this long after resolves_at -> market is cancelled
# Phase 3d (spec E4): the creator is right by default; proof only on dispute; a silent creator -> participants.
PARTICIPANT_PROPOSAL_HOURS = 24 # after resolves_at a participant may state the outcome if the creator hasn't
PROPOSAL_BOND = 20              # a participant's stake on the stated outcome; back when it stands, burns if overturned
EVIDENCE_HOURS = 24             # on dispute the outcome's author has this long to send proof (one reminder)
MARKETS_PER_DAY = 3
MARKET_MIN_HOURS = 1
MARKET_MAX_DAYS = 365
COMPLAINTS_TO_HIDE = 3
REFERRAL_REWARD = 300           # to both the friend and the inviter...
# ...once the friend has bought in this many different markets. Spec E5 says 5; 2 since 18.12.2026 for the
# contest (spec E5, «Конкурс 18–20.12.2026») — with a thin feed hardly anyone reached 5. Bonuses never count
# as rating profit and the monthly cap stays, so farming gains nothing on the boards.
REFERRAL_PREDICTIONS = 2
REFERRAL_MONTHLY_CAP = 10       # rewards per inviter per calendar month (Moscow)
NOTIFY_DAILY_CAP = 5            # bot notifications per user per Moscow day (spec E6.3)
NOTIFY_QUIET_HOURS = (23, 9)    # Moscow time: queued notifications wait until the end
NOTIFY_MOVE_POINTS = 10         # a tracked market moved this many percentage points in 24 h
NOTIFY_CLOSING_HOURS = 24       # «до конца приёма прогнозов 24 часа»
BOT_MARKETS_PAGE = 10           # «Мои рынки» in the bot: buttons per message
RATING_ACCURACY_MIN_RESOLVED = 20  # accuracy rating counts traders with at least this many resolved predictions
MAX_BET = MAX_TRADE             # legacy name used by the old server-rendered pages
# Closed chats (spec E8). A chat market costs by chat size; b = cost / ln 2 rounded down, so it never prints coins.
CHAT_CREATION_TIERS = ((15, 40), (50, 70))  # (members up to, cost); bigger chats pay MARKET_CREATION_COST
CHAT_CREATION_COST_MIN = 30     # the chat admin may set an own price within these bounds
CHAT_CREATION_COST_MAX = 200
CHAT_MEMBER_CHECK_MINUTES = 10  # getChatMember answer is trusted this long
CHAT_DAILY_POSTS = 5            # bot messages per chat per Moscow day
CHAT_DISPUTE_HOURS = 48         # chat admins silent this long -> the dispute goes to the project team
CHAT_ANNOUNCE_PARTICIPANTS = 3  # an unannounced chat market is announced once this many chat members bet (spec E8.4)
CHAT_DRAFT_HOURS = 24           # a /market draft lives this long (spec E9.4)
# 1-on-1 challenges (spec E11, phase 3e). The stake also obeys the trade limit (TRADE_LIMIT_SHARE, MAX_TRADE).
CHALLENGE_MIN_STAKE = 10
CHALLENGE_FEE = "0.02"          # of the common pot; burns entirely: there is no creator to share with
CHALLENGES_PER_DAY = 3          # new challenges per author per Moscow day
CHALLENGES_PER_PAIR_DAY = 2     # accepted per day between the same two people: keeps coins from being pumped
CHALLENGE_ACCEPT_HOURS = 24     # to accept, or until the outcome date if earlier
CHALLENGE_MIN_HOURS = 1         # the outcome date from now, at least...
CHALLENGE_MAX_DAYS = 30         # ...and at most
CHALLENGE_ANSWER_HOURS = 24     # for the second one to answer; silence means the first answer stands
CHALLENGE_SILENCE_HOURS = 72    # both silent this long after the outcome date -> stakes go back
# «Колесо дня» (spec E12.2): one free spin a Moscow day after a purchase of at least WHEEL_MIN_TRADE in a market.
# (prize, weight): the slices on the wheel are drawn by these weights; the average prize is about 11 coins.
WHEEL_PRIZES = ((5, 60), (10, 25), (25, 10), (50, 4), (100, 1))
WHEEL_MIN_TRADE = 10
# Off since 10.11.2026 (not part of the product for now): no API routes, no screen; the service refuses to spin.
WHEEL_ENABLED = os.environ.get("WHEEL_ENABLED", "0") == "1"
# «Доска почёта» (spec E12.3): the top-3 of the week by profit is frozen on Monday after 00:00 Moscow and
# keeps a frame for the week; a place needs at least this many resolved predictions in that week. No coins.
HONOR_TOP = 3
HONOR_MIN_RESOLVED = 1          # 10.11.2026: 1 at the start, raise to 3 with more than 20 forecasters a week
# Badges (spec E12.4): given once, no coins; cancelled markets count neither way.
BADGE_PROPHET_STREAK = 5        # «Пророк»: correct predictions in a row
BADGE_OPTIMIST_STREAK = 5       # «Оптимист»: wrong predictions in a row
BADGE_AGAINST_PROB = "0.20"     # «Против толпы»: bought a side priced below this...
BADGE_AGAINST_MIN_TRADE = 10    # ...for at least this many coins, and it won
BADGE_JUDGE_MARKETS = 10        # «Честный судья»: own markets resolved without an upheld dispute
BADGE_LEADER_PARTICIPANTS = 10  # «Заводила»: participants in one own market
BADGE_DUELIST_WINS = 5          # «Дуэлянт»: 1-on-1 challenges won
BADGE_MIN_STAKE = 10            # a prediction for badges: a position with at least this much put in, alive at the outcome
BADGE_JUDGE_MIN_PARTICIPANTS = 3  # «Честный судья» counts only markets the author resolved with this many participants
BADGE_DUELIST_OPPONENTS = 3     # «Дуэлянт»: the wins are against at least this many different people
# A badge completed by a market paid out before this moment is given silently (for the past, spec E12.4),
# whatever the order of the deploy and the first worker tick. ISO datetime; set it to the deploy day.
BADGES_NOTIFY_FROM = os.environ.get("BADGES_NOTIFY_FROM", "2026-11-20T00:00:00+03:00")
# Bonus for a forecast (spec E12.1, T56): the first purchase of a Moscow day of at least FORECAST_BONUS_MIN_TRADE
# in a market; the table goes by the day of the run, its last value repeats. A bonus: never counts as profit.
FORECAST_BONUS_STREAK = (5, 10, 15, 20, 25, 30)
FORECAST_BONUS_MIN_TRADE = 10
# Feed drafts (spec E9.6, T57): once a day after FEED_DRAFTS_HOUR (Moscow) the AI-outcome model with web search
# offers up to FEED_DRAFTS_PER_DAY markets about events of the next FEED_DRAFTS_HORIZON_DAYS in the moderation bot.
FEED_DRAFTS_ENABLED = os.environ.get("FEED_DRAFTS_ENABLED", "0") == "1"
FEED_DRAFTS_PER_DAY = 8
# The morning batch and manual commands fetch these feeds, never article pages.
NEWS_FEEDS = tuple(url.strip() for url in os.environ.get(
    "NEWS_FEEDS",
    "https://www.championat.com/rss/news/,https://www.film.ru/rss.xml,https://rss.stopgame.ru/rss_news.xml,"
    "https://3dnews.ru/news/rss/,https://www.intermedia.ru/rss,https://www.goha.ru/rss/news",
).split(",") if url.strip())
# Today's top searches in Russia (Google Trends RSS) go to the model as a starting point; empty — no trends.
FEED_DRAFTS_TRENDS_URL = os.environ.get("FEED_DRAFTS_TRENDS_URL", "https://trends.google.com/trending/rss?geo=RU")
# YouTube trending in FEED_DRAFTS_YOUTUBE_REGION (YouTube Data API v3, public data, 1 quota unit a day); no key — none.
YOUTUBE_API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()
FEED_DRAFTS_YOUTUBE_REGION = "RU"
FEED_DRAFTS_HORIZON_DAYS = 7
FEED_DRAFTS_HOUR = 9
FEED_DRAFTS_HOURS = 48          # a draft not used by then expires
FEED_DRAFTS_TIMEOUT = 180       # seconds: one answer with search and up to ~25 markets; AI_RESOLVE_TIMEOUT is too short
# One message to everyone (spec E12.6, T51): bot messages per second, below Telegram's ~30/s.
BROADCAST_RATE = 20

# Contest (18–20.12.2026): the feed banner and the «Пригласили» board. The banner shows until this moment
# (ISO with offset); empty — no contest. It ends with the calendar week, so the honor board (E12.3) picks the
# profit winners itself on Monday.
CONTEST_ENDS_AT = os.environ.get("CONTEST_ENDS_AT", "2026-12-20T23:59:59+03:00")

# Giveaway (decided 18.12.2026, an exception to spec E5 «no prizes of value»): the prizes are drawn by lot
# among active players. Tickets come for activity, never for how forecasts turned out (market/giveaway.py).
GIVEAWAY_STARTS_AT = os.environ.get("GIVEAWAY_STARTS_AT", "2026-12-18T00:00:00+03:00")
GIVEAWAY_ENDS_AT = os.environ.get("GIVEAWAY_ENDS_AT", "2026-12-30T23:59:59+03:00")  # empty — no giveaway
GIVEAWAY_DRAW_AT = os.environ.get("GIVEAWAY_DRAW_AT", "2026-12-31T18:00:00+03:00")
# Drawn in this order, one prize per person (changed 18.12.2026 from iPhone 16 and GTA 6 to a 2006–07 set).
GIVEAWAY_PRIZES = ("iPhone SE", "GTA: San Andreas", "Motorola RAZR V3")
GIVEAWAY_PRIZES_NOTE = os.environ.get(
    "GIVEAWAY_PRIZES_NOTE",
    "iPhone SE — первого поколения (2016), б/у в рабочем состоянии; GTA: San Andreas — на диске для PC; "
    "Motorola RAZR V3 — раскладушка, б/у в рабочем состоянии.")
GIVEAWAY_ORGANIZER = os.environ.get("GIVEAWAY_ORGANIZER", "команда проекта «Рынок прогнозов»")
GIVEAWAY_MIN_STAKE = 10         # a forecast: one purchase of at least this many coins...
GIVEAWAY_MIN_FORECASTS = 5      # ...to take part: this many forecasts
GIVEAWAY_MIN_MARKETS = 3        # ...in this many public-feed markets of other authors
GIVEAWAY_FRIEND_TICKETS = 2     # per invited friend who joined during the giveaway and takes part
GIVEAWAY_FRIENDS_CAP = 10
GIVEAWAY_MARKET_TICKETS = 2     # per own public-feed market with this many participants who take part
GIVEAWAY_MARKET_PARTICIPANTS = 5
GIVEAWAY_MARKETS_CAP = 3
GIVEAWAY_DAY_TICKETS = 1        # per Moscow day with a forecast
GIVEAWAY_DAYS_CAP = 7
# The team's Telegram IDs (they never get tickets) and traders disqualified after review (trader ids), comma-separated.
GIVEAWAY_EXCLUDED_TELEGRAM_IDS = frozenset(
    int(x) for x in os.environ.get("GIVEAWAY_EXCLUDED_TELEGRAM_IDS", "").replace(" ", "").split(",") if x)
GIVEAWAY_DISQUALIFIED = frozenset(
    int(x) for x in os.environ.get("GIVEAWAY_DISQUALIFIED", "").replace(" ", "").split(",") if x)

# AI rules helper (spec E9.1): any OpenAI-compatible chat completions API, OpenRouter by default.
# Without a key the helper is off and the creation wizard works as before.
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
LLM_MODEL = os.environ.get("LLM_MODEL", "deepseek/deepseek-v4.1-flash")
ASSIST_ENABLED = os.environ.get("ASSIST_ENABLED", "1") == "1"
ASSIST_DAILY_LIMIT = 20         # helper requests per user per Moscow day
ASSIST_TIMEOUT = 10             # seconds; no answer by then -> the wizard goes on without the helper
AB_BASE_RATE = 0.25
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
MODERATION_BOT_TOKEN = os.environ.get("MODERATION_BOT_TOKEN", "")
MODERATION_ADMIN_IDS = tuple(x.strip() for x in os.environ.get("MODERATION_ADMIN_IDS", "").split(",") if x.strip())
# Daily numbers for the team in the moderation bot (market/daily_digest.py): yesterday's, after this Moscow hour.
DAILY_DIGEST_ENABLED = os.environ.get("DAILY_DIGEST_ENABLED", "1") == "1"
DAILY_DIGEST_HOUR = 9

# The live sticker pack of market cards (market/market_stickers.py): the bot keeps a sticker per open public-feed
# market and redraws it when the price moves. Off unless MARKET_STICKERS_ENABLED=1 and an owner (Telegram ID) is set.
MARKET_STICKERS_ENABLED = os.environ.get("MARKET_STICKERS_ENABLED", "0") == "1"
MARKET_STICKERS_OWNER = int(os.environ.get("MARKET_STICKERS_OWNER", "0") or 0)
MARKET_STICKERS_NAME = os.environ.get("MARKET_STICKERS_NAME", "chutye_markets")   # the pack: <name>_by_<bot>
MARKET_STICKERS_MAX = 40            # the most popular open markets
MARKET_STICKERS_EVERY_MINUTES = 20  # how often the worker looks
MARKET_STICKERS_PER_RUN = 6         # changes per look: Telegram limits how fast sticker sets change
MARKET_STICKERS_MIN_MOVE = 1        # percentage points: a smaller move keeps the sticker
MARKET_STICKERS_REFRESH_HOURS = 24  # redraw anyway, so the week chart moves on
MARKET_STICKERS_RESULT_HOURS = 24   # a settled market shows its outcome this long, then leaves the pack
TELEGRAM_BOT_USERNAME = os.environ.get("TELEGRAM_BOT_USERNAME", "").lstrip("@")
TELEGRAM_APP_NAME = os.environ.get("TELEGRAM_APP_NAME", "app")  # short name of the Mini App in BotFather
TELEGRAM_INIT_DATA_MAX_AGE = 24 * 3600
# HTTP(S) proxy for Bot API calls of both bots, e.g. http://proxy-gw.vmaas.internal:3128 on a VM
# without direct access to api.telegram.org. Empty: connect directly. The public bot ignores HTTPS_PROXY.
TELEGRAM_PROXY = os.environ.get("TELEGRAM_PROXY", "").strip()
CSRF_TRUSTED_ORIGINS = [SITE_URL] if SITE_URL.startswith("https://") else []
# Caddy terminates TLS and sets X-Forwarded-Proto. Gunicorn listens on loopback.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = not DEBUG
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_HSTS_SECONDS = 0 if DEBUG else 3600
# Prometheus scrapes the token-protected endpoint directly on 127.0.0.1.
SECURE_REDIRECT_EXEMPT = [r"^metrics$"]
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "1") == "1"
EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "0") == "1"
EMAIL_TIMEOUT = 15
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", EMAIL_HOST_USER or "noreply@localhost")

MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", BASE_DIR / "media"))
MINIAPP_DIST = Path(os.environ.get("MINIAPP_DIST", BASE_DIR / "miniapp" / "dist"))
PREMODERATION_ENABLED = os.environ.get("PREMODERATION_ENABLED", "1") == "1"
PREMODERATION_MODEL = os.environ.get("PREMODERATION_MODEL", LLM_MODEL)
PREMODERATION_API_KEY = os.environ.get("PREMODERATION_API_KEY", LLM_API_KEY)
PREMODERATION_URL = os.environ.get("PREMODERATION_URL", LLM_BASE_URL)
PREMODERATION_LINK_HOSTS = {"github.com", "api.github.com", "docs.python.org"}

# Outcome from AI for public events (spec E4, phase 3e). Off until a model with web search is chosen.
AI_RESOLVE_ENABLED = os.environ.get("AI_RESOLVE_ENABLED", "0") == "1"
AI_RESOLVE_MODEL = os.environ.get("AI_RESOLVE_MODEL", LLM_MODEL)
AI_RESOLVE_ENGINE = os.environ.get("AI_RESOLVE_ENGINE", "exa")  # OpenRouter's web search engine
AI_RESOLVE_API_KEY = os.environ.get("AI_RESOLVE_API_KEY", LLM_API_KEY)
AI_RESOLVE_URL = os.environ.get("AI_RESOLVE_URL", LLM_BASE_URL)
AI_RESOLVE_TIMEOUT = 60         # seconds per request; web search is slow
AI_RESOLVE_ATTEMPTS = 2         # then the creator gets the usual question
AI_RESOLVE_WAIT_MINUTES = 10    # the creator's question never waits for AI longer than this
AI_RESOLVE_DAILY_LIMIT = 50     # requests per Moscow day, for all markets
AI_RESOLVE_MIN_CONFIDENCE = 0.95  # as in premoderation

# Opt-in internal monitoring; never expose without a bearer token.
METRICS_ENABLED = os.environ.get("METRICS_ENABLED", "0") == "1"
METRICS_TOKEN = os.environ.get("METRICS_TOKEN", "")
WORKER_METRICS_PORT = int(os.environ.get("WORKER_METRICS_PORT", "0"))
WORKER_METRICS_HOST = os.environ.get("WORKER_METRICS_HOST", "127.0.0.1")
OBSERVABILITY_DEMO = False
