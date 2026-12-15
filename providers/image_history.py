"""Private, local SQLite metadata for generated images.

Image bytes stay in the generated/ directory. The database stores only the
prompt and safe generation metadata; it never stores provider credentials.
"""
from __future__ import annotations

import contextlib
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parents[1] / "automation" / "state" / "images.db"
SCHEMA = """
CREATE TABLE IF NOT EXISTS generated_images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    size TEXT NOT NULL,
    filename TEXT NOT NULL UNIQUE,
    byte_count INTEGER NOT NULL CHECK (byte_count >= 0),
    format TEXT NOT NULL CHECK (format IN ('png', 'jpg')),
    live INTEGER NOT NULL CHECK (live IN (0, 1)),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS generated_images_created
    ON generated_images(id DESC);
"""


class ImageHistoryError(Exception):
    """Safe error for unavailable or invalid local image history."""


def database_path(path=None):
    if path is not None:
        return Path(path)
    override = os.getenv("ASH_IMAGE_DB", "").strip()
    return Path(override) if override else DEFAULT_DB


def _connect(path=None):
    target = database_path(path)
    try:
        target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if target.is_symlink():
            raise ImageHistoryError("Image history database path must not be a symlink.")
        connection = sqlite3.connect(str(target), timeout=10)
        os.chmod(target, 0o600)
        connection.executescript(SCHEMA)
        connection.execute("PRAGMA user_version = 1")
        return connection
    except ImageHistoryError:
        raise
    except (OSError, sqlite3.Error) as error:
        try:
            connection.close()
        except (UnboundLocalError, sqlite3.Error):
            pass
        raise ImageHistoryError("Local image history database is unavailable.") from error


@contextlib.contextmanager
def _db(path=None):
    connection = _connect(path)
    try:
        with connection:
            yield connection
    except sqlite3.Error as error:
        raise ImageHistoryError("Local image history database is unavailable.") from error
    finally:
        connection.close()


def _local_filename(value, output_dir, project_root):
    raw = Path(str(value or ""))
    candidate = raw if raw.is_absolute() else Path(project_root) / raw
    try:
        resolved = candidate.resolve(strict=True)
        relative = resolved.relative_to(Path(output_dir).resolve())
    except (OSError, ValueError) as error:
        raise ImageHistoryError("Image must be inside ASH's generated image directory.") from error
    if len(relative.parts) != 1 or relative.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
        raise ImageHistoryError("Invalid generated image file.")
    if not resolved.is_file():
        raise ImageHistoryError("Generated image file is missing.")
    return relative.name


def record_image(prompt, result, *, output_dir, project_root=None, path=None):
    """Store local prompt/metadata for a generated file and return its row ID."""
    if not isinstance(prompt, str) or not prompt.strip() or not isinstance(result, dict):
        raise ValueError("A prompt and image result are required.")
    filename = _local_filename(
        result.get("path"), output_dir,
        project_root or Path(__file__).resolve().parents[1],
    )
    provider = str(result.get("provider", ""))[:40]
    model = str(result.get("model", ""))[:120]
    size = str(result.get("size", ""))[:20]
    image_format = str(result.get("format", "")).lower()
    if not provider or not size or image_format not in {"png", "jpg"}:
        raise ValueError("Image metadata is incomplete.")
    created_at = datetime.now(timezone.utc).isoformat()
    values = (
        prompt.strip()[:2000], provider, model, size, filename,
        max(0, int(result.get("bytes", 0))), image_format,
        1 if result.get("live") else 0, created_at,
    )
    with _db(path) as connection:
        cursor = connection.execute(
            "INSERT INTO generated_images "
            "(prompt, provider, model, size, filename, byte_count, format, live, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            values,
        )
        return cursor.lastrowid


def list_images(*, limit=50, path=None):
    try:
        bounded_limit = max(1, min(int(limit), 200))
    except (TypeError, ValueError) as error:
        raise ValueError("Image history limit must be a number.") from error
    with _db(path) as connection:
        rows = connection.execute(
            "SELECT id, prompt, provider, model, size, filename, byte_count, "
            "format, live, created_at FROM generated_images ORDER BY id DESC LIMIT ?",
            (bounded_limit,),
        ).fetchall()
    fields = ("id", "prompt", "provider", "model", "size", "filename",
              "bytes", "format", "live", "created_at")
    result = []
    for row in rows:
        item = dict(zip(fields, row))
        filename = item["filename"]
        if (not isinstance(filename, str) or Path(filename).name != filename
                or ".." in filename or Path(filename).suffix.lower() not in {".png", ".jpg", ".jpeg"}):
            raise ImageHistoryError("Invalid image path in local history.")
        item["live"] = bool(item["live"])
        item["url"] = "/generated/" + filename
        result.append(item)
    return result


def delete_image(image_id, *, output_dir, path=None):
    """Delete one explicitly selected history row and its generated file."""
    if isinstance(image_id, bool):
        raise TypeError("A valid image ID is required.")
    try:
        image_id = int(image_id)
    except (TypeError, ValueError) as error:
        raise ValueError("A valid image ID is required.") from error
    if image_id <= 0:
        raise ValueError("A valid image ID is required.")
    with _db(path) as connection:
        row = connection.execute(
            "SELECT filename FROM generated_images WHERE id = ?", (image_id,)
        ).fetchone()
        if row is None:
            return False
        filename = row[0]
        if (not isinstance(filename, str) or Path(filename).name != filename
                or Path(filename).suffix.lower() not in {".png", ".jpg", ".jpeg"}):
            raise ImageHistoryError("Invalid image path in local history.")
        target = Path(output_dir) / filename
        try:
            resolved = target.resolve()
            resolved.relative_to(Path(output_dir).resolve())
        except (OSError, ValueError) as error:
            raise ImageHistoryError("Invalid image path in local history.") from error
        # Keep the SQLite transaction open so an unlink failure rolls back the row.
        resolved.unlink(missing_ok=True)
        connection.execute("DELETE FROM generated_images WHERE id = ?", (image_id,))
    return True
