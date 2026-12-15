"""Tests for GameSession, interactions, unified checkpoints, and rollback."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

import eager.script
from eager.core.audio import NullAudioBackend
from eager.core.events import (
    ChoicePromptEvent,
    DialogueEvent,
    InputAction,
    NarrationEvent,
)
from eager.core.state import Checkpoint
from eager.core.storage import PersistentData
from eager.core.types import Color
from eager.session import GameSession
from eager.vm.runtime import StoryRuntimeError

SAMPLE_STORY = """
## Intro --- intro
~ bg castle with cut
~ show alice cheerful at left with cut
Alice: Hello traveler!
~ show bob stern at right with cut
Bob: What do you want?
? Ask about castle (castle)
? Ask about forest (forest)

## Castle --- castle
~ bg throne_room with cut
Alice: Welcome to the throne room.
> end_scene

## Forest --- forest
~ bg deep_forest with cut
Bob: The trees are thick here.
> end_scene

## End Scene --- end_scene
Narrator: The journey concludes.
"""


def test_session_advance_stops_only_on_interactions(tmp_path: Path) -> None:
    graph = eager.script.parse_graph(SAMPLE_STORY)
    session = GameSession(graph, save_dir=tmp_path)

    # First advance: moves past ~ bg and ~ show, stops at first dialogue
    evt1 = session.advance()
    assert evt1 is not None
    assert evt1.type == "dialogue"
    assert session.director.ui_state.speaker == "Alice"
    assert session.director.ui_state.text == "Hello traveler!"
    # Sprites should already be displayed by the compositor
    items = session.compositor.render_list()
    char_items = [it for it in items if it.layer == "characters"]
    assert len(char_items) == 1
    assert char_items[0].asset_id == "alice/cheerful"

    # Second advance: moves past ~ show bob, stops at Bob's dialogue
    evt2 = session.advance()
    assert evt2 is not None
    assert evt2.type == "dialogue"
    assert session.director.ui_state.speaker == "Bob"
    assert session.director.ui_state.text == "What do you want?"
    char_items = [it for it in session.compositor.render_list() if it.layer == "characters"]
    assert len(char_items) == 2

    # Third advance: stops at choice prompt
    evt3 = session.advance()
    assert evt3 is not None
    assert evt3.type == "choice_prompt"
    assert isinstance(evt3, ChoicePromptEvent)
    assert len(evt3.options) == 2


def test_session_rollback_restores_state_and_visuals(tmp_path: Path) -> None:
    graph = eager.script.parse_graph(SAMPLE_STORY)
    session = GameSession(graph, save_dir=tmp_path)

    # Advance to Alice (first checkpoint: cannot roll back yet)
    session.advance()
    assert not session.can_rollback
    assert len([it for it in session.compositor.render_list() if it.layer == "characters"]) == 1

    # Advance to Bob (spawns second character; rollback now available)
    session.advance()
    assert session.can_rollback
    assert len([it for it in session.compositor.render_list() if it.layer == "characters"]) == 2
    assert session.director.ui_state.speaker == "Bob"

    # Roll back to Alice
    ok = session.rollback()
    assert ok is True
    assert session.director.ui_state.speaker == "Alice"
    assert session.director.ui_state.text == "Hello traveler!"
    char_items = [it for it in session.compositor.render_list() if it.layer == "characters"]
    assert len(char_items) == 1
    assert char_items[0].asset_id == "alice/cheerful"


def test_session_transitory_animation_on_save_and_rollback(tmp_path: Path) -> None:
    fade_story = """
## Scene 1 --- scene1
~ bg garden with cut
~ show alice cheerful at center with fade duration=0.5
Alice: Welcome to the garden!
~ show bob stern at right with cut
Bob: I followed you here.
"""
    graph = eager.script.parse_graph(fade_story)
    session = GameSession(graph, save_dir=tmp_path)

    # Advance lands on Alice: Welcome to the garden!
    session.advance()
    assert session.director.ui_state.speaker == "Alice"

    # Advance to Bob
    session.advance()
    assert session.director.ui_state.speaker == "Bob"

    # Roll back to Alice: Welcome to the garden!
    ok = session.rollback()
    assert ok is True
    assert session.director.ui_state.speaker == "Alice"

    # Alice must be fully visible and in render_list, not invisible at opacity 0.0
    char_items = [it for it in session.compositor.render_list() if it.layer == "characters"]
    assert len(char_items) == 1
    assert char_items[0].asset_id == "alice/cheerful"
    assert char_items[0].opacity == 1.0


def test_session_fade_in_and_fade_out_live_animation_lifecycle(tmp_path: Path) -> None:
    fade_story = """
## Scene 1 --- scene1
~ bg garden with cut
~ fade_in duration=1.0
Alice: Welcome to the world!
~ fade_out duration=0.8 color=#ffffff
Alice: Goodbye world!
"""
    graph = eager.script.parse_graph(fade_story)
    session = GameSession(graph, save_dir=tmp_path)

    # 1. Advance lands on first beat
    session.advance()
    assert session.director.ui_state.speaker == "Alice"
    assert session.director.ui_state.text == "Welcome to the world!"

    # Active animation must NOT be wiped by checkpoint capture
    assert session.compositor.timeline.active_count == 1
    overlays = [it for it in session.compositor.render_list() if it.layer == "overlay"]
    assert len(overlays) == 1
    assert overlays[0].opacity == pytest.approx(1.0)

    # Midway through fade_in
    session.update(0.5)
    assert session.compositor.timeline.active_count == 1
    overlays_mid = [it for it in session.compositor.render_list() if it.layer == "overlay"]
    assert len(overlays_mid) == 1
    assert overlays_mid[0].opacity == pytest.approx(0.5)

    # Complete fade_in
    session.update(0.5)
    assert session.compositor.timeline.active_count == 0
    overlays_done = [it for it in session.compositor.render_list() if it.layer == "overlay"]
    assert len(overlays_done) == 0

    # 2. Advance to second beat (fade_out to white)
    session.advance()
    assert session.director.ui_state.text == "Goodbye world!"
    assert session.compositor.timeline.active_count == 1

    # Midway through fade_out
    session.update(0.4)
    overlays_white = [it for it in session.compositor.render_list() if it.layer == "overlay"]
    assert len(overlays_white) == 1
    assert overlays_white[0].opacity == pytest.approx(0.5)
    assert overlays_white[0].tint.r == pytest.approx(1.0)
    assert overlays_white[0].tint.g == pytest.approx(1.0)
    assert overlays_white[0].tint.b == pytest.approx(1.0)

    # Complete fade_out
    session.update(0.4)
    overlays_white_done = [it for it in session.compositor.render_list() if it.layer == "overlay"]
    assert len(overlays_white_done) == 1
    assert overlays_white_done[0].opacity == pytest.approx(1.0)

    # 3. Rollback restores settled state without transitory overlay glitches
    ok = session.rollback()
    assert ok is True
    assert session.director.ui_state.text == "Welcome to the world!"
    overlays_rb = [it for it in session.compositor.render_list() if it.layer == "overlay"]
    assert len(overlays_rb) == 0


def test_session_handle_input_actions(tmp_path: Path) -> None:
    graph = eager.script.parse_graph(SAMPLE_STORY)
    session = GameSession(graph, save_dir=tmp_path)

    session.handle_input(InputAction.ADVANCE)
    assert session.director.ui_state.speaker == "Alice"

    # Toggle UI hide
    session.handle_input(InputAction.HIDE_UI)
    assert session.ui_hidden is True
    session.handle_input(InputAction.HIDE_UI)
    assert session.ui_hidden is False

    # ui_hidden=True: click unhides without advancing past Alice
    session.ui_hidden = True
    assert session.handle_input(InputAction.POINTER_CLICK, x=100.0, y=100.0) is True
    assert session.ui_hidden is False
    assert session.director.ui_state.speaker == "Alice"


def test_session_screens_and_extended_inputs(tmp_path: Path) -> None:
    test_script = """
