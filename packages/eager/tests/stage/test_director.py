"""Tests for StageDirector event and hook dispatching."""

from __future__ import annotations

from typing import Any

import pytest

from eager.core.audio import AudioMixer, NullAudioBackend
from eager.core.events import (
    AppendEvent,
    ChoiceOption,
    ChoicePromptEvent,
    DialogueEvent,
    EventDispatcher,
    FreshBoxEvent,
    HookEvent,
    NarrationEvent,
    SceneEnterEvent,
    SceneExitEvent,
    StoryEndEvent,
)
from eager.core.hooks import parse_hook_args
from eager.core.state import UIState
from eager.core.types import WHITE, Color
from eager.script import BUILTIN_HOOK_NAMES, parse_graph
from eager.stage.compositor import StageCompositor
from eager.stage.director import StageDirector
from eager.vm.runtime import StoryVM


def test_director_hook_dispatch() -> None:
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp)
    disp = EventDispatcher()
    director.bind(disp)

    # Test ~ bg
    disp.dispatch(HookEvent(hook_name="bg", args="castle_gate with cut", line_number=1))
    items = comp.render_list()
    assert len(items) == 1
    assert items[0].asset_id == "bg/castle_gate"

    # Test ~ show
    disp.dispatch(HookEvent(hook_name="show", args="alice happy at left with cut", line_number=2))
    items = comp.render_list()
    assert len(items) == 2
    alice = next(it for it in items if it.layer == "characters")
    assert alice.asset_id == "alice/happy"
    assert alice.x == 480.0

    # Test ~ move
    disp.dispatch(HookEvent(hook_name="move", args="alice to right duration=0.0", line_number=3))
    alice_moved = next(it for it in comp.render_list() if it.layer == "characters")
    assert alice_moved.x == 1440.0

    # Test ~ expr
    disp.dispatch(HookEvent(hook_name="expr", args="alice stern", line_number=4))
    alice_expr = next(it for it in comp.render_list() if it.layer == "characters")
    assert alice_expr.asset_id == "alice/stern"

    # Test ~ hide
    disp.dispatch(HookEvent(hook_name="hide", args="alice with cut", line_number=5))
    chars = [it for it in comp.render_list() if it.layer == "characters"]
    assert len(chars) == 0


def test_director_dialogue_emotion_with_display_name_and_character_id_mapping() -> None:
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp)
    disp = EventDispatcher()
    director.bind(disp)

    # Register character h as Hoshiko
    director.stage_ctrl.register_character("h", name="Hoshiko")

    # Show character on stage using character ID 'h'
    comp.show_character("h", "neutral", position="center", transition="cut")
    assert comp.render_list()[0].asset_id == "h/neutral"

    # DialogueEvent emitted with display name 'Hoshiko' and emotion 'happy'
    dlg = DialogueEvent(
        speaker="Hoshiko",
        text="Hello!",
        voice=None,
        emotion="happy",
        line_number=5,
    )
    disp.dispatch(dlg)
    assert comp.render_list()[0].asset_id == "h/happy"

    # Test handle_expr with display name
    director.stage_ctrl.handle_expr(parse_hook_args("Hoshiko sad"))
    assert comp.render_list()[0].asset_id == "h/sad"

    # Test handle_move with display name
    director.stage_ctrl.handle_move(parse_hook_args("Hoshiko to left"))
    comp.step(0.6)
    assert comp.render_list()[0].x == pytest.approx(480.0)

    # Test handle_hide with display name
    director.stage_ctrl.handle_hide(parse_hook_args("Hoshiko with cut"))
    assert len(comp.render_list()) == 0


def test_director_scene_bg_auto_mapping_and_hook() -> None:
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp)
    disp = EventDispatcher()
    director.bind(disp)

    # Programmatic registration
    director.stage_ctrl.register_scene_bg("forest_clearing", "bg/forest", transition="cut")
    disp.dispatch(
        SceneEnterEvent(
            scene_id="forest_clearing",
            display_name="Forest Clearing",
            line_number=1,
        )
    )
    items = comp.render_list()
    assert len(items) == 1
    assert items[0].asset_id == "bg/forest"

    # ~ scene_bg hook registration
    disp.dispatch(
        HookEvent(
            hook_name="scene_bg",
            args="intro bg/town with dissolve duration=1.0",
            line_number=2,
        )
    )
    assert "intro" in director.stage_ctrl.scene_backgrounds
    assert director.stage_ctrl.scene_backgrounds["intro"] == ("bg/town", "dissolve", 1.0)

    disp.dispatch(SceneEnterEvent(scene_id="intro", display_name="Intro", line_number=3))
    comp.step(1.0)
    bg_layer = comp.stage.get_layer("background")
    assert bg_layer is not None
    bg_elem = bg_layer.get_element("bg_main")
    assert bg_elem is not None
    assert bg_elem.asset_id == "bg/town"


