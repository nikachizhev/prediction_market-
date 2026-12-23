from datetime import timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone

from market import services
from market.models import LedgerEntry, Payout, Position, Question, Trader

pytestmark = pytest.mark.django_db


@pytest.fixture
def player():
    trader = Trader.objects.create(name="Игрок", pseudonym="player", balance=0)
    services.grant_starter_pack(trader)
    trader.refresh_from_db()
    return trader


@pytest.fixture
def settled(player):
    market = services.create_question(title="Результат?", resolution_criteria="Правило")
    trade = services.buy(player, market, "yes", 50)
    services.sell(player, market, "yes", trade.shares / 2)
    services.resolve(market, "yes")
    return market


def run_audit(*, fails=False):
    stdout = StringIO()
    if fails:
        with pytest.raises(CommandError) as error:
            call_command("audit_economy", stdout=stdout)
        assert error.value.returncode == 1
        assert "Результат: FAIL" in stdout.getvalue()
    else:
        call_command("audit_economy", stdout=stdout)
        assert "Результат: PASS" in stdout.getvalue()
    return stdout.getvalue()


def test_audits_real_sales_payouts_and_multi_option_refunds(player, settled):
    author = Trader.objects.create(name="Автор", pseudonym="author", balance=1000)
    now = timezone.now()
    root = services.create_market(author, title="Какой вариант?", criteria="Правило",
                                  category="fun", closes_at=now + timedelta(days=1),
                                  resolves_at=now + timedelta(days=2), options=["Первый", "Второй"])
    first, second = root.submarkets.order_by("pk")
    services.buy(player, first, "yes", 20)
    services.buy(player, second, "no", 40)
    services.annul(root)

    before = list(LedgerEntry.objects.values_list("pk", "amount", "balance_after"))
    report = run_audit()
    assert "payouts=3" in report and "trades=4" in report
    assert "Расхождения: 0" in report
    assert list(LedgerEntry.objects.values_list("pk", "amount", "balance_after")) == before


def test_reports_negative_balance_and_journal_tail(player):
    Trader.objects.filter(pk=player.pk).update(balance=-1)
    report = run_audit(fails=True)
    assert f"negative_balance trader={player.pk}" in report
    assert f"ledger_tail trader={player.pk}" in report


def test_reports_broken_chain_even_if_tail_matches(player, settled):
    entry = LedgerEntry.objects.get(trader=player, kind=LedgerEntry.Kind.BUY)
    LedgerEntry.objects.filter(pk=entry.pk).update(amount=-1)
    report = run_audit(fails=True)
    assert f"ledger_chain ledger={entry.pk} trader={player.pk}" in report


@pytest.mark.parametrize("delete", [False, True])
def test_reports_wrong_or_deleted_position(player, settled, delete):
    position = Position.objects.get(trader=player, question=settled)
    if delete:
        position.delete()
        marker = f"missing_position trader={player.pk} question={settled.pk}"
    else:
        Position.objects.filter(pk=position.pk).update(yes_shares=0)
        marker = f"position_shares position={position.pk}"
    assert marker in run_audit(fails=True)


@pytest.mark.parametrize("damage", ["duplicate", "wrong_amount", "missing_credit", "missing_payout", "double_credit"])
def test_reports_payout_mismatches(player, settled, damage):
    payout = Payout.objects.get(trader=player, question=settled)
    credit = LedgerEntry.objects.get(trader=player, question=settled, kind=LedgerEntry.Kind.PAYOUT)
    match damage:
        case "duplicate":
            duplicate = Payout.objects.create(trader=player, question=settled, amount=payout.amount)
            marker = f"duplicate_payout payout={duplicate.pk}"
        case "wrong_amount":
            Payout.objects.filter(pk=payout.pk).update(amount=payout.amount + Decimal("0.01"))
            marker = f"payout_ledger_amount payout={payout.pk}"
        case "missing_credit":
            credit.delete()
            marker = f"payout_ledger_count payout={payout.pk}"
        case "missing_payout":
            payout.delete()
            marker = f"missing_payout ledger=[{credit.pk}]"
        case "double_credit":
            LedgerEntry.objects.create(trader=player, question=settled, kind=LedgerEntry.Kind.PAYOUT,
                                       amount=credit.amount, balance_after=credit.balance_after + credit.amount)
            marker = f"payout_ledger_count payout={payout.pk}"
    assert marker in run_audit(fails=True)


def test_accepts_legacy_opening_and_payout_without_journal(player, settled):
    legacy = Trader.objects.create(name="Старый", pseudonym="legacy", balance=720)
    LedgerEntry.objects.create(trader=legacy, kind=LedgerEntry.Kind.DAILY, amount=20, balance_after=720)
    Trader.objects.create(name="Без журнала", pseudonym="without-ledger", balance=500)
    journal_since = MigrationRecorder(connection)
    applied = journal_since.migration_qs.get(app="market", name="0015_miniapp_core").applied
    old_market = Question.objects.create(title="Старый рынок", resolution_criteria="Правило",
                                        status=Question.Status.RESOLVED, outcome="yes",
                                        resolved_at=applied - timedelta(days=1))
    Payout.objects.create(trader=legacy, question=old_market, amount=50)

    report = run_audit()
    assert "ledger_opening=2" in report
    assert "ledger_tail=1" in report
    assert "payout_ledger_legacy=1" in report


def test_deleted_market_keeps_ledger_but_not_payout(settled):
    settled.delete()
    assert "payout_ledger_deleted_market=1" in run_audit()


def test_zero_proceeds_sale_is_valid(player):
    market = services.create_question(title="Результат?", resolution_criteria="Правило")
    services.buy(player, market, "yes", 50)
    trade = services.sell(player, market, "yes", Decimal("0.000001"))
    assert trade.cost == 0
    run_audit()


def test_reports_trade_cost_disagreement_with_journal(player, settled):
    trade = settled.trades.get(shares__gt=0)
    settled.trades.filter(pk=trade.pk).update(cost=trade.cost + Decimal("0.01"))
    report = run_audit(fails=True)
    assert f"trade_ledger trade={trade.pk}" in report
    assert "missing_trade ledger=" in report


def test_accepts_trade_from_before_the_journal():
    player = Trader.objects.create(name="Старый", pseudonym="legacy", balance=1000)
    market = services.create_question(title="Старый рынок", resolution_criteria="Правило")
    trade = services.buy(player, market, "yes", 50)
    applied = MigrationRecorder(connection).migration_qs.get(app="market", name="0015_miniapp_core").applied
    market.trades.filter(pk=trade.pk).update(created_at=applied - timedelta(days=1))
    LedgerEntry.objects.filter(trader=player, kind=LedgerEntry.Kind.BUY).delete()
    assert "trade_ledger_legacy=1" in run_audit()


@pytest.mark.django_db(transaction=True)
def test_audit_runs_as_standalone_command():
    report = run_audit()
    assert "Проверено: 0" in report