## Start --- start
Alice: Hello traveler!
Alice: Another day, another adventure.
"""
    graph = eager.script.parse_graph(test_script)
    session = GameSession(graph, save_dir=tmp_path)

    # Built-in screens registered
    assert "title" in session.screens.screens
    assert "save" in session.screens.screens
    assert "load" in session.screens.screens
    assert "preferences" in session.screens.screens
    assert "history" in session.screens.screens

    session.advance()
    assert session.director.ui_state.text == "Hello traveler!"

    # Quicksave / Quickload via InputAction
    session.handle_input(InputAction.QUICK_SAVE)
    session.advance()
    assert session.director.ui_state.text == "Another day, another adventure."

    session.handle_input(InputAction.QUICK_LOAD)
    assert session.director.ui_state.text == "Hello traveler!"

    # Open / close menus via InputAction
    session.handle_input(InputAction.GAME_MENU)
    assert session.screens.is_active
    assert session.screens.active_screen is not None
    assert session.screens.active_screen.name == "game_menu"

    # Pointer click on Resume button in game menu
    resume_btn = session.screens.active_screen.buttons[0]
    assert resume_btn.text == "Resume"
    session.handle_input(
        InputAction.POINTER_CLICK, x=resume_btn.rect.x + 5, y=resume_btn.rect.y + 5
    )
    assert not session.screens.is_active

    # Open history screen via InputAction.HISTORY
    session.handle_input(InputAction.HISTORY)
    assert session.screens.is_active
    assert session.screens.active_screen is not None
    assert session.screens.active_screen.name == "history"

    session.handle_input(InputAction.CANCEL)
    assert not session.screens.is_active


def test_session_typewriter_reveal_and_click_skip(tmp_path: Path) -> None:
    story = """
## Start --- start
Alice: Long dialogue string that takes multiple seconds to reveal fully.
Bob: Second dialogue beat.
"""
    graph = eager.script.parse_graph(story)
    session = GameSession(graph, save_dir=tmp_path)
    session.preferences.text_speed = 10.0  # 10 chars per second

    # Step to first dialogue: starts typewriter reveal
    session.advance()
    assert session.director.ui_state.text.startswith("Long dialogue")
    assert session.pacer.text_reveal is not None
    assert not session.pacer.text_reveal.is_complete
    assert session.director.ui_state.visible_chars == 0

    # Advance 0.5s: 5 chars revealed
    session.update(0.5)
    assert session.director.ui_state.visible_chars == 5
    assert not session.pacer.text_reveal.is_complete

    # First ADVANCE press: should immediately complete reveal without advancing to Bob
    session.handle_input(InputAction.ADVANCE)
    assert session.pacer.text_reveal.is_complete
    assert session.director.ui_state.visible_chars is None
    assert session.director.ui_state.speaker == "Alice"

    # Second ADVANCE press: now advances to Bob
    session.handle_input(InputAction.ADVANCE)
    assert session.director.ui_state.speaker == "Bob"


def test_session_typewriter_append_continuation(tmp_path: Path) -> None:
    story = """
## Start --- start
Alice: Part one.
- Part two.
- Part three.
"""
    graph = eager.script.parse_graph(story)
    session = GameSession(graph, save_dir=tmp_path)
    session.preferences.text_speed = 10.0  # 10 chars per second

    # Step to first dialogue: starts typewriter reveal from 0
    session.advance()
    assert session.director.ui_state.text == "Part one."
    assert session.director.ui_state.visible_chars == 0
    assert session.pacer.text_reveal is not None
    assert session.pacer.text_reveal.current_visible_plain_text == ""

    # Advance typewriter to complete
    session.handle_input(InputAction.ADVANCE)
    assert session.director.ui_state.visible_chars is None

    # Advance to first append beat: should continue from already present text ("Part one.")
    session.handle_input(InputAction.ADVANCE)
    assert session.director.ui_state.text == "Part one. Part two."
    assert session.pacer.text_reveal is not None
    assert not session.pacer.text_reveal.is_complete
    assert session.director.ui_state.visible_chars == len("Part one.")
    assert session.pacer.text_reveal.current_visible_plain_text == "Part one."

    # Update 0.5s: 5 chars revealed (" Part")
    session.update(0.5)
    assert session.director.ui_state.visible_chars == len("Part one.") + 5
    assert session.pacer.text_reveal.current_visible_plain_text == "Part one. Part"

    # Complete typewriter for first append
    session.handle_input(InputAction.ADVANCE)
    assert session.director.ui_state.visible_chars is None

    # Advance to second append beat: should continue from "Part one. Part two."
    session.handle_input(InputAction.ADVANCE)
    assert session.director.ui_state.text == "Part one. Part two. Part three."
    assert session.pacer.text_reveal is not None
    assert not session.pacer.text_reveal.is_complete
    assert session.director.ui_state.visible_chars == len("Part one. Part two.")
    assert session.pacer.text_reveal.current_visible_plain_text == "Part one. Part two."

    # Update 0.5s: 5 chars revealed
    session.update(0.5)
    assert session.director.ui_state.visible_chars == len("Part one. Part two.") + 5
    assert session.pacer.text_reveal.current_visible_plain_text == "Part one. Part two. Part"


def test_session_choice_keyboard_navigation(tmp_path: Path) -> None:
    story = """
## Start --- start
? Option Alpha (alpha)
? Option Beta (beta)
? Option Gamma (gamma)

## Alpha --- alpha
Narrator: Alpha chosen.

## Beta --- beta
Narrator: Beta chosen.

## Gamma --- gamma
Narrator: Gamma chosen.
"""
    graph = eager.script.parse_graph(story)
    session = GameSession(graph, save_dir=tmp_path)
    session.advance()  # reaches choice prompt

    assert session.active_choice_prompt is not None

    # Navigate down: selects first option (0)
    session.handle_input(InputAction.NAV_DOWN)
    assert session.overlay.choice_menu.selected_index == 0

    # Navigate down again: selects second option (1)
    session.handle_input(InputAction.NAV_DOWN)
    assert session.overlay.choice_menu.selected_index == 1

    # Navigate up: selects first option (0)
    session.handle_input(InputAction.NAV_UP)
    assert session.overlay.choice_menu.selected_index == 0

    # Navigate up again: wraps around to last option (2)
    session.handle_input(InputAction.NAV_UP)
    assert session.overlay.choice_menu.selected_index == 2

    # Confirm selection: selects Option Gamma
    session.handle_input(InputAction.CONFIRM)
    assert session.director.ui_state.text == "Gamma chosen."


def test_session_backlog_voice_replay_in_history_screen(tmp_path: Path) -> None:
    story = """
