"""Persistent provider quota manager (Phase 5).

Tracks per-provider request counts, input/output tokens where available,
daily usage, known quota limits, remaining estimated quota, rate-limit
responses, last successful request and cooldowns.

Unknown limits are never assumed unlimited: when a limit is unknown the
remaining quota is reported as ``None`` (unknown), not as infinite.

The store is updated with a read-modify-write cycle guarded by an
in-process lock and (where available) ``flock`` so concurrent threads or
processes cannot silently lose usage records. Writes are atomic.
"""
from __future__ import annotations

import contextlib
import datetime
import json
import logging
import os
import threading
import time
from pathlib import Path

from core.context import MtimeFileCache
from providers.registry import clamp_cooldown

try:  # pragma: no cover - platform dependent
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None

logger = logging.getLogger("ash.providers.quota")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FILE = PROJECT_ROOT / "automation" / "state" / "provider_quota.json"

_LOCKS = {}
_LOCKS_GUARD = threading.Lock()

# Persistence failures must be observable to the router/UI. Keys are store
# paths, values are ``"io"`` or ``"corrupt"``. A successful write clears the
# current entry for its path; the most recent event is kept in
# ``_LAST_STORE_ERRORS`` so a repaired/corrupt store is still auditable.
_STORE_ERRORS = {}
_LAST_STORE_ERRORS = {}
_LOGGED_STORE_ERRORS = set()
_QUOTA_READ_CACHE = MtimeFileCache(max_entries=16)


class QuotaStoreError(RuntimeError):
    """Raised when quota state cannot be persisted or read reliably."""


def _mark_store_error(path, error):
    key = str(path)
    if error is None:
        _STORE_ERRORS.pop(key, None)
        _LOGGED_STORE_ERRORS.discard((key, "io"))
        _LOGGED_STORE_ERRORS.discard((key, "corrupt"))
    else:
        _STORE_ERRORS[key] = error
        # Sticky event: a later successful write must not erase the fact that
        # usage was lost or reset, otherwise a single retry hides the incident.
        _LAST_STORE_ERRORS[key] = {"error": error, "at": time.time()}


def _log_store_error(path, error, message):
    key = (str(path), error)
    if key in _LOGGED_STORE_ERRORS:
        return
    _LOGGED_STORE_ERRORS.add(key)
    logger.warning(message)


def quota_store_status():
    """Return a copy of the known quota-store errors (paths excluded)."""
    return dict(_STORE_ERRORS)


def quota_store_error(path=None):
    """Return the current store error for ``path`` (default quota file)."""
    target = Path(path) if path is not None else _quota_file()
    return _STORE_ERRORS.get(str(target))


def quota_store_last_error(path=None):
    """Return the most recent store event for ``path``.

    Unlike :func:`quota_store_error`, this is not cleared by a successful
    write, so a corrupt store that was reset stays visible with its timestamp.
    """
    target = Path(path) if path is not None else _quota_file()
    event = _LAST_STORE_ERRORS.get(str(target))
    return dict(event) if event else None


def _lock_for(path):
    key = str(path)
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


def _quota_file():
    return Path(os.getenv("ASH_QUOTA_FILE", str(DEFAULT_FILE)))


def _today():
    return datetime.date.today().isoformat()


def new_entry(day=None):
    return {
        "day": day or _today(),
        "requests": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cached_input_tokens": 0,
        "daily_requests": 0,
        "daily_input_tokens": 0,
        "daily_output_tokens": 0,
        "daily_cached_input_tokens": 0,
        "rate_limit_responses": 0,
        "errors": 0,
        "last_success": None,
        "last_error": None,
        "cooldown_until": 0.0,
    }


def _reset_daily(entry, day):
    entry["day"] = day
    entry["daily_requests"] = 0
    entry["daily_input_tokens"] = 0
    entry["daily_output_tokens"] = 0
    entry["daily_cached_input_tokens"] = 0


