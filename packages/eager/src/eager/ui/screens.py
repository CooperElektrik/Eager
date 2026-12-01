from __future__ import annotations

"""Immediate-mode UI widgets: Button, Label, Slider, Grid."""


from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from eager.backends.types import UIDrawBackend
from eager.core.types import Color, Rect
from eager.ui.components import TextAnchor

_SLOT_LINE_STYLES: tuple[tuple[float, float, int], ...] = (
    (1.0, 1.0, 10),
    (0.75, 13.0 / 16.0, 10),
    (0.88, 14.0 / 16.0, 11),
)


@dataclass
class Button:
    """Selectable interactive button widget."""

    rect: Rect
    text: str
    action: Callable[[], Any] | None = None
    enabled: bool = True
    hovered: bool = False
    voice: str | None = None

    def hit_test(self, x: float, y: float) -> bool:
        """Return True if (x, y) coordinates fall within the button boundary."""
        return (
            self.rect.x <= x <= self.rect.x + self.rect.width
            and self.rect.y <= y <= self.rect.y + self.rect.height
        )

    def _draw_bg(
        self, backend: UIDrawBackend, fill_color: Color, hover_color: Color, border_color: Color
    ) -> None:
        backend.draw_rect(
            self.rect.x,
            self.rect.y,
            self.rect.width,
            self.rect.height,
            hover_color if self.hovered else fill_color,
            border_color=border_color,
            border_width=1.0,
        )

    def draw(
        self,
        backend: UIDrawBackend,
        fill_color: Color,
        hover_color: Color,
        border_color: Color,
        text_color: Color,
        font_size: int = 16,
    ) -> None:
        """Render button rectangle and text."""
        self._draw_bg(backend, fill_color, hover_color, border_color)
        lines = self.text.split("\n")
        tx = self.rect.x + self.rect.width / 2
        if len(lines) == 1:
            backend.draw_text(
                tx,
                self.rect.y + self.rect.height / 2,
                self.text,
                color=text_color,
                font_size=font_size,
                anchor_x=TextAnchor.CENTER,
                anchor_y=TextAnchor.MIDDLE,
            )
            return
        line_spacing = font_size * 1.35
        start_y = (
            self.rect.y + (self.rect.height - len(lines) * line_spacing) / 2.0 + (font_size * 0.4)
        )
        for idx, line in enumerate(lines):
            backend.draw_text(
                tx,
                start_y + idx * line_spacing,
                line,
                color=text_color,
                font_size=font_size,
                anchor_x=TextAnchor.CENTER,
                anchor_y=TextAnchor.MIDDLE,
            )


@dataclass
class SaveSlotButton(Button):
    """Specialized button for displaying save/load slot cards with metadata formatting."""

    def draw(
        self,
        backend: UIDrawBackend,
        fill_color: Color,
        hover_color: Color,
        border_color: Color,
        text_color: Color,
        font_size: int = 16,
    ) -> None:
        """Render save slot button rectangle and formatted metadata lines."""
        lines = self.text.split("\n")
        if len(lines) <= 1:
            super().draw(
                backend, fill_color, hover_color, border_color, text_color, font_size=font_size
            )
            return
        self._draw_bg(backend, fill_color, hover_color, border_color)
        tx = self.rect.x + max(12.0, 16.0 * (font_size / 16.0))
        line_spacing = font_size * 1.35
        start_y = (
            self.rect.y + (self.rect.height - len(lines) * line_spacing) / 2.0 + (font_size * 0.4)
        )
        for idx, line in enumerate(lines):
            c_scale, f_scale, min_fs = _SLOT_LINE_STYLES[min(idx, len(_SLOT_LINE_STYLES) - 1)]
            col_i = (
                text_color
                if c_scale == 1.0
                else Color(
                    text_color.r * c_scale,
                    text_color.g * c_scale,
                    text_color.b * c_scale,
                    text_color.a,
                )
            )
            fs_i = font_size if f_scale == 1.0 else max(min_fs, round(font_size * f_scale))
            backend.draw_text(
                tx,
                start_y + idx * line_spacing,
                line,
                color=col_i,
                font_size=fs_i,
                anchor_x=TextAnchor.LEFT,
                anchor_y=TextAnchor.MIDDLE,
            )


@dataclass
class Label:
    """Text label widget."""

    text: str
    x: float
    y: float
    color: Color
    font_size: int = 16
    anchor_x: str = TextAnchor.LEFT
    anchor_y: str = TextAnchor.TOP

    def draw(self, backend: UIDrawBackend) -> None:
        """Render text label using draw backend."""
        backend.draw_text(
            self.x,
            self.y,
            self.text,
            color=self.color,
            font_size=self.font_size,
            anchor_x=self.anchor_x,
            anchor_y=self.anchor_y,
        )


