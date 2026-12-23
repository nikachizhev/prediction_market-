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


def _final_outcomes(root: Question, options: list[Question]) -> dict[int, str] | None:
    if root.parent_id or (root.options and len(root.options) != len(options)):
        return None
    for market in [root, *options]:
        if (market.status != Question.Status.RESOLVED or market.group_id != root.group_id
                or market.publication_state != Question.Publication.APPROVED
                or market.resolution_state in (Question.Resolution.PENDING, Question.Resolution.DISPUTED)):
            return None
    outcomes = {market.pk: market.outcome for market in options or [root]}
    return outcomes if all(side in Question.Outcome.values for side in outcomes.values()) else None


def compare_hold(root: Question, options: list[Question], trader: Trader, report: Statement,
                 positions: dict[int, Position]) -> HoldComparison | None:
    """Reconcile personal trades against both the statement and exact settlement positions."""
    if Kind.SELL not in report.amounts or Kind.REFUND in report.amounts:
        return None
    outcomes = _final_outcomes(root, options)
    if not outcomes:
        return None

    # Each trade and journal entry is written under the same trader lock. Match them
    # in insertion order: equal totals can hide a swap across the last purchase.
    personal = {"trader": trader, "question_id__in": [root.pk, *(sub.pk for sub in options)]}
    trades = (Trade.objects.filter(**personal)
              .order_by("pk").values_list("question_id", "side", "shares", "cost"))
    entries = (LedgerEntry.objects.filter(**personal, kind__in=(Kind.BUY, Kind.SELL))
               .order_by("pk").values_list("question_id", "kind", "amount").iterator())
    shares_now = defaultdict(Decimal)
    shares_at_buy = {}
    cash = Decimal(0)
    held_cash = Decimal(0)
    sales_count = 0
    for market_id, side, shares, cost in trades.iterator():
        buy = shares > 0 and cost > 0
        sell = shares < 0 and cost <= 0
        if market_id not in outcomes or side not in Trade.Side.values or not (buy or sell):
            return None
        if next(entries, None) != (market_id, Kind.BUY if buy else Kind.SELL, -cost):
            return None
        shares_now[market_id, side] += shares
        if shares_now[market_id, side] < 0:
            return None
        cash -= cost  # Buy cost includes the fee. Sale cost is minus net proceeds.
        if buy:
            # Keep earlier sales: their proceeds and freed limits may have funded this buy.
            shares_at_buy, held_cash = shares_now.copy(), cash
            sales_count = 0
        else:
            sales_count += 1
    if not sales_count or next(entries, None) is not None:
        return None
    if positions.keys() != {market_id for market_id, _ in shares_now}:
        return None

    # Settlement floors each option's winning balance once, not each trade or the family total.
    expected_payouts = {}
    if_held = held_cash
    for market_id, position in positions.items():
        if (position.yes_shares != shares_now[market_id, Trade.Side.YES]
                or position.no_shares != shares_now[market_id, Trade.Side.NO]):
            return None
        side = outcomes[market_id]
        payout = services._floor_cent(shares_now[market_id, side])
        if payout:
            expected_payouts[market_id] = (1, payout)
        if_held += services._floor_cent(shares_at_buy.get((market_id, side), Decimal(0)))
    recorded = {pk: value for (pk, kind), value in report.recorded.items() if kind == Kind.PAYOUT}
    if expected_payouts != recorded:
        return None
    return HoldComparison(report.trading_result, if_held, sales_count)
