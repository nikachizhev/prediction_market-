from datetime import timedelta
from fractions import Fraction

import pytest
from django.utils import timezone

from market import services
from market.intuition import ratings
from market.models import Group, Question, Trade, Trader
from market.rating import intuition_leaderboard

pytestmark = pytest.mark.django_db


def test_replays_first_qualifying_purchase_and_uses_selected_side():
    player = Trader.objects.create(name="Player")
    question = Question.objects.create(title="Event")
    services.buy(player, question, "yes", 1)
    first = services.buy(player, question, "no", 10)
    services.buy(player, question, "yes", 20)
    services.resolve(question, "no")
    expected = 1000 + 1000 * Fraction(str(first.prob_before)) / 21
    assert ratings() == {player.pk: (expected, 1)}
    assert ratings(since=timezone.now() + timedelta(days=1)) == {}
    board = intuition_leaderboard(player)
    assert board["items"] == []
    assert board["me"]["rank"] is None
    assert board["me"]["value"] == str(round(expected))


def test_excludes_private_cancelled_own_multi_and_hidden_markets():
    player = Trader.objects.create(name="Player")
    group = Group.objects.create(name="Private")
    for mode in ("private", "cancelled", "own", "multi", "hidden"):
        market = Question.objects.create(title=mode)
        services.buy(player, market, "yes", 20)
        services.resolve(market, "yes")
        if mode == "multi":
            Question.objects.create(title="Option", parent=market)
        else:
            fields = {
                "private": {"group": group},
                "cancelled": {"status": Question.Status.ANNULLED},
                "own": {"creator": player},
                "hidden": {"hidden_at": timezone.now()},
            }
            Question.objects.filter(pk=market.pk).update(**fields[mode])
    assert ratings() == {}


def test_rank_with_five_settled_markets_and_legacy_purchase():
    player = Trader.objects.create(name="Player")
    for i in range(5):
        market = Question.objects.create(title=f"Event {i}")
        trade = services.buy(player, market, "yes", 20)
        Trade.objects.filter(pk=trade.pk).update(requested_amount=None)
        services.resolve(market, "yes")
    board = intuition_leaderboard(player)
    assert board["items"][0]["rank"] == 1
    assert board["me"]["value"] == "1100"
    assert board["me"]["predictions"] == 5
