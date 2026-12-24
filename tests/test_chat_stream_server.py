"""Hermetic tests for POST /api/chat/stream (SSE) in ash_ui.server.

Starts a real loopback server on a free port and stubs
``ash_ui.server.chat_stream`` so no provider/network is involved.
"""

import http.client
import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ash_ui import server  # noqa: E402
from providers.llm import StreamInterrupted  # noqa: E402


def _start_server():
    httpd = server.create_server("127.0.0.1", 0)
    port = httpd.server_port
    token = httpd.ash_session_token
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, port, token


def _post_raw(port, token, path, payload, extra_headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        headers = {"X-ASH-Token": token, "Content-Type": "application/json"}
        if extra_headers:
            headers.update(extra_headers)
        conn.request("POST", path, body=json.dumps(payload).encode(),
                     headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.getheader("Content-Type"), resp.read().decode("utf-8")
    finally:
        conn.close()


def _parse_sse(body):
    events = []
    for frame in body.split("\n\n"):
        if not frame.strip():
            continue
        event, data = None, None
        for line in frame.splitlines():
            if line.startswith("event: "):
                event = line[len("event: "):]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: "):])
        events.append((event, data))
    return events


def test_chat_stream_emits_delta_and_done(monkeypatch):
    def fake_stream(question, input_mode="text", cancel_event=None):
        assert question == "hi there"
        assert input_mode == "text"
        yield "Hello "
        yield "world"

    monkeypatch.setattr(server, "chat_stream", fake_stream)
    httpd, port, token = _start_server()
    try:
        status, ctype, body = _post_raw(
            port, token, "/api/chat/stream", {"message": "hi there"})
        assert status == 200, body
        assert ctype.startswith("text/event-stream"), ctype
        events = _parse_sse(body)
        assert events[:2] == [("delta", {"text": "Hello "}),
                              ("delta", {"text": "world"})]
        assert events[-1][0] == "done"
        assert events[-1][1]["reply"] == "Hello world"
    finally:
        httpd.shutdown()


def test_chat_stream_interrupted_emits_error_with_partial(monkeypatch):
    def fake_stream(question, input_mode="text", cancel_event=None):
        yield "Hello "
        raise StreamInterrupted(
            partial="Hello ", provider="x", error=RuntimeError("boom"))

    monkeypatch.setattr(server, "chat_stream", fake_stream)
    httpd, port, token = _start_server()
    try:
        status, _, body = _post_raw(
            port, token, "/api/chat/stream", {"message": "hi"})
        assert status == 200, body
        events = _parse_sse(body)
        assert events[0] == ("delta", {"text": "Hello "})
        assert events[-1][0] == "error"
        assert events[-1][1]["partial"] == "Hello "
        # Sanitized like /api/chat: exception type only, no upstream text.
        assert "RuntimeError" in events[-1][1]["error"]
        assert "boom" not in body
        assert all(event != "done" for event, _ in events)
    finally:
        httpd.shutdown()


def test_chat_stream_missing_message_is_400(monkeypatch):
    monkeypatch.setattr(
        server, "chat_stream",
        lambda q, input_mode="text", cancel_event=None: iter(()))
    httpd, port, token = _start_server()
    try:
        status, _, body = _post_raw(port, token, "/api/chat/stream", {})
        assert status == 400, body
        status, _, body = _post_raw(
            port, token, "/api/chat/stream", {"message": "   "})
        assert status == 400, body
    finally:
        httpd.shutdown()


def test_chat_stream_requires_session_token(monkeypatch):
    monkeypatch.setattr(
        server, "chat_stream",
        lambda q, input_mode="text", cancel_event=None: iter(["x"]))
    httpd, port, _token = _start_server()
    try:
        status, _, body = _post_raw(
            port, "wrong-token", "/api/chat/stream", {"message": "hi"})
        assert status == 401, body
    finally:
        httpd.shutdown()
