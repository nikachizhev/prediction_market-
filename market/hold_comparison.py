"""Compare a settled market with keeping the shares held after the last purchase."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from . import services
from .models import LedgerEntry, Position, Question, Trade, Trader
from .settlement import Statement

Kind = LedgerEntry.Kind


@dataclass(frozen=True)
class HoldComparison:
    actual: Decimal
    if_held: Decimal
    sales_count: int


def compare_hold(root: Question, options: list[Question], trader: Trader, report: Statement,
                 positions: dict[int, Position]) -> HoldComparison | None:
    """Reconcile personal trades against both the statement and exact settlement positions."""
    if Kind.SELL not in report.amounts or Kind.REFUND in report.amounts:
        return None
    if root.parent_id or (root.options and len(root.options) != len(options)):
        return None
    for market in [root, *options]:
        if (market.status != Question.Status.RESOLVED or market.group_id != root.group_id
                or market.publication_state != Question.Publication.APPROVED
                or market.resolution_state in (Question.Resolution.PENDING, Question.Resolution.DISPUTED)):
            return None
    outcomes = {market.pk: market.outcome for market in options or [root]}
    if any(side not in Question.Outcome.values for side in outcomes.values()):
        return None

    # A trade locks its trader before insertion. IDs order their trades across all options,
    # including trades with identical timestamps. A sale may have zero net proceeds.
    trades = (Trade.objects.filter(trader=trader, question_id__in=outcomes)
              .order_by("pk").values_list("question_id", "side", "shares", "cost"))
    balances = defaultdict(Decimal)
    held = {}
    cash = Decimal(0)
    held_cash = Decimal(0)
    sales_count = 0
    expected = {}
    for market_id, side, shares, cost in trades.iterator():
        buy = shares > 0 and cost > 0
        sell = shares < 0 and cost <= 0
        if side not in Trade.Side.values or not (buy or sell):
            return None
        balances[market_id, side] += shares
        if balances[market_id, side] < 0:
            return None
        key = (market_id, Kind.BUY if buy else Kind.SELL)
        count, amount = expected.get(key, (0, Decimal(0)))
        expected[key] = count + 1, amount - cost
        cash -= cost  # Buy cost includes the fee. Sale cost is minus net proceeds.
        if buy:
            # Keep earlier sales: their proceeds and freed limits may have funded this buy.
            held, held_cash = balances.copy(), cash
            sales_count = 0
        else:
            sales_count += 1
    if not sales_count or positions.keys() != {market_id for market_id, _ in balances}:
        return None

    # Settlement floors each option's winning balance once, not each trade or the family total.
    if_held = held_cash
    for market_id, position in positions.items():
        if (position.yes_shares != balances[market_id, Trade.Side.YES]
                or position.no_shares != balances[market_id, Trade.Side.NO]):
            return None
        side = outcomes[market_id]
        payout = services._floor_cent(balances[market_id, side])
        if payout:
            expected[market_id, Kind.PAYOUT] = (1, payout)
        if_held += services._floor_cent(held.get((market_id, side), Decimal(0)))
    recorded = {key: value for key, value in report.recorded.items() if key[1] in (Kind.BUY, Kind.SELL, Kind.PAYOUT)}
    if expected != recorded:
        return None
    return HoldComparison(report.trading_result, if_held, sales_count)
