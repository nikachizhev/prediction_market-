"""Read-only reconciliation of balances and market operations."""
from collections import Counter, defaultdict
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from market.models import LedgerEntry, Position, Trade, Trader


class Audit:
    def __init__(self, write):
        self.write = write
        self.checked = Counter()
        self.skipped = Counter()
        self.errors = Counter()

    def mismatch(self, check, record, expected, actual):
        self.errors[check] += 1
        self.write(f"{check} {record}: ожидалось {expected}, найдено {actual}")

    def compare(self, check, record, expected, actual):
        if expected != actual:
            self.mismatch(check, record, expected, actual)

    def balances(self):
        previous = {}
        entries = LedgerEntry.objects.order_by("trader_id", "pk").values_list(
            "pk", "trader_id", "amount", "balance_after",
        )
        for pk, trader_id, amount, balance_after in entries.iterator():
            if trader_id in previous:
                self.checked["ledger_chain"] += 1
                self.compare("ledger_chain", f"ledger={pk} trader={trader_id}",
                             previous[trader_id] + amount, balance_after)
            else:
                # The opening balance may predate the journal (or come from demo seed data).
                self.skipped["ledger_opening"] += 1
            previous[trader_id] = balance_after

        for pk, balance in Trader.objects.order_by("pk").values_list("pk", "balance").iterator():
            self.checked["balances"] += 1
            if balance < 0:
                self.mismatch("negative_balance", f"trader={pk}", ">= 0", balance)
            if pk in previous:
                self.checked["ledger_tail"] += 1
                self.compare("ledger_tail", f"trader={pk}", previous[pk], balance)
            else:
                self.skipped["ledger_tail"] += 1

    def positions(self):
        holdings = defaultdict(lambda: {Trade.Side.YES: Decimal(0), Trade.Side.NO: Decimal(0)})
        trades = Trade.objects.order_by("pk").values_list(
            "pk", "trader_id", "question_id", "side", "shares", "cost", "fee",
        )
        for pk, trader_id, question_id, side, shares, cost, fee in trades.iterator():
            self.checked["trades"] += 1
            key = (trader_id, question_id)
            sides = holdings[key]
            if side not in sides:
                self.mismatch("trade_side", f"trade={pk}", "yes/no", side)
            if fee < 0 or not ((shares > 0 and cost > 0) or (shares < 0 and cost <= 0)):
                self.mismatch("trade_amounts", f"trade={pk}",
                              "ненулевые акции, согласованные знаки, fee >= 0", (shares, cost, fee))
            if side in sides:
                sides[side] += shares
                if sides[side] < 0:
                    self.mismatch("trade_oversell", f"trade={pk} side={side}", ">= 0", sides[side])

        rows = Position.objects.order_by("pk").values_list(
            "pk", "trader_id", "question_id", "yes_shares", "no_shares", "spent", "yes_spent", "no_spent",
        )
        for pk, trader_id, question_id, yes, no, spent, yes_spent, no_spent in rows.iterator():
            self.checked["positions"] += 1
            record = f"position={pk} trader={trader_id} question={question_id}"
            sides = holdings.pop((trader_id, question_id), None)
            expected = (sides[Trade.Side.YES], sides[Trade.Side.NO]) if sides else (0, 0)
            self.compare("position_shares", record, expected, (yes, no))
            self.compare("position_spent", record, yes_spent + no_spent, spent)
            if min(yes_spent, no_spent) < 0 or (not yes and yes_spent) or (not no and no_spent):
                self.mismatch("position_basis", record, "неотрицательные затраты на оставшиеся акции",
                             (yes_spent, no_spent))
        for trader_id, question_id in holdings:
            self.mismatch("missing_position", f"trader={trader_id} question={question_id}", 1, 0)

    def report(self):
        for label, counts in (("Проверено", self.checked), ("Пропущено", self.skipped),
                              ("Расхождения", self.errors)):
            values = ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))
            self.write(f"{label}: {values or '0'}")
        self.write(f"Результат: {'FAIL' if self.errors else 'PASS'}")


class Command(BaseCommand):
    help = "Проверить согласованность экономики без изменения данных."

    def handle(self, *args, **options):
        audit = Audit(self.stdout.write)
        owns_transaction = not connection.in_atomic_block
        with transaction.atomic():
            if owns_transaction and connection.vendor == "postgresql":
                # All tables must reflect the same committed moment while trading continues.
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            audit.balances()
            audit.positions()
        audit.report()
        if audit.errors:
            raise CommandError("Обнаружены расхождения в экономике.", returncode=1)
