"""Badges (spec E12.4, T48): the rules, giving them for the past and for new results, the API."""
import itertools
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.test import override_settings
from django.utils import timezone

from market import badges, services
from market.api import serializers
from market.models import (BotMessage, Badge, Challenge, Dispute, Event, Group, GroupMembership, Notification,
                           Question, Trader)
from market.tests.test_api import Api, bot_token  # noqa: F401

pytestmark = pytest.mark.django_db

D = Decimal
LONG_AGO = "2000-01-01T00:00:00+00:00"   # every result is «new»: a message for each badge
FAR_AHEAD = "2100-01-01T00:00:00+00:00"  # every result is «past»: silent badges
_ids = itertools.count(1)


@pytest.fixture(autouse=True)
def fresh_process():
    """Each test starts like a freshly started worker, with new results announced."""
    badges.forget_checks()
    with override_settings(BADGES_NOTIFY_FROM=LONG_AGO):
        yield
    badges.forget_checks()


def person(name: str | None = None, **kw) -> Trader:
    n = next(_ids)
    name = name or f"Участник {n}"
    return Trader.objects.create(name=name, pseudonym=name, balance=D(1000), telegram_chat_id=700000 + n, **kw)


def market(*, creator=None, group=None, prob=0.5, title=None) -> Question:
    now = timezone.now()
    return services.create_question(title=title or f"Рынок {next(_ids)}", resolution_criteria="Итог",
                                    category="fun", deadline=now + timedelta(days=2),
                                    resolves_at=now + timedelta(days=3), initial_prob=prob, creator=creator,
                                    group_id=group.pk if group else None, publication_state="approved")


def pay(question: Question, outcome: str, at=None) -> Question:
    """Pay out now (so «in a row» follows the order of calls) or, with `at`, as if it happened then."""
    services.resolve(question, outcome)
    if at is not None:
        Question.objects.filter(pk=question.pk).update(resolved_at=at)
    question.refresh_from_db()
    return question


def predict(trader: Trader, correct: bool, *, amount=10, group=None, at=None) -> Question:
    m = market(group=group)
    services.buy(trader, m, "yes", D(amount))
    return pay(m, "yes" if correct else "no", at)


def kinds(trader: Trader) -> list[str]:
    return list(trader.badges.order_by("awarded_at", "id").values_list("kind", flat=True))


# --- predictions -------------------------------------------------------------------------------

def test_first_blood_for_the_first_correct_prediction_of_ten_coins():
    anya, boris, vera = person(), person(), person()
    predict(anya, True, amount=9)    # 9 coins is not a prediction for badges
    predict(boris, False)
    first = predict(vera, True)
    badges.tick()
    assert kinds(anya) == [] and kinds(boris) == []
    badge = vera.badges.get()
    assert badge.kind == "first" and badge.question_id == first.pk and not badge.silent


def test_a_position_sold_before_the_outcome_is_not_a_prediction():
    anya = person()
    m = market()
    trade = services.buy(anya, m, "yes", D(50))
    services.sell(anya, m, "yes", trade.shares)
    pay(m, "yes")
    assert badges.predictions(anya) == []


def test_prophet_needs_five_correct_in_a_row_by_payout_time():
    anya = person()
    for correct in (True, True, True, True, False, True, True, True):
        predict(anya, correct)
    progress = badges.rules(anya)
    assert not progress["prophet"].earned
    assert badges.hint("prophet", progress["prophet"]) == "3 из 5 верных подряд"
    last = [predict(anya, True) for _ in range(2)][-1]
    badges.tick()
    assert anya.badges.get(kind="prophet").question_id == last.pk


def test_a_cancelled_market_inside_a_run_counts_neither_way():
    anya = person()
    for _ in range(2):
        predict(anya, True)
    cancelled = market()
    services.buy(anya, cancelled, "no", D(10))
    services.annul(cancelled)
    for _ in range(3):
        predict(anya, True)
    badges.tick()
    assert "prophet" in kinds(anya)
    assert len(badges.predictions(anya)) == 5


def test_optimist_for_five_wrong_in_a_row():
    anya = person()
    predict(anya, False)
    progress = badges.rules(anya)["optimist"]
    assert badges.hint("optimist", progress) == "1 из 5 мимо подряд"
    for _ in range(3):
        predict(anya, False)
    predict(anya, False, amount=9)  # too small: does not count, does not break the run either
    badges.tick()
    assert kinds(anya) == []
    predict(anya, False)
    badges.tick()
    assert kinds(anya) == ["optimist"]


