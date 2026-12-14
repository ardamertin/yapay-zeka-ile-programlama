"""Görünen ad güncelleme: PATCH /api/v1/users/{id}/profile (ağ erişimi yok)."""
import pytest

from backend import main
from backend.core.security import DISPLAY_NAME_LENGTH_RULE, DISPLAY_NAME_RULE
from backend.services.portfolio_db import PortfolioError
from backend.tests.test_api import NO_AUTH, PW, TOO_MANY, client, signup  # noqa: F401 — fixture yeniden kullanımı


def test_service_sets_display_name_and_keeps_username():
    svc = main.create_portfolio_service("sqlite://")
    uid = svc.create_user("profilci", password=PW)["id"]
    user = svc.set_display_name(uid, "  Çağrı Şahin  ")
    assert user["display_name"] == "Çağrı Şahin" and user["username"] == "profilci"


@pytest.mark.parametrize("value, message", [
    ("", DISPLAY_NAME_LENGTH_RULE), ("   ", DISPLAY_NAME_LENGTH_RULE), ("x" * 101, DISPLAY_NAME_LENGTH_RULE),
    (None, DISPLAY_NAME_LENGTH_RULE), ("<script>", DISPLAY_NAME_RULE), ("a\"b", DISPLAY_NAME_RULE), ("a\nb", DISPLAY_NAME_RULE),
])
def test_service_rejects_invalid_names(value, message):
    svc = main.create_portfolio_service("sqlite://")
    uid = svc.create_user("kuralci", password=PW)["id"]
    with pytest.raises(PortfolioError) as exc:
        svc.set_display_name(uid, value)
    assert exc.value.status_code == 422 and exc.value.message == message


def test_owner_updates_display_name(client):
    uid, auth = signup(client, "adci")
    r = client.patch(f"/api/v1/users/{uid}/profile", json={"display_name": "Yeni Ad"}, headers=auth)
    assert r.status_code == 200, r.json()
    assert r.json()["message"] == "Görünen adınız güncellendi."
    assert r.json()["user"]["display_name"] == "Yeni Ad" and r.json()["user"]["username"] == "adci"
    row = next(u for u in client.get("/api/v1/users").json() if u["id"] == uid)
    assert row["display_name"] == "Yeni Ad"


def test_username_cannot_be_changed_via_profile(client):
    uid, auth = signup(client, "sabitad")
    r = client.patch(f"/api/v1/users/{uid}/profile", json={"display_name": "Ad", "username": "baska"}, headers=auth)
    assert r.status_code == 200 and r.json()["user"]["username"] == "sabitad"


def test_only_owner_can_update(client):
    uid, _ = signup(client, "hedef")
    _, other = signup(client, "saldirgan")
    r = client.patch(f"/api/v1/users/{uid}/profile", json={"display_name": "Ele geçti"}, headers=other)
    assert r.status_code == 403 and r.json()["detail"] == main.OWNER_ONLY
    r = client.patch(f"/api/v1/users/{uid}/profile", json={"display_name": "Ele geçti"}, headers=NO_AUTH)
    assert r.status_code == 401


def test_invalid_name_returns_turkish_422(client):
    uid, auth = signup(client, "bozukad")
    r = client.patch(f"/api/v1/users/{uid}/profile", json={"display_name": "<img onerror=x>"}, headers=auth)
    assert r.status_code == 422 and r.json()["detail"] == DISPLAY_NAME_RULE
    r = client.patch(f"/api/v1/users/{uid}/profile", json={"display_name": "  "}, headers=auth)
    assert r.status_code == 422 and r.json()["detail"] == DISPLAY_NAME_LENGTH_RULE


def test_profile_updates_use_trade_rate_bucket(client, monkeypatch):
    uid, auth = signup(client, "hizli")
    limit = main.settings.rate_limit_trade
    codes = [client.patch(f"/api/v1/users/{uid}/profile", json={"display_name": f"Ad {i}"}, headers=auth).status_code
             for i in range(limit + 1)]
    assert codes[:limit] == [200] * limit and codes[-1] == 429
    r = client.patch(f"/api/v1/users/{uid}/profile", json={"display_name": "Son"}, headers=auth)
    assert r.status_code == 429 and r.json()["detail"] == TOO_MANY
