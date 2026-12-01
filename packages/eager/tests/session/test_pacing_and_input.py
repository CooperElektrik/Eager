"""Unit tests for PlaybackPacer and InputRouter extracted from GameSession."""

from __future__ import annotations

from eager.core.events import InputAction
from eager.script import parse_graph
from eager.session import GameSession


def test_playback_pacer_seen_beats_and_text_reveal() -> None:
    graph = parse_graph("## Start | start\nNarrator: Hello world!\n")
    session = GameSession(graph, headless=True)
    session.preferences.text_speed = 10.0
    session.advance()

    assert session.pacer.mark_beat_seen("start:0") is False
    assert session.is_current_beat_read() is True
    assert session.pacer.text_reveal is not None
    assert session.pacer.complete_text_reveal(session.director) is True
    assert session.director.ui_state.visible_chars is None


def test_input_router_advances_and_toggles_ui() -> None:
    graph = parse_graph("## Start | start\nNarrator: Line 1.\nNarrator: Line 2.\n")
    session = GameSession(graph, headless=True)
    session.advance()

    assert session.input_router.handle_input(InputAction.HIDE_UI) is True
    assert session.ui_hidden is True
    assert session.input_router.handle_input(InputAction.HIDE_UI) is False
    session.input_router.handle_input(InputAction.ADVANCE)
    ev = session.input_router.handle_input(InputAction.ADVANCE)
    assert ev is not None
    assert "Line 2" in session.director.ui_state.text