def test_director_ui_state_event_lifecycle() -> None:
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp)
    disp = EventDispatcher()
    director.bind(disp)

    # Dialogue
    disp.dispatch(
        DialogueEvent(speaker="Alice", text="Hello there!", voice=None, emotion="happy", line_number=5)
    )
    assert director.ui_state.speaker == "Alice"
    assert director.ui_state.text == "Hello there!"
    assert director.ui_state.emotion == "happy"
    assert director.ui_state.choices == []
    assert not director.ui_state.is_finished

    # Append & FreshBox
    disp.dispatch(AppendEvent(text="more", line_number=6))
    assert director.ui_state.speaker == "Alice"
    assert director.ui_state.text == "Hello there! more"

    disp.dispatch(FreshBoxEvent(text="fresh", line_number=7))
    assert director.ui_state.speaker == "Alice"
    assert director.ui_state.text == "fresh"

    # Narration clears speaker and emotion
    disp.dispatch(NarrationEvent(text="The sun began to set.", line_number=12))
    assert director.ui_state.speaker is None
    assert director.ui_state.text == "The sun began to set."
    assert director.ui_state.emotion is None
    assert director.ui_state.choices == []

    # Choices
    disp.dispatch(
        ChoicePromptEvent(
            options=(
                ChoiceOption(index=0, text="Go left", target="left_path", line_number=10),
                ChoiceOption(index=1, text="Go right", target="right_path", line_number=11),
            ),
            line_number=10,
        )
    )
    assert len(director.ui_state.choices) == 2
    assert director.ui_state.choices[0].text == "Go left"
    assert director.ui_state.choices[1].target == "right_path"

    # SceneExit clears UI state
    disp.dispatch(SceneExitEvent(scene_id="clearing", transition_kind="jump", target="cave", line_number=20))
    assert director.ui_state.speaker is None
    assert director.ui_state.text == ""
    assert director.ui_state.emotion is None
    assert director.ui_state.choices == []

    # StoryEnd marks finished
    disp.dispatch(StoryEndEvent(scene_id="ending", reason="completed"))
    assert director.ui_state.is_finished


def test_director_character_color_and_name_resolution() -> None:
    comp = StageCompositor()
    director = StageDirector(comp)
    disp = EventDispatcher()
    director.bind(disp)

    director.stage_ctrl.register_character(
        "alice", name="Alice", color="#ff77aa", side_image="side/alice.png"
    )

    # Dialogue with display name "Alice" should match character_id "alice"
    disp.dispatch(
        DialogueEvent(speaker="Alice", text="Hello!", voice=None, emotion=None, line_number=1)
    )
    assert director.ui_state.speaker == "Alice"
    assert director.ui_state.side_image == "side/alice.png"
    assert director.ui_state.speaker_color == Color.from_hex("#ff77aa")


# ---------------------------------------------------------------------- #
# Scene, Image, Side Image & Overlay Director Hooks
# ---------------------------------------------------------------------- #


def test_scene_image_and_hide_element_hooks() -> None:
    compositor = StageCompositor()
    director = StageDirector(compositor)
    dispatcher = EventDispatcher()
    director.bind(dispatcher)

    # Put a character sprite on the stage
    compositor.show_character("alice", "happy", position="center", transition="cut")
    char_layer0 = compositor.stage.get_layer("characters")
    assert char_layer0 is not None
    assert "alice" in char_layer0.elements

    # ~ scene clears characters and sets background
    director.stage_ctrl.handle_scene(parse_hook_args("forest with cut"))
    char_layer = compositor.stage.get_layer("characters")
    assert char_layer is not None
    assert len(char_layer.elements) == 0
    bg_layer = compositor.stage.get_layer("background")
    assert bg_layer is not None
    assert "bg_main" in bg_layer.elements
    assert bg_layer.elements["bg_main"].asset_id == "bg/forest"

    # ~ image displays arbitrary foreground element and ~ hide_image removes it
    dispatcher.dispatch(
        HookEvent(hook_name="image", args="item_sword props/sword at center z=50", line_number=1)
    )
    fg_layer = compositor.stage.get_layer("foreground")
    assert fg_layer is not None
    elem = fg_layer.get_element("item_sword")
    assert elem is not None
    assert elem.asset_id == "props/sword"

    dispatcher.dispatch(HookEvent(hook_name="hide_image", args="item_sword", line_number=2))
    assert fg_layer.get_element("item_sword") is None

    # Arbitrary layer via ~ image and removal via ~ hide_element
    dispatcher.dispatch(
        HookEvent(hook_name="image", args="icon ui/icon layer=custom_layer", line_number=3)
    )
    custom_layer = compositor.stage.get_layer("custom_layer")
    assert custom_layer is not None
    assert custom_layer.get_element("icon") is not None

    dispatcher.dispatch(
        HookEvent(hook_name="hide_element", args="custom_layer icon", line_number=4)
    )
    assert custom_layer.get_element("icon") is None


def test_side_image_resolution() -> None:
    compositor = StageCompositor()
    director = StageDirector(compositor)

    director.stage_ctrl.register_character(
        "alice", asset_prefix="char/alice", side_image="side/alice"
    )
    director.stage_ctrl.register_character("bob", asset_prefix="char/bob")

    # Alice has explicit side_image
    side_alice = director.stage_ctrl.resolve_side_image("alice", "happy")
    assert side_alice == "side/alice"

    # Bob falls back to asset_prefix + emotion
    side_bob = director.stage_ctrl.resolve_side_image("bob", "smile")
    assert side_bob == "char/bob_smile"

    # Unknown speaker has no side image
    assert director.stage_ctrl.resolve_side_image("unknown", None) is None


def test_director_fade_in_hook_parses_color() -> None:
    """StageController.handle_fade_in parses optional duration and color arguments."""
    director = StageDirector(StageCompositor(1920, 1080))
    director.stage_ctrl.handle_fade_in(parse_hook_args("duration=0.5 color=#ff0000"))

    items = director.compositor.render_list()
    assert len(items) == 1
    assert items[0].asset_id == "__builtin_color_rect__"
    assert items[0].tint.r == pytest.approx(1.0)
    assert items[0].tint.g == pytest.approx(0.0)
    assert items[0].tint.b == pytest.approx(0.0)