@dataclass
class Slider:
    """Numeric range slider widget."""

    rect: Rect
    value: float  # 0.0 - 1.0
    on_change: Callable[[float], None] | None = None

    def hit_test(self, x: float, y: float) -> bool:
        """Check whether cursor point lies within slider bounding rectangle."""
        return (
            self.rect.x <= x <= self.rect.x + self.rect.width
            and self.rect.y <= y <= self.rect.y + self.rect.height
        )

    def handle_click(self, x: float, y: float) -> None:
        """Process click or drag event, updating slider value and invoking callback."""
        if self.rect.width <= 0:
            return
        self.value = max(0.0, min(1.0, (x - self.rect.x) / self.rect.width))
        if self.on_change:
            self.on_change(self.value)

    def draw(self, backend: UIDrawBackend, bar_color: Color, fill_color: Color) -> None:
        """Render slider track background bar and filled value segment."""
        backend.draw_rect(self.rect.x, self.rect.y, self.rect.width, self.rect.height, bar_color)
        backend.draw_rect(
            self.rect.x, self.rect.y, self.rect.width * self.value, self.rect.height, fill_color
        )


@dataclass
class Grid:
    """Layout helper for positioning items in a row/column grid."""

    rect: Rect
    rows: int
    cols: int
    padding: float = 10.0
    spacing_x: float = 10.0
    spacing_y: float = 10.0

    def cell_rect(self, row: int, col: int) -> Rect:
        """Compute the Rect for the cell at (row, col)."""
        avail_w = self.rect.width - 2 * self.padding - (self.cols - 1) * self.spacing_x
        avail_h = self.rect.height - 2 * self.padding - (self.rows - 1) * self.spacing_y
        cell_w = max(0.0, avail_w / self.cols) if self.cols > 0 else 0.0
        cell_h = max(0.0, avail_h / self.rows) if self.rows > 0 else 0.0
        x = self.rect.x + self.padding + col * (cell_w + self.spacing_x)
        y = self.rect.y + self.padding + row * (cell_h + self.spacing_y)
        return Rect(x, y, cell_w, cell_h)

    def cell_rect_by_index(self, index: int) -> Rect:
        """Compute the Rect for the cell at flat index."""
        row = index // self.cols if self.cols > 0 else 0
        col = index % self.cols if self.cols > 0 else 0
        return self.cell_rect(row, col)


"""Screen base class and screen manager for full UI displays (Title, Save/Load, Preferences, History)."""


import logging
from typing import Any as GameSessionProtocol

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
        self.buttons: list[Button] = []
        self.sliders: list[Slider] = []
        self.labels: list[Label] = []
        self.visible: bool = False
        self.dismissible: bool = True
        self._focused_button_index: int = -1
        self._focused_slider_index: int = -1
        self._dragging_slider: Slider | None = None

    def sx(self, x: float) -> float:
        return x * (self.viewport_width / 1280.0)

    def sy(self, y: float) -> float:
        return y * (self.viewport_height / 720.0)

    def sfont(self, size: int) -> int:
        return max(10, round(self.sy(size)))

    def srect(self, x: float, y: float, w: float, h: float) -> Rect:
        return Rect(self.sx(x), self.sy(y), self.sx(w), self.sy(h))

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

    def set_viewport(self, width: int, height: int) -> None:
        """Update viewport dimensions and recompute layout."""
        if self.viewport_width != width or self.viewport_height != height:
            self.viewport_width = width
            self.viewport_height = height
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

    def set_viewport(self, width: int, height: int) -> None:
        """Update viewport dimensions for all registered screens."""
        self.viewport_width = width
        self.viewport_height = height
        for screen in self.screens.values():
            screen.set_viewport(width, height)

    def register(self, screen: Screen) -> None:
        """Register a Screen instance into the screen registry."""
        self.screens[screen.name] = screen
        screen.set_viewport(self.viewport_width, self.viewport_height)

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
        self.active_screen.set_viewport(self.viewport_width, self.viewport_height)
        self.active_screen.on_enter(session)
        return True

    def hide(self, session: GameSessionProtocol) -> None:
        if self.active_screen is None:
            return
        logger.debug("Hiding screen %r", self.active_screen.name)
        self.active_screen.on_exit(session)
        if (
            self._history_stack
            and (prev := self.screens.get(self._history_stack.pop())) is not None
        ):
            self.active_screen = prev
            self.active_screen.set_viewport(self.viewport_width, self.viewport_height)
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
        return bool(s.handle_mouse_move(x, y)) if (s := self._active) else False

    def handle_mouse_click(self, x: float, y: float) -> bool:
        return s.handle_mouse_click(x, y) if (s := self._active) else False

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
        if (s := self._active) and callable(fn := getattr(s, "update", None)):
            fn(dt, session)

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        if self.viewport_width != width or self.viewport_height != height:
            self.set_viewport(width, height)
        if s := self._active:
            s.draw(backend, width, height)


"""Built-in screens: TitleScreen, GameMenuScreen, SaveLoadScreen, PreferencesScreen, HistoryScreen."""


from typing import ClassVar

from eager.core.layout import scale_font_size
from eager.core.text import get_wrapped_lines, parse_text_tags
from eager.ui.components import TextAnchor

_BG_COLOR = Color(0.05, 0.06, 0.09, 0.94)
_PRIMARY_COLOR = Color(0.24, 0.48, 0.88, 1.0)
_ACCENT_COLOR = Color(0.95, 0.86, 0.62, 1.0)
_TEXT_COLOR = Color(0.94, 0.95, 0.97, 1.0)
_MUTED_TEXT_COLOR = Color(0.65, 0.68, 0.72, 0.60)
_BUTTON_FILL = Color(0.08, 0.10, 0.14, 0.90)
_BUTTON_HOVER = Color(0.16, 0.20, 0.28, 0.96)
_BUTTON_BORDER = Color(1.0, 1.0, 1.0, 0.14)
_BUTTON_TEXT = Color(0.94, 0.95, 0.97, 1.0)
_TITLE_FONT_SIZE = 36
_FONT_SIZE = 16


