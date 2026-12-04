import io
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import storage
from app.main import app
from app.storage import store


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def make_png(width=64, height=64, fmt="PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (120, 30, 200)).save(buf, format=fmt)
    return buf.getvalue()


def create_session(client) -> dict:
    resp = client.post("/api/sessions")
    assert resp.status_code == 201
    return resp.json()


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def upload(client, token, data=None, ttl=None, filename="cover.png"):
    files = {"file": (filename, data if data is not None else make_png(), "image/png")}
    form = {"ttl": str(ttl)} if ttl is not None else {}
    return client.post("/api/covers", files=files, data=form, headers=auth(token))


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"


def test_health_supports_head(client):
    resp = client.head("/health")
    assert resp.status_code == 200
    assert resp.text == ""


def test_docs_available(client):
    assert client.get("/api/docs").status_code == 200
    assert client.get("/api/openapi.json").status_code == 200


def test_site_pages(client):
    landing = client.get("/")
    assert landing.status_code == 200
    assert b"Cover Relay" in landing.content
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert b"Playground" in docs.content
    assert client.get("/static/css/site.css").status_code == 200
    assert client.get("/static/vendor/m3e/m3e.css").status_code == 200
    assert client.get("/static/vendor/m3e/m3e-elements.js").status_code == 200


def test_json_docs_without_static_dir(tmp_path):
    from fastapi import FastAPI

    from app.site import register

    bare = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    register(bare, static_dir=tmp_path)
    with TestClient(bare) as bare_client:
        root = bare_client.get("/")
        assert root.status_code == 200
        assert root.json()["service"] == "Cover Relay"
        docs = bare_client.get("/docs")
        assert docs.status_code == 200
        body = docs.json()
        assert body["service"] == "Cover Relay"
        assert body["swagger_ui"] == "/api/docs"
        paths = {e["path"] for e in body["endpoints"]}
        assert "/api/covers" in paths
        assert body["limits"]["max_ttl_seconds"] == 3600


def test_session_lifecycle(client):
    body = create_session(client)
    assert body["token"]
    assert body["heartbeat_timeout_seconds"] == 120

    resp = client.post("/api/sessions/heartbeat", headers=auth(body["token"]))
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    resp = client.delete("/api/sessions", headers=auth(body["token"]))
    assert resp.status_code == 204
    assert client.post("/api/sessions/heartbeat", headers=auth(body["token"])).status_code == 401


def test_upload_get_delete_cover(client):
    token = create_session(client)["token"]
    resp = upload(client, token, ttl=120)
    assert resp.status_code == 201
    body = resp.json()
    assert body["ttl_seconds"] == 120
    assert body["url"].endswith(f"/api/covers/{body['cover_id']}")
    assert body["url"].startswith("http")

    fetched = client.get(f"/api/covers/{body['cover_id']}")
    assert fetched.status_code == 200
    assert fetched.headers["content-type"] == "image/png"
    assert fetched.content == make_png()

    assert client.delete(f"/api/covers/{body['cover_id']}", headers=auth(token)).status_code == 204
    assert client.get(f"/api/covers/{body['cover_id']}").status_code == 404


def test_upload_requires_valid_token(client):
    assert client.post("/api/covers").status_code == 401
    assert client.post("/api/covers", headers=auth("bad-token")).status_code == 401


def test_ttl_clamping_and_default(client):
    token = create_session(client)["token"]
    clamped = upload(client, token, ttl=999999).json()
    assert clamped["ttl_seconds"] == 3600
    client.delete(f"/api/covers/{clamped['cover_id']}", headers=auth(token))

    zero = upload(client, token, ttl=0).json()
    assert zero["ttl_seconds"] == 1
    client.delete(f"/api/covers/{zero['cover_id']}", headers=auth(token))

    default = upload(client, token).json()
    assert default["ttl_seconds"] == 300


def test_ttl_expiry(client):
    token = create_session(client)["token"]
    body = upload(client, token, ttl=1).json()
    assert client.get(f"/api/covers/{body['cover_id']}").status_code == 200
    time.sleep(1.1)
    assert client.get(f"/api/covers/{body['cover_id']}").status_code == 404


def test_delete_cover_only_by_owner(client):
    token_a = create_session(client)["token"]
    token_b = create_session(client)["token"]
    body = upload(client, token_a).json()
    assert client.delete(f"/api/covers/{body['cover_id']}", headers=auth(token_b)).status_code == 404
    assert client.get(f"/api/covers/{body['cover_id']}").status_code == 200
    assert client.delete(f"/api/covers/{body['cover_id']}", headers=auth(token_a)).status_code == 204


def test_corrupted_image_rejected(client):
    token = create_session(client)["token"]
    resp = upload(client, token, data=b"not an image at all")
    assert resp.status_code == 415


def test_unsupported_format_rejected(client):
    token = create_session(client)["token"]
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, format="GIF")
    resp = upload(client, token, data=buf.getvalue(), filename="cover.gif")
    assert resp.status_code == 415


def test_oversized_file_rejected(client):
    token = create_session(client)["token"]
    resp = upload(client, token, data=b"\x00" * (5 * 1024 * 1024 + 1))
    assert resp.status_code == 413


def test_oversized_resolution_rejected(client):
    token = create_session(client)["token"]
    resp = upload(client, token, data=make_png(width=2500, height=100))
    assert resp.status_code == 413


def test_decompression_bomb_rejected(client):
    token = create_session(client)["token"]
    resp = upload(client, token, data=make_png(width=5000, height=5000))
    assert resp.status_code == 413


def test_webp_and_jpeg_accepted(client):
    token = create_session(client)["token"]
    for fmt, media in (("WEBP", "image/webp"), ("JPEG", "image/jpeg")):
        resp = upload(client, token, data=make_png(fmt=fmt), filename=f"cover.{fmt.lower()}")
        assert resp.status_code == 201, resp.text
        assert resp.json()["media_type"] == media


def test_max_covers_per_session(client):
    token = create_session(client)["token"]
    first = upload(client, token)
    second = upload(client, token)
    third = upload(client, token)
    assert first.status_code == 201
    assert second.status_code == 201
    assert third.status_code == 409


def test_upload_rate_limit(client):
    token = create_session(client)["token"]
    codes = []
    for _ in range(11):
        resp = upload(client, token)
        codes.append(resp.status_code)
        if resp.status_code == 201:
            client.delete(f"/api/covers/{resp.json()['cover_id']}", headers=auth(token))
    assert codes[:10] == [201] * 10
    assert codes[10] == 429


def test_cleanup_removes_inactive_sessions(client):
    token = create_session(client)["token"]
    body = upload(client, token).json()
    with store._lock:
        session = store._sessions_by_token[storage.hash_token(token)]
        session.last_active_at = time.time() - settings_timeout() - 1
    store.cleanup()
    assert client.get(f"/api/covers/{body['cover_id']}").status_code == 404
    assert client.post("/api/sessions/heartbeat", headers=auth(token)).status_code == 401


def settings_timeout() -> float:
    from app.config import settings

    return float(settings.heartbeat_timeout_seconds)
