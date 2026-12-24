"""Local multi-conversation store for the ASH interface.

The assistant keeps its working context in ``memory/chat.json`` (the last 30
messages). This module keeps named conversations beside that file and switches
which one is active by writing the active conversation's messages into it, so
``core.assistant`` and the provider layer stay unchanged.

Storage (owner-private, under the assistant memory directory):

- ``memory/conversations/<id>.json`` - one conversation (full archive, capped)
- ``memory/conversations/active.json`` - ``{"id": "<id>"}``
- ``memory/conversations/pending.json`` - crash-recovery journal for a switch

Every file is written atomically with mode 0600 in a 0700 directory. Ids are
validated before they become file names, so a request cannot traverse paths.
The assistant (``chat.json``), the store and the server around a chat turn all
share ``core.state_lock.LOCK`` so a slow turn cannot overwrite a switch.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import time
from pathlib import Path

from core.state_lock import LOCK as _LOCK

SCHEMA = 1
MAX_TITLE = 80
MAX_MIRROR = 30       # assistant working context in chat.json
MAX_ARCHIVE = 2000   # full saved conversation
MAX_LISTED = 200
_ID_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
_RESERVED = {"active.json", "pending.json"}


def conversation_lock():
    """The shared re-entrant lock for a chat turn plus conversation switch."""
    return _LOCK


def _memory_path() -> Path:
    # Resolved at call time so tests and operators can point the assistant at
    # another memory file without reloading this module.
    from core import assistant

    return Path(assistant.MEMORY)


def conversations_dir() -> Path:
    directory = _memory_path().parent / "conversations"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    # Fail closed: never store conversations in a directory others can list.
    if directory.stat().st_mode & 0o077:
        raise OSError("conversation directory is not private")
    return directory


def _active_path() -> Path:
    return conversations_dir() / "active.json"


def _pending_path() -> Path:
    return conversations_dir() / "pending.json"


def _clean_title(value, fallback="New conversation") -> str:
    text = " ".join(str(value or "").split())
    return (text[:MAX_TITLE] or fallback)


def _title_from_messages(messages) -> str:
    for message in messages:
        if (
            message.get("role") == "user"
            and isinstance(message.get("content"), str)
            and message["content"].strip()
        ):
            return _clean_title(message["content"])
    return "New conversation"


def _as_time(value) -> float:
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else 0.0
    if isinstance(value, str):
        try:
            parsed = float(value)
        except ValueError:
            return 0.0
        return parsed if parsed > 0 else 0.0
    return 0.0


def _normalize_messages(messages, limit=None) -> list:
    if not isinstance(messages, list):
        return []
    items = [
        {"role": message["role"], "content": message["content"]}
        for message in messages
        if isinstance(message, dict)
        and message.get("role") in ("user", "assistant")
        and isinstance(message.get("content"), str)
        and message["content"].strip()
    ]
    return items[-limit:] if limit is not None else items


def _read_text_private(path: Path) -> str:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(descriptor, "r", encoding="utf-8") as file:
        return file.read()


def _atomic_write(path: Path, payload) -> None:
    temporary = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(payload, file, indent=2, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
        try:
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _read_chat_mirror() -> list:
    try:
        data = json.loads(_read_text_private(_memory_path()))
    except (OSError, json.JSONDecodeError):
        return []
    return _normalize_messages(data, MAX_MIRROR)


def _write_chat_mirror(messages) -> None:
    path = _memory_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _atomic_write(path, _normalize_messages(messages, MAX_MIRROR))


def _valid_id(conversation_id) -> bool:
    return isinstance(conversation_id, str) and bool(_ID_RE.fullmatch(conversation_id))


def _path(conversation_id) -> Path:
    if not _valid_id(conversation_id):
        raise ValueError("invalid conversation id")
    return conversations_dir() / f"{conversation_id}.json"


def _read(conversation_id) -> dict:
    path = _path(conversation_id)
    try:
        data = json.loads(_read_text_private(path))
    except FileNotFoundError:
        raise KeyError(conversation_id)
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("conversation is unreadable") from error
    if not isinstance(data, dict):
        raise ValueError("conversation is unreadable")
    messages = _normalize_messages(data.get("messages"), MAX_ARCHIVE)
    title = data.get("title")
    return {
        "id": conversation_id,
        "title": _clean_title(title) if isinstance(title, str) and title.strip() else _title_from_messages(messages),
        "created_at": _as_time(data.get("created_at")) or time.time(),
        "updated_at": _as_time(data.get("updated_at")) or time.time(),
        "messages": messages,
    }


def _write(conversation: dict) -> dict:
    payload = {
        "schema": SCHEMA,
        "id": conversation["id"],
        "title": conversation["title"],
        "created_at": conversation["created_at"],
        "updated_at": conversation["updated_at"],
        "messages": _normalize_messages(conversation.get("messages"), MAX_ARCHIVE),
    }
    _atomic_write(_path(conversation["id"]), payload)
    return dict(payload)


def _set_active_id(conversation_id: str) -> None:
    if not _valid_id(conversation_id):
        raise ValueError("invalid conversation id")
    _atomic_write(_active_path(), {"id": conversation_id})


def get_active_id():
    try:
        data = json.loads(_read_text_private(_active_path()))
    except (OSError, json.JSONDecodeError):
        return None
    value = data.get("id") if isinstance(data, dict) else None
    return value if _valid_id(value) else None


def _summaries() -> list:
    items = []
    for path in conversations_dir().glob("*.json"):
        if path.name in _RESERVED or not _valid_id(path.stem):
            continue
        try:
            conversation = _read(path.stem)
        except (KeyError, ValueError):
            continue
        items.append({
            "id": conversation["id"],
            "title": conversation["title"],
            "created_at": conversation["created_at"],
            "updated_at": conversation["updated_at"],
            "message_count": len(conversation["messages"]),
        })
    items.sort(key=lambda item: item["updated_at"], reverse=True)
    return items[:MAX_LISTED]


def _new(messages, title=None) -> dict:
    now = time.time()
    conversation = {
        "id": "conv_" + secrets.token_hex(8),
        "title": _clean_title(title) if title else _title_from_messages(messages),
        "created_at": now,
        "updated_at": now,
        "messages": _normalize_messages(messages, MAX_ARCHIVE),
    }
    return _write(conversation)


def _merge_messages(archive, mirror) -> list:
    """Append the new tail of the 30-message mirror to the full archive."""
    if not mirror:
        return archive
    if not archive:
        return list(mirror)
    size = min(len(archive), len(mirror))
    while size > 0 and archive[-size:] != mirror[:size]:
        size -= 1
    if size:
        return archive + mirror[size:]
    # No overlap: the mirror may already be contained, or be an older view.
    shared = min(len(archive), len(mirror))
    if archive[:shared] == mirror[:shared]:
        return archive
    return archive + mirror


def _switch_to(conversation: dict) -> None:
    """Make one conversation active; recoverable if the process dies midway."""
    _atomic_write(_pending_path(), {"id": conversation["id"]})
    _write_chat_mirror(conversation["messages"])
    _set_active_id(conversation["id"])
    try:
        _pending_path().unlink()
    except FileNotFoundError:
        pass


def _recover_pending() -> None:
    pending = _pending_path()
    try:
        data = json.loads(_read_text_private(pending))
    except FileNotFoundError:
        return
    except (OSError, json.JSONDecodeError):
        data = {}
    target = data.get("id") if isinstance(data, dict) else None
    try:
        conversation = _read(target)
    except (KeyError, ValueError):
        conversation = None
    if conversation is not None:
        expected = _normalize_messages(conversation["messages"], MAX_MIRROR)
        if _read_chat_mirror() == expected:
            _set_active_id(conversation["id"])
    try:
        pending.unlink()
    except FileNotFoundError:
        pass


def _ensure_initialized() -> str:
    active = get_active_id()
    if active and _path(active).is_file():
        return active
    existing = [
        path for path in conversations_dir().glob("*.json")
        if path.name not in _RESERVED and _valid_id(path.stem)
    ]
    if existing:
        newest = max(existing, key=lambda path: path.stat().st_mtime)
        _set_active_id(newest.stem)
        return newest.stem
    # First run: migrate the assistant's existing working context.
    conversation = _new(_read_chat_mirror())
    _set_active_id(conversation["id"])
    return conversation["id"]


def sync_active(*, reset: bool = False) -> dict:
    """Merge the assistant's working context into the active conversation."""
    with _LOCK:
        _recover_pending()
        conversation_id = _ensure_initialized()
        try:
            conversation = _read(conversation_id)
        except (KeyError, ValueError):
            conversation = _new([])
            _set_active_id(conversation["id"])
        mirror = _read_chat_mirror()
        messages = [] if reset else _merge_messages(conversation["messages"], mirror)
        messages = messages[-MAX_ARCHIVE:]
        title = conversation["title"]
        if title == "New conversation" and messages:
            title = _title_from_messages(messages)
        if messages != conversation["messages"] or title != conversation["title"]:
            conversation.update(messages=messages, title=title, updated_at=time.time())
            conversation = _write(conversation)
        return conversation