def _prompt_confirm(
    session: GameSessionProtocol | None, message: str, on_confirm: Callable[[], None]
) -> None:
    """Show ConfirmModalScreen if registered on ``session.screens``, else execute ``on_confirm``."""
    screens = getattr(session, "screens", None) if session is not None else None
    registered = getattr(screens, "screens", None) if screens is not None else None
    confirm_scr = registered.get("confirm") if isinstance(registered, dict) else None
    if confirm_scr is not None and hasattr(confirm_scr, "configure") and screens is not None:
        confirm_scr.configure(message, on_confirm)
        screens.show("confirm", session)
    else:
        on_confirm()


def _quit_action(session: GameSessionProtocol | None) -> None:
    def _do_quit() -> None:
        if session is None:
            return
        if hasattr(session, "handle_input"):
            from eager.core.events import InputAction

            session.handle_input(InputAction.QUIT)
        elif hasattr(session, "request_quit"):
            session.request_quit()

    _prompt_confirm(session, "Quit the game?", _do_quit)


def _show_screen_cb(screen: Screen, name: str) -> Callable[[], None]:
    def _show() -> None:
        if screen.session is not None and screen.session.screens is not None:
            screen.session.screens.show(name, screen.session)

    return _show


def _hide_screen_cb(screen: Screen) -> Callable[[], None]:
    def _hide() -> None:
        if screen.session is not None and screen.session.screens is not None:
            screen.session.screens.hide(screen.session)

    return _hide


def _draw_std_buttons(screen: Screen, backend: UIDrawBackend) -> None:
    screen.draw_buttons(
        backend,
        _BUTTON_FILL,
        _BUTTON_HOVER,
        _BUTTON_BORDER,
        _BUTTON_TEXT,
        font_size=screen.sfont(_FONT_SIZE),
    )


