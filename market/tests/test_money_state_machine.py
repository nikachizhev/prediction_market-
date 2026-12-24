"""Random histories of real service calls against a real database, with the money checked after every step.

Hypothesis plays a handful of traders who create markets, buy, sell, state outcomes, dispute them and let
time pass, in any order and with any amounts, valid or not. After each step the invariants below must hold;
on a failure Hypothesis shrinks the history to the shortest one that still breaks a rule and prints it.

Invariants:
1. The ledger explains every balance to the cent, and no balance is negative.
2. Coins are conserved: balances + coins held by markets + burned coins = coins issued as bonuses.
3. A live market can pay every holder whatever the outcome.
4. Positions, quantities and collected fees equal the sum of the trades.
5. Limits hold: 500 coins per market, no trades by the creator.
6. A refused operation changes nothing; a settled market never moves coins again.

This is testing, not proof: it shows no counterexample among the histories tried. Simultaneous requests are
out of scope here, see test_purchase_concurrency.py. A deeper run:
MONEY_MACHINE_EXAMPLES=2000 python -m pytest --ds=config.test_settings market/tests/test_money_state_machine.py
"""
import os
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import ROUND_FLOOR, Decimal
from unittest.mock import patch

import pytest
from django.conf import settings as django_settings
from django.db import transaction
from django.utils import timezone
from hypothesis import HealthCheck, settings, strategies as st
from hypothesis.stateful import (Bundle, RuleBasedStateMachine, initialize, invariant, multiple, rule,
                                 run_state_machine_as_test)

from market import services
from market.models import Dispute, Group, GroupMembership, LedgerEntry, Payout, Position, Question, Trade, Trader
from market.services import MarketError

D = Decimal
CENT = D("0.01")
Kind = LedgerEntry.Kind
UNSETTLED = (Question.Status.OPEN, Question.Status.CLOSED)
TRADERS = 5

who = st.integers(0, TRADERS - 1)
index = st.integers(0, 29)
side = st.sampled_from(["yes", "no"])
# Mostly sensible stakes, plus dust, zero, negative, over the limit and a third decimal place.
amount = st.one_of(
    st.integers(100, 20000).map(lambda cents: D(cents) / 100),
    st.sampled_from([D("-1"), D("0"), D("0.01"), D("0.02"), D("0.03"), D("0.05"), D("1.005"), D("200"), D("200.01")]),
)


def floor_cent(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_FLOOR)


def total(values) -> Decimal:
    return sum(values, D(0))