## Main --- main
Alice: {voice:alice_01.ogg} Line with voice.
Bob: Line without voice.
Alice: {voice:alice_02.ogg} Second line with voice.
"""
    graph = eager.script.parse_graph(story)
    session = GameSession(graph, save_dir=tmp_path)

    # Step through all 3 lines
    session.advance()
    session.advance()
    session.advance()

    assert len(session.backlog.entries) == 3
    assert session.backlog.entries[0].voice == "alice_01.ogg"
    assert session.backlog.entries[1].voice is None
    assert session.backlog.entries[2].voice == "alice_02.ogg"

    # Open history screen
    session.handle_input(InputAction.HISTORY)
    assert session.screens.is_active
    assert session.screens.active_screen is not None
    assert session.screens.active_screen.name == "history"

    history_screen = session.screens.active_screen
    # Should have 2 speaker buttons (indices 0 and 2 have voice)
    speaker_btns = [b for b in history_screen.buttons if b.text == "[>]"]
    assert len(speaker_btns) == 2
    assert speaker_btns[0].voice == "alice_01.ogg"
    assert speaker_btns[1].voice == "alice_02.ogg"

    class MockBackend(NullAudioBackend):
        def play(self, channel: str, asset_path: str | Path, **kwargs: Any) -> None:
            self.calls.append(("voice", str(asset_path)))

        def stop(self, channel, **kwargs):
            pass

        def is_playing(self, channel):
            return False

    mock_backend = MockBackend()
    session.audio.backend = mock_backend

    # Click the first speaker button via session click input
    btn0 = speaker_btns[0]
    session.handle_input(InputAction.POINTER_CLICK, x=btn0.rect.x + 1, y=btn0.rect.y + 1)
    assert any(
        c[0] == "voice" and isinstance(c[1], str) and "alice_01.ogg" in c[1]
        for c in mock_backend.calls
    )

    # Also test session.play_voice directly
    session.play_voice("direct_call.ogg")
    assert any(
        c[0] == "voice" and isinstance(c[1], str) and "direct_call.ogg" in c[1]
        for c in mock_backend.calls
    )


def test_session_seen_beats_tracking_and_skip_unseen_protection(tmp_path) -> None:
    test_script = """
## Start --- start
Alice: Line 1
Alice: Line 2
Alice: Line 3
"""
    script_file = tmp_path / "game.es"
    script_file.write_text(test_script, encoding="utf-8")
    save_dir = tmp_path / "saves"
    session = GameSession(script_file, save_dir=save_dir)

    # 1. Initially seen_beats should be empty
    assert session.persistent.get("seen_beats") is None

    # Advance through Line 1 (unread on first playthrough)
    ev1 = session.advance()
    assert isinstance(ev1, DialogueEvent)
    seen1 = session.persistent.get("seen_beats")
    assert isinstance(seen1, list)
    assert len(seen1) == 1  # Interactive Line 1 only
    assert session.is_current_beat_read() is False

    # 2. Advance through Line 2 and flush persistent state (e.g. on quit/exit)
    ev2 = session.advance()
    assert isinstance(ev2, DialogueEvent)
    assert len(session.persistent["seen_beats"]) == 2
    session.persistent.save()

    # 3. Create a fresh session with same persistent data (playthrough 2)
    # Line 1 and 2 are seen, but Line 3 has not been seen yet
    session2 = GameSession(script_file, save_dir=save_dir)
    # By default, preferences.skip_unseen is False
    assert session2.preferences.skip_unseen is False

    # Start at line 1
    session2.advance()
    assert session2.director.ui_state.text == "Line 1"
    assert session2.is_current_beat_read() is True

    # Enable skip mode
    session2.pacer.skip_mode = True
    session2.update(0.1)

    # Line 2 was seen, so skip should advance through Line 2.
    # But Line 3 was NOT seen previously in session.persistent!
    # Therefore skip_mode must automatically drop out at Line 3!
    assert session2.director.ui_state.text == "Line 3"
    assert session2.is_current_beat_read() is False
    assert session2.pacer.skip_mode is False

    # 4. Now Line 3 has been recorded into seen_beats
    assert len(session2.persistent["seen_beats"]) == 3
    session2.advance()  # Finishes story and flushes persistent.save()

    # 5. Playthrough 3: with all lines now seen, skip mode should skip through to the end
    session3 = GameSession(script_file, save_dir=save_dir)
    session3.advance()
    session3.pacer.skip_mode = True
    session3.update(0.1)
    assert session3.is_finished is True


def test_session_voice_aware_auto_forward(tmp_path: Path) -> None:
    test_script = """
## Start --- start
Alice: Hello traveler!
Alice: Another day, another adventure.
"""
    graph = eager.script.parse_graph(test_script)
    session = GameSession(graph, save_dir=tmp_path)
    session.preferences.auto_forward_time = 0.5

    # 1. Start dialogue with typewriter reveal active
    session.preferences.text_speed = 10.0  # 10 chars/sec; ~1.5s for 15 chars
    session.advance()
    assert session.director.ui_state.text == "Hello traveler!"
    assert session.pacer.text_reveal is not None
    assert not session.pacer.text_reveal.is_complete

    # In auto_mode, while reveal is incomplete, auto_timer does not tick
    session.pacer.auto_mode = True
    session.update(0.5)
    assert not session.pacer.text_reveal.is_complete
    assert session.pacer.auto_timer == 0.0
    assert session.vm.beat_index == 1

    # 2. Complete reveal manually / naturally
    session.pacer.text_reveal.complete_immediately()
    assert session.pacer.text_reveal.is_complete

    # 3. Simulate voice clip playing
    class MockVoiceBackend:
        def __init__(self):
            self.voice_playing = True

        def is_playing(self, channel: str) -> bool:
            return self.voice_playing if channel == "voice" else False

        def play(self, *args, **kwargs):
            pass

        def stop(self, *args, **kwargs):
            pass

        def set_volume(self, *args, **kwargs):
            pass

        def pause(self, *args, **kwargs):
            pass

        def resume(self, *args, **kwargs):
            pass

        def update(self, *args, **kwargs):
            pass

        def shutdown(self):
            pass

    mock_backend = MockVoiceBackend()
    session.audio.backend = mock_backend
    session.audio.channels["voice"].is_playing = True

    # While voice clip is playing, auto_timer does NOT tick
    session.update(0.5)
    assert session.audio.is_playing("voice") is True
    assert session.pacer.auto_timer == 0.0
    assert session.vm.beat_index == 1

    # 4. Once voice clip finishes, auto_timer ticks and scales by character count
    mock_backend.voice_playing = False
    session.audio.channels["voice"].is_playing = False
    assert session.audio.is_playing("voice") is False

    # Threshold = 0.5 (base) + 15 * 0.02 = 0.8s
    session.update(0.5)
    assert session.pacer.auto_timer == 0.5
    assert session.vm.beat_index == 1

    # Now step past remaining threshold
    session.update(0.35)
    assert session.vm.beat_index == 2
    assert session.director.ui_state.text == "Another day, another adventure."


def test_session_disabled_choices_ignore_clicks_and_keyboard(tmp_path: Path) -> None:
    test_script = """
