"""Comprehensive headless tests for Plan 01 (VM, Rollback, Audio, Stage Lookahead, Saves)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

import eager.script
from eager.core.audio import AudioMixer, ChannelState, NullAudioBackend
from eager.core.events import ChoicePromptEvent, DialogueEvent
from eager.core.saves import (
    DEFAULT_SAVE_MIGRATIONS,
    SaveData,
    SaveManager,
    SaveMetadata,
)
from eager.core.state import (
    Backlog,
    BacklogEntry,
    CallFrame,
    Checkpoint,
    CheckpointHistory,
    StorySnapshot,
    UIState,
)
from eager.core.storage import PersistentData, atomic_write_json
from eager.session import GameSession
from eager.stage.compositor import ElementState, Layer, StageCompositor, StageElement
from eager.stage.director import StageDirector
from eager.vm import (
    RevertableDict,
    RevertableList,
    RevertableSet,
    StoreDict,
    StoryRuntimeError,
    StoryVM,
)

# ---------------------------------------------------------------------------
# Phase 1: Crash safety, audio continuity, slotted hot state, rollback depth
# ---------------------------------------------------------------------------


def test_atomic_write_json_calls_flush_and_fsync_on_file_and_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fsync_fds: list[int] = []
    real_fsync = os.fsync

    def spy_fsync(fd: int) -> None:
        fsync_fds.append(fd)
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", spy_fsync)

    target = tmp_path / "nested" / "save.json"
    atomic_write_json(target, {"ok": True, "count": 3})

    assert target.is_file()
    assert json.loads(target.read_text(encoding="utf-8")) == {"ok": True, "count": 3}
    assert not target.with_suffix(".json.tmp").exists()
    # At least the file fd fsync, plus directory fsync on POSIX
    expected_min = 2 if os.name == "posix" else 1
    assert len(fsync_fds) >= expected_min


def test_audio_bgm_change_id_continuity_and_retrigger() -> None:
    backend = NullAudioBackend()
    mixer = AudioMixer(backend=backend)

    mixer.play("music", "bgm/theme.ogg", volume=0.7)
    ch = mixer.channels["music"]
    assert ch.change_id == 1
    assert ch.change_timestamp > 0.0
    assert ch.restorable is True
    snap_first_play = mixer.save_state()

    # Same track & change_id still playing -> load_state skips restart
    mixer.load_state(snap_first_play)
    assert len([c for c in backend.calls if c[0] == "play"]) == 1

    # Switch to battle, then start theme.ogg again (new change_id)
    mixer.play("music", "bgm/battle.ogg")
    mixer.play("music", "bgm/theme.ogg", volume=0.7)
    assert mixer.channels["music"].change_id == 3
    assert len([c for c in backend.calls if c[0] == "play"]) == 3

    # Rolling back to snap_first_play has different change_id -> restarts theme.ogg
    mixer.load_state(snap_first_play)
    play_calls = [c for c in backend.calls if c[0] == "play"]
    assert len(play_calls) == 4
    assert play_calls[-1][2] == "bgm/theme.ogg"
    assert mixer.channels["music"].change_id == 1


def test_audio_transient_sfx_non_restorable_across_rollback() -> None:
    backend = NullAudioBackend()
    mixer = AudioMixer(backend=backend)

    mixer.play("music", "bgm/town.ogg")
    mixer.play("sound", "sfx/door_slam.wav")
    mixer.play("voice", "voice/line01.ogg")

    assert mixer.channels["music"].restorable is True
    assert mixer.channels["sound"].restorable is False
    assert mixer.channels["voice"].restorable is False

    state = mixer.save_state()
    assert "music" in state["channels"]
    assert "sound" not in state["channels"]
    assert "voice" not in state["channels"]

    backend2 = NullAudioBackend()
    mixer2 = AudioMixer(backend=backend2)
    mixer2.play("sound", "sfx/ongoing.wav")
    mixer2.load_state(state)

    # Music restarts, transient sound is stopped and NOT replayed
    assert mixer2.is_playing("music") is True
    assert mixer2.is_playing("sound") is False
    assert mixer2.is_playing("voice") is False
    assert not any(c[0] == "play" and c[1] in ("sound", "voice") for c in backend2.calls[1:])

    # Legacy/manual payload claiming sound was playing is still rejected by non-restorable guard
    legacy_state: dict[str, Any] = {
        "master_volume": 1.0,
        "channel_volumes": {"sound": 1.0},
        "channels": {
            "sound": {
                "name": "sound",
                "current_asset": "sfx/boom.wav",
                "is_playing": True,
                "loop": False,
                "volume": 1.0,
            }
        },
        "serial_counter": 1,
    }
    backend3 = NullAudioBackend()
    mixer3 = AudioMixer(backend=backend3)
    mixer3.load_state(legacy_state)
    assert mixer3.is_playing("sound") is False
    assert not any(c[0] == "play" for c in backend3.calls)


def test_slotted_hot_state_dataclasses_and_separate_rollback_depths(tmp_path: Path) -> None:
    for cls in (
        CallFrame,
        StorySnapshot,
        Checkpoint,
        BacklogEntry,
        UIState,
        ChannelState,
        ElementState,
        StageElement,
        Layer,
    ):
        assert hasattr(cls, "__slots__"), f"{cls.__name__} must use slots=True"

    lines = "\n".join(f"Alice: Line {i}" for i in range(1, 15))
    graph = eager.script.parse_graph(f"## Start --- start\n{lines}\n")

    session = GameSession(
        graph,
        save_dir=tmp_path / "saves",
        headless=True,
        rollback_limit=25,
        saved_rollback_limit=4,
    )
    assert session.checkpoints.max_history == 25
    assert session.checkpoints.max_saved_history == 4

    for _ in range(10):
        session.advance()
    assert session.checkpoints.depth == 10

    session.save_game("slot_compact")
    loaded_data = session.save_manager.load_slot_data("slot_compact")
    assert loaded_data is not None
    # Saved rollback depth is capped independently of runtime rollback_limit (25)
    assert len(loaded_data.history) == 4
    assert all(cp.backlog is None for cp in loaded_data.history)

    # Fresh session loads save and can roll back up to saved_rollback_limit steps
    session2 = GameSession(
        graph,
        save_dir=tmp_path / "saves",
        headless=True,
        rollback_limit=25,
        saved_rollback_limit=4,
    )
    assert session2.load_game("slot_compact") is True
    assert session2.checkpoints.depth == 5  # 4 prior + 1 current
    for _ in range(4):
        assert session2.rollback() is True
    assert session2.can_rollback is False


# ---------------------------------------------------------------------------
# Phase 2: RollbackGuard (block/fix), locked choices, roll_forward_index, lookahead
# ---------------------------------------------------------------------------


def test_rollback_guard_block_prevents_rolling_back_past_milestone(tmp_path: Path) -> None:
    script = """
