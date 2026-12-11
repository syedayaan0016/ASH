"""Tests for the local Liquid Glass web interface."""
import http.client
import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ash_ui import server
from core import __version__


def test_status_payload_is_machine_readable():
    payload = server.status_payload()
    assert payload["version"] == __version__
    assert payload["release"] == "Liquid Glass Beta"
    assert set(payload["counts"]) == {"jobs", "tasks", "workers"}
    assert set(payload["divergences"]) == {"tasks", "jobs"}


def test_index_is_self_contained_liquid_glass():
    html = server.index_html()
    assert "ASH" in html
    assert "Liquid Glass" in html
    assert "BETA" in html
    assert "Thought trace" in html
    assert "Memory garden" in html
    assert "backdrop-filter" in html
    assert "manifest.webmanifest" in html
    assert "serviceWorker" in html
    assert "http://" not in html
    assert "https://" not in html


def test_pwa_manifest_and_icons_exist():
    manifest = json.loads((server.WEB_DIR / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    assert {icon["sizes"] for icon in manifest["icons"]} == {"192x192", "512x512"}
    assert (server.WEB_DIR / "icon-192.png").stat().st_size > 1000
    assert (server.WEB_DIR / "icon-512.png").stat().st_size > 1000


def test_server_serves_status_chat_trace_and_index(monkeypatch):
    monkeypatch.setattr(server, "chat", lambda message: "echo:" + message)
    server.LAST_CONTEXT.clear()
    server.LAST_CONTEXT.update({"input_chars": 7, "follow_up": True})
    httpd = server.create_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_port

    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/status")
        response = conn.getresponse()
        status = json.loads(response.read())
        assert status["version"] == __version__
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/manifest.webmanifest")
        response = conn.getresponse()
        manifest = json.loads(response.read())
        assert manifest["short_name"] == "ASH"
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/sw.js")
        response = conn.getresponse()
        assert "ash-beta-shell" in response.read().decode("utf-8")
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/icon-192.png")
        response = conn.getresponse()
        assert response.getheader("Content-Type") == "image/png"
        assert len(response.read()) > 1000
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/trace")
        response = conn.getresponse()
        trace = json.loads(response.read())
        assert trace["input_chars"] == 7
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        body = json.dumps({"message": "hello"})
        conn.request(
            "POST", "/api/chat", body=body,
            headers={"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        result = json.loads(response.read())
        assert result["reply"] == "echo:hello"
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/")
        response = conn.getresponse()
        html = response.read().decode("utf-8")
        assert "backdrop-filter" in html
        conn.close()
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()
