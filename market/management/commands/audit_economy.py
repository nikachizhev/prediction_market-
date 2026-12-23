"""Read-only reconciliation of balances and market operations."""
from collections import Counter, defaultdict
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.migrations.recorder import MigrationRecorder

from market.models import LedgerEntry, Payout, Position, Question, Trade, Trader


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

    def trade_ledger(self, journal_since):
        amounts = defaultdict(list)
        entries = LedgerEntry.objects.filter(kind__in=(LedgerEntry.Kind.BUY, LedgerEntry.Kind.SELL))
        rows = entries.order_by("-pk").values_list("pk", "trader_id", "question_id", "kind", "amount")
        for pk, trader_id, question_id, kind, amount in rows.iterator():
            if question_id is None:
                self.skipped["trade_ledger_deleted_market"] += 1
                continue
            amounts[trader_id, question_id, kind, amount].append(pk)

        # Match current trades first. Old trades may legitimately have no journal entry.
        trades = Trade.objects.order_by("-created_at", "-pk").values_list(
            "pk", "trader_id", "question_id", "shares", "cost", "created_at",
        )
        for pk, trader_id, question_id, shares, cost, created_at in trades.iterator():
            kind = LedgerEntry.Kind.BUY if shares > 0 else LedgerEntry.Kind.SELL
            key = (trader_id, question_id, kind, -cost)
            matches = amounts.get(key)
            if matches:
                self.checked["trade_ledger"] += 1
                matches.pop()
                if not matches:
                    del amounts[key]
            elif journal_since and created_at < journal_since:
                self.skipped["trade_ledger_legacy"] += 1
            else:
                self.checked["trade_ledger"] += 1
                self.mismatch("trade_ledger", f"trade={pk} trader={trader_id} question={question_id}",
                              f"{kind} с суммой {-cost}", "записи нет")

        for (trader_id, question_id, kind, amount), ids in amounts.items():
            self.checked["trade_ledger"] += len(ids)
            self.mismatch("missing_trade", f"ledger={ids} trader={trader_id} question={question_id}",
                          f"сделка для {kind} с суммой {amount}", "сделки нет")

    def payouts(self, journal_since):
        credits = defaultdict(list)
        entries = LedgerEntry.objects.filter(kind__in=(LedgerEntry.Kind.PAYOUT, LedgerEntry.Kind.REFUND))
        rows = entries.order_by("pk").values_list("pk", "trader_id", "question_id", "kind", "amount")
        for pk, trader_id, question_id, kind, amount in rows.iterator():
            if question_id is None:
                # The ledger survives deletion of a market, whereas its Payout rows cascade.
                self.skipped["payout_ledger_deleted_market"] += 1
                continue
            credits[trader_id, question_id, kind].append((pk, amount))

        seen = {}
        rows = Payout.objects.order_by("pk").values_list(
            "pk", "trader_id", "question_id", "kind", "amount", "question__status", "question__resolved_at",
        )
        expected_status = {Payout.Kind.PAYOUT: Question.Status.RESOLVED, Payout.Kind.REFUND: Question.Status.ANNULLED}
        for pk, trader_id, question_id, kind, amount, status, resolved_at in rows.iterator():
            self.checked["payouts"] += 1
            pair = (trader_id, question_id)
            record = f"payout={pk} trader={trader_id} question={question_id}"
            if pair in seen:
                self.mismatch("duplicate_payout", record, "одна выплата на рынок или вариант", f"payout={seen[pair]}, {pk}")
            seen[pair] = pk
            if amount <= 0:
                self.mismatch("payout_amount", record, "> 0", amount)
            self.compare("payout_status", record, expected_status.get(kind), status)

            matching = credits.pop((*pair, kind), [])
            if not matching and (resolved_at is None or journal_since and resolved_at < journal_since):
                self.skipped["payout_ledger_legacy"] += 1
                continue
            self.checked["payout_ledger"] += 1
            ledger_ids = [entry_id for entry_id, _ in matching]
            self.compare("payout_ledger_count", record, 1, len(matching))
            if matching:
                self.compare("payout_ledger_amount", f"{record} ledger={ledger_ids}",
                             amount, sum(value for _, value in matching))

        for (trader_id, question_id, kind), matching in credits.items():
            ledger_ids = [entry_id for entry_id, _ in matching]
            self.checked["payout_ledger"] += 1
            self.mismatch("missing_payout", f"ledger={ledger_ids} trader={trader_id} question={question_id} kind={kind}",
                          1, 0)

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
            journal_since = MigrationRecorder(connection).migration_qs.filter(
                app="market", name="0015_miniapp_core",
            ).values_list("applied", flat=True).first()
            audit.balances()
            audit.positions()
            audit.trade_ledger(journal_since)
            audit.payouts(journal_since)
        audit.report()
        if audit.errors:
            raise CommandError("Обнаружены расхождения в экономике.", returncode=1)