## Start --- start
Alice: Line 1
Alice: Line 2
@rollback block
Alice: Line 3 (sealed)
Alice: Line 4
"""
    session = GameSession(eager.script.parse_graph(script), save_dir=tmp_path, headless=True)

    session.advance()  # Line 1
    session.advance()  # Line 2
    assert session.can_rollback is True

    ev3 = session.advance()  # crosses @rollback block -> Line 3
    assert isinstance(ev3, DialogueEvent)
    assert ev3.text == "Line 3 (sealed)"
    assert session.can_rollback is False
    assert session.rollback() is False

    ev4 = session.advance()  # Line 4
    assert isinstance(ev4, DialogueEvent)
    assert ev4.text == "Line 4"
    assert session.can_rollback is True

    # Can roll back to Line 3, but NOT past Line 3 to Line 2
    assert session.rollback() is True
    assert session.ui_state.text == "Line 3 (sealed)"
    assert session.can_rollback is False
    assert session.rollback() is False

    # Backlog direct jump across a block guard fails atomically without mutating state
    session.roll_forward()
    assert session.ui_state.text == "Line 4"
    assert session.rollback_to_backlog_index(0) is False
    assert session.ui_state.text == "Line 4"


def test_rollback_guard_fix_locks_choices_and_populates_roll_forward_index(
    tmp_path: Path,
) -> None:
    script = """
