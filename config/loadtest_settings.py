"""Private settings for the subprocesses started by scripts/loadtest.py."""
import os
import re

from django.core.exceptions import ImproperlyConfigured

from .postgres_test_settings import *

database = os.environ.get("PM_LOADTEST_DATABASE", "")
token = os.environ.get("PM_LOADTEST_TOKEN", "")
host = os.environ.get("PM_LOADTEST_PG_HOST", "127.0.0.1")
if not re.fullmatch(r"pm_loadtest_[0-9a-f]{32}", database) or not re.fullmatch(r"[0-9a-f]{64}", token):
    raise ImproperlyConfigured("Запускайте стенд через scripts/loadtest.py.")
if host not in ("127.0.0.1", "::1", "localhost") and not host.startswith("/"):
    raise ImproperlyConfigured("Для нагрузочного теста нужен локальный PostgreSQL.")

DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql",
    "NAME": database,
    "HOST": host,
    "PORT": os.environ.get("PM_LOADTEST_PG_PORT", "5432"),
    "USER": os.environ.get("PM_LOADTEST_PG_USER", "prediction_market"),
    "PASSWORD": os.environ.get("PM_LOADTEST_PG_PASSWORD", "local-development-password"),
}}
ALLOWED_HOSTS = ["127.0.0.1"]
TELEGRAM_BOT_TOKEN = token
SITE_URL = "http://127.0.0.1"
