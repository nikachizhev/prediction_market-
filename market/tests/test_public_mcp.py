import asyncio
from datetime import timedelta

import pytest
from django.utils import timezone

pytest.importorskip("mcp")

from mcp.shared.memory import create_connected_server_and_client_session

from market import services
from market.models import Group, GroupMembership, Question, Trade, Trader
from market.public_mcp import build_server


def invoke(*calls):
    async def run():
        server = build_server()
        async with create_connected_server_and_client_session(server, read_timeout_seconds=timedelta(seconds=5)) as client:
            tools = await client.list_tools()
            results = [await client.call_tool(name, arguments) for name, arguments in calls]
            return tools.tools, results
    return asyncio.run(run())


@pytest.mark.django_db(transaction=True)
def test_mcp_lists_only_public_approved_visible_roots(settings):
    settings.TELEGRAM_BOT_USERNAME = "predbot"
    group = Group.objects.create(name="Private chat", kind="chat")
    root = Question.objects.create(title="Релиз приложения")
    private = Question.objects.create(title="Релиз закрытого чата", group=group)
    hidden = Question.objects.create(title="Релиз скрыт", hidden_at=timezone.now())
    pending = Question.objects.create(title="Релиз на проверке", publication_state="pending")
    Question.objects.filter(pk=pending.pk).update(publication_state="pending")
    child = Question.objects.create(title="Релиз вариант", parent=root)
    tools, results = invoke(
        ("search_markets", {"query": "Релиз"}),
        *[("get_market", {"market_id": item.pk}) for item in (private, hidden, pending, child)],
        ("get_market", {"market_id": root.pk}),
        ("search_markets", {"limit": 999}),
    )
    assert {tool.name for tool in tools} == {"search_markets", "get_market", "get_market_history", "list_market_movers", "list_market_deadlines", "find_related_markets", "list_surprising_resolutions", "compare_markets", "get_feed_calibration", "list_recent_resolutions"}
    assert all(tool.annotations.readOnlyHint for tool in tools)
    assert [row["market_id"] for row in results[0].structuredContent["markets"]] == [root.pk]
    assert all(result.structuredContent == {"market": None} for result in results[1:5])
    assert [row["market_id"] for row in results[5].structuredContent["market"]["options"]] == [child.pk]
    assert results[6].isError


@pytest.mark.django_db(transaction=True)
def test_market_reports_activity_and_distinguishes_probability_from_outcome():
    market = Question.objects.create(title="Событие", resolution_criteria="Правило")
    Question.objects.filter(pk=market.pk).update(created_at=timezone.now() - timedelta(days=2))
    trader = Trader.objects.create(name="Participant", pseudonym="Participant")
    first = services.buy(trader, market, "yes", 10)
    Trade.objects.filter(pk=first.pk).update(created_at=timezone.now() - timedelta(hours=25))
    second = services.buy(trader, market, "no", 10)
    _, results = invoke(("get_market", {"market_id": market.pk}))
    data = results[0].structuredContent["market"]
    assert data["participant_count"] == 1
    assert data["last_trade_at"] == second.created_at.isoformat()
    assert data["change_24h_percentage_points"] == round(100 * (second.prob_after - first.prob_after), 2)
    assert data["outcome"] is None
    services.resolve(market, "no")
    _, results = invoke(("get_market", {"market_id": market.pk}))
    data = results[0].structuredContent["market"]
    assert (data["status"], data["outcome"]) == ("resolved", "no")


@pytest.mark.django_db(transaction=True)
def test_new_market_does_not_invent_yesterday_estimate():
    market = Question.objects.create(title="Новый рынок")
    _, results = invoke(("get_market", {"market_id": market.pk}))
    data = results[0].structuredContent["market"]
    assert data["participant_count"] == 0
    assert data["last_trade_at"] is None
    assert data["change_24h_percentage_points"] is None