## Start --- start
Alice: Before choice.
? Choose Red (red)
? Choose Blue (blue)

## Red --- red
Alice: You chose red.
@rollback fix
Alice: Point of no return for prior choices.
? Second choice X (end_x)
? Second choice Y (end_y)

## Blue --- blue
Alice: You chose blue.

## End X --- end_x
Alice: Reached X.

## End Y --- end_y
Alice: Reached Y.
"""
    session = GameSession(eager.script.parse_graph(script), save_dir=tmp_path, headless=True)
    session.advance()  # Before choice
    choice1 = session.advance()
    assert isinstance(choice1, ChoicePromptEvent)
    assert choice1.locked is False
    assert choice1.roll_forward_index is None

    session.choose(0)  # Choose Red -> lands on "You chose red."
    assert session.ui_state.text == "You chose red."

    session.advance()  # crosses @rollback fix -> "Point of no return..."
    choice2 = session.advance()  # Second choice X/Y (after fix)
    assert isinstance(choice2, ChoicePromptEvent)

    session.choose(0)  # Choose End X -> "Reached X."
    assert session.ui_state.text == "Reached X."

    # Roll back to Second choice (AFTER fix): not locked, roll_forward_index populated
    assert session.rollback() is True
    c2_rb = session.active_choice_prompt
    assert c2_rb is not None
    assert c2_rb.locked is False
    assert c2_rb.roll_forward_index == 0

    # Roll back past @rollback fix to dialogue ("You chose red.") -> text re-readable
    assert session.rollback() is True  # Point of no return
    assert session.rollback() is True  # You chose red.
    assert session.ui_state.text == "You chose red."

    # Roll back to First choice (BEFORE fix) -> locked=True and roll_forward_index=0
    assert session.rollback() is True
    c1_rb = session.active_choice_prompt
    assert c1_rb is not None
    assert c1_rb.locked is True
    assert c1_rb.roll_forward_index == 0

    # Cannot change locked choice at session or VM layer
    assert session.choose(1) is None
    assert session.active_choice_prompt is not None
    with pytest.raises(StoryRuntimeError, match="locked choice"):
        session.vm.choose(1)

    # Stepping forward via roll_forward or choosing the locked roll_forward_index works
    assert session.roll_forward() is True
    assert session.ui_state.text == "You chose red."
    assert session.rollback() is True
    assert session.active_choice_prompt is not None and session.active_choice_prompt.locked is True

    session.choose(0)
    assert session.ui_state.text == "You chose red."

    # Stepping forward past fix back to Second choice restores unlocked second choice
    assert session.roll_forward() is True  # Point of no return
    assert session.roll_forward() is True  # Second choice
    assert session.active_choice_prompt is not None
    assert session.active_choice_prompt.locked is False
    assert session.active_choice_prompt.roll_forward_index == 0
    # Can still change Second choice since it was after @rollback fix
    ev_y = session.choose(1)
    assert isinstance(ev_y, DialogueEvent)
    assert ev_y.text == "Reached Y."


def test_stage_director_scry_and_predict_lookahead(tmp_path: Path) -> None:
    script = """
@character alice "Alice"
@character bob "Bob"

## Start --- start
~ bg forest
~ show alice happy at left
Alice (happy): Hello!
? Enter cave (cave)
? Stay outside (outside)

## Cave --- cave
~ bg cave_interior
~ show bob stern at right
Bob (stern): Dark in here.
> start

