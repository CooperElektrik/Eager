# pyright: reportImportCycles=false
"""Semantic InputAction routing and quick-menu dispatch for GameSession."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from eager.core.input import InputAction

if TYPE_CHECKING:
    from eager.session.session import GameSession

_SCREEN_NAV_KEYS = {
    InputAction.NAV_LEFT: "left",
    InputAction.NAV_RIGHT: "right",
    InputAction.CONFIRM: "confirm",
}


def handle_quick_action(session: GameSession, action_name: str) -> Any:
    """Handle clicks on the in-game quick menu buttons."""
    if action_name == "log":
        return session.screens.show("history", session)
    if action_name == "skip":
        session.skip_mode = not session.skip_mode
        return session.skip_mode
    if action_name == "auto":
        session.auto_mode = not session.auto_mode
        return session.auto_mode
    if action_name == "save":
        return session.screens.show("save", session)
    if action_name == "load":
        return session.screens.show("load", session)
    if action_name == "quicksave":
        return session.quicksave()
    if action_name == "quickload":
        return session.quickload()
    if action_name == "prefs":
        return session.screens.show("preferences", session)
    return None


def _complete_text_reveal(session: GameSession) -> bool:
    """Finish an active typewriter reveal immediately if still in progress."""
    if session.text_reveal is None or session.text_reveal.is_complete:
        return False
    session.text_reveal.complete_immediately()
    session.director.ui_state.visible_chars = None
    if hasattr(session.overlay, "complete_dialogue_reveal"):
        session.overlay.complete_dialogue_reveal(show_arrow=(session.active_choice_prompt is None))
    return True


def _handle_screen_input(session: GameSession, action: InputAction, payload: dict[str, Any]) -> Any:
    """Route input while a modal screen (title, save, load, history, prefs) is active."""
    if action == InputAction.QUIT:
        return session.request_quit()
    if action == InputAction.SKIP_RELEASE:
        session.skip_mode = False
        return True
    if action in (InputAction.GAME_MENU, InputAction.CANCEL):
        active = session.screens.active_screen
        on_cancel = getattr(active, "on_cancel", None)
        if callable(on_cancel) and on_cancel(session):
            return True
        if not getattr(active, "dismissible", True):
            return True
        session.screens.hide(session)
        return True
    if action == InputAction.SCROLL:
        dy = float(payload.get("dy", 0.0))
        active = session.screens.active_screen
        scroll_up = getattr(active, "scroll_up", None)
        scroll_down = getattr(active, "scroll_down", None)
        if dy > 0 and callable(scroll_up):
            scroll_up()
            return True
        if dy < 0 and callable(scroll_down):
            scroll_down()
            return True
    if action in (InputAction.ROLLBACK, InputAction.NAV_UP):
        active = session.screens.active_screen
        scroll_up = getattr(active, "scroll_up", None)
        if callable(scroll_up):
            scroll_up()
            return True
        if hasattr(session.screens, "handle_key"):
            return session.screens.handle_key("nav_up", session)
    if action == InputAction.NAV_DOWN:
        active = session.screens.active_screen
        scroll_down = getattr(active, "scroll_down", None)
        if callable(scroll_down):
            scroll_down()
            return True
        if hasattr(session.screens, "handle_key"):
            return session.screens.handle_key("nav_down", session)
    if action in _SCREEN_NAV_KEYS and hasattr(session.screens, "handle_key"):
        return session.screens.handle_key(_SCREEN_NAV_KEYS[action], session)
    if action == InputAction.POINTER_CLICK:
        return session.screens.handle_mouse_click(payload.get("x", 0.0), payload.get("y", 0.0))
    if action == InputAction.POINTER_MOVE:
        return bool(session.screens.handle_mouse_move(payload.get("x", 0.0), payload.get("y", 0.0)))
    if action == InputAction.SCREENSHOT:
        return session.take_screenshot(**payload)
    if hasattr(session.screens, "handle_key"):
        raw_key = payload.get("key") or str(action.value)
        return session.screens.handle_key(raw_key, session)
    return None


def _handle_choice_nav_input(session: GameSession, action: InputAction) -> tuple[bool, Any]:
    """Handle keyboard navigation for an active choice prompt.

    Returns (handled, result).
    """
    if session.active_choice_prompt is None:
        return False, None
    opts = session.active_choice_prompt.options
    enabled_indices = [i for i, opt in enumerate(opts) if opt.enabled]
    cur_choice = (
        session.overlay.get_selected_choice()
        if hasattr(session.overlay, "get_selected_choice")
        else None
    )
    if action == InputAction.NAV_UP and enabled_indices:
        if cur_choice in enabled_indices:
            new_idx = enabled_indices[(enabled_indices.index(cur_choice) - 1) % len(enabled_indices)]
        else:
            new_idx = enabled_indices[-1]
        if hasattr(session.overlay, "set_selected_choice"):
            session.overlay.set_selected_choice(new_idx)
        return True, True
    if action == InputAction.NAV_DOWN and enabled_indices:
        if cur_choice in enabled_indices:
            new_idx = enabled_indices[(enabled_indices.index(cur_choice) + 1) % len(enabled_indices)]
        else:
            new_idx = enabled_indices[0]
        if hasattr(session.overlay, "set_selected_choice"):
            session.overlay.set_selected_choice(new_idx)
        return True, True
    if action in (InputAction.ADVANCE, InputAction.CONFIRM) and cur_choice is not None:
        if hasattr(session.overlay, "set_selected_choice"):
            session.overlay.set_selected_choice(None)
        if 0 <= cur_choice < len(opts) and opts[cur_choice].enabled:
            return True, session.choose(cur_choice)
        return True, False
    return False, None


def _handle_pointer_click(session: GameSession, x: float, y: float) -> Any:
    """Handle in-game pointer click (unhide UI, quick actions, choices, reveal, advance)."""
    if session.ui_hidden:
        session.ui_hidden = False
        return True
    qa = session.overlay.hit_test_quick_action(x, y)
    if qa:
        return handle_quick_action(session, qa)
    if session.active_choice_prompt is not None:
        idx = session.overlay.hit_test_choice(x, y)
        if idx is not None:
            return session.choose(idx)
        return None
    if _complete_text_reveal(session):
        return True
    if session.is_finished:
        return session.return_to_title()
    if getattr(session, "is_suspended", False):
        return None
    if session.active_choice_prompt is None:
        return session.advance()
    return None


def _handle_pointer_move(session: GameSession, x: float, y: float) -> bool:
    """Update hover highlights for choices and quick-menu buttons."""
    if session.ui_hidden:
        return False
    hover_changed = False
    if session.active_choice_prompt is not None:
        idx = session.overlay.hit_test_choice(x, y)
        cur_idx = session.overlay.get_selected_choice() if hasattr(session.overlay, "get_selected_choice") else None
        if cur_idx != idx:
            if hasattr(session.overlay, "set_selected_choice"):
                session.overlay.set_selected_choice(idx)
            hover_changed = True
    qa = session.overlay.hit_test_quick_action(x, y)
    cur_qa = (
        session.overlay.get_hovered_quick_action()
        if hasattr(session.overlay, "get_hovered_quick_action")
        else None
    )
    if cur_qa != qa:
        if hasattr(session.overlay, "set_hovered_quick_action"):
            session.overlay.set_hovered_quick_action(qa)
        hover_changed = True
    return hover_changed


def handle_input(session: GameSession, action: InputAction, **payload: Any) -> Any:
    """Process semantic InputAction events."""
    if session.screens.is_active:
        return _handle_screen_input(session, action, payload)

    renderer = session.renderer or getattr(session, "_last_renderer", None)
    if renderer is not None and hasattr(renderer, "is_video_playing") and renderer.is_video_playing() is True:
        if action in (InputAction.ADVANCE, InputAction.CONFIRM, InputAction.POINTER_CLICK, InputAction.CANCEL) and getattr(
            renderer, "is_video_skippable", True
        ):
            renderer.stop_video()
        return True

    if getattr(session, "active_text_input", None) is not None:
        if action == InputAction.CONFIRM:
            return session.submit_text_input()
        raw_key = str(payload.get("key", ""))
        if raw_key == "backspace":
            session.text_input_buffer = session.text_input_buffer[:-1]
            return True
        text_char = payload.get("text")
        if isinstance(text_char, str) and text_char and text_char.isprintable():
            max_len = session.active_text_input.max_length if session.active_text_input else 32
            if len(session.text_input_buffer) < max_len:
                session.text_input_buffer += text_char
            return True
        if action not in (InputAction.QUIT, InputAction.GAME_MENU):
            return True

    if action == InputAction.SCROLL:
        dy = float(payload.get("dy", 0.0))
        if dy > 0:
            return session.rollback()
        return None

    if session.active_choice_prompt is not None and session.active_choice_prompt.options:
        handled, result = _handle_choice_nav_input(session, action)
        if handled:
            return result

    if action in (InputAction.ADVANCE, InputAction.CONFIRM):
        if _complete_text_reveal(session):
            return True
        if session.is_finished:
            return session.return_to_title()
        if getattr(session, "is_suspended", False):
            return None
        if session.active_choice_prompt is None:
            return session.advance()
        return None

    if action in (InputAction.ROLLBACK, InputAction.NAV_LEFT):
        return session.rollback()
    if action == InputAction.CHOOSE:
        idx = payload.get("index")
        return session.choose(idx) if idx is not None else None
    if action == InputAction.HIDE_UI:
        session.ui_hidden = not session.ui_hidden
        return session.ui_hidden
    if action == InputAction.SKIP_TOGGLE:
        session.skip_mode = not session.skip_mode
        return session.skip_mode
    if action == InputAction.SKIP_HOLD:
        session.skip_mode = True
        return True
    if action == InputAction.SKIP_RELEASE:
        session.skip_mode = False
        return True
    if action == InputAction.AUTO_TOGGLE:
        session.auto_mode = not session.auto_mode
        return session.auto_mode
    if action == InputAction.QUICK_SAVE:
        return session.quicksave()
    if action == InputAction.QUICK_LOAD:
        return session.quickload()
    if action == InputAction.GAME_MENU:
        if hasattr(session.screens, "is_active") and session.screens.is_active:
            session.screens.hide(session)
            return True
        if hasattr(session.screens, "screens") and "game_menu" in session.screens.screens:
            return session.screens.show("game_menu", session)
        return session.screens.show("save", session)
    if action == InputAction.HISTORY:
        return session.screens.show("history", session)
    if action == InputAction.FULLSCREEN:
        session.request_fullscreen()
        return True
    if action == InputAction.QUIT:
        return session.request_quit()
    if action == InputAction.SKIP_RELEASE:
        session.skip_mode = False
        return True
    if action == InputAction.SCREENSHOT:
        return session.take_screenshot(**payload)
    if action == InputAction.POINTER_CLICK:
        return _handle_pointer_click(session, payload.get("x", 0.0), payload.get("y", 0.0))
    if action == InputAction.POINTER_MOVE:
        return _handle_pointer_move(session, payload.get("x", 0.0), payload.get("y", 0.0))
    return None
