"""Gerçek istemci IP'si: X-Forwarded-For sahteciliği hız sınırını atlatamaz, farklı istemciler tek IP'ye toplanmaz."""
import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.core.rate_limit import resolve_client_ip
from backend.tests.test_api import NO_AUTH, PW, TOO_MANY, client, signup  # noqa: F401 (fikstür)

PEER = "10.20.0.5"  # platformun iç yük dengeleyicisi


@pytest.mark.parametrize("forwarded, hops, expected", [
    (["81.214.10.7"], 1, "81.214.10.7"),                              # vekilin eklediği tek değer
    (["1.1.1.1, 81.214.10.7"], 1, "81.214.10.7"),                    # istemcinin yazdığı sol taraf yok sayılır
    (["8.8.8.8, 1.1.1.1, 81.214.10.7, 10.1.2.3"], 1, "81.214.10.7"),  # sağdaki iç ağ atlamaları atlanır
    (["10.9.9.9, 81.214.10.7, 100.64.0.9, 127.0.0.1"], 1, "81.214.10.7"),  # CGNAT ve döngü adresi de iç sayılır
    (["1.1.1.1", "81.214.10.7"], 1, "81.214.10.7"),                  # birden çok başlık birleşir; sonuncusu sağdadır
    (["81.214.10.7:51234"], 1, "81.214.10.7"),                       # bağlantı noktası atılır
    (["[2a02:ff0::1]:443"], 1, "2a02:ff0::1"),
    (["1.1.1.1, 81.214.10.7, 85.105.3.2"], 2, "81.214.10.7"),      # iki vekil (ör. CDN + platform)
    (["81.214.10.7"], 2, "81.214.10.7"),                              # beklenenden az atlama: istemciye en yakın
    (["sahte-deger, 81.214.10.7"], 1, "81.214.10.7"),                # soldaki bozuk değer önemsiz
    (["81.214.10.7, bozuk"], 1, PEER),                                # vekilin yazdığı bölüm bozuksa bağlantı adresi
    (["10.1.1.1, 10.2.2.2"], 1, "10.2.2.2"),                          # yalnız iç adresler: en sağdaki (vekilin yazdığı)
    (["1.1.1.1, 81.214.10.7"], 0, PEER),                              # 0: başlık tamamen yok sayılır
    ([], 1, PEER),
])
def test_resolve_client_ip(forwarded, hops, expected):
    assert resolve_client_ip(PEER, forwarded, hops) == expected


def login(c, username, real_ip, spoofed=None):
    xff = f"{spoofed}, {real_ip}" if spoofed else real_ip  # vekil gerçek adresi sağa ekler
    return c.post("/api/v1/auth/login", json={"username": username, "password": PW},
                  headers={**NO_AUTH, "X-Forwarded-For": xff})


def test_spoofed_forwarded_for_cannot_bypass_login_limit(client):
    signup(client, "sahte_ip")
    codes = [login(client, "sahte_ip", "81.214.10.7", spoofed=f"85.105.3.{i}").status_code for i in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429
    r = login(client, "sahte_ip", "81.214.10.7", spoofed="9.9.9.9")
    assert r.status_code == 429 and r.json()["detail"] == TOO_MANY


def test_different_clients_behind_same_proxy_get_separate_limits(client):
    """Tüm kullanıcılar tek IP gibi görünürse hız sınırı herkese vurur: aynı vekil arkasındaki iki istemci ayrı sayılır."""
    signup(client, "iki_istemci")
    proxy = TestClient(main.app, client=(PEER, 40000))
    assert [login(proxy, "iki_istemci", "81.214.10.7").status_code for _ in range(11)][-1] == 429
    other = login(proxy, "iki_istemci", "85.105.3.20")
    assert other.status_code == 200 and other.headers["x-ratelimit-remaining"] == "9"


def test_security_log_uses_resolved_ip(client, monkeypatch):
    seen = []

    def record(username, password, ip=None):
        seen.append(ip)
        raise main.PortfolioError("Kullanıcı adı veya şifre hatalı.", 401)

    monkeypatch.setattr(main.app.state.portfolio, "authenticate", record)
    assert login(client, "kayit_ip", "81.214.10.7", spoofed="1.1.1.1").status_code == 401
    assert seen == ["81.214.10.7"]