def test_director_invalid_colors_do_not_crash() -> None:
    """Verify invalid color hex strings in hooks and UIState.from_dict fall back safely."""
    comp = StageCompositor()
    director = StageDirector(comp)
    dispatcher = EventDispatcher()
    director.bind(dispatcher)

    dispatcher.dispatch(HookEvent(hook_name="fade_out", args="color=notacolor", line_number=1))
    dispatcher.dispatch(
        HookEvent(hook_name="show", args="alice at center tint=notacolor", line_number=2)
    )

    chars = comp.stage.get_layer("characters")
    assert chars is not None
    elem = chars.get_element("alice")
    assert elem is not None
    assert elem.state.tint == WHITE

    ui = UIState.from_dict({"text": "hi", "speaker_color": "#xyz"})
    assert ui.speaker_color is None


def test_director_show_case_and_move_invalid_easing() -> None:
    comp = StageCompositor(1280, 720)
    director = StageDirector(comp)
    director.stage_ctrl.handle_show(parse_hook_args("alice Happy at center with cut"))
    char_layer = comp.stage.get_layer("characters")
    assert char_layer is not None
    elem = char_layer.elements.get("alice")
    assert elem is not None
    assert elem.asset_id == "alice/happy"

    # Should not raise ValueError on unknown easing, falling back to default easing
    director.stage_ctrl.handle_move(parse_hook_args("alice to left duration=0.5 easing=bogus_easing"))
    comp.step(0.6)
    assert elem.state.position.x == pytest.approx(320.0)


def test_director_save_load_visual_state_roundtrip() -> None:
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp)

    director.stage_ctrl.handle_scene_bg(parse_hook_args("intro bg_intro with cut duration=0.2"))
    comp.set_background("bg/castle", transition="cut")
    comp.show_character("bob", "stern", position="left", transition="cut")
    director.ui_state.speaker = "Bob"
    director.ui_state.text = "State check"

    saved = director.stage_ctrl.save_visual_state()
    assert "compositor" in saved
    assert "scene_backgrounds" in saved
    ui_saved = director.dialogue_ctrl.save_ui_state()

    # Modify state further
    comp.show_character("alice", "happy", position="right", transition="cut")
    director.ui_state.speaker = "Alice"
    assert len(comp.render_list()) == 3

    # Restore state via load_visual_state and restore_ui_state
    director.stage_ctrl.load_visual_state(saved)
    director.dialogue_ctrl.restore_ui_state(ui_saved)
    assert len(comp.render_list()) == 2
    assert director.ui_state.speaker == "Bob"
    assert director.ui_state.text == "State check"

    # Restoring into a compositor with different dimensions restores virtual size & scene_backgrounds
    comp2 = StageCompositor(800, 600)
    director2 = StageDirector(comp2)
    director2.stage_ctrl.load_visual_state(saved)
    assert "intro" in director2.stage_ctrl.scene_backgrounds
    assert comp2.virtual_width == 1920
    assert comp2.layout.virtual_width == 1920
    assert comp2.layout.virtual_height == 1080


def test_builtin_hook_names_covers_stage_director_bind() -> None:
    bound: set[str] = set()

    class _Recorder:
        def on_hook(self, hook_name: str, /) -> Any:
            bound.add(hook_name)
            return lambda fn: fn

        def on_event(self, event_type: type[Any], /) -> Any:
            return lambda fn: fn

    director = StageDirector(StageCompositor(1920, 1080))
    director.bind(_Recorder())
    # Equality, not subset: every builtin hook must have a handler. The old
    # subset assertion is how the unhandled "~ input" hook slipped through.
    # "~ input" is the sole exception: the VM intercepts it and returns a
    # TextInputPromptEvent instead of dispatching a HookEvent, so no stage
    # handler is bound for it (its prompt flow is covered in VM tests).
    assert bound == BUILTIN_HOOK_NAMES - {"input"}


def test_e2e_screenplay_execution_and_stage_state() -> None:
    screenplay = """
    ## Courtyard --- courtyard
    ~ bg castle_courtyard with cut
    ~ show alice cheerful at left with cut
    Alice (excited): Look over there!
    ~ show guard stern at right with cut
    Guard: Halt! Who goes there?
    Alice (serious): We are travelers.
    ~ move alice to center duration=0.0
    ~ hide guard with cut
    ? Step forward into the hall (hall)
    ? Flee into the woods (woods)

    ## Great Hall --- hall
    ~ bg hall_interior with cut
    Narrator: You entered the hall.

    ## Dark Woods --- woods
    ~ bg dark_woods with cut
    Narrator: You fled into the woods.
    """
    graph = parse_graph(screenplay)
    vm = StoryVM(graph)
    dispatcher = EventDispatcher()

    compositor = StageCompositor(1920, 1080)
    director = StageDirector(compositor)
    director.bind(dispatcher)

    choice_event = dispatcher.run_until_pause(vm)
    assert choice_event is not None
    assert choice_event.type == "choice_prompt"

    items = compositor.render_list()
    assert len(items) == 2

    bg_item = next(it for it in items if it.layer == "background")
    assert bg_item.asset_id == "bg/castle_courtyard"

    alice_item = next(it for it in items if it.layer == "characters")
    assert alice_item.asset_id == "alice/serious"
    assert alice_item.x == 960.0

    guard_items = [it for it in items if "guard" in it.asset_id]
    assert len(guard_items) == 0

    story_save = vm.save()
    visual_save = compositor.save_state()

    vm.choose(0)
    _ = dispatcher.run_until_pause(vm)
    assert vm.is_ended

    hall_items = compositor.render_list()
    hall_bg = next(it for it in hall_items if it.layer == "background")
    assert hall_bg.asset_id == "bg/hall_interior"

    vm.load(story_save)
    compositor.load_state(visual_save)

    restored_items = compositor.render_list()
    assert len(restored_items) == 2
    restored_bg = next(it for it in restored_items if it.layer == "background")
    assert restored_bg.asset_id == "bg/castle_courtyard"
    restored_alice = next(it for it in restored_items if it.layer == "characters")
    assert restored_alice.asset_id == "alice/serious"
    assert restored_alice.x == 960.0


