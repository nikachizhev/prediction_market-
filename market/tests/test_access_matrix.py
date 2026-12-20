"""Cross-role checks on isolated Django records, with no real chat or bot."""
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.urls import reverse

from market import chats, moderation, premoderation
from market.models import (
    Group, MarketComplaint, ModerationAction, Notification, PublicationDecision,
    Question, Trader,
)
from market.tests.test_api import Api
from market.tests.test_miniapp_auth import TOKEN

pytestmark = pytest.mark.django_db


@pytest.fixture
def employee(django_user_model):
    def create(*, staff=True, active=True, permission=None):
        user = django_user_model.objects.create_user(
            username="reviewer", is_staff=staff, is_active=active,
        )
        if permission:
            user.user_permissions.add(Permission.objects.get(
                content_type__app_label="market", codename=permission,
            ))
        return user

    return create


@pytest.fixture
def complaint():
    market = Question.objects.create(title="Demo")
    reporter = Trader.objects.create(name="Reporter", pseudonym="Reporter")
    return MarketComplaint.objects.create(question=market, trader=reporter)


@pytest.mark.parametrize("staff,active,permission", [
    (True, True, None),
    (True, True, "view_question"),
    (False, True, "change_question"),
    (True, False, "change_question"),
])
def test_rejected_review_does_not_mutate_market_or_audit_log(
    employee, complaint, staff, active, permission,
):
    user = employee(staff=staff, active=active, permission=permission)
    draft = Question.objects.create(title="Awaiting review")
    Question.objects.filter(pk=draft.pk).update(publication_state="review")

    with pytest.raises(PermissionDenied):
        premoderation.review_manually(draft.pk, "approved", user)
    with pytest.raises(PermissionDenied):
        moderation.review(complaint.pk, "hide", user=user)

    draft.refresh_from_db()
    complaint.refresh_from_db()
    assert draft.publication_state == "review"
    assert complaint.status == MarketComplaint.Status.PENDING
    assert complaint.question.hidden_at is None
    assert not ModerationAction.objects.exists()
    assert not PublicationDecision.objects.exists()


def test_staff_with_change_permission_has_named_audit_trail(employee, complaint):
    user = employee(permission="change_question")
    market = moderation.review(complaint.pk, "hide", user=user)
    complaint.refresh_from_db()
    assert market.hidden_at is not None
    assert complaint.status == MarketComplaint.Status.UPHELD
    assert complaint.reviewed_by == f"django:{user.pk}"
    action = market.moderation_actions.get()
    assert action.action == "hide"
    assert action.actor == complaint.reviewed_by


def test_bot_review_respects_current_moderator_list(settings, complaint):
    settings.MODERATION_ADMIN_IDS = [101]
    assert moderation.admin_ids() == {101}
    settings.MODERATION_ADMIN_IDS = [102]
    with pytest.raises(PermissionDenied):
        moderation.review(complaint.pk, "dismiss", telegram_id=101)
    assert not ModerationAction.objects.exists()
    moderation.review(complaint.pk, "dismiss", telegram_id=102)
    complaint.refresh_from_db()
    assert complaint.status == MarketComplaint.Status.DISMISSED
    assert complaint.reviewed_by == "telegram:102"
    assert complaint.question.moderation_actions.get().actor == complaint.reviewed_by


def test_view_permission_allows_reading_proof_only(client, employee, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    market = Question.objects.create(title="Proof")
    market.evidence.save("example.png", ContentFile(b"test evidence"))
    user = employee(permission="view_question")
    client.force_login(user)
    url = reverse("admin:market_question_evidence", args=[market.pk])
    response = client.get(url)
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == b"test evidence"
    assert {'private', 'no-store'}.issubset(response['Cache-Control'].split(', '))

    # Revoke the permission while the staff session is still logged in.
    user.user_permissions.clear()
    assert client.get(url).status_code == 403


@pytest.fixture
def chat_member(settings, client):
    settings.TELEGRAM_BOT_TOKEN = TOKEN
    settings.CHAT_MEMBER_CHECK_MINUTES = 10
    api = Api(client, 8041)
    assert api.post("session")[0] == 200
    member = Trader.objects.get(telegram_chat_id=8041)
    chat = Group.objects.create(
        name="Study", kind="chat", bot_active=True, telegram_chat_id=-8041,
    )
    chats.set_membership(chat, member, True)
    market = Question.objects.create(title="Group prediction", group=chat)
    return api, member, chat, market


@pytest.mark.parametrize("selection", ["all", "explicit"])
def test_leaving_chat_hides_notices_and_preserves_unread_state(chat_member, selection):
    api, member, chat, market = chat_member
    private = Notification.objects.create(
        recipient=member, question=market, text="Group result", key="group",
    )
    personal = Notification.objects.create(recipient=member, text="Hello", key="personal")

    def inbox_ids():
        status, data = api.get("notifications")
        assert status == 200
        return {row["id"] for row in data["items"]}

    assert {private.pk, personal.pk} <= inbox_ids()
    chats.set_membership(chat, member, False)
    assert private.pk not in inbox_ids()
    body = {} if selection == "all" else {"ids": [private.pk, personal.pk]}
    assert api.post("notifications/read", body)[0] == 200
    private.refresh_from_db()
    personal.refresh_from_db()
    assert private.read_at is None
    assert personal.read_at is not None

    chats.set_membership(chat, member, True)
    assert private.pk in inbox_ids()


def test_lost_membership_prevents_purchase_after_valid_quote(chat_member):
    api, member, chat, market = chat_member
    order = {"side": "yes", "amount": 10}
    path = f"markets/{market.pk}"
    assert api.post(f"{path}/quote", order)[0] == 200
    member.refresh_from_db()
    balance = member.balance
    entries = member.ledger.count()
    chats.set_membership(chat, member, False)
    assert api.post(f"{path}/buy", {**order, "request_key": str(uuid4())})[0] == 404
    member.refresh_from_db()
    market.refresh_from_db()
    assert member.balance == balance
    assert member.ledger.count() == entries
    assert not member.trades.exists()
    assert market.q_yes == market.q_no == 0
