from uuid import uuid4

import pytest

from market import services
from market.models import Payout, Trader
from scripts.loadtest import AMOUNT, batches, seed, verify


def test_request_batches_cover_exactly_the_requested_volume():
    counts = batches(1003, 100)
    assert len(counts) == 100
    assert sum(counts) == 1003
    assert set(counts) == {10, 11}


@pytest.mark.django_db
def test_verifies_trade_keys_payout_and_final_balance():
    accounts, markets = seed(2)
    user = accounts[0]
    hot, repeated, racing = markets
    key = uuid4()
    services.buy(user, racing, "yes", AMOUNT, request_key=key)
    services.buy(user, racing, "yes", AMOUNT, request_key=key)
    services.resolve(racing, "yes")
    expected = {hot.pk: {}, repeated.pk: {}, racing.pk: {key: user.pk}}
    verify(accounts, racing, expected)

    with pytest.raises(RuntimeError, match="подтверждёнными ключами"):
        verify(accounts, racing, {**expected, racing.pk: {uuid4(): user.pk}})

    user.refresh_from_db()
    Trader.objects.filter(pk=user.pk).update(balance=user.balance + 1)
    with pytest.raises(RuntimeError, match="ожидаемый баланс"):
        verify(accounts, racing, expected)

    Payout.objects.filter(question=racing).delete()
    with pytest.raises(RuntimeError, match="Выплаты расходятся"):
        verify(accounts, racing, expected)
