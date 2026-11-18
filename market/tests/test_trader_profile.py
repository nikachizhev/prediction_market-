"""Someone else's profile (spec E12): only what the rating already shows, plus frame and earned badges."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from market import honor, rating
from market.models import Badge, Trader, WeeklyTop
from market.tests.test_api import Api, bot_send, bot_token  # noqa: F401 - fixtures

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("bot_token")]


@pytest.fixture
def anya(client):
    api = Api(client, 1001, first_name="Аня")
    api.post("session")
    return api


def other():
    return Trader.objects.create(name="Борис Петров", pseudonym="Ёж 002", balance=Decimal(900), telegram_chat_id=1002)


def test_profile_shows_frame_and_only_earned_badges_without_dates(anya):
    boris = other()
    Badge.objects.create(trader=boris, kind="first")
    Badge.objects.create(trader=boris, kind="duel", silent=True)
    WeeklyTop.objects.create(week_start=honor.current_week(), place=2, trader=boris, profit=Decimal(50), resolved=1)
    code, data = anya.get(f"traders/{boris.pk}")
    assert code == 200
    assert data["id"] == boris.pk and data["display_name"] == boris.display_name and data["frame"] == "silver"
    assert [b["kind"] for b in data["badges"]] == ["first", "duel"]
    assert all(b["earned"] and b["awarded_at"] is None for b in data["badges"])
    assert set(data) == {"id", "display_name", "photo_url", "frame", "badges"}  # no balance, stats or positions


def test_unknown_or_non_participant_is_not_found(anya):
    nobody = Trader.objects.create(name="Старый", pseudonym="Старый", balance=Decimal(0))
    assert anya.get(f"traders/{nobody.pk}")[0] == 404
    assert anya.get("traders/999999")[0] == 404


def test_rating_rows_carry_the_id_for_the_link(anya):
    boris = other()
    code, board = anya.get("rating")
    ids = {row["display_name"]: row["id"] for row in board["items"]}
    assert code == 200 and ids[boris.display_name] == boris.pk
    assert "id" not in board["me"]  # the pinned row is mine: the profile tab, not a link
