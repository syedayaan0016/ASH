"""Local image-history database tests. No provider or network calls."""
import stat

import pytest

from providers import image_history


def _record(tmp_path, *, prompt="a quiet blue forest"):
    project = tmp_path / "project"
    images = project / "generated"
    images.mkdir(parents=True)
    image = images / "ash-openai-1730000000-a1b2c3d4.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
    database = tmp_path / "state" / "images.db"
    result = {
        "provider": "openai",
        "model": "gpt-image-1",
        "size": "1024x1024",
        "path": "generated/" + image.name,
        "bytes": image.stat().st_size,
        "format": "png",
        "live": True,
    }
    image_id = image_history.record_image(
        prompt, result, output_dir=images, project_root=project, path=database,
    )
    return database, images, image, image_id


def test_history_is_local_bounded_and_excludes_secrets(tmp_path):
    database, _images, image, image_id = _record(tmp_path)

    records = image_history.list_images(path=database)

    assert len(records) == 1
    assert records[0]["id"] == image_id
    assert records[0]["prompt"] == "a quiet blue forest"
    assert records[0]["url"] == "/generated/" + image.name
    assert "secret" not in repr(records[0]).lower()
    assert str(tmp_path) not in repr(records[0])
    assert image.is_file()
    assert stat.S_IMODE(database.stat().st_mode) == 0o600


def test_history_limit_is_clamped_and_invalid_values_rejected(tmp_path):
    database, _, _, _ = _record(tmp_path)
    assert len(image_history.list_images(limit=0, path=database)) == 1
    with pytest.raises(ValueError, match="limit"):
        image_history.list_images(limit="many", path=database)


def test_delete_removes_selected_row_and_only_its_generated_file(tmp_path):
    database, images, image, image_id = _record(tmp_path)
    other = images / "keep.jpg"
    other.write_bytes(b"\xff\xd8keep")

    assert image_history.delete_image(image_id, output_dir=images, path=database) is True
    assert image_history.list_images(path=database) == []
    assert not image.exists()
    assert other.is_file()
    assert image_history.delete_image(image_id, output_dir=images, path=database) is False


def test_delete_rejects_database_path_escape(tmp_path):
    database, images, _, image_id = _record(tmp_path)
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"do not delete")
    with image_history._db(database) as connection:
        connection.execute(
            "UPDATE generated_images SET filename = ? WHERE id = ?",
            ("../outside.png", image_id),
        )

    with pytest.raises(image_history.ImageHistoryError, match="Invalid image path"):
        image_history.delete_image(image_id, output_dir=images, path=database)
    assert outside.read_bytes() == b"do not delete"


def test_history_rejects_malicious_filename_before_returning_url(tmp_path):
    database, _, _, image_id = _record(tmp_path)
    with image_history._db(database) as connection:
        connection.execute(
            "UPDATE generated_images SET filename = ? WHERE id = ?",
            ("../outside.png", image_id),
        )

    with pytest.raises(image_history.ImageHistoryError, match="Invalid image path"):
        image_history.list_images(path=database)


def test_database_override_is_read_at_call_time(tmp_path, monkeypatch):
    target = tmp_path / "override.db"
    monkeypatch.setenv("ASH_IMAGE_DB", str(target))
    connection = image_history._connect()
    connection.close()
    assert target.is_file()
    assert image_history.database_path() == target