def list_conversations() -> dict:
    with _LOCK:
        active = sync_active()
        return {
            "active": active["id"],
            "conversations": _summaries(),
            "messages": _normalize_messages(active["messages"], MAX_MIRROR),
            "message_limit": MAX_MIRROR,
        }


def get_conversation(conversation_id) -> dict:
    with _LOCK:
        return _read(conversation_id)


def open_conversation(conversation_id) -> dict:
    with _LOCK:
        sync_active()  # flush the current turn before switching
        conversation = _read(conversation_id)
        _switch_to(conversation)
        return conversation


def new_conversation(title=None) -> dict:
    with _LOCK:
        sync_active()
        conversation = _new([], title)
        _switch_to(conversation)
        return conversation


def delete_conversation(conversation_id, *, confirm=False):
    """Delete one conversation. Returns the new active one when it was active."""
    if confirm is not True:
        raise ValueError("explicit deletion confirmation is required")
    with _LOCK:
        sync_active()
        _read(conversation_id)  # 404 for unknown ids before touching files
        _path(conversation_id).unlink()
        if get_active_id() != conversation_id:
            return None
        remaining = _summaries()
        target = _read(remaining[0]["id"]) if remaining else _new([])
        _switch_to(target)
        return target


def rename_conversation(conversation_id, title) -> dict:
    text = _clean_title(title)
    with _LOCK:
        conversation = _read(conversation_id)
        conversation.update(title=text, updated_at=time.time())
        return _write(conversation)
