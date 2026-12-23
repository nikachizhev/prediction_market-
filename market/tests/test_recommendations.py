from datetime import timedelta
from decimal import Decimal
import math
import pytest
from django.utils import timezone
from market.models import Event, FeedDismissal, Group, Question, Trade, Trader
from market.tests.test_api import Api
from market.tests.test_miniapp_auth import TOKEN

pytestmark = pytest.mark.django_db


@pytest.fixture
def viewer(client, settings):
    settings.TELEGRAM_BOT_TOKEN = TOKEN
    api = Api(client, 9001, first_name="Viewer")
    api.post("session")
    return api


def make_market(title, **kwargs):
    return Question.objects.create(title=title, category="games", deadline=timezone.now()+timedelta(days=2), **kwargs)


def ids(api, **params):
    status, response = api.get("markets", **params)
    assert status == 200
    return [row["id"] for row in response["items"]]


def bought(trader, market):
    return Trade.objects.create(trader=trader, question=market, side="yes", shares=Decimal(10), cost=Decimal(5), prob_before=.5, prob_after=.55)


def test_selected_interests_change_order_and_can_be_cleared(viewer):
    first = make_market("Fun")
    first.category = "fun"
    first.save()
    second = make_market("Games")
    assert ids(viewer, sort="recommended") == [second.pk, first.pk]
    viewer.patch("me", {"interests": ["fun"]})
    status, feed = viewer.get("markets", sort="recommended")
    assert [row["id"] for row in feed["items"]] == [first.pk, second.pk]
    assert feed["items"][0]["recommendation_reason"] == "По вашим интересам"
    viewer.patch("me", {"interests": []})
    assert ids(viewer, sort="recommended") == [second.pk, first.pk]
    assert ids(viewer, sort="new") == [second.pk, first.pk]


@pytest.mark.parametrize("sign", [1, -1])
def test_bought_and_skewed_markets_go_lower_but_remain_visible(viewer, sign):
    trader = Trader.objects.get(telegram_chat_id=9001)
    fresh = make_market("Fresh")
    skewed = make_market("Skewed", q_yes=sign*200*math.log(10))
    previous = make_market("Bought")
    bought(trader, previous)
    assert ids(viewer, sort="recommended") == [fresh.pk, skewed.pk, previous.pk]
    assert set(ids(viewer, sort="hot")) == {fresh.pk, skewed.pk, previous.pk}


def test_option_purchase_demotes_parent_in_recommendations(viewer):
    from market.recommendations import behavioral_scores

    fresh = make_market("Fresh")
    parent = make_market("Group")
    child = make_market("Option", parent=parent)
    trader = Trader.objects.get(telegram_chat_id=9001)
    bought(trader, child)
    bought(trader, make_market("Second", parent=parent))
    assert behavioral_scores(trader, timezone.now()) == {"games": 2}
    assert ids(viewer, sort="recommended") == [fresh.pk, parent.pk]
    assert viewer.get("markets", sort="recommended")[1]["items"][1]["recommendation_reason"] == "Вы уже делали прогноз"


def test_option_popularity_counts_distinct_recent_buyers_across_siblings(viewer):
    from market.recommendations import recommended

    parent = make_market("Group")
    first = make_market("First", parent=parent)
    second = make_market("Second", parent=parent)
    newer = make_market("Fresh")
    buyer = Trader.objects.create(telegram_chat_id=9002)
    bought(buyer, first)
    bought(buyer, second)
    bought(Trader.objects.create(telegram_chat_id=9003), second)
    old = bought(Trader.objects.create(telegram_chat_id=9004), first)
    Trade.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=2))
    viewer_account = Trader.objects.get(telegram_chat_id=9001)
    ranked = recommended(Question.objects.filter(parent=None), viewer_account, timezone.now())
    assert [(q.pk, q.feed_recent) for q in ranked] == [(parent.pk, 2), (newer.pk, 0)]


@pytest.mark.parametrize("sort", ["recommended", "new"])
def test_feed_excludes_own_and_closed_markets(viewer, sort):
    trader = Trader.objects.get(telegram_chat_id=9001)
    open_market = make_market("Open")
    own = make_market("Own", creator=trader)
    make_market("Closed", status="closed")
    expired = make_market("Expired")
    expired.deadline = timezone.now()-timedelta(seconds=1)
    expired.save()
    assert ids(viewer, sort=sort) == [open_market.pk]
    assert viewer.get("markets", sort=sort, q="Own")[1]["total"] == 0
    assert own.pk in ids(viewer, sort="hot")