## Start --- start
Alice: Choose your path.
? Available Option (scene_a)
? Locked Option (scene_b) if has_key
? Another Valid Option (scene_c)

## Scene A --- scene_a
Alice: Path A taken.

## Scene B --- scene_b
Alice: Path B taken.

## Scene C --- scene_c
Alice: Path C taken.
"""
    graph = eager.script.parse_graph(test_script)
    session = GameSession(graph, save_dir=tmp_path)

    # Initially has_key is not set, so second option is disabled (enabled=False)
    ev = session.advance()
    assert ev is not None and ev.type == "dialogue"
    ev_choice = session.advance()
    assert isinstance(ev_choice, ChoicePromptEvent)
    assert len(ev_choice.options) == 3
    assert ev_choice.options[0].enabled is True
    assert ev_choice.options[1].enabled is False
    assert ev_choice.options[2].enabled is True

    # 1. Overlay choice menu hit test on disabled option returns None
    menu = session.overlay.choice_menu
    r1 = menu.layout()[1]
    # Click on disabled option via POINTER_CLICK is ignored (does not crash or select)
    assert (
        session.handle_input(InputAction.POINTER_CLICK, x=r1[0] + r1[2] / 2, y=r1[1] + r1[3] / 2)
        is None
    )
    assert session.active_choice_prompt is not None

    # 2. Calling session.choose on disabled option index returns None without raising StoryRuntimeError
    assert session.choose(1) is None
    assert session.active_choice_prompt is not None

    # 3. Keyboard navigation skips disabled option
    # First NAV_DOWN moves to first enabled option (index 0)
    session.handle_input(InputAction.NAV_DOWN)
    assert menu.selected_index == 0
    # Next NAV_DOWN skips index 1 and goes directly to index 2!
    session.handle_input(InputAction.NAV_DOWN)
    assert menu.selected_index == 2
    # NAV_UP goes back to index 0 (skipping 1)
    session.handle_input(InputAction.NAV_UP)
    assert menu.selected_index == 0

    # 4. Confirming enabled option branches properly
    res = session.handle_input(InputAction.CONFIRM)
    assert res is not None
    assert session.director.ui_state.text == "Path A taken."


def test_character_metadata_registration_and_speaker_styling(tmp_path: Path) -> None:
    script = """
@character alice "Alice" asset_prefix=alice_uniform color="#ff0000" default_expression=smile side_image="alice_side.png"
## Start --- start
alice: Hello there!
"""
    graph = eager.script.parse_graph(script)
    session = GameSession(graph, save_dir=tmp_path)

    # Check character was registered on stage_ctrl
    assert "alice" in session.stage_ctrl.characters
    cfg = session.stage_ctrl.characters["alice"]
    assert (
        cfg.get("asset_prefix") if isinstance(cfg, dict) else cfg.asset_prefix
    ) == "alice_uniform"
    assert (cfg.get("side_image") if isinstance(cfg, dict) else cfg.side_image) == "alice_side.png"

    # Advance dialogue
    ev = session.advance()
    assert ev is not None
    assert session.director.ui_state.speaker == "Alice"
    assert session.director.ui_state.side_image == "alice_side.png"
    assert session.director.ui_state.speaker_color == Color.from_hex("#ff0000")


def test_session_handle_input_delegates_to_ui_protocol_methods(tmp_path: Path) -> None:
    """Verify handle_input interacts with UI purely via public UI methods without widget reaching."""

    class PureProtocolUI:
        def __init__(self) -> None:
            self.error_overlay: str | None = None
            self.selected_choice: int | None = None
            self.input_text: str = ""
            self.revealed: bool = False
            self.input_updated_dt: float = 0.0

        def set_viewport(self, width: int, height: int) -> None:
            pass

        def draw(self, *args: Any, **kwargs: Any) -> None:
            pass

        def sync(self, *args: Any, **kwargs: Any) -> None:
            pass

        def hit_test_choice(self, x: float, y: float) -> int | None:
            return 1

        def hit_test_quick_action(self, x: float, y: float) -> str | None:
            return None

        def get_selected_choice(self) -> int | None:
            return self.selected_choice

        def set_selected_choice(self, index: int | None) -> None:
            self.selected_choice = index

        def set_choice_options(self, options: Any) -> None:
            pass

        def set_input_text(self, text: str) -> None:
            self.input_text = text

        def update_input(self, dt: float) -> None:
            self.input_updated_dt += dt

        def set_dialogue_visible_chars(
            self,
            visible_chars: int | None = None,
            *,
            show_arrow: bool = True,
        ) -> None:
            pass

        def complete_dialogue_reveal(self, *, show_arrow: bool = True) -> None:
            self.revealed = True

        def get_hovered_quick_action(self) -> str | None:
            return None

        def set_hovered_quick_action(self, action: str | None) -> None:
            pass

        def show_toast(self, message: str, duration: float = 2.0) -> None:
            pass

        def update_toast(self, dt: float) -> None:
            pass

    ui = PureProtocolUI()
    # Verify public UI methods work cleanly without widget reaching

    story = """
## Start --- start
? Opt 1 (opt1)
? Opt 2 (opt2)

## Opt 1 --- opt1
Alice: Chosen 1.

## Opt 2 --- opt2
Alice: Chosen 2.
"""
    graph = eager.script.parse_graph(story)
    session = GameSession(graph, ui=ui, save_dir=tmp_path)
    session.advance()

    # 1. Choice navigation delegates to get_selected_choice and set_selected_choice
    session.handle_input(InputAction.NAV_DOWN)
    assert ui.selected_choice == 0

    session.handle_input(InputAction.NAV_DOWN)
    assert ui.selected_choice == 1

    # Hover update
    session.handle_input(InputAction.POINTER_MOVE, x=10.0, y=10.0)
    assert ui.selected_choice == 1

    # Confirm choice
    session.handle_input(InputAction.CONFIRM)
    assert session.director.ui_state.text == "Chosen 2."


def test_default_expression_with_persistent(tmp_path: Path) -> None:
    script = """
@default bonus = persistent.starting_bonus or 42

## Start --- start
Narrator: Bonus is [bonus].
"""
    proj_dir = tmp_path / "game"
    proj_dir.mkdir()
    (proj_dir / "main.es").write_text(script, encoding="utf-8")

    # Persistent has starting_bonus = 100
    p_file = proj_dir / "persistent.json"
    p = PersistentData(p_file)
    p.starting_bonus = 100
    p.save()

    session = GameSession(proj_dir / "main.es", save_dir=proj_dir)
    ev = session.advance()
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "Bonus is 100."


def test_session_rollback_across_choice(tmp_path: Path) -> None:
    story = """
## Room --- room
You wake up in a quiet room.
Alice: Are you ready to choose?
? Go left (left_room)
? Go right (right_room)

## Left Room --- left_room
Narrator: The left room is filled with books.

