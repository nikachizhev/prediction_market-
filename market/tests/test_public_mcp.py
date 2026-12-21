import asyncio
from datetime import timedelta

import pytest
from django.utils import timezone

pytest.importorskip("mcp")

from mcp.shared.memory import create_connected_server_and_client_session

from market import services
from market.models import Group, Question, Trade, Trader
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
    assert {tool.name for tool in tools} == {"search_markets", "get_market"}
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
            response = await http.post(url, headers={"Origin": "https://example.invalid"}, json={})
            assert response.status_code == 403

    asyncio.run(run())
