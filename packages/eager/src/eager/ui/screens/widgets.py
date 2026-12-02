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
        """Render save slot button rectangle, optional thumbnail, and formatted metadata lines."""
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
        """Render slider track, filled value segment, focus border, and thumb knob."""
        border_col = (
            (focus_color or Color(0.95, 0.86, 0.62, 1.0))
            if focused
            else Color(1.0, 1.0, 1.0, 0.16)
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
        knob_w = max(8.0, self.rect.height * 0.45)
        knob_h = self.rect.height + 4.0
        knob_x = max(
            self.rect.x,
            min(self.rect.x + self.rect.width - knob_w, self.rect.x + self.rect.width * self.value - knob_w / 2.0),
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