# ---------------------------------------------------------------------- #
# Audio Hooks & Voice Integration
# ---------------------------------------------------------------------- #


class TestDirectorAudioHooks:
    def test_stage_director_audio_hooks(self) -> None:
        backend = NullAudioBackend()
        mixer = AudioMixer(backend=backend)
        compositor = StageCompositor()
        director = StageDirector(compositor, audio=mixer)
        dispatcher = EventDispatcher()
        director.bind(dispatcher)

        dispatcher.dispatch(
            HookEvent(
                hook_name="play", args="music title.ogg fade=1.0 volume=0.9 loop=True", line_number=1
            )
        )
        assert mixer.channels["music"].is_playing
        assert backend.calls[-1][0] == "play"
        assert backend.calls[-1][1] == "music"

        dispatcher.dispatch(
            HookEvent(hook_name="play", args="sound hit.ogg volume=0.7", line_number=2)
        )
        assert "sound" in mixer.channels
        assert backend.calls[-1][0] == "play"
        assert backend.calls[-1][1] == "sound"

        dispatcher.dispatch(
            HookEvent(hook_name="play", args="voice voice_line.ogg", line_number=3)
        )
        assert mixer.channels["voice"].is_playing
        assert backend.calls[-1][0] == "play"
        assert backend.calls[-1][1] == "voice"

        dispatcher.dispatch(HookEvent(hook_name="volume", args="music 0.5", line_number=4))
        assert mixer.channels["music"].volume == pytest.approx(0.5)

        dispatcher.dispatch(HookEvent(hook_name="pause", args="music", line_number=5))
        assert mixer.channels["music"].is_paused is True

        dispatcher.dispatch(HookEvent(hook_name="resume", args="music", line_number=6))
        assert mixer.channels["music"].is_paused is False

        dispatcher.dispatch(HookEvent(hook_name="stop", args="music fade=0.5", line_number=7))
        assert mixer.channels["music"].fade_duration == 0.5

    def test_stage_director_audio_loop_points(self) -> None:
        backend = NullAudioBackend()
        mixer = AudioMixer(backend=backend)
        compositor = StageCompositor()
        director = StageDirector(compositor, audio=mixer)
        dispatcher = EventDispatcher()
        director.bind(dispatcher)

        dispatcher.dispatch(
            HookEvent(
                hook_name="play",
                args="music theme.ogg loop=True loop_start=12.5 loop_end=95.0",
                line_number=10,
            )
        )
        assert backend.calls[-1][0] == "play"
        assert backend.calls[-1][1] == "music"
        assert backend.calls[-1][3] is True  # loop
        assert backend.calls[-1][5] == 12.5  # loop_start
        assert backend.calls[-1][6] == 95.0  # loop_end

    def test_stage_director_voice_playback_and_auto_stop(self) -> None:
        backend = NullAudioBackend()
        mixer = AudioMixer(backend=backend)
        compositor = StageCompositor()
        director = StageDirector(compositor, audio=mixer)
        dispatcher = EventDispatcher()
        director.bind(dispatcher)

        # Dialogue with voice clip
        dispatcher.dispatch(
            DialogueEvent(
                speaker="Alice", text="Hello!", voice="alice_01.ogg", emotion=None, line_number=1
            )
        )
        assert mixer.channels["voice"].is_playing
        assert backend.calls[-1][0] == "play"
        assert backend.calls[-1][1] == "voice"
        assert backend.calls[-1][2] == "alice_01.ogg"

        # Dialogue without voice clip stops voice channel
        dispatcher.dispatch(
            DialogueEvent(
                speaker="Alice",
                text="Second line without voice.",
                voice=None,
                emotion=None,
                line_number=2,
            )
        )
        assert not mixer.channels["voice"].is_playing
        assert backend.calls[-1][0] == "stop"
        assert backend.calls[-1][1] == "voice"

        # Narration also stops voice channel
        dispatcher.dispatch(
            DialogueEvent(
                speaker="Alice",
                text="Third line.",
                voice="alice_02.ogg",
                emotion=None,
                line_number=3,
            )
        )
        assert mixer.channels["voice"].is_playing
        dispatcher.dispatch(NarrationEvent(text="A quiet pause.", line_number=4))
        assert not mixer.channels["voice"].is_playing

        # SceneExitEvent stops voice channel
        dispatcher.dispatch(
            DialogueEvent(
                speaker="Alice",
                text="Fourth line.",
                voice="alice_03.ogg",
                emotion=None,
                line_number=5,
            )
        )
        assert mixer.channels["voice"].is_playing
        dispatcher.dispatch(
            SceneExitEvent(scene_id="intro", transition_kind="jump", target=None, line_number=6)
        )
        assert not mixer.channels["voice"].is_playing

        # StoryEndEvent stops voice channel
        dispatcher.dispatch(
            DialogueEvent(
                speaker="Alice",
                text="Fifth line.",
                voice="alice_04.ogg",
                emotion=None,
                line_number=7,
            )
        )
        assert mixer.channels["voice"].is_playing
        dispatcher.dispatch(StoryEndEvent(scene_id="intro", reason="completed"))
        assert not mixer.channels["voice"].is_playing

    def test_stage_director_skip_mode_suppression(self) -> None:
        backend = NullAudioBackend()
        mixer = AudioMixer(backend=backend)
        compositor = StageCompositor()
        is_skipping = False
        director = StageDirector(compositor, audio=mixer, skip_mode_cb=lambda: is_skipping)
        dispatcher = EventDispatcher()
        director.bind(dispatcher)

        # When skip is not active, sound and voice play
        dispatcher.dispatch(HookEvent(hook_name="play", args="sound click.ogg", line_number=1))
        assert backend.calls[-1][1] == "sound"

        dispatcher.dispatch(
            DialogueEvent(
                speaker="Alice", text="Voice line", voice="alice_v.ogg", emotion=None, line_number=2
            )
        )
        assert backend.calls[-1][1] == "voice"

        # When skip is active, sound/voice hook and dialogue voice are dropped
        is_skipping = True
        backend.calls.clear()

        dispatcher.dispatch(HookEvent(hook_name="play", args="sound click2.ogg", line_number=3))
        dispatcher.dispatch(HookEvent(hook_name="play", args="voice clip2.ogg", line_number=4))
        dispatcher.dispatch(
            DialogueEvent(
                speaker="Alice",
                text="Voice line 2",
                voice="alice_v2.ogg",
                emotion=None,
                line_number=5,
            )
        )

        # Only the auto-stop call on voice from dialogue occurs, no play calls for sound/voice
        play_calls = [c for c in backend.calls if c[0] == "play"]
        assert play_calls == []

        # But music/ambient still play during skip mode!
        dispatcher.dispatch(HookEvent(hook_name="play", args="music bgm.ogg", line_number=6))
        assert backend.calls[-1][0] == "play"
        assert backend.calls[-1][1] == "music"

    def test_stage_director_shorthand_audio_hooks_and_aliases(self) -> None:
        """Verify ~ play_bgm, ~ play_sfx, ~ stop_bgm, ~ volume_bgm, and channel= kwargs."""
        backend = NullAudioBackend()
        audio = AudioMixer(backend=backend)
        comp = StageCompositor(1920, 1080)
        director = StageDirector(comp, audio=audio)
        dispatcher = EventDispatcher()
        director.bind(dispatcher)

        dispatcher.dispatch(HookEvent(hook_name="play_bgm", args="theme.ogg", line_number=1))
        assert audio.channels["music"].is_playing
        assert audio.channels["music"].loop is True

        dispatcher.dispatch(HookEvent(hook_name="volume_bgm", args="0.4", line_number=2))
        assert audio.channels["music"].volume == pytest.approx(0.4)

        dispatcher.dispatch(HookEvent(hook_name="pause_bgm", args="", line_number=3))
        assert audio.channels["music"].is_paused is True

        dispatcher.dispatch(HookEvent(hook_name="resume_bgm", args="", line_number=4))
        assert audio.channels["music"].is_paused is False

        dispatcher.dispatch(HookEvent(hook_name="stop_bgm", args="", line_number=5))
        assert not audio.channels["music"].is_playing

        dispatcher.dispatch(
            HookEvent(hook_name="play", args="channel=music track=theme2.ogg", line_number=6)
        )
        assert audio.channels["music"].current_asset == "theme2.ogg"

        dispatcher.dispatch(HookEvent(hook_name="play_sfx", args="click.ogg", line_number=7))
        assert audio.channels["sound"].is_playing

    def test_stage_director_persists_dimmed_characters_across_save_load(self) -> None:
        comp = StageCompositor(1920, 1080)
        director = StageDirector(comp)
        dispatcher = EventDispatcher()
        director.bind(dispatcher)

        comp.show_character("alice", "neutral", position="left", duration=0.0)
        comp.show_character("bob", "neutral", position="right", duration=0.0)
        dispatcher.dispatch(
            DialogueEvent(speaker="Alice", text="Hi Bob", voice=None, emotion=None, line_number=1)
        )
        assert "bob" in director.stage_ctrl._dimmed_characters

        saved = director.stage_ctrl.save_visual_state()
        assert saved["dimmed_characters"] == ["bob"]

        director2 = StageDirector(StageCompositor(1920, 1080))
        director2.stage_ctrl.load_visual_state(saved)
        assert "bob" in director2.stage_ctrl._dimmed_characters
        dispatcher2 = EventDispatcher()
        director2.bind(dispatcher2)
        dispatcher2.dispatch(
            DialogueEvent(speaker="Bob", text="My turn!", voice=None, emotion=None, line_number=2)
        )
        director2.compositor.step(1.0)
        assert "bob" not in director2.stage_ctrl._dimmed_characters
        bob_elem = director2.compositor.stage.layers["characters"].get_element("bob")
        assert bob_elem is not None
        assert bob_elem.state.tint == Color(1.0, 1.0, 1.0, 1.0)


