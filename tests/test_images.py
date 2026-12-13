"""Image provider tests: offline, mocked, no paid calls."""
import base64
import json

import pytest

from providers import capabilities, images


PNG = base64.b64encode(
    b"\x89PNG\r\n\x1a\n" + b"fake-image-payload"
).decode()


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_IMAGE_MODEL", raising=False)
    monkeypatch.setattr(images, "OUTPUT_DIR", tmp_path)


def test_capabilities_are_honest():
    all_caps = capabilities.all_capabilities()
    image_ids = [item["id"] for item in all_caps["image_generation"]]
    assert image_ids == ["openai"]
    assert all(not capabilities.CAPABILITIES[p]["image_generation"]
               for p in all_caps["text_chat"] if p != "openai")
    assert "ollama" in all_caps["text_chat"]


def test_capabilities_key_flag():
    assert capabilities.image_providers()[0]["key_configured"] is False


def test_missing_key_fails_closed():
    with pytest.raises(images.ImageError, match="not configured"):
        images.generate_image("a cat")


def test_generate_image_mocked(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    captured = {}

    class Response:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"data": [{"b64_json": PNG}]}

    def fake_post(url, **kwargs):
        captured.update(url=url, headers=kwargs.get("headers"), payload=kwargs.get("json"))
        return Response()

    monkeypatch.setattr(images.requests, "post", fake_post)
    result = images.generate_image("a cinematic bat", size="1024x1536")
    assert captured["url"] == images.IMAGES_API
    assert captured["headers"]["Authorization"] == "Bearer sk-test-not-real"
    assert captured["payload"]["model"] == "gpt-image-1"
    assert captured["payload"]["size"] == "1024x1536"
    assert result["provider"] == "openai"
    assert result["bytes"] > 0
    assert result["live"] is True
    assert "sk-test-not-real" not in json.dumps(result)


def test_invalid_prompt_and_size(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    with pytest.raises(images.ImageError, match="Prompt"):
        images.generate_image("  ")
    with pytest.raises(images.ImageError, match="Unsupported image size"):
        images.generate_image("a cat", size="999x999")


def test_api_error_is_sanitized(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-value")

    class Response:
        status_code = 400
        content = b"{}"

        def json(self):
            return {"error": {"message": "bad request with sk-secret-value"}}

    monkeypatch.setattr(images.requests, "post", lambda url, **kwargs: Response())
    with pytest.raises(images.ImageError) as error:
        images.generate_image("a cat")
    assert "sk-secret-value" not in str(error.value)
