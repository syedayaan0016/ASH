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


def web_text(name):
    return (server.WEB_DIR / name).read_text(encoding="utf-8")


def web_css():
    return "".join(
        web_text(f"css/{name}.css") for name in ("theme", "glass", "responsive", "components")
    )


def test_status_payload_is_machine_readable():
    payload = server.status_payload()
    assert payload["version"] == __version__
    assert payload["release"] == "Liquid Glass"
    assert set(payload["counts"]) == {"jobs", "tasks", "workers"}
    assert set(payload["divergences"]) == {"tasks", "jobs"}


def test_index_uses_split_liquid_glass_frontend():
    html = server.index_html()
    assert "ASH" in html
    assert "Liquid Glass" in html
    assert "BETA" in html
    assert "Thought trace" in html
    assert "Memory garden" in html
    assert "backdrop-filter" in web_css()
    assert "manifest.json" in html
    for asset in ("/css/theme.css", "/css/glass.css", "/css/responsive.css",
                  "/js/api.js", "/js/chat.js", "/js/app.js"):
        assert asset in html, asset
    script = web_text("js/app.js")
    assert html.count('id="imageProvider"') == 0
    assert "imageProvider" in script
    assert "serviceWorker" in script
    assert "http://" not in html
    assert "https://" not in html


def test_image_studio_navigation_and_local_history_workflow():
    html = server.index_html()
    script = web_text("js/app.js")
    assert html.count('data-screen="images"') == 2
    assert "Recent image history" in script
    assert "/api/images/history?limit=48" in script
    assert "/api/images/history/delete" in script
    assert "imageConfirm" in script
    assert "Confirm delete image" in script


def test_liquid_glass_material_scope_and_fallback():
    html = server.index_html()
    css = web_css()
    script = web_text("js/app.js") + web_text("js/api.js")
    assert "lg-glass" in html
    assert "@supports not" in css
    assert "prefers-reduced-motion" in css
    assert 'id="agentActivity"' in html
    assert 'id="taskProgress"' in html
    assert "lg-enhanced" in script and "lg-static" in script
    assert "backdrop-filter" in script

    content_block = css.split(".glass {", 1)[1].split("}", 1)[0]
    assert "backdrop-filter" not in content_block
    glass_block = css.split(".lg-glass {", 1)[1].split("}", 1)[0]
    assert "backdrop-filter" in glass_block


def test_responsive_and_performance_css():
    css = web_css()
    assert "@media (max-width: 860px)" in css
    assert "flex: 1 1 auto" in css  # banner-proof app sizing, no fixed 100dvh clip
    assert "100dvh" not in css
    assert "prefers-reduced-motion" in css
    assert "@supports not" in css
    assert "blur(90px)" not in css
    assert not re.search(r"(?<![-\w])filter:\s*blur\(", css)
    assert len(re.findall(r"animation:\s(?!none)", css)) <= 6
    assert len(re.findall(r"animation:[^;]*infinite", css)) <= 3
    assert ".sog-btn" in css
    assert "min-height:48px" in css.replace(" ", "")
    assert "focus-visible" in css


def test_agentic_navigation_and_live_screens_are_present():
    html = server.index_html()
    script = web_text("js/app.js")
    for screen in ("chat", "memory", "agents", "automation", "tasks", "settings"):
        assert f'data-screen="{screen}"' in html
    assert 'id="assistantOrb"' in html
    assert "SpeechRecognition" in script
    assert "/api/agents/overview" in script
    assert all(endpoint in script for endpoint in ("/api/tasks", "/api/jobs", "/api/proposals"))


def test_service_worker_keeps_api_live_and_refreshes_app_script():
    worker = web_text("sw.js")
    assert "url.pathname.startsWith('/api/')" in worker
    # F1 (SAGE): every JS/CSS asset is network-first, not just app.js, so
    # fixes in api.js/chat.js/CSS reach installed clients immediately.
    assert "url.pathname.startsWith('/js/')" in worker
    assert "url.pathname.startsWith('/css/')" in worker
    assert "networkFirst(event.request)" in worker
    assert "ash-beta-shell-v11" in worker


def test_service_worker_never_caches_token_or_checkout():
    worker = web_text("sw.js")
    # F2 (SAGE): session token stripped before any cache.put of the shell.
    assert "stripToken" in worker
    assert "__ASH_TOKEN__" in worker
    assert "content-encoding" in worker
    assert "content-length" in worker
    # F3 (SAGE): only / and /index.html navigations may overwrite the shell;
    # other same-origin pages (e.g. /pay/*) pass through to the network.
    assert "event.request.mode === 'navigate'" in worker
    assert "url.pathname === '/'" in worker
    assert "url.pathname === '/index.html'" in worker
    assert "cache.put('/', clean)" in worker
    assert "stripToken(response.clone())" in worker