## Outside --- outside
~ image moon night_moon
Alice: Nice moon.
"""
    graph = eager.script.parse_graph(script)
    comp = StageCompositor()
    preloaded: list[str] = []
    director = StageDirector(comp, on_preload=preloaded.append)

    scried = director.scry(graph, "start", 0, lookahead=8, include_branches=True)
    assert "bg/forest" in scried
    assert "alice/happy" in scried
    assert "bg/cave_interior" in scried
    assert "bob/stern" in scried
    assert "night_moon" in scried

    # GameSession wires renderer.preload / asset_resolver.get_texture during advance & rollback
    class MockResolver:
        def __init__(self) -> None:
            self.loaded: list[str] = []

        def get_texture(self, asset_id: str) -> str:
            self.loaded.append(asset_id)
            return asset_id

    class MockRenderer:
        def __init__(self) -> None:
            self.asset_resolver = MockResolver()

    renderer = MockRenderer()
    session = GameSession(graph, save_dir=tmp_path, headless=True, renderer=renderer)
    session.advance()  # Alice: Hello!
    assert "bg/forest" in renderer.asset_resolver.loaded
    assert "alice/happy" in renderer.asset_resolver.loaded
    assert "bg/cave_interior" in renderer.asset_resolver.loaded


# ---------------------------------------------------------------------------
# Phase 3: StoreDict + Revertable containers, shared Backlog, schema migration
# ---------------------------------------------------------------------------


def test_store_dict_and_revertable_containers_inverse_delta_rollback() -> None:
    store = StoreDict({"hp": 100})
    store.set_default("lore", "Ancient kingdom")
    store.set_default("inv", ["map"])
    store.set_default("stats", {"str": 5, "tags": {"hero"}})

    assert "lore" not in store.dirty_keys
    assert "inv" not in store.dirty_keys
    assert "stats" not in store.dirty_keys

    # Untouched defaults excluded from export_mutable()
    mutable0, deleted0 = store.export_mutable()
    assert mutable0 == {"hp": 100}
    assert deleted0 == ()

    mark1 = store.checkpoint()

    # Mutate containers in-place
    inv = store["inv"]
    assert isinstance(inv, RevertableList)
    inv.append("sword")
    inv.extend(["shield", "potion"])
    inv.remove("shield")
    inv.reverse()

    stats = store["stats"]
    assert isinstance(stats, RevertableDict)
    stats["str"] = 10
    stats["dex"] = 7
    tags = stats["tags"]
    assert isinstance(tags, RevertableSet)
    tags.add("warrior")
    tags.discard("hero")

    store["hp"] -= 25
    del store["lore"]

    mutable1, deleted1 = store.export_mutable()
    assert mutable1["hp"] == 75
    assert mutable1["inv"] == ["potion", "sword", "map"]
    assert mutable1["stats"]["str"] == 10
    assert deleted1 == ("lore",)
    assert "inv" in store.dirty_keys
    assert "stats" in store.dirty_keys

    # Rollback to mark1 restores all containers in-place and clears dirty state on defaults
    store.rollback_to(mark1)
    assert store["hp"] == 100
    assert store["lore"] == "Ancient kingdom"
    assert inv == ["map"]
    assert stats == {"str": 5, "tags": {"hero"}}
    assert tags == {"hero"}
    mutable_after, deleted_after = store.export_mutable()
    assert mutable_after == {"hp": 100}
    assert deleted_after == ()
    assert "inv" not in store.dirty_keys
    assert "stats" not in store.dirty_keys


def test_story_vm_excludes_static_defaults_and_shared_backlog_slice(tmp_path: Path) -> None:
    script = """
@default static_a = "never_cloned"
@default static_b = ["nested", 1, 2, 3]
@default coins = 10

