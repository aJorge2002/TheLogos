"""Phone access: The Logos on other devices on the home network, behind a passcode.

Off by default. When on, the server listens on the home network, only this computer's own
private addresses are accepted as hosts, and every request that does not come from this
computer needs the passcode (asked once, then remembered by a cookie).
"""

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import AppConfig
from backend.nous import ProviderRegistry
from backend.phone import PhoneGate, is_private_lan, lan_addresses
from backend.tests.conftest import FakeProvider

PC = "192.168.1.23"
PHONE = ("192.168.1.50", 50123)
PASSCODE = "48213977"


@pytest.fixture
def phone_app(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.app.lan_addresses", lambda: [PC])
    PhoneGate.failures.clear()
    config = AppConfig(data_dir=tmp_path / "data", frontend_dist=None, phone_access=True, phone_passcode=PASSCODE)
    return create_app(config, ProviderRegistry([FakeProvider()]))


def phone(app, **kwargs):
    return TestClient(app, base_url=f"http://{PC}:8000", client=PHONE, follow_redirects=False, **kwargs)


def log_in(client, passcode=PASSCODE):
    return client.post("/phone-login", data={"passcode": passcode}, headers={"Origin": f"http://{PC}:8000"})


def test_config_reads_phone_access_from_the_environment():
    config = AppConfig.from_env({"LOGOS_PHONE_ACCESS": "1", "LOGOS_PHONE_PASSCODE": PASSCODE})
    assert config.phone_access and config.phone_passcode == PASSCODE
    assert not AppConfig.from_env({}).phone_access
    assert PASSCODE not in repr(config)


def test_phone_access_needs_a_real_passcode():
    with pytest.raises(ValueError, match="passcode"):
        AppConfig.from_env({"LOGOS_PHONE_ACCESS": "1"})
    with pytest.raises(ValueError, match="passcode"):
        AppConfig.from_env({"LOGOS_PHONE_ACCESS": "1", "LOGOS_PHONE_PASSCODE": "1234"})


def test_only_private_home_network_addresses_count():
    assert is_private_lan("192.168.1.23") and is_private_lan("10.0.0.5") and is_private_lan("172.20.1.1")
    assert not is_private_lan("127.0.0.1") and not is_private_lan("8.8.8.8") and not is_private_lan("169.254.3.3")
    assert all(is_private_lan(a) for a in lan_addresses())


def test_a_phone_without_the_passcode_gets_the_login_page(phone_app):
    with phone(phone_app) as client:
        page = client.get("/")
        assert page.status_code == 303 and page.headers["location"] == "/phone-login"
        api = client.get("/api/conversations")
        assert api.status_code == 401 and api.json()["detail"]
        login = client.get("/phone-login")
        assert login.status_code == 200 and 'type="password"' in login.text


def test_the_right_passcode_lets_the_phone_in_and_is_remembered(phone_app):
    with phone(phone_app) as client:
        response = log_in(client)
        assert response.status_code == 303 and response.headers["location"] == "/"
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie and PASSCODE not in cookie
        assert client.get("/api/conversations").status_code == 200


def test_a_wrong_passcode_is_refused_and_repeated_guesses_lock_out(phone_app):
    with phone(phone_app) as client:
        for _ in range(5):
            assert log_in(client, "00000000").status_code == 401
        assert log_in(client).status_code == 429  # even the right one, until the lockout ends
        assert client.get("/api/conversations").status_code == 401


def test_this_computer_needs_no_passcode(phone_app):
    with TestClient(phone_app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)) as client:
        assert client.get("/api/conversations").status_code == 200


def test_unknown_host_names_are_still_refused(phone_app):
    with TestClient(phone_app, base_url="http://evil.example:8000", client=PHONE, follow_redirects=False) as client:
        assert client.get("/api/conversations").status_code == 400


def test_other_websites_still_cannot_act_for_a_logged_in_phone(phone_app):
    with phone(phone_app) as client:
        log_in(client)
        response = client.post("/api/conversations", json={}, headers={"Origin": "http://evil.example"})
        assert response.status_code == 403


def test_without_phone_access_nothing_changes(client):
    assert client.get("/phone-login").status_code in (404, 405)
