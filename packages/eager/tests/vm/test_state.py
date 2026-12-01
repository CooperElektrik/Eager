"""Unit tests for StorySnapshot, variable management, and persistent state isolation."""

import json
from pathlib import Path

import pytest

import eager.script
from eager.core.events import (
    ChoicePromptEvent,
    DialogueEvent,
    SceneEnterEvent,
    SceneExitEvent,
)
from eager.core.state import CallFrame, StorySnapshot
from eager.core.storage import PersistentData
from eager.vm import StoryRuntimeError, StoryVM

SAMPLE_SCRIPT = """
## Scene 1 --- scene_1
Narrator: Beat 1
Alice: Beat 2
Bob: Beat 3
> scene_2

## Scene 2 --- scene_2
Narrator: Beat 4
"""


def test_variable_get_and_set() -> None:
    graph = eager.script.parse_graph(SAMPLE_SCRIPT)
    vm = StoryVM(graph)
    vm.set_variable("player_name", "Hero")
    vm.set_variable("gold", 150)
    vm.set_variable("has_sword", True)

    assert vm.get_variable("player_name") == "Hero"
    assert vm.get_variable("gold") == 150
    assert vm.get_variable("has_sword") is True
    assert vm.get_variable("unknown_var") is None
    assert vm.get_variable("unknown_var", default=42) == 42


def test_snapshot_serialization() -> None:
    snapshot = StorySnapshot(
        current_scene="scene_1",
        beat_index=2,
        call_stack=(CallFrame(scene_id="main", beat_index=1),),
        variables={"hp": 100, "inventory": ["potion"]},
        visited_scenes=("main", "scene_1"),
    )

    d = snapshot.to_dict()
    assert d["current_scene"] == "scene_1"
    assert d["beat_index"] == 2
    call_stack = d["call_stack"]
    variables = d["variables"]
    assert isinstance(call_stack, list) and len(call_stack) == 1
    assert isinstance(call_stack[0], dict) and call_stack[0]["scene_id"] == "main"
    assert isinstance(variables, dict) and variables["hp"] == 100

    # JSON round-trip
    json_str = json.dumps(snapshot.to_dict(), indent=2)
    parsed = StorySnapshot.from_dict(json.loads(json_str))
    assert snapshot == parsed


def test_save_and_load_restoration() -> None:
    graph = eager.script.parse_graph(SAMPLE_SCRIPT)
    vm = StoryVM(graph)
    vm.set_variable("karma", 10)

    # Step 1: enter scene_1
    vm.step()
    # Step 2: Beat 1
    vm.step()
    # Step 3: Beat 2 (Alice)
    evt = vm.step()
    assert isinstance(evt, DialogueEvent)
    assert evt.speaker == "Alice"

    # Save mid-scene
    saved_snapshot = vm.save()
    assert saved_snapshot.current_scene == "scene_1"
    assert saved_snapshot.variables["karma"] == 10

    # Continue playing further
    vm.set_variable("karma", -5)
    vm.step()  # Bob
    vm.step()  # Jump to scene_2
    vm.step()  # Enter scene_2

    assert vm.current_scene_id == "scene_2"
    assert vm.get_variable("karma") == -5

    # Now restore saved state
    vm.load(saved_snapshot)
    assert vm.current_scene_id == "scene_1"
    assert vm.get_variable("karma") == 10

    # Next beat should resume right at Bob's beat!
    next_evt = vm.step()
    assert isinstance(next_evt, DialogueEvent)
    assert next_evt.speaker == "Bob"


def test_load_invalid_scene_raises_error() -> None:
    graph = eager.script.parse_graph(SAMPLE_SCRIPT)
    vm = StoryVM(graph)
    bad_snapshot = StorySnapshot(
        current_scene="non_existent_scene",
        beat_index=0,
        call_stack=(),
        variables={},
        visited_scenes=(),
    )

    with pytest.raises(StoryRuntimeError):
        vm.load(bad_snapshot)


def test_save_at_choice_load_preserves_choice() -> None:
    script = """
## Scene 1 --- scene_1
Narrator: Before choice
? Option A (opt_a)
? Option B (opt_b)

## Option A --- opt_a
Narrator: Picked A
"""
    graph = eager.script.parse_graph(script)
    vm = StoryVM(graph)
    vm.step()  # SceneEnter
    vm.step()  # Narrator: Before choice
    choice_evt = vm.step()  # ChoicePromptEvent
    assert isinstance(choice_evt, ChoicePromptEvent)
    assert vm.pending_choice is not None

    # Save while choice is pending
    snap = vm.save()
    assert snap.pending_choice_beat is not None

    # Create new VM or load snapshot
    vm2 = StoryVM(graph)
    vm2.load(snap)
    assert vm2.pending_choice is not None
    step_evt = vm2.step()
    assert isinstance(step_evt, ChoicePromptEvent)
    assert len(step_evt.options) == 2

    # Can choose after load!
    vm2.choose(0)
    assert vm2.current_scene_id == "opt_a"


def test_save_after_jump_exit_load_preserves_transition() -> None:
    graph = eager.script.parse_graph(SAMPLE_SCRIPT)
    vm = StoryVM(graph)
    vm.step()  # Enter scene_1
    vm.step()  # Narrator
    vm.step()  # Alice
    vm.step()  # Bob
    exit_evt = vm.step()  # Jump to scene_2 (SceneExitEvent)
    assert isinstance(exit_evt, SceneExitEvent)

    # Save right after jump beat was executed
    snap = vm.save()
    assert snap.next_transition_target == "scene_2"

    vm2 = StoryVM(graph)
    vm2.load(snap)
    enter_evt = vm2.step()
    assert isinstance(enter_evt, SceneEnterEvent)
    assert enter_evt.scene_id == "scene_2"


