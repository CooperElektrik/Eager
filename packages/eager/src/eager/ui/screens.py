"""Immediate-mode UI widgets, screen manager, and built-in visual novel menus."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar

from eager.backends.types import UIDrawBackend
from eager.core.layout import scale_font_size
from eager.core.text import get_wrapped_lines, parse_text_tags
from eager.core.types import Color, Rect
from eager.ui.components import TextAnchor, _ViewportBox
from eager.ui.layout import UINode, VBox, WidgetAdapter
from eager.ui.theme import DEFAULT_THEME, ThemeSpec

logger = logging.getLogger(__name__)

__all__ = [
    "Button",
    "ConfirmModalScreen",
    "ExtrasScreen",
    "GameMenuScreen",
    "Grid",
    "HistoryScreen",
    "Label",
    "PreferencesScreen",
    "SaveLoadScreen",
    "SaveSlotButton",
    "Screen",
    "ScreenManager",
    "Slider",
    "TitleScreen",
]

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
_SLOT_LINE_STYLES: tuple[tuple[float, float, int], ...] = (
    (1.0, 1.0, 10),
    (0.75, 13.0 / 16.0, 10),
    (0.88, 14.0 / 16.0, 11),
)


def _rect_has(r: Rect, x: float, y: float) -> bool:
    return r.x <= x <= r.x + r.width and r.y <= y <= r.y + r.height


# ── Widgets ──────────────────────────────────────────────────────────────────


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
        return _rect_has(self.rect, x, y)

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

    def _draw_lines(
        self,
        backend: UIDrawBackend,
        lines: list[str],
        tx: float,
        anchor_x: str,
        text_color: Color,
        font_size: int,
        *,
        styled: bool = False,
    ) -> None:
        line_spacing = font_size * 1.35
        start_y = (
            self.rect.y + (self.rect.height - len(lines) * line_spacing) / 2.0 + (font_size * 0.4)
        )
        for idx, line in enumerate(lines):
            if styled:
                c_scale, f_scale, min_fs = _SLOT_LINE_STYLES[min(idx, len(_SLOT_LINE_STYLES) - 1)]
                col = (
                    text_color
                    if c_scale == 1.0
                    else Color(
                        text_color.r * c_scale,
                        text_color.g * c_scale,
                        text_color.b * c_scale,
                        text_color.a,
                    )
                )
                fs = font_size if f_scale == 1.0 else max(min_fs, round(font_size * f_scale))
            else:
                col, fs = text_color, font_size
            backend.draw_text(
                tx,
                start_y + idx * line_spacing,
                line,
                color=col,
                font_size=fs,
                anchor_x=anchor_x,
                anchor_y=TextAnchor.MIDDLE,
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
        self._draw_lines(backend, lines, tx, TextAnchor.CENTER, text_color, font_size)


@dataclass
class SaveSlotButton(Button):
    """Specialized button for displaying save/load slot cards with metadata formatting."""

    thumbnail: str | None = None
    thumbnail_path: Any | None = None

    def draw(
        self,
        backend: UIDrawBackend,
        fill_color: Color,
        hover_color: Color,
        border_color: Color,
        text_color: Color,
        font_size: int = 16,
    ) -> None:
        lines = self.text.split("\n")
        if len(lines) <= 1:
            super().draw(
                backend, fill_color, hover_color, border_color, text_color, font_size=font_size
            )
            return
        self._draw_bg(backend, fill_color, hover_color, border_color)
        pad = max(8.0, 10.0 * (font_size / 16.0))
        tx = self.rect.x + max(12.0, 16.0 * (font_size / 16.0))
        if self.thumbnail is not None:
            thumb_h = max(16.0, self.rect.height - pad * 2)
            thumb_w = min(self.rect.width * 0.36, thumb_h * (16.0 / 9.0))
            resolver = getattr(backend, "asset_resolver", None)
            if (
                self.thumbnail_path is not None
                and resolver is not None
                and hasattr(resolver, "register_external_asset")
            ):
                resolver.register_external_asset(self.thumbnail, self.thumbnail_path)
            backend.draw_image(
                self.thumbnail, self.rect.x + pad, self.rect.y + pad, thumb_w, thumb_h
            )
            tx = self.rect.x + pad + thumb_w + pad
        self._draw_lines(backend, lines, tx, TextAnchor.LEFT, text_color, font_size, styled=True)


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
    value: float
    on_change: Callable[[float], None] | None = None

    def hit_test(self, x: float, y: float) -> bool:
        return _rect_has(self.rect, x, y)

    def handle_click(self, x: float, y: float) -> None:
        if self.rect.width <= 0:
            return
        self.value = max(0.0, min(1.0, (x - self.rect.x) / self.rect.width))
        if self.on_change:
            self.on_change(self.value)

    def draw(
        self,
        backend: UIDrawBackend,
        bar_color: Color,
        fill_color: Color,
        *,
        focused: bool = False,
        focus_color: Color | None = None,
        thumb_color: Color | None = None,
    ) -> None:
        border_col = (
            (focus_color or _ACCENT_COLOR) if focused else Color(1.0, 1.0, 1.0, 0.16)
        )
        backend.draw_rect(
            self.rect.x,
            self.rect.y,
            self.rect.width,
            self.rect.height,
            bar_color,
            border_color=border_col,
            border_width=2.0 if focused else 1.0,
        )
        backend.draw_rect(
            self.rect.x, self.rect.y, self.rect.width * self.value, self.rect.height, fill_color
        )
        knob_w, knob_h = max(8.0, self.rect.height * 0.45), self.rect.height + 4.0
        knob_x = max(
            self.rect.x,
            min(
                self.rect.x + self.rect.width - knob_w,
                self.rect.x + self.rect.width * self.value - knob_w / 2.0,
            ),
        )
        backend.draw_rect(
            knob_x,
            self.rect.y - 2.0,
            knob_w,
            knob_h,
            thumb_color or Color(0.95, 0.96, 0.98, 1.0),
            border_color=border_col,
            border_width=1.0,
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
        avail_w = self.rect.width - 2 * self.padding - (self.cols - 1) * self.spacing_x
        avail_h = self.rect.height - 2 * self.padding - (self.rows - 1) * self.spacing_y
        cell_w = max(0.0, avail_w / self.cols) if self.cols > 0 else 0.0
        cell_h = max(0.0, avail_h / self.rows) if self.rows > 0 else 0.0
        return Rect(
            self.rect.x + self.padding + col * (cell_w + self.spacing_x),
            self.rect.y + self.padding + row * (cell_h + self.spacing_y),
            cell_w,
            cell_h,
        )

    def cell_rect_by_index(self, index: int) -> Rect:
        return self.cell_rect(index // self.cols if self.cols > 0 else 0, index % self.cols if self.cols > 0 else 0)


# ── Screen Base & Manager ────────────────────────────────────────────────────


class Screen(_ViewportBox):
    """Base class for visual novel modal/full-screen UI menus."""

    def __init__(self, name: str, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__(viewport_width, viewport_height)
        self.name: str = name
        self.session: Any = None
        self.buttons: list[Button] = []
        self.sliders: list[Slider] = []
        self.labels: list[Label] = []
        self.visible: bool = False
        self.dismissible: bool = True
        self.theme: ThemeSpec = DEFAULT_THEME
        self.root_node: UINode | None = None
        self._focused_button_index: int = -1
        self._focused_slider_index: int = -1
        self._dragging_slider: Slider | None = None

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

    def draw_std_buttons(self, backend: UIDrawBackend) -> None:
        self.draw_buttons(
            backend,
            _BUTTON_FILL,
            _BUTTON_HOVER,
            _BUTTON_BORDER,
            _BUTTON_TEXT,
            font_size=self.sfont(_FONT_SIZE),
        )

    def draw_header(
        self,
        backend: UIDrawBackend,
        width: int,
        height: int,
        title: str,
        *,
        bg: Color = _BG_COLOR,
        title_x: float = 100.0,
        title_y: float = 40.0,
        title_size: int = 28,
        title_color: Color = _TEXT_COLOR,
        center: bool = False,
    ) -> Rect:
        Screen.draw(self, backend, width, height)
        rect = self._content_rect()
        backend.draw_rect(rect.x, rect.y, rect.width, rect.height, bg)
        backend.draw_text(
            rect.x + rect.width / 2.0 if center else self.px(title_x),
            self.py(title_y),
            title,
            color=title_color,
            font_size=scale_font_size(title_size, max(1, round(rect.height))),
            anchor_x=TextAnchor.CENTER if center else TextAnchor.LEFT,
            anchor_y=TextAnchor.TOP,
        )
        return rect

    def add_column(
        self,
        items: list[tuple[str, Callable[[], None]]],
        *,
        x: float,
        y0: float,
        step_y: float,
        w: float,
        h: float,
    ) -> None:
        self.buttons.extend(
            Button(self.srect(x, y0 + i * step_y, w, h), label, action=cb)
            for i, (label, cb) in enumerate(items)
        )

    def add_tabs(
        self,
        tabs: tuple[tuple[str, str], ...],
        current_tab: str,
        on_select: Callable[[str], None],
        *,
        x0: float,
        y: float,
        step_x: float,
        w: float,
        h: float,
    ) -> None:
        self.buttons.extend(
            Button(
                self.srect(x0 + i * step_x, y, w, h),
                f"[{label}]" if current_tab == key else label,
                action=lambda k=key: on_select(k),
            )
            for i, (key, label) in enumerate(tabs)
        )

    def add_pager(
        self,
        on_page: Callable[[int], None],
        *,
        prev_x: float,
        next_x: float,
        y: float,
        w: float = 100.0,
        h: float = 40.0,
    ) -> None:
        self.buttons.append(Button(self.srect(prev_x, y, w, h), "< Prev", action=lambda: on_page(-1)))
        self.buttons.append(Button(self.srect(next_x, y, w, h), "Next >", action=lambda: on_page(1)))

    def _restore_focus_highlight(self) -> None:
        if (
            0 <= self._focused_button_index < len(self.buttons)
            and self.buttons[self._focused_button_index].enabled
        ):
            for i, b in enumerate(self.buttons):
                b.hovered = i == self._focused_button_index
        elif self._focused_button_index >= len(self.buttons):
            self._focused_button_index = -1

    def set_viewport(self, width: int, height: int, *, bounds: Rect | None = None) -> None:
        if self.viewport_width != width or self.viewport_height != height or self._bounds != bounds:
            super().set_viewport(width, height, bounds=bounds)
            self.rebuild_layout()

    def rebuild_layout(self) -> None:
        """Recompute layout/geometry of widgets based on current viewport dimensions."""

    def on_enter(self, session: Any) -> None:
        self.visible = True
        self.session = session
        ov = getattr(session, "overlay", None)
        if ov is not None and hasattr(ov, "width") and hasattr(ov, "height"):
            self.viewport_width, self.viewport_height = ov.width, ov.height
            self._bounds = getattr(ov, "_bounds", None)
        self.rebuild_layout()

    def on_exit(self, session: Any) -> None:
        self.visible = False

    def on_cancel(self, session: Any = None) -> bool:
        return False

    def update(self, dt: float, session: Any = None) -> None:
        """Advance per-frame animations or timers while this screen is active."""

    def handle_mouse_move(self, x: float, y: float) -> bool:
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
        for b in self.buttons:
            if b.enabled and b.hit_test(x, y):
                if b.action:
                    b.action()
                return True
        for idx, s in enumerate(self.sliders):
            if s.hit_test(x, y):
                self._dragging_slider, self._focused_slider_index, self._focused_button_index = (
                    s,
                    idx,
                    -1,
                )
                s.handle_click(x, y)
                return True
        self._dragging_slider = None
        return False

    def handle_mouse_release(self, x: float, y: float) -> bool:
        if getattr(self, "_dragging_slider", None) is not None:
            self._dragging_slider = None
            return True
        return False

    def handle_key(self, key_name: str, session: Any = None) -> bool:
        k = key_name.strip().lower()
        enabled_buttons = [i for i, b in enumerate(self.buttons) if b.enabled]

        if k in ("left", "nav_left", "right", "nav_right") and self.sliders:
            s_idx = self._focused_slider_index
            if s_idx < 0 and not enabled_buttons:
                s_idx = self._focused_slider_index = 0
            if 0 <= s_idx < len(self.sliders):
                sl = self.sliders[s_idx]
                sl.value = max(0.0, min(1.0, sl.value + (-0.05 if k in ("left", "nav_left") else 0.05)))
                if sl.on_change:
                    sl.on_change(sl.value)
                return True

        focus_items: list[tuple[str, int]] = [
            *[("button", i) for i in enabled_buttons],
            *[("slider", i) for i in range(len(self.sliders))],
        ]
        current_focus: tuple[str, int] | None = (
            ("slider", self._focused_slider_index)
            if 0 <= self._focused_slider_index < len(self.sliders)
            else (("button", self._focused_button_index) if self._focused_button_index in enabled_buttons else None)
        )

        if k in ("up", "nav_up", "left", "nav_left", "shift+tab", "down", "nav_down", "right", "nav_right", "tab"):
            if not focus_items:
                return False
            step = -1 if k in ("up", "nav_up", "left", "nav_left", "shift+tab") else 1
            target = (
                focus_items[(focus_items.index(current_focus) + step) % len(focus_items)]
                if current_focus in focus_items
                else focus_items[-1 if step < 0 else 0]
            )
            is_btn = target[0] == "button"
            self._focused_button_index = target[1] if is_btn else -1
            self._focused_slider_index = -1 if is_btn else target[1]
            for i, b in enumerate(self.buttons):
                b.hovered = is_btn and i == target[1]
            return True

        if k in ("enter", "return", "space", "confirm"):
            if 0 <= self._focused_button_index < len(self.buttons):
                btn = self.buttons[self._focused_button_index]
                if btn.enabled and btn.action:
                    btn.action()
                    return True
            return False

        for keys, attr in ((("pageup", "scroll_up"), "scroll_up"), (("pagedown", "scroll_down"), "scroll_down")):
            if k in keys and callable(fn := getattr(self, attr, None)):
                fn()
                return True
        return False

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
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
        for key, val in (("hover", hover), ("click", click), ("back", back)):
            if val is not None:
                self.ui_sounds[key] = val

    def _play_ui_sound(self, kind: str, session: Any = None) -> None:
        asset_id = self.ui_sounds.get(kind)
        if not asset_id:
            return
        sess = session or getattr(self.active_screen, "session", None)
        audio = getattr(sess, "audio", None) if sess is not None else None
        if audio is not None and hasattr(audio, "play"):
            audio.play("ui", asset_id, loop=False)

    def set_viewport(self, width: int, height: int, *, bounds: Rect | None = None) -> None:
        self.viewport_width, self.viewport_height, self._bounds = width, height, bounds
        for screen in self.screens.values():
            screen.set_viewport(width, height, bounds=bounds)

    def register(self, screen: Screen) -> None:
        self.screens[screen.name] = screen
        screen.set_viewport(self.viewport_width, self.viewport_height, bounds=self._bounds)

    @property
    def is_active(self) -> bool:
        return self.active_screen is not None and self.active_screen.visible

    @property
    def _active(self) -> Screen | None:
        return self.active_screen if self.is_active else None

    def _activate(self, screen: Screen, session: Any) -> None:
        self.active_screen = screen
        screen.set_viewport(self.viewport_width, self.viewport_height, bounds=self._bounds)
        screen.on_enter(session)

    def show(self, name: str, session: Any) -> bool:
        if name not in self.screens:
            logger.warning("Requested unknown screen %r", name)
            return False
        logger.debug("Showing screen %r", name)
        if self.active_screen is not None:
            if self.active_screen.name != name:
                self._history_stack.append(self.active_screen.name)
            self.active_screen.on_exit(session)
        self._activate(self.screens[name], session)
        self._transition_timer = self.transition_duration
        return True

    def hide(self, session: Any) -> None:
        if self.active_screen is None:
            return
        logger.debug("Hiding screen %r", self.active_screen.name)
        self._play_ui_sound("back", session)
        self.active_screen.on_exit(session)
        if (
            self._history_stack
            and (prev := self.screens.get(self._history_stack.pop())) is not None
        ):
            self._activate(prev, session)
            return
        self.active_screen = None

    def hide_all(self, session: Any) -> None:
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

    def cancel(self, session: Any = None) -> bool:
        if not (s := self._active):
            return False
        if callable(on_cancel := getattr(s, "on_cancel", None)) and on_cancel(session):
            return True
        if not getattr(s, "dismissible", True):
            return True
        self.hide(session)
        return True

    def handle_key(self, key_name: str, session: Any = None) -> bool:
        if not (s := self._active):
            return False
        return (
            self.cancel(session)
            if key_name.lower() in ("escape", "cancel")
            else s.handle_key(key_name, session)
        )

    def update(self, dt: float, session: Any = None) -> None:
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


# ── Built-in Screens ─────────────────────────────────────────────────────────


def _prompt_confirm(session: Any, message: str, on_confirm: Callable[[], None]) -> None:
    screens = session.screens if session is not None else None
    confirm_scr = screens.screens.get("confirm") if screens is not None else None
    if confirm_scr is not None and screens is not None:
        confirm_scr.configure(message, on_confirm)
        screens.show("confirm", session)
    else:
        on_confirm()


def _quit_action(session: Any) -> None:
    def _do_quit() -> None:
        if session is not None:
            from eager.core.events import InputAction

            session.handle_input(InputAction.QUIT)

    _prompt_confirm(session, "Quit the game?", _do_quit)


def _show_screen_cb(screen: Screen, name: str) -> Callable[[], None]:
    return lambda: (
        screen.session.screens.show(name, screen.session)
        if screen.session is not None and screen.session.screens is not None
        else None
    )


def _hide_screen_cb(screen: Screen) -> Callable[[], None]:
    return lambda: (
        screen.session.screens.hide(screen.session)
        if screen.session is not None and screen.session.screens is not None
        else None
    )


class TitleScreen(Screen):
    """Main menu screen (Start Game, Load Game, Preferences, Extras, Quit)."""

    def __init__(
        self, title: str = "Eager Visual Novel", viewport_width: int = 1280, viewport_height: int = 720
    ) -> None:
        self.title = title
        super().__init__("title", viewport_width=viewport_width, viewport_height=viewport_height)
        self.dismissible = False
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        def start_game() -> None:
            s = self.session
            if s is None:
                return
            if s.screens is not None:
                s.screens.hide_all(s)
            s.mode = "game"
            if s.is_finished or s.has_started:
                s.restart_story()
            else:
                s.advance()

        self.buttons.clear()
        items = [
            ("Start Game", start_game),
            ("Load Game", _show_screen_cb(self, "load")),
            ("Preferences", _show_screen_cb(self, "preferences")),
            ("Extras", _show_screen_cb(self, "extras")),
            ("Quit", lambda: _quit_action(self.session)),
        ]
        bw, bh, gap = self.sx(300.0), self.sy(48.0), self.sy(12.0)
        self.buttons = [Button(Rect(0.0, 0.0, bw, bh), label, cb) for label, cb in items]
        vbox = VBox(
            [WidgetAdapter(b, width=bw, height=bh) for b in self.buttons],
            gap=gap,
            align="center",
        )
        vbox.layout(Rect(self.px(490.0), self.py(280.0), bw, len(items) * bh + (len(items) - 1) * gap))
        self.root_node = vbox

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        self.draw_header(
            backend,
            width,
            height,
            self.title,
            title_y=160.0,
            title_size=_TITLE_FONT_SIZE,
            title_color=_ACCENT_COLOR,
            center=True,
        )
        self.draw_std_buttons(backend)


class GameMenuScreen(Screen):
    """In-game pause and navigation menu."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__("game_menu", viewport_width=viewport_width, viewport_height=viewport_height)
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        def return_to_title() -> None:
            _prompt_confirm(
                self.session,
                "Return to Main Menu? Unsaved progress will be lost.",
                lambda: self.session.return_to_title() if self.session is not None else None,
            )

        self.buttons.clear()
        items = [
            ("Resume", _hide_screen_cb(self)),
            ("Save Game", _show_screen_cb(self, "save")),
            ("Load Game", _show_screen_cb(self, "load")),
            ("Dialogue History", _show_screen_cb(self, "history")),
            ("Preferences", _show_screen_cb(self, "preferences")),
            ("Main Menu", return_to_title),
            ("Quit Game", lambda: _quit_action(self.session)),
        ]
        bw, bh, gap = self.sx(300.0), self.sy(44.0), self.sy(8.0)
        self.buttons = [Button(Rect(0.0, 0.0, bw, bh), label, cb) for label, cb in items]
        vbox = VBox(
            [WidgetAdapter(b, width=bw, height=bh) for b in self.buttons],
            gap=gap,
            align="center",
        )
        vbox.layout(Rect(self.px(490.0), self.py(175.0), bw, len(items) * bh + (len(items) - 1) * gap))
        self.root_node = vbox

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        self.draw_header(
            backend,
            width,
            height,
            "Game Menu",
            bg=Color(0.04, 0.05, 0.08, 0.88),
            title_y=100.0,
            title_size=_TITLE_FONT_SIZE,
            title_color=_ACCENT_COLOR,
            center=True,
        )
        self.draw_std_buttons(backend)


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
        self.mode, self.current_tab, self.current_page, self.total_pages, self.delete_mode = (
            mode,
            "slots",
            0,
            5,
            False,
        )
        super().__init__(mode, viewport_width=viewport_width, viewport_height=viewport_height)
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
                    if callable(del_fn := getattr(self.session, "delete_save_slot", None)):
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
                if (screens := getattr(self.session, "screens", None)) is not None:
                    screens.hide_all(self.session)

        return slot_action

    def rebuild_layout(self) -> None:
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
        page_offset = self.current_page * count if self.current_tab == "slots" else 0

        for i in range(count):
            slot_num = page_offset + i + 1
            sname = f"{tag}_{slot_num}"
            meta = save_mgr.get_slot_metadata(sname) if save_mgr else None
            thumb_id: str | None = None
            thumb_path: Any | None = None
            if meta is not None and save_mgr is not None and hasattr(save_mgr, "thumbnail_path"):
                tp = save_mgr.thumbnail_path(sname)
                if tp.is_file():
                    thumb_id, thumb_path = f"__thumb_{sname}", tp
            self.buttons.append(
                SaveSlotButton(
                    grid.cell_rect_by_index(i),
                    self._format_slot_label(prefix, slot_num, meta),
                    action=self._make_slot_action(sname, meta is not None),
                    thumbnail=thumb_id,
                    thumbnail_path=thumb_path,
                )
            )

        def _select_tab(k: str) -> None:
            self.current_tab, self.current_page, self.delete_mode = k, 0, False
            self.rebuild_layout()

        self.add_tabs(
            self._TABS, self.current_tab, _select_tab, x0=220.0, y=65.0, step_x=142.0, w=130.0, h=32.0
        )
        if self.current_tab == "slots":

            def _page(delta: int) -> None:
                self.current_page = (self.current_page + delta) % self.total_pages
                self.rebuild_layout()

            self.add_pager(_page, prev_x=780.0, next_x=960.0, y=520.0)

        def toggle_delete() -> None:
            self.delete_mode = not self.delete_mode
            self.rebuild_layout()

        self.buttons.extend(
            (
                Button(
                    self.srect(380.0, 520.0, 140.0, 40.0),
                    "Delete: ON" if self.delete_mode else "Delete Slot",
                    action=toggle_delete,
                ),
                Button(self.srect(220.0, 520.0, 140.0, 40.0), "Back", action=_hide_screen_cb(self)),
            )
        )
        self._restore_focus_highlight()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        rect = self.draw_header(
            backend, width, height, "Save Game" if self.mode == "save" else "Load Game", title_x=220.0
        )
        if self.current_tab == "slots":
            backend.draw_text(
                self.px(920.0),
                self.py(540.0),
                f"{self.current_page + 1}/{self.total_pages}",
                color=_MUTED_TEXT_COLOR,
                font_size=scale_font_size(14, max(1, round(rect.height))),
                anchor_x=TextAnchor.CENTER,
                anchor_y=TextAnchor.MIDDLE,
            )
        self.draw_std_buttons(backend)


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
        super().__init__("preferences", viewport_width=viewport_width, viewport_height=viewport_height)
        self.rebuild_layout()

    def _apply_and_save(self, apply: bool = False) -> None:
        if self.session is None:
            return
        if apply:
            self.session.apply_preferences()
        self.session.save_preferences()

    def rebuild_layout(self) -> None:
        self.buttons.clear()
        self.sliders.clear()
        self.labels.clear()
        prefs = getattr(self.session, "preferences", None)
        vh = max(1, round(self._content_rect().height))
        fs16 = scale_font_size(16, vh)

        def _add_slider(idx: int, title: str, norm_val: float, cb: Callable[[float], None]) -> None:
            y = 110.0 + idx * 46.0
            self.labels.append(
                Label(title, self.px(100.0), self.py(y + 2.0), color=_TEXT_COLOR, font_size=fs16)
            )
            self.sliders.append(
                Slider(self.srect(280.0, y, 300.0, 22.0), value=max(0.0, min(1.0, norm_val)), on_change=cb)
            )

        for idx, (label_text, field_name, default) in enumerate(self._VOL_FIELDS):
            def _vol_cb(v: float, f: str = field_name) -> None:
                if prefs is not None:
                    setattr(prefs, f, v)
                    self._apply_and_save(apply=True)

            _add_slider(idx, label_text, getattr(prefs, field_name, default) if prefs else default, _vol_cb)

        raw_speed = getattr(prefs, "text_speed", 50.0) if prefs else 50.0
        speed_norm = 1.0 if raw_speed <= 0.0 else ((max(20.0, min(200.0, raw_speed)) - 20.0) / 180.0) * 0.99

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

        self.buttons.append(Button(self.srect(100.0, 520.0, 140.0, 40.0), "Back", action=_hide_screen_cb(self)))
        self.labels.append(
            Label("Options", self.px(680.0), self.py(112.0), color=_TEXT_COLOR, font_size=scale_font_size(18, vh))
        )

        def _toggle_fs() -> None:
            if self.session is not None:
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
        avail_locales = (list(self.session.available_locales()) if self.session is not None else []) or ["en"]

        def _cycle_locale() -> None:
            if prefs is None:
                return
            next_loc = (
                avail_locales[(avail_locales.index(cur_locale) + 1) % len(avail_locales)]
                if cur_locale in avail_locales
                else avail_locales[0]
            )
            if self.session is not None:
                self.session.set_locale(next_loc)
            else:
                prefs.locale = next_loc
                self._apply_and_save()
            self.rebuild_layout()

        def _on_off(attr: str, default: bool) -> str:
            return "[ ON ]" if (getattr(prefs, attr, default) if prefs else default) else "[ OFF ]"

        self.add_column(
            [
                (f"Fullscreen: {_on_off('fullscreen', False)}", _toggle_fs),
                (f"Skip Unseen: {_on_off('skip_unseen', False)}", _toggle_bool("skip_unseen", False)),
                (f"Autosave: {_on_off('autosave_enabled', True)}", _toggle_bool("autosave_enabled", True)),
                (f"Language: {cur_locale.upper()}", _cycle_locale),
            ],
            x=680.0,
            y0=146.0,
            step_y=46.0,
            w=220.0,
            h=36.0,
        )
        self._restore_focus_highlight()

    def on_exit(self, session: Any) -> None:
        super().on_exit(session)
        session.save_preferences()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        rect = self.draw_header(backend, width, height, "Preferences", title_x=100.0)
        for lbl in self.labels:
            lbl.draw(backend)
        val_fs = scale_font_size(14, max(1, round(rect.height)))
        for idx, s in enumerate(self.sliders):
            s.draw(
                backend,
                bar_color=_BUTTON_FILL,
                fill_color=_PRIMARY_COLOR,
                focused=(idx == self._focused_slider_index),
                focus_color=_ACCENT_COLOR,
            )
            val_text = (
                f"{round(s.value * 100)}%"
                if idx < 5
                else (
                    ("Instant" if s.value >= 0.99 else f"{round(20.0 + (s.value / 0.99) * 180.0)} cps")
                    if idx == 5
                    else f"{1.0 + s.value * 9.0:.1f}s"
                )
            )
            backend.draw_text(
                s.rect.x + s.rect.width + self.sx(14.0),
                s.rect.y + s.rect.height / 2.0,
                val_text,
                color=_MUTED_TEXT_COLOR,
                font_size=val_fs,
                anchor_x=TextAnchor.LEFT,
                anchor_y=TextAnchor.MIDDLE,
            )
        self.draw_std_buttons(backend)