class TitleScreen(Screen):
    """Main menu screen (Start Game, Load Game, Preferences, Quit)."""

    def __init__(
        self,
        title: str = "Eager Visual Novel",
        viewport_width: int = 1280,
        viewport_height: int = 720,
    ) -> None:
        super().__init__("title", viewport_width=viewport_width, viewport_height=viewport_height)
        self.dismissible = False
        self.title: str = title
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        """Recompute button dimensions and positions based on current viewport size."""

        def start_game() -> None:
            s = self.session
            if s is None:
                return
            if getattr(s, "screens", None) is not None:
                s.screens.hide_all(s)
            if hasattr(s, "mode"):
                s.mode = "game"
            if (
                getattr(s, "is_finished", False) or bool(getattr(s, "has_started", False))
            ) and hasattr(s, "restart_story"):
                s.restart_story()
            elif hasattr(s, "advance"):
                s.advance()

        items: list[tuple[str, Callable[[], None]]] = [
            ("Start Game", start_game),
            ("Load Game", _show_screen_cb(self, "load")),
            ("Preferences", _show_screen_cb(self, "preferences")),
            ("Extras", _show_screen_cb(self, "extras")),
            ("Quit", lambda: _quit_action(self.session)),
        ]
        self.buttons = [
            Button(self.srect(490.0, 280.0 + i * 60.0, 300.0, 48.0), label, action=cb)
            for i, (label, cb) in enumerate(items)
        ]

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render title screen background, title text, and menu buttons."""
        super().draw(backend, width, height)
        backend.draw_rect(0, 0, width, height, _BG_COLOR)
        backend.draw_text(
            self.viewport_width / 2.0,
            self.sy(160.0),
            self.title,
            color=_ACCENT_COLOR,
            font_size=scale_font_size(_TITLE_FONT_SIZE, self.viewport_height),
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.TOP,
        )
        _draw_std_buttons(self, backend)


class GameMenuScreen(Screen):
    """In-game pause and navigation menu (Resume, Save, Load, History, Preferences, Title, Quit)."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__(
            "game_menu", viewport_width=viewport_width, viewport_height=viewport_height
        )
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        """Recompute button dimensions and positions based on current viewport size."""

        def return_to_title() -> None:
            def _do_return() -> None:
                if self.session is not None:
                    if hasattr(self.session, "return_to_title"):
                        self.session.return_to_title()
                    elif self.session.screens is not None:
                        self.session.screens.show("title", self.session)

            _prompt_confirm(
                self.session, "Return to Main Menu? Unsaved progress will be lost.", _do_return
            )

        items: list[tuple[str, Callable[[], None]]] = [
            ("Resume", _hide_screen_cb(self)),
            ("Save Game", _show_screen_cb(self, "save")),
            ("Load Game", _show_screen_cb(self, "load")),
            ("Dialogue History", _show_screen_cb(self, "history")),
            ("Preferences", _show_screen_cb(self, "preferences")),
            ("Main Menu", return_to_title),
            ("Quit Game", lambda: _quit_action(self.session)),
        ]
        self.buttons = [
            Button(self.srect(490.0, 175.0 + i * 52.0, 300.0, 44.0), label, action=cb)
            for i, (label, cb) in enumerate(items)
        ]

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render darkened modal scrim, menu header, and navigation buttons."""
        super().draw(backend, width, height)
        backend.draw_rect(0, 0, width, height, Color(0.04, 0.05, 0.08, 0.88))
        backend.draw_text(
            self.viewport_width / 2.0,
            self.sy(100.0),
            "Game Menu",
            color=_ACCENT_COLOR,
            font_size=scale_font_size(_TITLE_FONT_SIZE, self.viewport_height),
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.TOP,
        )
        _draw_std_buttons(self, backend)


class SaveLoadScreen(Screen):
    """Save / Load slot picker screen."""

    _TAB_SPECS: ClassVar[dict[str, tuple[str, int]]] = {
        "slots": ("Slot", 6),
        "quick": ("Quick", 5),
        "auto": ("Auto", 5),
    }
    _TABS: tuple[tuple[str, str], ...] = (("slots", "Slots"), ("quick", "Quick"), ("auto", "Auto"))

    def __init__(
        self, mode: str = "save", viewport_width: int = 1280, viewport_height: int = 720
    ) -> None:
        super().__init__(mode, viewport_width=viewport_width, viewport_height=viewport_height)
        self.mode: str = mode
        self.current_tab: str = "slots"
        self.delete_mode: bool = False
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def _format_slot_label(self, prefix: str, num: int, meta: Any) -> str:
        if meta is None:
            return f"{prefix} {num}\n[Empty Slot]"
        scene_name = meta.scene_name or meta.scene_id or f"Scene {num}"
        ts = meta.timestamp or ""
        ts_clean = f"{ts.split('T', 1)[0]} {ts.split('T', 1)[1][:5]}" if "T" in ts else ts[:16]
        snip = meta.dialogue_snippet or ""
        if len(snip) > 36:
            snip = snip[:33] + "..."
        pt = f" | {meta.playtime_formatted}" if getattr(meta, "playtime_formatted", None) else ""
        head = f"{prefix} {num}: {scene_name}{pt}\n{ts_clean}"
        return f'{head}\n"{snip}"' if snip else head

    def _make_slot_action(self, sname: str, has_data: bool) -> Callable[[], None]:
        def slot_action() -> None:
            if self.delete_mode:

                def _do_delete() -> None:
                    del_fn = getattr(self.session, "delete_save_slot", None)
                    if callable(del_fn):
                        del_fn(sname)
                    self.delete_mode = False
                    self.rebuild_layout()

                _prompt_confirm(self.session, f"Delete save '{sname}'?", _do_delete)
                return
            if self.mode == "save":

                def _do_save() -> None:
                    if self.session is not None:
                        self.session.save_game(sname)
                    self.rebuild_layout()

                if has_data:
                    _prompt_confirm(self.session, f"Overwrite save '{sname}'?", _do_save)
                else:
                    _do_save()
            elif self.session is not None and self.session.load_game(sname):
                screens = getattr(self.session, "screens", None)
                if screens is not None:
                    screens.hide_all(self.session)

        return slot_action

    def rebuild_layout(self) -> None:
        """Reconstruct slot grid buttons and metadata previews for current viewport."""
        self.buttons.clear()
        grid = Grid(
            self.srect(220.0, 110.0, 840.0, 380.0),
            rows=3,
            cols=2,
            spacing_x=self.sx(28.0),
            spacing_y=self.sy(22.0),
            padding=0.0,
        )
        save_mgr = getattr(self.session, "save_manager", None)
        prefix, count = self._TAB_SPECS.get(self.current_tab, ("Slot", 6))
        tag = self.current_tab if self.current_tab != "slots" else "slot"

        for i in range(count):
            sname = f"{tag}_{i + 1}"
            meta = save_mgr.get_slot_metadata(sname) if save_mgr else None
            self.buttons.append(
                SaveSlotButton(
                    grid.cell_rect_by_index(i),
                    self._format_slot_label(prefix, i + 1, meta),
                    action=self._make_slot_action(sname, meta is not None),
                )
            )

        for t_idx, (t_key, t_label) in enumerate(self._TABS):

            def _tab_cb(k: str = t_key) -> None:
                self.current_tab = k
                self.delete_mode = False
                self.rebuild_layout()

            self.buttons.append(
                Button(
                    self.srect(220.0 + t_idx * 142.0, 65.0, 130.0, 32.0),
                    f"[{t_label}]" if self.current_tab == t_key else t_label,
                    action=_tab_cb,
                )
            )

        def toggle_delete() -> None:
            self.delete_mode = not self.delete_mode
            self.rebuild_layout()

        self.buttons.append(
            Button(
                self.srect(380.0, 520.0, 140.0, 40.0),
                "Delete: ON" if self.delete_mode else "Delete Slot",
                action=toggle_delete,
            )
        )
        self.buttons.append(
            Button(self.srect(220.0, 520.0, 140.0, 40.0), "Back", action=_hide_screen_cb(self))
        )
        self._restore_focus_highlight()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render save/load screen slot buttons and navigation chrome."""
        super().draw(backend, width, height)
        backend.draw_rect(0, 0, width, height, _BG_COLOR)
        backend.draw_text(
            self.sx(220.0),
            self.sy(40.0),
            "Save Game" if self.mode == "save" else "Load Game",
            color=_TEXT_COLOR,
            font_size=scale_font_size(28, self.viewport_height),
            anchor_x=TextAnchor.LEFT,
            anchor_y=TextAnchor.TOP,
        )
        _draw_std_buttons(self, backend)