def test_prng_state_restoration_pcg32() -> None:
    graph = eager.script.parse_graph(SAMPLE_SCRIPT)
    vm1 = StoryVM(graph, rng_seed=42)
    # Consume some random numbers to advance the PCG32 state
    _ = [vm1._rng.random() for _ in range(10)]

    # Save snapshot and round-trip through JSON
    snap = vm1.save()
    assert snap.rng_state is not None
    json_str = json.dumps(snap.to_dict())
    restored_snap = StorySnapshot.from_dict(json.loads(json_str))

    # Confirm compact 2-element [state, inc] PCG32 state
    assert restored_snap.rng_state is not None
    assert len(restored_snap.rng_state) == 2
    assert all(isinstance(v, int) and not isinstance(v, bool) for v in restored_snap.rng_state)

    # Generate expected future random stream from original VM
    expected_next = [vm1._rng.random() for _ in range(10)]

    # Load snapshot into new VM - should restore exact PCG32 sequence
    vm2 = StoryVM(graph)
    vm2.load(restored_snap)

    # Verify new VM generates exactly identical numbers in sequence
    actual_next = [vm2._rng.random() for _ in range(10)]
    assert expected_next == actual_next


def test_pcg32_determinism_and_bounds() -> None:
    from eager.vm.runtime import PCG32

    rng_a = PCG32(12345)
    rng_b = PCG32(12345)
    assert [rng_a.randint(1, 6) for _ in range(20)] == [rng_b.randint(1, 6) for _ in range(20)]
    assert [rng_a.uniform(-2.5, 5.0) for _ in range(20)] == [
        rng_b.uniform(-2.5, 5.0) for _ in range(20)
    ]

    for _ in range(50):
        v = rng_a.randint(-3, 3)
        assert -3 <= v <= 3
        f = rng_a.random()
        assert 0.0 <= f < 1.0


def test_persistent_variable_mutation_and_rollback_isolation(tmp_path: Path) -> None:
    script = """
## Start --- start
$ persistent.coins = 10
$ persistent.coins += 5
$ normal_coins = 100
Narrator: Coins: [persistent.coins] and normal: [normal_coins]
@if persistent.coins > 10
    Narrator: Rich!
@else
    Narrator: Poor!
@end
"""
    p_file = tmp_path / "persistent.json"
    p_data = PersistentData(p_file)

    graph = eager.script.parse_graph(script)
    vm = StoryVM(graph, persistent=p_data)

    # Step past scene enter and sets to dialogue
    enter_ev = vm.step()
    assert isinstance(enter_ev, SceneEnterEvent)
    assert enter_ev.type == "scene_enter"
    ev = vm.step()
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "Coins: 15 and normal: 100"

    # Verify persistent object directly mutated
    assert vm.persistent is p_data
    assert vm.get_variable("persistent") is p_data
    assert p_data["coins"] == 15
    assert p_data.coins == 15
    assert "persistent.coins" not in vm.variables
    assert vm.get_variable("persistent.coins") == 15

    # Checkpoint save
    snap = vm.save()
    assert "persistent" not in snap.variables
    assert "persistent.coins" not in snap.variables
    assert snap.variables.get("normal_coins") == 100

    # Step to next beat inside if branch
    ev2 = vm.step()
    assert isinstance(ev2, DialogueEvent)
    assert ev2.text == "Rich!"

    # Now mutate persistent and mutate normal_coins
    vm.set_variable("persistent.coins", 999)
    vm.set_variable("normal_coins", 0)
    assert p_data.coins == 999
    assert vm.get_variable("normal_coins") == 0

    # Restore snapshot (rollback)
    vm.load(snap)
    # normal_coins should be restored, but persistent.coins must NOT be rolled back
    assert vm.persistent is p_data
    assert "persistent" not in vm.variables
    assert vm.get_variable("normal_coins") == 100
    assert vm.get_variable("persistent.coins") == 999
    assert p_data.coins == 999


def test_vm_load_preserves_is_ended() -> None:
    graph = eager.script.parse_graph("## Start --- start\nHello.\n<<\n")
    vm = StoryVM(graph)
    while vm.step() is not None:
        pass
    assert vm.is_ended is True

    snap = vm.save()
    assert snap.is_ended is True

    vm2 = StoryVM(graph)
    vm2.load(snap)
    assert vm2.is_ended is True


def test_vm_load_applies_new_defaults_and_dirty_seen_scenes(tmp_path: Path) -> None:
    from eager.session import GameSession

    script = "@default new_flag = 42\n## Start --- start\nHi\n"
    graph = eager.script.parse_graph(script)
    session = GameSession(graph, save_dir=tmp_path)
    old_snap = StorySnapshot(
        current_scene="start",
        beat_index=0,
        call_stack=(),
        variables={},
        visited_scenes=(),
    )
    session.vm.load(old_snap)
    assert session.vm.variables["new_flag"] == 42

    # Entering a scene marks VM persistent dirty so _flush_persistent saves _seen_scenes
    assert session.vm._persistent_dirty is True
    session._flush_persistent()
    assert session.vm._persistent_dirty is False
    assert "start" in session.persistent.get("_seen_scenes", [])
