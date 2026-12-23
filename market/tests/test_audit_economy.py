from datetime import timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from market import services
from market.models import LedgerEntry, Position, Trader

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
    assert "trades=4" in report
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


def test_zero_proceeds_sale_is_valid(player):
    market = services.create_question(title="Результат?", resolution_criteria="Правило")
    services.buy(player, market, "yes", 50)
    trade = services.sell(player, market, "yes", Decimal("0.000001"))
    assert trade.cost == 0
    run_audit()


@pytest.mark.django_db(transaction=True)
def test_audit_runs_as_standalone_command():
    report = run_audit()
    assert "Проверено: 0" in report