def _multi(creator: Trader, options: int = 5) -> tuple[Question, list[Question]]:
    now = timezone.now()
    root = services.create_market(creator, title="Кто выиграет турнир?", criteria="Итоговая таблица",
                                  category="sport", closes_at=now + timedelta(hours=4),
                                  resolves_at=now + timedelta(hours=5),
                                  options=[f"Команда {i}" for i in range(options)])
    Question.objects.filter(pk=root.pk).update(publication_state="approved")
    root.submarkets.update(publication_state="approved")
    return Question.objects.get(pk=root.pk), list(root.submarkets.order_by("id"))


def _settle_multi(root: Question, subs: list[Question], winner: Question) -> Question:
    Question.objects.filter(pk__in=[root.pk, *(s.pk for s in subs)]).update(deadline=timezone.now() - timedelta(minutes=1))
    services.propose_resolution(root.creator, root, "yes",
                                submarket_outcomes={s.pk: "yes" if s.pk == winner.pk else "no" for s in subs})
    Question.objects.filter(pk=root.pk).update(dispute_until=timezone.now() - timedelta(minutes=1))
    return services.finalize_resolution(root)


def test_a_market_with_five_options_is_one_prediction():
    author, anya, boris = person(), person(), person()
    root, subs = _multi(author)
    for sub in subs:   # YES on every option: five purchases, one prediction
        services.buy(anya, sub, "yes", D(10))
    services.buy(boris, subs[0], "yes", D(30))
    _settle_multi(root, subs, winner=subs[0])
    anya_items, boris_items = badges.predictions(anya), badges.predictions(boris)
    assert len(anya_items) == 1 and anya_items[0].root_id == root.pk
    assert anya_items[0].correct is False   # 50 coins in, about 20 back: not in plus on the market
    assert len(boris_items) == 1 and boris_items[0].correct is True
    badges.tick()
    assert kinds(anya) == [] and kinds(boris) == ["first"]


def test_prediction_badges_count_in_chat_markets_too():
    anya = person()
    chat = Group.objects.create(name="Группа 101", kind="chat", telegram_chat_id=-100500)
    GroupMembership.objects.create(group=chat, trader=anya, status="active")
    predict(anya, True, group=chat)
    badges.tick()
    assert kinds(anya) == ["first"]


# --- against the crowd -------------------------------------------------------------------------

def test_against_the_crowd_bought_below_twenty_percent_and_won():
    anya, boris, vera, gleb = person(), person(), person(), person()
    cheap = market(prob=0.12)
    services.buy(anya, cheap, "yes", D(10))          # YES at 12%: wins
    services.buy(boris, cheap, "yes", D(9))          # same, but 9 coins
    pricey = market(prob=0.25)
    services.buy(vera, pricey, "yes", D(10))         # YES at 25%: not against the crowd
    favourite = market(prob=0.9)
    services.buy(gleb, favourite, "no", D(10))       # NO at 10%: wins
    pay(cheap, "yes"), pay(pricey, "yes"), pay(favourite, "no")
    badges.tick()
    assert kinds(anya) == ["first", "against"]
    assert anya.badges.get(kind="against").question_id == cheap.pk
    assert kinds(boris) == [] and kinds(vera) == ["first"]
    assert "against" in kinds(gleb)


def test_against_the_crowd_needs_the_side_to_win():
    anya = person()
    m = market(prob=0.12)
    services.buy(anya, m, "yes", D(10))
    pay(m, "no")
    badges.tick()
    assert "against" not in kinds(anya)


# --- own markets -------------------------------------------------------------------------------

def _own_market(author: Trader, participants: list[Trader], *, amount=10) -> Question:
    m = market(creator=author)
    for p in participants:
        services.buy(p, m, "yes", D(amount))
    return m


def _author_resolves(m: Question, outcome: str = "yes") -> Question:
    Question.objects.filter(pk=m.pk).update(deadline=timezone.now() - timedelta(minutes=1))
    services.propose_resolution(m.creator, m, outcome)
    Question.objects.filter(pk=m.pk).update(dispute_until=timezone.now() - timedelta(minutes=1))
    services.finalize_resolution(m)
    return Question.objects.get(pk=m.pk)


def test_honest_judge_counts_only_own_markets_the_author_resolved_with_three_participants():
    author = person()
    crowd = [person() for _ in range(3)]
    for _ in range(9):
        _author_resolves(_own_market(author, crowd))
    # Not counted: two participants; a participant's outcome; AI's outcome; an upheld dispute.
    _author_resolves(_own_market(author, crowd[:2]))
    by_participant = _author_resolves(_own_market(author, crowd))
    Question.objects.filter(pk=by_participant.pk).update(proposed_by=crowd[0])
    by_ai = _author_resolves(_own_market(author, crowd))
    Question.objects.filter(pk=by_ai.pk).update(proposed_by=None, proposed_by_ai=True)
    disputed = _author_resolves(_own_market(author, crowd))
    Dispute.objects.create(question=disputed, trader=crowd[1], stake=D(20), upheld=True)
    small = _own_market(author, crowd, amount=9)   # three people, but 9 coins each
    _author_resolves(small)
    progress = badges.rules(author)["judge"]
    assert not progress.earned and badges.hint("judge", progress) == "9 из 10 рынков"
    tenth = _author_resolves(_own_market(author, crowd))
    badges.tick()
    assert author.badges.get(kind="judge").question_id == tenth.pk