def test_director_exposes_domain_controllers() -> None:
    from eager.stage.controllers import AudioController, DialogueController, StageController

    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp)
    assert isinstance(director.stage_ctrl, StageController)
    assert isinstance(director.audio_ctrl, AudioController)
    assert isinstance(director.dialogue_ctrl, DialogueController)

    director.stage_ctrl.handle_bg(parse_hook_args("forest"))
    bg_layer = comp.stage.get_layer("background")
    assert bg_layer is not None
    bg = bg_layer.get_element("bg_main")
    assert bg is not None
    assert bg.asset_id == "bg/forest"


def test_image_default_z_index_and_tint_regression() -> None:
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp)
    dispatcher = EventDispatcher()
    director.bind(dispatcher)

    dispatcher.dispatch(
        HookEvent(hook_name="image", args="crest props/crest tint=#ff0000", line_number=1)
    )
    fg_layer = comp.stage.get_layer("foreground")
    assert fg_layer is not None
    elem = fg_layer.get_element("crest")
    assert elem is not None
    assert elem.state.z_index == 50
    assert elem.state.tint == Color.from_hex("#ff0000")


def test_audio_stop_pause_resume_all_and_crossfade_unlock_regressions() -> None:
    from eager.core.storage import PersistentData, UnlockRegistry

    backend = NullAudioBackend()
    audio = AudioMixer(backend=backend)
    unlocks = UnlockRegistry(PersistentData())
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp, audio=audio, unlocks=unlocks)
    dispatcher = EventDispatcher()
    director.bind(dispatcher)

    dispatcher.dispatch(HookEvent(hook_name="play", args="music bgm1.ogg", line_number=1))
    dispatcher.dispatch(HookEvent(hook_name="play", args="ambient rain.ogg", line_number=2))
    assert audio.channels["music"].is_playing
    assert audio.channels["ambient"].is_playing

    # ~ pause / ~ resume with no args pauses/resumes all channels
    dispatcher.dispatch(HookEvent(hook_name="pause", args="", line_number=3))
    assert audio.channels["music"].is_paused is True
    assert audio.channels["ambient"].is_paused is True

    dispatcher.dispatch(HookEvent(hook_name="resume", args="", line_number=4))
    assert audio.channels["music"].is_paused is False
    assert audio.channels["ambient"].is_paused is False

    # ~ stop with no args stops all channels
    dispatcher.dispatch(HookEvent(hook_name="stop", args="", line_number=5))
    assert not audio.channels["music"].is_playing
    assert not audio.channels["ambient"].is_playing

    # ~ crossfade_bgm unlocks the track
    dispatcher.dispatch(HookEvent(hook_name="crossfade_bgm", args="bgm2.ogg duration=0.5", line_number=6))
    assert "bgm2.ogg" in unlocks.unlocked_tracks


