"""Unit tests for PygletPlayer lifecycle, input handling, and story progression."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("pyglet")
pytestmark = pytest.mark.gl

import pyglet
from pyglet.window import mouse

from eager.core.events import InputAction
from eager.script import parse_graph
from eager.session import GameSession
from eager.ui.pyglet_player import PygletPlayer


def test_pyglet_player_resize_and_lifecycle() -> None:
    screenplay = """
    ## Start --- start
    Alice: Hello!
    """
    graph = parse_graph(screenplay)
    session = GameSession(graph)
    player = PygletPlayer(session=session, visible=False)
    try:
        player.on_resize(1600, 900)
        assert session.overlay.choice_menu.viewport_width == 1600
        assert player.renderer.width == 1600
        assert player.renderer.height == 900
    finally:
        player.close()


def test_pyglet_player_story_progression() -> None:
    screenplay = """
    ## Start --- start
    ~ bg tavern with cut
    ~ show alice smiling at left with cut
    Alice: Welcome!
    ? Option 1 (opt1)
    ? Option 2 (opt2)

    ## Option 1 --- opt1
    Alice: You picked option 1.

    ## Option 2 --- opt2
    Alice: You picked option 2.
    """
    graph = parse_graph(screenplay)
    session = GameSession(graph)

    player = PygletPlayer(
        session=session,
        width=800,
        height=450,
        visible=False,
    )

    try:
        # Upon init, advance_story stepped to the first dialogue: Alice: Welcome!
        assert player.current_speaker == "Alice"
        assert player.current_text == "Welcome!"
        assert player.active_choice_prompt is None

        # Next advance reaches the choice prompt
        player.advance_story()
        assert player.active_choice_prompt is not None
        assert len(player.active_choice_prompt.options) == 2

        # Selecting Option 1 (index 0) branches to opt1
        player.make_choice(0)
        assert player.active_choice_prompt is None
        assert player.current_text == "You picked option 1."

        # Advance to story end
        player.advance_story()
        assert player.is_finished

        # Test on_draw passes without error
        player.on_draw()
    finally:
        player.close()


def test_pyglet_player_choice_mouse_click() -> None:
    """Verify that clicking vertically centered choice buttons selects the proper option."""
    screenplay = """
    ## Start --- start
    Alice: Choose!
    ? Option A (opt_a)
    ? Option B (opt_b)

    ## Option A --- opt_a
    Alice: A selected.

    ## Option B --- opt_b
    Alice: B selected.
    """
    graph = parse_graph(screenplay)
    session = GameSession(graph)

    player = PygletPlayer(
        session=session,
        width=800,
        height=600,
        visible=False,
    )

    try:
        player.advance_story()
        assert player.active_choice_prompt is not None

        # Opt 0 (A): by in [306, 348], Opt 1 (B): by in [252, 294], center x = 400
        player.on_mouse_press(400, 270, mouse.LEFT, 0)
        assert player.active_choice_prompt is None
        assert player.current_text == "B selected."
    finally:
        player.close()


def test_pyglet_player_run_and_input_handling(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify player.run, right-click, mouse drag, and numpad keyboard handling."""
    screenplay = """
    ## Start --- start
    Alice: Welcome!
    ? Choice 1 (c1)
    ? Choice 2 (c2)

    ## Choice 1 --- c1
    Alice: One.

    ## Choice 2 --- c2
    Alice: Two.
    """
    graph = parse_graph(screenplay)
    session = GameSession(graph)

    player = PygletPlayer(
        session=session,
        width=1280,
        height=720,
        visible=False,
        uncapped=True,
    )
    assert not player.vsync

    run_called: list[object] = []
    monkeypatch.setattr(
        pyglet.app, "run", lambda *a, **kw: run_called.append(kw.get("interval", None))
    )
    player.run()
    assert run_called == [0.0]

    try:
        player.on_draw()

        # Advance to choice prompt
        player.advance_story()
        assert player.active_choice_prompt is not None

        # Test numpad key press (NUM_1 selects choice 0)
        player.on_key_press(pyglet.window.key.NUM_1, 0)
        assert player.active_choice_prompt is None
        assert player.current_text == "One."

        # Right-click dispatches GAME_MENU
        game_menu_dispatched: list[bool] = []
        orig_handle_input = session.handle_input

        def spy_handle_input(action: InputAction, **kw: object) -> object:
            if action == InputAction.GAME_MENU:
                game_menu_dispatched.append(True)
            return orig_handle_input(action, **kw)

        monkeypatch.setattr(session, "handle_input", spy_handle_input)
        player.on_mouse_press(100, 100, mouse.RIGHT, 0)
        assert game_menu_dispatched == [True]

        # Mouse drag forwards pointer move and does NOT spam synthetic click events
        drag_moves: list[dict[str, object]] = []
        drag_clicks: list[dict[str, object]] = []

        def spy_drag_events(action: InputAction, **kw: object) -> object:
            if action == InputAction.POINTER_MOVE:
                drag_moves.append(kw)
            elif action == InputAction.POINTER_CLICK:
                drag_clicks.append(kw)
            return orig_handle_input(action, **kw)

        monkeypatch.setattr(session, "handle_input", spy_drag_events)
        player.on_mouse_drag(150, 200, 5, 5, mouse.LEFT, 0)
        assert len(drag_moves) == 1
        assert drag_moves[0]["x"] == 150
        assert drag_moves[0]["y"] == 720 - 200
        assert len(drag_clicks) == 0

        # Click press dispatches click
        player.on_mouse_press(150, 200, mouse.LEFT, 0)
        assert len(drag_clicks) == 1
        assert drag_clicks[0]["x"] == 150
        assert drag_clicks[0]["y"] == 720 - 200
    finally:
        player.close()


def test_pyglet_player_inherits_session_asset_dir(tmp_path: Path) -> None:
    """PygletPlayer should fall back to session.asset_dir when asset_dir is omitted."""
    asset_dir = tmp_path / "assets"
    (asset_dir / "bg").mkdir(parents=True)
    (asset_dir / "bg" / "train_day.png").write_bytes(b"png")

    graph = parse_graph("## Start --- start\n~ bg train_day\nNarrator: Hello.\n")
    session = GameSession(graph, save_dir=tmp_path, asset_dir=asset_dir)
    player = PygletPlayer(session=session, width=320, height=180, visible=False)
    try:
        assert player.renderer.asset_resolver.asset_dir == asset_dir
        assert (
            player.renderer.asset_resolver._find_asset_file("bg/train_day")
            == (asset_dir / "bg" / "train_day.png").resolve()
        )
    finally:
        player.close()


def test_pyglet_player_tick_clamps_dt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """PygletPlayer.tick should clamp large dt values so frame stalls do not skip transitions."""
    graph = parse_graph("## Start --- start\nNarrator: Hello.\n")
    session = GameSession(graph, save_dir=tmp_path)
    recorded_dts: list[float] = []
    monkeypatch.setattr(session, "update", lambda dt: recorded_dts.append(dt))
    player = PygletPlayer(session=session, width=320, height=180, visible=False)
    try:
        player.tick(2.5)
        assert recorded_dts == [0.1]
    finally:
        player.close()