## Right Room --- right_room
Narrator: The right room is empty.
"""
    graph = eager.script.parse_graph(story)
    session = GameSession(graph, headless=True, save_dir=tmp_path)

    # Advance through narration and dialogue to choice prompt
    session.advance()  # Narration
    session.advance()  # Dialogue
    e3 = session.advance()  # Choice prompt
    assert isinstance(e3, ChoicePromptEvent)

    # Choose left_room (advances onto narration in left_room)
    session.choose(0)
    assert session.vm.current_scene_id == "left_room"
    assert session.director.ui_state.text == "The left room is filled with books."

    # Rollback back to choice prompt
    assert session.rollback() is True
    assert session.active_choice_prompt is not None

    # Choose right_room instead
    session.choose(1)
    assert session.vm.current_scene_id == "right_room"
    assert session.director.ui_state.text == "The right room is empty."


def test_injected_stage_and_ui(tmp_path: Path) -> None:
    class CustomMockUIState:
        def __init__(self) -> None:
            self.speaker: str | None = None
            self.text: str = ""

        def clear_choices(self) -> None:
            pass

        def clear_dialogue(self) -> None:
            self.speaker = None
            self.text = ""

    class CustomMockStage:
        def __init__(self) -> None:
            self.ui_state = CustomMockUIState()
            self.stepped_dt: float = 0.0
            self.unlocks: Any = None
            self.video_cb: Any = None
            self.compositor: Any = None

        def bind(self, dispatcher: Any) -> None:
            dispatcher.on_event(DialogueEvent)(self._on_dialogue)

        def _on_dialogue(self, event: DialogueEvent) -> None:
            self.ui_state.speaker = event.speaker
            self.ui_state.text = event.text

        def step(self, dt: float) -> None:
            self.stepped_dt += dt

        def finish_animations(self) -> None:
            pass

        def clear_stage(self) -> None:
            pass

        def save_visual_state(self, *, include_ui: bool = True) -> dict[str, Any]:
            return {}

        def load_visual_state(self, state: dict[str, Any]) -> None:
            pass

        def save_ui_state(self) -> dict[str, Any]:
            return {}

        def restore_ui_state(self, state: dict[str, Any]) -> None:
            pass

    class CustomMockUI:
        def __init__(self) -> None:
            self.error_overlay: str | None = None

        def update_toast(self, dt: float) -> None:
            pass

    graph = eager.script.parse_graph("## Start --- start\nAlice: Hello from custom stage!\n")
    custom_stage = CustomMockStage()
    custom_ui = CustomMockUI()

    session = GameSession(graph, stage=custom_stage, ui=custom_ui, save_dir=tmp_path)
    assert session.director is custom_stage
    assert session.overlay is custom_ui

    ev = session.advance()
    assert isinstance(ev, DialogueEvent)
    assert custom_stage.ui_state.speaker == "Alice"
    assert custom_stage.ui_state.text == "Hello from custom stage!"

    session.update(0.1)
    assert custom_stage.stepped_dt == pytest.approx(0.1)


def test_session_restart_story_and_return_to_title(tmp_path: Path) -> None:
    """GameSession.restart_story must reset VM, stage, backlog, and checkpoints to the beginning."""
    script = """
## Start --- start
Alice: Hello from line 1.
Alice: Hello from line 2.
Alice: Hello from line 3.
"""
    script_file = tmp_path / "game.es"
    script_file.write_text(script, encoding="utf-8")
    session = GameSession(script_file, save_dir=tmp_path / "saves")

    session.advance()
    assert session.director.ui_state.text == "Hello from line 1."
    session.advance()
    assert session.director.ui_state.text == "Hello from line 2."
    assert len(session.backlog.entries) >= 2
    assert session.checkpoints.can_rollback

    # Return to title (clears any active screen history stack)
    session.screens.show("game_menu", session)
    assert session.return_to_title() is True
    assert session.mode == "title"
    assert session.screens.active_screen is not None
    assert session.screens.active_screen.name == "title"
    assert len(session.screens._history_stack) == 0

    # Restart story from title
    ev = session.restart_story()
    assert ev is not None
    assert session.mode == "game"
    assert not session.screens.is_active
    assert session.director.ui_state.text == "Hello from line 1."
    assert len(session.backlog.entries) == 1


def test_session_story_concluded_routes_to_title(tmp_path: Path) -> None:
    """When the story finishes, advancing or clicking must return to the Title screen."""
    script = """
## Start --- start
Alice: Final words.
"""
    script_file = tmp_path / "game.es"
    script_file.write_text(script, encoding="utf-8")
    session = GameSession(script_file, save_dir=tmp_path / "saves")

    session.advance()
    assert session.director.ui_state.text == "Final words."
    session.advance()
    assert session.is_finished is True
    assert session.mode == "ended"

    # Advance after conclusion routes to title screen
    res = session.handle_input(InputAction.ADVANCE)
    assert res is True
    assert session.mode == "title"
    assert session.screens.active_screen is not None
    assert session.screens.active_screen.name == "title"


def test_session_paced_skip_mode_timing(tmp_path: Path) -> None:
    """Paced skip mode must pace advancement according to skip_interval rather than running unbounded."""
    script = """
