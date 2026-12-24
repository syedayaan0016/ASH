"""MCP server registry: configuration, metadata, health and tool cache.

The registry never stores a credential in plain text in a report: header
values may reference environment variables (``${NAME}``), and public views
list header *names* and whether they resolved, never their values.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import urllib.parse
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

from mcp_hub import protocol

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "mcp_servers.json"
STATE_DIR = PROJECT_ROOT / "automation" / "state" / "mcp"

_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")
_HEADER_NAME_RE = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]{1,256}")
_TRANSPORTS = frozenset({"http", "stdio"})
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_PERMISSION_LEVELS = frozenset({"read", "write", "publish", "payment", "destroy"})
_ALLOWED_SERVER_KEYS = frozenset({
    "transport", "url", "command", "cwd", "env", "headers",
    "enabled", "timeout", "description", "studio", "permissions",
})
_ALLOWED_TOP_KEYS = frozenset({"servers", "allowed_hosts", "_comment"})
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_HOST_RE = re.compile(r"^[A-Za-z0-9.:-]{1,253}$")

PUBLIC_STATUSES = ("available", "unavailable", "disabled", "unknown")


class RegistryError(ValueError):
    """Invalid MCP server configuration."""


def _has_control_chars(text: str) -> bool:
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text)


def _validate_http_url(name: str, url: str, allowed_hosts: frozenset) -> str:
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise RegistryError(f"server {name!r} needs an http(s) url")
    if _has_control_chars(url) or any(ch.isspace() for ch in url) or "\\" in url:
        raise RegistryError(f"server {name!r} has an invalid url")
    try:
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname
        parsed.port  # validates the port number
    except ValueError:
        raise RegistryError(f"server {name!r} has an invalid url") from None
    if parsed.scheme not in ("http", "https") or not host:
        raise RegistryError(f"server {name!r} needs an http(s) url")
    if parsed.username is not None or parsed.password is not None:
        raise RegistryError(
            f"server {name!r} url must not embed credentials; use an env reference in headers")
    host = host.lower()
    if host not in _LOOPBACK_HOSTS and host not in allowed_hosts:
        raise RegistryError(
            f"server {name!r} host {host!r} is not listed in allowed_hosts")
    return url


def _validate_command(name: str, command) -> tuple:
    if isinstance(command, str):
        command = [command]
    if not isinstance(command, (list, tuple)) or not command:
        raise RegistryError(f"server {name!r} needs a command")
    if len(command) > 64:
        raise RegistryError(f"server {name!r} command has too many arguments")
    parts = []
    for part in command:
        if not isinstance(part, str) or not part or len(part) > 4096:
            raise RegistryError(f"server {name!r} command parts must be non-empty strings")
        if "\x00" in part or _has_control_chars(part):
            raise RegistryError(f"server {name!r} command contains control characters")
        parts.append(part)
    executable = parts[0]
    if "/" in executable or "\\" in executable:
        if not os.path.isabs(executable):
            raise RegistryError(
                f"server {name!r} command path must be absolute or a bare executable name")
        if ".." in Path(executable).parts:
            raise RegistryError(f"server {name!r} command path must not contain '..'")
    elif executable in {".", ".."}:
        raise RegistryError(f"server {name!r} has an invalid command name")
    return tuple(parts)


def _validate_cwd(name: str, cwd) -> str | None:
    if cwd is None:
        return None
    if not isinstance(cwd, str) or not cwd or len(cwd) > 4096:
        raise RegistryError(f"server {name!r} cwd must be a path string")
    if "\x00" in cwd or _has_control_chars(cwd):
        raise RegistryError(f"server {name!r} cwd contains control characters")
    if not os.path.isabs(cwd) or ".." in Path(cwd).parts:
        raise RegistryError(f"server {name!r} cwd must be an absolute path without '..'")
    return cwd


def _validate_allowed_hosts(raw) -> frozenset:
    if raw is None:
        return frozenset()
    if not isinstance(raw, list) or len(raw) > 100:
        raise RegistryError("allowed_hosts must be a list of hostnames")
    hosts = set()
    for item in raw:
        if not isinstance(item, str) or not _HOST_RE.fullmatch(item):
            raise RegistryError(f"invalid allowed host: {item!r}")
        hosts.add(item.lower())
    return frozenset(hosts)


def _env_value(text: str) -> str:
    """Expand ${VAR} references from the environment (never from the config)."""
    return _ENV_RE.sub(lambda m: os.environ.get(m.group(1), ""), str(text))


def _missing_env(text: str) -> list:
    return [name for name in _ENV_RE.findall(str(text)) if not os.environ.get(name)]


def _redact(text: str) -> str:
    """Remove anything that looks like a credential from a public string."""
    text = re.sub(r"(?i)(authorization|bearer|token|api[-_]?key|secret|password)\s*[:=]\s*\S+",
                  r"\1=<redacted>", str(text))
    text = re.sub(r"\bsk-[A-Za-z0-9_-]{8,}", "<redacted>", text)
    text = re.sub(r"\b[0-9a-fA-F]{32,}\b", "<redacted>", text)
    return text[:500]


@dataclass(frozen=True)
class ServerConfig:
    name: str
    transport: str = "http"
    url: str = ""
    command: tuple = ()
    cwd: str | None = None
    env: dict = field(default_factory=dict)
    headers: dict = field(default_factory=dict)
    enabled: bool = True
    timeout: float = 30.0
    description: str = ""
    studio: str = ""
    permissions: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, name, data, *, allowed_hosts=None):
        if not isinstance(data, dict):
            raise RegistryError(f"server {name!r} must be an object")
        if not isinstance(name, str) or not _NAME_RE.fullmatch(name) \
                or name in {".", ".."}:
            raise RegistryError(f"invalid server name: {name!r}")
        unknown = sorted(set(data) - _ALLOWED_SERVER_KEYS)
        if unknown:
            raise RegistryError(
                f"server {name!r} has unknown key(s): {', '.join(unknown)}")
        transport = str(data.get("transport", "http")).lower()
        if transport not in _TRANSPORTS:
            raise RegistryError(f"server {name!r} has unsupported transport {transport!r}")
        allowed_hosts = frozenset(allowed_hosts or ())
        url = str(data.get("url", ""))
        command = data.get("command", ())
        if transport == "http":
            if command:
                raise RegistryError(f"server {name!r} must not define a command for http transport")
            if data.get("cwd"):
                raise RegistryError(f"server {name!r} must not define cwd for http transport")
            url = _validate_http_url(name, url, allowed_hosts)
            command = ()
        elif command:
            if url:
                raise RegistryError(f"server {name!r} must not define a url for stdio transport")
            command = _validate_command(name, command)
        else:
            raise RegistryError(f"server {name!r} needs a command")
        cwd = _validate_cwd(name, data.get("cwd"))
        headers = data.get("headers", {})
        env = data.get("env", {})
        permissions = data.get("permissions", {})
        if not isinstance(headers, dict) or not isinstance(env, dict):
            raise RegistryError(f"server {name!r} headers/env must be objects")
        if not isinstance(permissions, dict):
            raise RegistryError(f"server {name!r} permissions must be an object")
        clean_headers = {}
        for key, value in headers.items():
            if (not isinstance(key, str) or not _HEADER_NAME_RE.fullmatch(key)
                    or not isinstance(value, str) or len(value) > 8192
                    or _has_control_chars(value)):
                raise RegistryError(f"server {name!r} has an invalid header")
            clean_headers[key] = value
        clean_env = {}
        for key, value in env.items():
            if (not isinstance(key, str) or not _ENV_KEY_RE.fullmatch(key)
                    or not isinstance(value, str) or len(value) > 8192
                    or _has_control_chars(value)):
                raise RegistryError(f"server {name!r} has an invalid env entry")
            clean_env[key] = value
        clean_permissions = {}
        for key, value in permissions.items():
            level = str(value).lower()
            if (not isinstance(key, str) or not key or len(key) > 128
                    or not isinstance(value, str) or level not in _PERMISSION_LEVELS):
                raise RegistryError(f"server {name!r} has an invalid permission override")
            clean_permissions[key] = level
        raw_enabled = data.get("enabled", True)
        if not isinstance(raw_enabled, bool):
            raise RegistryError(f"server {name!r} enabled must be true or false")
        raw_timeout = data.get("timeout", 30.0)
        if isinstance(raw_timeout, bool):
            raise RegistryError(f"server {name!r} has an invalid timeout")
        try:
            timeout = float(raw_timeout)
        except (TypeError, ValueError):
            raise RegistryError(f"server {name!r} has an invalid timeout") from None
        if not math.isfinite(timeout) or timeout <= 0:
            raise RegistryError(f"server {name!r} has an invalid timeout")
        return cls(
            name=str(name), transport=transport, url=url,
            command=tuple(command or ()),
            cwd=cwd,
            # Kept raw: ${VAR} references are expanded only when the child
            # process starts, so a missing variable can be reported first.
            env=clean_env,
            headers=clean_headers,
            enabled=raw_enabled,
            timeout=max(1.0, min(timeout, 300.0)),
            description=str(data.get("description", ""))[:300],
            studio=str(data.get("studio", ""))[:32],
            permissions=clean_permissions,
        )

    def missing_credentials(self) -> list:
        missing = []
        for value in self.headers.values():
            missing.extend(_missing_env(value))
        for value in self.env.values():
            missing.extend(_missing_env(value))
        return sorted(set(missing))

    def headers_for_request(self) -> dict:
        missing = [name for value in self.headers.values()
                   for name in _missing_env(value) if not os.environ.get(name)]
        if missing:
            raise RegistryError(
                "missing credentials for headers: " + ", ".join(sorted(set(missing)))
            )
        return {key: _env_value(value) for key, value in self.headers.items()}

    def env_for_process(self) -> dict:
        """Environment for a stdio child, with ${VAR} references expanded.

        Missing variables expand to an empty string (the child decides what
        that means); they are already reported by ``missing_credentials``.
        """
        return {key: _env_value(value) for key, value in self.env.items()}

    def public_dict(self) -> dict:
        missing = self.missing_credentials()
        return {
            "name": self.name,
            "transport": self.transport,
            "enabled": self.enabled,
            "description": self.description,
            "studio": self.studio,
            # hostname only: a URL like https://user:token@host/ must not leak
            # the credentials into /api/mcp/status.
            "url_host": urllib.parse.urlsplit(self.url).hostname or ""
            if "://" in self.url else "",
            "header_names": sorted(self.headers),
            "credentials": "missing:" + ",".join(missing) if missing else "ok",
        }


@dataclass
class ToolRecord:
    server: str
    name: str
    description: str
    input_schema: dict
    schema_hash: str
    discovered_at: float = field(default_factory=time.time)

    @classmethod
    def from_mcp_tool(cls, server, tool):
        schema = tool.get("inputSchema") if isinstance(tool, dict) else None
        if not isinstance(schema, dict):
            schema = {"type": "object", "properties": {}}
        description = str(tool.get("description", "")) if isinstance(tool, dict) else ""
        # Descriptions are untrusted metadata: strip control characters and cap.
        description = "".join(ch for ch in description if ch.isprintable() or ch in "\n\t")[:2000]
        return cls(
            server=server,
            name=str(tool.get("name")),
            description=description,
            input_schema=schema,
            schema_hash=hashlib.sha256(
                protocol.canonical_json(schema).encode("utf-8")
            ).hexdigest(),
        )

    def to_dict(self) -> dict:
        return {
            "server": self.server, "name": self.name, "description": self.description,
            "input_schema": self.input_schema, "schema_hash": self.schema_hash,
            "discovered_at": self.discovered_at,
        }

    @classmethod
    def from_dict(cls, data):
        return cls(
            server=str(data.get("server", "")), name=str(data.get("name", "")),
            description=str(data.get("description", "")),
            input_schema=data.get("input_schema") or {},
            schema_hash=str(data.get("schema_hash", "")),
            discovered_at=float(data.get("discovered_at", 0) or 0),
        )

    def public_dict(self) -> dict:
        return {"server": self.server, "name": self.name,
                "description": self.description, "schema_hash": self.schema_hash}


def state_dir() -> Path:
    override = os.environ.get("ASH_MCP_STATE_DIR")
    return Path(override) if override else STATE_DIR


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(
        f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    )
    temp.write_text(text, encoding="utf-8")
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    os.replace(temp, path)


class MCPRegistry:
    """Loaded server definitions plus the persistent tool/health cache."""

    def __init__(self, config_paths=None, state_path: Path | None = None):
        if config_paths is None:
            env_path = os.environ.get("ASH_MCP_CONFIG")
            config_paths = [Path(env_path)] if env_path else [DEFAULT_CONFIG_PATH]
        self.config_paths = [Path(p) for p in config_paths]
        self.state_path = Path(state_path) if state_path else state_dir() / "registry.json"
        self._servers: dict = {}
        self._tools: dict = {}
        self._health: dict = {}
        self._overrides: dict = {}
        self._lock = threading.RLock()
        self.load()

    # -- configuration ---------------------------------------------------
    def load(self) -> None:
        servers: dict = {}
        for path in self.config_paths:
            if not path.exists():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise RegistryError(f"cannot read MCP config {path.name}: {error}") from error
            if not isinstance(data, dict):
                entries = {}
                allowed_hosts = frozenset()
            elif "servers" in data or "allowed_hosts" in data:
                unknown = sorted(set(data) - _ALLOWED_TOP_KEYS)
                if unknown:
                    raise RegistryError(
                        f"MCP config {path.name} has unknown key(s): {', '.join(unknown)}")
                entries = data.get("servers", {})
                allowed_hosts = _validate_allowed_hosts(data.get("allowed_hosts"))
            else:
                # Legacy form: a bare mapping of server name -> entry.
                entries = data
                allowed_hosts = frozenset()
            if not isinstance(entries, dict):
                raise RegistryError(f"MCP config {path.name} must contain a servers object")
            for name, entry in entries.items():
                servers[name] = ServerConfig.from_dict(
                    name, entry, allowed_hosts=allowed_hosts)
        self._servers = servers
        self._load_state()

    def _load_state(self) -> None:
        self._tools = {}
        self._health = {}
        self._overrides = {}
        if not self.state_path.exists():
            return
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(data, dict):
            return
        for item in data.get("tools", []):
            try:
                record = ToolRecord.from_dict(item)
            except (TypeError, ValueError):
                continue
            if record.server and record.name:
                self._tools[(record.server, record.name)] = record
        health = data.get("health", {})
        if isinstance(health, dict):
            self._health = {k: v for k, v in health.items() if isinstance(v, dict)}
        overrides = data.get("enabled_overrides", {})
        if isinstance(overrides, dict):
            self._overrides = {k: bool(v) for k, v in overrides.items() if isinstance(v, bool)}

    def save(self) -> None:
        with self._lock:
            self._save_unlocked()

    def _save_unlocked(self) -> None:
        payload = {
            "version": 1,
            "saved_at": time.time(),
            "tools": [record.to_dict() for record in self._tools.values()],
            "health": self._health,
            "enabled_overrides": self._overrides,
        }
        _atomic_write(self.state_path, json.dumps(payload, indent=2, sort_keys=True))

    # -- servers ---------------------------------------------------------
    def servers(self) -> list:
        return [self.get(name) for name in sorted(self._servers)]

    def get(self, name) -> ServerConfig:
        if name not in self._servers:
            raise KeyError(f"unknown MCP server: {name}")
        config = self._servers[name]
        if name in self._overrides:
            config = replace(config, enabled=self._overrides[name])
        return config

    def names(self) -> list:
        return sorted(self._servers)

    def enabled_servers(self) -> list:
        return [server for server in self.servers() if server.enabled]

    def set_enabled(self, name: str, enabled: bool) -> None:
        self.get(name)  # validates
        with self._lock:
            self._overrides[name] = bool(enabled)
            self.save()

    def record_health(self, name: str, *, ok: bool, detail: str = "",
                      tool_count: int | None = None,
                      server_version: str = "") -> None:
        with self._lock:
            self._health[name] = {
                "ok": bool(ok),
                "detail": _redact(detail),
                "checked_at": time.time(),
                "tool_count": tool_count,
                "server_version": _redact(server_version),
            }
            self.save()

    def health(self, name: str) -> dict:
        return dict(self._health.get(name, {}))

    def status(self, name: str) -> str:
        config = self.get(name)
        if not config.enabled:
            return "disabled"
        health = self._health.get(name)
        if not health:
            return "unknown"
        return "available" if health.get("ok") else "unavailable"

    def public_servers(self) -> list:
        result = []
        for server in self.servers():
            item = server.public_dict()
            item["status"] = self.status(server.name)
            item["health"] = {
                key: value for key, value in self.health(server.name).items()
                if key in {"ok", "detail", "checked_at", "tool_count", "server_version"}
            }
            item["tool_count"] = len(self.tools_for(server.name))
            result.append(item)
        return result

    # -- tools -----------------------------------------------------------
    def tools_for(self, server: str) -> list:
        return sorted(
            (record for (owner, _), record in self._tools.items() if owner == server),
            key=lambda record: record.name,
        )

    def all_tools(self) -> list:
        return sorted(self._tools.values(), key=lambda record: (record.server, record.name))

    def get_tool(self, server: str, name: str) -> ToolRecord | None:
        return self._tools.get((server, name))

    def merge_tools(self, server: str, tools: list) -> dict:
        """Store a fresh tools/list result; report added/removed/changed."""
        fresh = {}
        for tool in tools:
            record = ToolRecord.from_mcp_tool(server, tool)
            if protocol.is_valid_tool_name(record.name):
                fresh[record.name] = record
        with self._lock:
            return self._merge_tools_unlocked(server, fresh)

    def _merge_tools_unlocked(self, server: str, fresh: dict) -> dict:
        old = {record.name: record for record in self.tools_for(server)}
        added = sorted(set(fresh) - set(old))
        removed = sorted(set(old) - set(fresh))
        changed = sorted(
            name for name in set(fresh) & set(old)
            if fresh[name].schema_hash != old[name].schema_hash
        )
        for name in removed:
            self._tools.pop((server, name), None)
        for name, record in fresh.items():
            self._tools[(server, name)] = record
        self.save()
        return {"added": added, "removed": removed, "changed": changed}

    def public_tools(self) -> list:
        return [record.public_dict() for record in self.all_tools()]
