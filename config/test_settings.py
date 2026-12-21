"""Fast isolated tests; application settings use PostgreSQL."""
from .settings import *

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
# A developer's .env may hold the production bot tokens: tests must never reach Telegram or GitHub
# with them (an unmocked call left a live keep-alive connection that broke the transport tests).
TELEGRAM_BOT_TOKEN = ""
MODERATION_BOT_TOKEN = ""
GITHUB_TOKEN = ""
# A key from a developer's .env must never make tests call the real model.
LLM_API_KEY = ""
# Derived from LLM_API_KEY when settings.py loads, so it keeps the developer's key unless blanked here.
AI_RESOLVE_API_KEY = ""
# The daily digest never goes out from tests; test_daily_digest.py turns it on with a mocked bot.
DAILY_DIGEST_ENABLED = False
# Tests never fetch live news. Each source is mocked explicitly.
NEWS_FEEDS = ()
FEED_DRAFTS_TRENDS_URL = ""
YOUTUBE_API_KEY = ""
PREMODERATION_ENABLED = False
PREMODERATION_API_KEY = ""
# The old site keeps its tests until it is removed; config/urls.py reads this at import.
LEGACY_SITE_ENABLED = True