def test_pwa_manifest_and_icons_exist():
    manifest = json.loads(web_text("manifest.json"))
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    assert {icon["sizes"] for icon in manifest["icons"]} == {"192x192", "512x512"}
    assert {icon["src"] for icon in manifest["icons"]} == {
        "/assets/icons/icon-192.png", "/assets/icons/icon-512.png"}
    assert (server.WEB_DIR / "assets/icons/icon-192.png").stat().st_size > 1000
    assert (server.WEB_DIR / "assets/icons/icon-512.png").stat().st_size > 1000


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
        conn.request("GET", "/api/status", headers={"X-ASH-Token": session_token(port)})
        response = conn.getresponse()
        status = json.loads(response.read())
        assert status["version"] == __version__
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/manifest.json")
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
        conn.request("GET", "/assets/icons/icon-192.png")
        response = conn.getresponse()
        assert response.getheader("Content-Type") == "image/png"
        assert len(response.read()) > 1000
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/trace", headers={"X-ASH-Token": session_token(port)})
        response = conn.getresponse()
        trace = json.loads(response.read())
        assert trace["input_chars"] == 7
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        body = json.dumps({"message": "hello"})
        conn.request(
            "POST", "/api/chat", body=body,
            headers={"Content-Type": "application/json",
                     "X-ASH-Token": session_token(port)},
        )
        response = conn.getresponse()
        result = json.loads(response.read())
        assert result["reply"] == "echo:hello"
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/")
        response = conn.getresponse()
        html = response.read().decode("utf-8")
        assert "/css/glass.css" in html
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/css/glass.css")
        response = conn.getresponse()
        assert response.getheader("Content-Type").startswith("text/css")
        assert "backdrop-filter" in response.read().decode("utf-8")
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
        headers.setdefault("X-ASH-Token", session_token(port))
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        conn.close()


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
    css = web_css()
    glass = css.split(".lg-glass {", 1)[1].split("}", 1)[0]
    assert "brightness(" not in glass
    assert "conic-gradient" in css
    assert "feDisplacementMap" in html
    assert "@supports (backdrop-filter: url(#ash-lens))" in css


def test_accessibility_labels_and_live_region():
    html = server.index_html()
    assert 'aria-label="Message ASH"' in html
    assert 'aria-label="Memory command"' in html
    assert 'aria-label="Tone description"' in html
    script = web_text("js/app.js")
    assert "setAttribute('aria-label', 'Image prompt')" in script
    assert 'id="messages" role="log" aria-live="polite"' in html
    css = web_css()
    assert "min-height: 44px" in css
    mobile = css.split("@media (max-width: 860px)", 1)[1]
    assert ".sidebar details" in mobile
    assert "#razorpayPay" in mobile


def test_mobile_tabbar_and_safe_area():
    html = server.index_html()
    script = web_text("js/app.js")
    assert 'viewport-fit=cover' in html
    assert 'class="tabbar lg-glass"' in html
    assert html.count('data-screen="') >= 12
    assert 'interactive-widget=resizes-content' in html
    css = web_css()
    assert "env(safe-area-inset-bottom" in css
    assert ".sidebar .nav { display: none; }" in css
    assert "screen-in" in css
    # About/Privacy is reachable from both desktop nav and mobile tab bar.
    assert 'data-screen="about"' in html
    # Both desktop nav and mobile tab bar drive the same screen switch.
    assert "querySelectorAll('[data-screen]')" in script

def test_about_endpoint_is_truthful_and_non_leaky():
    with running_server() as port:
        status, headers, body = request(port, "GET", "/api/about")
    assert status == 200
    assert headers["Content-Type"].startswith("application/json")
    payload = json.loads(body)
    for key in ("name", "version", "contact", "license", "local_first", "data_storage", "notes"):
        assert key in payload
    assert payload["name"] == "ASH"
    assert payload["local_first"] is True
    # S2: do not expose absolute local filesystem paths.
    assert payload["data_storage"] == "Local device memory directory (operator-managed)"
    assert any("No analytics" in n for n in payload["notes"])


