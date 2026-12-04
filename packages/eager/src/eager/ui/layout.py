"""Composable flexbox/box-model UI layout tree for Eager."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from eager.core.text import TextAnchor
from eager.core.types import Color, Rect
from eager.ui.theme import DEFAULT_THEME, ThemeSpec

if TYPE_CHECKING:
    from eager.backends.types import UIDrawBackend

__all__ = [
    "ButtonNode",
    "EdgeInsets",
    "GridBox",
    "HBox",
    "LabelNode",
    "Padding",
    "Panel",
    "ScrollContainer",
    "UINode",
    "VBox",
    "WidgetAdapter",
]


def _contains(r: Rect, x: float, y: float) -> bool:
    return r.x <= x <= r.x + r.width and r.y <= y <= r.y + r.height


@dataclass(frozen=True, slots=True)
class EdgeInsets:
    """Box-model padding/margin insets."""

    top: float = 0.0
    right: float = 0.0
    bottom: float = 0.0
    left: float = 0.0

    @classmethod
    def all(cls, value: float) -> EdgeInsets:
        return cls(value, value, value, value)

    @classmethod
    def symmetric(cls, vertical: float = 0.0, horizontal: float = 0.0) -> EdgeInsets:
        return cls(vertical, horizontal, vertical, horizontal)


class UINode:
    """Base node in the composable UI layout tree."""

    def __init__(
        self,
        *,
        width: float | None = None,
        height: float | None = None,
        flex: float = 0.0,
        visible: bool = True,
        focusable: bool = False,
        children: Sequence[UINode] = (),
    ) -> None:
        self.rect: Rect = Rect(0.0, 0.0, 0.0, 0.0)
        self.width = width
        self.height = height
        self.flex = flex
        self.visible = visible
        self.focusable = focusable
        self.children: list[UINode] = list(children)

    def measure(self, available_w: float, available_h: float) -> tuple[float, float]:
        return (
            self.width if self.width is not None else available_w,
            self.height if self.height is not None else available_h,
        )

    def layout(self, bounds: Rect) -> Rect:
        self.rect = bounds
        return self.rect

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible:
            return
        for child in self.children:
            if child.visible:
                child.draw(backend, theme)

    def hit_test(self, x: float, y: float) -> UINode | None:
        if not self.visible or not _contains(self.rect, x, y):
            return None
        for child in reversed(self.children):
            if (hit := child.hit_test(x, y)) is not None:
                return hit
        return self

    def iter_focusable(self) -> list[UINode]:
        if not self.visible:
            return []
        result: list[UINode] = []
        if self.focusable:
            result.append(self)
        for child in self.children:
            result.extend(child.iter_focusable())
        return result

    def handle_click(self, x: float, y: float) -> bool:
        if not self.visible or not _contains(self.rect, x, y):
            return False
        for child in reversed(self.children):
            if child.handle_click(x, y):
                return True
        return False

    def handle_hover(self, x: float, y: float) -> bool:
        if not self.visible:
            return False
        any_hit = False
        for child in self.children:
            if child.handle_hover(x, y):
                any_hit = True
        return any_hit

    def handle_scroll(self, delta: float) -> bool:
        for child in reversed(self.children):
            if child.handle_scroll(delta):
                return True
        return False


class Padding(UINode):
    """Insets a single child node by :class:`EdgeInsets`."""

    def __init__(
        self,
        child: UINode,
        insets: EdgeInsets,
        *,
        width: float | None = None,
        height: float | None = None,
        flex: float = 0.0,
    ) -> None:
        super().__init__(width=width, height=height, flex=flex, children=[child])
        self.child = child
        self.insets = insets

    def measure(self, available_w: float, available_h: float) -> tuple[float, float]:
        pad_w = self.insets.left + self.insets.right
        pad_h = self.insets.top + self.insets.bottom
        cw, ch = self.child.measure(max(0.0, available_w - pad_w), max(0.0, available_h - pad_h))
        return (
            self.width if self.width is not None else cw + pad_w,
            self.height if self.height is not None else ch + pad_h,
        )

    def layout(self, bounds: Rect) -> Rect:
        self.rect = bounds
        inner = Rect(
            bounds.x + self.insets.left,
            bounds.y + self.insets.top,
            max(0.0, bounds.width - self.insets.left - self.insets.right),
            max(0.0, bounds.height - self.insets.top - self.insets.bottom),
        )
        self.child.layout(inner)
        return self.rect


class Panel(UINode):
    """Box container with optional background fill, border, and padding."""

    def __init__(
        self,
        child: UINode | None = None,
        *,
        fill: Color | None = None,
        border: Color | None = None,
        border_width: float | None = None,
        padding: EdgeInsets | None = None,
        width: float | None = None,
        height: float | None = None,
        flex: float = 0.0,
    ) -> None:
        children = [child] if child is not None else []
        super().__init__(width=width, height=height, flex=flex, children=children)
        self.child = child
        self.fill = fill
        self.border = border
        self.border_width = border_width
        self.padding = padding or EdgeInsets()

    def measure(self, available_w: float, available_h: float) -> tuple[float, float]:
        if self.child is None:
            return super().measure(available_w, available_h)
        pad_w = self.padding.left + self.padding.right
        pad_h = self.padding.top + self.padding.bottom
        cw, ch = self.child.measure(max(0.0, available_w - pad_w), max(0.0, available_h - pad_h))
        return (
            self.width if self.width is not None else cw + pad_w,
            self.height if self.height is not None else ch + pad_h,
        )

    def layout(self, bounds: Rect) -> Rect:
        self.rect = bounds
        if self.child is not None:
            inner = Rect(
                bounds.x + self.padding.left,
                bounds.y + self.padding.top,
                max(0.0, bounds.width - self.padding.left - self.padding.right),
                max(0.0, bounds.height - self.padding.top - self.padding.bottom),
            )
            self.child.layout(inner)
        return self.rect

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible:
            return
        fill = self.fill if self.fill is not None else theme.panel_fill
        border = self.border if self.border is not None else theme.button_border
        bw = self.border_width if self.border_width is not None else theme.border_width
        backend.draw_rect(
            self.rect.x,
            self.rect.y,
            self.rect.width,
            self.rect.height,
            fill,
            border_color=border,
            border_width=bw,
        )
        super().draw(backend, theme)


def _align_offset(avail: float, size: float, align: str) -> float:
    if align == "center":
        return (avail - size) * 0.5
    if align == "end":
        return avail - size
    return 0.0


class _LinearBox(UINode):
    """Shared flexbox-like linear layout for :class:`VBox` and :class:`HBox`."""

    _vertical: bool = True

    def __init__(
        self,
        children: Sequence[UINode] = (),
        *,
        gap: float = 8.0,
        align: str = "stretch",
        justify: str = "start",
        width: float | None = None,
        height: float | None = None,
        flex: float = 0.0,
    ) -> None:
        super().__init__(width=width, height=height, flex=flex, children=children)
        self.gap = gap
        self.align = align
        self.justify = justify

    def measure(self, available_w: float, available_h: float) -> tuple[float, float]:
        vis = [c for c in self.children if c.visible]
        if not vis:
            return (self.width or 0.0, self.height or 0.0)
        total_main = self.gap * max(0, len(vis) - 1)
        max_cross = 0.0
        for c in vis:
            cw, ch = c.measure(available_w, available_h)
            if self._vertical:
                total_main += ch
                max_cross = max(max_cross, cw)
            else:
                total_main += cw
                max_cross = max(max_cross, ch)
        if self._vertical:
            return (
                self.width if self.width is not None else max_cross,
                self.height if self.height is not None else total_main,
            )
        return (
            self.width if self.width is not None else total_main,
            self.height if self.height is not None else max_cross,
        )

    def layout(self, bounds: Rect) -> Rect:
        self.rect = bounds
        vis = [c for c in self.children if c.visible]
        if not vis:
            return self.rect

        avail_main = bounds.height if self._vertical else bounds.width
        avail_cross = bounds.width if self._vertical else bounds.height
        total_gap = self.gap * max(0, len(vis) - 1)

        fixed_main = 0.0
        total_flex = 0.0
        measured: list[tuple[float, float]] = []
        for c in vis:
            mw, mh = c.measure(bounds.width, bounds.height)
            measured.append((mw, mh))
            if c.flex > 0.0:
                total_flex += c.flex
            else:
                fixed_main += mh if self._vertical else mw

        remaining = max(0.0, avail_main - fixed_main - total_gap)
        sizes: list[tuple[float, float]] = []
        used_main = 0.0
        for c, (mw, mh) in zip(vis, measured):
            main_sz = (remaining * (c.flex / total_flex)) if c.flex > 0.0 else (
                mh if self._vertical else mw
            )
            cross_sz = avail_cross if self.align == "stretch" else (mw if self._vertical else mh)
            used_main += main_sz
            sizes.append((cross_sz, main_sz) if self._vertical else (main_sz, cross_sz))

        gap = self.gap
        cursor = 0.0
        free = max(0.0, avail_main - used_main - total_gap)
        if self.justify == "center":
            cursor = free * 0.5
        elif self.justify == "end":
            cursor = free
        elif self.justify == "space_between" and len(vis) > 1:
            gap = self.gap + free / (len(vis) - 1)

        for c, (cw, ch) in zip(vis, sizes):
            if self._vertical:
                cx = bounds.x + _align_offset(avail_cross, cw, self.align)
                cy = bounds.y + cursor
                c.layout(Rect(cx, cy, cw, ch))
                cursor += ch + gap
            else:
                cx = bounds.x + cursor
                cy = bounds.y + _align_offset(avail_cross, ch, self.align)
                c.layout(Rect(cx, cy, cw, ch))
                cursor += cw + gap
        return self.rect


class VBox(_LinearBox):
    """Vertical linear layout container."""

    _vertical = True


class HBox(_LinearBox):
    """Horizontal linear layout container."""

    _vertical = False


class GridBox(UINode):
    """Uniform multi-column grid layout container."""

    def __init__(
        self,
        children: Sequence[UINode] = (),
        *,
        columns: int = 2,
        gap_x: float = 12.0,
        gap_y: float = 12.0,
        row_height: float | None = None,
        width: float | None = None,
        height: float | None = None,
        flex: float = 0.0,
    ) -> None:
        super().__init__(width=width, height=height, flex=flex, children=children)
        self.columns = max(1, columns)
        self.gap_x = gap_x
        self.gap_y = gap_y
        self.row_height = row_height

    def measure(self, available_w: float, available_h: float) -> tuple[float, float]:
        vis = [c for c in self.children if c.visible]
        if not vis:
            return (self.width or 0.0, self.height or 0.0)
        rows = (len(vis) + self.columns - 1) // self.columns
        rh = self.row_height if self.row_height is not None else 48.0
        total_h = rows * rh + max(0, rows - 1) * self.gap_y
        return (
            self.width if self.width is not None else available_w,
            self.height if self.height is not None else total_h,
        )

    def layout(self, bounds: Rect) -> Rect:
        self.rect = bounds
        vis = [c for c in self.children if c.visible]
        if not vis:
            return self.rect
        cols = self.columns
        cell_w = max(0.0, (bounds.width - self.gap_x * max(0, cols - 1)) / cols)
        rows = (len(vis) + cols - 1) // cols
        cell_h = (
            self.row_height
            if self.row_height is not None
            else max(0.0, (bounds.height - self.gap_y * max(0, rows - 1)) / rows)
        )
        for idx, c in enumerate(vis):
            r, col = divmod(idx, cols)
            cx = bounds.x + col * (cell_w + self.gap_x)
            cy = bounds.y + r * (cell_h + self.gap_y)
            c.layout(Rect(cx, cy, cell_w, cell_h))
        return self.rect


class ScrollContainer(UINode):
    """Scrollable viewport container with intrinsic scrollbar and hit-test clipping."""

    def __init__(
        self,
        child: UINode,
        *,
        scroll_step: float = 40.0,
        show_scrollbar: bool = True,
        width: float | None = None,
        height: float | None = None,
        flex: float = 1.0,
    ) -> None:
        super().__init__(width=width, height=height, flex=flex, children=[child])
        self.child = child
        self.scroll_step = scroll_step
        self.show_scrollbar = show_scrollbar
        self.scroll_offset: float = 0.0
        self.content_height: float = 0.0

    @property
    def max_scroll(self) -> float:
        return max(0.0, self.content_height - self.rect.height)

    def scroll_by(self, delta: float) -> None:
        self.scroll_offset = max(0.0, min(self.max_scroll, self.scroll_offset - delta * self.scroll_step))
        self.layout(self.rect)

    def handle_scroll(self, delta: float) -> bool:
        if self.max_scroll <= 0.0:
            return False
        self.scroll_by(delta)
        return True

    def layout(self, bounds: Rect) -> Rect:
        self.rect = bounds
        _, ch = self.child.measure(bounds.width, bounds.height)
        self.content_height = ch
        self.scroll_offset = max(0.0, min(self.max_scroll, self.scroll_offset))
        self.child.layout(
            Rect(bounds.x, bounds.y - self.scroll_offset, bounds.width, max(bounds.height, ch))
        )
        return self.rect

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible:
            return
        self.child.draw(backend, theme)
        if self.show_scrollbar and self.max_scroll > 0.0 and self.rect.height > 0.0:
            track_x = self.rect.x + self.rect.width - 8.0
            backend.draw_rect(
                track_x,
                self.rect.y,
                6.0,
                self.rect.height,
                Color(1.0, 1.0, 1.0, 0.08),
            )
            thumb_h = max(24.0, self.rect.height * (self.rect.height / self.content_height))
            ratio = self.scroll_offset / self.max_scroll
            thumb_y = self.rect.y + ratio * (self.rect.height - thumb_h)
            backend.draw_rect(track_x, thumb_y, 6.0, thumb_h, theme.accent_color)


class LabelNode(UINode):
    """Leaf node rendering a single line of text."""

    def __init__(
        self,
        text: str,
        *,
        font_size: int | None = None,
        color: Color | None = None,
        align_x: str = TextAnchor.LEFT,
        width: float | None = None,
        height: float | None = 28.0,
        flex: float = 0.0,
    ) -> None:
        super().__init__(width=width, height=height, flex=flex)
        self.text = text
        self.font_size = font_size
        self.color = color
        self.align_x = align_x

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible:
            return
        tx = self.rect.x
        if self.align_x == TextAnchor.CENTER:
            tx = self.rect.x + self.rect.width * 0.5
        elif self.align_x == TextAnchor.RIGHT:
            tx = self.rect.x + self.rect.width
        backend.draw_text(
            tx,
            self.rect.y + self.rect.height * 0.5,
            self.text,
            font_size=self.font_size if self.font_size is not None else theme.font_size,
            color=self.color if self.color is not None else theme.text_color,
            anchor_x=self.align_x,
            anchor_y=TextAnchor.MIDDLE,
        )


class ButtonNode(UINode):
    """Interactive leaf button node."""

    def __init__(
        self,
        text: str,
        action: Callable[[], Any] | None = None,
        *,
        enabled: bool = True,
        width: float | None = 300.0,
        height: float | None = 48.0,
        flex: float = 0.0,
    ) -> None:
        super().__init__(width=width, height=height, flex=flex, focusable=enabled)
        self.text = text
        self.action = action
        self.enabled = enabled
        self.hovered = False

    def handle_hover(self, x: float, y: float) -> bool:
        self.hovered = self.visible and self.enabled and _contains(self.rect, x, y)
        return self.hovered

    def handle_click(self, x: float, y: float) -> bool:
        if self.visible and self.enabled and _contains(self.rect, x, y):
            if self.action is not None:
                self.action()
            return True
        return False

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible:
            return
        fill = theme.button_hover if self.hovered else theme.button_fill
        backend.draw_rect(
            self.rect.x,
            self.rect.y,
            self.rect.width,
            self.rect.height,
            fill,
            border_color=theme.button_border,
            border_width=theme.border_width,
        )
        backend.draw_text(
            self.rect.x + self.rect.width * 0.5,
            self.rect.y + self.rect.height * 0.5,
            self.text,
            font_size=theme.font_size,
            color=theme.button_text if self.enabled else theme.muted_text_color,
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.MIDDLE,
        )


class WidgetAdapter(UINode):
    """Adapts a legacy immediate-mode widget (having ``.rect``) into a :class:`UINode` tree."""

    def __init__(
        self,
        widget: Any,
        *,
        width: float | None = None,
        height: float | None = None,
        flex: float = 0.0,
    ) -> None:
        super().__init__(width=width, height=height, flex=flex)
        self.widget = widget

    def layout(self, bounds: Rect) -> Rect:
        self.rect = bounds
        self.widget.rect = bounds
        return self.rect
