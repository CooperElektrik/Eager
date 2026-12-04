"""Data-driven theme specification for Eager UI screens and layout nodes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from eager.core.types import Color, ColorParseError

__all__ = ["DEFAULT_THEME", "ThemeSpec"]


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
_PANEL_FILL = Color(0.06, 0.08, 0.12, 0.90)
_PRIMARY_COLOR = Color(0.24, 0.48, 0.88, 1.0)
_ACCENT_COLOR = Color(0.95, 0.86, 0.62, 1.0)
_TEXT_COLOR = Color(0.94, 0.95, 0.97, 1.0)
_MUTED_TEXT_COLOR = Color(0.65, 0.68, 0.72, 0.60)
_BUTTON_FILL = Color(0.08, 0.10, 0.14, 0.90)
_BUTTON_HOVER = Color(0.16, 0.20, 0.28, 0.96)
_BUTTON_BORDER = Color(1.0, 1.0, 1.0, 0.14)
_BUTTON_TEXT = Color(0.94, 0.95, 0.97, 1.0)


@dataclass(frozen=True, slots=True)
class ThemeSpec:
    """Declarative visual theme for menus, panels, and interactive widgets."""

    bg_color: Color = _BG_COLOR
    panel_fill: Color = _PANEL_FILL
    primary_color: Color = _PRIMARY_COLOR
    accent_color: Color = _ACCENT_COLOR
    text_color: Color = _TEXT_COLOR
    muted_text_color: Color = _MUTED_TEXT_COLOR
    button_fill: Color = _BUTTON_FILL
    button_hover: Color = _BUTTON_HOVER
    button_border: Color = _BUTTON_BORDER
    button_text: Color = _BUTTON_TEXT
    title_font_size: int = 36
    font_size: int = 16
    button_width: float = 300.0
    button_height: float = 48.0
    gap: float = 12.0
    padding: float = 16.0
    border_width: float = 1.0

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ThemeSpec:
        """Build a :class:`ThemeSpec` from a dictionary (e.g., parsed from ``game.toml``)."""
        d = cls()
        return cls(
            bg_color=_parse_color(data.get("bg_color"), d.bg_color),
            panel_fill=_parse_color(data.get("panel_fill"), d.panel_fill),
            primary_color=_parse_color(data.get("primary_color"), d.primary_color),
            accent_color=_parse_color(data.get("accent_color"), d.accent_color),
            text_color=_parse_color(data.get("text_color"), d.text_color),
            muted_text_color=_parse_color(data.get("muted_text_color"), d.muted_text_color),
            button_fill=_parse_color(data.get("button_fill"), d.button_fill),
            button_hover=_parse_color(data.get("button_hover"), d.button_hover),
            button_border=_parse_color(data.get("button_border"), d.button_border),
            button_text=_parse_color(data.get("button_text"), d.button_text),
            title_font_size=_parse_int(data.get("title_font_size"), d.title_font_size),
            font_size=_parse_int(data.get("font_size"), d.font_size),
            button_width=_parse_float(data.get("button_width"), d.button_width),
            button_height=_parse_float(data.get("button_height"), d.button_height),
            gap=_parse_float(data.get("gap"), d.gap),
            padding=_parse_float(data.get("padding"), d.padding),
            border_width=_parse_float(data.get("border_width"), d.border_width),
        )


DEFAULT_THEME = ThemeSpec()