def test_archive_partition_before_pagination(viewer):
    active = make_market("Active")
    unlimited = make_market("Unlimited")
    Question.objects.filter(pk=unlimited.pk).update(deadline=None)
    expired = make_market("Expired")
    Question.objects.filter(pk=expired.pk).update(deadline=timezone.now())
    closed = [make_market("Closed", status="closed", resolution_state=state)
              for state in ("", "pending", "disputed")]
    resolved = make_market("Resolved", status="resolved", outcome="no")
    cancelled = make_market("Cancelled", status="annulled")
    for sort in ("recommended", "new", "hot"):
        assert set(ids(viewer, sort=sort)) == {active.pk, unlimited.pk}
    assert ids(viewer, sort="soon") == [active.pk]
    rows = viewer.get("markets", sort="archive")[1]["items"]
    assert {row["id"]: row["status"] for row in rows} == {
        expired.pk: "closed", closed[0].pk: "closed", closed[1].pk: "pending",
        closed[2].pk: "disputed", resolved.pk: "resolved", cancelled.pk: "annulled",
    }
    assert ids(viewer, sort="archive", q="Resolved") == [resolved.pk]
    for i in range(18):
        make_market(f"Finished {i}", status="closed")
    result = viewer.get("markets", sort="archive")[1]
    assert (result["total"], len(result["items"]), result["next_page"]) == (24, 20, 2)
    assert len(set(ids(viewer, sort="archive") + ids(viewer, sort="archive", page=2))) == 24


def test_dismiss_is_personal_idempotent_and_reversible(viewer, client):
    market = make_market("Market")
    owner = Trader.objects.get(telegram_chat_id=9001)
    bought(owner, market)
    other = Api(client, 9002, first_name="Other")
    other.post("session")
    viewer.post(f"markets/{market.pk}/star", {"starred": True})
    for _ in range(2):
        assert viewer.post(f"markets/{market.pk}/dismiss", {"dismissed": True}) == (200, {"dismissed": True})
    assert FeedDismissal.objects.count() == 1
    assert Event.objects.filter(name="market_dismiss").count() == 1
    for sort in ("recommended", "hot", "new", "soon"):
        assert ids(viewer, sort=sort) == []
    assert ids(other, sort="recommended") == [market.pk]
    assert viewer.get(f"markets/{market.pk}")[0] == 200
    assert owner.trades.count() == 1 and owner.market_subscriptions.count() == 1
    assert viewer.post(f"markets/{market.pk}/dismiss", {"dismissed": False})[0] == 200
    assert ids(viewer, sort="recommended") == [market.pk]


def test_restore_all_only_touches_requesting_user(viewer, client):
    market = make_market("Market")
    other = Api(client, 9002)
    other.post("session")
    for user in (viewer, other):
        user.post(f"markets/{market.pk}/dismiss", {"dismissed": True})
    assert viewer.post("feed/reset-hidden")[1] == {"restored": 1}
    assert ids(other) == [] and ids(viewer) == [market.pk]


def test_private_markets_and_invalid_feedback_are_rejected(viewer, client):
    owner = Trader.objects.create(name="Owner", pseudonym="Owner")
    group = Group.objects.create(name="Private", owner=owner)
    private = make_market("Secret", group=group)
    public = make_market("Public")
    assert viewer.post(f"markets/{private.pk}/dismiss", {"dismissed": True})[0] == 404
    assert viewer.post(f"markets/{public.pk}/dismiss", {"dismissed": "false"})[0] == 400
    assert client.post(f"/api/markets/{public.pk}/dismiss", data='{"dismissed":true}', content_type="application/json").status_code == 401
    assert ids(viewer, sort="recommended") == [public.pk]


def test_recommendations_are_sorted_before_pagination(viewer):
    favored = make_market("Favorite")
    favored.category = "fun"
    favored.save()
    for number in range(24):
        make_market(str(number))
    viewer.patch("me", {"interests": ["fun"]})
    first = ids(viewer, sort="recommended", page=1)
    second = ids(viewer, sort="recommended", page=2)
    assert first[0] == favored.pk and len(first) == 20
    assert len(second) == 5 and not set(first).intersection(second)


def test_feedback_events_validate_access_and_discard_free_text(viewer):
    market = make_market("Market")
    assert viewer.post("events", {"name": "feed_impression", "props": {"market": market.pk, "sort": "recommended", "secret": "do not store"}})[0] == 200
    assert Event.objects.get(name="feed_impression").props == {"market": market.pk, "sort": "recommended"}
    assert viewer.post("events", {"name": "market_open", "props": {"market": True}})[0] == 400


def test_behavior_is_recent_personal_and_capped(viewer):
    from market.recommendations import behavioral_scores
    trader = Trader.objects.get(telegram_chat_id=9001)
    fun = make_market("Fun")
    fun.category = "fun"
    fun.save()
    games = make_market("Games")
    for _ in range(10):
        viewer.post("events", {"name": "market_open", "props": {"market": fun.pk}})
    assert Event.objects.filter(name="market_open").count() == 1
    assert behavioral_scores(trader, timezone.now()) == {"fun": 1}
    assert ids(viewer, sort="recommended")[0] == fun.pk
    viewer.patch("me", {"interests": ["games"]})
    assert ids(viewer, sort="recommended")[0] == games.pk
    Event.objects.update(created_at=timezone.now()-timedelta(days=31))
    assert behavioral_scores(trader, timezone.now()) == {}