def test_frontend_refresh_and_memory_render_contract():
    js = web_text("js/app.js")
    # The independent refresh reads must be issued together, not awaited one
    # after another; this is the measured latency improvement. Recent runs
    # joins the same batch but may fail without taking status down.
    assert "const [status, trace, memory, runs] = await Promise.all([" in js
    assert "api('/api/status'), api('/api/trace'), api('/api/memory')," in js
    assert "api('/api/agents/runs').catch(() => null)," in js
    # Sidebar re-render must be skipped when the visible data has not changed.
    assert "box.dataset.renderSignature === signature" in js
    # The delete-confirmation logic is shared by both memory lists.
    assert "function memoryDeleteButton(item, className, withLabel)" in js
    assert "function memoryActions(item, node, options)" in js
    assert "node.appendChild(memoryActions(item, node" in js
    assert "card.appendChild(memoryActions(item, card" in js
    assert "dataset.confirm === '1'" in js


def test_about_screen_contract_and_sanitized_errors(monkeypatch):
    html = web_text("js/app.js")
    assert "About, Privacy & Legal" in html
    assert "Privacy policy (local beta)" in html
    assert "operator/legal review required" in html.lower()
    assert "No analytics" in html
    assert "Clear current conversation" in html
    assert "Export current conversation (JSON)" in html

    # S1: local storage read errors must not leak raw OSError text/paths.
    def boom():
        raise OSError("/secret/local/path")
    monkeypatch.setattr(server, "list_memories", boom)
    with running_server() as port:
        status, _, body = request(port, "GET", "/api/memory",
                                  headers={"X-ASH-Token": session_token(port)})
    assert status == 200
    payload = json.loads(body)
    assert payload["warning"] == "Memory is unavailable."
    assert "/secret" not in body.decode("utf-8")



def test_local_api_requires_session_token():
    with running_server() as port:
        for method, path in (
            ("GET", "/api/memory"), ("POST", "/api/tasks"),
            ("POST", "/api/chat"), ("POST", "/api/proposals/decide"),
            ("GET", "/api/images/history"),
            ("POST", "/api/images/history/delete"),
            ("GET", "/api/status"), ("GET", "/api/trace"),
            ("GET", "/api/tasks"), ("GET", "/api/proposals/content?file=x"),
            ("GET", "/api/payments/status?order=x"),
        ):
            status, _, _ = request(port, method, path,
                                body="{}" if method == "POST" else None,
                                headers={"Content-Type": "application/json",
                                         "X-ASH-Token": ""})
            assert status == 401


def test_session_tokens_are_unique_per_server_instance():
    with running_server() as first, running_server() as second:
        first_token = session_token(first)
        second_token = session_token(second)
        assert first_token != second_token
        status, _, _ = request(
            first, "GET", "/api/status",
            headers={"X-ASH-Token": second_token},
        )
        assert status == 401


def test_null_origin_gets_are_rejected_without_cors_or_token():
    with running_server() as port:
        for path in ("/", "/api/status", "/api/memory", "/api/images/history"):
            status, headers, body = request(
                port, "GET", path,
                headers={"Origin": "null", "X-ASH-Token": session_token(port)},
            )
            assert status == 403
            assert headers.get("Access-Control-Allow-Origin") is None
            assert session_token(port).encode() not in body


def test_untrusted_and_wrong_port_get_origins_are_rejected():
    with running_server() as port:
        for origin in (
            "http://evil.example",
            f"http://127.0.0.1:{port + 1}",
            "https://127.0.0.1",
        ):
            status, headers, body = request(
                port, "GET", "/api/status", headers={"Origin": origin},
            )
            assert status == 403
            assert headers.get("Access-Control-Allow-Origin") is None
            assert session_token(port).encode() not in body


def test_private_get_requires_its_session_token_without_leaking_originless_data():
    with running_server() as port:
        status, _, body = request(port, "GET", "/api/memory",
                                  headers={"X-ASH-Token": "wrong-token"})
        assert status == 401
        assert session_token(port).encode() not in body


def test_legitimate_loopback_and_originless_gets_are_allowed():
    with running_server() as port:
        status, headers, body = request(
            port, "GET", "/",
            headers={"Origin": f"http://127.0.0.1:{port}"},
        )
        assert status == 200
        assert headers.get("Access-Control-Allow-Origin") is None
        assert session_token(port).encode() in body

        status, headers, _ = request(port, "GET", "/api/status")
        assert status == 200
        assert headers.get("Access-Control-Allow-Origin") is None


def test_security_headers_are_sent():
    with running_server() as port:
        status, headers, _ = request(port, "GET", "/")
    assert status == 200
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Permissions-Policy"] == "camera=(), geolocation=(), microphone=(self)"
    assert headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "no-referrer"
    csp = headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


def test_chat_api_has_general_abuse_limit(monkeypatch):
    monkeypatch.setattr(server, "chat", lambda message: "ok")
    with running_server() as port:
        token = session_token(port)
        result = None
        for _ in range(13):
            result = request(
                port, "POST", "/api/chat", body=json.dumps({"message": "hi"}),
                headers={"Content-Type": "application/json",
                         "X-ASH-Token": token},
            )
        assert result[0] == 429