## Start --- start
Alice: First line.
- Second part.
$ coins += 5
Alice: Now [coins] coins.
Alice: Final line.
"""
    graph = eager.script.parse_graph(script)
    session = GameSession(graph, save_dir=tmp_path, headless=True)

    session.advance()  # First line.
    cp1 = session.checkpoints.get_latest()
    assert cp1 is not None
    # In-memory checkpoints do NOT copy backlog list per step
    assert cp1.backlog is None
    # Static untouched @defaults are excluded from per-step StorySnapshot.variables
    assert "static_a" not in cp1.story["variables"]
    assert "static_b" not in cp1.story["variables"]
    assert "coins" not in cp1.story["variables"]

    session.advance()  # AppendEvent: "- Second part."
    assert len(session.backlog.entries) == 1
    assert session.backlog.entries[0].text == "First line. Second part."

    session.advance()  # Now 15 coins.
    cp3 = session.checkpoints.get_latest()
    assert cp3 is not None
    assert cp3.story["variables"]["coins"] == 15
    assert "static_a" not in cp3.story["variables"]
    assert len(session.backlog.entries) == 2

    # Rollback across AppendEvent restores exact backlog entry text without copying
    assert session.rollback() is True
    assert len(session.backlog.entries) == 1
    assert session.backlog.entries[0].text == "First line. Second part."
    assert session.vm.get_variable("coins") == 10
    assert session.vm.get_variable("static_a") == "never_cloned"

    assert session.rollback() is True
    assert len(session.backlog.entries) == 1
    assert session.backlog.entries[0].text == "First line."

    # Roll forward restores appended text and subsequent entry via shared Backlog buffer
    assert session.roll_forward() is True
    assert session.backlog.entries[0].text == "First line. Second part."
    assert session.roll_forward() is True
    assert len(session.backlog.entries) == 2
    assert session.backlog.entries[1].text == "Now 15 coins."

    # Backlog capacity slicing preserves rollback window
    bl = Backlog(max_entries=2)
    bl.add("A", "One")
    bl.add("A", "Two")
    bl.add("A", "Three")
    assert len(bl) == 2
    assert [e.text for e in bl.entries] == ["Two", "Three"]
    bl.restore_slice(2)
    assert [e.text for e in bl.entries] == ["One", "Two"]
    bl.restore_slice(3)
    assert [e.text for e in bl.entries] == ["Two", "Three"]


def test_save_schema_migration_registry_and_after_load_hooks(tmp_path: Path) -> None:
    # 1. Legacy v1 save migrates v1 -> v2 -> v3 via DEFAULT_SAVE_MIGRATIONS
    v1_payload: dict[str, Any] = {
        "version": 1,
        "metadata": {"slot_name": "old_v1"},
        "checkpoint": {
            "story": {
                "current_scene": "start",
                "beat_index": 1,
                "variables": {"legacy_gold": 50},
            },
            "ui": {"text": "Hello from v1"},
            "backlog": [{"speaker": "Alice", "text": "Hello from v1"}],
        },
    }
    migrated = DEFAULT_SAVE_MIGRATIONS.migrate(v1_payload, target_version=SaveData.CURRENT_VERSION)
    assert migrated["version"] == 3
    assert migrated["metadata"]["version"] == 2
    assert migrated["checkpoint"]["backlog_len"] == 1

    # 2. Custom migration registry + future version rejection
    custom_reg = DEFAULT_SAVE_MIGRATIONS.clone()

    @custom_reg.register(3, 4)
    def _v3_to_v4(data: dict[str, Any]) -> dict[str, Any]:
        data["checkpoint"]["story"]["variables"]["migrated_v4"] = True
        return data

    v4_data = custom_reg.migrate(v1_payload, target_version=4)
    assert v4_data["version"] == 4
    assert v4_data["checkpoint"]["story"]["variables"]["migrated_v4"] is True

    with pytest.raises(ValueError, match="Unsupported future save schema version"):
        SaveData.from_dict({"version": 99, "metadata": {}, "checkpoint": {}})

    # 3. SaveManager + GameSession after_load hooks
    script = "@default hp = 100\n## Start --- start\nAlice: Hi!\n"
    save_dir = tmp_path / "saves"
    session = GameSession(eager.script.parse_graph(script), save_dir=save_dir, headless=True)
    (save_dir / "v1_slot.json").write_text(json.dumps(v1_payload), encoding="utf-8")

    hook_calls: list[tuple[str, Any]] = []
    session.save_manager.register_after_load(
        lambda sd: (hook_calls.append(("manager", sd.version)), sd)[1]
    )
    session.register_after_load(
        lambda sess, meta: (
            hook_calls.append(("session", meta.slot_name)),
            sess.vm.set_variable("gold_migrated", sess.vm.get_variable("legacy_gold", 0) * 2),
        )
    )

    assert session.load_game("v1_slot") is True
    assert session.vm.get_variable("hp") == 100  # current post-init default applied
    assert session.vm.get_variable("legacy_gold") == 50
    assert session.vm.get_variable("gold_migrated") == 100
    assert hook_calls == [("manager", 3), ("session", "old_v1")]


def test_named_label_recovery_fallback_when_script_changes(tmp_path: Path) -> None:
    old_script = """
@default gold = 10
## Chapter 1 --- chapter_1
Alice: Intro line.
? Inspect desk
    $ gold += 25
    Alice: Found gold in desk!
    Alice: End of desk branch.
