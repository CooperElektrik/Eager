"""Input routing for GameSession: translates InputActions and pointer events."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from eager.core.events import InputAction, normalize_keysym

if TYPE_CHECKING:
    from eager.session import GameSession

__all__ = ["InputRouter"]


class InputRouter:
    """Routes InputActions, key presses, and pointer events to screens, overlay, or session."""

    def __init__(self, session: GameSession) -> None:
        self.session = session

    @staticmethod
    def _toggle_attr(obj: Any, attr: str) -> bool:
        val = not getattr(obj, attr)
        setattr(obj, attr, val)
        return val

    def _handle_quick_action(self, action_name: str) -> Any:
        dispatch: dict[str, Callable[[], Any]] = {
            "log": lambda: self.session.screens.show("history", self.session),
            "skip": lambda: self._toggle_attr(self.session.pacer, "skip_mode"),
            "auto": lambda: self._toggle_attr(self.session.pacer, "auto_mode"),
            "save": lambda: self.session.screens.show("save", self.session),
            "load": lambda: self.session.screens.show("load", self.session),
            "quicksave": self.session.quicksave,
            "quickload": self.session.quickload,
            "prefs": lambda: self.session.screens.show("preferences", self.session),
            "menu": lambda: self.session.screens.show(
                "game_menu" if "game_menu" in self.session.screens.screens else "save",
                self.session,
            ),
        }
        fn = dispatch.get(action_name)
        return fn() if fn is not None else None

    def _handle_screen_input(self, action: InputAction, payload: dict[str, Any]) -> Any:
        if action == InputAction.QUIT:
            return self.session.request_quit()
        if action == InputAction.SKIP_RELEASE:
            self.session.pacer.skip_mode = False
            return True
        if action in (InputAction.GAME_MENU, InputAction.CANCEL):
            return self.session.screens.cancel(self.session)
        active = self.session.screens.active_screen
        if action == InputAction.SCROLL:
            dy = float(payload.get("dy", 0.0))
            fn = getattr(active, "scroll_up" if dy > 0 else "scroll_down", None)
            if dy != 0 and callable(fn):
                fn()
                return True
        if action in (InputAction.ROLLBACK, InputAction.NAV_UP):
            if callable(fn := getattr(active, "scroll_up", None)):
                fn()
                return True
            return self.session.screens.handle_key("nav_up", self.session)
        if action == InputAction.NAV_DOWN:
            if callable(fn := getattr(active, "scroll_down", None)):
                fn()
                return True
            return self.session.screens.handle_key("nav_down", self.session)
        nav_key = {
            InputAction.NAV_LEFT: "left",
            InputAction.NAV_RIGHT: "right",
            InputAction.CONFIRM: "confirm",
        }.get(action)
        if nav_key:
            return self.session.screens.handle_key(nav_key, self.session)
        if action == InputAction.POINTER_RELEASE:
            fn = getattr(self.session.screens, "handle_mouse_release", None)
            return (
                fn(float(payload.get("x", 0.0)), float(payload.get("y", 0.0)))
                if callable(fn)
                else False
            )
        if action == InputAction.POINTER_CLICK:
            return self.session.screens.handle_mouse_click(payload.get("x", 0.0), payload.get("y", 0.0))
        if action == InputAction.POINTER_MOVE:
            return bool(
                self.session.screens.handle_mouse_move(payload.get("x", 0.0), payload.get("y", 0.0))
            )
        if action == InputAction.SCREENSHOT:
            return self.session.take_screenshot(**payload)
        return self.session.screens.handle_key(payload.get("key") or str(action.value), self.session)

    def _handle_choice_nav_input(self, action: InputAction) -> tuple[bool, Any]:
        if self.session.active_choice_prompt is None:
            return False, None
        opts = self.session.active_choice_prompt.options
        enabled = [i for i, opt in enumerate(opts) if opt.enabled]
        cur = self.session.overlay.get_selected_choice()
        if action in (InputAction.NAV_UP, InputAction.NAV_DOWN) and enabled:
            step = -1 if action == InputAction.NAV_UP else 1
            new_idx = (
                enabled[(enabled.index(cur) + step) % len(enabled)]
                if cur in enabled
                else enabled[-1 if step < 0 else 0]
            )
            self.session.overlay.set_selected_choice(new_idx)
            return True, True
        if action in (InputAction.ADVANCE, InputAction.CONFIRM) and cur is not None:
            self.session.overlay.set_selected_choice(None)
            return True, (self.session.choose(cur) if 0 <= cur < len(opts) and opts[cur].enabled else False)
        return False, None

    def _handle_pointer_click(self, x: float, y: float) -> Any:
        if self.session.ui_hidden:
            self.session.ui_hidden = False
            return True
        if qa := self.session.overlay.hit_test_quick_action(x, y):
            return self._handle_quick_action(qa)
        if self.session.active_choice_prompt is not None:
            idx = self.session.overlay.hit_test_choice(x, y)
            return self.session.choose(idx) if idx is not None else None
        if self.session.pacer.complete_text_reveal(self.session.director):
            return True
        if self.session.is_finished:
            return self.session.return_to_title()
        if not getattr(self.session, "is_suspended", False) and self.session.active_choice_prompt is None:
            return self.session.advance()
        return None

    def _handle_pointer_move(self, x: float, y: float) -> bool:
        if self.session.ui_hidden:
            return False
        changed = False
        if self.session.active_choice_prompt is not None:
            idx = self.session.overlay.hit_test_choice(x, y)
            cur = self.session.overlay.get_selected_choice()
            if cur != idx:
                self.session.overlay.set_selected_choice(idx)
                changed = True
        qa = self.session.overlay.hit_test_quick_action(x, y)
        cur_qa = self.session.overlay.get_hovered_quick_action()
        if cur_qa != qa:
            self.session.overlay.set_hovered_quick_action(qa)
            changed = True
        return changed

    def handle_input(self, action: InputAction, **payload: Any) -> Any:
        """Process semantic InputAction events."""
        if self.session.screens is not None and self.session.screens.is_active:
            return self._handle_screen_input(action, payload)
        renderer = self.session.renderer or getattr(self.session, "_last_renderer", None)
        if (
            renderer is not None
            and hasattr(renderer, "is_video_playing")
            and renderer.is_video_playing() is True
        ):
            if action in (
                InputAction.ADVANCE,
                InputAction.CONFIRM,
                InputAction.POINTER_CLICK,
                InputAction.CANCEL,
            ) and getattr(renderer, "is_video_skippable", True):
                renderer.stop_video()
            return True
        if getattr(self.session, "active_text_input", None) is not None:
            if action == InputAction.CONFIRM:
                return self.session.submit_text_input()
            if action == InputAction.TEXT_BACKSPACE or str(payload.get("key", "")) == "backspace":
                self.session.text_input_buffer = self.session.text_input_buffer[:-1]
                return True
            text_char = payload.get("text")
            if (
                (action == InputAction.TEXT_CHAR or text_char is not None)
                and isinstance(text_char, str)
                and text_char
                and text_char.isprintable()
            ):
                max_len = self.session.active_text_input.max_length if self.session.active_text_input else 32
                if len(self.session.text_input_buffer) < max_len:
                    self.session.text_input_buffer += text_char
                return True
            if action not in (InputAction.QUIT, InputAction.GAME_MENU):
                return True
        if action == InputAction.SCROLL:
            dy = float(payload.get("dy", 0.0))
            if dy > 0:
                return self.session.rollback()
            if dy < 0:
                return self.session.roll_forward()
            return None
        if self.session.active_choice_prompt is not None and self.session.active_choice_prompt.options:
            handled, result = self._handle_choice_nav_input(action)
            if handled:
                return result
        if action in (InputAction.ADVANCE, InputAction.CONFIRM):
            if self.session.pacer.complete_text_reveal(self.session.director):
                return True
            if self.session.is_finished:
                return self.session.return_to_title()
            if not getattr(self.session, "is_suspended", False) and self.session.active_choice_prompt is None:
                return self.session.advance()
            return None
        if action in (InputAction.ROLLBACK, InputAction.NAV_LEFT):
            return self.session.rollback()
        if action == InputAction.ROLL_FORWARD:
            return self.session.roll_forward()
        if action == InputAction.CHOOSE:
            idx = payload.get("index")
            return self.session.choose(idx) if idx is not None else None
        simple: dict[InputAction, Callable[[], Any]] = {
            InputAction.HIDE_UI: lambda: self._toggle_attr(self.session, "ui_hidden"),
            InputAction.SKIP_TOGGLE: lambda: self._toggle_attr(self.session.pacer, "skip_mode"),
            InputAction.SKIP_HOLD: lambda: setattr(self.session.pacer, "skip_mode", True) or True,
            InputAction.SKIP_RELEASE: lambda: (
                setattr(self.session.pacer, "skip_mode", False) or True
            ),
            InputAction.AUTO_TOGGLE: lambda: self._toggle_attr(self.session.pacer, "auto_mode"),
            InputAction.QUICK_SAVE: self.session.quicksave,
            InputAction.QUICK_LOAD: self.session.quickload,
            InputAction.GAME_MENU: lambda: self.session.screens.show(
                "game_menu" if "game_menu" in self.session.screens.screens else "save",
                self.session,
            ),
            InputAction.HISTORY: lambda: self.session.screens.show("history", self.session),
            InputAction.FULLSCREEN: lambda: self.session.request_fullscreen() or True,
            InputAction.RELOAD: self.session.reload_script,
            InputAction.DEBUG_OVERLAY: lambda: self._toggle_attr(self.session, "debug_overlay"),
            InputAction.QUIT: self.session.request_quit,
            InputAction.SCREENSHOT: lambda: self.session.take_screenshot(**payload),
            InputAction.POINTER_RELEASE: lambda: (
                fn(float(payload.get("x", 0.0)), float(payload.get("y", 0.0)))
                if callable(fn := getattr(self.session.screens, "handle_mouse_release", None))
                else False
            ),
            InputAction.POINTER_CLICK: lambda: self._handle_pointer_click(
                payload.get("x", 0.0), payload.get("y", 0.0)
            ),
            InputAction.POINTER_MOVE: lambda: self._handle_pointer_move(
                payload.get("x", 0.0), payload.get("y", 0.0)
            ),
        }
        fn = simple.get(action)
        return fn() if fn is not None else None

    def handle_key_press(self, raw_key: str, *, is_shift: bool = False) -> bool:
        """Normalize and route a raw key press."""
        keysym = normalize_keysym(raw_key)
        combo = f"shift+{keysym}" if is_shift else keysym
        screens = getattr(self.session, "screens", None)
        if (
            screens is not None
            and getattr(screens, "is_active", False) is True
            and screens.handle_key(combo, self.session) is True
        ):
            return True
        if getattr(self.session, "active_text_input", None) is not None:
            if keysym in ("enter", "return"):
                self.session.handle_input(InputAction.CONFIRM)
                return True
            if keysym == "backspace":
                self.session.handle_input(InputAction.TEXT_BACKSPACE)
                return True
            if keysym == "escape":
                self.session.handle_input(InputAction.GAME_MENU)
                return True
            return True
        prompt = self.session.active_choice_prompt
        if (
            prompt is not None
            and keysym in "123456789"
            and (idx := int(keysym) - 1) < len(prompt.options)
        ):
            self.session.handle_input(InputAction.CHOOSE, index=idx)
            return True
        keymap = getattr(self.session, "keymap", None)
        action = (keymap.map_key(combo) or keymap.map_key(keysym)) if keymap is not None else None
        if action:
            self.session.handle_input(action)
            return True
        return False