def test_conversation_export_and_confirmed_clear_are_authenticated(monkeypatch):
    saved = [{"role": "user", "content": "private note"}]
    cleared = []
    monkeypatch.setattr(server, "load_conversation_history", lambda: saved)
    monkeypatch.setattr(server, "clear_conversation_history", lambda: cleared.append(True))
    with running_server() as port:
        status, _, body = request(port, "GET", "/api/conversation/export")
        assert status == 200
        assert json.loads(body)["messages"] == saved
        status, _, _ = request(
            port, "POST", "/api/conversation/clear", body="{}",
            headers={"Content-Type": "application/json"},
        )
        assert status == 400
        status, _, body = request(
            port, "POST", "/api/conversation/clear",
            body=json.dumps({"confirm": True}),
            headers={"Content-Type": "application/json"},
        )
        assert status == 200 and json.loads(body)["cleared"] is True
        assert cleared == [True]


def test_app_js_is_served():
    with running_server() as port:
        status, headers, body = request(port, "GET", "/js/app.js")
    assert status == 200
    assert headers["Content-Type"].startswith("application/javascript")
    assert b"serviceWorker" in body


STATIC_MIME_CASES = {
    "/js/api.js": "application/javascript",
    "/js/chat.js": "application/javascript",
    "/css/theme.css": "text/css",
    "/css/glass.css": "text/css",
    "/css/responsive.css": "text/css",
    "/manifest.json": "application/manifest+json",
    "/sw.js": "application/javascript",
    "/assets/icons/icon-192.png": "image/png",
    "/assets/icons/icon-512.png": "image/png",
    "/assets/logo.svg": "image/svg+xml",
}


def test_all_whitelisted_assets_served_with_correct_mime():
    with running_server() as port:
        for path, mime in STATIC_MIME_CASES.items():
            status, headers, body = request(port, "GET", path)
            assert status == 200, path
            assert headers["Content-Type"].startswith(mime), path
            assert body, path


def test_static_whitelist_rejects_traversal_and_unknown_paths():
    rejected = [
        "/js/../server.py",
        "/js/%2e%2e/server.py",
        "/%2e%2e/config.toml",
        "/js/evil.js",
        "/__init__.py",
        "/css/../js/app.js",
        "/assets/logo.svg/../index.html",
        "/pyproject.toml",
    ]
    with running_server() as port:
        for path in rejected:
            status, _, _ = request(port, "GET", path)
            assert status == 404, (path, status)


def test_service_worker_shell_matches_whitelist():
    worker = web_text("sw.js")
    shell = re.findall(r"'(/[^']*)'", worker.split("];", 1)[0])
    servable = set(server.STATIC_TEXT) | set(server.STATIC_BYTES) | {"/"}
    for entry in shell:
        assert entry in servable, f"SHELL entry {entry} is not servable"
    for entry in ("/js/api.js", "/js/chat.js", "/js/app.js",
                  "/css/theme.css", "/css/glass.css", "/css/responsive.css",
                  "/manifest.json"):
        assert entry in shell, f"SHELL missing {entry}"


def test_proposal_content_and_decision_endpoints(tmp_path):
    from automation import approval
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
    assert payload["state_error"] == "Local runtime state is unavailable."


def test_light_theme_component_overrides_and_contrast_fixes():
    components_css = web_text("css/components.css")
    theme_css = web_text("css/theme.css")
    responsive_css = web_text("css/responsive.css")
    # Light mode must override the hardcoded dark SOG surfaces/colors.
    assert "body.light" in components_css
    assert "--sog-green: #0b6b3a" in components_css
    assert "--sog-red: #b3261e" in components_css
    # Long unbroken text must wrap in chat bubbles.
    assert "overflow-wrap: anywhere" in theme_css
    # The gradient send button / BETA badge must not use white text on the
    # light gradient (contrast failure in dark mode).
    assert "color: #04223a" in theme_css
    # Static glass fallback must use the themed surface, not a hardcoded dark rgba.
    assert "rgba(24,24,30,.96)" not in components_css
    assert "rgba(9, 18, 38" not in responsive_css


def test_frontend_busy_state_and_workspace_render_guard():
    js = web_text("js/app.js")
    # The refresh button must give feedback while a refresh is in flight.
    assert "Refreshing…" in js
    assert "refreshBtn.textContent = 'Refresh status'" in js
    # Workspace memory re-render must skip unchanged data.
    assert "list.dataset.renderSignature === signature" in js
    # Status live regions must only be updated on change.
    assert "function setTextIfChanged" in js
    # The checkout URL carries only the server's order-scoped capability;
    # the session token must never be appended to a URL.
    assert "token=' + encodeURIComponent(ASH_TOKEN)" not in js
    assert "location.origin + order.url" in js
    # Constant-time comparison must tolerate non-ASCII header values.
    server_src = (ROOT / "ash_ui" / "server.py").read_text(encoding="utf-8")
    assert "def constant_time_equal" in server_src