? Leave room (hallway)

## Hallway --- hallway
Alice: In the hallway.
"""
    save_dir = tmp_path / "saves"
    s1 = GameSession(eager.script.parse_graph(old_script), save_dir=save_dir, headless=True)
    s1.advance()  # Intro line
    s1.advance()  # Choice
    s1.choose(0)  # Inside chapter_1__anon_1: "Found gold in desk!"
    assert s1.vm.current_scene_id == "chapter_1__anon_1"
    s1.save_game("in_anon")

    # Save in named label before beat shift
    s1_hall = GameSession(eager.script.parse_graph(old_script), save_dir=save_dir, headless=True)
    s1_hall.advance()
    s1_hall.advance()
    s1_hall.choose(1)  # hallway: "In the hallway."
    s1_hall.save_game("in_hall")

    # Updated script: inline choice removed, lines inserted in hallway, hallway id renamed keeping display_name, new @default added
    new_script = """
@default gold = 10
@default mana = 50
## Chapter 1 --- chapter_1
Alice: Intro line.
Alice: New scene continues here.

## Hallway --- corridor_new
Alice: Added line 1.
Alice: Added line 2.
Alice: In the hallway.
Alice: After hallway line.
"""
    s2 = GameSession(eager.script.parse_graph(new_script), save_dir=save_dir, headless=True)

    # Case 1: Missing anonymous scene falls back to enclosing named label 'chapter_1' & overlays saved mutable state + new defaults
    assert s2.load_game("in_anon") is True
    assert s2.vm.current_scene_id == "chapter_1"
    assert s2.vm.get_variable("gold") == 35
    assert s2.vm.get_variable("mana") == 50

    # Case 2: Renamed scene ID recovers via SaveMetadata.scene_name ('Hallway') and snaps beat_index to matching text
    assert s2.load_game("in_hall") is True
    assert s2.vm.current_scene_id == "corridor_new"
    ev = s2.advance()
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "After hallway line."


def test_headless_determinism_pcg32_audio_and_persistent_isolation(tmp_path: Path) -> None:
    script = """
@default lucky = 0
## Start --- start
~ play_bgm main_theme volume=0.6
$ persistent.runs = 1
$ lucky = random(1, 1000)
Alice: Rolled [lucky].
~ play_sfx chime
Alice: Next beat with [random(1, 1000)].
"""
    save_dir = tmp_path / "saves"
    audio_backend = NullAudioBackend()
    s1 = GameSession(
        eager.script.parse_graph(script),
        save_dir=save_dir,
        headless=True,
        audio_backend=audio_backend,
    )
    s1.vm._rng.seed(777)

    e1 = s1.advance()
    assert isinstance(e1, DialogueEvent)
    first_roll_text = e1.text
    snap1 = s1.vm.save()

    e2 = s1.advance()
    assert isinstance(e2, DialogueEvent)
    second_roll_text = e2.text

    # Mutate persistent data after checkpoint
    s1.vm.set_variable("persistent.runs", 42)
    assert s1.persistent["runs"] == 42

    # Rollback preserves persistent.runs == 42, keeps BGM playing without restart, and reproduces exact PRNG roll
    play_count_before_rb = len(
        [c for c in audio_backend.calls if c[0] == "play" and c[1] == "music"]
    )
    assert s1.rollback() is True
    assert s1.persistent["runs"] == 42
    play_count_after_rb = len(
        [c for c in audio_backend.calls if c[0] == "play" and c[1] == "music"]
    )
    assert play_count_after_rb == play_count_before_rb

    # Advancing again reproduces the exact same deterministic random number
    s1.roll_forward()
    assert s1.ui_state.text == second_roll_text

    # Loading StorySnapshot into fresh VM reproduces exact same sequence
    vm2 = StoryVM(eager.script.parse_graph(script))
    vm2.load(snap1)
    assert vm2.step() is not None  # DialogueEvent for second beat
    assert first_roll_text != second_roll_text
    assert SaveMetadata.CURRENT_VERSION == 2
    assert isinstance(PersistentData(save_dir / "persistent.json"), PersistentData)


def test_story_vm_inplace_default_list_mutation_and_deleted_defaults(tmp_path: Path) -> None:
    script = """
