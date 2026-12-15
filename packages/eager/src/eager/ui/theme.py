"""Data-driven theme specification for Eager UI screens and layout nodes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from eager.core.layout import scale_font_size
from eager.core.types import Color, ColorParseError

__all__ = ["DEFAULT_THEME", "HIGH_CONTRAST_THEME", "ThemeSpec"]


def _parse_color(val: Any, default: Color) -> Color:
    if isinstance(val, Color):
        return val
    if isinstance(val, str):
        try:
            return Color.from_hex(val)
        except (ColorParseError, ValueError, TypeError):
            return default
    return default


def _parse_int(val: Any, default: int) -> int:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return int(val)
    return default


def _parse_float(val: Any, default: float) -> float:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    return default


_BG_COLOR = Color(0.05, 0.06, 0.09, 0.94)
_MENU_BG_COLOR = Color(0.04, 0.05, 0.08, 0.88)
_PANEL_FILL = Color(0.06, 0.08, 0.12, 0.90)
_MODAL_FILL = Color.from_bytes(24, 28, 38, 248)
_SCRIM_COLOR = Color.from_bytes(0, 0, 0, 175)
_PRIMARY_COLOR = Color(0.24, 0.48, 0.88, 1.0)
_ACCENT_COLOR = Color(0.95, 0.86, 0.62, 1.0)
_TEXT_COLOR = Color(0.94, 0.95, 0.97, 1.0)
_MUTED_TEXT_COLOR = Color(0.65, 0.68, 0.72, 0.60)
_BUTTON_FILL = Color(0.08, 0.10, 0.14, 0.90)
_BUTTON_HOVER = Color(0.16, 0.20, 0.28, 0.96)
_BUTTON_BORDER = Color(1.0, 1.0, 1.0, 0.14)
_BUTTON_TEXT = Color(0.94, 0.95, 0.97, 1.0)
_SLIDER_BORDER = Color(1.0, 1.0, 1.0, 0.16)
_SLIDER_THUMB = Color(0.95, 0.96, 0.98, 1.0)
_SCROLLBAR_TRACK = Color(1.0, 1.0, 1.0, 0.08)


@dataclass(frozen=True, slots=True)
class ThemeSpec:
    """Declarative visual theme for menus, panels, and interactive widgets."""

    bg_color: Color = _BG_COLOR
    menu_bg_color: Color = _MENU_BG_COLOR
    panel_fill: Color = _PANEL_FILL
    modal_fill: Color = _MODAL_FILL
    scrim_color: Color = _SCRIM_COLOR
    primary_color: Color = _PRIMARY_COLOR
    accent_color: Color = _ACCENT_COLOR
    text_color: Color = _TEXT_COLOR
    muted_text_color: Color = _MUTED_TEXT_COLOR
    button_fill: Color = _BUTTON_FILL
    button_hover: Color = _BUTTON_HOVER
    button_border: Color = _BUTTON_BORDER
    button_text: Color = _BUTTON_TEXT
    slider_border: Color = _SLIDER_BORDER
    slider_thumb: Color = _SLIDER_THUMB
    scrollbar_track: Color = _SCROLLBAR_TRACK
    title_font_size: int = 36
    header_font_size: int = 28
    font_size: int = 16
    small_font_size: int = 14
    button_width: float = 300.0
    button_height: float = 48.0
    gap: float = 12.0
    padding: float = 16.0
    border_width: float = 1.0

    def color_for_role(self, role: str) -> Color:
        """Resolve a semantic color role name to a :class:`Color` in this theme."""
        return {
            "bg": self.bg_color,
            "menu_bg": self.menu_bg_color,
            "panel": self.panel_fill,
            "modal": self.modal_fill,
            "scrim": self.scrim_color,
            "primary": self.primary_color,
            "accent": self.accent_color,
            "text": self.text_color,
            "muted": self.muted_text_color,
            "button_fill": self.button_fill,
            "button_hover": self.button_hover,
            "button_border": self.button_border,
            "button_text": self.button_text,
            "slider_border": self.slider_border,
            "slider_thumb": self.slider_thumb,
            "scrollbar_track": self.scrollbar_track,
        }.get(role, self.text_color)

    def font_size_for_role(self, role: str) -> int:
        """Resolve a semantic font size role name to an integer pixel size."""
        return {
            "title": self.title_font_size,
            "header": self.header_font_size,
            "body": self.font_size,
            "small": self.small_font_size,
        }.get(role, self.font_size)

    def scaled(self, viewport_height: float, *, font_scale: float = 1.0) -> ThemeSpec:
        """Return a copy of this theme with font sizes scaled to ``viewport_height`` and ``font_scale``."""
        vh = max(1, round(viewport_height))
        fs = max(0.75, min(1.5, float(font_scale)))
        return replace(
            self,
            title_font_size=max(8, round(scale_font_size(self.title_font_size, vh) * fs)),
            header_font_size=max(8, round(scale_font_size(self.header_font_size, vh) * fs)),
            font_size=max(8, round(scale_font_size(self.font_size, vh) * fs)),
            small_font_size=max(8, round(scale_font_size(self.small_font_size, vh) * fs)),
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ThemeSpec:
        """Build a :class:`ThemeSpec` from a mapping of overrides, falling back to defaults for missing or invalid values."""
        d = cls()
        return cls(
            bg_color=_parse_color(data.get("bg_color"), d.bg_color),
            menu_bg_color=_parse_color(data.get("menu_bg_color"), d.menu_bg_color),
            panel_fill=_parse_color(data.get("panel_fill"), d.panel_fill),
            modal_fill=_parse_color(data.get("modal_fill"), d.modal_fill),
            scrim_color=_parse_color(data.get("scrim_color"), d.scrim_color),
            primary_color=_parse_color(data.get("primary_color"), d.primary_color),
            accent_color=_parse_color(data.get("accent_color"), d.accent_color),
            text_color=_parse_color(data.get("text_color"), d.text_color),
            muted_text_color=_parse_color(data.get("muted_text_color"), d.muted_text_color),
            button_fill=_parse_color(data.get("button_fill"), d.button_fill),
            button_hover=_parse_color(data.get("button_hover"), d.button_hover),
            button_border=_parse_color(data.get("button_border"), d.button_border),
            button_text=_parse_color(data.get("button_text"), d.button_text),
            slider_border=_parse_color(data.get("slider_border"), d.slider_border),
            slider_thumb=_parse_color(data.get("slider_thumb"), d.slider_thumb),
            scrollbar_track=_parse_color(data.get("scrollbar_track"), d.scrollbar_track),
            title_font_size=_parse_int(data.get("title_font_size"), d.title_font_size),
            header_font_size=_parse_int(data.get("header_font_size"), d.header_font_size),
            font_size=_parse_int(data.get("font_size"), d.font_size),
            small_font_size=_parse_int(data.get("small_font_size"), d.small_font_size),
            button_width=_parse_float(data.get("button_width"), d.button_width),
            button_height=_parse_float(data.get("button_height"), d.button_height),
            gap=_parse_float(data.get("gap"), d.gap),
            padding=_parse_float(data.get("padding"), d.padding),
            border_width=_parse_float(data.get("border_width"), d.border_width),
        )


DEFAULT_THEME = ThemeSpec()
HIGH_CONTRAST_THEME = ThemeSpec(
    bg_color=Color(0.0, 0.0, 0.0, 0.98),
    menu_bg_color=Color(0.0, 0.0, 0.0, 0.96),
    panel_fill=Color(0.0, 0.0, 0.0, 0.96),
    modal_fill=Color(0.0, 0.0, 0.0, 1.0),
    scrim_color=Color(0.0, 0.0, 0.0, 0.85),
    primary_color=Color(1.0, 1.0, 0.0, 1.0),
    accent_color=Color(1.0, 1.0, 0.0, 1.0),
    text_color=Color(1.0, 1.0, 1.0, 1.0),
    muted_text_color=Color(0.88, 0.88, 0.88, 1.0),
    button_fill=Color(0.05, 0.05, 0.05, 1.0),
    button_hover=Color(0.20, 0.20, 0.0, 1.0),
    button_border=Color(1.0, 1.0, 1.0, 0.95),
    button_text=Color(1.0, 1.0, 1.0, 1.0),
    slider_border=Color(1.0, 1.0, 1.0, 0.95),
    slider_thumb=Color(1.0, 1.0, 0.0, 1.0),
    scrollbar_track=Color(1.0, 1.0, 1.0, 0.25),
    border_width=2.0,
)
