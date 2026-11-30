"""Public demo: anyone can sign in as the Guest and use the whole app."""

from app import config


def _guest(client):
    r = client.post("/auth/demo")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user"]["name"] == "Guest" and "password_hash" not in body["user"]
    return {"Authorization": f"Bearer {body['access_token']}"}


def test_health_advertises_demo_login(client):
    assert client.get("/health").json()["demo_login"] is True


def test_guest_can_use_the_whole_app(client):
    h = _guest(client)
    assert len(client.get("/elevators", headers=h).json()) > 0
    r = client.post("/chatbot/query", json={"message": "Why is the demo lift rope at risk?"}, headers=h)
    assert r.status_code == 200 and r.json()["answer"]
    r = client.post("/components/elv-01-sheave/maintenance", json={"kind": "inspection"}, headers=h)
    assert r.status_code < 400, r.text
    assert client.post("/simulator/toggle-mode", json={"mode": "batch"}, headers=h).status_code == 200


def test_guest_cannot_manage_users(client):
    h = _guest(client)
    assert client.get("/auth/users", headers=h).status_code == 403
    r = client.post("/auth/users", json={"email": "a@b.co", "name": "A", "password": "longenough1"}, headers=h)
    assert r.status_code == 403


def test_demo_login_can_be_switched_off(client, monkeypatch):
    monkeypatch.setenv("DEMO_LOGIN_ENABLED", "false")
    config.get_settings.cache_clear()
    try:
        assert client.post("/auth/demo").status_code == 404
    finally:
        config.get_settings.cache_clear()
