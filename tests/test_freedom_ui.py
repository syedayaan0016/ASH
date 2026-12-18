"""Freedom Engine API tests: local, authenticated by loopback checks only."""
import base64
import http.client
import json
import re
import threading

import pytest

from ash_ui import server
from providers import images


PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x").decode()


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("ASH_PERSONALITY_FILE", str(tmp_path / "personality.json"))
    monkeypatch.setattr(images, "OUTPUT_DIR", tmp_path / "generated")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    server._IMAGE_CALLS.clear()


@pytest.fixture
def running():
    httpd = server.create_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_port
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def session_token(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/")
        response = conn.getresponse()
        body = response.read().decode("utf-8")
        match = re.search(r'<meta name="ash-token" content="([^"]+)"', body)
        assert response.status == 200 and match
        return match.group(1)
    finally:
        conn.close()


def request(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        headers = dict(headers or {})
        headers.setdefault("X-ASH-Token", session_token(port))
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def origin(port):
    return {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"}


def test_personality_get_and_post(running):
    status, body = request(running, "GET", "/api/personality")
    assert status == 200
    assert json.loads(body)["mode"] == "casual"

    payload = json.dumps({"mode": "direct", "tone": "concise",
                          "profanity_permitted": True, "custom_instructions": ""})
    status, body = request(running, "POST", "/api/personality", body=payload,
                           headers=origin(running))
    assert status == 200
    assert json.loads(body)["personality"]["mode"] == "direct"

    status, body = request(running, "GET", "/api/personality")
    assert json.loads(body)["profanity_permitted"] is True


def test_personality_rejects_invalid_mode(running):
    payload = json.dumps({"mode": "unknown"})
    status, body = request(running, "POST", "/api/personality", body=payload,
                           headers=origin(running))
    assert status == 400
    assert "Unknown personality mode" in body.decode()


def test_capabilities_endpoint_never_exposes_key(running, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    status, body = request(running, "GET", "/api/capabilities")
    assert status == 200
    assert b"sk-secret" not in body
    data = json.loads(body)
    assert [item["id"] for item in data["image_generation"]] == [
        "openai", "cloudflare", "pollinations", "gemini",
    ]


def test_image_generation_endpoint_mocked(running, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    class Response:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"data": [{"b64_json": PNG}]}

    monkeypatch.setattr(images.requests, "post", lambda url, **kwargs: Response())
    payload = json.dumps({"prompt": "a bat", "size": "1024x1024", "confirm": True})
    status, body = request(running, "POST", "/api/images/generate", body=payload,
                           headers=origin(running))
    assert status == 200
    data = json.loads(body)
    assert data["path"].startswith("/generated/") or data["path"].endswith(".png")

    assert data["url"].startswith("/generated/") and "?sig=" in data["url"]
    status, _ = request(running, "GET", data["url"])
    assert status == 200
    assert data["history_saved"] is True
    assert isinstance(data["history_id"], int)

    status, body = request(running, "GET", "/api/images/history")
    assert status == 200
    history = json.loads(body)["images"]
    assert len(history) == 1
    assert history[0]["prompt"] == "a bat"
    assert history[0]["url"].startswith("/generated/")
    assert "?sig=" in history[0]["url"]
    status, _ = request(running, "GET", history[0]["url"])
    assert status == 200

    # Generated-image signatures expire; a missing or past exp must 401.
    assert "&exp=" in data["url"]
    expired = re.sub(r"exp=\d+", "exp=1", data["url"])
    status, body = request(running, "GET", expired)
    assert status == 401
    assert b"expired" in body
    status, _ = request(running, "GET", data["url"].split("&exp=")[0])
    assert status == 401


def test_image_generation_requires_token_and_confirmation(running):
    payload = json.dumps({"prompt": "a bat", "confirm": True})
    status, body = request(running, "POST", "/api/images/generate", body=payload,
                           headers={"Content-Type": "application/json",
                                    "Origin": f"http://127.0.0.1:{running}",
                                    "X-ASH-Token": ""})
    assert status == 401
    assert b"session token" in body

    status, body = request(running, "POST", "/api/images/generate",
                           body=json.dumps({"prompt": "a bat"}),
                           headers={"Content-Type": "application/json",
                                    "X-ASH-Token": session_token(running)})
    assert status == 400
    assert b"confirm" in body


def test_image_history_requires_token_and_confirmed_delete(running, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    class Response:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"data": [{"b64_json": PNG}]}

    monkeypatch.setattr(images.requests, "post", lambda url, **kwargs: Response())
    result = images.generate_image("a private bat", size="1024x1024")
    _, history_body = request(running, "GET", "/api/images/history")
    signed_url = json.loads(history_body)["images"][0]["url"]

    status, body = request(
        running, "GET", "/api/images/history",
        headers={"X-ASH-Token": ""},
    )
    assert status == 401

    payload = json.dumps({"image_id": result["history_id"]})
    status, body = request(
        running, "POST", "/api/images/history/delete", body=payload,
        headers=origin(running),
    )
    assert status == 400
    assert b"confirmation" in body

    status, body = request(
        running, "POST", "/api/images/history/delete",
        body=json.dumps({"image_id": result["history_id"], "confirm": True}),
        headers=origin(running),
    )
    assert status == 200
    assert json.loads(body)["deleted"] is True
    status, body = request(running, "GET", "/api/images/history")
    assert status == 200
    assert json.loads(body)["images"] == []
    status, _ = request(
        running, "GET", signed_url,
    )
    assert status == 404


def test_image_generation_rate_limit(running, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")

    class Response:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"data": [{"b64_json": PNG}]}

    monkeypatch.setattr(images.requests, "post", lambda url, **kwargs: Response())
    payload = json.dumps({"prompt": "a bat", "confirm": True})
    for _ in range(server.IMAGE_RATE_LIMIT):
        status, _ = request(running, "POST", "/api/images/generate", body=payload,
                            headers={"Content-Type": "application/json"})
        assert status == 200
    status, body = request(running, "POST", "/api/images/generate", body=payload,
                           headers={"Content-Type": "application/json"})
    assert status == 429
    assert b"rate limit" in body


def test_generated_image_path_traversal_rejected(running):
    status, _ = request(running, "GET", "/generated/../../etc/passwd")
    assert status in (400, 404)


def test_freedom_endpoints_reject_cross_origin(running):
    for path in (
        "/api/personality", "/api/images/generate", "/api/images/history/delete",
    ):
        status, _ = request(running, "POST", path, body="{}", headers={
            "Content-Type": "application/json", "Origin": "http://evil.example",
        })
        assert status == 403
