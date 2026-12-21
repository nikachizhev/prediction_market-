"""Exercise production middleware independently of the developer's .env."""
import runpy
import secrets
from unittest.mock import patch

import pytest
from django.core.checks import WARNING, run_checks
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.middleware.security import SecurityMiddleware
from django.test import override_settings


def config(**env):
    values = {
        "DJANGO_DEBUG": "0",
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(50),
        "SITE_URL": "https://ci.example.test",
        **env,
    }
    with patch.dict("os.environ", values, clear=True), patch("dotenv.load_dotenv"):
        return runpy.run_path("config/settings.py")


@pytest.fixture
def deployment():
    settings = config()
    names = ("DEBUG", "SECRET_KEY", "ALLOWED_HOSTS", "SECURE_PROXY_SSL_HEADER",
             "SECURE_SSL_REDIRECT", "SECURE_REDIRECT_EXEMPT", "SECURE_HSTS_SECONDS",
             "SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE")
    with override_settings(**{name: settings[name] for name in names}):
        yield SecurityMiddleware(lambda request: HttpResponse("ok"))


def test_deployment_checks_only_have_domain_policy_warnings(deployment):
    issues = run_checks(include_deployment_checks=True)
    unexpected = [issue for issue in issues if issue.level >= WARNING
                  and issue.id not in {"security.W005", "security.W021"}]
    assert not unexpected, [issue.id for issue in unexpected]


def test_caddy_can_forward_https_without_redirect_loop(deployment, rf):
    request = rf.get("/app/", HTTP_HOST="ci.example.test", HTTP_X_FORWARDED_PROTO="https")
    response = deployment(request)
    assert response.status_code == 200
    assert response["Strict-Transport-Security"] == "max-age=3600"


def test_redirect_keeps_path_and_query(deployment, rf):
    response = deployment(rf.get("/app/?market=12", HTTP_HOST="ci.example.test"))
    assert response.status_code == 301
    assert response["Location"] == "https://ci.example.test/app/?market=12"


def test_prometheus_path_is_the_only_http_exception(deployment, rf):
    for path, status in [("/metrics", 200), ("/metrics/", 301), ("/admin/", 301)]:
        assert deployment(rf.get(path, HTTP_HOST="127.0.0.1:8000")).status_code == status


def test_local_debug_supports_plain_http():
    values = config(DJANGO_DEBUG="1", SITE_URL="http://127.0.0.1:8000", DJANGO_SECRET_KEY="")
    assert not values["SECURE_SSL_REDIRECT"]
    assert not values["SESSION_COOKIE_SECURE"]
    assert not values["CSRF_COOKIE_SECURE"]
    assert not values["SECURE_HSTS_SECONDS"]


@pytest.mark.parametrize("env", [
    {"DJANGO_SECRET_KEY": ""},
    {"DJANGO_SECRET_KEY": "short"},
    {"SITE_URL": "http://example.test"},
    {"SITE_URL": "https://example.test/app/"},
])
def test_invalid_deployment_settings_fail_early(env):
    with pytest.raises(ImproperlyConfigured):
        config(**env)
