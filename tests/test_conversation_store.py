"""Multi-conversation store: lifecycle, migration, isolation and path safety."""
import json
from pathlib import Path

import pytest

from core import assistant, conversation_store as store


@pytest.fixture(autouse=True)
def isolated_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(assistant, "MEMORY", str(tmp_path / "memory" / "chat.json"))


def write_chat(messages):
    path = Path(assistant.MEMORY)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(messages), encoding="utf-8")


def read_chat():
    return json.loads(Path(assistant.MEMORY).read_text(encoding="utf-8"))


def test_first_list_migrates_existing_chat():
    write_chat([
        {"role": "user", "content": "Hello there"},
        {"role": "assistant", "content": "Hi"},
    ])
    data = store.list_conversations()
    assert data["active"]
    assert len(data["conversations"]) == 1
    assert data["conversations"][0]["title"] == "Hello there"
    assert data["messages"] == [
        {"role": "user", "content": "Hello there"},
        {"role": "assistant", "content": "Hi"},
    ]


def test_new_open_delete_lifecycle():
    write_chat([{"role": "user", "content": "First chat"}])
    first_id = store.list_conversations()["active"]

    second = store.new_conversation("Second")
    assert second["id"] != first_id
    assert read_chat() == []

    write_chat([{"role": "user", "content": "Second message"}])
    data = store.list_conversations()
    assert data["active"] == second["id"]
    titles = {item["id"]: item["title"] for item in data["conversations"]}
    assert titles[first_id] == "First chat"
    assert titles[second["id"]] == "Second"

    opened = store.open_conversation(first_id)
    assert opened["messages"][0]["content"] == "First chat"
    assert read_chat()[0]["content"] == "First chat"

    result = store.delete_conversation(first_id, confirm=True)
    assert result and result["id"] == second["id"]
    remaining = [item["id"] for item in store.list_conversations()["conversations"]]
    assert remaining == [second["id"]]


def test_delete_requires_confirmation_and_unknown_id_is_missing():
    store.list_conversations()
    with pytest.raises(ValueError):
        store.delete_conversation(store.get_active_id())
    with pytest.raises(KeyError):
        store.delete_conversation("conv_doesnotexist", confirm=True)


def test_ids_are_validated_against_path_traversal():
    for bad in ("../chat", "x/../../y", "", "short", "a" * 65, None):
        with pytest.raises(ValueError):
            store.open_conversation(bad)


def test_rename_is_bounded():
    store.list_conversations()
    renamed = store.rename_conversation(store.get_active_id(), "  " + "word " * 40)
    assert len(renamed["title"]) <= store.MAX_TITLE
    assert renamed["title"].startswith("word")


def test_files_are_owner_private():
    store.list_conversations()
    directory = store.conversations_dir()
    assert (directory.stat().st_mode & 0o777) == 0o700
    for path in directory.glob("*.json"):
        assert (path.stat().st_mode & 0o777) == 0o600, path


def make_messages(count, prefix="m"):
    return [
        {"role": "user" if index % 2 == 0 else "assistant", "content": f"{prefix}{index}"}
        for index in range(count)
    ]


def test_archive_keeps_history_beyond_the_30_message_mirror():
    write_chat(make_messages(30, "a"))
    store.list_conversations()
    write_chat(make_messages(40, "a"))  # ten more messages arrived
    data = store.list_conversations()
    assert data["conversations"][0]["message_count"] == 40
    # The UI/assistant working window stays at 30.
    assert len(data["messages"]) == 30
    assert data["messages"][-1]["content"] == "a39"


def test_wrong_field_types_do_not_crash():
    store.list_conversations()
    active = store.get_active_id()
    path = store.conversations_dir() / f"{active}.json"
    payload = json.loads(path.read_text())
    payload["created_at"] = []
    payload["updated_at"] = {"bad": 1}
    payload["title"] = 42
    payload["messages"] = [{"role": "user", "content": "ok"}, "junk", {"role": "x"}]
    path.write_text(json.dumps(payload))
    data = store.list_conversations()
    assert data["active"] == active
    assert data["messages"] == [{"role": "user", "content": "ok"}]


def test_dangling_active_pointer_is_repaired():
    store.list_conversations()
    (store.conversations_dir() / "active.json").write_text(json.dumps({"id": "conv_missing"}))
    data = store.list_conversations()
    assert data["active"] != "conv_missing"
    assert any(item["id"] == data["active"] for item in data["conversations"])


def test_pending_switch_journal_is_recovered():
    write_chat([{"role": "user", "content": "A"}])
    first = store.list_conversations()["active"]
    second = store.new_conversation("B")
    # Simulate a crash after the mirror was written but before active.json.
    store._write_chat_mirror(store._read(second["id"])["messages"])
    (store.conversations_dir() / "active.json").write_text(json.dumps({"id": first}))
    (store.conversations_dir() / "pending.json").write_text(json.dumps({"id": second["id"]}))
    data = store.list_conversations()
    assert data["active"] == second["id"]


def test_switch_waits_for_an_in_flight_turn():
    import threading
    import time as _time

    store.list_conversations()
    first = store.get_active_id()
    second = store.new_conversation("Second")
    started, finished = threading.Event(), threading.Event()

    def turn():
        with store.conversation_lock():
            started.set()
            _time.sleep(0.15)  # a slow provider call
            write_chat([{"role": "user", "content": "late reply"}])
            store.sync_active()
            finished.set()

    thread = threading.Thread(target=turn)
    thread.start()
    assert started.wait(2)
    switched = store.open_conversation(first)  # must wait for the turn lock
    assert finished.is_set()
    assert switched["id"] == first
    thread.join(2)
    # The late reply landed in the conversation that was active during the turn.
    assert store.get_conversation(second["id"])["messages"][-1]["content"] == "late reply"


def test_pending_journal_is_discarded_when_mirror_does_not_match():
    write_chat([{"role": "user", "content": "A"}])
    first = store.list_conversations()["active"]
    second = store.new_conversation("B")
    # Crash before the mirror was switched: the mirror still holds A.
    write_chat([{"role": "user", "content": "A"}])
    (store.conversations_dir() / "active.json").write_text(json.dumps({"id": first}))
    (store.conversations_dir() / "pending.json").write_text(json.dumps({"id": second["id"]}))
    data = store.list_conversations()
    assert data["active"] == first
    assert not (store.conversations_dir() / "pending.json").exists()
    assert data["messages"] == [{"role": "user", "content": "A"}]


def test_repeated_content_limit_is_documented():
    """Known limit: a 30-message mirror cannot show that identical repeated
    messages were appended, so the overlap merge does not grow the archive.
    The History panel documents the 30-message working window."""
    # chat.json is always at most 30 messages (assistant.save_memory).
    write_chat([{"role": "user", "content": "continue"}] * 30)
    store.list_conversations()
    write_chat([{"role": "user", "content": "continue"}] * 35)  # five more
    data = store.list_conversations()
    # The mirror-only merge cannot tell the new ones apart: 30 is kept, not 35.
    assert data["conversations"][0]["message_count"] == 30


def test_active_id_rejects_invalid_values():
    with pytest.raises(ValueError):
        store._set_active_id("../escape")


def test_symlinked_conversation_file_is_not_followed():
    store.list_conversations()
    active = store.get_active_id()
    path = store.conversations_dir() / f"{active}.json"
    target = path.with_name("target.json")
    path.rename(target)
    try:
        path.symlink_to(target)
    except (OSError, NotImplementedError):
        target.rename(path)
        pytest.skip("symlinks are not available here")
    with pytest.raises(ValueError):
        store.get_conversation(active)