class PreferencesScreen(Screen):
    """User preferences configuration screen (Audio Volumes, Text Speed, Auto-Forward)."""

    _VOL_FIELDS: tuple[tuple[str, str, float], ...] = (
        ("Master Volume", "master_volume", 1.0),
        ("Music Volume", "music_volume", 0.8),
        ("Ambient Volume", "ambient_volume", 0.8),
        ("SFX Volume", "sfx_volume", 1.0),
        ("Voice Volume", "voice_volume", 1.0),
    )

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__(
            "preferences", viewport_width=viewport_width, viewport_height=viewport_height
        )
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def _apply_and_save(self, apply: bool = False) -> None:
        if self.session is None:
            return
        if apply and hasattr(self.session, "apply_preferences"):
            self.session.apply_preferences()
        if hasattr(self.session, "save_preferences"):
            self.session.save_preferences()

    def rebuild_layout(self) -> None:
        """Reconstruct volume sliders, text speed controls, and language buttons."""
        self.buttons.clear()
        self.sliders.clear()
        self.labels.clear()
        prefs = getattr(self.session, "preferences", None)
        fs16 = scale_font_size(16, self.viewport_height)

        def _add_slider(idx: int, title: str, norm_val: float, cb: Callable[[float], None]) -> None:
            y = 110.0 + idx * 46.0
            self.labels.append(
                Label(title, self.sx(100.0), self.sy(y + 2.0), color=_TEXT_COLOR, font_size=fs16)
            )
            self.sliders.append(
                Slider(
                    self.srect(280.0, y, 300.0, 22.0),
                    value=max(0.0, min(1.0, norm_val)),
                    on_change=cb,
                )
            )

        for idx, (label_text, field, default) in enumerate(self._VOL_FIELDS):
            val = getattr(prefs, field, default) if prefs else default

            def _vol_cb(v: float, f: str = field) -> None:
                if prefs is not None:
                    setattr(prefs, f, v)
                    self._apply_and_save(apply=True)

            _add_slider(idx, label_text, val, _vol_cb)

        raw_speed = getattr(prefs, "text_speed", 50.0) if prefs else 50.0
        speed_norm = (
            1.0 if raw_speed <= 0.0 else ((max(20.0, min(200.0, raw_speed)) - 20.0) / 180.0) * 0.99
        )

        def _speed_cb(val: float) -> None:
            if prefs is not None:
                prefs.text_speed = 0.0 if val >= 0.99 else 20.0 + (max(0.0, val) / 0.99) * 180.0
                self._apply_and_save(apply=True)

        _add_slider(5, "Text Speed", speed_norm, _speed_cb)

        raw_auto = getattr(prefs, "auto_forward_time", 3.0) if prefs else 3.0

        def _auto_cb(val: float) -> None:
            if prefs is not None:
                prefs.auto_forward_time = 1.0 + val * 9.0
                self._apply_and_save()

        _add_slider(6, "Auto Forward", (raw_auto - 1.0) / 9.0, _auto_cb)

        self.buttons.append(
            Button(self.srect(100.0, 520.0, 140.0, 40.0), "Back", action=_hide_screen_cb(self))
        )
        self.labels.append(
            Label(
                "Options",
                self.sx(680.0),
                self.sy(112.0),
                color=_TEXT_COLOR,
                font_size=scale_font_size(18, self.viewport_height),
            )
        )

        def _toggle_fs() -> None:
            if self.session is not None and hasattr(self.session, "request_fullscreen"):
                self.session.request_fullscreen()
            elif prefs is not None:
                prefs.fullscreen = not bool(getattr(prefs, "fullscreen", False))
                self._apply_and_save()
            self.rebuild_layout()

        def _toggle_bool(attr: str, default: bool) -> Callable[[], None]:
            def _cb() -> None:
                if prefs is not None:
                    setattr(prefs, attr, not bool(getattr(prefs, attr, default)))
                    self._apply_and_save()
                self.rebuild_layout()

            return _cb

        cur_locale = str(getattr(prefs, "locale", "en")) if prefs else "en"
        avail = (
            list(self.session.available_locales())
            if self.session is not None and hasattr(self.session, "available_locales")
            else []
        )
        avail_locales = avail or ["en"]

        def _cycle_locale() -> None:
            if prefs is None:
                return
            next_loc = (
                avail_locales[(avail_locales.index(cur_locale) + 1) % len(avail_locales)]
                if cur_locale in avail_locales
                else avail_locales[0]
            )
            if self.session is not None and hasattr(self.session, "set_locale"):
                self.session.set_locale(next_loc)
            else:
                prefs.locale = next_loc
                self._apply_and_save()
            self.rebuild_layout()

        toggles: list[tuple[str, Callable[[], None]]] = [
            (
                f"Fullscreen: {'[ ON ]' if (prefs and getattr(prefs, 'fullscreen', False)) else '[ OFF ]'}",
                _toggle_fs,
            ),
            (
                f"Skip Unseen: {'[ ON ]' if (prefs and getattr(prefs, 'skip_unseen', False)) else '[ OFF ]'}",
                _toggle_bool("skip_unseen", False),
            ),
            (
                f"Autosave: {'[ ON ]' if (getattr(prefs, 'autosave_enabled', True) if prefs else True) else '[ OFF ]'}",
                _toggle_bool("autosave_enabled", True),
            ),
            (f"Language: {cur_locale.upper()}", _cycle_locale),
        ]
        for idx, (lbl, cb) in enumerate(toggles):
            self.buttons.append(
                Button(self.srect(680.0, 146.0 + idx * 46.0, 220.0, 36.0), lbl, action=cb)
            )
        self._restore_focus_highlight()

    def on_exit(self, session: GameSessionProtocol) -> None:
        """Handle preferences screen exit and persist changes to disk."""
        super().on_exit(session)
        if hasattr(session, "save_preferences") and callable(session.save_preferences):
            session.save_preferences()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render preferences screen controls, labels, and sliders."""
        super().draw(backend, width, height)
        backend.draw_rect(0, 0, width, height, _BG_COLOR)
        backend.draw_text(
            self.sx(100.0),
            self.sy(40.0),
            "Preferences",
            color=_TEXT_COLOR,
            font_size=scale_font_size(28, self.viewport_height),
            anchor_x=TextAnchor.LEFT,
            anchor_y=TextAnchor.TOP,
        )
        for lbl in self.labels:
            lbl.draw(backend)
        for s in self.sliders:
            s.draw(backend, bar_color=_BUTTON_FILL, fill_color=_PRIMARY_COLOR)
        _draw_std_buttons(self, backend)


class HistoryScreen(Screen):
    """Backlog / History screen displaying past dialogue and narration."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__("history", viewport_width=viewport_width, viewport_height=viewport_height)
        self.session: GameSessionProtocol | None = None
        self.scroll_offset: int = 0
        self._last_built_scroll_offset: int | None = None
        self._last_built_entry_count: int | None = None
        self._last_built_viewport: tuple[int, int] | None = None
        self._rebuild_buttons()

    def on_enter(self, session: GameSessionProtocol) -> None:
        """Handle history screen entry, resetting scroll offset."""
        self.scroll_offset = 0
        super().on_enter(session)

    def rebuild_layout(self) -> None:
        """Rebuild history scroll buttons and voice replay triggers."""
        self._rebuild_buttons()

    def replay_voice(self, voice: str) -> None:
        """Replay recorded voice audio for a backlog entry."""
        if not voice or self.session is None:
            return
        if hasattr(self.session, "play_voice") and callable(self.session.play_voice):
            self.session.play_voice(voice)
        elif hasattr(self.session, "play_audio"):
            self.session.play_audio("voice", voice)
        else:
            audio = getattr(self.session, "audio", None) or getattr(
                getattr(self.session, "director", None), "audio", None
            )
            if audio is not None and hasattr(audio, "play") and callable(audio.play):
                audio.play("voice", str(voice), loop=False)

    def _visible_entries(self) -> tuple[list[Any], list[Any]]:
        backlog = getattr(self.session, "backlog", None) if self.session is not None else None
        entries = backlog.entries if backlog else []
        end_idx = len(entries) - self.scroll_offset
        return entries, entries[max(0, end_idx - 7) : end_idx]

    def _rebuild_buttons(self) -> None:
        self.buttons = [
            Button(self.srect(1100.0, 110.0, 100.0, 40.0), "^ Up", action=self.scroll_up),
            Button(self.srect(1100.0, 170.0, 100.0, 40.0), "v Down", action=self.scroll_down),
            Button(self.srect(100.0, 620.0, 140.0, 40.0), "Back", action=_hide_screen_cb(self)),
        ]
        entries, displayed = self._visible_entries()
        self._last_built_scroll_offset = self.scroll_offset
        self._last_built_entry_count = len(entries)
        self._last_built_viewport = (self.viewport_width, self.viewport_height)

        for idx, entry in enumerate(displayed):
            voice = getattr(entry, "voice", None)
            if voice:
                vstr = str(voice)
                self.buttons.append(
                    Button(
                        self.srect(60.0, 106.0 + idx * 65.0, 32.0, 28.0),
                        "[>]",
                        action=lambda v=vstr: self.replay_voice(v),
                        voice=vstr,
                    )
                )
        self._restore_focus_highlight()

    def scroll_up(self) -> None:
        """Scroll backward toward older dialogue entries."""
        if self.session is None:
            return
        backlog = getattr(self.session, "backlog", None)
        if self.scroll_offset + 7 < (len(backlog.entries) if backlog else 0):
            self.scroll_offset += 1
            self._rebuild_buttons()

    def scroll_down(self) -> None:
        """Scroll forward toward newer dialogue entries."""
        if self.session is not None and self.scroll_offset > 0:
            self.scroll_offset -= 1
            self._rebuild_buttons()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render dialogue history lines, speaker labels, and navigation buttons."""
        super().draw(backend, width, height)
        entries, displayed = self._visible_entries()
        if self.session is not None and (
            not self.buttons
            or self._last_built_scroll_offset != self.scroll_offset
            or self._last_built_entry_count != len(entries)
            or self._last_built_viewport != (self.viewport_width, self.viewport_height)
        ):
            self._rebuild_buttons()

        backend.draw_rect(0, 0, width, height, _BG_COLOR)
        title_x = self.sx(100.0)
        entry_fs = scale_font_size(14, self.viewport_height)
        backend.draw_text(
            title_x,
            self.sy(40.0),
            "Dialogue History",
            color=_TEXT_COLOR,
            font_size=scale_font_size(28, self.viewport_height),
            anchor_x=TextAnchor.LEFT,
            anchor_y=TextAnchor.TOP,
        )

        if not entries:
            backend.draw_text(
                title_x,
                self.sy(120.0),
                "No dialogue recorded yet.",
                color=_MUTED_TEXT_COLOR,
                font_size=scale_font_size(16, self.viewport_height),
            )
            _draw_std_buttons(self, backend)
            return

        curr_y, step_y, max_y = self.sy(110.0), self.sy(65.0), self.sy(600.0)
        max_w, line_h = self.sx(960.0), float(entry_fs) * 1.35
        voice_btns = [b for b in self.buttons if getattr(b, "voice", None)]
        v_idx = 0

        for entry in displayed:
            if curr_y + line_h > max_y:
                break
            if getattr(entry, "voice", None) and v_idx < len(voice_btns):
                voice_btns[v_idx].rect = Rect(
                    self.sx(60.0), curr_y - self.sy(4.0), self.sx(32.0), self.sy(28.0)
                )
                v_idx += 1
            plain_text = parse_text_tags(entry.text).plain_text
            text_x, text_col, avail_w = title_x, _MUTED_TEXT_COLOR, max_w
            if entry.speaker:
                emo = getattr(entry, "emotion", None)
                spk_text = f"{entry.speaker} ({emo})" if emo else entry.speaker
                spk_w = backend.measure_text(spk_text, font_size=entry_fs, bold=True)[0] or len(
                    spk_text
                ) * 9.0 * (self.viewport_width / 1280.0)
                col_w = backend.measure_text(": ", font_size=entry_fs)[0] or 12.0 * (
                    self.viewport_width / 1280.0
                )
                backend.draw_text(
                    title_x, curr_y, spk_text, color=_ACCENT_COLOR, font_size=entry_fs, bold=True
                )
                backend.draw_text(
                    title_x + spk_w, curr_y, ": ", color=_ACCENT_COLOR, font_size=entry_fs
                )
                text_x, text_col, avail_w = (
                    title_x + spk_w + col_w,
                    _TEXT_COLOR,
                    max(100.0, max_w - spk_w - col_w),
                )

            wrapped = get_wrapped_lines(
                plain_text, avail_w, backend.measure_text, font_size=entry_fs
            )
            lines = [w[0] if isinstance(w, tuple) else w for w in wrapped] or [plain_text]
            for line_idx, line_str in enumerate(lines[:3]):
                backend.draw_text(
                    text_x, curr_y + line_idx * line_h, line_str, color=text_col, font_size=entry_fs
                )
            curr_y += max(step_y, min(len(lines), 3) * line_h + self.sy(15.0))

        for unused_btn in voice_btns[v_idx:]:
            if unused_btn in self.buttons:
                self.buttons.remove(unused_btn)
        _draw_std_buttons(self, backend)


class ConfirmModalScreen(Screen):
    """Reusable confirmation modal for destructive actions (quit, main menu, overwrite, delete)."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__("confirm", viewport_width=viewport_width, viewport_height=viewport_height)
        self.message: str = "Are you sure?"
        self._on_confirm: Callable[[], None] | None = None
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def configure(self, message: str, on_confirm: Callable[[], None]) -> None:
        """Set modal prompt message and confirmation callback."""
        self.message = message
        self._on_confirm = on_confirm
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        def _confirm() -> None:
            cb = self._on_confirm
            if self.session is not None and self.session.screens is not None:
                self.session.screens.hide(self.session)
            if cb is not None:
                cb()

        self.buttons = [
            Button(self.srect(466.0, 402.0, 160.0, 44.0), "Confirm", action=_confirm),
            Button(self.srect(654.0, 402.0, 160.0, 44.0), "Cancel", action=_hide_screen_cb(self)),
        ]

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        super().draw(backend, width, height)
        backend.draw_rect(0, 0, width, height, Color.from_bytes(0, 0, 0, 175))
        box = self.srect(380.0, 250.0, 520.0, 220.0)
        backend.draw_rect(
            box.x,
            box.y,
            box.width,
            box.height,
            Color.from_bytes(24, 28, 38, 248),
            border_color=_ACCENT_COLOR,
            border_width=2.0,
        )
        backend.draw_text(
            self.viewport_width / 2.0,
            box.y + self.sy(54.0),
            self.message,
            color=_TEXT_COLOR,
            font_size=scale_font_size(_FONT_SIZE, self.viewport_height),
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.TOP,
        )
        _draw_std_buttons(self, backend)