def test_leader_needs_ten_participants_of_ten_coins_and_a_payout():
    author, other = person(), person()
    ten = [person() for _ in range(10)]
    open_market = _own_market(author, ten)                       # not paid out yet
    cancelled = _own_market(other, ten)
    services.annul(cancelled)                                    # cancelled: never counts
    nine = _own_market(other, ten[:9])
    services.buy(person(), nine, "yes", D(9))                    # the eleventh bought only 9
    pay(nine, "yes")
    badges.tick()
    assert "leader" not in kinds(author) and "leader" not in kinds(other)
    assert badges.hint("leader", badges.rules(author)["leader"]) == "10 из 10 участников"
    pay(open_market, "no")
    badges.tick()
    assert author.badges.get(kind="leader").question_id == open_market.pk


# --- challenges --------------------------------------------------------------------------------

def _won(winner: Trader, loser: Trader, *, minutes: int) -> Challenge:
    now = timezone.now()
    return Challenge.objects.create(
        code=f"c{next(_ids)}", author=winner, opponent=loser, title="Сдам экзамен на пять?", criteria="Ведомость",
        side="yes", stake=D(50), resolves_at=now, expires_at=now, status=Challenge.Status.FINISHED,
        outcome="yes", winner=winner, finished_at=now + timedelta(minutes=minutes))


def test_duelist_needs_five_wins_against_three_different_people():
    anya, boris, vera, gleb = person(), person(), person(), person()
    for i, rival in enumerate([boris, vera, boris, vera, boris]):
        _won(anya, rival, minutes=i)
    lost = _won(boris, anya, minutes=10)   # a lost one does not count
    progress = badges.rules(anya)["duel"]
    assert not progress.earned and badges.hint("duel", progress) == "2 из 3 разных соперников"
    badges.tick()
    assert "duel" not in kinds(anya)
    _won(anya, gleb, minutes=20)
    badges.tick()
    duel = anya.badges.get(kind="duel")
    assert duel.question_id is None and not duel.silent
    assert lost.winner_id == boris.pk and "duel" not in kinds(boris)


def test_duelist_hint_counts_wins_first():
    anya = person()
    _won(anya, person(), minutes=0)
    assert badges.hint("duel", badges.rules(anya)["duel"]) == "1 из 5 побед в вызовах"


# --- giving: past and new, messages, idempotency -----------------------------------------------

@override_settings(BADGES_NOTIFY_FROM=FAR_AHEAD)
def test_badges_for_the_past_are_silent():
    anya = person()
    predict(anya, True)
    done = badges.tick()
    badge = anya.badges.get()
    assert badge.silent and done["awarded"] == 1 and done["silent"] == 1
    assert not Notification.objects.filter(recipient=anya).exclude(kind="market_result").filter(kind="badges").exists()
    assert not BotMessage.objects.filter(trader=anya, kind="badges").exists()
    assert Event.objects.get(name="badge_awarded", trader=anya).props == {"kind": "first", "past": True}


def test_silence_goes_by_the_payout_time_not_by_the_first_tick():
    anya = person()
    boris = person()
    with override_settings(BADGES_NOTIFY_FROM="2026-11-20T00:00:00+03:00"):
        evening = datetime(2026, 11, 19, 20, 0, tzinfo=dt_timezone.utc)   # 23:00 MSK on the 19th
        predict(boris, True, at=evening)
        predict(anya, False, at=evening)
        predict(anya, True, at=evening + timedelta(hours=2))                # 01:00 MSK on the 20th
        badges.tick()
    assert anya.badges.get(kind="first").silent is False
    assert boris.badges.get(kind="first").silent is True


def test_a_new_badge_goes_to_the_inbox_and_the_bot():
    anya = person()
    predict(anya, True)
    badges.tick()
    notice = Notification.objects.get(recipient=anya, kind="badges")
    assert notice.title == "Новый значок:" and notice.text == "«Первая кровь» — первый верный прогноз."
    assert notice.question_id is None   # the market would show which side she took
    message = BotMessage.objects.get(trader=anya, kind="badges")
    assert message.text == "Новый значок: «Первая кровь» — первый верный прогноз."
    button = message.payload["reply_markup"]["inline_keyboard"][0][0]
    assert button["text"] == "Мои значки" and button["web_app"]["url"].endswith("/app/profile")
    assert Event.objects.get(name="badge_awarded", trader=anya).props == {"kind": "first", "past": False}
    assert serializers.notice(notice)["group"] == "mine"


