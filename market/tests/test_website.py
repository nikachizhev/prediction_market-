import pytest
from django.contrib.auth import get_user_model
from django.test import Client


@pytest.mark.django_db
@pytest.mark.parametrize("legacy", [False, True])
def test_website_session_requires_login_and_csrf(settings, tmp_path, legacy):
    settings.LEGACY_SITE_ENABLED = legacy
    if not legacy:
        settings.ROOT_URLCONF = "market.tests.urls_legacy_off"
    settings.MINIAPP_DIST = tmp_path
    (tmp_path / "index.html").write_text("<div id=root></div>")
    client = Client(enforce_csrf_checks=True)
    headers = {"X-Market-Client": "web"}
    target = "/web/market/123"
    login = client.get(target)["Location"]
    assert login == "/web/login/?next=" + target
    assert client.get(login).status_code == 200
    assert client.get("/api/me", headers=headers).status_code == 401

    credentials = {"username": "browser", "password": "test-browser-login"}
    get_user_model().objects.create_user(**credentials)
    response = client.post(login, {
        **credentials, "csrfmiddlewaretoken": client.cookies["csrftoken"].value, "next": target,
    })
    assert response["Location"] == target
    assert client.get(target).status_code == 200
    assert client.post("/api/session", headers=headers).status_code == 403
    assert client.get("/web/").status_code == 200
    token = client.cookies["csrftoken"].value
    response = client.post("/api/session", headers={**headers, "X-CSRFToken": token})
    assert response.status_code == 200
    assert client.get("/api/markets", headers=headers).status_code == 200


@pytest.mark.parametrize("query", ["sort=new", "sort=archive&category=games&q=C%2B%2B+2026"])
def test_web_redirect_preserves_feed_filters(client, query):
    response = client.get(f"/web?{query}")
    assert response.status_code == 302
    assert response.url == f"/web/?{query}"