class ExtrasScreen(Screen):
    """Extras hub screen: CG Gallery, Music Room, Scene Replay, and Achievements."""

    TABS: tuple[tuple[str, str], ...] = (
        ("gallery", "CG Gallery"),
        ("music", "Music Room"),
        ("scenes", "Scene Replay"),
        ("achievements", "Achievements"),
    )

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__("extras", viewport_width=viewport_width, viewport_height=viewport_height)
        self.session: GameSessionProtocol | None = None
        self.current_tab: str = "gallery"
        self.preview_cg: str | None = None
        self.rebuild_layout()

    def _get_unlocks(self) -> Any:
        return getattr(self.session, "unlocks", None) if self.session is not None else None

    def _build_grid_buttons(
        self,
        items: list[str],
        cols: int,
        label_fn: Callable[[str], str],
        action_fn: Callable[[str], Callable[[], None]],
    ) -> None:
        for i, item_id in enumerate(items[:12]):
            rect = self.srect(120.0 + (i % cols) * 264.0, 180.0 + (i // cols) * 68.0, 240.0, 52.0)
            self.buttons.append(Button(rect, label_fn(item_id), action=action_fn(item_id)))

    def rebuild_layout(self) -> None:
        self.buttons = []
        self.sliders = []
        if self.preview_cg is not None:

            def _close_preview() -> None:
                self.preview_cg = None
                self.rebuild_layout()

            self.buttons.append(
                Button(self.srect(1120.0, 650.0, 130.0, 44.0), "Close", action=_close_preview)
            )
            return

        for idx, (t_key, t_label) in enumerate(self.TABS):

            def _sel(k: str = t_key) -> None:
                self.current_tab = k
                self.rebuild_layout()

            self.buttons.append(
                Button(
                    self.srect(216.0 + idx * 216.0, 110.0, 200.0, 40.0),
                    f"[{t_label}]" if self.current_tab == t_key else t_label,
                    action=_sel,
                )
            )

        unlocks = self._get_unlocks()
        if unlocks is not None:
            if self.current_tab == "gallery":

                def _view_cg(cid: str) -> Callable[[], None]:
                    def _view() -> None:
                        self.preview_cg = cid
                        self.rebuild_layout()

                    return _view

                self._build_grid_buttons(list(unlocks.unlocked_cgs), 4, lambda c: c, _view_cg)
            elif self.current_tab == "music":

                def _play_track(tid: str) -> Callable[[], None]:
                    def _play() -> None:
                        audio = getattr(self.session, "audio", None) if self.session else None
                        if audio is not None:
                            audio.play("music", tid, loop=True)

                    return _play

                self._build_grid_buttons(
                    list(unlocks.unlocked_tracks), 3, lambda t: f"Play: {t}", _play_track
                )

                def _stop_music() -> None:
                    audio = getattr(self.session, "audio", None) if self.session else None
                    if audio is not None:
                        audio.stop("music")

                self.buttons.append(
                    Button(self.srect(240.0, 644.0, 160.0, 44.0), "Stop Music", action=_stop_music)
                )
            elif self.current_tab == "scenes":

                def _replay_scene(sid: str) -> Callable[[], None]:
                    def _replay() -> None:
                        if self.session is not None and hasattr(self.session, "replay_scene"):
                            self.session.replay_scene(sid)

                    return _replay

                self._build_grid_buttons(
                    list(unlocks.unlocked_scenes), 3, lambda s: s, _replay_scene
                )

        self.buttons.append(
            Button(self.srect(80.0, 644.0, 140.0, 44.0), "Back", action=_hide_screen_cb(self))
        )
        self._restore_focus_highlight()

    def on_enter(self, session: GameSessionProtocol) -> None:
        self.preview_cg = None
        super().on_enter(session)

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        super().draw(backend, width, height)
        backend.draw_rect(0, 0, width, height, _BG_COLOR)
        if self.preview_cg is not None:
            backend.draw_image(self.preview_cg, 0, 0, width, height)
            _draw_std_buttons(self, backend)
            return

        backend.draw_text(
            self.viewport_width / 2.0,
            self.sy(40.0),
            "Extras",
            color=_ACCENT_COLOR,
            font_size=scale_font_size(_TITLE_FONT_SIZE, self.viewport_height),
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.TOP,
        )
        unlocks = self._get_unlocks()
        fs16 = scale_font_size(_FONT_SIZE, self.viewport_height)
        empty_msg: str | None = None
        if self.current_tab == "achievements":
            achs = unlocks.achievements if unlocks is not None else ()
            if not achs:
                empty_msg = "No achievements unlocked yet."
            else:
                for i, ach_id in enumerate(achs[:12]):
                    backend.draw_text(
                        self.sx(140.0),
                        self.sy(190.0 + i * 36.0),
                        f"[Unlocked] {ach_id}",
                        color=_TEXT_COLOR,
                        font_size=fs16,
                    )
        elif unlocks is not None:
            tab_empty = {
                "gallery": (unlocks.unlocked_cgs, "No CGs unlocked yet."),
                "music": (unlocks.unlocked_tracks, "No music tracks unlocked yet."),
                "scenes": (unlocks.unlocked_scenes, "No scenes unlocked yet."),
            }
            pair = tab_empty.get(self.current_tab)
            if pair is not None and not pair[0]:
                empty_msg = pair[1]

        if empty_msg is not None:
            backend.draw_text(
                self.viewport_width / 2.0,
                self.sy(240.0),
                empty_msg,
                color=_MUTED_TEXT_COLOR,
                font_size=fs16,
                anchor_x=TextAnchor.CENTER,
                anchor_y=TextAnchor.TOP,
            )
        _draw_std_buttons(self, backend)