def test_constant_time_equal_handles_non_ascii():
    import hmac as _hmac

    from ash_ui.server import constant_time_equal
    assert constant_time_equal("é", "é") is True
    assert constant_time_equal("é", "e") is False
    assert constant_time_equal("", "") is True
    assert constant_time_equal(None, "x") is False
    # It must not raise for non-ASCII (hmac.compare_digest raises TypeError
    # when given two str with non-ASCII).
    import pytest
    with pytest.raises(TypeError):
        _hmac.compare_digest("é", "é")


def test_frontend_completion_contract():
    html = server.index_html()
    js = web_text("js/app.js")
    worker = web_text("sw.js")
    theme_css = web_text("css/theme.css")
    # Pre-paint theme restore loads before the stylesheets and is cached.
    assert html.index("/js/theme-init.js") < html.index("/css/theme.css")
    assert "/js/theme-init.js" in worker
    assert "/js/theme-init.js" in server.STATIC_TEXT
    assert "html.theme-light body" in theme_css
    assert "color-scheme: dark" in theme_css
    assert "color-scheme: light" in theme_css
    assert "document.documentElement.classList.toggle('theme-light'" in js
    assert "meta[name=\"theme-color\"]" in js
    # Valid heading structure: sr-only h1, styled span brand title.
    assert '<h1 class="sr-only">ASH</h1>' in html
    assert "<h1>ASH" not in html
    assert 'class="brand-title"' in html
    assert ".brand-title" in theme_css
    # Workspace is no longer a live region; screen changes focus its heading.
    assert 'id="workspace" hidden aria-live' not in html
    assert 'id="workspaceTitle" tabindex="-1"' in html
    assert "$('workspaceTitle')?.focus({ preventScroll: true })" in js
    # More sheet: inert background + focus restore.
    assert "setAttribute('inert', '')" in js
    assert "removeAttribute('inert')" in js
    assert "focusInside" in js
    # Clipboard fallback restores focus; stepper announces and disables bounds.
    assert "previousFocus.focus({ preventScroll: true })" in js
    assert "minus.disabled = v <= 3; plus.disabled = v >= 20;" in js
    assert "Loading source…" in js
    # Tiny-type floor (no 8px badges).
    assert ".badge { font-size: 11px;" in theme_css


def test_android_voice_permission_flow():
    kotlin = (ROOT / "android/app/src/main/java/com/antigem/ashnative/MainActivity.kt").read_text(encoding="utf-8")
    # Permission grant resumes listening without a second tap.
    assert "onRequestPermissionsResult" in kotlin
    assert "micConsentPending" in kotlin
    # A missing recognizer must fail cleanly instead of reporting success.
    assert "val activeRecognizer = recognizer ?: return false" in kotlin


def test_unified_redesign_contract():
    html = server.index_html()
    js = web_text("js/app.js")
    components_css = web_text("css/components.css")
    theme_css = web_text("css/theme.css")
    # Inline SVG sprite replaces unicode/emoji iconography.
    for symbol in ("i-home", "i-memory", "i-agents", "i-automation", "i-tasks",
                   "i-images", "i-settings", "i-about", "i-mic", "i-search",
                   "i-sun", "i-moon", "i-volume"):
        assert f'id="{symbol}"' in html, symbol
    for glyph in ("⌂", "◉", "✧", "↻", "▤", "▧", "ⓘ", "⋯", "🎙", "⌕"):
        assert glyph not in html
    assert '<svg class="ic" aria-hidden="true"><use href="#i-mic"/></svg>' in html
    # Settings and Automation are primary nav buttons on desktop (out of overflow).
    assert 'data-screen="settings"' in html
    assert 'data-screen="automation"' in html
    # Home status strip + Activity strip (real counts only).
    assert 'id="homeStatusDetails"' in html
    assert 'id="homeActivity"' in html
    assert "setTextIfChanged($('homeActivity')" in js
    # Panels relocated with IDs intact for Settings composition.
    for panel_id in ("panelPersonality", "panelTools", "panelSystem",
                     "panelAgent", "panelTrace", "panelPulse"):
        assert f'id="{panel_id}"' in html
    assert "restoreSidebarPanels" in js
    assert "personalityPanel" in js and "toolsPanel" in js
    # Structured cards: per-endpoint allowlists, no silent field loss.
    assert "const CARD_FIELDS = {" in js
    for kind in ("workers:", "tasks:", "jobs:", "proposals:"):
        assert kind in js
    assert "renderObjectFields" in js
    assert "detail.join('\\n\\n')" in js
    # Single privacy copy source for Settings + About.
    assert js.count("PRIVACY_POLICY_LINES") >= 3
    # Reduce-motion manual setting (in addition to the OS preference).
    assert "function applyReduceMotion" in js
    assert "id = 'reduceMotionSwitch'" in js
    assert "body.reduce-motion" in web_text("css/responsive.css")
    # Payments section shows boolean config status only.
    assert "razorpay_key_set" in js
    assert "paymentsCard" in js
    # Motion discipline: no overshoot springs, no infinite dot/wave loops.
    assert "cubic-bezier(.34,1.56,.64,1)" not in components_css
    assert "cubic-bezier(.2,.9,.2,1.4)" not in components_css
    assert "@keyframes sogWave" not in components_css
    assert "animation: pulse" not in theme_css
    assert "scaleX(" in js  # progress bars animate transform, not width
    assert "fill.style.transform" in js
    # Orb-wrap no longer consumes a backdrop-filter surface.
    assert 'class="orb-wrap lg-glass"' not in html