## Start --- start
Alice: Beat 1
Alice: Beat 2
Alice: Beat 3
Alice: Beat 4
"""
    script_file = tmp_path / "game.es"
    script_file.write_text(script, encoding="utf-8")
    session = GameSession(script_file, save_dir=tmp_path / "saves")
    session.preferences.skip_unseen = True
    session.advance()
    assert session.director.ui_state.text == "Beat 1"

    session.pacer.skip_mode = True
    session.pacer.skip_interval = 0.05  # 50ms per beat

    # Update with 0.02s: not enough time to advance a beat
    session.update(0.02)
    assert session.director.ui_state.text == "Beat 1"
    assert session.pacer.skip_mode is True

    # Update with additional 0.04s (total 0.06s >= 0.05s): advances exactly 1 beat!
    session.update(0.04)
    assert session.director.ui_state.text == "Beat 2"
    assert session.pacer.skip_mode is True


def test_session_save_preferences_and_fullscreen_toggle(tmp_path: Path) -> None:
    script_file = tmp_path / "game.es"
    script_file.write_text("## Start --- start\nNarrator: Hello.\n", encoding="utf-8")
    session = GameSession(script_file, save_dir=tmp_path / "saves")

    session.preferences.music_volume = 0.42
    session.save_preferences()

    prefs_file = tmp_path / "saves" / "preferences.json"
    assert prefs_file.exists()
    from eager.core.storage import Preferences

    loaded = Preferences.load(prefs_file)
    assert loaded.music_volume == pytest.approx(0.42)

    # Fullscreen toggle
    assert session.preferences.fullscreen is False
    session.request_fullscreen()
    assert session.preferences.fullscreen is True
    loaded_fs = Preferences.load(prefs_file)
    assert loaded_fs.fullscreen is True


def test_quit_action_works_on_active_screen_and_fullscreen_not_double_toggled(
    tmp_path: Path,
) -> None:
    from eager.core.events import InputAction

    script_file = tmp_path / "story.es"
    script_file.write_text("## Start --- start\nLine 1\n<<\n", encoding="utf-8")
    session = GameSession(script_file, save_dir=tmp_path / "saves")

    quit_calls = 0
    renderer_fs_calls = 0

    def _on_fs() -> None:
        session.preferences.fullscreen = not session.preferences.fullscreen

    def _on_quit() -> None:
        nonlocal quit_calls
        quit_calls += 1

    def fake_renderer_fs() -> None:
        nonlocal renderer_fs_calls
        renderer_fs_calls += 1

    session.renderer.toggle_fullscreen = fake_renderer_fs  # type: ignore[attr-defined]
    session.set_window_hooks(on_quit=_on_quit, on_fullscreen=_on_fs)

    # C3: renderer.toggle_fullscreen must not fire when a lifecycle listener handles it
    session.request_fullscreen()
    assert session.preferences.fullscreen is True
    assert renderer_fs_calls == 0

    # C2: InputAction.QUIT must work even when a modal screen is active
    session.screens.show("title", session)
    assert session.screens.is_active is True
    assert session.handle_input(InputAction.QUIT) is True
    assert quit_calls == 1


def test_session_save_dir_per_project_and_modal_pause_and_restart(
    tmp_path: Path, monkeypatch
) -> None:
    from types import SimpleNamespace

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg_data"))
    proj_a = tmp_path / "proj_a"
    proj_b = tmp_path / "proj_b"
    proj_a.mkdir()
    proj_b.mkdir()
    (proj_a / "main.es").write_text(
        "## Start --- start\nAlice: A1\nAlice: A2\n<<\n", encoding="utf-8"
    )
    (proj_b / "main.es").write_text("## Start --- start\nAlice: B1\n<<\n", encoding="utf-8")

    # H1: Projects with main.es must not share ~/.local/share/eager/main/
    sess_a = GameSession(
        proj_a, config=SimpleNamespace(title="Project Alpha", entry_script="main.es")
    )
    sess_b = GameSession(proj_b, config=SimpleNamespace(title="", entry_script="main.es"))
    assert sess_a.save_manager.save_dir != sess_b.save_manager.save_dir
    assert sess_a.save_manager.save_dir.name == "project_alpha"
    assert sess_b.save_manager.save_dir.name == "proj_b"

    # H2: Restoring checkpoint preserves user audio volume preferences
    sess_a.advance()
    sess_a.preferences.master_volume = 0.25
    sess_a.apply_preferences()
    sess_a.advance()
    assert sess_a.rollback() is True
    assert sess_a.audio.master_volume == pytest.approx(0.25)

    # H3: Modal screen or title mode pauses playtime and auto/skip progression
    sess_a.mode = "title"
    playtime_before = sess_a.playtime
    sess_a.update(1.5)
    assert sess_a.playtime == pytest.approx(playtime_before)

    sess_a.mode = "game"
    sess_a.screens.show("game_menu", sess_a)
    sess_a.pacer.auto_mode = True
    sess_a.update(5.0)
    assert sess_a.playtime == pytest.approx(playtime_before)
    assert sess_a.director.ui_state.text == "A1"
    sess_a.screens.hide(sess_a)

    # H11: restart_story resets ui_state.is_finished and _playtime
    sess_a.update(2.0)
    assert sess_a.playtime == pytest.approx(2.0)
    while not sess_a.is_finished:
        sess_a.advance()
    assert sess_a.director.ui_state.is_finished is True
    sess_a.restart_story()
    assert sess_a.director.ui_state.is_finished is False
    assert sess_a.playtime == pytest.approx(0.0)


def test_input_router_skip_hold_and_release(tmp_path: Path) -> None:
    graph = eager.script.parse_graph("## Start --- start\nNarrator: Line 1.\n")
    session = GameSession(graph, headless=True, save_dir=tmp_path)
    session.advance()

    assert session.pacer.skip_mode is False
    assert session.handle_input(InputAction.SKIP_HOLD) is True
    assert session.pacer.skip_mode is True
    assert session.handle_input(InputAction.SKIP_RELEASE) is True
    assert session.pacer.skip_mode is False


def test_skip_release_while_modal_screen_active_clears_skip_mode(tmp_path: Path) -> None:
    graph = eager.script.parse_graph("## Start --- start\nHi\n")
    session = GameSession(graph, save_dir=tmp_path)
    session.pacer.skip_mode = True
    session.screens.show("history", session)
    session.handle_input(InputAction.SKIP_RELEASE)
    assert session.pacer.skip_mode is False


def test_video_hook_pauses_and_resumes_only_music_and_ambient(tmp_path: Path) -> None:
    class VideoRenderer:
        def __init__(self) -> None:
            self.playing = False

        def play_video(self, asset_id: str, *, skippable: bool = True) -> bool:
            self.playing = True
            return True

        def is_video_playing(self) -> bool:
            return self.playing

    graph = eager.script.parse_graph("## Start --- start\n~ video intro.mp4\nNarrator: Line 1.\n")
    renderer = VideoRenderer()
    session = GameSession(graph, headless=True, renderer=renderer, save_dir=tmp_path)
    session.audio.play("music", "bgm.ogg")
    session.audio.play("ambient", "rain.ogg")
    session.audio.play("voice", "v.ogg")

    session.advance()
    assert session.audio.channels["music"].is_paused is True
    assert session.audio.channels["ambient"].is_paused is True
    assert session.audio.channels["voice"].is_paused is False

    renderer.playing = False
    session.update(0.016)
    assert session.audio.channels["music"].is_paused is False
    assert session.audio.channels["ambient"].is_paused is False


def test_game_session_playtime_and_screenshot(tmp_path: Path) -> None:
    script = """
## Start --- start
Alice: Welcome!
? Path A (path_a)

## Path A --- path_a
Alice: You took path A.
"""
    script_path = tmp_path / "game_story.es"
    script_path.write_text(script, encoding="utf-8")

    custom_dir = tmp_path / "playtime_test"
    custom_dir.mkdir(parents=True, exist_ok=True)
    session = GameSession(script_path, save_dir=custom_dir)

    # Playtime starts at 0.0
    assert session.playtime == 0.0

    # Update accumulates dt
    session.update(2.5)
    session.update(3.5)
    assert session.playtime == pytest.approx(6.0)

    # Save preserves playtime in metadata
    meta = session.save_game("play_slot")
    assert meta.playtime_seconds == pytest.approx(6.0)
    assert meta.playtime_formatted == "00:06"

    # Loading slot restores playtime
    session2 = GameSession(script_path, save_dir=custom_dir)
    assert session2.playtime == 0.0
    assert session2.load_game("play_slot") is True
    assert session2.playtime == pytest.approx(6.0)

    # Screenshot handling with renderer.save_frame()
    mock_renderer = MagicMock()
    session.renderer = mock_renderer
    shot_path = session.handle_input(InputAction.SCREENSHOT)
    assert mock_renderer.save_frame.called
    assert shot_path.parent == custom_dir / "screenshots"
    assert shot_path.name.endswith(".png")

    # Headless screenshot fallback without renderer creates real valid PNG
    session_headless = GameSession(script_path, save_dir=custom_dir, headless=True)
    shot_headless = session_headless.handle_input(InputAction.SCREENSHOT)
    assert shot_headless.is_file()
    assert shot_headless.stat().st_size > 0


def test_session_save_load_resilience_and_metadata(tmp_path: Path) -> None:
    graph = eager.script.parse_graph("## Intro Scene --- intro\nAlice: Hello!\n")
    session = GameSession(graph, save_dir=tmp_path)
    session.advance()
    session._playtime = 12.5
    meta = session.save_game("slot_1")
    assert meta.scene_name == "Intro Scene"

    # Quickload missing slot does not clobber _playtime
    session._playtime = 55.0
    assert session.quickload() is False
    assert session._playtime == 55.0

    # Corrupted save referencing deleted scene returns False instead of crashing
    bad_cp = Checkpoint(
        story={"current_scene": "nonexistent", "beat_index": 0},
        visual={},
        audio={},
        backlog_len=0,
        ui={},
    )
    session.save_manager.save_slot("bad_slot", bad_cp)
    assert session.load_game("bad_slot") is False


def test_complete_visual_novel_investigation_mystery(tmp_path: Path) -> None:
    """A complete multi-scene branching visual novel story:

    1. Setup investigator variable state in prologue
    2. Exploration of manor, gathering clues
    3. Saving checkpoint to named slot
    4. Branching routes: investigate library vs interrogate butler
    5. Climax scene with conditional ending
    6. Persistent ending unlock verification
    7. Reloading save slot and playing alternate branch for second ending
    """
    script = """
