"""Image provider tests: offline, mocked, no paid calls."""
import base64
import json
import os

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
    assert image_ids == ["openai", "cloudflare", "pollinations", "gemini"]
    assert all(not capabilities.CAPABILITIES[p]["image_generation"]
               for p in all_caps["text_chat"] if p not in image_ids)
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
    assert captured["url"] == images.OPENAI_IMAGES_API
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
    with pytest.raises(images.ImageError, match="Unsupported openai image size"):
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


JPEG = base64.b64encode(b"\xff\xd8\xff\xe0fake-jpeg").decode()


def test_cloudflare_generation_mocked(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct_test")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf_test_token")
    captured = {}

    class Response:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"success": True, "result": JPEG}

    def fake_post(url, **kwargs):
        captured.update(url=url, headers=kwargs.get("headers"),
                        payload=kwargs.get("json"))
        return Response()

    monkeypatch.setattr(images.requests, "post", fake_post)
    result = images.generate_image("a bat", size="512x512", provider="cloudflare")
    assert "/accounts/acct_test/ai/run/" in captured["url"]
    assert captured["headers"]["Authorization"] == "Bearer cf_test_token"
    assert captured["payload"]["width"] == 512
    assert result["provider"] == "cloudflare"
    assert result["format"] == "jpg"
    assert "cf_test_token" not in json.dumps(result)


def test_cloudflare_requires_account_and_token(monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    with pytest.raises(images.ImageError, match="not configured"):
        images.generate_image("a bat", size="512x512", provider="cloudflare")


def test_gemini_generation_mocked(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test-secret")
    captured = {}

    class Response:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"candidates": [{"content": {"parts": [
                {"inlineData": {"data": JPEG}},
            ]}}]}

    def fake_post(url, **kwargs):
        captured.update(
            url=url, headers=kwargs.get("headers"),
            params=kwargs.get("params"), payload=kwargs.get("json"),
        )
        return Response()

    monkeypatch.setattr(images.requests, "post", fake_post)
    result = images.generate_image("a bat", size="1024x1536", provider="gemini")
    assert "gemini-2.5-flash-image" in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == "gm-test-secret"
    assert captured["params"] is None
    assert "portrait" in captured["payload"]["contents"][0]["parts"][0]["text"]
    assert result["provider"] == "gemini"
    assert result["format"] == "jpg"
    assert "gm-test-secret" not in json.dumps(result)


def test_gemini_requires_key_and_reports_quota(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(images.ImageError, match="not configured"):
        images.generate_image("a bat", provider="gemini")

    monkeypatch.setenv("GEMINI_API_KEY", "gm-test-secret")

    class Response:
        status_code = 200
        content = b"{}"

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "refused"}]}}]}

    monkeypatch.setattr(images.requests, "post", lambda url, **kw: Response())
    with pytest.raises(images.ImageError, match="no image data returned"):
        images.generate_image("a bat", provider="gemini")


def test_unknown_provider_rejected():
    with pytest.raises(images.ImageError, match="Unknown image provider"):
        images.generate_image("a bat", provider="nope")


def test_saved_images_are_private_and_bounded(monkeypatch, tmp_path):
    monkeypatch.setattr(images, "OUTPUT_DIR", tmp_path / "generated")
    result = images._save(b"\x89PNG\r\n\x1a\nimage", "test")
    output = images.PROJECT_ROOT / result["path"]
    assert os.stat(output).st_mode & 0o777 == 0o600
    assert os.stat(output.parent).st_mode & 0o777 == 0o700
    with pytest.raises(images.ImageError, match="20 MiB"):
        images._save(b"\x89PNG\r\n\x1a\n" + b"x" * (images.MAX_IMAGE_BYTES + 1), "test")


def test_pollinations_generation_mocked(monkeypatch):
    monkeypatch.setattr(images, "_LAST_POLLINATIONS", 0.0)
    captured = {}

    class Response:
        status_code = 200
        content = b"\xff\xd8\xff\xe0pollinations-jpeg"

    def fake_get(url, **kwargs):
        captured["url"] = url
        return Response()

    monkeypatch.setattr(images.requests, "get", fake_get)
    result = images.generate_image("a bat", size="768x768", provider="pollinations")
    assert "a%20bat" in captured["url"]
    assert result["provider"] == "pollinations"
    assert result["live"] is False
    assert result["format"] == "jpg"


def test_pollinations_rate_limit(monkeypatch):
    monkeypatch.setattr(images, "_LAST_POLLINATIONS", 0.0)

    class Response:
        status_code = 200
        content = b"\xff\xd8\xff\xe0jpeg"

    monkeypatch.setattr(images.requests, "get", lambda url, **kwargs: Response())
    images.generate_image("one", size="512x512", provider="pollinations")
    with pytest.raises(images.ImageError, match="45s"):
        images.generate_image("two", size="512x512", provider="pollinations")
