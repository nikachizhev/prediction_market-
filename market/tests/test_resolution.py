"""Spec E4: creator states the outcome (a photo is optional), 24h dispute window, moderator, 72h timeout."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.files.base import ContentFile
from django.db.models import Sum
from django.test import override_settings
from django.utils import timezone

from market import resolution, services
from market.models import Dispute, LedgerEntry, Notification, Question, Trader
from market.services import MarketError

D = Decimal


def make(name, balance=1000, chat=None):
    return Trader.objects.create(name=name, pseudonym=name, balance=D(balance), telegram_chat_id=chat)


@pytest.fixture(autouse=True)
def media(tmp_path):
    with override_settings(MEDIA_ROOT=tmp_path):
        yield


@pytest.fixture
def people(db):
    return make("Автор", chat=1), make("Аня", chat=2), make("Борис", chat=3)


@pytest.fixture
def market(people):
    creator, anya, boris = people
    now = timezone.now()
    q = services.create_market(creator, title="Снег до декабря?", criteria="Росгидромет", category="fun",
                               closes_at=now + timedelta(hours=2), resolves_at=now + timedelta(hours=3))
    services.buy(anya, q, "yes", 100)
    services.buy(boris, q, "no", 50)
    # Betting is over.
    Question.objects.filter(pk=q.pk).update(deadline=now - timedelta(minutes=1), resolves_at=now - timedelta(minutes=1))
    q.refresh_from_db()
    return q


def photo():
    return ContentFile(b"\xff\xd8fake-jpeg", name="proof.jpg")


def propose(q, creator, outcome="yes", **kw):
    return services.propose_resolution(creator, q, outcome, evidence=photo(), note="Скрин", **kw)


def test_only_creator_after_close_and_photo_is_optional(people, market):
    creator, anya, _ = people
    with pytest.raises(MarketError, match="создатель"):
        propose(market, anya)
    q = services.propose_resolution(creator, market, "yes")
    assert q.resolution_state == "pending" and q.status == Question.Status.CLOSED
    assert q.proposed_by_id == creator.pk and q.proposal_bond == 0 and not q.evidence
    assert q.dispute_until - q.proposed_at == timedelta(hours=24)
    with pytest.raises(MarketError, match="уже указан"):
        propose(q, creator, "no")


def test_creator_may_still_attach_a_photo(people, market):
    q = propose(market, people[0])
    assert q.evidence.name.startswith("evidence/") and q.evidence_note == "Скрин"


def test_cannot_propose_while_betting(people):
    creator = people[0]
    now = timezone.now()
    q = services.create_market(creator, title="t?", criteria="c", category="tech",
                               closes_at=now + timedelta(hours=2), resolves_at=now + timedelta(hours=3))
    with pytest.raises(MarketError, match="Приём"):
        propose(q, creator)


def test_cancel_needs_no_photo(people, market):
    q = services.propose_resolution(people[0], market, "cancel")
    assert q.proposed_outcome == "cancel"


def test_no_dispute_finalizes_after_window(people, market):
    creator, anya, boris = people
    q = propose(market, creator)
    with pytest.raises(MarketError, match="открыто"):
        services.finalize_resolution(q)
    Question.objects.filter(pk=q.pk).update(dispute_until=timezone.now() - timedelta(seconds=1))
    q = services.finalize_resolution(q)
    assert q.status == Question.Status.RESOLVED and q.outcome == "yes" and q.resolution_state == "final"
    creator.refresh_from_db()
    assert creator.ledger.filter(kind=LedgerEntry.Kind.CREATOR_FEE).exists()


def test_dispute_rules(people, market):
    creator, anya, boris = people
    outsider = make("Чужой")
    q = propose(market, creator)
    with pytest.raises(MarketError, match="участник"):
        services.open_dispute(outsider, q)
    with pytest.raises(MarketError, match="участник"):
        services.open_dispute(creator, q)
    services.open_dispute(boris, q, "Снег был")
    boris.refresh_from_db()
    assert boris.ledger.filter(kind=LedgerEntry.Kind.DISPUTE).get().amount == D(-20)
    with pytest.raises(MarketError, match="уже"):
        services.open_dispute(boris, q)
    q.refresh_from_db()
    assert q.resolution_state == "disputed"
    # A dispute stops automatic finalization.
    Question.objects.filter(pk=q.pk).update(dispute_until=timezone.now() - timedelta(seconds=1))
    with pytest.raises(MarketError):
        services.finalize_resolution(q)
    with pytest.raises(MarketError, match="закрыто"):
        services.open_dispute(anya, q)


def test_upheld_dispute_refunds_stake_and_punishes_creator(people, market):
    creator, anya, boris = people
    q = propose(market, creator, "yes")
    services.open_dispute(boris, q)
    q = services.moderator_decide(q, "no")
    assert q.outcome == "no" and q.creator_at_fault
    boris.refresh_from_db(); creator.refresh_from_db()
    assert boris.ledger.filter(kind=LedgerEntry.Kind.DISPUTE_REFUND).get().amount == D(20)
    assert not creator.ledger.filter(kind=LedgerEntry.Kind.SUBSIDY_RETURN).exists()
    assert Dispute.objects.get().upheld is True
    from market.api.serializers import author
    assert author(creator)["disputes_lost"] == 1


def test_rejected_dispute_burns_stake(people, market):
    creator, anya, boris = people
    q = propose(market, creator, "yes")
    services.open_dispute(boris, q)
    before = Trader.objects.aggregate(t=Sum("balance"))["t"]
    q = services.moderator_decide(q, "yes")
    assert not q.creator_at_fault and Dispute.objects.get().upheld is False
    boris.refresh_from_db()
    assert not boris.ledger.filter(kind=LedgerEntry.Kind.DISPUTE_REFUND).exists()
    assert Trader.objects.aggregate(t=Sum("balance"))["t"] > before  # payouts happened


def test_moderator_needs_open_dispute(people, market):
    q = propose(market, people[0])
    with pytest.raises(MarketError, match="спора"):
        services.moderator_decide(q, "no")


def test_public_state(people, market):
    creator, anya, boris = people
    assert resolution.public_state(market, anya) is None
    q = propose(market, creator)
    state = resolution.public_state(q, anya)
    assert state["proposed_outcome"] == "yes" and state["evidence_url"] == f"/api/markets/{q.pk}/evidence"
    assert state["can_dispute"] and not resolution.public_state(q, creator)["can_dispute"]


@pytest.fixture
def bot():
    with patch("market.bot_resolution.telegram.send") as send:
        yield send


def test_worker_asks_reminds_and_cancels_after_72h(people, market, bot):
    creator = people[0]
    now = timezone.now()
    resolution.tick(now)
    assert bot.call_count == 1 and "Чем закончилось?" in bot.call_args.args[1]
    resolution.tick(now)
    assert bot.call_count == 1  # asked once
    resolution.tick(now + timedelta(hours=24, minutes=1))
    resolution.tick(now + timedelta(hours=48, minutes=1))
    market.refresh_from_db()
    assert market.reminders_sent == 2 and bot.call_count == 3
    resolution.tick(now + timedelta(hours=72, minutes=1))
    market.refresh_from_db()
    assert market.status == Question.Status.ANNULLED and market.resolution_state == "final"
    creator.refresh_from_db()
    assert creator.balance == D(1000)  # subsidy back: everyone is refunded


def daytime_after(hours):
    """A Moscow noon at least `hours` from now, so the bot outbox is outside quiet hours."""
    from datetime import datetime, time
    from zoneinfo import ZoneInfo
    msk = ZoneInfo("Europe/Moscow")
    day = timezone.localtime(timezone.now() + timedelta(hours=hours), msk).date() + timedelta(days=1)
    return datetime.combine(day, time(12), tzinfo=msk)


@override_settings(BADGES_NOTIFY_FROM="2100-01-01T00:00:00+00:00")  # «Первая кровь» for the winner stays silent
def test_worker_finalizes_and_sends_results_once(people, market, bot):
    creator, anya, boris = people
    propose(market, creator, "yes")
    later = daytime_after(25)
    with patch("django.utils.timezone.now", return_value=later):
        done = resolution.tick(later)
    assert done["finalized"] == 1 and done["results"] == 1 and done["sent"] == 2
    texts = {c.args[0]: (c.args[1], c.kwargs) for c in bot.call_args_list}
    assert texts[2][0].startswith("Ты угадал! +") and texts[2][1].get("message_effect_id")
    for chat_id in (2, 3):
        button = texts[chat_id][1]["reply_markup"]["inline_keyboard"][0][0]
        assert button["text"] == "Посмотреть расчёт"
        assert button["web_app"]["url"].endswith(f"/app/market/{market.pk}?receipt=1")
    assert "мимо" in texts[3][0] and "message_effect_id" not in texts[3][1]
    calls = bot.call_count
    with patch("django.utils.timezone.now", return_value=later):
        resolution.tick(later)
    assert bot.call_count == calls


@pytest.mark.parametrize("outcome", ["yes", "no"])
def test_result_does_not_call_a_profitable_sale_a_loss_with_a_tiny_remainder(people, outcome):
    from market import bot_resolution
    from market.models import BotMessage

    creator, anya, boris = people
    now = timezone.now()
    q = services.create_market(creator, title="Будет снег?", criteria="Росгидромет", category="fun",
                               closes_at=now + timedelta(hours=2), resolves_at=now + timedelta(hours=3))
    purchase = services.buy(anya, q, "yes", 50)
    services.buy(boris, q, "yes", 100)
    sale = services.sell(anya, q, "yes", purchase.shares - D("0.000001"))
    assert -sale.cost > purchase.cost
    q = services.resolve(q, outcome)
    bot_resolution.send_results(q)
    msg = BotMessage.objects.get(trader=anya, question=q, kind="results")
    assert "заработал на продаже" in msg.text
    assert "мимо" not in msg.text and "угадал" not in msg.text and "продал все" not in msg.text
    assert "message_effect_id" not in msg.payload


@pytest.mark.parametrize("options, result", [
    (None, "НЕТ"),
    (["Первый", "Второй"], "Первый: НЕТ, Второй: ДА"),
])
@pytest.mark.parametrize("holds_shares", [False, True])
@override_settings(BADGES_NOTIFY_FROM="2100-01-01T00:00:00+00:00")
def test_worker_result_distinguishes_full_exit_from_loss(people, bot, options, result, holds_shares):
    creator, anya, _ = people
    now = timezone.now()
    root = services.create_market(creator, title="Будет снег?", criteria="Росгидромет", category="fun",
                                  closes_at=now + timedelta(hours=2), resolves_at=now + timedelta(hours=3),
                                  options=options)
    subs = list(root.submarkets.order_by("id"))
    first, second = subs or (root, root)
    trade = services.buy(anya, first, "yes", 60)
    services.sell(anya, first, "yes", trade.shares)
    if holds_shares:
        services.buy(anya, second, "no" if subs else "yes", 30)

    Question.objects.filter(pk__in=[root.pk, *(s.pk for s in subs)]).update(deadline=now - timedelta(minutes=1))
    outcomes = {first.pk: "no", second.pk: "yes"} if subs else None
    services.propose_resolution(creator, root, "no", submarket_outcomes=outcomes)

    later = daytime_after(25)
    with patch("django.utils.timezone.now", return_value=later):
        done = resolution.tick(later)
    assert done["finalized"] == 1 and done["results"] == 1 and done["sent"] == 1

    expected = "В этот раз мимо" if holds_shares else "Ты продал все акции до итога"
    bot_text = bot.call_args.args[1]
    notice = Notification.objects.get(recipient=anya, question=root, kind="results")
    assert expected in notice.title and expected in bot_text
    assert result in notice.text and result in bot_text
    assert "угадал" not in bot_text
    if not holds_shares:
        assert "мимо" not in bot_text
    payload = bot.call_args.kwargs
    assert "message_effect_id" not in payload
    button = payload["reply_markup"]["inline_keyboard"][0][0]
    assert button["text"] == "Посмотреть расчёт"
    assert button["web_app"]["url"].endswith(f"/app/market/{root.pk}?receipt=1")


@override_settings(BADGES_NOTIFY_FROM="2100-01-01T00:00:00+00:00")  # only the results in the outbox
def test_telegram_failure_does_not_block_money(people, market, bot):
    from market.models import BotMessage
    bot.side_effect = RuntimeError("telegram down")
    propose(market, people[0], "no")
    later = daytime_after(25)
    with patch("django.utils.timezone.now", return_value=later):
        done = resolution.tick(later)
    market.refresh_from_db()
    assert done["finalized"] == 1 and market.status == Question.Status.RESOLVED
    # The results wait in the outbox and are retried on later ticks.
    assert done["sent"] == 0 and set(BotMessage.objects.values_list("status", "attempts")) == {("queued", 1)}