class MoneyMachine(RuleBasedStateMachine):
    markets = Bundle("markets")
    purchases = Bundle("purchases")
    done = Counter()  # successful operations over the whole run: shows that the histories are not vacuous

    def __init__(self):
        super().__init__()
        self.now = datetime(2026, 1, 5, 9, tzinfo=dt_timezone.utc)
        self.clock = patch("django.utils.timezone.now", lambda: self.now)
        self.clock.start()
        self.database = transaction.atomic()
        self.database.__enter__()
        self.settled = {}
        self.traders = []
        self.chat = Group.objects.create(name="Чат", kind="chat", telegram_chat_id=-100, code="chat",
                                         bot_active=True, member_count=TRADERS)
        for i in range(TRADERS):
            trader = Trader.objects.create(name=f"T{i}", pseudonym=f"T{i}", balance=D(0))
            services.grant_starter_pack(trader)
            GroupMembership.objects.create(group=self.chat, trader=trader, status="active")
            self.traders.append(trader)

    def teardown(self):
        transaction.set_rollback(True)
        self.database.__exit__(None, None, None)
        self.clock.stop()

    # --- helpers ---------------------------------------------------------------------------------

    def state(self):
        """Everything that involves coins, for «nothing has changed»."""
        return (
            list(Trader.objects.order_by("pk").values_list("pk", "balance")),
            list(Position.objects.order_by("pk").exclude(yes_shares=0, no_shares=0, spent=0)
                 .values_list("pk", "yes_shares", "no_shares", "yes_spent", "no_spent", "spent")),
            list(Question.objects.order_by("pk").values_list(
                "pk", "status", "outcome", "resolution_state", "q_yes", "q_no", "fee_pool", "proposal_bond")),
            [model.objects.count() for model in (Trade, LedgerEntry, Payout, Dispute)],
        )

    def attempt(self, name, operation):
        """Run a service call. A business refusal must leave no trace; any other exception fails the test."""
        before = self.state()
        try:
            with transaction.atomic():
                result = operation()
        except MarketError:
            assert self.state() == before, f"{name} was refused but changed the state"
            return None
        if result is not None:  # e.g. a second daily bonus is a silent no-op
            self.done[name] += 1
        return result

    def family(self, root_id):
        root = Question.objects.get(pk=root_id)
        return root, list(root.submarkets.order_by("id"))

    def tradable(self, root_id, index):
        root, subs = self.family(root_id)
        return subs[index % len(subs)] if subs else root

    def live(self, index):
        """An open market (or its option) to trade in; the next day brings a new one if all are closed."""
        roots = list(Question.objects.filter(parent=None, status=Question.Status.OPEN, deadline__gt=self.now)
                     .order_by("pk").values_list("pk", flat=True))
        if not roots:
            self.now += timedelta(days=1)
            root = self.new_market(index % TRADERS, 0, False)
            roots = [root] if isinstance(root, int) else list(Question.objects.filter(parent=None).values_list("pk", flat=True))
        return self.tradable(roots[index % len(roots)], index // len(roots))

    def traded(self, index):
        """An unsettled market with coins at stake: settling an empty one proves nothing."""
        unsettled = Question.objects.filter(parent=None, status__in=UNSETTLED).order_by("pk")
        roots = [root.pk for root in unsettled if root.trades.exists() or
                 Trade.objects.filter(question__parent=root).exists()]
        if not roots:
            question = self.live(index)
            for i, name in enumerate(["yes", "no", "yes", "yes"]):
                self.attempt("buy", lambda: services.buy(self.traders[(index + i) % TRADERS], question, name, D(100 - i)))
            return question.parent_id or question.pk
        return roots[index % len(roots)]

    def balance(self, trader):
        return Trader.objects.get(pk=trader.pk).balance

    def option_outcomes(self, subs, bits):
        return {s.pk: "yes" if bits >> i & 1 else "no" for i, s in enumerate(subs)} or None

    def participant(self, root, i):
        """One of the market's traders if it has any: a stranger is refused, and that is rarely interesting."""
        people = Trader.objects.filter(trades__question__in=[root, *root.submarkets.all()]).distinct().order_by("pk")
        return people[i % len(people)] if people else self.traders[i]

    def wait_until(self, moment):
        self.now = max(self.now, moment)

    # --- operations ------------------------------------------------------------------------------

    @initialize(target=markets, i=who, options=st.sampled_from([0, 0, 0, 2, 10]), in_chat=st.booleans())
    def first_market(self, i, options, in_chat):
        return self.new_market(i, options, in_chat)

    @rule(target=markets, i=who, options=st.sampled_from([0, 0, 0, 2, 3, 10]), in_chat=st.booleans())
    def create_market(self, i, options, in_chat):
        return self.new_market(i, options, in_chat)

    def new_market(self, i, options, in_chat):
        market = self.attempt("create", lambda: services.create_market(
            self.traders[i], title="Успеем к сроку?", criteria="По протоколу", category="study",
            closes_at=self.now + timedelta(hours=24), resolves_at=self.now + timedelta(hours=25),
            group=self.chat if in_chat else None, options=[f"Вариант {n}" for n in range(options)]))
        return market.pk if market else multiple()

    @rule(target=purchases, index=index, i=who, side=side, amount=amount)
    def buy(self, index, i, side, amount):
        trader, question, key = self.traders[i], self.live(index), uuid.uuid4()
        before = self.balance(trader)
        trade = self.attempt("buy", lambda: services.buy(trader, question, side, amount, request_key=key))
        if trade is None:
            return multiple()
        assert 0 < trade.cost <= amount <= min(D(django_settings.MAX_TRADE),
                                               before * D(django_settings.TRADE_LIMIT_SHARE))
        assert trade.prob_after >= trade.prob_before if side == "yes" else trade.prob_after <= trade.prob_before
        self.repeat_purchase((key, trader, question, side, amount, trade.pk))
        return key, trader, question, side, amount, trade.pk

    @rule(index=index, side=side)
    def everyone_buys_the_most(self, index, side):
        """Push the price as far as the limits allow, and try to go over them: the market maker's worst case."""
        question = self.live(index)
        for trader in self.traders:
            for _ in range(4):
                most = services.trade_limit(Trader.objects.get(pk=trader.pk))
                self.attempt("buy most", lambda: services.buy(trader, question, side, most))

    @rule(index=index, side=side)
    def everyone_backs_every_option(self, index, side):
        """All options of a multi-option market at their dearest at once: one subsidy has to cover them all."""
        question = self.live(index)
        root, subs = self.family(question.parent_id or question.pk)
        for option in subs or [root]:
            for trader in self.traders:
                self.attempt("buy option", lambda: services.buy(trader, option, side, D(500) / max(len(subs), 5)))

    @rule(index=index, i=who, side=side, cancel=st.booleans())
    def early_buyer_cashes_out(self, index, i, side, cancel):
        """One buys, the others push the price up, the first sells at a profit; then the refunds may fall short."""
        question = self.live(index)
        early = self.traders[i]
        self.attempt("buy", lambda: services.buy(early, question, side, D(200)))
        for trader in self.traders:
            if trader != early:
                for _ in range(2):
                    self.attempt("buy", lambda: services.buy(trader, question, side, D(150)))
        position = Position.objects.filter(trader=early, question=question).first()
        if position:
            self.attempt("sell", lambda: services.sell(early, question, side, getattr(position, side + "_shares")))
        if cancel:
            self.cancel_unresolved(question.parent_id or question.pk)

    @rule(purchase=purchases)
    def repeat_purchase(self, purchase):
        """The same request again, at once or much later, when the market may be long settled."""
        key, trader, question, side, amount, trade_id = purchase
        before = self.state()
        again = self.attempt("repeat", lambda: services.buy(trader, question, side, amount, request_key=key))
        assert again is None or again.pk == trade_id
        assert self.state() == before, "a repeated request moved coins"

    @rule(index=index, i=who, share=st.sampled_from(["0.000001", "0.01", "0.5", "1", "1", "1.5"]))
    def sell(self, index, i, share):
        self.sell_some(self.live(index), i, share)

    def sell_some(self, question, i, share):
        held = [(p.trader, name, getattr(p, name + "_shares")) for p in question.positions.order_by("pk")
                for name in ("yes", "no") if getattr(p, name + "_shares")]
        trader, name, shares = held[i % len(held)] if held else (self.traders[i], "yes", D(1))
        self.attempt("sell", lambda: services.sell(trader, question, name, shares * D(share)))

    @rule(index=index, orders=st.lists(
        st.tuples(st.booleans(), who, side, amount, st.sampled_from(["0.01", "0.5", "1"])), min_size=2, max_size=8))
    def busy_hour(self, index, orders):
        """A run of purchases and sales, checked after each of them."""
        question = self.live(index)
        for buying, i, name, coins, share in orders:
            if buying:
                self.attempt("buy", lambda: services.buy(self.traders[i], question, name, coins))
            else:
                self.sell_some(question, i, share)
            self.live_markets_are_solvent()

    @rule(index=index, i=who, side=side, amount=amount)
    def buy_and_sell_back(self, index, i, side, amount):
        """An instant round trip never earns anything."""
        trader, question = self.traders[i], self.live(index)
        bought = self.attempt("round trip", lambda: services.buy(trader, question, side, amount))
        if bought is not None:
            sold = services.sell(trader, question, side, bought.shares)
            assert bought.cost + sold.cost >= 0, "a round trip printed coins"

    @rule(market=markets, index=index, i=who, side=side)
    def trade_anywhere(self, market, index, i, side):
        """Closed and settled markets included: those must refuse and keep every coin in place."""
        question = self.tradable(market, index)
        self.attempt("buy", lambda: services.buy(self.traders[i], question, side, D(10)))
        self.sell_some(question, i, "1")

    @rule(hours=st.sampled_from([1, 3, 24]))
    def time_passes(self, hours):
        self.now += timedelta(hours=hours)

    @rule(i=who)
    def claim_bonuses(self, i):
        self.attempt("daily", lambda: services.claim_daily_reward(self.traders[i]))
        self.attempt("insurance", lambda: services.claim_insurance(self.traders[i]))

    @rule(market=markets, outcome=st.sampled_from(["yes", "no", "cancel"]), bits=st.integers(0, 1023), wait=st.booleans())
    def creator_states_outcome(self, market, outcome, bits, wait):
        root, subs = self.family(market)
        if wait:
            self.wait_until(root.resolves_at)
        self.attempt("creator outcome", lambda: services.propose_resolution(
            root.creator, root, outcome, submarket_outcomes=self.option_outcomes(subs, bits)))

    @rule(market=markets, i=who, outcome=side, bits=st.integers(0, 1023), wait=st.booleans())
    def participant_states_outcome(self, market, i, outcome, bits, wait):
        root, subs = self.family(market)
        if wait:
            self.wait_until(services.participant_proposal_from(root))
        self.attempt("participant outcome", lambda: services.propose_by_participant(
            self.participant(root, i), root, outcome, submarket_outcomes=self.option_outcomes(subs, bits)))

    @rule(market=markets, i=who)
    def dispute(self, market, i):
        root, _ = self.family(market)
        self.attempt("dispute", lambda: services.open_dispute(self.participant(root, i), root, "Не так"))

    @rule(index=index, outcome=st.sampled_from(["yes", "yes", "no", "no", "cancel"]), bits=st.integers(0, 1023))
    def undisputed_outcome(self, index, outcome, bits):
        """The usual road: the creator states the outcome, a day passes, the market pays."""
        market = self.traded(index)
        self.creator_states_outcome(market, outcome, bits, True)
        self.finalize(market)

    @rule(index=index, by_creator=st.booleans(), i=who, outcome=side, decision=st.sampled_from(["yes", "no", "cancel"]),
          bits=st.integers(0, 1023), final_bits=st.integers(0, 1023))
    def contested_outcome(self, index, by_creator, i, outcome, decision, bits, final_bits):
        """The whole road to a moderator: a stated outcome, a dispute by someone else, a decision."""
        market = self.traded(index)
        if by_creator:
            self.creator_states_outcome(market, outcome, bits, True)
        else:
            self.participant_states_outcome(market, i, outcome, bits, True)
        self.dispute(market, i)
        self.dispute(market, (i + 1) % TRADERS)
        self.moderator_decides(market, decision, final_bits)

    @rule(market=markets, decision=st.sampled_from(["yes", "no", "cancel"]), bits=st.integers(0, 1023))
    def moderator_decides(self, market, decision, bits):
        root, subs = self.family(market)
        self.settle("moderator", market, lambda: services.moderator_decide(
            root, decision, submarket_outcomes=self.option_outcomes(subs, bits)))

    @rule(market=markets)
    def dispute_window_ends(self, market):
        self.finalize(market)

    def finalize(self, market):
        root, _ = self.family(market)
        if root.dispute_until and root.resolution_state == Question.Resolution.PENDING:
            self.wait_until(root.dispute_until)
        self.settle("finalize", market, lambda: services.finalize_resolution(root))

    @rule(index=index)
    def nobody_stated_the_outcome(self, index):
        self.cancel_unresolved(self.traded(index))

    def cancel_unresolved(self, market):
        root, _ = self.family(market)
        self.wait_until(root.resolves_at + timedelta(hours=django_settings.RESOLUTION_TIMEOUT_HOURS))
        self.settle("cancel unresolved", market, lambda: services.cancel_unresolved(root))

    @rule(index=index)
    def moderator_cancels(self, index):
        market = self.traded(index)
        root, _ = self.family(market)
        self.settle("cancel moderated", market, lambda: services.cancel_moderated(root))

    def settle(self, name, root_id, operation):
        already = root_id in self.settled
        if self.attempt(name, operation) is None:
            return
        assert not already, "a market was settled twice"
        root, subs = self.family(root_id)
        if root.proposal_bond:
            lost = name == "moderator" and Dispute.objects.filter(question=root, upheld=True).exists()
            back = total(LedgerEntry.objects.filter(question=root, kind=Kind.PROPOSAL_BOND_REFUND)
                         .values_list("amount", flat=True))
            assert back == (0 if lost else root.proposal_bond), "the bond burns only with an overturned outcome"
        for question in subs or [root]:
            self.check_payouts(question)
        entries = LedgerEntry.objects.filter(question__in=[root, *subs])
        stakes = total(Dispute.objects.filter(question=root, upheld=True).values_list("stake", flat=True))
        assert not Dispute.objects.filter(question=root, upheld=None).exists()
        assert total(e.amount for e in entries.filter(kind=Kind.DISPUTE_REFUND)) == stakes
        returned = total(e.amount for e in entries.filter(kind=Kind.SUBSIDY_RETURN))
        trades = Trade.objects.filter(question__in=[root, *subs])
        paid = total(Payout.objects.filter(question__in=[root, *subs]).values_list("amount", flat=True))
        if root.creator_at_fault:
            assert returned == 0
        elif root.status == Question.Status.RESOLVED:
            left = root.subsidy + total(t.cost - t.fee for t in trades) - paid
            assert returned == min(left, root.subsidy), "the creator gets back what the market maker did not lose"
        else:
            assert returned <= root.subsidy
        fees = total(q.fee_pool for q in (root, *subs))
        assert total(e.amount for e in entries.filter(kind__in=[Kind.CREATOR_FEE, Kind.PROPOSER_FEE])) <= fees / 2
        self.settled[root_id] = self.coins_moved(root_id)

    def check_payouts(self, question):
        paid = Counter()
        for payout in Payout.objects.filter(question=question):
            paid[payout.trader_id] += payout.amount
        if question.outcome:
            expected = {p.trader_id: floor_cent(getattr(p, question.outcome + "_shares"))
                        for p in Position.objects.filter(question=question)}
            assert dict(paid) == {pk: coins for pk, coins in expected.items() if coins}, "a wrong payout"
            return
        stakes = Counter()
        for trade in Trade.objects.filter(question=question):
            stakes[trade.trader_id] += trade.cost
        for trader_id, coins in paid.items():
            assert 0 < coins <= stakes[trader_id], "a refund above the stake"

    def coins_moved(self, root_id):
        root, subs = self.family(root_id)
        entries = LedgerEntry.objects.filter(question__in=[root, *subs])
        return total(entries.values_list("amount", flat=True)), entries.count()

    # --- invariants ------------------------------------------------------------------------------

    @invariant()
    def ledger_explains_balances(self):
        for trader in Trader.objects.all():
            running = D(0)
            for entry in trader.ledger.order_by("pk"):
                running += entry.amount
                assert entry.balance_after == running, "the ledger skips a balance change"
            assert trader.balance == running >= 0

    @invariant()
    def coins_are_conserved(self):
        issued = total(LedgerEntry.objects.filter(kind__in=LedgerEntry.BONUS_KINDS).values_list("amount", flat=True))
        kept = D(0)
        for root in Question.objects.filter(parent=None):
            moved, _ = self.coins_moved(root.pk)
            if root.status in UNSETTLED:
                stakes = Trade.objects.filter(question__in=[root, *root.submarkets.all()])
                held = (root.subsidy + root.proposal_bond + total(stakes.values_list("cost", flat=True))
                        + total(root.disputes.values_list("stake", flat=True)))
                assert -moved == held, "a live market lost or gained coins"
            else:
                # What stays here is burned. Only a moderator's cancellation may add platform coins, and it says so.
                assert -moved + root.refund_compensation >= 0, "a market paid more than it had"
            kept -= moved
        assert total(Trader.objects.values_list("balance", flat=True)) + kept == issued

    @invariant()
    def live_markets_are_solvent(self):
        for root in Question.objects.filter(parent=None, status__in=UNSETTLED):
            funds, worst = root.subsidy, D(0)
            # Options resolve independently, so the worst case is the dearer side of each.
            for question in root.submarkets.all() or [root]:
                funds += total(t.cost - t.fee for t in question.trades.all())
                positions = list(question.positions.all())
                worst += max(total(floor_cent(p.yes_shares) for p in positions),
                             total(floor_cent(p.no_shares) for p in positions))
            assert funds >= worst, f"the market holds {funds} but may owe {worst}"

    @invariant()
    def positions_match_trades(self):
        invested = Counter()
        for question in Question.objects.all():
            assert 0 <= question.prob <= 1
            trades = list(question.trades.all())
            assert question.fee_pool == total(t.fee for t in trades)
            assert all(t.fee >= 0 for t in trades)
            assert question.creator_id not in {t.trader_id for t in trades}
            shares = Counter()
            for t in trades:
                shares[t.trader_id, t.side] += t.shares
            for p in question.positions.all():
                assert p.yes_shares == shares[p.trader_id, "yes"] >= 0
                assert p.no_shares == shares[p.trader_id, "no"] >= 0
                assert p.spent == p.yes_spent + p.no_spent >= 0
                invested[question.parent_id or question.pk, p.trader_id] += p.spent
            for name in ("yes", "no"):
                sold = total(v for (_, s), v in shares.items() if s == name)
                assert getattr(question, "q_" + name) == pytest.approx(float(sold), abs=1e-6)
        assert all(coins <= django_settings.MARKET_CAP for coins in invested.values())

    @invariant()
    def settled_markets_stay_settled(self):
        for root_id, moved in self.settled.items():
            assert self.coins_moved(root_id) == moved, "coins moved after the settlement"


@pytest.mark.django_db
def test_a_lone_bet_against_the_crowd_is_paid_for():
    """Found on 24.12.2026: near 100% the price of НЕТ was `1 - price of ДА`, which lost its digits. A buyer of НЕТ
    got more shares than paid for, and this market owed 21.96 coins more than it held."""
    now = timezone.now()
    chat = Group.objects.create(name="Чат", kind="chat", telegram_chat_id=-1, code="crowd", bot_active=True, member_count=8)
    people = [Trader.objects.create(name=f"T{i}", pseudonym=f"T{i}", balance=D(1000)) for i in range(8)]
    for trader in people:
        GroupMembership.objects.create(group=chat, trader=trader, status="active")
    market = services.create_market(
        people[0], title="Успеем к сроку?", criteria="По протоколу", category="study", group=chat,
        closes_at=now + timedelta(hours=4), resolves_at=now + timedelta(hours=5))
    for trader in people[1:5]:
        while (most := services.max_buy_amount(Trader.objects.get(pk=trader.pk), market)) >= 1:
            services.buy(trader, market, "yes", most)
    market.refresh_from_db()
    services.buy(people[5], market, "yes", floor_cent(D(2031.4 - market.q_yes) / D("0.98")))  # the worst rounding
    services.buy(people[6], market, "no", 200)
    funds = market.subsidy + total(t.cost - t.fee for t in market.trades.all())
    for name in ("yes_shares", "no_shares"):
        assert funds >= total(floor_cent(getattr(p, name)) for p in market.positions.all())


@pytest.mark.django_db
def test_the_other_side_stays_open_when_the_price_reaches_100():
    """Found by the machine below: two buyers of one option out of ten, and a bet against it crashed."""
    now = timezone.now()
    people = [Trader.objects.create(name=f"T{i}", pseudonym=f"T{i}", balance=D(1000)) for i in range(4)]
    root = services.create_market(
        people[0], title="Кто победит?", criteria="По протоколу", category="study",
        closes_at=now + timedelta(hours=4), resolves_at=now + timedelta(hours=5), options=[f"В{i}" for i in range(10)])
    option = root.submarkets.first()
    for trader in people[1:3]:
        while (most := services.max_buy_amount(Trader.objects.get(pk=trader.pk), option)) >= 1:
            services.buy(trader, option, "yes", most)
    option.refresh_from_db()
    assert option.prob == 1.0
    trade = services.buy(people[3], option, "no", 10)
    assert trade.shares > 0 and trade.prob_after < 1


@pytest.mark.django_db
@pytest.mark.forecast_bonus
def test_money_survives_any_history():
    MoneyMachine.done.clear()
    run_state_machine_as_test(MoneyMachine, settings=settings(
        max_examples=int(os.environ.get("MONEY_MACHINE_EXAMPLES", 25)),
        stateful_step_count=int(os.environ.get("MONEY_MACHINE_STEPS", 30)),
        deadline=None, suppress_health_check=list(HealthCheck)))
    print("\nSuccessful operations:", dict(MoneyMachine.done.most_common()))
    assert all(MoneyMachine.done[name] for name in ("buy", "sell", "finalize")), "the histories prove nothing"