def test_live_session_contract():
    html = server.index_html()
    js = web_text("js/app.js")
    glass_css = web_text("css/glass.css")
    # Live layer exists inside chat; dock orb is a real button.
    assert 'id="liveSession"' in html
    assert 'id="liveOrb"' in html
    assert 'id="liveCaption"' in html
    assert 'id="liveEnd"' in html and 'id="liveMute"' in html
    assert '<button type="button" class="orb" id="assistantOrb"' in html
    # State machine driven by real lifecycle with generation-token guards.
    for token in ("function enterLive()", "function stopLive()",
                  "function startDictation(gen)", "scheduleLiveTurn",
                  "stopLiveAudio", "liveGen++", "speechSynthesis.cancel()",
                  "stopSpeaking", "setAttribute('inert', '')",
                  "removeAttribute('inert')"):
        assert token in js, token
    # FLIP morph scales a fixed-size orb (no animated width/height layout).
    assert "cubic-bezier(.22,1,.36,1)" in js
    assert ".live-session" in glass_css
    assert '[data-state="speaking"]' in glass_css
    assert '[data-state="interrupted"]' in glass_css
    assert "liveRing" in glass_css
    # Interim captions distinct from final submit path.
    assert "result.isFinal" in js
    assert "scheduleLiveTurn(gen, 350)" in js
    # Navigating away must stop the session (never run behind a hidden chat),
    # and navigation surfaces are inert while live.
    assert "if (liveActive) stopLive();" in js
    assert "aside.sidebar, nav.tabbar, main.workspace" in js


def test_infra_status_requires_session_token():
    with running_server() as port:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/infra/status")
        response = conn.getresponse()
        body = response.read()
        conn.close()
        assert response.status == 401
        assert b"Missing or invalid session token" in body


def test_infra_status_rejects_cross_origin():
    with running_server() as port:
        token = session_token(port)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request(
            "GET", "/api/infra/status",
            headers={"X-ASH-Token": token, "Origin": "http://evil.example.com"},
        )
        response = conn.getresponse()
        response.read()
        conn.close()
        assert response.status == 403


def test_infra_status_rejects_mutation_methods():
    with running_server() as port:
        token = session_token(port)
        headers = {"X-ASH-Token": token}
        for method in ("PUT", "DELETE", "PATCH"):
            status, _, _ = request(port, method, "/api/infra/status", headers=headers)
            assert status == 405, method


def test_infra_status_payload_shape():
    with running_server() as port:
        token = session_token(port)
        status, headers, body = request(
            port, "GET", "/api/infra/status", headers={"X-ASH-Token": token}
        )
        assert status == 200
        assert headers["Content-Type"].startswith("application/json")
        payload = json.loads(body)
        for key in (
            "zero_paid_mode", "offline_capable", "local_max_ram_mb",
            "local_preferred_model", "resource", "providers", "quota",
        ):
            assert key in payload, key
        assert isinstance(payload["providers"], dict)
        assert isinstance(payload["quota"], dict)
        assert "providers" in payload["quota"]
        # No secrets/keys are rendered.
        dumped = json.dumps(payload).lower()
        for needle in ("secret", "api_key", "access_token", "session_token",
                       "sk-", "gsk_", "ai_za", "bearer"):
            assert needle not in dumped, needle