@pytest.mark.django_db(transaction=True)
def test_streamable_http_mcp_client():
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    market = Question.objects.create(title="HTTP market")

    async def run():
        server = build_server()
        app = server.streamable_http_app()
        transport = httpx.ASGITransport(app=app)
        async with server.session_manager.run(), httpx.AsyncClient(transport=transport) as http:
            url = "http://127.0.0.1:8765/mcp"
            async with streamable_http_client(url, http_client=http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool("get_market", {"market_id": market.pk})
                    assert result.structuredContent["market"]["title"] == market.title
                    history = await session.call_tool("get_market_history", {"market_id": market.pk})
                    assert history.structuredContent["market"]["points"][-1]["p"] == round(market.prob, 4)
                    movers = await session.call_tool("list_market_movers", {})
                    assert movers.structuredContent["markets"] == []
            response = await http.post(url, headers={"Origin": "https://example.invalid"}, json={})
            assert response.status_code == 403

    asyncio.run(run())


@pytest.mark.django_db(transaction=True)
def test_history_reuses_graph_and_only_returns_visible_options():
    root = Question.objects.create(title="Options")
    option = Question.objects.create(title="Visible option", parent=root)
    Question.objects.create(title="Hidden option", parent=root, hidden_at=timezone.now())
    group = Group.objects.create(name="Private", kind="chat")
    private = Question.objects.create(title="Private", group=group)
    trader = Trader.objects.create(name="Participant", pseudonym="Participant")
    trade = services.buy(trader, option, "yes", 10)
    _, results = invoke(
        ("get_market_history", {"market_id": root.pk, "period": "d"}),
        ("get_market_history", {"market_id": private.pk}),
        ("get_market_history", {"market_id": option.pk}),
        ("get_market_history", {"market_id": root.pk, "period": "bad"}),
    )
    result = results[0].structuredContent["market"]
    assert result["period"] == "d"
    assert [row["market_id"] for row in result["options"]] == [option.pk]
    assert result["options"][0]["points"][-1]["p"] == round(trade.prob_after, 4)
    assert all(set(point) == {"t", "p"} for point in result["options"][0]["points"])
    assert all(r.structuredContent == {"market": None} for r in results[1:3])
    assert results[3].isError


@pytest.mark.django_db(transaction=True)
def test_movers_rank_absolute_change_and_apply_public_activity_filters():
    group = Group.objects.create(name="Private", kind="chat")
    trader = Trader.objects.create(name="Participant", pseudonym="Participant")
    GroupMembership.objects.create(group=group, trader=trader, status="active")

    def traded(title, side, amount, **fields):
        market = Question.objects.create(title=title, **fields)
        services.buy(trader, market, side, amount)
        services.buy(trader, market, side, amount)
        return market

    up = traded("Up", "yes", 10, category="tech")
    down = traded("Down", "no", 40, category="tech")
    other = traded("Another category", "yes", 50, category="fun")
    private = traded("Private", "yes", 50, group=group, category="tech")
    hidden = traded("Hidden", "yes", 50, category="tech")
    expired = traded("Expired", "yes", 50, category="tech")
    old = traded("Old trades", "yes", 50, category="tech")
    Question.objects.filter(pk=hidden.pk).update(hidden_at=timezone.now())
    Question.objects.filter(pk=expired.pk).update(deadline=timezone.now() - timedelta(seconds=1))
    Trade.objects.filter(question=old).update(created_at=timezone.now() - timedelta(hours=25))
    root = Question.objects.create(title="Options", category="tech")
    option = traded("An option", "yes", 5, parent=root)
    hidden_option = traded("Hidden option", "yes", 10, parent=root)
    Question.objects.filter(pk=hidden_option.pk).update(hidden_at=timezone.now())
    earlier = services.buy(trader, up, "no", 10)
    Trade.objects.filter(pk=earlier.pk).update(created_at=timezone.now() - timedelta(hours=25))
    _, results = invoke(
        ("list_market_movers", {"category": "tech"}),
        ("list_market_movers", {"category": "tech", "min_trades": 3}),
        ("list_market_movers", {"limit": 1}),
    )
    rows = results[0].structuredContent["markets"]
    assert [row["market_id"] for row in rows] == [down.pk, up.pk, root.pk]
    assert rows[0]["change_24h_percentage_points"] < 0 < rows[1]["change_24h_percentage_points"]
    recent = list(up.trades.exclude(pk=earlier.pk))
    assert rows[1]["change_24h_percentage_points"] == round(
        100 * (recent[-1].prob_after - recent[0].prob_before), 2)
    assert rows[2]["option_id"] == option.pk
    assert all(row["trade_count_24h"] == 2 for row in rows)
    assert results[1].structuredContent["markets"] == []
    assert [row["market_id"] for row in results[2].structuredContent["markets"]] == [other.pk]


@pytest.mark.django_db(transaction=True)
def test_deadlines_separate_open_markets_from_awaiting_resolution():
    now = timezone.now()
    closes = Question.objects.create(title="Closing", category="study",
                                    deadline=now + timedelta(hours=2), resolves_at=now + timedelta(days=2))
    overdue = Question.objects.create(title="Deadline passed", category="study",
                                      deadline=now - timedelta(hours=2))
    closed = Question.objects.create(title="Closed", category="study", status=Question.Status.CLOSED,
                                     resolves_at=now - timedelta(days=1))
    Question.objects.create(title="Far", category="study", deadline=now + timedelta(days=3))
    Question.objects.create(title="Other category", category="fun", deadline=closes.deadline)
    Question.objects.create(title="Hidden", category="study", deadline=closes.deadline, hidden_at=now)
    group = Group.objects.create(name="Private", kind="chat")
    Question.objects.create(title="Private", group=group, category="study", deadline=closes.deadline)
    Question.objects.create(title="Settled", category="study", status=Question.Status.RESOLVED)
    _, results = invoke(("list_market_deadlines", {"category": "study", "hours": 3}),
                        ("list_market_deadlines", {"hours": 169}))
    data = results[0].structuredContent
    assert [row["market_id"] for row in data["closing_soon"]] == [closes.pk]
    assert data["closing_soon"][0]["closes_at"] == closes.deadline.isoformat()
    assert data["closing_soon"][0]["resolves_at"] == closes.resolves_at.isoformat()
    assert [row["market_id"] for row in data["awaiting_resolution"]] == [closed.pk, overdue.pk]
    assert results[1].isError


@pytest.mark.django_db(transaction=True)
def test_recent_activity_deduplicates_participants_across_options():
    root = Question.objects.create(title="Options")
    yes = Question.objects.create(title="A", parent=root)
    no = Question.objects.create(title="B", parent=root)
    hidden = Question.objects.create(title="Hidden option", parent=root)
    trader = Trader.objects.create(name="Active trader")
    earlier = Trader.objects.create(name="Earlier trader")
    old_trade = services.buy(earlier, yes, "yes", 10)
    Trade.objects.filter(pk=old_trade.pk).update(created_at=timezone.now() - timedelta(hours=25))
    last_move = services.buy(trader, yes, "no", 10)
    services.buy(trader, no, "yes", 10)
    services.buy(earlier, hidden, "yes", 10)
    Question.objects.filter(pk=hidden.pk).update(hidden_at=timezone.now())
    _, results = invoke(("get_market", {"market_id": root.pk}))
    data = results[0].structuredContent["market"]
    assert data["trade_count_24h"] == 2
    assert data["active_participant_count_24h"] == 1
    assert data["participant_count"] == 2
    assert [row["market_id"] for row in data["options"]] == [yes.pk, no.pk]
    assert data["options"][0]["last_price_move_at"] == last_move.created_at.isoformat()


@pytest.mark.django_db(transaction=True)
def test_related_can_find_resolved_market_but_not_private_or_hidden():
    title = "Перенесут ли экзамен по программированию"
    done = Question.objects.create(title=title, status=Question.Status.RESOLVED)
    group = Group.objects.create(name="Private", kind="chat")
    Question.objects.create(title=title, group=group)
    Question.objects.create(title=title, hidden_at=timezone.now())
    Question.objects.create(title="Выход игры")
    _, results = invoke(("find_related_markets", {"query": title}))
    assert [row["market_id"] for row in results[0].structuredContent["markets"]] == [done.pk]


@pytest.mark.django_db(transaction=True)
def test_surprises_use_winning_side_price_at_deadline():
    now = timezone.now()
    trader = Trader.objects.create(name="Trader")
    market = Question.objects.create(title="Unexpected NO")
    first = services.buy(trader, market, "yes", 20)
    second = services.buy(trader, market, "yes", 20)
    Trade.objects.filter(pk__in=[first.pk, second.pk]).update(created_at=now-timedelta(hours=2))
    services.buy(trader, market, "no", 100)
    services.resolve(market, "no")
    Question.objects.filter(pk=market.pk).update(deadline=now-timedelta(hours=1))
    _, results = invoke(("list_surprising_resolutions", {}))
    [entry] = results[0].structuredContent["markets"]
    assert entry["outcome"] == "no"
    assert entry["winning_probability_at_close"] == round(1 - second.prob_after, 6)
    assert (entry["trade_count_at_close"], entry["participant_count_at_close"]) == (2, 1)


@pytest.mark.django_db(transaction=True)
def test_compare_uses_same_cutoff_and_hides_non_public_ids():
    now = timezone.now()
    trader = Trader.objects.create(name="Trader")
    market = Question.objects.create(title="Older")
    Question.objects.filter(pk=market.pk).update(created_at=now-timedelta(days=2))
    early = services.buy(trader, market, "yes", 20)
    Trade.objects.filter(pk=early.pk).update(created_at=now-timedelta(days=1))
    services.buy(trader, market, "no", 20)
    young = Question.objects.create(title="Newer")
    hidden = Question.objects.create(title="Hidden", hidden_at=now)
    ids = [market.pk, young.pk, hidden.pk]
    _, results = invoke(("compare_markets", {"market_ids": ids, "as_of": (now-timedelta(hours=1)).isoformat()}),
                        ("compare_markets", {"market_ids": ids, "as_of": "2020-01-01T12:00:00"}),
                        ("compare_markets", {"market_ids": ids, "as_of": (now+timedelta(days=1)).isoformat()}))
    first, second, third = results[0].structuredContent["markets"]
    assert first["market"]["probability_yes"] == round(early.prob_after, 6)
    assert first["market"]["trade_count"] == 1
    assert second["market"]["probability_yes"] is None
    assert third["market"] is None
    assert results[1].isError and results[2].isError


def test_weekly_brief_is_discoverable_as_mcp_prompt():
    async def run():
        server = build_server()
        async with create_connected_server_and_client_session(
            server, read_timeout_seconds=timedelta(seconds=5)
        ) as client:
            prompts = await client.list_prompts()
            assert [prompt.name for prompt in prompts.prompts] == ["weekly_market_brief"]
            brief = await client.get_prompt("weekly_market_brief")
            assert brief.messages[0].role == "user"
            text = brief.messages[0].content.text
            for tool in ("list_surprising_resolutions", "list_market_movers", "get_market",
                         "get_market_history"):
                assert tool in text
            assert "24 часа" in text and "7 дней" in text
            assert "resolution_source_url" in text
    asyncio.run(run())


@pytest.mark.django_db(transaction=True)
def test_feed_calibration_uses_one_predeadline_price_and_excludes_private_markets():
    now = timezone.now()
    trader = Trader.objects.create(name="Trader")
    market = Question.objects.create(title="Binary", category="study")
    services.buy(trader, market, "yes", 10)
    latest = services.buy(trader, market, "yes", 20)
    services.resolve(market, "yes")
    Question.objects.filter(pk=market.pk).update(deadline=latest.created_at)
    group = Group.objects.create(name="Private", kind="chat")
    private = Question.objects.create(title="Private", category="study")
    trade = services.buy(trader, private, "no", 20)
    services.resolve(private, "no")
    Question.objects.filter(pk=private.pk).update(group=group, deadline=trade.created_at)
    _, results = invoke(("get_feed_calibration", {"category": "study"}),
                        ("list_recent_resolutions", {"category": "study"}),
                        ("get_feed_calibration", {"category": "tech"}))
    result = results[0].structuredContent
    assert result["market_count"] == 1
    assert result["brier_score"] == round((1 - latest.prob_after) ** 2, 6)
    assert sum(bucket["yes_count"] for bucket in result["buckets"]) == 1
    assert [row["market_id"] for row in results[1].structuredContent["markets"]] == [market.pk]
    assert results[2].structuredContent["brier_score"] is None


@pytest.mark.django_db(transaction=True)
def test_market_distinguishes_proposed_and_final_outcome():
    until = timezone.now() + timedelta(hours=4)
    market = Question.objects.create(title="Pending", status=Question.Status.CLOSED,
                                     resolution_state=Question.Resolution.PENDING,
                                     proposed_outcome="yes", dispute_until=until)
    _, results = invoke(("get_market", {"market_id": market.pk}))
    data = results[0].structuredContent["market"]
    assert data["proposed_outcome"] == "yes" and data["outcome"] is None
    assert data["dispute_until"] == until.isoformat()
