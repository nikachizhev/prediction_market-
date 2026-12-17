"""GET /api/markets?scope=chats: all markets of my closed chats in one list (spec E8.3)."""
import json
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.test import override_settings
from django.utils import timezone

from market.models import Group, GroupMembership, Question, Trader
from market.tests.test_miniapp_auth import TOKEN, init_data

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("bot_token")]


@pytest.fixture
def bot_token():
    with override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_BOT_USERNAME="predbot"):
        yield


@pytest.fixture(autouse=True)
def bot_send():
    """Bot messages are never sent to Telegram in tests."""
    with patch("market.telegram.send", return_value={"message_id": 1}):
        yield


class Api:
    def __init__(self, client, user_id, **user):
        self.client, self.header = client, f"tma {init_data(user_id, **user)}"

    def get(self, path, **params):
        response = self.client.get(f"/api/{path}", params, HTTP_AUTHORIZATION=self.header)
        return response.status_code, response.json()


@pytest.fixture
def anya(client):
    api = Api(client, 1001, first_name="Аня")
    api.client.post("/api/session", HTTP_AUTHORIZATION=api.header,
                    content_type="application/json", data=json.dumps({}))
    return api


@pytest.fixture
def boris(client):
    api = Api(client, 1002, first_name="Борис")
    api.client.post("/api/session", HTTP_AUTHORIZATION=api.header,
                    content_type="application/json", data=json.dumps({}))
    return api


def trader(user_id):
    return Trader.objects.get(telegram_chat_id=user_id)


def make_chat(owner, code="c1", title="Группа ПИ-24"):
    group = Group.objects.create(
        name=title, kind="chat", telegram_chat_id=-100500 - hash(code) % 1000,
        code=code, bot_active=True, member_count=12, owner=owner,
    )
    GroupMembership.objects.create(trader=owner, group=group, status="active", checked_at=timezone.now())
    return group


def make_market(group, creator, title, *, category="study", status=None,
                resolved_days_ago=None, created_hours_ago=0):
    now = timezone.now()
    status = status or Question.Status.OPEN
    q = Question.objects.create(
        title=title, resolution_criteria="По объявлению в чате", category=category,
        kind=Question.Kind.LMSR, status=status, creator=creator, group=group,
        publication_state="approved",
        deadline=now + timedelta(days=7),
        resolves_at=now + timedelta(days=8),
        resolved_at=now - timedelta(days=resolved_days_ago) if resolved_days_ago is not None else None,
        initial_prob=0.5, b=100,
    )
    if created_hours_ago:
        Question.objects.filter(pk=q.pk).update(created_at=now - timedelta(hours=created_hours_ago))
        q.refresh_from_db()
    return q


def make_public(creator, title="Публичный"):
    return Question.objects.create(
        title=title, resolution_criteria="x", category="study",
        kind=Question.Kind.LMSR, status=Question.Status.OPEN, creator=creator,
        publication_state="approved", deadline=timezone.now() + timedelta(days=7),
        initial_prob=0.5, b=100,
    )


def test_only_my_chat_markets(anya):
    my_chat = make_chat(trader(1001))
    make_market(my_chat, trader(1001), "Мой рынок")
    other_chat = make_chat(trader(1001), code="c2", title="Чужой чат")
    GroupMembership.objects.filter(trader=trader(1001), group=other_chat).delete()
    make_market(other_chat, trader(1001), "Чужой рынок")
    make_public(trader(1001))

    code, data = anya.get("markets", scope="chats")
    assert code == 200
    assert [m["title"] for m in data["items"]] == ["Мой рынок"]
    assert data["items"][0]["chat"] == {"code": "c1", "title": "Группа ПИ-24"}


def test_open_first_then_finished(anya):
    chat = make_chat(trader(1001))
    make_market(chat, trader(1001), "Старый открытый", created_hours_ago=5)
    make_market(chat, trader(1001), "Новый открытый", created_hours_ago=1)
    make_market(chat, trader(1001), "Завершённый", status=Question.Status.RESOLVED, resolved_days_ago=1)

    code, data = anya.get("markets", scope="chats")
    assert code == 200
    assert [m["title"] for m in data["items"]] == ["Новый открытый", "Старый открытый", "Завершённый"]


