"""Transports for the MCP client: streamable HTTP and stdio.

Standard library only. Every message is JSON-RPC 2.0; HTTP responses may be
plain JSON or server-sent events, as the MCP specification allows.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

from mcp_hub.protocol import MCPProtocolError, MCPTransportError

_MAX_MESSAGE_BYTES = 8 * 1024 * 1024
_STDERR_LINES = 40
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_EOF = object()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: headers and the JSON body must not be replayed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise MCPTransportError(
            f"MCP server tried to redirect to {urllib.parse.urlsplit(newurl).hostname or 'another host'}"
        )


def _parse_sse_messages(text: str) -> list:
    """Extract JSON payloads from an SSE body (``data:`` lines)."""
    messages = []
    data_lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        if not line:
            if data_lines:
                payload = "\n".join(data_lines)
                data_lines = []
                try:
                    messages.append(json.loads(payload))
                except json.JSONDecodeError:
                    raise MCPProtocolError("SSE event is not valid JSON")
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        if field == "data":
            data_lines.append(value.removeprefix(" "))
    if data_lines:
        try:
            messages.append(json.loads("\n".join(data_lines)))
        except json.JSONDecodeError:
            raise MCPProtocolError("SSE event is not valid JSON")
    return messages


class HttpTransport:
    """MCP Streamable HTTP transport (JSON or SSE responses)."""

    kind = "http"

    def __init__(self, url: str, headers: dict | None = None, *, timeout: float = 30.0):
        try:
            parsed = urllib.parse.urlsplit(str(url))
        except ValueError as error:
            raise MCPTransportError("HTTP transport needs a valid http(s) URL") from error
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise MCPTransportError("HTTP transport needs an http(s) URL")
        self.url = url
        self.headers = dict(headers or {})
        self.timeout = timeout
        self.session_id: str | None = None
        self.protocol_version: str | None = None
        self._lock = threading.Lock()
        self._closed = False

    def _request_headers(self) -> dict:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        headers.update(self.headers)
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self.protocol_version:
            headers["MCP-Protocol-Version"] = self.protocol_version
        return headers

    def _post(self, message: dict):
        if self._closed:
            raise MCPTransportError("transport is closed")
        body = json.dumps(message, ensure_ascii=False).encode("utf-8")
        if len(body) > _MAX_MESSAGE_BYTES:
            raise MCPTransportError("message too large")
        request = urllib.request.Request(
            self.url, data=body, headers=self._request_headers(), method="POST",
        )
        handlers = [_NoRedirect()]
        if urllib.parse.urlsplit(self.url).hostname in _LOOPBACK_HOSTS:
            # A local MCP server is never reached through a proxy.
            handlers.append(urllib.request.ProxyHandler({}))
        opener = urllib.request.build_opener(*handlers)
        try:
            with opener.open(request, timeout=self.timeout) as response:
                session = response.headers.get("Mcp-Session-Id")
                if session:
                    self.session_id = session
                if response.status == 202:
                    return None
                content_type = (response.headers.get("Content-Type") or "").lower()
                raw = response.read(_MAX_MESSAGE_BYTES)
        except urllib.error.HTTPError as error:
            detail = ""
            try:
                detail = error.read(400).decode("utf-8", "replace")
            except OSError:
                pass
            raise MCPTransportError(
                f"HTTP {error.code} from MCP server: {detail[:300]}"
            ) from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise MCPTransportError(f"MCP HTTP request failed: {error}") from error
        if not raw:
            return None
        text = raw.decode("utf-8", "replace")
        if "text/event-stream" in content_type:
            messages = _parse_sse_messages(text)
        else:
            try:
                messages = [json.loads(text)]
            except json.JSONDecodeError as error:
                raise MCPProtocolError("HTTP response is not JSON") from error
        expected = message.get("id")
        for candidate in messages:
            if isinstance(candidate, dict) and candidate.get("id") == expected:
                return candidate
        for candidate in messages:
            if isinstance(candidate, dict) and "id" not in candidate:
                # Server notification; keep it out of the response path.
                continue
        if expected is None:
            return None
        raise MCPProtocolError("no response matching the request id")

    def send(self, message: dict):
        # HTTP requests are independent connections, so they may run in
        # parallel; only the session id is shared and updated atomically.
        return self._post(message)

    def close(self) -> None:
        self._closed = True

    def describe(self) -> dict:
        parsed = urllib.parse.urlsplit(self.url)
        return {"kind": "http", "host": parsed.hostname, "port": parsed.port,
                "path": parsed.path, "has_session": bool(self.session_id)}


class StdioTransport:
    """MCP stdio transport: newline-delimited JSON over a child process."""

    kind = "stdio"

    # A child server needs a working runtime, not the hub's credentials.
    # Anything else (API keys, tokens, payment secrets) must be declared
    # explicitly in the server's ``env`` block in mcp_servers.json.
    _ENV_ALLOWLIST = (
        "PATH", "HOME", "TMPDIR", "TEMP", "TMP", "LANG", "LANGUAGE",
        "LC_ALL", "LC_CTYPE", "LC_MESSAGES", "TERM", "USER", "LOGNAME",
        "SHELL", "PWD", "PREFIX", "LD_LIBRARY_PATH", "ANDROID_DATA",
        "ANDROID_ROOT", "ANDROID_STORAGE", "EXTERNAL_STORAGE",
    )

    @classmethod
    def child_env(cls, extra: dict | None = None) -> dict:
        env = {name: os.environ[name] for name in cls._ENV_ALLOWLIST
               if name in os.environ}
        env.setdefault("PATH", os.defpath)
        env.update({str(k): str(v) for k, v in (extra or {}).items()})
        return env

    def __init__(self, command, *, env: dict | None = None, cwd: str | None = None,
                 timeout: float = 30.0):
        if isinstance(command, str):
            command = [command]
        if not isinstance(command, (list, tuple)) or not command:
            raise MCPTransportError("stdio transport needs a command")
        merged_env = self.child_env(env)
        try:
            self._process = subprocess.Popen(
                [str(part) for part in command],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                cwd=cwd, env=merged_env, text=True, bufsize=1,
            )
        except OSError as error:
            raise MCPTransportError(f"could not start MCP server: {error}") from error
        self.timeout = timeout
        # Bounded: a flooding server applies back-pressure instead of
        # growing the hub process without limit.
        self._queue: queue.Queue = queue.Queue(maxsize=2000)
        self._stderr = deque(maxlen=_STDERR_LINES)
        self._lock = threading.Lock()
        self._closed = False
        threading.Thread(target=self._read_stdout, daemon=True,
                         name="mcp-stdio-out").start()
        threading.Thread(target=self._read_stderr, daemon=True,
                         name="mcp-stdio-err").start()

    def _enqueue(self, item) -> None:
        while True:
            try:
                self._queue.put(item, timeout=0.5)
                return
            except queue.Full:
                if self._closed:
                    return

    def _read_stdout(self) -> None:
        stream = self._process.stdout
        if stream is None:
            self._enqueue(_EOF)
            return
        for line in stream:
            self._enqueue(line)
        self._enqueue(_EOF)

    def _read_stderr(self) -> None:
        stream = self._process.stderr
        if stream is None:
            return
        for line in stream:
            self._stderr.append(line.rstrip("\n")[:400])

    def stderr_tail(self) -> list:
        return list(self._stderr)

    def send(self, message: dict):
        if self._closed:
            raise MCPTransportError("transport is closed")
        line = json.dumps(message) + "\n"
        with self._lock:
            if self._process.poll() is not None:
                raise MCPTransportError(
                    f"MCP server exited with code {self._process.returncode}"
                )
            try:
                self._process.stdin.write(line)
                self._process.stdin.flush()
            except (BrokenPipeError, OSError) as error:
                raise MCPTransportError(f"MCP server pipe closed: {error}") from error
            if "id" not in message:
                return None
            while True:
                try:
                    raw = self._queue.get(timeout=self.timeout)
                except queue.Empty:
                    raise MCPTransportError("timed out waiting for MCP server") from None
                if raw is _EOF:
                    raise MCPTransportError("MCP server closed its output")
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    candidate = json.loads(raw)
                except json.JSONDecodeError:
                    continue  # servers sometimes log to stdout; never trust it
                if isinstance(candidate, dict) and candidate.get("id") == message["id"]:
                    return candidate
                # Notifications and unrelated responses are dropped.

    def close(self) -> None:
        self._closed = True
        process = self._process
        if process.poll() is None:
            try:
                process.stdin.close()
            except OSError:
                pass
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()

    def describe(self) -> dict:
        return {"kind": "stdio", "command": self._process.args[0] if self._process.args else ""}
