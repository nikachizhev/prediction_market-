from datetime import timedelta
from decimal import ROUND_DOWN, Decimal

import pytest
from django.utils import timezone

from market import services
from market.api.serializers import detail
from market.models import Question, Trade, Trader

pytestmark = pytest.mark.django_db


def make_trader(name):
    return Trader.objects.create(name=name, pseudonym=name)


def make_family(creator, title):
    now = timezone.now()
    root = services.create_market(
        creator, title=title, criteria="Published results", category="study",
        closes_at=now + timedelta(hours=4), resolves_at=now + timedelta(hours=5),
        options=["First", "Second"],
    )
    return root, list(root.submarkets.order_by("pk"))


def buy_last_position(trader, first, second):
    services.buy(trader, first, "yes", 23)
    services.sell(trader, first, "yes", "5.005")
    services.buy(trader, second, "yes", 12)
    return services.buy(trader, second, "no", 23)


def propose_family(creator, root, options):
    return services.propose_resolution(
        creator, services.close_betting(root), "yes",
        submarket_outcomes={options[0].pk: "yes", options[1].pk: "no"},
    )


def test_family_comparison_matches_actual_settlement_without_sales_after_last_buy():
    creator = make_trader("Creator")
    seller = make_trader("Seller")
    holder = make_trader("Holder")
    other = make_trader("Other")
    actual_market, actual_options = make_family(creator, "Sold")
    held_market, held_options = make_family(creator, "Held")
    actual_start, held_start = seller.balance, holder.balance
    first, second = actual_options

    final_buy = buy_last_position(seller, first, second)
    buy_last_position(holder, *held_options)
    sales = [
        services.sell(seller, first, "yes", "2.009"),
        services.sell(seller, first, "yes", "5.009"),
        services.sell(seller, second, "no", "3.001"),
        services.sell(seller, second, "yes", "4.001"),
    ]
    # Same timestamp as the last purchase. The higher IDs still put these sales after it.
    Trade.objects.filter(pk__in=[sale.pk for sale in sales]).update(created_at=final_buy.created_at)
    other_buy = services.buy(other, first, "yes", 17)
    services.sell(other, first, "yes", other_buy.shares)

    pending = propose_family(creator, actual_market, actual_options)
    stake = services.open_dispute(seller, pending).stake
    actual_market = services.moderator_decide(pending, "yes")
    pending = propose_family(creator, held_market, held_options)
    Question.objects.filter(pk=pending.pk).update(dispute_until=timezone.now() - timedelta(seconds=1))
    held_market = services.finalize_resolution(pending)

    # Rounding per option costs one cent compared to pooling the winning shares.
    held_first, held_second = held_options
    held_shares = (held_first.positions.get(trader=holder).yes_shares
                   + held_second.positions.get(trader=holder).no_shares)
    paid = sum(payout.amount for option in held_options for payout in option.payouts.filter(trader=holder))
    assert held_shares.quantize(Decimal("0.01"), rounding=ROUND_DOWN) == paid + Decimal("0.01")

    seller.refresh_from_db()
    holder.refresh_from_db()
    actual = seller.balance - actual_start + stake
    if_held = holder.balance - held_start
    receipt = detail(actual_market, seller)["settlement_receipt"]
    assert receipt["total"] == f"{actual - stake:.2f}"
    assert receipt.get("hold_comparison") == {
        "actual": f"{actual:.2f}",
        "if_held": f"{if_held:.2f}",
        "difference": f"{if_held - actual:.2f}",
        "sales_count": len(sales),
    }
    assert detail(held_market, holder)["settlement_receipt"].get("hold_comparison") is None


def test_swapped_sale_amounts_across_last_purchase_hide_only_comparison():
    trader = make_trader("Seller")
    market = Question.objects.create(title="Two sales")
    services.buy(trader, market, "yes", 25)
    early = services.sell(trader, market, "yes", 5)
    services.buy(trader, market, "yes", 20)
    late = services.sell(trader, market, "yes", 10)
    market = services.resolve(market, "no")
    receipt = detail(market, trader)["settlement_receipt"]
    assert early.cost != late.cost
    assert receipt.pop("hold_comparison")["difference"] == f"{late.cost:.2f}"

    # Counts, totals and positions still match, but the two sales can no longer be trusted.
    Trade.objects.filter(pk=early.pk).update(cost=late.cost)
    Trade.objects.filter(pk=late.pk).update(cost=early.cost)
    assert detail(market, trader)["settlement_receipt"] == receipt


def test_zero_proceeds_sale_counts_even_when_comparison_is_a_tie():
    trader = make_trader("Seller")
    market = Question.objects.create(title="Losing position")
    purchase = services.buy(trader, market, "no", 25)
    sale = services.sell(trader, market, "no", "0.000001")
    assert sale.cost == 0
    market = services.resolve(market, "yes")

    receipt = detail(market, trader)["settlement_receipt"]
    assert receipt.get("hold_comparison") == {
        "actual": f"{-purchase.cost:.2f}",
        "if_held": f"{-purchase.cost:.2f}",
        "difference": "0.00",
        "sales_count": 1,
    }


def test_full_exit_can_beat_holding_a_losing_position():
    trader = make_trader("Seller")
    market = Question.objects.create(title="Losing position")
    purchase = services.buy(trader, market, "no", 40)
    sale = services.sell(trader, market, "no", purchase.shares)
    assert sale.cost < 0

    other_market = Question.objects.create(title="Unrelated position")
    services.buy(trader, other_market, "yes", 15)
    market = services.resolve(market, "yes")

    receipt = detail(market, trader)["settlement_receipt"]
    assert receipt.get("hold_comparison") == {
        "actual": f"{-purchase.cost - sale.cost:.2f}",
        "if_held": f"{-purchase.cost:.2f}",
        "difference": f"{sale.cost:.2f}",
        "sales_count": 1,
    }