def test_agents_registry_api_is_token_gated_and_read_only():
    httpd = server.create_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_port
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/agents")
        assert conn.getresponse().status == 401
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/agents", headers={"X-ASH-Token": session_token(port)})
        response = conn.getresponse()
        data = json.loads(response.read())
        conn.close()
        assert response.status == 200
        agents = data["agents"]
        assert agents
        for agent in agents:
            assert {"id", "name", "capabilities", "tools", "context_scope"} <= set(agent)
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def test_agents_overview_api_is_token_gated_and_real():
    httpd = server.create_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_port
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/agents/overview")
        assert conn.getresponse().status == 401
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/agents/overview", headers={"X-ASH-Token": session_token(port)})
        response = conn.getresponse()
        data = json.loads(response.read())
        conn.close()
        assert response.status == 200
        assert isinstance(data.get("agents"), list) and data["agents"]
        agent = data["agents"][0]
        assert "permissions" in agent
        assert {"tools", "context_scope"} <= set(agent["permissions"].keys())
        assert "progress" in agent
        assert "active_workers" in agent["progress"]
        assert "run_steps" in agent["progress"]
        assert "assigned_steps" in agent["progress"]["run_steps"]
        assert "recent_runs" in agent["progress"]["run_steps"]
        assert isinstance(data.get("summary"), dict)
        for key in ("workers", "tasks", "jobs", "proposals", "runs"):
            assert key in data["summary"]
        assert isinstance(data.get("runs"), list)
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def test_agents_run_detail_api_is_read_only_and_bounded():
    httpd = server.create_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_port
    try:
        # invalid id rejected
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/agents/run?id=../bad", headers={"X-ASH-Token": session_token(port)})
        response = conn.getresponse(); response.read(); conn.close()
        assert response.status == 400

        # missing run is 404
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/agents/run?id=missing-run", headers={"X-ASH-Token": session_token(port)})
        response = conn.getresponse(); body = json.loads(response.read()); conn.close()
        assert response.status == 404
        assert "error" in body

        # runs list endpoint works
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/agents/runs", headers={"X-ASH-Token": session_token(port)})
        response = conn.getresponse(); data = json.loads(response.read()); conn.close()
        assert response.status == 200
        assert isinstance(data.get("runs"), list)
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def test_agents_runs_present_execution_state(tmp_path, monkeypatch):
    runs_dir = tmp_path / "workforce"
    runs_dir.mkdir()
    (runs_dir / "run-a.json").write_text(json.dumps({
        "run_id": "run-a", "title": "Alpha run", "status": "running",
        "results": {
            "step-1": {"agent": "test-engineer", "status": "ok", "duration_ms": 12},
            "step-2": {"agent": "test-engineer", "status": "failed", "reason": "boom"},
            "step-3": {"agent": "writer", "status": "running"},
        },
    }), encoding="utf-8")
    (runs_dir / "run-b.json").write_text(json.dumps({
        "id": "run-b", "status": "completed",
        "steps": [{"id": "s1", "status": "completed"}, {"id": "s2", "status": "done"}],
        "updated_at": "2026-12-20T10:00:00Z",
    }), encoding="utf-8")
    # A results map must win over a stale legacy steps list (no `or` mixing).
    (runs_dir / "run-c.json").write_text(json.dumps({
        "run_id": "run-c", "status": "failed",
        "results": {"only": {"agent": "tester", "status": "failed"}},
        "steps": [{"id": "x", "status": "done"}, {"id": "y", "status": "done"}],
    }), encoding="utf-8")
    (runs_dir / "broken.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(server, "_workforce_runs_dir", lambda: runs_dir)

    httpd = server.create_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_port
    token = session_token(port)

    def get(path):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", path, headers={"X-ASH-Token": token})
        response = conn.getresponse()
        data = json.loads(response.read())
        conn.close()
        return response.status, data

    try:
        status, data = get("/api/agents/runs")
        assert status == 200
        runs = {run["id"]: run for run in data["runs"]}
        assert set(runs) == {"run-a", "run-b", "run-c"}  # malformed file skipped
        alpha = runs["run-a"]
        assert alpha["steps_total"] == 3
        assert alpha["steps_done"] == 1
        assert alpha["steps_failed"] == 1
        assert alpha["steps_active"] == 1
        assert alpha["updated_at"]  # file mtime fallback, never empty
        assert runs["run-b"]["steps_total"] == 2
        assert runs["run-b"]["steps_done"] == 2
        assert runs["run-b"]["updated_at"] == "2026-12-20T10:00:00Z"
        assert runs["run-c"]["steps_total"] == 1
        assert runs["run-c"]["steps_done"] == 0  # stale legacy steps not counted

        status, detail = get("/api/agents/run?id=run-a")
        assert status == 200
        run = detail["run"]
        assert run["steps_total"] == 3
        assert run["steps_done"] == 1
        assert run["steps_failed"] == 1
        assert run["steps_active"] == 1
        by_id = {step["id"]: step for step in run["steps"]}
        assert by_id["step-2"]["reason"] == "boom"
        assert by_id["step-1"]["agent"] == "test-engineer"

        status, overview = get("/api/agents/overview")
        assert status == 200
        tester = next(a for a in overview["agents"] if a["id"] == "test-engineer")
        stats = tester["progress"]["run_steps"]
        assert stats["assigned_steps"] == 2
        assert stats["ok"] == 1
        assert stats["failed"] == 1
        assert stats["recent_runs"][0]["run_id"] == "run-a"
        # The overview summary and the dedicated endpoint agree.
        assert {run["id"] for run in overview["runs"]} == set(runs)
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def test_recent_runs_are_surfaced_with_execution_state():
    html = server.index_html()
    app = web_text("js/app.js")
    css = web_css()
    assert 'id="homeRuns"' in html
    assert "/api/agents/runs" in app
    assert "renderRecentRuns" in app
    assert "runCard(run)" in app
    assert "renderRunDetail" in app
    # Progress is a real ARIA progressbar whose value comes from step counts.
    assert "setAttribute('role', 'progressbar')" in app
    assert "setAttribute('aria-valuenow'" in app
    # Status text is a mapping of real states, not a hardcoded "running" label.
    for label in ("'Completed'", "'Running'", "'Failed'", "'Queued'", "'Cancelled'"):
        assert label in app, label
    # Detail view presents per-step state instead of dumping raw JSON.
    assert "JSON.stringify(detail.run || detail, null, 2)" not in app
    assert "step.reason" in app
    assert ".run-track" in css and ".run-fill" in css
    assert ".run-step" in css


def test_mobile_tabbar_scrolls_instead_of_wrapping():
    html = server.index_html()
    css = web_css()
    tabbar = html.split('class="tabbar lg-glass"', 1)[1].split("</nav>", 1)[0]
    buttons = tabbar.count("<button")
    assert buttons >= 9  # every screen plus More
    # A fixed column count smaller than the button count wrapped the bar onto
    # a second row; the strip must flow and scroll horizontally instead.
    assert "grid-template-columns: repeat(8" not in css
    assert "grid-auto-flow: column" not in css  # no narrow-only special case
    mobile = css.split("@media (max-width: 860px)", 1)[1]
    tabbar_css = mobile.split(".tabbar {", 1)[1].split("}", 1)[0]
    assert "display: flex" in tabbar_css
    assert "overflow-x: auto" in tabbar_css
    assert "flex: 1 0 44px" in mobile


def test_conversations_api_lifecycle():
    httpd = server.create_server("127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_port
    token = session_token(port)

    def call(method, path, payload=None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            body = json.dumps(payload) if payload is not None else None
            headers = {"X-ASH-Token": token}
            if body is not None:
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/conversations")
        assert conn.getresponse().status == 401
        conn.close()

        status, data = call("GET", "/api/conversations")
        assert status == 200
        active = data["active"]
        assert active and isinstance(data["messages"], list)
        assert data["message_limit"] == 30

        status, created = call("POST", "/api/conversations/new", {})
        assert status == 200
        assert created["active"] and created["active"] != active

        status, listed = call("GET", "/api/conversations")
        assert status == 200
        assert any(item["id"] == active for item in listed["conversations"])

        status, deleted = call(
            "POST", "/api/conversations/delete",
            {"id": created["active"], "confirm": True},
        )
        assert status == 200
        assert deleted["active"] == active

        status, renamed = call(
            "POST", "/api/conversations/rename", {"id": active, "title": "Renamed"},
        )
        assert status == 200 and renamed["conversation"]["title"] == "Renamed"

        status, _ = call("POST", "/api/conversations/open", {"id": "../etc"})
        assert status == 400
        status, _ = call("POST", "/api/conversations/open", {"id": "conv_unknown1"})
        assert status == 404
        status, _ = call("POST", "/api/conversations/delete", {"id": active})
        assert status == 400  # explicit confirmation required

        # Clearing empties the current conversation; other saved ones stay.
        status, _ = call("POST", "/api/conversation/clear", {"confirm": True})
        assert status == 200
        status, after = call("GET", "/api/conversations")
        assert status == 200 and after["messages"] == []
    finally:
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def test_handler_socket_timeout_is_bounded():
    assert isinstance(server.Handler.timeout, (int, float))
    assert 0 < server.Handler.timeout <= 300