@character detective "Lead Detective" color="#4a90e2"
@character butler "Jeeves the Butler" color="#7b8a8b"
@default clues_found = 0

## Prologue --- prologue
The rain hammers against the stained glass windows of Blackwood Manor.
$ detective_name = "Sherlock"
detective: My name is [detective_name], private investigator.
detective: Lord Blackwood's signet ring is missing. Let us begin.
> crime_scene

## CrimeScene --- crime_scene
detective: Two places warrant immediate inspection.
? Search the library archives (library)
? Question the butler in the parlor (parlor)

## Library --- library
detective: Dusty volumes line the oak shelves.
$ clues_found += 1
? Examine the hidden safe behind the painting
    $ clues_found += 1
    detective: The safe was opened without forced entry!
? Inspect the muddy footprint by the window
    detective: A size 10 boot print.
> confrontation

## Parlor --- parlor
butler: Good evening, Detective [detective_name].
butler: I was polishing the silverware all evening.
? Press him about the scratches on his hands
    $ clues_found += 1
    butler (nervous): An unfortunate gardening mishap!
? Accept his alibi for now
    detective: Very well, Jeeves.
> confrontation

## Confrontation --- confrontation
detective: All evidence points to a conclusion.
@if clues_found >= 2
    detective: The evidence is indisputable. The culprit is unmasked!
    $ persistent.true_detective_ending = True
    Case closed - True Mastermind Exposed.
@else
    detective: We lack decisive proof. The trail goes cold.
    $ persistent.cold_case_ending = True
    Case unresolved - Cold Case.
@end
"""
    graph = eager.script.parse_graph(script)
    save_dir = tmp_path / "manor_saves"

    # --- Playthrough 1: Gather sufficient clues in Library -> True Ending ---
    session1 = GameSession(graph, headless=True, save_dir=save_dir)
    session1.advance()  # Prologue narration
    session1.advance()  # detective: My name is Sherlock...
    session1.advance()  # detective: Lord Blackwood's...
    session1.advance()  # CrimeScene dialogue

    # Choose Library
    choice_ev = session1.advance()
    assert isinstance(choice_ev, ChoicePromptEvent)

    # Save game at the branching crossroads
    save_meta = session1.save_game("branch_point")
    assert save_meta.scene_id == "crime_scene"

    session1.choose(0)  # library

    session1.advance()  # Library narration/dialogue
    sub_choice = session1.advance()  # Examine safe
    assert isinstance(sub_choice, ChoicePromptEvent)
    session1.choose(0)  # safe -> clues_found becomes 2!

    session1.advance()  # safe dialogue
    session1.advance()  # Confrontation dialogue
    end_narration = session1.advance()  # Case Closed
    assert isinstance(end_narration, NarrationEvent)
    assert "True Mastermind Exposed" in end_narration.text
    assert session1.persistent.get("true_detective_ending") is True
    assert session1.persistent.get("cold_case_ending") is None

    # --- Playthrough 2: Reload branch_point, choose Parlor without pressing -> Cold Case ---
    session2 = GameSession(graph, headless=True, save_dir=save_dir)
    load_ok = session2.load_game("branch_point")
    assert load_ok is True
    assert session2.vm.current_scene_id == "crime_scene"
    assert session2.vm.get_variable("detective_name") == "Sherlock"

    # Choose Parlor
    session2.choose(1)  # parlor
    session2.advance()  # butler: Good evening...
    session2.advance()  # butler: I was polishing...
    parlor_choice = session2.advance()
    assert isinstance(parlor_choice, ChoicePromptEvent)
    session2.choose(1)  # Accept alibi -> clues_found remains 0

    session2.advance()  # detective: Very well
    session2.advance()  # detective: All evidence
    cold_narration = session2.advance()
    assert isinstance(cold_narration, NarrationEvent)
    assert "Cold Case" in cold_narration.text

    # Verify persistent store now contains BOTH unlocked endings!
    assert session2.persistent.get("true_detective_ending") is True
    assert session2.persistent.get("cold_case_ending") is True


def test_session_exposes_controllers_and_delegates_dialogue_state(tmp_path: Path) -> None:
    from eager.stage.controllers import AudioController, DialogueController, StageController

    story = """
## Start --- start
Alice: First line.
- Second part.
? Opt (end)