def test_report_only_contains_aggregates(viewer):
    import io
    import json
    from django.core.management import call_command
    market = make_market("Market")
    viewer.post("events", {"name": "market_open", "props": {"market": market.pk}})
    output = io.StringIO()
    call_command("recommendation_report", days=7, stdout=output)
    report = json.loads(output.getvalue())
    assert report["metrics"] == [{"name": "market_open", "events": 1, "users": 1}]
    assert "9001" not in output.getvalue()


def test_categories_alternate_without_breaking_pagination(viewer):
    fun = make_market("Fun")
    fun.category = "fun"
    fun.save()
    for i in range(5):
        make_market(f"Games {i}")
    result = ids(viewer, sort="recommended")
    assert result[1] == fun.pk
    assert len(result) == len(set(result)) == 6


def test_titles_promote_similar_and_demote_hidden_topics(viewer):
    source = make_market("Выйдет ли релиз Python осенью?")
    similar = make_market("Выйдет ли новый релиз Python зимой?")
    unrelated = make_market("Победит ли Спартак в чемпионате?")
    viewer.post("events", {"name": "market_open", "props": {"market": source.pk}})
    result = ids(viewer, sort="recommended")
    assert result.index(similar.pk) < result.index(unrelated.pk)
    viewer.post(f"markets/{source.pk}/dismiss", {"dismissed": True})
    result = ids(viewer, sort="recommended")
    assert source.pk not in result
    assert result.index(unrelated.pk) < result.index(similar.pk)


def test_text_similarity_ignores_question_boilerplate():
    from market.text_recommendations import title_scores
    scores = title_scores([(1, "Будет ли снег завтра?"), (2, "Когда выйдет Python?")],
                          [(3, "Будет ли релиз Python завтра?")], [])
    assert scores[2] > scores[1]
    assert title_scores([(1, "Будет ли?")], [(2, "Когда будет?")], [])[1] == 0


def test_first_visit_prefers_complete_markets_with_time_to_participate(viewer):
    complete = make_market("Выпустят ли новый релиз?", resolution_criteria="ДА, если релиз опубликован в репозитории.")
    no_rules = make_market("Выпустят ли другой релиз?")
    imminent = make_market("Закончится ли матч?", resolution_criteria="ДА, если результат подтвердится на сайте.")
    imminent.deadline = timezone.now()+timedelta(minutes=20)
    imminent.save()
    assert ids(viewer, sort="recommended")[0] == complete.pk
    assert set(ids(viewer, sort="recommended")) == {complete.pk, no_rules.pk, imminent.pk}
    assert ids(viewer, sort="new")[0] == imminent.pk


def test_star_is_a_reversible_personal_signal_without_click_history(viewer):
    from market.recommendations import behavioral_scores
    source = make_market("Выйдет ли релиз Python?")
    related = make_market("Новый релиз Python появится зимой?")
    unrelated = make_market("Победит ли футбольная команда?")
    viewer.post(f"markets/{source.pk}/star", {"starred": True})
    trader = Trader.objects.get(telegram_chat_id=9001)
    assert behavioral_scores(trader, timezone.now()) == {"games": 3}
    result = ids(viewer, sort="recommended")
    assert result.index(related.pk) < result.index(unrelated.pk)
    viewer.post(f"markets/{source.pk}/star", {"starred": False})
    assert behavioral_scores(trader, timezone.now()) == {}
    assert ids(viewer, sort="recommended")[0] == unrelated.pk


def test_open_market_does_not_promote_itself_over_similar_questions(viewer):
    opened = make_market("Выйдет ли релиз Python осенью?")
    related = make_market("Выйдет ли новый релиз Python зимой?")
    other = make_market("Победит ли Спартак в чемпионате?")
    assert ids(viewer, sort="recommended") == [other.pk, related.pk, opened.pk]
    assert viewer.post("events", {"name": "market_open", "props": {"market": opened.pk}})[0] == 200
    assert ids(viewer, sort="recommended") == [related.pk, other.pk, opened.pk]


def test_title_match_excludes_only_same_id_even_for_identical_titles():
    from market.text_recommendations import title_scores
    title = "Выйдет ли релиз Python осенью?"
    candidates = [(1, title), (2, title)]
    assert title_scores(candidates, [(1, title)], []) == {1: 0, 2: 100}
    assert title_scores(candidates, candidates, []) == {1: 100, 2: 100}
