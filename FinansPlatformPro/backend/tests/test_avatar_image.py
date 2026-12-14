import base64
import io

import pytest
from PIL import Image

from backend.services import avatar_image as av
from backend.services.avatar_image import AvatarImageError, sanitize_avatar_image
from backend.tests.test_api import NO_AUTH, client, signup  # noqa: F401 — fixture yeniden kullanımı


def make_image(fmt: str, size=(64, 48), mode="RGB", exif: bytes | None = None) -> bytes:
    img = Image.new(mode, size, (200, 30, 60) if mode == "RGB" else (200, 30, 60, 128))
    buf = io.BytesIO()
    kwargs = {"exif": exif} if exif else {}
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


def data_uri(mime: str, raw: bytes) -> str:
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


def decode_output(uri: str) -> Image.Image:
    assert uri.startswith("data:image/webp;base64,")
    raw = base64.b64decode(uri.split(",", 1)[1])
    assert len(raw) <= av.MAX_OUTPUT_BYTES
    return Image.open(io.BytesIO(raw))


# ------------------------------------------------------------------ saf doğrulama
@pytest.mark.parametrize("fmt,mime", [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")])
def test_valid_small_images_are_reencoded_to_256_webp(fmt, mime):
    out = decode_output(sanitize_avatar_image(data_uri(mime, make_image(fmt))))
    assert out.format == "WEBP" and out.size == (256, 256)


def test_png_with_alpha_is_accepted():
    out = decode_output(sanitize_avatar_image(data_uri("image/png", make_image("PNG", mode="RGBA"))))
    assert out.size == (256, 256)


def test_exif_metadata_is_stripped():
    exif = Image.Exif()
    exif[0x010F] = "GizliKameraMarkasi"  # Make
    exif[0x8825] = {2: (41.0, 0.0, 0.0)}  # GPS bilgisi
    raw = make_image("JPEG", exif=exif.tobytes())
    assert b"GizliKameraMarkasi" in raw
    uri = sanitize_avatar_image(data_uri("image/jpeg", raw))
    out_raw = base64.b64decode(uri.split(",", 1)[1])
    assert b"GizliKameraMarkasi" not in out_raw and b"Exif" not in out_raw
    assert not decode_output(uri).getexif()


def test_svg_is_rejected():
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    for uri in (data_uri("image/svg+xml", svg), "data:image/svg+xml;utf8,<svg onload=alert(1)>", data_uri("image/png", svg)):
        with pytest.raises(AvatarImageError):
            sanitize_avatar_image(uri)


@pytest.mark.parametrize("value", [None, 42, "", "merhaba", "data:image/gif;base64,R0lGODlhAQABAAAAACw=",
                                   "data:text/html;base64,PHNjcmlwdD4=", "https://ornek.com/foto.png"])
def test_unsupported_inputs_are_rejected(value):
    with pytest.raises(AvatarImageError) as exc:
        sanitize_avatar_image(value)
    assert exc.value.message == av.UNSUPPORTED


@pytest.mark.parametrize("payload", ["data:image/png;base64,@@@@", "data:image/png;base64,abc", "data:image/jpeg;base64,===="])
def test_broken_base64_is_rejected(payload):
    with pytest.raises(AvatarImageError):
        sanitize_avatar_image(payload)


def test_fake_extension_is_rejected():
    # Beyan PNG, içerik JPEG; ya da beyan JPEG, içerik rastgele bayt
    with pytest.raises(AvatarImageError) as exc:
        sanitize_avatar_image(data_uri("image/png", make_image("JPEG")))
    assert exc.value.message == av.UNREADABLE
    with pytest.raises(AvatarImageError):
        sanitize_avatar_image(data_uri("image/jpeg", b"\xff\xd8\xff" + b"bu bir jpeg degil" * 20))


def test_truncated_image_is_rejected():
    raw = make_image("PNG", size=(200, 200))
    with pytest.raises(AvatarImageError):
        sanitize_avatar_image(data_uri("image/png", raw[: len(raw) // 2]))


def test_oversized_dimensions_are_rejected():
    with pytest.raises(AvatarImageError) as exc:
        sanitize_avatar_image(data_uri("image/png", make_image("PNG", size=(513, 40))))
    assert exc.value.message == av.TOO_LARGE
    assert sanitize_avatar_image(data_uri("image/png", make_image("PNG", size=(512, 512))))


def test_error_messages_do_not_leak_internals():
    for message in (av.UNSUPPORTED, av.UNREADABLE, av.TOO_LARGE, av.NOT_COMPRESSIBLE):
        assert "PIL" not in message and "Traceback" not in message and "base64" not in message


# ------------------------------------------------------------------ uç noktalar
def _png_uri():
    return data_uri("image/png", make_image("PNG"))


def test_upload_get_and_delete_flow(client):
    uid, auth = signup(client, "fotolu")
    r = client.put(f"/api/v1/users/{uid}/avatar-image", json={"image": _png_uri()}, headers=auth)
    assert r.status_code == 200, r.json()
    assert r.json()["message"] == "Profil fotoğrafınız kaydedildi."
    stored = r.json()["user"]["avatar_image"]
    assert decode_output(stored).size == (256, 256)

    # Başka bir üye lig görünümü için görseli ayrı uçtan okuyabilir
    other_id, other_auth = signup(client, "ligci")
    got = client.get(f"/api/v1/users/{uid}/avatar-image", headers=other_auth).json()
    assert got == {"user_id": uid, "image": stored}

    # Liste yanıtları şişmez: yalnızca bayrak döner
    users = client.get("/api/v1/users").json()
    row = next(u for u in users if u["id"] == uid)
    assert row["has_avatar_image"] is True and "avatar_image" not in row

    # Girişte kendi profil yanıtında görsel bulunur
    login = client.post("/api/v1/auth/login", json={"username": "fotolu", "password": "Yildiz7Kule"}, headers=NO_AUTH)
    assert login.json()["user"]["avatar_image"] == stored

    d = client.delete(f"/api/v1/users/{uid}/avatar-image", headers=auth)
    assert d.status_code == 200 and d.json()["message"] == "Profil fotoğrafınız kaldırıldı."
    assert d.json()["user"]["avatar_image"] is None and d.json()["user"]["has_avatar_image"] is False
    assert client.get(f"/api/v1/users/{uid}/avatar-image", headers=other_auth).json()["image"] is None


def test_leaderboard_carries_only_flag(client, monkeypatch):
    uid, auth = signup(client, "lider")
    client.put(f"/api/v1/users/{uid}/avatar-image", json={"image": _png_uri()}, headers=auth)
    rows = client.get("/api/v1/leaderboard").json()["rankings"]
    row = next(r for r in rows if r["user_id"] == uid)
    assert row["has_avatar_image"] is True and "avatar_image" not in row


def test_svg_upload_rejected_by_api(client):
    uid, auth = signup(client, "svgci")
    svg = data_uri("image/svg+xml", b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>")
    r = client.put(f"/api/v1/users/{uid}/avatar-image", json={"image": svg}, headers=auth)
    assert r.status_code == 422 and r.json()["detail"] == av.UNSUPPORTED


def test_fake_and_broken_uploads_rejected_by_api(client):
    uid, auth = signup(client, "sahteci")
    fake = data_uri("image/png", b"GIF89a" + b"\x00" * 64)
    assert client.put(f"/api/v1/users/{uid}/avatar-image", json={"image": fake}, headers=auth).status_code == 422
    broken = "data:image/jpeg;base64,!!bozuk!!"
    assert client.put(f"/api/v1/users/{uid}/avatar-image", json={"image": broken}, headers=auth).status_code == 422
    assert client.get(f"/api/v1/users/{uid}/avatar-image", headers=auth).json()["image"] is None


def test_oversized_body_returns_413(client):
    uid, auth = signup(client, "buyukcu")
    huge = "data:image/png;base64," + "A" * (70 * 1024)
    r = client.put(f"/api/v1/users/{uid}/avatar-image", json={"image": huge}, headers=auth)
    assert r.status_code == 413


def test_writing_to_another_account_is_forbidden(client):
    victim, _ = signup(client, "kurban")
    _, attacker_auth = signup(client, "saldirgan")
    put = client.put(f"/api/v1/users/{victim}/avatar-image", json={"image": _png_uri()}, headers=attacker_auth)
    delete = client.delete(f"/api/v1/users/{victim}/avatar-image", headers=attacker_auth)
    assert put.status_code == 403 and delete.status_code == 403
    assert put.json()["detail"] == "Bu işlemi yalnızca hesap sahibi yapabilir."
    assert client.get(f"/api/v1/users/{victim}/avatar-image", headers=attacker_auth).json()["image"] is None


def test_unauthenticated_requests_get_401(client):
    uid, _ = signup(client, "yetkisiz")
    assert client.put(f"/api/v1/users/{uid}/avatar-image", json={"image": _png_uri()}, headers=NO_AUTH).status_code == 401
    assert client.delete(f"/api/v1/users/{uid}/avatar-image", headers=NO_AUTH).status_code == 401
    assert client.get(f"/api/v1/users/{uid}/avatar-image", headers=NO_AUTH).status_code == 401


def test_unknown_user_image_is_404(client):
    assert client.get("/api/v1/users/424242/avatar-image").status_code == 404


def test_upload_shares_trade_rate_limit(client):
    uid, auth = signup(client, "hizli")
    statuses = [client.delete(f"/api/v1/users/{uid}/avatar-image", headers=auth).status_code for _ in range(31)]
    assert statuses[-1] == 429 and all(s == 200 for s in statuses[:30])