def test_two_chats_merged(anya):
    c1 = make_chat(trader(1001), code="c1", title="Чат 1")
    c2 = make_chat(trader(1001), code="c2", title="Чат 2")
    make_market(c1, trader(1001), "Из первого")
    make_market(c2, trader(1001), "Из второго")

    code, data = anya.get("markets", scope="chats")
    assert code == 200
    assert {m["chat"]["code"] for m in data["items"]} == {"c1", "c2"}


def test_category_and_q_filter(anya):
    chat = make_chat(trader(1001))
    make_market(chat, trader(1001), "Футбол завтра", category="sport")
    make_market(chat, trader(1001), "Экзамен по физике", category="study")

    code, data = anya.get("markets", scope="chats", category="sport")
    assert code == 200 and [m["title"] for m in data["items"]] == ["Футбол завтра"]
    code, data = anya.get("markets", scope="chats", q="физике")
    assert code == 200 and [m["title"] for m in data["items"]] == ["Экзамен по физике"]


def test_pagination(anya):
    chat = make_chat(trader(1001))
    for i in range(25):
        make_market(chat, trader(1001), f"Рынок {i:02d}")

    code, page1 = anya.get("markets", scope="chats")
    assert code == 200
    assert len(page1["items"]) == 20 and page1["next_page"] == 2 and page1["total"] == 25
    code, page2 = anya.get("markets", scope="chats", page=2)
    assert code == 200
    assert len(page2["items"]) == 5 and page2["next_page"] is None


def test_left_chat_hides_markets(anya):
    chat = make_chat(trader(1001))
    make_market(chat, trader(1001), "Рынок")
    GroupMembership.objects.filter(trader=trader(1001), group=chat).update(status="left")

    code, data = anya.get("markets", scope="chats")
    assert code == 200 and data["items"] == []


def test_unknown_scope_is_400(anya):
    code, data = anya.get("markets", scope="foo")
    assert code == 400 and "раздел" in data["error"].lower()


def test_scope_missing_keeps_public_feed(anya):
    chat = make_chat(trader(1001))
    make_market(chat, trader(1001), "Рынок чата")
    make_public(trader(1001), title="Публичный")

    code, data = anya.get("markets")
    assert code == 200 and [m["title"] for m in data["items"]] == ["Публичный"]

def test_stale_membership_rechecked(anya):
    chat = make_chat(trader(1001))
    make_market(chat, trader(1001), "Рынок")
    GroupMembership.objects.filter(trader=trader(1001), group=chat).update(
        checked_at=timezone.now() - timedelta(days=1))
    with patch("market.telegram.api", return_value={"status": "left"}) as telegram_api:
        code, data = anya.get("markets", scope="chats")
    assert code == 200 and data["items"] == [] and data["total"] == 0
    assert telegram_api.call_args.args[0] == "getChatMember"
    assert GroupMembership.objects.get(trader=trader(1001), group=chat).status == "left"


def test_hidden_and_unapproved_not_in_private_feed(anya):
    chat = make_chat(trader(1001))
    owner = trader(1001)
    hidden = make_market(chat, owner, "Скрытый")
    Question.objects.filter(pk=hidden.pk).update(hidden_at=timezone.now())
    pending = make_market(chat, owner, "Не опубликован")
    Question.objects.filter(pk=pending.pk).update(publication_state="pending")
    parent = make_market(chat, owner, "Основной")
    child = make_market(chat, owner, "Вариант")
    Question.objects.filter(pk=child.pk).update(parent=parent)
    code, data = anya.get("markets", scope="chats")
    assert code == 200 and [m["id"] for m in data["items"]] == [parent.pk]


def test_scope_chats_fixed_newest_across_chats(anya):
    owner = trader(1001)
    a = make_chat(owner, code="a")
    b = make_chat(owner, code="b")
    old = make_market(a, owner, "Старый", created_hours_ago=20)
    middle = make_market(b, owner, "Средний", created_hours_ago=10)
    latest = make_market(a, owner, "Последний", created_hours_ago=1)
    code, data = anya.get("markets", scope="chats", sort="recommended")
    assert code == 200
    assert [m["id"] for m in data["items"]] == [latest.pk, middle.pk, old.pk]
    assert all("recommendation_reason" not in m for m in data["items"])