## End --- end
Narrator: Done.
"""
    session = GameSession(eager.script.parse_graph(story), save_dir=tmp_path)
    assert isinstance(session.stage_ctrl, StageController)
    assert isinstance(session.audio_ctrl, AudioController)
    assert isinstance(session.dialogue, DialogueController)
    assert session.stage_ctrl is session.director.stage_ctrl
    assert session.audio_ctrl is session.director.audio_ctrl
    assert session.dialogue is session.director.dialogue_ctrl

    session.preferences.text_speed = 10.0
    session.advance()
    assert session.ui_state is session.dialogue.ui_state
    assert session.backlog is session.dialogue.backlog
    assert session.pacer.text_reveal is session.dialogue.text_reveal
    assert session.ui_state.text == "First line."
    assert session.ui_state.visible_chars == 0

    session.advance()
    assert session.ui_state.text == "First line. Second part."
    assert session.ui_state.visible_chars == len("First line.")
    assert session.pacer.text_reveal is session.dialogue.text_reveal

    session.advance()
    assert session.active_choice_prompt is session.dialogue.active_choice_prompt
    assert session.active_choice_prompt is not None


def test_game_session_path_loads_game_toml(tmp_path: Path) -> None:
    # I21: GameSession(path) must honour sibling game.toml, not discard it.
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "game.toml").write_text(
        '[game]\ntitle = "Toml Title"\nentry_script = "main.es"\n\n'
        "[window]\nwidth = 800\nheight = 600\n",
        encoding="utf-8",
    )
    (proj / "main.es").write_text("## Start --- start\nNarrator: Hi.\n", encoding="utf-8")
    session = GameSession(proj, save_dir=tmp_path / "saves")
    assert session.config is not None
    assert session.config.title == "Toml Title"
    assert session.virtual_width == 800
    assert session.virtual_height == 600


def test_replay_scene_unknown_id_preserves_state(tmp_path: Path) -> None:
    # I12: a failed replay must not clear dialogue/stage first.
    graph = eager.script.parse_graph(SAMPLE_STORY)
    session = GameSession(graph, save_dir=tmp_path)
    session.advance()
    assert session.director.ui_state.text == "Hello traveler!"
    with pytest.raises(StoryRuntimeError):
        session.replay_scene("nope")
    assert session.director.ui_state.text == "Hello traveler!"


def test_reload_script_clamps_to_instructions(tmp_path: Path) -> None:
    # I13: an @if scene compiles 1 body item to several IR instructions;
    # beat_index must clamp to len(instructions), not len(body).
    script = tmp_path / "story.es"
    script.write_text(
        "## Start --- start\n@if true\nNarrator: A.\n@else\nNarrator: B.\n@end\nNarrator: C.\n",
        encoding="utf-8",
    )
    session = GameSession(script, save_dir=tmp_path / "saves")
    node = session.graph.nodes["start"]
    assert len(node.instructions) > len(node.body)
    session.advance()
    session.advance()
    assert session.reload_script() is True
    # Still on a valid beat inside the same scene (no rewind to beat 0/1).
    assert session.vm.current_scene_id == "start"


def test_suspended_session_refuses_save_and_choose(tmp_path: Path) -> None:
    # I6 (interim guard): suspend state is not in the checkpoint schema, so
    # save/choose must be refused while suspended rather than losing state.
    graph = eager.script.parse_graph(SAMPLE_STORY)
    session = GameSession(graph, save_dir=tmp_path)
    session.advance()
    session.suspend("test")
    try:
        assert session.save_game("slot1") is None
        assert session.load_game("slot1") is False
        assert session.choose(0) is None
        assert session.rollback() is False
    finally:
        session.resume()
    assert session.save_game("slot1") is not None


def test_game_session_pyglet_backend_selects_pyglet_audio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # C4: backend="pyglet" must not silently use NullAudioBackend.
    pytest.importorskip("pyglet")
    import eager.backends.audio.pyglet as pyglet_audio

    created: list[str] = []

    class _FakePygletAudio(NullAudioBackend):
        def __init__(self) -> None:
            super().__init__()
            created.append("fake")

    monkeypatch.setattr(pyglet_audio, "PygletAudioBackend", _FakePygletAudio)
    graph = eager.script.parse_graph(SAMPLE_STORY)
    session = GameSession(graph, backend="pyglet", save_dir=tmp_path)
    assert created == ["fake"]
    assert isinstance(session.audio.backend, _FakePygletAudio)


def test_load_slot_into_fresh_session_marks_started_and_quit_autosaves(
    tmp_path: Path,
) -> None:
    """U10/C10: restoring a slot into a fresh session must restore ``_last_event``.

    Regression: ``SaveController.restore_checkpoint`` left ``_last_event``
    as ``None``, so ``has_started`` was False after a load and quitting
    immediately skipped the quit autosave.
    """
    graph = eager.script.parse_graph("## Intro --- intro\nAlice: Hello!\nAlice: Second line.\n")
    session1 = GameSession(graph, save_dir=tmp_path, headless=True)
    session1.advance()  # "Hello!"
    assert session1.save_game("greeting") is not None

    session2 = GameSession(graph, save_dir=tmp_path, headless=True)
    assert session2.has_started is False
    assert session2.load_game("greeting") is True
    assert session2.has_started is True
    assert isinstance(session2._last_event, DialogueEvent)
    assert session2._last_event.text == "Hello!"
    assert session2.ui_state.text == "Hello!"

    session2.save_manager.autosave = MagicMock()
    quit_calls: list[bool] = []
    session2.set_window_hooks(on_quit=lambda: quit_calls.append(True))
    session2.preferences.autosave_enabled = True
    assert session2.request_quit() is True
    session2.save_manager.autosave.assert_called_once()
    assert quit_calls == [True]


def test_load_slot_at_choice_prompt_into_fresh_session_restores_prompt_event(
    tmp_path: Path,
) -> None:
    """U10/C10: a slot saved at a choice prompt restores that prompt as last event."""
    graph = eager.script.parse_graph(SAMPLE_STORY)
    session1 = GameSession(graph, save_dir=tmp_path, headless=True)
    session1.advance()  # Alice
    session1.advance()  # Bob
    prompt = session1.advance()
    assert isinstance(prompt, ChoicePromptEvent)
    assert session1.save_game("at_choice") is not None

    session2 = GameSession(graph, save_dir=tmp_path, headless=True)
    assert session2.has_started is False
    assert session2.load_game("at_choice") is True
    assert session2.has_started is True
    assert isinstance(session2._last_event, ChoicePromptEvent)
    assert session2._last_event is session2.active_choice_prompt
    assert [opt.text for opt in session2._last_event.options] == [
        "Ask about castle",
        "Ask about forest",
    ]


def test_session_rng_seed_is_deterministic_across_runs_and_restart(tmp_path: Path) -> None:
    story = """
## Start --- start
$ r1 = random()
$ r2 = random()
Narrator: Rolled [r1] and [r2].
"""
    graph = eager.script.parse_graph(story)
    s1 = GameSession(graph, save_dir=tmp_path / "s1", headless=True, rng_seed=12345)
    s2 = GameSession(graph, save_dir=tmp_path / "s2", headless=True, rng_seed=12345)

    ev1 = s1.advance()
    ev2 = s2.advance()
    assert isinstance(ev1, DialogueEvent) and isinstance(ev2, DialogueEvent)
    assert ev1.text == ev2.text
    first_pair = (s1.vm.get_variable("r1"), s1.vm.get_variable("r2"))
    assert first_pair == (s2.vm.get_variable("r1"), s2.vm.get_variable("r2"))

    s1.restart_story()
    assert (s1.vm.get_variable("r1"), s1.vm.get_variable("r2")) == first_pair


def test_session_suspend_allow_save_opt_in(tmp_path: Path) -> None:
    graph = eager.script.parse_graph("## Start --- start\nNarrator: Hello.\n")
    session = GameSession(graph, save_dir=tmp_path, headless=True)
    session.advance()
    assert session.can_save is True

    session.suspend("modal")
    assert session.can_save is False
    assert session.save_game("blocked") is None
    assert session.quicksave() is None

    session.suspend("modal", allow_save=True)
    assert session.can_save is True
    assert session.save_game("allowed") is not None
    assert session.quicksave() is not None

    session.resume(advance=False)
    assert session.can_save is True


def test_session_tts_callback_and_locales_fallback(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    locales_dir = tmp_path / "locales"
    locales_dir.mkdir()
    (locales_dir / "ja.json").write_text('{"Hello.": "こんにちは。"}', encoding="utf-8")
    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nAlice: Hello.\n", encoding="utf-8")

    session = GameSession(script, asset_dir=assets_dir, save_dir=tmp_path / "saves", headless=True)
    assert session.locales_dir == locales_dir

    spoken: list[str] = []
    session.set_tts_callback(spoken.append)
    session.advance()
    assert spoken == ["Alice: Hello."]

    # QuickMenu "menu" action opens game_menu
    assert session.input_router._handle_quick_action("menu") is True
    assert session.screens.active_screen is not None
    assert session.screens.active_screen.name == "game_menu"
