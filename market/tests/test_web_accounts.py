import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from market import telegram
from market.models import TelegramAuth, Trader

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def web(settings):
    settings.ROOT_URLCONF = "market.tests.urls_legacy_off"
    settings.TELEGRAM_BOT_USERNAME = "test_bot"
    settings.TELEGRAM_BOT_TOKEN = "fake"


@pytest.fixture
def code(monkeypatch):
    messages = []
    monkeypatch.setattr(telegram, "send", lambda chat, text: messages.append(text))

    def generate(purpose="login", chat=135):
        telegram.handle_update({"message": {
            "text": "/start web_" + purpose, "chat": {"id": chat, "type": "private"},
            "from": {"id": chat, "first_name": "Alex"},
        }})
        return messages[-1].splitlines()[1]

    return generate


def register(client):
    password = "longExample!Pass827"
    response = client.post("/web/register/", dict(username="alex", password1=password, password2=password))
    assert response.url == "/web/"
    return get_user_model().objects.get(username="alex")


def test_registration_and_logout(client):
    assert client.get("/web").url == "/web/"
    assert b'name="email"' not in client.get("/web/register/").content
    user = register(client)
    assert not user.email and user.trader.balance == 1000
    assert user.trader.ledger.count() == 1
    assert client.get("/web/account/").status_code == 200
    assert client.post("/web/logout/").url == "/web/login/"
    assert client.get("/web/account/").status_code == 302
    assert client.post("/web/login/", dict(username="alex", password="longExample!Pass827")).url == "/web/"


def test_link_preserves_balance_and_code_purpose(client, code):
    user = register(client)
    assert client.post("/web/account/", {"code": code()}).status_code == 200
    assert client.post("/web/account/", {"code": code("link")}).status_code == 302
    client.logout()
    token = code()
    assert client.post("/web/telegram/", {"code": token}).url == "/web/"
    assert int(client.session["_auth_user_id"]) == user.pk
    trader = Trader.objects.get(telegram_chat_id=135)
    assert trader.balance == 1000 and trader.ledger.count() == 1
    client.logout()
    assert client.post("/web/telegram/", {"code": token}).status_code == 200
    assert "_auth_user_id" not in client.session


def test_existing_miniapp_profile(client, code):
    trader = Trader.objects.create(telegram_chat_id=135, balance=754, name="Alex", pseudonym="A")
    register(client)
    assert client.post("/web/account/", {"code": code("link")}).status_code == 200
    client.logout()
    assert client.post("/web/telegram/", {"code": code()}).status_code == 302
    trader.refresh_from_db()
    assert trader.balance == 754 and trader.user.username != "alex"
    assert not trader.user.has_usable_password()
    assert int(client.session["_auth_user_id"]) == trader.user_id


def test_expired_or_wrong_code(client, code):
    assert client.post("/web/telegram/", {"code": code("link")}).status_code == 200
    token = code()
    TelegramAuth.objects.update(expires_at=timezone.now())
    assert client.post("/web/telegram/", {"code": token}).status_code == 200
    assert not Trader.objects.exists()


def test_new_telegram_account(client, code):
    assert client.post("/web/telegram/", {"code": code()}).status_code == 302
    assert Trader.objects.get(telegram_chat_id=135).balance == 1000
    assert client.post("/api/session", headers={"X-Market-Client": "web"}).status_code == 200


@pytest.mark.parametrize("path", ["register", "telegram", "account", "logout"])
def test_web_forms_require_csrf(path):
    from django.test import Client
    client = Client(enforce_csrf_checks=True)
    assert client.post(f"/web/{path}/", {}).status_code == 403


@pytest.mark.parametrize("flags", [{"is_staff": True}, {"is_active": False}, {"is_superuser": True}])
def test_restricted_user_cannot_login_via_bot(client, code, flags):
    user = get_user_model().objects.create_user(username="restricted", **flags)
    Trader.objects.create(telegram_chat_id=135, user=user)
    assert client.post("/web/telegram/", {"code": code()}).status_code == 200
    assert "_auth_user_id" not in client.session


def test_password_validation_and_duplicate_username(client):
    assert client.post("/web/register/", dict(username="alex", password1="123", password2="123")).status_code == 200
    assert not Trader.objects.exists()
    register(client)
    client.logout()
    password = "DuplicateTest!831"
    assert client.post("/web/register/", dict(username="alex", password1=password, password2=password)).status_code == 200
    assert Trader.objects.count() == 1
    assert "_auth_user_id" not in client.session
