"""Run explicitly against a built Mini App and pytest's isolated live Django server."""
import re
from datetime import timedelta
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from playwright.sync_api import expect, sync_playwright

from market import services
from market.models import LedgerEntry, Question, Trader


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("outcome", ["yes", "no"])
def test_browser_market_lifecycle(live_server, settings, client, outcome):
    settings.LEGACY_SITE_ENABLED = False
    settings.ROOT_URLCONF = "market.tests.urls_legacy_off"
    password = uuid4().hex
    creator = get_user_model().objects.create_user(username="creator")
    player = get_user_model().objects.create_user(username="player", password=password)
    trader = Trader.objects.create(user=player, name="Player", pseudonym="Player", onboarded_at=timezone.now())
    client.force_login(creator)
    now = timezone.now()
    with patch("market.telegram.send"):
        response = client.post("/api/markets", {
            "title": "Will the release ship on Friday?", "criteria": "Release log", "category": "study",
            "closes_at": (now + timedelta(days=2)).isoformat(),
            "resolves_at": (now + timedelta(days=3)).isoformat(),
        }, content_type="application/json", headers={"X-Market-Client": "web"})
    assert response.status_code == 200, response.content
    market = Question.objects.get(pk=response.json()["market"]["id"])
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_default_timeout(10000)
        page.route("https://**/*", lambda route: route.abort())
        try:
            page.goto(f"{live_server.url}/web/market/{market.pk}")
            page.locator('[name="username"]').fill(player.username)
            page.locator('[name="password"]').fill(password)
            page.get_by_role("button", name="Войти").click()
            expect(page.get_by_role("heading", name=market.title)).to_be_visible()
            page.get_by_role("button", name=re.compile("^ДА ·")).first.click()
            with page.expect_response(f"**/api/markets/{market.pk}/buy") as purchase:
                page.get_by_role("button", name=re.compile("^Прогноз ДА на")).click()
            assert purchase.value.ok, purchase.value.text()
        except Exception:
            Path("reports").mkdir(exist_ok=True)
            page.screenshot(path="reports/lifecycle-failure.png")
            raise
        finally:
            browser.close()

    trade = trader.trades.get(question=market)
    assert trade.side == "yes" and trade.shares > 0
    trader.refresh_from_db()
    before = trader.balance
    payout = trade.shares.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    market = services.close_betting(market)
    market = services.propose_resolution(market.creator, market, outcome)
    with patch("django.utils.timezone.now", return_value=market.dispute_until + timedelta(seconds=1)):
        services.finalize_resolution(market)
        with pytest.raises(services.MarketError):
            services.finalize_resolution(market)
    trader.refresh_from_db()
    payments = trader.ledger.filter(question=market, kind=LedgerEntry.Kind.PAYOUT)
    if outcome == "yes":
        assert trader.balance == before + payout
        assert payments.get().amount == payout
    else:
        assert trader.balance == before
        assert not payments.exists()
    client.force_login(player)
    profile = client.get("/api/me", headers={"X-Market-Client": "web"})
    assert Decimal(profile.json()["balance"]) == trader.balance