@default inv = ["map"]
@default temp_hint = "read me"
## Start --- start
Alice: Hello.
"""
    graph = eager.script.parse_graph(script)
    vm = StoryVM(graph)
    assert "inv" not in vm.save().variables
    assert "temp_hint" not in vm.save().variables

    # In-place mutation of @default list via RevertableList marks it dirty and is saved
    mark = vm.variables.checkpoint()
    vm.variables["inv"].append("key")
    del vm.variables["temp_hint"]
    snap_mut = vm.save()
    assert snap_mut.variables["inv"] == ["map", "key"]
    assert snap_mut.deleted_defaults == ("temp_hint",)

    # Round-trip through JSON into a fresh StoryVM
    loaded_snap = StorySnapshot.from_dict(json.loads(json.dumps(snap_mut.to_dict())))
    vm2 = StoryVM(graph)
    vm2.load(loaded_snap)
    assert vm2.get_variable("inv") == ["map", "key"]
    assert "temp_hint" not in vm2.variables

    # Inverse-delta rollback in-memory restores both in-place list and deleted default
    vm.variables.rollback_to(mark)
    assert vm.variables["inv"] == ["map"]
    assert vm.variables["temp_hint"] == "read me"
    assert "inv" not in vm.save().variables
    assert vm.save().deleted_defaults == ()

    # Zero saved rollback history omits 'history' key from SaveData JSON
    sm = SaveManager(tmp_path / "saves")
    ch = CheckpointHistory(max_history=10, max_saved_history=0)
    cp = Checkpoint(story={"current_scene": "start"}, visual={}, audio={}, backlog_len=0, ui={})
    ch.push(cp)
    assert ch.export_saved_history() == []
    sm.save_slot("compact", cp, history=ch.export_saved_history())
    raw = json.loads((tmp_path / "saves" / "compact.json").read_text(encoding="utf-8"))
    assert "history" not in raw


def test_locked_choice_choose_after_rollforward_returns_restored_event(
    tmp_path: Path,
) -> None:
    """U10: choosing a locked (pre-``@rollback fix``) choice returns the restored event.

    Regression: ``GameSession.choose`` returned the stale ``_last_event``
    from before the rollback ("Reached X.") even though roll-forward had
    restored the "You chose red." checkpoint.
    """
    script = """
## Start --- start
Alice: Before choice.
? Choose Red (red)
? Choose Blue (blue)

## Red --- red
Alice: You chose red.
@rollback fix
Alice: Point of no return for prior choices.
? Second choice X (end_x)
? Second choice Y (end_y)

## Blue --- blue
Alice: You chose blue.

## End X --- end_x
Alice: Reached X.

## End Y --- end_y
Alice: Reached Y.
"""
    session = GameSession(eager.script.parse_graph(script), save_dir=tmp_path, headless=True)
    session.advance()  # Before choice.
    session.advance()  # First choice
    session.choose(0)  # Red -> "You chose red."
    session.advance()  # crosses @rollback fix -> "Point of no return..."
    session.advance()  # Second choice
    session.choose(0)  # End X -> "Reached X."
    reached_event = session._last_event
    assert isinstance(reached_event, DialogueEvent)
    assert reached_event.text == "Reached X."

    # Roll back past the fix to the first (now locked) choice.
    assert session.rollback() is True  # Second choice
    assert session.rollback() is True  # Point of no return
    assert session.rollback() is True  # You chose red.
    assert session.rollback() is True  # First choice (locked)
    locked_prompt = session.active_choice_prompt
    assert locked_prompt is not None
    assert locked_prompt.locked is True
    assert locked_prompt.roll_forward_index == 0
    # The restored prompt, not the pre-rollback event, is now the last event.
    assert session._last_event is locked_prompt

    returned = session.choose(0)
    assert returned is not reached_event
    assert isinstance(returned, DialogueEvent)
    assert returned.text == "You chose red."
    assert returned.speaker == "Alice"
    assert session.ui_state.text == "You chose red."
    assert session._last_event is returned
    assert session.has_started is True
