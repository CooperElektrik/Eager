"""Unit tests for PygletPlayer and unified GameSession key/input routing."""

from __future__ import annotations

from unittest.mock import MagicMock

from eager.core.events import ChoiceOption, ChoicePromptEvent, InputAction, Keymap, normalize_keysym
from eager.script import parse_graph
from eager.session import GameSession


def test_keysym_normalization() -> None:
    assert normalize_keysym("_1") == "1"
    assert normalize_keysym("_9") == "9"
    assert normalize_keysym("num_1") == "1"
    assert normalize_keysym("num_7") == "7"
    assert normalize_keysym("return") == "enter"
    assert normalize_keysym("num_enter") == "enter"
    assert normalize_keysym("enter") == "enter"
    assert normalize_keysym("prior") == "pageup"
    assert normalize_keysym("next") == "pagedown"
    assert normalize_keysym("control_l") == "ctrl"
    assert normalize_keysym("control_r") == "ctrl"
    assert normalize_keysym("lctrl") == "ctrl"
    assert normalize_keysym("rctrl") == "ctrl"
    assert normalize_keysym("ctrl") == "ctrl"
    assert normalize_keysym("SPACE") == "space"
    assert normalize_keysym("Escape") == "escape"


def test_session_handle_key_press_choices_and_screens() -> None:
    from eager.session import GameSession
    from eager.ui.screens import ScreenManager, TitleScreen

    handle_key_press = GameSession.handle_key_press

    session = MagicMock()
    session.keymap = Keymap()
    session.screens = None
    choice_event = ChoicePromptEvent(
        options=(
            ChoiceOption(index=0, text="Option 1", target="opt1"),
            ChoiceOption(index=1, text="Option 2", target="opt2"),
        ),
        line_number=1,
    )
    session.active_choice_prompt = choice_event
    assert handle_key_press(session, "num_1") is True
    session.handle_input.assert_called_with(InputAction.CHOOSE, index=0)

    mgr = ScreenManager()
    title = TitleScreen()
    mgr.register(title)
    session.screens = mgr
    session.active_choice_prompt = None
    mgr.show("title", session)
    title.handle_key("down")
    title.handle_key("down")
    assert title._focused_button_index == 1
    assert handle_key_press(session, "tab", is_shift=True) is True
    assert title._focused_button_index == 0

    assert handle_key_press(session, "q") is True
    session.handle_input.assert_called_with(InputAction.QUIT)


def test_pyglet_player_resize_and_lifecycle() -> None:
    from eager.ui.pyglet_player import PygletPlayer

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
