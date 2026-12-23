"""The personal balance statement shared by the settlement receipt and result card."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Count, Q, Sum

from .models import LedgerEntry, Payout, Trade, Trader
from .services import CENT

Kind = LedgerEntry.Kind
TRADING_KINDS = (Kind.BUY, Kind.SELL, Kind.PAYOUT, Kind.REFUND)


@dataclass(frozen=True)
class Statement:
    amounts: dict[str, Decimal]
    # Original journal counts and signed amounts by option, before any legacy adjustment.
    recorded: dict[tuple[int, str], tuple[int, Decimal]]

    @property
    def trading_result(self) -> Decimal:
        return sum((self.amounts.get(kind, Decimal(0)) for kind in TRADING_KINDS), Decimal(0))


def statement(trader: Trader, ids: list[int], kinds=TRADING_KINDS) -> Statement:
    personal = {"trader": trader, "question_id__in": ids}
    rows = (LedgerEntry.objects.filter(**personal, kind__in=kinds).order_by()
            .values("question_id", "kind").annotate(count=Count("pk"), total=Sum("amount")))
    amounts = defaultdict(Decimal)
    recorded = {}
    for row in rows:
        # All entries are already in cents. SQLite SUM can introduce floating-point noise.
        total = row["total"].quantize(CENT)
        amounts[row["kind"]] += total
        recorded[row["question_id"], row["kind"]] = row["count"], total

    # A purchase can predate the balance journal (migration 0015). In a mixed history
    # use the complete trade amounts, never the later proceeds alone as profit.
    trades = Trade.objects.filter(**personal).aggregate(
        count=Count("pk"), buys=Sum("cost", filter=Q(shares__gt=0)), sales=Sum("cost", filter=Q(shares__lt=0)),
    )
    recorded_count = sum(count for (_, kind), (count, _) in recorded.items() if kind in (Kind.BUY, Kind.SELL))
    if trades["count"] > recorded_count:
        for kind, cost in ((Kind.BUY, trades["buys"]), (Kind.SELL, trades["sales"])):
            if cost is not None:
                amounts[kind] = -cost.quantize(CENT)
        # A market may also have settled before ledger entries were introduced.
        for row in Payout.objects.filter(**personal).values("kind").annotate(total=Sum("amount")):
            amounts[row["kind"]] = row["total"].quantize(CENT)
    return Statement(dict(amounts), recorded)
