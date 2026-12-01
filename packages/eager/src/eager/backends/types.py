"""Shared rendering protocols and item types for backends, stage, and UI."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from eager.core.types import WHITE, Anchor, Color

__all__ = ["RenderBackend", "RenderItem", "Renderer", "UIDrawBackend"]


@dataclass(frozen=True, slots=True)
class RenderItem:
    """An individual visual draw command output by the compositor in global render order."""

    asset_id: str
    x: float
    y: float
    opacity: float
    scale_x: float
    scale_y: float
    rotation: float
    anchor: Anchor
    tint: Color
    flip_h: bool
    flip_v: bool
    layer: str
    z_order: int


@runtime_checkable
class UIDrawBackend(Protocol):
    """Low-level drawing primitives used by renderer-agnostic UI components."""

    def draw_rect(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        color: Color,
        *,
        border_color: Color | None = None,
        border_width: float = 0.0,
    ) -> None: ...
    def draw_gradient_rect(
        self, x: float, y: float, width: float, height: float, top_color: Color, bottom_color: Color
    ) -> None: ...
    def draw_text(
        self,
        x: float,
        y: float,
        text: str,
        *,
        font_size: int = 14,
        color: Color = WHITE,
        bold: bool = False,
        italic: bool = False,
        anchor_x: str = "left",
        anchor_y: str = "top",
        cache: bool = True,
        font_family: str | None = None,
    ) -> None: ...
    def draw_image(
        self,
        asset_id: str,
        x: float,
        y: float,
        width: float,
        height: float,
        *,
        tint: Color = WHITE,
        anchor_x: str = "left",
        anchor_y: str = "top",
    ) -> None: ...
    def measure_text(
        self,
        text: str,
        *,
        font_size: int = 14,
        bold: bool = False,
        italic: bool = False,
        cache: bool = True,
        font_family: str | None = None,
    ) -> tuple[float, float]: ...


@runtime_checkable
class Renderer(UIDrawBackend, Protocol):
    """Unified stage + UI rendering protocol implemented by NullRenderer and PygletRenderer."""

    def begin_frame(self) -> None: ...
    def clear(self, color: Color) -> None: ...
    def draw_item(self, item: RenderItem) -> None: ...
    def end_frame(self) -> None: ...
    def render_compositor(self, compositor: Any, window_width: int, window_height: int) -> None: ...
    def flush_ui(self) -> None: ...


RenderBackend = Renderer