class HistoryScreen(Screen):
    """Backlog / History screen displaying past dialogue and narration."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        self.scroll_offset: int = 0
        self._last_built_scroll_offset: int | None = None
        self._last_built_entry_count: int | None = None
        self._last_built_viewport: tuple[int, int] | None = None
        self._dragging_scrollbar: bool = False
        self._entry_rects: list[tuple[Rect, int]] = []
        super().__init__("history", viewport_width=viewport_width, viewport_height=viewport_height)
        self._rebuild_buttons()

    def on_enter(self, session: Any) -> None:
        self.scroll_offset = 0
        super().on_enter(session)

    def rebuild_layout(self) -> None:
        self._rebuild_buttons()

    def replay_voice(self, voice: str) -> None:
        if voice and self.session is not None:
            self.session.play_voice(voice)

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
            if voice := getattr(entry, "voice", None):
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
        if self.session is None:
            return
        backlog = getattr(self.session, "backlog", None)
        if self.scroll_offset + 7 < (len(backlog.entries) if backlog else 0):
            self.scroll_offset += 1
            self._rebuild_buttons()

    def scroll_down(self) -> None:
        if self.session is not None and self.scroll_offset > 0:
            self.scroll_offset -= 1
            self._rebuild_buttons()

    def _scrollbar_rect(self) -> Rect:
        return self.srect(1072.0, 110.0, 12.0, 490.0)

    def _set_scroll_from_y(self, y: float) -> None:
        backlog = getattr(self.session, "backlog", None) if self.session is not None else None
        max_offset = max(0, (len(backlog.entries) if backlog else 0) - 7)
        if max_offset <= 0:
            return
        track = self._scrollbar_rect()
        ratio = max(0.0, min(1.0, (y - track.y) / max(1.0, track.height)))
        if (new_offset := round((1.0 - ratio) * max_offset)) != self.scroll_offset:
            self.scroll_offset = new_offset
            self._rebuild_buttons()

    def handle_mouse_click(self, x: float, y: float) -> bool:
        if super().handle_mouse_click(x, y):
            return True
        if _rect_has(self._scrollbar_rect(), x, y):
            self._dragging_scrollbar = True
            self._set_scroll_from_y(y)
            return True
        for er, abs_idx in self._entry_rects:
            if (
                _rect_has(er, x, y)
                and callable(jump_fn := getattr(self.session, "rollback_to_backlog_index", None))
                and jump_fn(abs_idx)
            ):
                if (screens := getattr(self.session, "screens", None)) is not None:
                    screens.hide(self.session)
                return True
        return False

    def handle_mouse_move(self, x: float, y: float) -> bool:
        changed = super().handle_mouse_move(x, y)
        if self._dragging_scrollbar:
            self._set_scroll_from_y(y)
            return True
        return changed

    def handle_mouse_release(self, x: float, y: float) -> bool:
        if self._dragging_scrollbar:
            self._dragging_scrollbar = False
            return True
        return super().handle_mouse_release(x, y)

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        entries, displayed = self._visible_entries()
        if self.session is not None and (
            not self.buttons
            or self._last_built_scroll_offset != self.scroll_offset
            or self._last_built_entry_count != len(entries)
            or self._last_built_viewport != (self.viewport_width, self.viewport_height)
        ):
            self._rebuild_buttons()

        rect = self.draw_header(backend, width, height, "Dialogue History", title_x=100.0)
        vh = max(1, round(rect.height))
        title_x, entry_fs = self.px(100.0), scale_font_size(14, vh)
        if not entries:
            backend.draw_text(
                title_x, self.py(120.0), "No dialogue recorded yet.", color=_MUTED_TEXT_COLOR, font_size=scale_font_size(16, vh)
            )
            self.draw_std_buttons(backend)
            return

        curr_y, step_y, max_y = self.py(110.0), self.sy(65.0), self.py(600.0)
        max_w, line_h = self.sx(960.0), float(entry_fs) * 1.35
        voice_btns = [b for b in self.buttons if getattr(b, "voice", None)]
        v_idx = 0
        self._entry_rects.clear()
        start_abs_idx = max(0, len(entries) - self.scroll_offset - len(displayed))

        for disp_idx, entry in enumerate(displayed):
            if curr_y + line_h > max_y:
                break
            entry_top = curr_y
            if getattr(entry, "voice", None) and v_idx < len(voice_btns):
                voice_btns[v_idx].rect = Rect(self.px(60.0), curr_y - self.sy(4.0), self.sx(32.0), self.sy(28.0))
                v_idx += 1
            plain_text = parse_text_tags(entry.text).plain_text
            text_x, text_col, avail_w = title_x, _MUTED_TEXT_COLOR, max_w
            if entry.speaker:
                emo = getattr(entry, "emotion", None)
                spk_text = f"{entry.speaker} ({emo})" if emo else entry.speaker
                spk_w = backend.measure_text(spk_text, font_size=entry_fs, bold=True)[0] or len(spk_text) * 9.0 * (
                    rect.width / 1280.0
                )
                col_w = backend.measure_text(": ", font_size=entry_fs)[0] or 12.0 * (rect.width / 1280.0)
                backend.draw_text(title_x, curr_y, spk_text, color=_ACCENT_COLOR, font_size=entry_fs, bold=True)
                backend.draw_text(title_x + spk_w, curr_y, ": ", color=_ACCENT_COLOR, font_size=entry_fs)
                text_x, text_col, avail_w = title_x + spk_w + col_w, _TEXT_COLOR, max(100.0, max_w - spk_w - col_w)

            wrapped = get_wrapped_lines(plain_text, avail_w, backend.measure_text, font_size=entry_fs)
            lines = [w[0] if isinstance(w, tuple) else w for w in wrapped] or [plain_text]
            for line_idx, line_str in enumerate(lines[:3]):
                backend.draw_text(text_x, curr_y + line_idx * line_h, line_str, color=text_col, font_size=entry_fs)
            row_advance = max(step_y, min(len(lines), 3) * line_h + self.sy(15.0))
            self._entry_rects.append((Rect(title_x, entry_top, max_w, row_advance), start_abs_idx + disp_idx))
            curr_y += row_advance

        if len(entries) > 7:
            track = self._scrollbar_rect()
            backend.draw_rect(track.x, track.y, track.width, track.height, Color(1.0, 1.0, 1.0, 0.08))
            thumb_h = max(self.sy(28.0), track.height * (7.0 / len(entries)))
            ratio = 1.0 - (self.scroll_offset / max(1, len(entries) - 7))
            backend.draw_rect(track.x, track.y + (track.height - thumb_h) * ratio, track.width, thumb_h, _ACCENT_COLOR)

        for unused_btn in voice_btns[v_idx:]:
            unused_btn.enabled = unused_btn.hovered = False
        self.draw_std_buttons(backend)


class ConfirmModalScreen(Screen):
    """Reusable confirmation modal for destructive actions."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        self.message: str = "Are you sure?"
        self._on_confirm: Callable[[], None] | None = None
        super().__init__("confirm", viewport_width=viewport_width, viewport_height=viewport_height)
        self.rebuild_layout()

    def configure(self, message: str, on_confirm: Callable[[], None]) -> None:
        self.message, self._on_confirm = message, on_confirm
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
        rect = self._content_rect()
        backend.draw_rect(rect.x, rect.y, rect.width, rect.height, Color.from_bytes(0, 0, 0, 175))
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
            rect.x + rect.width / 2.0,
            box.y + self.sy(54.0),
            self.message,
            color=_TEXT_COLOR,
            font_size=scale_font_size(_FONT_SIZE, max(1, round(rect.height))),
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.TOP,
        )
        self.draw_std_buttons(backend)


