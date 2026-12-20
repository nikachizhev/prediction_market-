from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.urls import reverse
from django.utils import timezone

from market import bot_chats, chats, telegram
from market.models import Group, GroupMembership, Question, Trader
from market.tests.test_miniapp_auth import TOKEN, init_data


pytestmark = pytest.mark.django_db


@pytest.fixture
def proofs(settings, tmp_path):
    settings.TELEGRAM_BOT_TOKEN = TOKEN
    settings.MEDIA_ROOT = tmp_path
    group = Group.objects.create(name="Private", kind="chat", bot_active=True, telegram_chat_id=-100)
    member = Trader.objects.create(name="Member", telegram_chat_id=101)
    outsider = Trader.objects.create(name="Outsider", telegram_chat_id=102)
    chats.set_membership(group, member, True)
    chats.set_membership(group, outsider, False)
    market = Question.objects.create(title="Market", group=group, resolution_state=Question.Resolution.DISPUTED)
    market.evidence.save("proof.jpg", ContentFile(b"fixture photo"))
    return market, group, member, outsider


def read(client, market, trader=None):
    url = reverse("api:market_evidence", args=[market.pk])
    headers = {"HTTP_AUTHORIZATION": f"tma {init_data(trader.telegram_chat_id)}"} if trader else {}
    return client.get(url, **headers)


def test_same_url_checks_access_on_each_request(client, proofs):
    market, group, member, outsider = proofs
    assert read(client, market).status_code == 401
    with patch.object(telegram, "api", return_value={"status": "left"}) as api:
        response = read(client, market, member)
        assert response.status_code == 200
        assert response["Content-Type"] == "image/jpeg"
        assert response["Cache-Control"] == "private, no-store"
        assert b"".join(response.streaming_content) == b"fixture photo"
        assert read(client, market, outsider).status_code == 404
        assert bot_chats.handle_update({"chat_member": {
            "chat": {"id": group.telegram_chat_id, "type": "supergroup"},
            "new_chat_member": {"status": "left", "user": {"id": member.telegram_chat_id}},
        }})
        assert read(client, market, member).status_code == 404
        api.assert_called_once_with("getChatMember", http_timeout=10, chat_id=group.telegram_chat_id, user_id=outsider.telegram_chat_id)


def test_expired_membership_rechecked(client, proofs, settings):
    market, group, member, _ = proofs
    GroupMembership.objects.filter(group=group, trader=member).update(
        checked_at=timezone.now() - timedelta(minutes=settings.CHAT_MEMBER_CHECK_MINUTES + 1))
    with patch.object(telegram, "api", return_value={"status": "left"}) as api:
        assert read(client, market, member).status_code == 404
    api.assert_called_once()
    assert GroupMembership.objects.get(group=group, trader=member).status == "left"


def test_public_market_and_submarket_use_protected_root_file(client, proofs):
    market, _, member, outsider = proofs
    child = Question.objects.create(title="Option", parent=market)
    with patch.object(telegram, "api", return_value={"status": "left"}):
        assert read(client, child, outsider).status_code == 404
    assert b"".join(read(client, child, member).streaming_content) == b"fixture photo"
    market.group = None
    market.save(update_fields=["group"])
    assert b"".join(read(client, market, outsider).streaming_content) == b"fixture photo"


def test_old_media_urls_closed_but_share_images_still_public(client, proofs, settings):
    market, _, member, _ = proofs
    assert client.get(market.evidence.url).status_code == 404
    assert client.get(market.evidence.url, HTTP_AUTHORIZATION=f"tma {init_data(member.telegram_chat_id)}").status_code == 404
    path = settings.MEDIA_ROOT / "share" / "market-1-2026121809.jpg"
    path.parent.mkdir()
    path.write_bytes(b"thumbnail")
    assert b"".join(client.get("/media/share/" + path.name).streaming_content) == b"thumbnail"
    market.evidence.storage.delete(market.evidence.name)
    assert read(client, market, member).status_code == 404


def test_admin_evidence_requires_model_permission(client, proofs):
    market, *_ = proofs
    url = reverse("admin:market_question_evidence", args=[market.pk])
    client.force_login(get_user_model().objects.create_user(username="staff", is_staff=True))
    assert client.get(url).status_code == 403
    client.force_login(get_user_model().objects.create_superuser(username="moderator"))
    assert b"".join(client.get(url).streaming_content) == b"fixture photo"

def test_no_proof_for_unpublished_market_and_no_debug_bypass(client, proofs, settings):
    market, group, _, outsider = proofs
    Trader.objects.create(name="Debug", telegram_chat_id=1001)
    debug_trader = Trader.objects.get(telegram_chat_id=1001)
    chats.set_membership(group, debug_trader, True)
    settings.DEBUG = True
    assert read(client, market).status_code == 401
    market.group = None
    market.publication_state = "pending"
    market.save(update_fields=["group", "publication_state"])
    assert read(client, market, outsider).status_code == 404