def test_dialogue_character_id_lookup_and_side_image_none_emotion() -> None:
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp)
    dispatcher = EventDispatcher()
    director.bind(dispatcher)

    director.stage_ctrl.register_character(
        "alice",
        name="Alice",
        asset_prefix="char/alice",
        default_expression="neutral",
        color="#336699",
    )
    director.stage_ctrl.register_character("plain", name="Plain")

    # Resolve side image when emotion is None falls back to default_expression when asset_prefix exists
    assert director.stage_ctrl.resolve_side_image("alice", None) == "char/alice_neutral"
    # Character without side_image or asset_prefix returns None
    assert director.stage_ctrl.resolve_side_image("plain", None) is None
    assert director.stage_ctrl.resolve_side_image("plain", "happy") is None

    # DialogueEvent uses character_id first even if speaker display name differs
    comp.show_character("alice", "neutral", position="left", transition="cut")
    comp.show_character("bob", "neutral", position="right", transition="cut")
    dispatcher.dispatch(
        DialogueEvent(
            speaker="Mystery Voice",
            text="Who goes there?",
            voice=None,
            emotion="happy",
            line_number=1,
            character_id="alice",
        )
    )
    assert director.ui_state.speaker_color == Color.from_hex("#336699")
    assert director.ui_state.side_image == "char/alice_happy"
    assert "bob" in director.stage_ctrl._dimmed_characters
    assert "alice" not in director.stage_ctrl._dimmed_characters
    alice_elem = comp.stage.layers["characters"].get_element("alice")
    assert alice_elem is not None
    assert alice_elem.asset_id == "char/alice/happy"


def test_dialogue_controller_owns_dialogue_reveal_backlog_and_prompts() -> None:
    from eager.core.events import TextInputPromptEvent

    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp, get_text_speed=lambda: 10.0)
    dlg = director.dialogue_ctrl
    dispatcher = EventDispatcher()
    director.bind(dispatcher)

    # DialogueEvent updates UIState, Backlog, and TextReveal atomically
    dispatcher.dispatch(
        DialogueEvent(speaker="Alice", text="Hello world", voice="v1.ogg", emotion=None, line_number=1)
    )
    assert dlg.ui_state.text == "Hello world"
    assert dlg.ui_state.visible_chars == 0
    assert dlg.text_reveal is not None
    assert not dlg.is_reveal_complete
    assert len(dlg.backlog.entries) == 1
    assert dlg.backlog.entries[0].voice == "v1.ogg"

    # Stepping reveal advances visible_chars; AppendEvent continues from plain length
    dlg.step_text_reveal(0.5)
    assert dlg.ui_state.visible_chars == 5
    dispatcher.dispatch(AppendEvent(text="today", line_number=2))
    assert dlg.ui_state.text == "Hello world today"
    assert dlg.ui_state.visible_chars == len("Hello world")
    assert dlg.backlog.entries[-1].text == "Hello world today"
    assert dlg.complete_text_reveal() is True
    assert dlg.ui_state.visible_chars is None
    assert dlg.is_reveal_complete

    # ChoicePromptEvent and TextInputPromptEvent update active prompt state and clear reveal
    choice_ev = ChoicePromptEvent(options=(ChoiceOption(index=0, text="Go", target="next"),), line_number=3)
    dispatcher.dispatch(choice_ev)
    assert dlg.active_choice_prompt is choice_ev
    assert dlg.text_reveal is None

    input_ev = TextInputPromptEvent(var_name="hero", prompt="Name?", default="Ada", line_number=4)
    dispatcher.dispatch(input_ev)
    assert dlg.active_text_input is input_ev
    assert dlg.text_input_buffer == "Ada"
    assert dlg.text_reveal is None

    # restore_checkpoint_state restores UIState, backlog, and pending prompts together
    saved_ui = dlg.save_ui_state()
    saved_backlog = dlg.backlog.to_list()
    dlg.clear_state(clear_backlog=True)
    assert dlg.ui_state.text == ""
    assert len(dlg.backlog.entries) == 0
    assert dlg.active_choice_prompt is None
    assert dlg.active_text_input is None

    dlg.restore_checkpoint_state(
        saved_ui,
        backlog_data=saved_backlog,
        pending_choice=choice_ev,
        pending_text_input=input_ev,
    )
    assert dlg.ui_state.text == "Hello world today"
    assert dlg.ui_state.visible_chars is None
    assert len(dlg.backlog.entries) == 1
    assert dlg.active_choice_prompt is choice_ev
    assert dlg.active_text_input is input_ev
    assert dlg.text_input_buffer == "Ada"