@pytest.mark.parametrize("prefs", [{"quiet": True}, {"badges": False}])
def test_quiet_mode_and_the_switch_mute_the_bot_but_not_the_inbox(prefs):
    anya = person(notify_prefs=prefs)
    predict(anya, True)
    badges.tick()
    assert Notification.objects.filter(recipient=anya, kind="badges").exists()
    assert not BotMessage.objects.filter(trader=anya, kind="badges").exists()


def test_tick_again_gives_nothing_twice_and_looks_only_at_new_results():
    anya, boris = person(), person()
    predict(anya, True, at=timezone.now() - timedelta(hours=1))
    first = badges.tick()
    assert first == {"checked": 1, "awarded": 1, "silent": 0}
    assert badges.tick() == {"checked": 0, "awarded": 0, "silent": 0}   # nothing new since the last look
    predict(boris, True)
    assert badges.tick() == {"checked": 1, "awarded": 1, "silent": 0}
    badges.forget_checks()                                               # a restarted worker looks at everyone
    assert badges.tick() == {"checked": 2, "awarded": 0, "silent": 0}
    assert Badge.objects.count() == 2
    assert Notification.objects.filter(kind="badges").count() == BotMessage.objects.filter(kind="badges").count() == 2
    assert Event.objects.filter(name="badge_awarded").count() == 2


def test_a_second_worker_giving_the_same_badge_does_not_break_the_tick():
    anya = person()
    predict(anya, True)
    progress = badges.rules(anya)["first"]
    assert badges.award(anya, "first", progress) is not None
    assert badges.award(anya, "first", progress) is None   # the unique constraint said no
    Badge.objects.filter(trader=anya).delete()
    original = badges.rules

    def other_worker_first(trader):
        result = original(trader)
        Badge.objects.get_or_create(trader=trader, kind="first")
        return result

    badges.forget_checks()
    with patch("market.badges.rules", side_effect=other_worker_first):
        done = badges.tick()
    assert done["awarded"] == 0 and anya.badges.count() == 1


def test_badges_give_no_coins():
    anya = person()
    predict(anya, True)
    balance, entries = Trader.objects.get(pk=anya.pk).balance, anya.ledger.count()
    badges.tick()
    anya.refresh_from_db()
    assert anya.badges.exists() and anya.balance == balance and anya.ledger.count() == entries


# --- API ---------------------------------------------------------------------------------------

@pytest.mark.usefixtures("bot_token")
def test_profile_shows_all_seven_badges_earned_first_with_hints(client):
    api = Api(client, 1001, first_name="Аня")
    api.post("session")
    anya = Trader.objects.get(telegram_chat_id=1001)
    cheap = market(prob=0.12)
    services.buy(anya, cheap, "yes", D(10))
    pay(cheap, "yes")
    for _ in range(2):
        predict(anya, True)
    badges.tick()
    _, me = api.get("me")
    assert me["badges"] == ["first", "against"]
    _, profile = api.get("profile")
    views = profile["badges"]
    assert [v["kind"] for v in views] == ["first", "against", "prophet", "judge", "leader", "duel", "optimist"]
    assert views[0] == {"kind": "first", "title": "Первая кровь", "hint": "первый верный прогноз", "earned": True,
                        "awarded_at": views[0]["awarded_at"]}
    assert views[0]["awarded_at"] is not None
    assert views[1]["hint"] == "угадал при шансе ниже 20%"
    locked = {v["kind"]: v["hint"] for v in views if not v["earned"]}
    assert locked == {"prophet": "3 из 5 верных подряд", "judge": "0 из 10 рынков",
                      "leader": "0 из 10 участников", "duel": "0 из 5 побед в вызовах",
                      "optimist": "0 из 5 мимо подряд"}
    assert all(v["awarded_at"] is None for v in views if not v["earned"])


def test_someone_elses_profile_shows_only_earned_badges_without_time_or_market():
    anya = person()
    cheap = market(prob=0.12)
    services.buy(anya, cheap, "yes", D(10))
    pay(cheap, "yes")
    badges.tick()
    views = serializers.badges(anya, own=False)
    assert views == [
        {"kind": "first", "title": "Первая кровь", "hint": "первый верный прогноз", "earned": True, "awarded_at": None},
        {"kind": "against", "title": "Против толпы", "hint": "угадал при шансе ниже 20%", "earned": True,
         "awarded_at": None},
    ]
    assert serializers.badges(person(), own=False) == []


def test_the_rules_are_wired_into_the_worker_tick():
    from market import resolution
    with patch("market.badges.tick", return_value={"awarded": 3}) as tick, \
            patch("market.resolution._bot"), patch("market.bot_notifications.flush", return_value={}):
        done = resolution.tick()
    assert tick.called and done["badges_awarded"] == 3
