"""Tests for the local Liquid Glass web interface."""
import contextlib
import http.client
import json
import re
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
    assert payload["release"] == "Liquid Glass"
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
    assert "serviceWorker" in (server.WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert "http://" not in html
    assert "https://" not in html


def test_liquid_glass_material_scope_and_fallback():
    html = server.index_html()
    script = (server.WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert "lg-glass" in html
    assert "@supports not" in html
    assert "prefers-reduced-motion" in html
    assert 'id="agentActivity"' in html
    assert 'id="taskProgress"' in html
    assert "lg-enhanced" in script and "lg-static" in script
    assert "backdrop-filter" in script

    content_block = html.split(".glass {", 1)[1].split("}", 1)[0]
    assert "backdrop-filter" not in content_block
    glass_block = html.split(".lg-glass {", 1)[1].split("}", 1)[0]
    assert "backdrop-filter" in glass_block


def test_responsive_and_performance_css():
    html = server.index_html()
    assert "@media (max-width: 860px)" in html
    assert "100dvh" in html
    assert "prefers-reduced-motion" in html
    assert "@supports not" in html
    assert "blur(90px)" not in html
    assert not re.search(r"(?<![-\w])filter:\s*blur\(", html)
    assert len(re.findall(r"animation:\s(?!none)", html)) <= 4
    assert len(re.findall(r"animation:[^;]*infinite", html)) <= 2


def test_agentic_navigation_and_live_screens_are_present():
    html = server.index_html()
    script = (server.WEB_DIR / "app.js").read_text(encoding="utf-8")
    for screen in ("chat", "memory", "agents", "automation", "tasks", "settings"):
        assert f'data-screen="{screen}"' in html
    assert 'id="assistantOrb"' in html
    assert "SpeechRecognition" in script
    assert all(endpoint in script for endpoint in ("/api/workers", "/api/tasks", "/api/jobs", "/api/proposals"))


def test_service_worker_keeps_api_live_and_refreshes_app_script():
    worker = (server.WEB_DIR / "sw.js").read_text(encoding="utf-8")
    assert "url.pathname.startsWith('/api/')" in worker
    assert "url.pathname === '/app.js'" in worker
    assert "ash-beta-shell-v5" in worker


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
            headers={"Content-Type": "application/json",
                     "X-ASH-Token": server.SESSION_TOKEN},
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


@contextlib.contextmanager
def running_server():
    httpd = server.create_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd.server_port
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def request(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        headers = dict(headers or {})
        headers.setdefault("X-ASH-Token", server.SESSION_TOKEN)
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


def test_foreign_host_header_is_rejected():
    with running_server() as port:
        status, _, body = request(port, "GET", "/api/status",
                                  headers={"Host": "rebind.example:8000"})
    assert status == 403
    assert b"forbidden host" in body


def test_cross_origin_post_is_rejected():
    with running_server() as port:
        status, _, _ = request(
            port, "POST", "/api/chat",
            body=json.dumps({"message": "hi"}),
            headers={"Content-Type": "application/json", "Origin": "http://evil.example"},
        )
    assert status == 403


def test_post_requires_json_content_type():
    with running_server() as port:
        status, _, _ = request(
            port, "POST", "/api/chat",
            body=json.dumps({"message": "hi"}),
            headers={"Content-Type": "text/plain"},
        )
    assert status == 415


def test_same_origin_post_is_allowed(monkeypatch):
    monkeypatch.setattr(server, "chat", lambda message: "echo:" + message)
    with running_server() as port:
        status, _, body = request(
            port, "POST", "/api/chat",
            body=json.dumps({"message": "hello"}),
            headers={"Content-Type": "application/json",
                     "Origin": f"http://127.0.0.1:{port}"},
        )
    assert status == 200
    assert json.loads(body)["reply"] == "echo:hello"


def test_same_hostname_with_different_origin_port_is_rejected():
    with running_server() as port:
        status, _, _ = request(
            port, "POST", "/api/chat",
            body=json.dumps({"message": "hello"}),
            headers={"Content-Type": "application/json",
                     "Origin": f"http://127.0.0.1:{port + 1}"},
        )
    assert status == 403


def test_task_creation_uses_the_real_task_manager(monkeypatch):
    saved = {}

    def capture(title, description):
        saved.update({"title": title, "description": description})
        return {"id": "test-task", **saved, "status": "pending"}

    monkeypatch.setattr(server, "add_task", capture)
    with running_server() as port:
        status, _, body = request(
            port, "POST", "/api/tasks",
            body=json.dumps({"title": "Review notes", "description": "Exam revision"}),
            headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"},
        )
    assert status == 201
    assert json.loads(body)["task"]["status"] == "pending"
    assert saved == {"title": "Review notes", "description": "Exam revision"}


def test_task_creation_rejects_invalid_input():
    with running_server() as port:
        status, _, _ = request(
            port, "POST", "/api/tasks",
            body=json.dumps({"title": "  ", "description": ""}),
            headers={"Content-Type": "application/json"},
        )
    assert status == 400


def test_material_has_edge_lens_and_no_bare_blur():
    html = server.index_html()
    glass = html.split(".lg-glass {", 1)[1].split("}", 1)[0]
    assert "brightness(" not in glass
    assert "conic-gradient" in html
    assert "feDisplacementMap" in html
    assert "@supports (backdrop-filter: url(#ash-lens))" in html


def test_accessibility_labels_and_live_region():
    html = server.index_html()
    assert 'aria-label="Message ASH"' in html
    assert 'aria-label="Memory command"' in html
    assert 'aria-label="Tone description"' in html
    assert 'aria-label="Image prompt"' in html
    assert 'id="messages" role="log" aria-live="polite"' in html
    assert "min-height: 44px" in html
    mobile = html.split("@media (max-width: 860px)", 1)[1]
    assert ".sidebar details" in mobile
    assert "#razorpayPay" in mobile


def test_mobile_tabbar_and_safe_area():
    html = server.index_html()
    script = (server.WEB_DIR / "app.js").read_text(encoding="utf-8")
    assert 'viewport-fit=cover' in html
    assert 'class="tabbar lg-glass"' in html
    assert html.count('data-screen="') >= 11
    assert 'interactive-widget=resizes-content' in html
    assert 'panels-open' in html and 'panels-open' in script
    assert 'id="moreTab"' in html
    assert "env(safe-area-inset-bottom" in html
    assert ".sidebar .nav { display: none; }" in html
    assert "screen-in" in html
    # Both desktop nav and mobile tab bar drive the same screen switch.
    assert "querySelectorAll('[data-screen]')" in script


def test_local_api_requires_session_token():
    with running_server() as port:
        for method, path in (("GET", "/api/memory"), ("POST", "/api/tasks"),
                             ("POST", "/api/chat"), ("POST", "/api/proposals/decide")):
            status, _, _ = request(port, method, path,
                                body="{}" if method == "POST" else None,
                                headers={"Content-Type": "application/json",
                                         "X-ASH-Token": ""})
            assert status == 401


def test_status_allows_null_origin_for_offline_page():
    with running_server() as port:
        status, headers, _ = request(port, "GET", "/api/status",
                                     headers={"Origin": "null"})
    assert status == 200
    assert headers.get("Access-Control-Allow-Origin") == "null"


def test_security_headers_are_sent():
    with running_server() as port:
        status, headers, _ = request(port, "GET", "/")
    assert status == 200
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "no-referrer"
    csp = headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


def test_app_js_is_served():
    with running_server() as port:
        status, headers, body = request(port, "GET", "/app.js")
    assert status == 200
    assert headers["Content-Type"].startswith("application/javascript")
    assert b"serviceWorker" in body


def test_proposal_content_and_decision_endpoints(tmp_path):
    import automation.approval as approval
    proposal_dir = approval.PROPOSAL_ROOT
    proposal_dir.mkdir(parents=True, exist_ok=True)
    proposal = proposal_dir / "endpoint_probe.py"
    proposal.write_text("def probe():\n    return 1\n", encoding="utf-8")
    relative = str(proposal.relative_to(approval.PROJECT_ROOT))

    with running_server() as port:
        status, _, body = request(port, "GET", f"/api/proposals/content?file={relative}")
        assert status == 200
        content = json.loads(body)
        assert "def probe" in content["content"]
        review_token = content["review_token"]

        # Traversal and absolute paths must never be served.
        for bad in ("../../etc/passwd", "/etc/passwd", "automation/nope.py"):
            status, _, _ = request(port, "GET", f"/api/proposals/content?file={bad}")
            assert status == 400

        status, _, body = request(
            port, "POST", "/api/proposals/decide",
            body=json.dumps({"file": relative, "decision": "rejected",
                             "review_token": review_token}),
            headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"},
        )
        assert status == 200
        assert json.loads(body)["decision"]["decision"] == "rejected"

        status, _, _ = request(
            port, "POST", "/api/proposals/decide",
            body=json.dumps({"file": relative, "decision": "maybe"}),
            headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"},
        )
        assert status == 400


def test_server_refuses_non_loopback_bind():
    import pytest
    for host in ("0.0.0.0", "192.168.1.5", "example.com"):
        with pytest.raises(ValueError):
            server.create_server(host, 0)


def test_status_payload_survives_corrupt_state(monkeypatch):
    def broken():
        raise ValueError("Task state is unreadable or invalid.")

    monkeypatch.setattr(server.dev, "list_tasks", broken)
    payload = server.status_payload()
    assert payload["counts"]["tasks"] == 0
    assert "unreadable" in payload["state_error"]
