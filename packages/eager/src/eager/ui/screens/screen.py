"""Screen base class and screen manager for full UI displays (Title, Save/Load, Preferences, History)."""

from __future__ import annotations

import logging
from typing import Any
from typing import Any as GameSessionProtocol

from eager.backends.types import UIDrawBackend
from eager.core.types import Color, Rect
from eager.ui.screens.widgets import Button, Label, Slider

logger = logging.getLogger(__name__)


class Screen:
    """Base class for visual novel modal/full-screen UI menus."""

    def __init__(
        self,
        name: str,
        viewport_width: int = 1280,
        viewport_height: int = 720,
    ) -> None:
        self.name: str = name
        self.viewport_width: int = viewport_width
        self.viewport_height: int = viewport_height
        self._bounds: Rect | None = None
        self.buttons: list[Button] = []
        self.sliders: list[Slider] = []
        self.labels: list[Label] = []
        self.visible: bool = False
        self.dismissible: bool = True
        self._focused_button_index: int = -1
        self._focused_slider_index: int = -1
        self._dragging_slider: Slider | None = None

    def _content_rect(self) -> Rect:
        return (
            self._bounds
            if self._bounds is not None
            else Rect(0.0, 0.0, float(self.viewport_width), float(self.viewport_height))
        )

    def sx(self, x: float) -> float:
        return x * (self._content_rect().width / 1280.0)

    def sy(self, y: float) -> float:
        return y * (self._content_rect().height / 720.0)

    def px(self, x: float) -> float:
        return self._content_rect().x + self.sx(x)

    def py(self, y: float) -> float:
        return self._content_rect().y + self.sy(y)

    def sfont(self, size: int) -> int:
        return max(10, round(self.sy(size)))

    def srect(self, x: float, y: float, w: float, h: float) -> Rect:
        return Rect(self.px(x), self.py(y), self.sx(w), self.sy(h))

    def draw_buttons(
        self,
        backend: UIDrawBackend,
        fill_color: Color,
        hover_color: Color,
        border_color: Color,
        text_color: Color,
        font_size: int = 16,
    ) -> None:
        for b in self.buttons:
            b.draw(backend, fill_color, hover_color, border_color, text_color, font_size=font_size)

    def _restore_focus_highlight(self) -> None:
        """Re-apply keyboard focus highlight to the focused button after layout rebuild."""
        if (
            0 <= self._focused_button_index < len(self.buttons)
            and self.buttons[self._focused_button_index].enabled
        ):
            for i, b in enumerate(self.buttons):
                b.hovered = i == self._focused_button_index
        elif self._focused_button_index >= len(self.buttons):
            self._focused_button_index = -1

    def set_viewport(self, width: int, height: int, *, bounds: Rect | None = None) -> None:
        """Update viewport dimensions and recompute layout."""
        if self.viewport_width != width or self.viewport_height != height or self._bounds != bounds:
            self.viewport_width = width
            self.viewport_height = height
            self._bounds = bounds
            self.rebuild_layout()

    def rebuild_layout(self) -> None:
        """Recompute layout/geometry of widgets based on current viewport dimensions."""

    def on_enter(self, session: GameSessionProtocol) -> None:
        """Called when screen is displayed."""
        self.visible = True
        self.session = session
        ov = getattr(session, "overlay", None)
        if ov is not None and hasattr(ov, "width") and hasattr(ov, "height"):
            self.viewport_width = ov.width
            self.viewport_height = ov.height
            self._bounds = getattr(ov, "_bounds", None)
        self.rebuild_layout()

    def on_exit(self, session: GameSessionProtocol) -> None:
        """Called when screen is hidden."""
        self.visible = False

    def on_cancel(self, session: GameSessionProtocol | None = None) -> bool:
        """Handle Escape/Cancel input. Return True if consumed to suppress auto-dismiss."""
        return False

    def update(self, dt: float, session: GameSessionProtocol | None = None) -> None:
        """Advance per-frame animations or timers while this screen is active."""

    def handle_mouse_move(self, x: float, y: float) -> bool:
        """Update hover state on buttons and handle slider dragging."""
        changed = False
        if self._dragging_slider is not None:
            self._dragging_slider.handle_click(x, y)
            changed = True
        for idx, b in enumerate(self.buttons):
            new_hover = b.hit_test(x, y)
            if b.hovered != new_hover:
                b.hovered = new_hover
                changed = True
            if new_hover and self._focused_button_index != idx:
                self._focused_button_index = idx
        return changed

    def handle_mouse_click(self, x: float, y: float) -> bool:
        """Process click event, firing matching button action or adjusting slider."""
        for b in self.buttons:
            if b.enabled and b.hit_test(x, y):
                if b.action:
                    b.action()
                return True
        for idx, s in enumerate(self.sliders):
            if s.hit_test(x, y):
                self._dragging_slider = s
                self._focused_slider_index = idx
                self._focused_button_index = -1
                s.handle_click(x, y)
                return True
        self._dragging_slider = None
        return False

    def handle_mouse_release(self, x: float, y: float) -> bool:
        """Process mouse release event, ending any active slider drag."""
        if getattr(self, "_dragging_slider", None) is not None:
            self._dragging_slider = None
            return True
        return False

    def handle_key(self, key_name: str, session: GameSessionProtocol | None = None) -> bool:
        """Process key event on the active screen, navigating buttons and sliders."""
        k = key_name.strip().lower()
        enabled_buttons = [i for i, b in enumerate(self.buttons) if b.enabled]

        if k in ("left", "nav_left", "right", "nav_right") and self.sliders:
            slider_idx = self._focused_slider_index
            if slider_idx < 0 and not enabled_buttons:
                slider_idx = 0
                self._focused_slider_index = 0
            if 0 <= slider_idx < len(self.sliders):
                slider = self.sliders[slider_idx]
                delta = -0.05 if k in ("left", "nav_left") else 0.05
                slider.value = max(0.0, min(1.0, slider.value + delta))
                if slider.on_change:
                    slider.on_change(slider.value)
                return True

        focus_items: list[tuple[str, int]] = [
            *[("button", i) for i in enabled_buttons],
            *[("slider", i) for i in range(len(self.sliders))],
        ]

        def _apply_focus(target: tuple[str, int]) -> None:
            kind, idx = target
            is_btn = kind == "button"
            self._focused_button_index = idx if is_btn else -1
            self._focused_slider_index = -1 if is_btn else idx
            for i, b in enumerate(self.buttons):
                b.hovered = is_btn and i == idx

        current_focus: tuple[str, int] | None = None
        if 0 <= self._focused_slider_index < len(self.sliders):
            current_focus = ("slider", self._focused_slider_index)
        elif self._focused_button_index in enabled_buttons:
            current_focus = ("button", self._focused_button_index)

        if k in (
            "up",
            "nav_up",
            "left",
            "nav_left",
            "shift+tab",
            "down",
            "nav_down",
            "right",
            "nav_right",
            "tab",
        ):
            if not focus_items:
                return False
            step = -1 if k in ("up", "nav_up", "left", "nav_left", "shift+tab") else 1
            if current_focus in focus_items:
                new_focus = focus_items[
                    (focus_items.index(current_focus) + step) % len(focus_items)
                ]
            else:
                new_focus = focus_items[-1 if step < 0 else 0]
            _apply_focus(new_focus)
            return True

        if k in ("enter", "return", "space", "confirm"):
            if 0 <= self._focused_button_index < len(self.buttons):
                btn = self.buttons[self._focused_button_index]
                if btn.enabled and btn.action:
                    btn.action()
                    return True
            return False

        for keys, attr in (
            (("pageup", "scroll_up"), "scroll_up"),
            (("pagedown", "scroll_down"), "scroll_down"),
        ):
            fn = getattr(self, attr, None)
            if k in keys and callable(fn):
                fn()
                return True

        return False

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render screen contents."""
        if self.viewport_width != width or self.viewport_height != height:
            self.set_viewport(width, height)


class ScreenManager:
    """Stack and registry of screens."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        self.screens: dict[str, Screen] = {}
        self.active_screen: Screen | None = None
        self._history_stack: list[str] = []
        self.viewport_width: int = viewport_width
        self.viewport_height: int = viewport_height
        self._bounds: Rect | None = None
        self.ui_sounds: dict[str, str] = {}
        self.transition_duration: float = 0.15
        self._transition_timer: float = 0.0

    def set_ui_sounds(
        self, *, hover: str | None = None, click: str | None = None, back: str | None = None
    ) -> None:
        """Configure optional UI sound effect asset IDs for screen interactions."""
        for key, val in (("hover", hover), ("click", click), ("back", back)):
            if val is not None:
                self.ui_sounds[key] = val

    def _play_ui_sound(self, kind: str, session: GameSessionProtocol | None = None) -> None:
        asset_id = self.ui_sounds.get(kind)
        if not asset_id:
            return
        sess = session or getattr(self.active_screen, "session", None)
        audio = getattr(sess, "audio", None) if sess is not None else None
        if audio is not None and hasattr(audio, "play"):
            audio.play("ui", asset_id, loop=False)

    def set_viewport(self, width: int, height: int, *, bounds: Rect | None = None) -> None:
        """Update viewport dimensions for all registered screens."""
        self.viewport_width = width
        self.viewport_height = height
        self._bounds = bounds
        for screen in self.screens.values():
            screen.set_viewport(width, height, bounds=bounds)

    def register(self, screen: Screen) -> None:
        """Register a Screen instance into the screen registry."""
        self.screens[screen.name] = screen
        screen.set_viewport(self.viewport_width, self.viewport_height, bounds=self._bounds)

    @property
    def is_active(self) -> bool:
        return self.active_screen is not None and self.active_screen.visible

    @property
    def _active(self) -> Screen | None:
        return self.active_screen if self.is_active else None

    def show(self, name: str, session: GameSessionProtocol) -> bool:
        if name not in self.screens:
            logger.warning("Requested unknown screen %r", name)
            return False
        logger.debug("Showing screen %r", name)
        if self.active_screen is not None:
            if self.active_screen.name != name:
                self._history_stack.append(self.active_screen.name)
            self.active_screen.on_exit(session)
        self.active_screen = self.screens[name]
        self.active_screen.set_viewport(
            self.viewport_width, self.viewport_height, bounds=self._bounds
        )
        self.active_screen.on_enter(session)
        self._transition_timer = self.transition_duration
        return True

    def hide(self, session: GameSessionProtocol) -> None:
        if self.active_screen is None:
            return
        logger.debug("Hiding screen %r", self.active_screen.name)
        self._play_ui_sound("back", session)
        self.active_screen.on_exit(session)
        if (
            self._history_stack
            and (prev := self.screens.get(self._history_stack.pop())) is not None
        ):
            self.active_screen = prev
            self.active_screen.set_viewport(
                self.viewport_width, self.viewport_height, bounds=self._bounds
            )
            self.active_screen.on_enter(session)
            return
        self.active_screen = None

    def hide_all(self, session: GameSessionProtocol) -> None:
        if self.active_screen is not None:
            logger.debug("Hiding screen %r", self.active_screen.name)
            self.active_screen.on_exit(session)
            self.active_screen = None
        self._history_stack.clear()

    def handle_mouse_move(self, x: float, y: float) -> bool:
        changed = bool(s.handle_mouse_move(x, y)) if (s := self._active) else False
        if changed:
            self._play_ui_sound("hover")
        return changed

    def handle_mouse_click(self, x: float, y: float) -> bool:
        clicked = s.handle_mouse_click(x, y) if (s := self._active) else False
        if clicked:
            self._play_ui_sound("click")
        return clicked

    def handle_mouse_release(self, x: float, y: float) -> bool:
        return (
            bool(s.handle_mouse_release(x, y))
            if (s := self._active) and hasattr(s, "handle_mouse_release")
            else False
        )

    def cancel(self, session: GameSessionProtocol | Any = None) -> bool:
        if not (s := self._active):
            return False
        if callable(on_cancel := getattr(s, "on_cancel", None)) and on_cancel(session):
            return True
        if not getattr(s, "dismissible", True):
            return True
        self.hide(session)
        return True

    def handle_key(self, key_name: str, session: GameSessionProtocol | Any = None) -> bool:
        if not (s := self._active):
            return False
        return (
            self.cancel(session)
            if key_name.lower() in ("escape", "cancel")
            else s.handle_key(key_name, session)
        )

    def update(self, dt: float, session: GameSessionProtocol | Any = None) -> None:
        if self._transition_timer > 0.0:
            self._transition_timer = max(0.0, self._transition_timer - max(0.0, float(dt)))
        if (s := self._active) and callable(fn := getattr(s, "update", None)):
            fn(dt, session)

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        if self.viewport_width != width or self.viewport_height != height:
            self.set_viewport(width, height, bounds=self._bounds)
        if s := self._active:
            s.draw(backend, width, height)
            if 0.0 < self._transition_timer < self.transition_duration and self.transition_duration > 0.0:
                alpha = min(1.0, self._transition_timer / self.transition_duration) * 0.45
                rect = s._content_rect()
                backend.draw_rect(rect.x, rect.y, rect.width, rect.height, Color(0.0, 0.0, 0.0, alpha))


