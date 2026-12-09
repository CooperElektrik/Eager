"""Shared rendering protocols and item types for backends, stage, and UI."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from eager.core.types import WHITE, Anchor, Color

__all__ = ["Frame", "RenderItem", "Renderer", "UIDrawBackend", "compute_nine_slice_patches"]


@dataclass(frozen=True, slots=True)
class Frame:
    """9-slice stretchable UI frame draw primitive."""

    asset_id: str
    x: float
    y: float
    width: float
    height: float
    left: float = 0.0
    right: float = 0.0
    top: float = 0.0
    bottom: float = 0.0
    tint: Color = WHITE
    oversample: float = 1.0


def compute_nine_slice_patches(
    x: float,
    y: float,
    width: float,
    height: float,
    tex_w: float,
    tex_h: float,
    left: float,
    right: float,
    top: float,
    bottom: float,
    oversample: float = 1.0,
) -> list[tuple[float, float, float, float, float, float, float, float]]:
    """Compute non-empty 9-slice ``(sx, sy, sw, sh, dx, dy, dw, dh)`` patches.

    ``sy`` and ``dy`` are top-down coordinates relative to texture/UI top-left.
    """
    if width <= 0.0 or height <= 0.0 or tex_w <= 0.0 or tex_h <= 0.0:
        return []
    os_val = max(1e-6, float(oversample))
    src_l = max(0.0, min(float(tex_w), float(left)))
    src_r = max(0.0, min(float(tex_w) - src_l, float(right)))
    src_t = max(0.0, min(float(tex_h), float(top)))
    src_b = max(0.0, min(float(tex_h) - src_t, float(bottom)))
    src_cw = max(0.0, float(tex_w) - src_l - src_r)
    src_ch = max(0.0, float(tex_h) - src_t - src_b)

    dst_l = src_l / os_val
    dst_r = src_r / os_val
    if dst_l + dst_r > width:
        scale_x = width / max(1e-6, dst_l + dst_r)
        dst_l *= scale_x
        dst_r *= scale_x
    dst_cw = max(0.0, float(width) - dst_l - dst_r)

    dst_t = src_t / os_val
    dst_b = src_b / os_val
    if dst_t + dst_b > height:
        scale_y = height / max(1e-6, dst_t + dst_b)
        dst_t *= scale_y
        dst_b *= scale_y
    dst_ch = max(0.0, float(height) - dst_t - dst_b)

    cols = (
        (0.0, src_l, float(x), dst_l),
        (src_l, src_cw, float(x) + dst_l, dst_cw),
        (src_l + src_cw, src_r, float(x) + dst_l + dst_cw, dst_r),
    )
    rows = (
        (0.0, src_t, float(y), dst_t),
        (src_t, src_ch, float(y) + dst_t, dst_ch),
        (src_t + src_ch, src_b, float(y) + dst_t + dst_ch, dst_b),
    )
    patches: list[tuple[float, float, float, float, float, float, float, float]] = []
    for sy, sh, dy, dh in rows:
        if sh <= 0.0 or dh <= 0.0:
            continue
        for sx, sw, dx, dw in cols:
            if sw <= 0.0 or dw <= 0.0:
                continue
            patches.append((sx, sy, sw, sh, dx, dy, dw, dh))
    return patches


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
    def draw_frame(
        self,
        frame: Frame | str,
        x: float = 0.0,
        y: float = 0.0,
        width: float = 0.0,
        height: float = 0.0,
        *,
        left: float = 0.0,
        right: float = 0.0,
        top: float = 0.0,
        bottom: float = 0.0,
        tint: Color = WHITE,
        oversample: float = 1.0,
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
