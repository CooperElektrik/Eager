"""Null (headless) rendering backend that records draw calls for testing and headless sessions."""

from __future__ import annotations

from typing import Any, Protocol

from eager.backends.types import Frame, RenderItem
from eager.core.types import BLACK, WHITE, Color

__all__ = ["NullRenderer"]


class _CompositorLike(Protocol):
    def render_list(self) -> list[RenderItem]: ...


class NullRenderer:
    """A no-op renderer that records draw calls instead of issuing GPU commands."""

    def __init__(self) -> None:
        self.last_frame: list[RenderItem] = []
        self._frame_buffer: list[RenderItem] = []
        self.frame_count: int = 0
        self.clear_color: Color = BLACK
        self._in_frame: bool = False
        self.ui_calls: list[dict[str, Any]] = []

    def begin_frame(self) -> None:
        if self._in_frame:
            raise RuntimeError("begin_frame called without matching end_frame")
        self._frame_buffer = []
        self._in_frame = True

    def clear(self, color: Color) -> None:
        self.clear_color = color

    def draw_item(self, item: RenderItem) -> None:
        if not self._in_frame:
            raise RuntimeError("draw_item called outside of begin_frame/end_frame block")
        self._frame_buffer.append(item)

    def end_frame(self) -> None:
        if not self._in_frame:
            raise RuntimeError("end_frame called without matching begin_frame")
        self.last_frame, self._frame_buffer, self._in_frame = self._frame_buffer, [], False
        self.frame_count += 1

    def flush_ui(self) -> None:
        pass

    def render_compositor(
        self, compositor: _CompositorLike, window_width: int, window_height: int
    ) -> None:
        self.begin_frame()
        self.clear(BLACK)
        for item in compositor.render_list():
            self.draw_item(item)
        self.end_frame()

    def play_video(self, asset_id: str, *, skippable: bool = True) -> bool:
        _ = (asset_id, skippable)
        return False

    def stop_video(self) -> None:
        pass

    def is_video_playing(self) -> bool:
        return False

    @property
    def is_video_skippable(self) -> bool:
        return True

    def _record(self, kind: str, **fields: Any) -> None:
        self.ui_calls.append({"kind": kind, **fields})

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
    ) -> None:
        self._record(
            "rect",
            x=float(x), y=float(y), width=float(width), height=float(height),
            color=color.to_hex(),
            border_color=border_color.to_hex() if border_color else None,
            border_width=float(border_width),
        )

    def draw_gradient_rect(
        self, x: float, y: float, width: float, height: float, top_color: Color, bottom_color: Color
    ) -> None:
        self._record(
            "gradient_rect",
            x=float(x), y=float(y), width=float(width), height=float(height),
            top_color=top_color.to_hex(), bottom_color=bottom_color.to_hex(),
        )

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
    ) -> None:
        self._record(
            "text",
            x=float(x), y=float(y), text=text, font_size=int(font_size),
            color=color.to_hex(), bold=bold, italic=italic,
            anchor_x=anchor_x, anchor_y=anchor_y, cache=cache, font_family=font_family,
        )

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
    ) -> None:
        self._record(
            "image",
            asset_id=asset_id, x=float(x), y=float(y), width=float(width), height=float(height),
            tint=tint.to_hex(), anchor_x=anchor_x, anchor_y=anchor_y,
        )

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
    ) -> None:
        f = (
            frame
            if isinstance(frame, Frame)
            else Frame(
                asset_id=frame,
                x=x,
                y=y,
                width=width,
                height=height,
                left=left,
                right=right,
                top=top,
                bottom=bottom,
                tint=tint,
                oversample=oversample,
            )
        )
        self._record(
            "frame",
            asset_id=f.asset_id,
            x=float(f.x),
            y=float(f.y),
            width=float(f.width),
            height=float(f.height),
            left=float(f.left),
            right=float(f.right),
            top=float(f.top),
            bottom=float(f.bottom),
            tint=f.tint.to_hex(),
            oversample=float(f.oversample),
        )

    def measure_text(
        self,
        text: str,
        *,
        font_size: int = 14,
        bold: bool = False,
        italic: bool = False,
        cache: bool = True,
        font_family: str | None = None,
    ) -> tuple[float, float]:
        longest = max((len(line) for line in text.splitlines()), default=0)
        return (longest * font_size * 0.5, float(font_size) * 1.2)

    def clear_ui_calls(self) -> None:
        self.ui_calls.clear()

    def __len__(self) -> int:
        return len(self.last_frame)

    def __repr__(self) -> str:
        return (
            f"NullRenderer(frame_count={self.frame_count}, last_frame_items={len(self.last_frame)})"
        )
