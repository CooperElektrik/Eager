"""Unit tests for SaveManager, CheckpointHistory, SaveData, Backlog, PersistentData, and Preferences."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from eager.core.saves import SaveData, SaveManager, SaveMetadata
from eager.core.state import Backlog, Checkpoint, CheckpointHistory
from eager.core.storage import PersistentData, Preferences
from eager.core.types import StorageError

# ---------------------------------------------------------------------------
# CheckpointHistory & Backlog
# ---------------------------------------------------------------------------


def test_checkpoint_history_push_pop() -> None:
    ch = CheckpointHistory(max_history=5)
    assert not ch.can_rollback
    assert ch.depth == 0

    cp1 = Checkpoint(story={"scene": "1"}, visual={}, audio={}, backlog_len=1, ui={})
    cp2 = Checkpoint(story={"scene": "2"}, visual={}, audio={}, backlog_len=2, ui={})

    ch.push(cp1)
    assert not ch.can_rollback  # depth is 1
    assert ch.depth == 1

    ch.push(cp2)
    assert ch.can_rollback  # depth is 2
    assert ch.depth == 2
    assert ch.get_latest() == cp2

    popped = ch.pop()
    assert popped == cp2
    assert ch.depth == 1
    assert not ch.can_rollback


def test_checkpoint_history_max_capacity() -> None:
    ch = CheckpointHistory(max_history=3)
    for i in range(5):
        ch.push(Checkpoint(story={"i": i}, visual={}, audio={}, backlog_len=i, ui={}))

    assert ch.depth == 3
    latest = ch.get_latest()
    assert latest is not None
    assert latest.story["i"] == 4


def test_checkpoint_history_clear() -> None:
    ch = CheckpointHistory(max_history=5)
    cp1 = Checkpoint(story={"s": 1}, visual={}, audio={}, backlog_len=0, ui={})
    cp2 = Checkpoint(story={"s": 2}, visual={}, audio={}, backlog_len=0, ui={})
    ch.push(cp1)
    ch.push(cp2)

    ch.clear()
    assert ch.depth == 0
    assert not ch.can_rollback


def test_backlog() -> None:
    bl = Backlog(max_entries=2)
    bl.add("Alice", "Hello")
    bl.add("Bob", "Hi")
    bl.add("Charlie", "Hey")
    assert len(bl) == 2
    assert bl.entries[0].speaker == "Bob"
    assert bl.entries[1].speaker == "Charlie"


# ---------------------------------------------------------------------------
# SaveManager & Persistent System
# ---------------------------------------------------------------------------


def test_save_manager_crud(tmp_path: Path) -> None:
    manager = SaveManager(tmp_path)
    cp = Checkpoint(
        story={"current_scene": "start", "variables": {"gold": 100}},
        visual={},
        audio={},
        backlog_len=1,
        ui={"text": "Welcome to town!"},
    )

    meta = manager.save_slot("slot_1", cp)
    assert meta.slot_name == "slot_1"
    assert meta.scene_id == "start"
    assert meta.dialogue_snippet == "Welcome to town!"

    slots = manager.list_slots()
    assert len(slots) == 1
    assert slots[0].slot_name == "slot_1"

    loaded = manager.load_slot("slot_1")
    assert loaded is not None
    assert loaded.story["variables"]["gold"] == 100

    assert manager.delete_slot("slot_1") is True
    assert manager.load_slot("slot_1") is None
    assert len(manager.list_slots()) == 0


def test_save_data_roundtrip() -> None:
    cp = Checkpoint(
        story={"current_scene": "start"},
        visual={},
        audio={},
        backlog_len=0,
        ui={},
    )
    save_data = SaveData(
        metadata=SaveMetadata(
            slot_name="test",
            timestamp="2026-10-21T00:00:00",
            scene_id="start",
            scene_name="Start",
            dialogue_snippet="hi",
        ),
        checkpoint=cp,
    )
    d = save_data.to_dict()
    assert d["checkpoint"]["story"]["current_scene"] == "start"
    restored = SaveData.from_dict(d)
    assert restored.checkpoint.story["current_scene"] == "start"


def test_quicksave_circular_rotation(tmp_path: Path) -> None:
    manager = SaveManager(tmp_path, max_quicksaves=3)
    checkpoints = [
        Checkpoint(story={"current_scene": f"scene_{i}"}, visual={}, audio={}, backlog_len=0, ui={})
        for i in range(1, 6)
    ]

    m1 = manager.quicksave(checkpoints[0])
    time.sleep(0.005)
    m2 = manager.quicksave(checkpoints[1])
    time.sleep(0.005)
    m3 = manager.quicksave(checkpoints[2])
    time.sleep(0.005)

    assert m1.slot_name == "quick_1"
    assert m2.slot_name == "quick_2"
    assert m3.slot_name == "quick_3"

    ql = manager.quickload()
    assert ql is not None
    assert ql.story["current_scene"] == "scene_3"

    m4 = manager.quicksave(checkpoints[3])
    time.sleep(0.005)
    assert m4.slot_name == "quick_1"
    ql = manager.quickload()
    assert ql is not None
    assert ql.story["current_scene"] == "scene_4"

    m5 = manager.quicksave(checkpoints[4])
    time.sleep(0.005)
    assert m5.slot_name == "quick_2"
    ql = manager.quickload()
    assert ql is not None
    assert ql.story["current_scene"] == "scene_5"


def test_autosave_circular_rotation(tmp_path: Path) -> None:
    manager = SaveManager(tmp_path, max_autosaves=2)
    cp1 = Checkpoint(
        story={"current_scene": "auto_scene_1"}, visual={}, audio={}, backlog_len=0, ui={}
    )
    cp2 = Checkpoint(
        story={"current_scene": "auto_scene_2"}, visual={}, audio={}, backlog_len=0, ui={}
    )
    cp3 = Checkpoint(
        story={"current_scene": "auto_scene_3"}, visual={}, audio={}, backlog_len=0, ui={}
    )

    m1 = manager.autosave(cp1)
    time.sleep(0.005)
    m2 = manager.autosave(cp2)
    time.sleep(0.005)
    assert m1.slot_name == "auto_1"
    assert m2.slot_name == "auto_2"

    al = manager.autoload()
    assert al is not None
    assert al.story["current_scene"] == "auto_scene_2"

    m3 = manager.autosave(cp3)
    assert m3.slot_name == "auto_1"
    al = manager.autoload()
    assert al is not None
    assert al.story["current_scene"] == "auto_scene_3"


def test_legacy_unindexed_quick_and_auto_slots(tmp_path: Path) -> None:
    manager = SaveManager(tmp_path)
    cp = Checkpoint(
        story={"current_scene": "legacy_quick"}, visual={}, audio={}, backlog_len=0, ui={}
    )
    manager.save_slot("quick", cp)
    ql_legacy = manager.quickload()
    assert ql_legacy is not None
    assert ql_legacy.story["current_scene"] == "legacy_quick"

    cp_auto = Checkpoint(
        story={"current_scene": "legacy_auto"}, visual={}, audio={}, backlog_len=0, ui={}
    )
    manager.save_slot("auto", cp_auto)
    al_legacy = manager.autoload()
    assert al_legacy is not None
    assert al_legacy.story["current_scene"] == "legacy_auto"

    cp_new = Checkpoint(
        story={"current_scene": "new_quick_1"}, visual={}, audio={}, backlog_len=0, ui={}
    )
    manager.quicksave(cp_new)
    ql_new = manager.quickload()
    assert ql_new is not None
    assert ql_new.story["current_scene"] == "new_quick_1"


def test_save_manager_blocks_reserved_slot_names(tmp_path: Path) -> None:
    mgr = SaveManager(tmp_path)
    persistent_file = tmp_path / "persistent.json"
    prefs_file = tmp_path / "preferences.json"
    persistent_file.write_text('{"unlocks": true}', encoding="utf-8")
    prefs_file.write_text('{"volume": 0.5}', encoding="utf-8")

    cp = Checkpoint(story={"current_scene": "s1"}, visual={}, audio={}, ui={}, backlog_len=0)
    for reserved in ("persistent", "preferences", "Persistent", "../preferences"):
        with pytest.raises(StorageError, match="Reserved slot name"):
            mgr.save_slot(reserved, cp)
        with pytest.raises(StorageError, match="Reserved slot name"):
            mgr.delete_slot(reserved)
        with pytest.raises(StorageError, match="Reserved slot name"):
            mgr.load_slot(reserved)

    assert persistent_file.read_text(encoding="utf-8") == '{"unlocks": true}'
    assert prefs_file.read_text(encoding="utf-8") == '{"volume": 0.5}'


def test_corrupted_persistent_data_backup(tmp_path: Path) -> None:
    p_path = tmp_path / "persistent.json"
    p_path.write_text("{this is corrupted non-json content!!", encoding="utf-8")

    p = PersistentData(p_path)
    assert len(p) == 0

    bak_path = tmp_path / "persistent.json.corrupt.bak"
    assert bak_path.exists()
    assert bak_path.read_text(encoding="utf-8") == "{this is corrupted non-json content!!"

    p["recovered"] = True
    p.save()
    p2 = PersistentData(p_path)
    assert p2["recovered"] is True


def test_load_slot_corrupted_json_creates_backup(tmp_path: Path) -> None:
    """Verify SaveManager.load_slot generates slot.json.corrupt.bak on corrupt JSON."""
    manager = SaveManager(tmp_path)
    slot_path = tmp_path / "slot_corrupt.json"
    corrupt_content = '{"version": 1, "checkpoint": {broken json content...'
    slot_path.write_text(corrupt_content, encoding="utf-8")

    loaded = manager.load_slot("slot_corrupt")
    assert loaded is None

    bak_path = tmp_path / "slot_corrupt.json.corrupt.bak"
    assert bak_path.exists()
    assert bak_path.read_text(encoding="utf-8") == corrupt_content


def test_load_slot_binary_garbage_creates_backup(tmp_path: Path) -> None:
    """Verify SaveManager.load_slot handles non-UTF8 binary corruption."""
    manager = SaveManager(tmp_path)
    slot_path = tmp_path / "slot_bin.json"
    raw_garbage = b"\x00\xff\xfe\x00\xaa\xbb\xcc\xdd"
    slot_path.write_bytes(raw_garbage)

    loaded = manager.load_slot("slot_bin")
    assert loaded is None

    bak_path = tmp_path / "slot_bin.json.corrupt.bak"
    assert bak_path.exists()
    assert bak_path.read_bytes() == raw_garbage


def test_save_slot_overwrites_corrupt_slot_retaining_backup(tmp_path: Path) -> None:
    """Verify player can overwrite a corrupted slot while retaining the backup for diagnostics."""
    manager = SaveManager(tmp_path)
    slot_path = tmp_path / "slot_overwrite.json"
    slot_path.write_text("{corrupt garbage", encoding="utf-8")

    assert manager.load_slot("slot_overwrite") is None
    bak_path = tmp_path / "slot_overwrite.json.corrupt.bak"
    assert bak_path.exists()

    cp = Checkpoint(story={"current_scene": "recovered"}, visual={}, audio={}, backlog_len=0, ui={})
    manager.save_slot("slot_overwrite", cp)

    reloaded = manager.load_slot("slot_overwrite")
    assert reloaded is not None
    assert reloaded.story["current_scene"] == "recovered"

    assert bak_path.exists()
    assert bak_path.read_text(encoding="utf-8") == "{corrupt garbage"


def test_non_dict_json_root(tmp_path: Path) -> None:
    """Non-dict JSON roots (list, str, int) must safely return None and create .corrupt.bak."""
    test_cases: list[tuple[str, str]] = [
        ("slot_array", "[1, 2, 3]"),
        ("slot_string", '"plain string root"'),
        ("slot_number", "42"),
    ]
    manager = SaveManager(tmp_path)
    for slot_name, payload in test_cases:
        slot_path = tmp_path / f"{slot_name}.json"
        slot_path.write_text(payload, encoding="utf-8")

        res = manager.load_slot(slot_name)
        assert res is None

        bak_path = tmp_path / f"{slot_name}.json.corrupt.bak"
        assert bak_path.exists(), f"Backup missing for non-dict root: {slot_name}"
        assert bak_path.read_text(encoding="utf-8") == payload


def test_list_slots_skips_corrupted_metadata_cleanly(tmp_path: Path) -> None:
    """list_slots() and get_slot_metadata() must cleanly handle corrupt metadata without crashing."""
    manager = SaveManager(tmp_path)

    cp1 = Checkpoint(story={"current_scene": "scene_1"}, visual={}, audio={}, backlog_len=0, ui={})
    cp2 = Checkpoint(story={"current_scene": "scene_2"}, visual={}, audio={}, backlog_len=0, ui={})
    _ = manager.save_slot("valid_1", cp1)
    _ = manager.save_slot("valid_2", cp2)

    corrupt_cases: list[tuple[str, str]] = [
        ("slot_broken_ver", json.dumps({"metadata": {"version": "corrupted"}, "checkpoint": {}})),
        (
            "slot_broken_playtime",
            json.dumps({"metadata": {"playtime_seconds": "not_float"}, "checkpoint": {}}),
        ),
        ("slot_int_meta", json.dumps({"metadata": 123, "checkpoint": {}})),
        ("slot_str_meta", json.dumps({"metadata": "not_a_dict", "checkpoint": {}})),
        ("slot_syntax_err", '{"metadata": {"incomplete'),
        ("slot_root_array", "[1, 2, 3]"),
    ]
    for slot_name, payload in corrupt_cases:
        slot_path = tmp_path / f"{slot_name}.json"
        slot_path.write_text(payload, encoding="utf-8")

    for slot_name, _ in corrupt_cases:
        meta = manager.get_slot_metadata(slot_name)
        assert meta is None, f"Expected None for get_slot_metadata({slot_name})"

    valid_meta = manager.get_slot_metadata("valid_1")
    assert valid_meta is not None
    assert isinstance(valid_meta, SaveMetadata)
    assert valid_meta.slot_name == "valid_1"

    slots = manager.list_slots()
    assert len(slots) == 2
    slot_names = {s.slot_name for s in slots}
    assert slot_names == {"valid_1", "valid_2"}
    assert all(isinstance(s, SaveMetadata) for s in slots)


def test_persistent_data(tmp_path: Path) -> None:
    p_path = tmp_path / "persistent.json"
    p = PersistentData(p_path)
    p["seen_endings"] = ["good_end"]
    p.unlocked_gallery = True
    p.save()

    p2 = PersistentData(p_path)
    assert p2["seen_endings"] == ["good_end"]
    assert p2.unlocked_gallery is True


def test_preferences(tmp_path: Path) -> None:
    pref_path = tmp_path / "preferences.json"
    pref = Preferences(text_speed=100.0, music_volume=0.5, fullscreen=True)
    pref.save(pref_path)

    loaded = Preferences.load(pref_path)
    assert loaded.text_speed == 100.0
    assert loaded.music_volume == 0.5
    assert loaded.fullscreen is True
    assert loaded.sfx_volume == 1.0  # default preserved


def test_preferences_load_rejects_methods_and_invalid_types(tmp_path: Path) -> None:
    p = tmp_path / "prefs.json"
    p.write_text(
        json.dumps(
            {
                "load": "evil",
                "__class__": "bad",
                "master_volume": "loud",
                "text_speed": None,
                "fullscreen": "yes",
                "music_volume": 0.4,
            }
        ),
        encoding="utf-8",
    )
    prefs = Preferences.load(p)
    assert prefs.master_volume == 1.0
    assert prefs.text_speed == 50.0
    assert prefs.fullscreen is False
    assert prefs.music_volume == 0.4
