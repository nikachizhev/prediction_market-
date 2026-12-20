"""Isolated PostgreSQL tests, including real row-lock concurrency checks."""
import os
from uuid import uuid4
from .settings import *

DATABASES['default']['TEST'] = {'NAME': os.environ.get('SAFETY_TEST_DATABASE', 'test_prediction_market_'+uuid4().hex)}
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
# A developer's .env may hold the production bot tokens: tests must never reach Telegram or GitHub
# with them (an unmocked call left a live keep-alive connection that broke the transport tests).
TELEGRAM_BOT_TOKEN = ""
MODERATION_BOT_TOKEN = ""
NEWS_TELEGRAM_CHANNEL_IDS = NEWS_TELEGRAM_AI_CHANNEL_IDS = frozenset()
GITHUB_TOKEN = ""
# A key from a developer's .env must never make tests call the real model.
LLM_API_KEY = ""
# The daily digest never goes out from tests; test_daily_digest.py turns it on with a mocked bot.
DAILY_DIGEST_ENABLED = False
# Tests never fetch Google Trends or YouTube (a developer's .env may hold a key); the feed drafts tests mock them.
FEED_DRAFTS_TRENDS_URL = ""
YOUTUBE_API_KEY = ""
PREMODERATION_ENABLED = False
PREMODERATION_API_KEY = ""
# The old site keeps its tests until it is removed; config/urls.py reads this at import.
LEGACY_SITE_ENABLED = True
