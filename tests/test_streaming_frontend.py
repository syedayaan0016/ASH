"""Frontend streaming: SSE parser behaviour (node) and opt-in wiring.

Hermetic: the parser runs in node against frontend/js/chat.js; no browser.
app.js/chat.js are only inspected as text here.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def web_text(name):
    return (ROOT / "frontend" / name).read_text(encoding="utf-8")


def _node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    return node


def _run_node(script):
    result = subprocess.run(
        [_node(), "-e", script, str(ROOT / "frontend" / "js" / "chat.js")],
        capture_output=True, text=True, timeout=30, check=True,
    )
    return json.loads(result.stdout)


def test_sse_parser_handles_split_frames():
    harness = (
        "const fs = require('fs');"
        "eval(fs.readFileSync(process.argv[1], 'utf8'));"
        "const chunks = ["
        "'event: delta\\ndata: {\"text\": \"Hel\"}\\n\\nevent: del',"
        "'ta\\ndata: {\"text\": \"lo \"}\\n\\n"
        "event: done\\ndata: {\"reply\": \"Hello world\", \"provider\": \"x\"}\\n\\n'];"
        "process.stdout.write(JSON.stringify([...parseSSEFrames(chunks)]));"
    )
    events = _run_node(harness)
    assert events == [
        {"event": "delta", "data": {"text": "Hel"}},
        {"event": "delta", "data": {"text": "lo "}},
        {"event": "done", "data": {"reply": "Hello world", "provider": "x"}},
    ]


def test_sse_parser_incremental_push_and_error_frame():
    harness = (
        "const fs = require('fs');"
        "eval(fs.readFileSync(process.argv[1], 'utf8'));"
        "const p = createSSEParser();"
        "const out = [];"
        "out.push(...p.push('event: delta\\ndata: {\"text\": \"Hi \"}\\n'));"
        "out.push(...p.push('\\nevent: error\\ndata: {\"error\": \"boom\","
        " \"partial\": \"Hi \"}\\n\\n'));"
        "out.push(...p.flush());"
        "process.stdout.write(JSON.stringify(out));"
    )
    events = _run_node(harness)
    assert events == [
        {"event": "delta", "data": {"text": "Hi "}},
        {"event": "error", "data": {"error": "boom", "partial": "Hi "}},
    ]


def test_streaming_is_opt_in_and_falls_back_to_plain_chat():
    app = web_text("js/app.js")
    # Default OFF; only an explicit opt-in enables the streaming path.
    assert "window.ASH_STREAMING = false" in app
    assert "window.ASH_STREAMING === true" in app
    assert "/api/chat/stream" in app
    # Plain-JSON / older-server fallback stays on the existing flow.
    assert "text/event-stream" in app
    assert "chatFallback" in app
    assert "api('/api/chat'" in app
    # Abort path is preserved for the Stop button.
    assert "activeController" in app


def test_sse_parser_is_pure_no_dom():
    chat = web_text("js/chat.js")
    parser_section = chat.split("function createSSEParser")[1].split("function messagePlainText")[0]
    assert "document." not in parser_section
    assert "innerHTML" not in parser_section