def test_scene_hook_cancels_pending_hide_tween_for_reshown_character() -> None:
    """I2: show -> hide(fade) -> ~scene -> re-show -> step past hide duration.

    The orphaned RemoveElement from the fade-out hide must not delete the
    resurrected character.
    """
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp)
    director.stage_ctrl.register_character("alice", asset_prefix="char/alice")

    director.stage_ctrl.handle_show(parse_hook_args("alice happy with cut"))
    char_layer = comp.stage.get_layer("characters")
    assert char_layer is not None and char_layer.get_element("alice") is not None

    director.stage_ctrl.handle_hide(parse_hook_args("alice with fade duration=1.0"))
    # ~scene clears characters (via clear_layer, cancelling the fade tween)
    director.stage_ctrl.handle_scene(parse_hook_args("forest with cut"))
    assert char_layer.get_element("alice") is None

    director.stage_ctrl.handle_show(parse_hook_args("alice happy with cut"))
    assert char_layer.get_element("alice") is not None

    comp.step(1.1)  # past the original hide fade duration
    assert char_layer.get_element("alice") is not None
    assert any(
        it.asset_id == "char/alice/happy" and it.layer == "characters"
        for it in comp.render_list()
    )


def test_expression_alias_normalization_matrix_and_voice_storage() -> None:
    """I11/I17: alias keys/values normalized; happy/Happy/' happy ' resolve
    identically across show, expr, dialogue, and director preload paths."""
    from eager.core.types import CHARACTER_KNOWN_KEYS, CharacterConfig

    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp)
    disp = EventDispatcher()
    director.bind(disp)

    cfg = director.stage_ctrl.register_character(
        "alice",
        name="Alice",
        asset_prefix="char/alice",
        expressions={"  Happy  ": "  Joy  "},
        voice_tag="alice_voice_tag",
        text_sound="blip_alice.wav",
    )
    # I17: storage only (defaults ""), kept out of expression aliases
    assert cfg.expressions == {"happy": "joy"}
    assert cfg.voice_tag == "alice_voice_tag"
    assert cfg.text_sound == "blip_alice.wav"
    assert "voice_tag" in CHARACTER_KNOWN_KEYS
    assert "text_sound" in CHARACTER_KNOWN_KEYS
    plain = director.stage_ctrl.register_character("plain")
    assert plain.voice_tag == ""
    assert plain.text_sound == ""
    assert CharacterConfig("direct").voice_tag == ""
    assert CharacterConfig("direct").text_sound == ""
    # Directly-constructed configs also resolve case/space-insensitively
    assert CharacterConfig("d", expressions={"Happy": "Joy"}).resolve_expression(" happy ") == "joy"

    assert cfg.resolve_expression("happy") == "joy"
    assert cfg.resolve_expression("Happy") == "joy"
    assert cfg.resolve_expression(" happy ") == "joy"
    assert cfg.resolve_expression(" Unknown ") == "unknown"
    assert cfg.resolve_expression("") == ""

    char_layer = comp.stage.get_layer("characters")
    assert char_layer is not None

    # ~show path (hook tokens carry no spaces; case variants exercised here)
    for raw in ("happy", "Happy", "HAPPY"):
        director.stage_ctrl.handle_show(parse_hook_args(f"alice {raw} with cut"))
        elem = char_layer.get_element("alice")
        assert elem is not None and elem.asset_id == "char/alice/joy"

    # ~expr path
    for raw in ("happy", "Happy", "HAPPY"):
        director.stage_ctrl.handle_expr(parse_hook_args(f"alice {raw}"))
        elem = char_layer.get_element("alice")
        assert elem is not None and elem.asset_id == "char/alice/joy"

    # Dialogue path (emotion may carry case/spaces programmatically)
    for emo in ("happy", "Happy", " happy "):
        disp.dispatch(
            DialogueEvent(
                speaker="Alice", text="Hi!", voice=None, emotion=emo, line_number=1
            )
        )
        elem = char_layer.get_element("alice")
        assert elem is not None and elem.asset_id == "char/alice/joy"

    # Director preload extraction for show/expr hooks
    assert director._extract_assets_from_hook(
        "show", parse_hook_args("alice Happy with cut")
    ) == ["char/alice/joy"]
    assert director._extract_assets_from_hook(
        "expr", parse_hook_args("alice HAPPY")
    ) == ["char/alice/joy"]


def test_camera_pan_token_kwargs_and_unknown_positional_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R2#4: `pan` + kwargs pans; unknown positionals warn instead of no-op silently."""
    import logging

    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp)

    # pan token with kwargs works
    director.stage_ctrl.handle_camera(
        parse_hook_args("pan x=100 y=50 zoom=1.5 duration=0")
    )
    assert comp.camera_x == pytest.approx(100.0)
    assert comp.camera_y == pytest.approx(50.0)
    assert comp.camera_zoom == pytest.approx(1.5)

    # Unknown positional warns, kwargs still apply
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="eager.stage.controllers"):
        director.stage_ctrl.handle_camera(parse_hook_args("bogus x=200 duration=0"))
    assert "Unknown ~camera positional" in caplog.text
    assert "bogus" in caplog.text
    assert comp.camera_x == pytest.approx(200.0)

    # Positional-only pan coords are ignored (with a warning), kwargs win
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="eager.stage.controllers"):
        director.stage_ctrl.handle_camera(parse_hook_args("pan 999 888 x=300 duration=0"))
    assert "positional coordinates" in caplog.text
    assert comp.camera_x == pytest.approx(300.0)
    assert comp.camera_y == pytest.approx(50.0)