class QuotaManager:
    """Persistent, file-backed per-provider usage tracking."""

    def __init__(self, path=None):
        self.path = Path(path) if path is not None else _quota_file()
        self._lock = _lock_for(self.path)
        self.store_error = None
        self._data = self._read()

    # ---- persistence -------------------------------------------------
    def _read(self):
        today = _today()
        try:
            if not self.path.exists():
                self.store_error = None
                return {"day": today, "providers": {}}
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(raw.get("providers"), dict):
                self.store_error = "corrupt"
                _mark_store_error(self.path, "corrupt")
                _log_store_error(
                    self.path, "corrupt",
                    "Quota store was corrupt and has been reset.",
                )
                return {"day": today, "providers": {}}
            providers = {}
            for pid, entry in raw["providers"].items():
                if not isinstance(entry, dict):
                    continue
                clean = new_entry(day=entry.get("day") or today)
                for key in (
                    "requests", "input_tokens", "output_tokens",
                    "cached_input_tokens", "daily_requests",
                    "daily_input_tokens", "daily_output_tokens",
                    "daily_cached_input_tokens", "rate_limit_responses",
                    "errors",
                ):
                    try:
                        clean[key] = max(0, int(entry.get(key, 0)))
                    except (TypeError, ValueError):
                        clean[key] = 0
                for key in ("last_success", "cooldown_until"):
                    try:
                        clean[key] = max(0.0, float(entry.get(key) or 0.0))
                    except (TypeError, ValueError):
                        clean[key] = 0.0
                clean["last_error"] = (
                    entry["last_error"]
                    if isinstance(entry.get("last_error"), str) else None
                )
                if clean["day"] != today:
                    _reset_daily(clean, today)
                providers[pid] = clean
            self.store_error = None
            return {"day": today, "providers": providers}
        except OSError:
            # A present-but-unreadable store (permissions, I/O, a directory)
            # is not "zero usage": mark it so routing/status can report it.
            self.store_error = "io"
            _mark_store_error(self.path, "io")
            _log_store_error(
                self.path, "io",
                "Quota store is unreadable; usage may be under-reported.",
            )
            return {"day": today, "providers": {}}
        except (ValueError, json.JSONDecodeError):
            # Corrupt state is reset (never crash chat) but the event is
            # visible instead of silently reporting zero usage.
            self.store_error = "corrupt"
            _mark_store_error(self.path, "corrupt")
            _log_store_error(
                self.path, "corrupt",
                "Quota store was corrupt and has been reset.",
            )
            return {"day": today, "providers": {}}

    def _write(self, data):
        tmp = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(
                f".{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
            )
            tmp.write_text(
                json.dumps({"day": _today(), "providers": data["providers"]},
                           indent=2),
                encoding="utf-8",
            )
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self.path)
            self.store_error = None
            _mark_store_error(self.path, None)
            _QUOTA_READ_CACHE.invalidate(self.path)
        except OSError as error:
            self.store_error = "io"
            _mark_store_error(self.path, "io")
            raise QuotaStoreError(
                "quota state could not be persisted; usage is not saved"
            ) from error
        finally:
            if tmp is not None:
                try:
                    tmp.unlink()
                except OSError:
                    pass

    @contextlib.contextmanager
    def _file_lock(self):
        """Cross-process lock; a no-op when the filesystem cannot provide one."""
        if fcntl is None:
            yield
            return
        handle = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(self.path.with_name(self.path.name + ".lock"), "a+")
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        except OSError:
            if handle is not None:
                handle.close()
            yield
            return
        try:
            yield
        finally:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            finally:
                handle.close()

    def _mutate(self, mutate):
        with self._lock, self._file_lock():
            self._data = self._read()
            result = mutate(self._data)
            self._write(self._data)
            return result

    @staticmethod
    def _entry(data, provider_id):
        providers = data["providers"]
        if provider_id not in providers:
            providers[provider_id] = new_entry()
        return providers[provider_id]

    # ---- recording ---------------------------------------------------
    def record_request(self, provider_id, input_tokens=None, output_tokens=None,
                       status="success", cached_input_tokens=None):
        if status not in {"success", "rate_limit", "error"}:
            raise ValueError(f"unknown request status: {status}")

        def mutate(data):
            entry = self._entry(data, provider_id)
            entry["requests"] += 1
            entry["daily_requests"] += 1
            if input_tokens is not None:
                value = max(0, int(input_tokens))
                entry["input_tokens"] += value
                entry["daily_input_tokens"] += value
            if output_tokens is not None:
                value = max(0, int(output_tokens))
                entry["output_tokens"] += value
                entry["daily_output_tokens"] += value
            if cached_input_tokens is not None:
                value = max(0, int(cached_input_tokens))
                entry["cached_input_tokens"] += value
                entry["daily_cached_input_tokens"] += value
            if status == "rate_limit":
                entry["rate_limit_responses"] += 1
                entry["last_error"] = "rate_limit"
            elif status == "error":
                entry["errors"] += 1
                entry["last_error"] = "error"
            else:
                entry["last_success"] = time.time()
                entry["last_error"] = None
            return entry

        return self._mutate(mutate)

    def record_rate_limit(self, provider_id):
        return self.record_request(provider_id, status="rate_limit")

    def record_error(self, provider_id):
        return self.record_request(provider_id, status="error")

    def set_cooldown(self, provider_id, seconds):
        delay = clamp_cooldown(seconds, default=1)
        until = time.time() + max(1, int(delay))

        def mutate(data):
            entry = self._entry(data, provider_id)
            # Never shorten an existing cooldown.
            entry["cooldown_until"] = max(entry.get("cooldown_until", 0.0), until)
            return entry

        return self._mutate(mutate)

    # ---- queries ------------------------------------------------------
    def _read_snapshot_data(self):
        """Read quota data with mtime+inode caching for read-only lookups."""
        today = _today()
        if not self.path.exists():
            with self._lock, self._file_lock():
                self._data = self._read()
                return self._data
        try:
            st = self.path.stat()
            stamp = (st.st_mtime_ns, st.st_size, getattr(st, "st_ino", 0), today)
        except OSError:
            stamp = None
        if stamp is not None:
            resolved = str(self.path.resolve())
            with _QUOTA_READ_CACHE._lock:
                cached = _QUOTA_READ_CACHE._entries.get(resolved)
                if cached is not None and cached[0] == stamp:
                    from core.context import _CACHE_LOCK, _CACHE_STATS
                    with _CACHE_LOCK:
                        _CACHE_STATS["hits"] += 1
                    self.store_error = None
                    return cached[1]
        with self._lock, self._file_lock():
            self._data = self._read()
            if stamp is not None and self.store_error is None:
                resolved = str(self.path.resolve())
                from core.context import _CACHE_LOCK, _CACHE_STATS
                with _CACHE_LOCK:
                    _CACHE_STATS["misses"] += 1
                with _QUOTA_READ_CACHE._lock:
                    _QUOTA_READ_CACHE._entries[resolved] = (stamp, self._data)
            return self._data

    def usage(self, provider_id):
        """Return a copy of the tracked usage entry for a provider."""
        data = self._read_snapshot_data()
        return dict(self._entry(data, provider_id))

    def snapshot(self):
        data = self._read_snapshot_data()
        return {"day": _today(), "providers": {
            pid: dict(entry) for pid, entry in data["providers"].items()
        }}

    def cooldown_remaining_from_entry(self, entry):
        if not isinstance(entry, dict):
            return 0
        remaining = float(entry.get("cooldown_until", 0.0)) - time.time()
        if remaining > 0:
            return max(1, int(remaining))
        return 0

    def is_exhausted_from_entry(self, provider_id, entry, limits=None):
        configured = dict(self._limits_for(provider_id, limits) or {})
        configured.update(self._spend_limits(provider_id))
        if not configured:
            return False
        entry = entry or new_entry()
        request_limit = configured.get("requests_per_day")
        if request_limit is not None:
            if max(0, int(request_limit) - int(entry.get("daily_requests", 0))) <= 0:
                return True
        token_limit = configured.get("tokens_per_day")
        if token_limit is not None:
            used = int(entry.get("daily_input_tokens", 0)) + int(entry.get("daily_output_tokens", 0))
            if max(0, int(token_limit) - used) <= 0:
                return True
        return False

    @staticmethod
    def _default_limits():
        try:
            from providers.registry import provider_limits
            return provider_limits()
        except Exception:  # noqa: BLE001 - quota accounting must never break chat
            return {}

    @staticmethod
    def _limits_for(provider_id, limits):
        if limits is None:
            limits = QuotaManager._default_limits()
        if not isinstance(limits, dict):
            return None
        return limits.get(provider_id)

    @staticmethod
    def _env_int_limit(name):
        """Parse a positive-integer spend-limit env var.

        Returns ``None`` when unset or invalid. Invalid values are logged once
        and ignored: a spend limit is never silently assumed to be unlimited.
        """
        raw = os.getenv(name)
        if raw is None:
            return None
        value = raw.strip()
        if not value:
            return None
        try:
            parsed = int(value)
        except ValueError:
            logger.warning(
                "Ignoring invalid spend limit %s=%r; not an integer.", name, raw
            )
            return None
        if parsed <= 0:
            logger.warning(
                "Ignoring non-positive spend limit %s=%r.", name, raw
            )
            return None
        return parsed

    @staticmethod
    def _spend_limits(provider_id):
        """Per-provider daily spend-limit overrides from env vars.

        Env vars: ``ASH_<PROVIDER>_DAILY_REQUEST_LIMIT`` and
        ``ASH_<PROVIDER>_DAILY_TOKEN_LIMIT`` where ``<PROVIDER>`` is the
        uppercased provider id (e.g. ``ASH_GROQ_DAILY_REQUEST_LIMIT``).

        These override (never relax below) the registry-declared limits. A
        provider id containing hyphens is kept as-is in the env var name.
        """
        upper = provider_id.upper()
        overrides = {}
        request_limit = QuotaManager._env_int_limit(
            f"ASH_{upper}_DAILY_REQUEST_LIMIT"
        )
        if request_limit is not None:
            overrides["requests_per_day"] = request_limit
        token_limit = QuotaManager._env_int_limit(
            f"ASH_{upper}_DAILY_TOKEN_LIMIT"
        )
        if token_limit is not None:
            overrides["tokens_per_day"] = token_limit
        return overrides

    def remaining(self, provider_id, limits=None):
        """Remaining estimated requests; ``None`` when the limit is unknown.

        The result is the smaller of the known request and token budgets so a
        provider is not treated as available after either budget is spent.
        Env-based spend-limit overrides (see ``_spend_limits``) take
        precedence over registry-declared limits.
        """
        entry = self.usage(provider_id)
        configured = self._limits_for(provider_id, limits) or {}
        configured.update(self._spend_limits(provider_id))
        if not configured:
            return None

        remaining = []
        request_limit = configured.get("requests_per_day")
        if request_limit is not None:
            remaining.append(max(0, int(request_limit) - int(entry["daily_requests"])))
        token_limit = configured.get("tokens_per_day")
        if token_limit is not None:
            used = int(entry["daily_input_tokens"]) + int(entry["daily_output_tokens"])
            remaining.append(max(0, int(token_limit) - used))
        return min(remaining) if remaining else None

    def remaining_tokens(self, provider_id, limits=None):
        """Remaining token budget; ``None`` when unknown."""
        entry = self.usage(provider_id)
        configured = self._limits_for(provider_id, limits) or {}
        configured.update(self._spend_limits(provider_id))
        token_limit = configured.get("tokens_per_day")
        if token_limit is None:
            return None
        used = int(entry["daily_input_tokens"]) + int(entry["daily_output_tokens"])
        return max(0, int(token_limit) - used)

    def is_exhausted(self, provider_id, limits=None):
        remaining = self.remaining(provider_id, limits)
        if remaining is not None:
            return remaining <= 0
        token_remaining = self.remaining_tokens(provider_id, limits)
        return token_remaining is not None and token_remaining <= 0

    def cooldown_remaining(self, provider_id):
        entry = self.usage(provider_id)
        remaining = float(entry.get("cooldown_until", 0.0)) - time.time()
        if remaining > 0:
            return max(1, int(remaining))
        return 0

    def in_cooldown(self, provider_id):
        return self.cooldown_remaining(provider_id) > 0


def get_quota_manager(path=None):
    return QuotaManager(path=path)
