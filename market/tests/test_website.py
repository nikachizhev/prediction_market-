import pytest
from django.contrib.auth import get_user_model
from django.test import Client


@pytest.mark.django_db
def test_website_session_requires_login_and_csrf():
    client = Client(enforce_csrf_checks=True)
    headers = {"X-Market-Client": "web"}
    assert client.get("/web/market/123")["Location"].startswith("/login/?next=")
    assert client.get("/api/me", headers=headers).status_code == 401

    user = get_user_model().objects.create_user(username="browser")
    client.force_login(user)
    assert client.post("/api/session", headers=headers).status_code == 403
    client.get("/web/")
    token = client.cookies["csrftoken"].value
    response = client.post("/api/session", headers={**headers, "X-CSRFToken": token})
    assert response.status_code == 200
    assert client.get("/api/markets", headers=headers).status_code == 200