def _sound_plays(backend: NullAudioBackend, channel: str) -> list[tuple[object, ...]]:
    return [c for c in backend.calls if c[0] == "play" and len(c) > 2 and c[1] == channel]


def test_voice_tag_default_explicit_wins_and_unknown_speaker() -> None:
    """U3: voice_tag is the default voice; an explicit voice overrides it."""
    backend = NullAudioBackend()
    mixer = AudioMixer(backend=backend)
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp, audio=mixer)
    disp = EventDispatcher()
    director.bind(disp)
    director.stage_ctrl.register_character("alice", name="Alice", voice_tag="alice_tag.ogg")

    # No explicit voice -> speaker's voice_tag plays on the voice channel.
    disp.dispatch(
        DialogueEvent(speaker="Alice", text="Hello!", voice=None, emotion=None, line_number=1)
    )
    plays = _sound_plays(backend, "voice")
    assert [(c[1], c[2]) for c in plays] == [("voice", "alice_tag.ogg")]

    # Explicit voice wins over the tag.
    backend.calls.clear()
    disp.dispatch(
        DialogueEvent(
            speaker="Alice", text="Again.", voice="explicit.ogg", emotion=None, line_number=2
        )
    )
    plays = _sound_plays(backend, "voice")
    assert [(c[1], c[2]) for c in plays] == [("voice", "explicit.ogg")]

    # Unknown speaker / no explicit voice -> exactly the old behaviour:
    # no play, and the still-playing voice channel is stopped.
    backend.calls.clear()
    disp.dispatch(
        DialogueEvent(speaker="Bob", text="Who?", voice=None, emotion=None, line_number=3)
    )
    assert _sound_plays(backend, "voice") == []
    assert ("stop", "voice") in backend.calls


def test_text_sound_plays_during_reveal_without_spam() -> None:
    """U3: text_sound ticks on the sound channel as characters are revealed."""
    backend = NullAudioBackend()
    mixer = AudioMixer(backend=backend)
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp, audio=mixer, get_text_speed=lambda: 100.0)
    disp = EventDispatcher()
    director.bind(disp)
    director.stage_ctrl.register_character("alice", name="Alice", text_sound="type.ogg")

    disp.dispatch(
        DialogueEvent(
            speaker="Alice",
            text="Hello there typed world",
            voice=None,
            emotion=None,
            line_number=1,
        )
    )
    assert _sound_plays(backend, "sound") == []

    director.dialogue_ctrl.step_text_reveal(0.05)  # reveals ~5 chars
    plays = _sound_plays(backend, "sound")
    assert [(c[1], c[2]) for c in plays] == [("sound", "type.ogg")]

    # Further steps that reveal more chars do not restart the still-playing
    # clip, and a zero-dt step reveals nothing.
    director.dialogue_ctrl.step_text_reveal(0.05)
    director.dialogue_ctrl.step_text_reveal(0.0)
    director.dialogue_ctrl.complete_text_reveal()
    assert len(_sound_plays(backend, "sound")) == 1

    # Narration has no speaker: it must not tick the previous speaker's sound.
    backend.calls.clear()
    disp.dispatch(NarrationEvent(text="Quiet narration here", line_number=2))
    director.dialogue_ctrl.step_text_reveal(0.05)
    assert _sound_plays(backend, "sound") == []


def test_no_text_sound_for_character_without_one() -> None:
    """Empty/absent text_sound keeps the previous (silent) reveal behaviour."""
    backend = NullAudioBackend()
    mixer = AudioMixer(backend=backend)
    comp = StageCompositor(1920, 1080)
    director = StageDirector(comp, audio=mixer, get_text_speed=lambda: 100.0)
    disp = EventDispatcher()
    director.bind(disp)
    director.stage_ctrl.register_character("alice", name="Alice")

    disp.dispatch(
        DialogueEvent(speaker="Alice", text="Hello there", voice=None, emotion=None, line_number=1)
    )
    director.dialogue_ctrl.step_text_reveal(0.05)
    assert _sound_plays(backend, "sound") == []
    assert _sound_plays(backend, "voice") == []


def test_stage_public_constants_and_checkpoint_accessors() -> None:
    """C4: public tint/dispatcher exports; checkpoint entries prefer public accessors."""
    from types import SimpleNamespace

    from eager.stage import controllers
    from eager.stage.director import StageDirector as _Director

    assert "EventDispatcherLike" in controllers.__all__
    assert "SPEAKER_DIM_TINT" in controllers.__all__
    assert controllers.SPEAKER_DIM_TINT is controllers._SPEAKER_DIM_TINT

    comp = StageCompositor(1920, 1080)
    director = _Director(comp)
    assert director.stage_ctrl.dim_color == controllers.SPEAKER_DIM_TINT

    def cp(asset: str) -> SimpleNamespace:
        return SimpleNamespace(
            visual={
                "compositor": {
                    "stage": {
                        "layers": {
                            "characters": {
                                "elements": {"x": {"state": {"asset_id": asset}}}
                            }
                        }
                    }
                }
            }
        )

    public_fake = SimpleNamespace(
        history_entries=lambda: [cp("pub_hist.ogg")],
        redo_entries=lambda: [cp("pub_redo.ogg")],
        _history=[cp("priv_hist.ogg")],
        _redo=[cp("priv_redo.ogg")],
    )
    assert director._collect_checkpoint_assets(public_fake) == ["pub_hist.ogg", "pub_redo.ogg"]

    private_fake = SimpleNamespace(_history=[cp("priv_hist.ogg")], _redo=[cp("priv_redo.ogg")])
    assert director._collect_checkpoint_assets(private_fake) == [
        "priv_hist.ogg",
        "priv_redo.ogg",
    ]
    assert director._collect_checkpoint_assets(None) == []
