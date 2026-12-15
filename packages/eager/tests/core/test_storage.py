import shutil
from pathlib import Path

import pytest

from eager.core.storage import (
    PersistentData,
    atomic_write_json,
    get_default_save_dir,
    safe_read_json,
)
from eager.core.types import StorageError


def test_atomic_write_and_safe_read(tmp_path: Path):
    target = tmp_path / "sub" / "data.json"
    data = {"score": 42, "items": ["sword", "shield"]}

    atomic_write_json(target, data)
    assert target.exists()

    loaded = safe_read_json(target, backup_corrupt=True)
    assert loaded == data
    assert not (tmp_path / "sub" / "data.json.corrupt.bak").exists()


def test_storage_error_on_non_serializable(tmp_path: Path):
    target = tmp_path / "bad.json"
    with pytest.raises(StorageError, match="Failed to serialize data"):
        atomic_write_json(target, object())


def test_safe_read_missing_or_corrupt(tmp_path: Path):
    missing = tmp_path / "missing.json"
    assert safe_read_json(missing, default={"empty": True}) == {"empty": True}

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{bad json!", encoding="utf-8")
    assert safe_read_json(corrupt, default=None, backup_corrupt=False) is None
    assert not (tmp_path / "corrupt.json.corrupt.bak").exists()


def test_get_default_save_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    save_dir = get_default_save_dir("my_game")
    assert save_dir == tmp_path / "eager" / "my_game"
    assert save_dir.is_dir()


def test_get_default_save_dir_platform_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    import sys

    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")

    monkeypatch.setattr(sys, "platform", "linux")
    assert get_default_save_dir("vn") == (tmp_path / "home" / ".local" / "share" / "eager" / "vn").resolve()

    monkeypatch.setattr(sys, "platform", "darwin")
    assert (
        get_default_save_dir("vn")
        == (tmp_path / "home" / "Library" / "Application Support" / "eager" / "vn").resolve()
    )

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert get_default_save_dir("vn") == (tmp_path / "home" / "AppData" / "Local" / "eager" / "vn").resolve()

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    assert get_default_save_dir("vn") == (tmp_path / "localappdata" / "eager" / "vn").resolve()

    # Explicit XDG_DATA_HOME overrides platform-specific defaults.
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert get_default_save_dir("vn") == (tmp_path / "xdg" / "eager" / "vn").resolve()


def test_safe_read_json_corrupt_creates_backup(tmp_path: Path):
    corrupt_file = tmp_path / "save_slot_1.json"
    corrupt_content = '{"unclosed_bracket": 123'
    corrupt_file.write_text(corrupt_content, encoding="utf-8")

    expected_bak = tmp_path / "save_slot_1.json.corrupt.bak"
    assert not expected_bak.exists()

    result = safe_read_json(corrupt_file, default={"fallback": True}, backup_corrupt=True)
    assert result == {"fallback": True}

    assert expected_bak.exists()
    assert expected_bak.read_text(encoding="utf-8") == corrupt_content
    assert corrupt_file.read_text(encoding="utf-8") == corrupt_content


def test_safe_read_json_corrupt_backup_os_error_resilience(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    corrupt_file = tmp_path / "save_slot_3.json"
    corrupt_file.write_text("{bad json!", encoding="utf-8")

    def mock_copy2_failure(src: object, dst: object):
        raise OSError("Permission denied")

    monkeypatch.setattr(shutil, "copy2", mock_copy2_failure)

    result = safe_read_json(corrupt_file, default="recovered_default", backup_corrupt=True)
    assert result == "recovered_default"



def test_get_default_save_dir_rejects_traversal(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    for bad_name in ("", ".", "..", "../evil", "a/b", "a\\b", "/tmp/evil"):
        with pytest.raises(StorageError):
            get_default_save_dir(bad_name)


# ---------------------------------------------------------------------------
# PersistentData attribute contract (U12/T11)
# ---------------------------------------------------------------------------


def test_persistent_data_missing_attribute_raises_and_hasattr_is_false() -> None:
    p = PersistentData()
    assert hasattr(p, "missing") is False
    assert hasattr(p, "_missing_private") is False
    sentinel = object()
    assert getattr(p, "missing", sentinel) is sentinel
    with pytest.raises(AttributeError):
        _ = p.missing
    # Mapping-style access is unaffected.
    assert p.get("missing") is None
    assert "missing" not in p


def test_persistent_data_stored_key_attribute_round_trips() -> None:
    p = PersistentData()
    p["coins"] = 10
    assert p.coins == 10
    assert hasattr(p, "coins") is True

    p.coins = 15
    assert p["coins"] == 15
    assert p.to_dict() == {"coins": 15}

    # A stored None is a present attribute, distinct from a missing one.
    p["maybe"] = None
    assert hasattr(p, "maybe") is True
    assert p.maybe is None


def test_persistent_data_to_dict_save_load_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "persistent.json"
    p = PersistentData(path)
    p["ending_a"] = True
    p["runs"] = 3
    p.save()

    reloaded = PersistentData(path)
    assert reloaded.to_dict() == {"ending_a": True, "runs": 3}
    assert reloaded.ending_a is True
    assert hasattr(reloaded, "missing") is False
    # Serialized schema is unchanged: a plain JSON object of the stored keys.
    import json

    assert json.loads(path.read_text(encoding="utf-8")) == {"ending_a": True, "runs": 3}


def test_audio_ui_channel_is_transient_and_excluded_from_save_state() -> None:
    from eager.core.audio import AudioMixer, NullAudioBackend

    assert "ui" in AudioMixer.TRANSIENT_CHANNELS
    mixer = AudioMixer(backend=NullAudioBackend())
    mixer.play("ui", "click.ogg")
    assert mixer.channels["ui"].restorable is False
    mixer.play("music", "theme.ogg")
    state = mixer.save_state()
    assert "ui" not in state["channels"]
    assert "music" in state["channels"]


def test_checkpoint_history_entries_accessors_return_copies() -> None:
    from eager.core.state import Checkpoint, CheckpointHistory

    def cp(i: int) -> Checkpoint:
        return Checkpoint(story={"i": i}, visual={}, audio={}, backlog_len=i, ui={})

    ch = CheckpointHistory(max_history=5)
    assert ch.history_entries() == ()
    assert ch.redo_entries() == ()

    cp1, cp2, cp3 = cp(1), cp(2), cp(3)
    for item in (cp1, cp2, cp3):
        ch.push(item)

    entries = ch.history_entries()
    assert isinstance(entries, tuple)
    assert entries == (cp1, cp2, cp3)

    assert ch.step_back() == cp2
    assert ch.history_entries() == (cp1, cp2)
    assert ch.redo_entries() == (cp3,)
    # Earlier snapshot is a copy: later mutations do not affect it.
    assert entries == (cp1, cp2, cp3)

    assert ch.step_forward() == cp3
    assert ch.history_entries() == (cp1, cp2, cp3)
    assert ch.redo_entries() == ()


def test_after_load_hook_in_saves_all() -> None:
    from eager.core import saves

    assert "AfterLoadHook" in saves.__all__
    assert saves.AfterLoadHook is not None


def test_find_index_for_effective_cursor_prefers_backlog_cursor() -> None:
    from eager.core.state import Checkpoint, CheckpointHistory

    def cp(backlog_len: int, backlog_cursor: int | None = None) -> Checkpoint:
        return Checkpoint(
            story={}, visual={}, audio={}, backlog_len=backlog_len, ui={},
            backlog_cursor=backlog_cursor,
        )

    ch = CheckpointHistory(max_history=5)
    # Capped checkpoints: same backlog_len, different effective cursors.
    ch.push(cp(backlog_len=2, backlog_cursor=5))
    ch.push(cp(backlog_len=2, backlog_cursor=7))
    ch.push(cp(backlog_len=3))

    assert ch.find_index_for_effective_cursor(7) == 1
    assert ch.find_index_for_effective_cursor(5) == 0
    # backlog_cursor=None falls back to backlog_len.
    assert ch.find_index_for_effective_cursor(3) == 2
    # The capped length alone must not match once cursors are recorded.
    assert ch.find_index_for_effective_cursor(2) is None
    # Legacy lookup unchanged.
    assert ch.find_index_for_backlog_len(2) == 1
