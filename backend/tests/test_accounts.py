from http.server import BaseHTTPRequestHandler

import json
from io import BytesIO

import pytest

import accounts


def test_password_round_trip():
    stored = accounts.hash_password("bark-bark-bark")
    assert accounts.verify_password("bark-bark-bark", stored)
    assert not accounts.verify_password("bark-bark-bar", stored)
    assert not accounts.verify_password("bark-bark-bark", "not-a-hash")


def test_display_name_rules():
    assert accounts._clean_name("  Good   Boy ") == "Good Boy"
    with pytest.raises(accounts.AccountError):
        accounts._clean_name("A")
    with pytest.raises(accounts.AccountError):
        accounts._clean_name("x" * 25)


class _FakeHandler(BaseHTTPRequestHandler):
    def __init__(self, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.headers = {"Cookie": "", "Content-Length": str(len(raw))}
        self.rfile = BytesIO(raw)
        self.sent = None

    def _send_json(self, status, body, headers=None):
        self.sent = (status, body, headers or {})


def test_login_without_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    handler = _FakeHandler({"email": "ada@example.com", "password": "bark-bark"})
    accounts.handle(handler, "login")
    status, body, _headers = handler.sent
    assert status == 503
    assert "Postgres" in body["error"]


def _oauth_user(**overrides):
    user = {
        "id": "00000000-0000-0000-0000-000000000001",
        "email": "pup@example.com",
        "email_confirmed_at": "2026-12-01T00:00:00Z",
        "app_metadata": {"provider": "google", "providers": ["google"]},
        "user_metadata": {"full_name": "Good  Boy"},
    }
    return {**user, **overrides}


@pytest.mark.parametrize(
    "user, status",
    [
        (_oauth_user(app_metadata={"provider": "email", "providers": ["email"]}), 403),
        (_oauth_user(email_confirmed_at=None), 403),
        (_oauth_user(email=None), 403),
    ],
)
def test_oauth_rejects_before_touching_the_db(user, status):
    with pytest.raises(accounts.AccountError) as err:
        accounts.oauth_login({"accessToken": "t"}, fetch_user=lambda _: user)
    assert err.value.status == status


def test_oauth_needs_a_token():
    with pytest.raises(accounts.AccountError) as err:
        accounts.oauth_login({}, fetch_user=lambda _: _oauth_user())
    assert err.value.status == 400


def test_oauth_names():
    assert accounts._oauth_name(_oauth_user()) == "Good Boy"
    assert accounts._oauth_name(_oauth_user(user_metadata={})) == "pup"
    assert accounts._oauth_name(_oauth_user(user_metadata={"name": "x" * 40})) == "x" * 24
    assert accounts._oauth_name(_oauth_user(email="a@b.co", user_metadata={})).startswith("Player ")
    assert not accounts.verify_password("oauth", accounts.NO_PASSWORD)


def test_names_and_new_emails_are_checked_for_profanity():
    with pytest.raises(accounts.AccountError):
        accounts._clean_name("Big Sh1t")
    assert accounts._clean_name("Cassandra") == "Cassandra"
    with pytest.raises(accounts.AccountError):
        accounts._clean_new_email("fuck.you@example.com")
    assert accounts._clean_email("fuck.you@example.com")  # existing accounts can still sign in
    assert accounts._oauth_name(_oauth_user(user_metadata={"full_name": "F U C K"})).startswith("Player ")


def test_is_admin(monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", " Boss@Example.com, other@example.com ")
    assert accounts.is_admin("boss@example.com")
    assert not accounts.is_admin("player@example.com")
    monkeypatch.delenv("ADMIN_EMAILS")
    assert not accounts.is_admin("boss@example.com")