class ExtrasScreen(Screen):
    """Extras hub screen: CG Gallery, Music Room, Scene Replay, and Achievements."""

    TABS: tuple[tuple[str, str], ...] = (
        ("gallery", "CG Gallery"),
        ("music", "Music Room"),
        ("scenes", "Scene Replay"),
        ("achievements", "Achievements"),
    )

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        self.current_tab, self.current_page, self.preview_cg = "gallery", 0, None
        super().__init__("extras", viewport_width=viewport_width, viewport_height=viewport_height)
        self.rebuild_layout()

    def _get_unlocks(self) -> Any:
        return getattr(self.session, "unlocks", None) if self.session is not None else None

    def _build_grid_buttons(
        self, items: list[str], cols: int, label_fn: Callable[[str], str], action_fn: Callable[[str], Callable[[], None]]
    ) -> None:
        for i, item_id in enumerate(items[self.current_page * 12 : (self.current_page + 1) * 12]):
            self.buttons.append(
                Button(
                    self.srect(120.0 + (i % cols) * 264.0, 180.0 + (i // cols) * 68.0, 240.0, 52.0),
                    label_fn(item_id),
                    action=action_fn(item_id),
                )
            )
        if len(items) > 12:
            total_pages = (len(items) + 11) // 12

            def _page(delta: int) -> None:
                self.current_page = (self.current_page + delta) % total_pages
                self.rebuild_layout()

            self.add_pager(_page, prev_x=920.0, next_x=1080.0, y=644.0, h=44.0)

    def rebuild_layout(self) -> None:
        self.buttons, self.sliders = [], []
        if self.preview_cg is not None:
            self.buttons.append(
                Button(
                    self.srect(1120.0, 650.0, 130.0, 44.0),
                    "Close",
                    action=lambda: (setattr(self, "preview_cg", None), self.rebuild_layout())[1],
                )
            )
            return

        def _select_tab(k: str) -> None:
            self.current_tab, self.current_page = k, 0
            self.rebuild_layout()

        self.add_tabs(
            self.TABS, self.current_tab, _select_tab, x0=216.0, y=110.0, step_x=216.0, w=200.0, h=40.0
        )

        if (unlocks := self._get_unlocks()) is not None:
            if self.current_tab == "gallery":
                self._build_grid_buttons(
                    list(unlocks.unlocked_cgs),
                    4,
                    lambda c: c,
                    lambda cid: lambda: (setattr(self, "preview_cg", cid), self.rebuild_layout())[1],
                )
            elif self.current_tab == "music":

                def _play_track(tid: str) -> Callable[[], None]:
                    return lambda: (
                        self.session.audio.play("music", tid, loop=True)
                        if self.session and getattr(self.session, "audio", None)
                        else None
                    )

                self._build_grid_buttons(list(unlocks.unlocked_tracks), 3, lambda t: f"Play: {t}", _play_track)
                self.buttons.append(
                    Button(
                        self.srect(240.0, 644.0, 160.0, 44.0),
                        "Stop Music",
                        action=lambda: (
                            self.session.audio.stop("music")
                            if self.session and getattr(self.session, "audio", None)
                            else None
                        ),
                    )
                )
            elif self.current_tab == "scenes":
                self._build_grid_buttons(
                    list(unlocks.unlocked_scenes),
                    3,
                    lambda s: s,
                    lambda sid: lambda: self.session.replay_scene(sid) if self.session is not None else None,
                )

        self.buttons.append(Button(self.srect(80.0, 644.0, 140.0, 44.0), "Back", action=_hide_screen_cb(self)))
        self._restore_focus_highlight()

    def on_enter(self, session: Any) -> None:
        self.preview_cg = None
        self.current_page = 0
        super().on_enter(session)

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        if self.preview_cg is not None:
            super().draw(backend, width, height)
            rect = self._content_rect()
            backend.draw_rect(rect.x, rect.y, rect.width, rect.height, _BG_COLOR)
            backend.draw_image(self.preview_cg, rect.x, rect.y, rect.width, rect.height)
            self.draw_std_buttons(backend)
            return

        rect = self.draw_header(
            backend, width, height, "Extras", title_size=_TITLE_FONT_SIZE, title_color=_ACCENT_COLOR, center=True
        )
        unlocks = self._get_unlocks()
        fs16 = scale_font_size(_FONT_SIZE, max(1, round(rect.height)))
        empty_msg: str | None = None
        if self.current_tab == "achievements":
            achs = unlocks.achievements if unlocks is not None else ()
            if not achs:
                empty_msg = "No achievements unlocked yet."
            else:
                for i, ach_id in enumerate(achs[self.current_page * 12 : (self.current_page + 1) * 12]):
                    backend.draw_text(
                        self.px(140.0), self.py(190.0 + i * 36.0), f"[Unlocked] {ach_id}", color=_TEXT_COLOR, font_size=fs16
                    )
        elif unlocks is not None:
            pair = {
                "gallery": (unlocks.unlocked_cgs, "No CGs unlocked yet."),
                "music": (unlocks.unlocked_tracks, "No music tracks unlocked yet."),
                "scenes": (unlocks.unlocked_scenes, "No scenes unlocked yet."),
            }.get(self.current_tab)
            if pair is not None and not pair[0]:
                empty_msg = pair[1]

        if empty_msg is not None:
            backend.draw_text(
                rect.x + rect.width / 2.0,
                self.py(240.0),
                empty_msg,
                color=_MUTED_TEXT_COLOR,
                font_size=fs16,
                anchor_x=TextAnchor.CENTER,
                anchor_y=TextAnchor.TOP,
            )
        self.draw_std_buttons(backend)
