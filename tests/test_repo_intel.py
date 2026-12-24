"""Tests for core.repo_intel: GitHub client, repo manager, indexer,
symbols, search and summarizer. No live GitHub calls are made.
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in __import__("sys").path:
    __import__("sys").path.insert(0, str(ROOT))

import core.repo_intel.repo_manager as rm
import core.repo_intel.indexer as idx
import core.repo_intel.github_client as gc
import core.repo_intel.summarizer as summ
import core.repo_intel.search as sea
from core.repo_intel.github_client import GitHubClient
from core.repo_intel.repo_manager import (
    RepoManagerError, connect_repository, disconnect_repository, list_connected_repos,
    get_repo, index_status,
)


def _tmp_state(tmp_path, monkeypatch):
    state = tmp_path / "automation" / "state"
    state.mkdir(parents=True)
    rm.REPOS_FILE = state / "repos.json"
    rm.INDEX_DIR = state / "repos_index"
    idx.INDEX_DIR = state / "repos_index"
    gc.TOKEN_FILE = tmp_path / "config" / "github_tokens.json"
    gc.TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)


# ------------------------------------------------------- state file locations

def test_repo_state_paths_live_at_the_repo_root_and_are_ignored():
    # core/repo_intel is two levels below the root: parents[1] would be core/.
    assert gc.TOKEN_FILE == ROOT / "config" / "github_tokens.json"
    assert rm.REPOS_FILE == ROOT / "automation" / "state" / "repos.json"
    assert rm.INDEX_DIR == ROOT / "automation" / "state" / "repos_index"
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    for name, text in ((".gitignore", gitignore), (".dockerignore", dockerignore)):
        assert "config/github_tokens.json" in text, name
        assert "core/config/" in text, name
        assert "core/automation/" in text, name


# ---------------------------------------------------------------- token file

def test_store_and_remove_token(tmp_path, monkeypatch):
    _tmp_state(tmp_path, monkeypatch)
    gc.store_github_token("octocat", "Hello-World", "ghp_secret123")
    assert gc.TOKEN_FILE.exists()
    # mode 0600
    mode = gc.TOKEN_FILE.stat().st_mode & 0o777
    assert mode == 0o600, mode
    data = json.loads(gc.TOKEN_FILE.read_text())
    assert data["repos"]["octocat/hello-world"]["token"] == "ghp_secret123"
    assert gc.remove_github_token("octocat", "Hello-World") is True
    assert gc.remove_github_token("octocat", "Hello-World") is False


def test_token_file_not_world_readable(tmp_path, monkeypatch):
    _tmp_state(tmp_path, monkeypatch)
    gc.store_github_token("o", "r", "tok")
    mode = gc.TOKEN_FILE.stat().st_mode & 0o777
    assert not (mode & 0o007), oct(mode)


# ---------------------------------------------------------------- repo manager

def test_connect_roundtrip_without_network(tmp_path, monkeypatch):
    _tmp_state(tmp_path, monkeypatch)

    class FakeClient:
        def get_repo(self, owner, repo):
            return {
                "id": 1, "name": "Hello-World", "full_name": "octocat/Hello-World",
                "owner": {"login": "octocat"}, "private": False,
                "html_url": "https://github.com/octocat/Hello-World",
                "description": "a repo", "default_branch": "main",
                "language": "Python", "size": 123, "updated_at": "2026-01-01",
                "permissions": {"pull": True, "push": False, "admin": False},
            }

    with patch.object(rm, "GitHubClient", return_value=FakeClient()):
        entry = connect_repository("octocat/Hello-World")
    assert entry["full_name"] == "octocat/hello-world"
    assert entry["private"] is False
    assert entry["token_configured"] is False

    repos = list_connected_repos()
    assert len(repos) == 1
    assert repos[0]["full_name"] == "octocat/hello-world"
    # token must never appear
    flat = json.dumps(repos)
    assert "ghp" not in flat and "secret" not in flat

    st = index_status("octocat/Hello-World")
    assert st["indexed"] is False
    assert st["index_status"] == "idle"

    # refresh
    with patch.object(rm, "GitHubClient", return_value=FakeClient()):
        refreshed = rm.refresh_repo_status("octocat/Hello-World")
    assert refreshed["language"] == "Python"

    # disconnect
    assert disconnect_repository("octocat/Hello-World") is True
    assert list_connected_repos() == []
    assert get_repo("octocat", "Hello-World") is None


def test_connect_rejects_bad_format(tmp_path, monkeypatch):
    _tmp_state(tmp_path, monkeypatch)
    for bad in ["notarepo", "a/", "/b", "", "a/b/c", "a/..", "../etc",
                "owner/repo with space", "owner/repo\n", "-bad/name",
                "o" * 40 + "/repo", "owner/" + "r" * 101, None,
                " octocat/Hello-World", "octocat/Hello-World ",
                "octocat/Hello-World\t", "octocat/Hello-World\x01"]:
        with pytest.raises(RepoManagerError):
            connect_repository(bad)
    with pytest.raises(RepoManagerError):
        rm._index_dir_for("..", "etc")
    with pytest.raises(RepoManagerError):
        rm._index_dir_for("owner/evil", "repo")


def test_connect_stores_canonical_key(tmp_path, monkeypatch):
    _tmp_state(tmp_path, monkeypatch)

    class FakeClient:
        def get_repo(self, owner, repo):
            return {
                "id": 1, "name": "Hello-World", "full_name": "octocat/Hello-World",
                "owner": {"login": "octocat"}, "private": False,
                "html_url": "https://github.com/octocat/Hello-World",
                "description": "a repo", "default_branch": "main",
                "language": "Python", "size": 123, "updated_at": "2026-01-01",
                "permissions": {"pull": True, "push": False, "admin": False},
            }

    with patch.object(rm, "GitHubClient", return_value=FakeClient()):
        entry = connect_repository("OctoCat/Hello-World")
    assert entry["full_name"] == "octocat/hello-world"
    stored = json.loads(rm.REPOS_FILE.read_text(encoding="utf-8"))
    assert list(stored["repos"]) == ["octocat/hello-world"]
    assert get_repo("OCTOCAT", "HELLO-WORLD") is not None
    assert rm.index_status("OctoCat/Hello-World")["full_name"] == "octocat/hello-world"
    assert disconnect_repository("OCTOCAT/Hello-World") is True
    assert get_repo("octocat", "hello-world") is None


def test_connect_requires_read_permission(tmp_path, monkeypatch):
    _tmp_state(tmp_path, monkeypatch)

    class NoRead:
        def get_repo(self, owner, repo):
            return {"permissions": {"pull": False, "admin": False}}

    with patch.object(rm, "GitHubClient", return_value=NoRead()):
        try:
            connect_repository("octocat/private")
            assert False
        except RepoManagerError:
            pass


# ---------------------------------------------------------------- indexer

def test_indexer_roundtrip(tmp_path, monkeypatch):
    _tmp_state(tmp_path, monkeypatch)

    class FakeClient:
        def get_repo(self, owner, repo):
            return {
                "id": 1, "name": "Hello-World",
                "owner": {"login": "octocat"}, "private": False,
                "html_url": "https://github.com/octocat/Hello-World",
                "description": "a repo", "default_branch": "main",
                "language": "Python", "size": 123, "updated_at": "2026-01-01",
                "permissions": {"pull": True, "push": False, "admin": False},
            }
        def get_default_branch_sha(self, owner, repo, branch=None):
            return "abc123"
        def get_tree(self, owner, repo, sha, recursive=True):
            entries = [
                {"path": "README.md", "type": "blob", "size": 100, "sha": "s1"},
                {"path": "src/ash.py", "type": "blob", "size": 500, "sha": "s2"},
                {"path": "src/utils.py", "type": "blob", "size": 300, "sha": "s3"},
                {"path": ".gitignore", "type": "blob", "size": 20, "sha": "s4"},
                {"path": "node_modules/pkg/index.js", "type": "blob", "size": 10, "sha": "s5"},
                {"path": "docs", "type": "tree", "size": 0, "sha": "s6"},
            ]
            return entries, False

    monkeypatch.setattr(idx, "github_client_for", lambda full_name: FakeClient())
    monkeypatch.setattr(rm, "GitHubClient", lambda *a, **k: FakeClient())
    connect_repository("octocat/Hello-World")
    summary = idx.index_repository("octocat/Hello-World")
    assert summary["files_indexed"] == 4  # node_modules and tree skipped
    assert summary["added"] == 4
    assert summary["tree_sha"]
    assert not summary["truncated"]

    # second time: unchanged
    summary2 = idx.index_repository("octocat/Hello-World")
    assert summary2["unchanged"] == 4
    assert summary2["added"] == 0

    files = idx.list_indexed_files("octocat/Hello-World")
    paths = {f["path"] for f in files}
    assert paths == {"README.md", "src/ash.py", "src/utils.py", ".gitignore"}

    py_files = idx.list_indexed_files("octocat/Hello-World", extension=".py")
    assert {f["path"] for f in py_files} == {"src/ash.py", "src/utils.py"}


# ---------------------------------------------------------------- summarizer

def test_build_summary(tmp_path, monkeypatch):
    _tmp_state(tmp_path, monkeypatch)
    index_dir = idx._index_dir_for("octocat", "hello-world")
    index_dir.mkdir(parents=True)
    index = {
        "full_name": "octocat/hello-world",
        "owner": "octocat",
        "repo": "hello-world",
        "tree_sha": "sha",
        "truncated": False,
        "indexed_at": 123.0,
        "files": {
            "README.md": {"size": 100, "extension": ".md", "indexable": True},
            "src/ash.py": {"size": 500, "extension": ".py", "indexable": True},
            "src/utils.py": {"size": 300, "extension": ".py", "indexable": True},
        },
    }
    (index_dir / "index.json").write_text(json.dumps(index))
    summary = summ.build_summary("octocat/hello-world")
    assert summary["total_files"] == 3
    assert summary["indexable_files"] == 3
    assert summary["top_directories"][0]["name"] == "src"
    exts = {e["extension"] for e in summary["language_breakdown"]}
    assert exts == {".py", ".md"}


# ---------------------------------------------------------------- search (no index -> empty)

def test_search_all_repositories_empty(tmp_path, monkeypatch):
    _tmp_state(tmp_path, monkeypatch)
    results = sea.search_all_repositories("anything")
    assert results == []


# ---------------------------------------------------------------- error contract

def test_repo_manager_error_is_value_error():
    # HTTP handlers catch ValueError for repo_intel errors; RepoManagerError
    # must be a ValueError subclass so error paths (e.g. /api/repos/status
    # with a malformed or unknown repo) return a JSON error instead of
    # dropping the connection.
    assert issubclass(RepoManagerError, ValueError)
    for bad in ("foo", "ghost/ghost"):
        try:
            index_status(bad)
            raise AssertionError(f"expected RepoManagerError for {bad!r}")
        except RepoManagerError:
            pass


def test_connect_with_token_stores_token_under_lock(tmp_path, monkeypatch):
    _tmp_state(tmp_path, monkeypatch)

    class FakeClient:
        def get_repo(self, owner, repo):
            return {
                "id": 1, "name": "Hello-World", "full_name": "octocat/Hello-World",
                "owner": {"login": "octocat"}, "private": False,
                "html_url": "https://github.com/octocat/Hello-World",
                "description": "a repo", "default_branch": "main",
                "language": "Python", "size": 123, "updated_at": "2026-01-01",
                "permissions": {"pull": True, "push": False, "admin": False},
            }

    with patch.object(rm, "GitHubClient", return_value=FakeClient()):
        entry = connect_repository("octocat/Hello-World", token="ghp_secret123")
    assert entry["token_configured"] is True
    # Token persisted server-side only, and removed on disconnect.
    assert gc.TOKEN_FILE.exists()
    assert disconnect_repository("octocat/Hello-World") is True
    # Token entry removed (file may remain with an empty repos map).
    data = json.loads(gc.TOKEN_FILE.read_text())
    assert data["repos"] == {}


def test_secret_like_files_are_never_indexed():
    from core.repo_intel.indexer import is_secret_like
    for path in (".env", "config/.env.local", "id_rsa", "keys/server.pem",
                 "credentials.json", "a/.npmrc", "store/app.keystore"):
        assert is_secret_like(path), path
    for path in ("src/app.py", "README.md", "config/settings.json",
                 ".gitignore", "docs/keys.md"):
        assert not is_secret_like(path), path
