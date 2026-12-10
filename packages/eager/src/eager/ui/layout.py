"""Composable flexbox/box-model UI layout tree for Eager."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeVar

from eager.core.text import TextAnchor, get_wrapped_lines
from eager.core.types import Color, Rect
from eager.ui.theme import DEFAULT_THEME, ThemeSpec

if TYPE_CHECKING:
    from eager.backends.types import UIDrawBackend

__all__ = [
    "ButtonNode",
    "EdgeInsets",
    "GridBox",
    "HBox",
    "HistoryEntryNode",
    "ImageNode",
    "LabelNode",
    "Padding",
    "Panel",
    "SaveSlotNode",
    "ScrollAdjustment",
    "ScrollContainer",
    "SliderNode",
    "Spacer",
    "Stack",
    "UINode",
    "VBox",
    "collect_nodes",
    "reconcile_subtree",
]

_TNode = TypeVar("_TNode", bound="UINode")

_SLOT_LINE_STYLES: tuple[tuple[float, float, int], ...] = (
    (1.0, 1.0, 10),
    (0.75, 13.0 / 16.0, 10),
    (0.88, 14.0 / 16.0, 11),
)


def _contains(r: Rect, x: float, y: float) -> bool:
    return r.x <= x <= r.x + r.width and r.y <= y <= r.y + r.height


def _intersects(a: Rect, b: Rect) -> bool:
    if a.width <= 0.0 or a.height <= 0.0 or b.width <= 0.0 or b.height <= 0.0:
        return False
    return not (
        a.x + a.width <= b.x
        or b.x + b.width <= a.x
        or a.y + a.height <= b.y
        or b.y + b.height <= a.y
    )


def _within_vertical(item: Rect, viewport: Rect) -> bool:
    if item.height > viewport.height:
        return _intersects(item, viewport)
    return item.y >= viewport.y - 1.0 and item.y + item.height <= viewport.y + viewport.height + 1.0


def collect_nodes(root: UINode | None, node_type: type[_TNode]) -> list[_TNode]:
    """Return all nodes of ``node_type`` in pre-order traversal."""
    if root is None:
        return []
    result: list[_TNode] = []
    stack: list[UINode] = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, node_type):
            result.append(node)
        stack.extend(reversed(node.children))
    return result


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


class ScrollAdjustment:
    """Persistent scroll offset and bounds decoupled from transient ScrollContainer rebuilds."""

    def __init__(
        self,
        value: float = 0.0,
        *,
        upper: float = 0.0,
        page_size: float = 0.0,
        step_increment: float = 40.0,
    ) -> None:
        self.value: float = max(0.0, float(value))
        self.upper: float = max(0.0, float(upper))
        self.page_size: float = max(0.0, float(page_size))
        self.step_increment: float = max(0.0, float(step_increment))

    @property
    def max_value(self) -> float:
        return max(0.0, self.upper - self.page_size)

    @property
    def at_bottom(self) -> bool:
        return abs(self.value - self.max_value) < 1.0

    def clamp(self) -> None:
        self.value = max(0.0, min(self.max_value, self.value))

    def set_range(self, upper: float, page_size: float) -> None:
        self.upper = max(0.0, float(upper))
        self.page_size = max(0.0, float(page_size))
        self.clamp()

    def scroll_to_top(self) -> None:
        self.value = 0.0

    def scroll_to_bottom(self) -> None:
        self.value = self.max_value

    def scroll_by(self, delta: float) -> None:
        self.value = max(0.0, min(self.max_value, self.value - delta * self.step_increment))


def _clamp_min(value: float, minimum: float | None) -> float:
    return max(float(minimum), value) if minimum is not None else value


def _reconcile_children(old_children: list[UINode], new_children: list[UINode]) -> list[UINode]:
    if len(old_children) == len(new_children):
        return [reconcile_subtree(oc, nc) for oc, nc in zip(old_children, new_children)]
    by_id: dict[str, UINode] = {
        c.focus_id: c for c in old_children if c.focus_id is not None
    }
    result: list[UINode] = []
    for idx, nc in enumerate(new_children):
        oc: UINode | None = None
        if nc.focus_id is not None and nc.focus_id in by_id:
            oc = by_id.pop(nc.focus_id)
        elif idx < len(old_children) and old_children[idx].focus_id is None:
            oc = old_children[idx]
        result.append(reconcile_subtree(oc, nc))
    return result


def _refresh_callbacks_recursive(old: UINode, new: UINode) -> None:
    if type(old) is not type(new):
        return
    old._refresh_callbacks_from(new)
    for oc, nc in zip(old.children, new.children):
        _refresh_callbacks_recursive(oc, nc)


def reconcile_subtree(old: UINode | None, new: UINode) -> UINode:
    """Reuse unchanged ``UINode`` subtrees from *old* by value equality (``==``)."""
    if old is None or type(old) is not type(new):
        return new
    if old == new:
        _refresh_callbacks_recursive(old, new)
        return old
    if old._attrs_key() == new._attrs_key() and old.children and new.children:
        reconciled = _reconcile_children(old.children, new.children)
        old._set_children(reconciled)
        old._refresh_callbacks_from(new)
        old.invalidate_layout()
        return old
    if new.children and old.children:
        reconciled = _reconcile_children(old.children, new.children)
        new._set_children(reconciled)
    return new


class UINode:
    """Base node in the composable UI layout tree."""

    def __hash__(self) -> int:
        raise TypeError(f"unhashable type: {type(self).__name__!r}")

    def __init__(
        self,
        *,
        width: float | None = None,
        height: float | None = None,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 0.0,
        flex_shrink: float = 1.0,
        visible: bool = True,
        focusable: bool = False,
        draggable: bool = False,
        focus_id: str | None = None,
        focus_group: str | None = None,
        default_focus: bool = False,
        default: bool | None = None,
        children: Sequence[UINode] = (),
    ) -> None:
        self.rect: Rect = Rect(0.0, 0.0, 0.0, 0.0)
        self._width = width
        self._height = height
        self._min_width = min_width
        self._min_height = min_height
        self._flex = flex
        self._flex_shrink = flex_shrink
        self._visible = visible
        self.focusable = focusable
        self.draggable = draggable
        self.focus_id = focus_id
        self.focus_group = focus_group
        self.default_focus = bool(default_focus if default is None else default)
        self.focused: bool = False
        self.layout_dirty: bool = True
        self.paint_dirty: bool = True
        self._measure_dirty: bool = True
        self._parent: UINode | None = None
        self._measure_cache: dict[tuple[float, float], tuple[float, float]] = {}
        self._cached_measure_child_ids: tuple[int, ...] = ()
        self._last_layout_bounds: Rect | None = None
        self._cached_layout_child_ids: tuple[int, ...] = ()
        self.children: list[UINode] = []
        self._set_children(list(children))

    @property
    def default(self) -> bool:
        return self.default_focus

    @default.setter
    def default(self, value: bool) -> None:
        self.default_focus = bool(value)

    @property
    def width(self) -> float | None:
        return self._width

    @width.setter
    def width(self, value: float | None) -> None:
        if self._width != value:
            self._width = value
            self.invalidate_layout()

    @property
    def height(self) -> float | None:
        return self._height

    @height.setter
    def height(self, value: float | None) -> None:
        if self._height != value:
            self._height = value
            self.invalidate_layout()

    @property
    def min_width(self) -> float | None:
        return self._min_width

    @min_width.setter
    def min_width(self, value: float | None) -> None:
        if self._min_width != value:
            self._min_width = value
            self.invalidate_layout()

    @property
    def min_height(self) -> float | None:
        return self._min_height

    @min_height.setter
    def min_height(self, value: float | None) -> None:
        if self._min_height != value:
            self._min_height = value
            self.invalidate_layout()

    @property
    def flex(self) -> float:
        return self._flex

    @flex.setter
    def flex(self, value: float) -> None:
        if self._flex != value:
            self._flex = value
            self.invalidate_layout()

    @property
    def flex_shrink(self) -> float:
        return self._flex_shrink

    @flex_shrink.setter
    def flex_shrink(self, value: float) -> None:
        if self._flex_shrink != value:
            self._flex_shrink = value
            self.invalidate_layout()

    @property
    def visible(self) -> bool:
        return self._visible

    @visible.setter
    def visible(self, value: bool) -> None:
        if self._visible != value:
            self._visible = value
            self.invalidate_layout()

    def _set_children(self, children: list[UINode]) -> None:
        self.children = children
        for child in self.children:
            child._parent = self

    def invalidate_layout(self) -> None:
        """Mark this node and its ancestors as needing re-measure/re-layout."""
        self.layout_dirty = True
        self.paint_dirty = True
        self._measure_dirty = True
        self._measure_cache.clear()
        if self._parent is not None:
            self._parent.invalidate_layout()

    def invalidate_paint(self) -> None:
        """Mark this node and its ancestors as needing repaint."""
        self.paint_dirty = True
        if self._parent is not None:
            self._parent.invalidate_paint()

    def _attrs_key(self) -> tuple[Any, ...]:
        return (
            self._width,
            self._height,
            self._min_width,
            self._min_height,
            self._flex,
            self._flex_shrink,
            self._visible,
            self.focusable,
            self.draggable,
            self.focus_id,
            self.focus_group,
            self.default_focus,
        )

    def _refresh_callbacks_from(self, other: UINode) -> None:
        pass

    def __eq__(self, other: object) -> bool:
        if self is other:
            return True
        if type(self) is not type(other):
            return False
        assert isinstance(other, UINode)
        return self._attrs_key() == other._attrs_key() and self.children == other.children

    def _children_layout_clean(self, cached_ids: tuple[int, ...]) -> bool:
        if len(self.children) != len(cached_ids):
            return False
        for child, cid in zip(self.children, cached_ids):
            if id(child) != cid or child.layout_dirty:
                return False
        return True

    def _children_measure_clean(self, cached_ids: tuple[int, ...]) -> bool:
        if len(self.children) != len(cached_ids):
            return False
        for child, cid in zip(self.children, cached_ids):
            if id(child) != cid or child._measure_dirty:
                return False
        return True

    def _measure_impl(self, available_w: float, available_h: float) -> tuple[float, float]:
        return (
            self._width if self._width is not None else available_w,
            self._height if self._height is not None else available_h,
        )

    def measure(self, available_w: float, available_h: float) -> tuple[float, float]:
        key = (float(available_w), float(available_h))
        if (
            not self._measure_dirty
            and key in self._measure_cache
            and self._children_measure_clean(self._cached_measure_child_ids)
        ):
            return self._measure_cache[key]
        raw_w, raw_h = self._measure_impl(available_w, available_h)
        res = (_clamp_min(raw_w, self._min_width), _clamp_min(raw_h, self._min_height))
        if len(self._measure_cache) >= 16:
            self._measure_cache.clear()
        self._measure_cache[key] = res
        self._cached_measure_child_ids = tuple(id(c) for c in self.children)
        self._measure_dirty = False
        return res

    def _layout_impl(self, bounds: Rect) -> Rect:
        self.rect = bounds
        return self.rect

    def layout(self, bounds: Rect) -> Rect:
        if (
            not self.layout_dirty
            and self._last_layout_bounds == bounds
            and self._children_layout_clean(self._cached_layout_child_ids)
        ):
            return self.rect
        if bounds != self.rect:
            self.paint_dirty = True
        res = self._layout_impl(bounds)
        self._last_layout_bounds = bounds
        self._cached_layout_child_ids = tuple(id(c) for c in self.children)
        self.layout_dirty = False
        return res

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self._visible:
            return
        for child in self.children:
            if child._visible:
                child.draw(backend, theme)
        self.paint_dirty = False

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

    def handle_drag(self, x: float, y: float) -> bool:
        return False

    def handle_release(self, x: float, y: float) -> bool:
        return False

    def handle_key(self, key_name: str) -> bool:
        return False

    def handle_scroll(self, delta: float) -> bool:
        for child in reversed(self.children):
            if child.handle_scroll(delta):
                return True
        return False


class Spacer(UINode):
    """Flexible or fixed-size empty spacer node."""

    def __init__(
        self,
        *,
        width: float | None = None,
        height: float | None = None,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float | None = None,
        flex_shrink: float = 1.0,
    ) -> None:
        resolved_flex = (1.0 if (width is None and height is None) else 0.0) if flex is None else flex
        super().__init__(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=resolved_flex,
            flex_shrink=flex_shrink,
        )

    def _measure_impl(self, available_w: float, available_h: float) -> tuple[float, float]:
        return (self.width or 0.0, self.height or 0.0)


class Padding(UINode):
    """Insets a single child node by :class:`EdgeInsets`."""

    def __init__(
        self,
        child: UINode,
        insets: EdgeInsets,
        *,
        width: float | None = None,
        height: float | None = None,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 0.0,
        flex_shrink: float = 1.0,
    ) -> None:
        super().__init__(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=flex,
            flex_shrink=flex_shrink,
            children=[child],
        )
        self.child = child
        self.insets = insets

    def _attrs_key(self) -> tuple[Any, ...]:
        return (*super()._attrs_key(), self.insets)

    def _refresh_callbacks_from(self, other: UINode) -> None:
        if self.children:
            self.child = self.children[0]

    def _measure_impl(self, available_w: float, available_h: float) -> tuple[float, float]:
        pad_w = self.insets.left + self.insets.right
        pad_h = self.insets.top + self.insets.bottom
        cw, ch = self.child.measure(max(0.0, available_w - pad_w), max(0.0, available_h - pad_h))
        return (
            self.width if self.width is not None else cw + pad_w,
            self.height if self.height is not None else ch + pad_h,
        )

    def _layout_impl(self, bounds: Rect) -> Rect:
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
    """Box container with optional background fill, border, 9-slice frame, and padding."""

    def __init__(
        self,
        child: UINode | None = None,
        *,
        fill: Color | None = None,
        fill_role: str = "panel",
        border: Color | None = None,
        border_role: str = "button_border",
        border_width: float | None = None,
        padding: EdgeInsets | None = None,
        frame: str | None = None,
        frame_insets: EdgeInsets | None = None,
        oversample: float = 1.0,
        width: float | None = None,
        height: float | None = None,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 0.0,
        flex_shrink: float = 1.0,
    ) -> None:
        children = [child] if child is not None else []
        super().__init__(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=flex,
            flex_shrink=flex_shrink,
            children=children,
        )
        self.child = child
        self.fill = fill
        self.fill_role = fill_role
        self.border = border
        self.border_role = border_role
        self.border_width = border_width
        self.padding = padding or EdgeInsets()
        self.frame = frame
        self.frame_insets = frame_insets or EdgeInsets()
        self.oversample = oversample

    def _attrs_key(self) -> tuple[Any, ...]:
        return (
            *super()._attrs_key(),
            self.fill,
            self.fill_role,
            self.border,
            self.border_role,
            self.border_width,
            self.padding,
            self.frame,
            self.frame_insets,
            self.oversample,
        )

    def _refresh_callbacks_from(self, other: UINode) -> None:
        self.child = self.children[0] if self.children else None

    def _measure_impl(self, available_w: float, available_h: float) -> tuple[float, float]:
        if self.child is None:
            return super()._measure_impl(available_w, available_h)
        pad_w = self.padding.left + self.padding.right
        pad_h = self.padding.top + self.padding.bottom
        cw, ch = self.child.measure(max(0.0, available_w - pad_w), max(0.0, available_h - pad_h))
        return (
            self.width if self.width is not None else cw + pad_w,
            self.height if self.height is not None else ch + pad_h,
        )

    def _layout_impl(self, bounds: Rect) -> Rect:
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
        if self.frame is not None and hasattr(backend, "draw_frame"):
            from eager.backends.types import Frame

            backend.draw_frame(
                Frame(
                    asset_id=self.frame,
                    x=self.rect.x,
                    y=self.rect.y,
                    width=self.rect.width,
                    height=self.rect.height,
                    left=self.frame_insets.left,
                    right=self.frame_insets.right,
                    top=self.frame_insets.top,
                    bottom=self.frame_insets.bottom,
                    oversample=self.oversample,
                )
            )
        else:
            fill = self.fill if self.fill is not None else theme.color_for_role(self.fill_role)
            bw = self.border_width if self.border_width is not None else theme.border_width
            border = (
                None
                if bw <= 0.0
                else (
                    self.border
                    if self.border is not None
                    else theme.color_for_role(self.border_role)
                )
            )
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


class Stack(UINode):
    """Z-ordered overlay container stacking children within its bounds."""

    def __init__(
        self,
        children: Sequence[UINode] = (),
        *,
        align: str = "stretch",
        width: float | None = None,
        height: float | None = None,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 0.0,
        flex_shrink: float = 1.0,
    ) -> None:
        super().__init__(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=flex,
            flex_shrink=flex_shrink,
            children=children,
        )
        self.align = align

    def _attrs_key(self) -> tuple[Any, ...]:
        return (*super()._attrs_key(), self.align)

    def _layout_impl(self, bounds: Rect) -> Rect:
        self.rect = bounds
        for child in self.children:
            if not child.visible:
                continue
            if self.align == "stretch" or (child.width is None and child.height is None):
                child.layout(bounds)
            else:
                mw, mh = child.measure(bounds.width, bounds.height)
                cw = min(bounds.width, mw) if child.width is not None else bounds.width
                ch = min(bounds.height, mh) if child.height is not None else bounds.height
                cx = bounds.x + _align_offset(bounds.width, cw, self.align)
                cy = bounds.y + _align_offset(bounds.height, ch, self.align)
                child.layout(Rect(cx, cy, cw, ch))
        return self.rect


def _solve_flex_line(
    items: list[tuple[UINode, float, float]],
    avail_main: float,
    avail_cross: float,
    gap: float,
    align: str,
    vertical: bool,
) -> tuple[list[tuple[float, float]], float]:
    """Solve main-axis grow/shrink and cross-axis sizes for a single flex line."""
    total_gap = gap * max(0, len(items) - 1)
    fixed_main = 0.0
    total_flex = 0.0
    for c, mw, mh in items:
        if c.flex > 0.0:
            total_flex += c.flex
        else:
            fixed_main += mh if vertical else mw

    free_space = avail_main - fixed_main - total_gap
    main_sizes: list[float] = [0.0] * len(items)

    if free_space >= 0.0:
        for i, (c, mw, mh) in enumerate(items):
            if c.flex > 0.0:
                raw = free_space * (c.flex / total_flex)
                min_m = c.min_height if vertical else c.min_width
                main_sizes[i] = max(float(min_m), raw) if min_m is not None else raw
            else:
                main_sizes[i] = mh if vertical else mw
    else:
        # Overflow: flex items receive at least their explicit min (or 0.0),
        # and fixed items shrink proportionally to (basis * flex_shrink) down to min.
        deficit = -free_space
        frozen: list[bool] = [False] * len(items)
        min_bounds: list[float] = [0.0] * len(items)
        bases: list[float] = [0.0] * len(items)
        for i, (c, mw, mh) in enumerate(items):
            explicit_min = c.min_height if vertical else c.min_width
            min_m = max(0.0, float(explicit_min)) if explicit_min is not None else 0.0
            min_bounds[i] = min_m
            if c.flex > 0.0:
                bases[i] = min_m
                main_sizes[i] = min_m
                frozen[i] = True
                deficit += min_m
            else:
                basis = mh if vertical else mw
                bases[i] = basis
                main_sizes[i] = basis
                if c.flex_shrink <= 0.0 or basis <= min_m:
                    frozen[i] = True

        # Iteratively freeze items that hit their minimum bound.
        while deficit > 1e-9:
            weight_sum = sum(
                bases[i] * max(0.0, items[i][0].flex_shrink)
                for i in range(len(items))
                if not frozen[i]
            )
            if weight_sum <= 1e-12:
                break
            newly_frozen = False
            absorbed = 0.0
            for i in range(len(items)):
                if frozen[i]:
                    continue
                w = bases[i] * max(0.0, items[i][0].flex_shrink)
                reduction = deficit * (w / weight_sum)
                target = main_sizes[i] - reduction
                if target <= min_bounds[i]:
                    absorbed += main_sizes[i] - min_bounds[i]
                    main_sizes[i] = min_bounds[i]
                    frozen[i] = True
                    newly_frozen = True
                else:
                    absorbed += reduction
                    main_sizes[i] = target
            deficit = max(0.0, deficit - absorbed)
            if not newly_frozen:
                break

    sizes: list[tuple[float, float]] = []
    used_main = 0.0
    for (c, mw, mh), main_sz in zip(items, main_sizes):
        cross_raw = mw if vertical else mh
        min_cross = c.min_width if vertical else c.min_height
        if align == "stretch":
            cross_sz = max(float(min_cross), avail_cross) if min_cross is not None else avail_cross
        else:
            cross_sz = min(avail_cross, cross_raw)
            if min_cross is not None:
                cross_sz = max(float(min_cross), min(avail_cross, cross_sz)) if min_cross <= avail_cross else float(min_cross)
        used_main += main_sz
        sizes.append((cross_sz, main_sz) if vertical else (main_sz, cross_sz))
    return sizes, used_main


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
        flex_wrap: str | bool = "nowrap",
        width: float | None = None,
        height: float | None = None,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 0.0,
        flex_shrink: float = 1.0,
    ) -> None:
        super().__init__(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=flex,
            flex_shrink=flex_shrink,
            children=children,
        )
        self.gap = gap
        self.align = align
        self.justify = justify
        self.flex_wrap: str = (
            "wrap" if (flex_wrap is True or str(flex_wrap).lower() == "wrap") else "nowrap"
        )

    def _attrs_key(self) -> tuple[Any, ...]:
        return (*super()._attrs_key(), self.gap, self.align, self.justify, self.flex_wrap)

    def _split_wrap_lines(
        self, vis: list[UINode], available_w: float, available_h: float
    ) -> list[list[tuple[UINode, float, float]]]:
        avail_main = available_h if self._vertical else available_w
        lines: list[list[tuple[UINode, float, float]]] = []
        current: list[tuple[UINode, float, float]] = []
        line_used = 0.0
        for c in vis:
            mw, mh = c.measure(available_w, available_h)
            item_main = (mh if self._vertical else mw) if c.flex <= 0.0 else (
                max(0.0, float((c.min_height if self._vertical else c.min_width) or 0.0))
            )
            needed = item_main if not current else (self.gap + item_main)
            if current and avail_main > 0.0 and line_used + needed > avail_main + 1e-6:
                lines.append(current)
                current = [(c, mw, mh)]
                line_used = item_main
            else:
                current.append((c, mw, mh))
                line_used += needed
        if current:
            lines.append(current)
        return lines

    def _measure_impl(self, available_w: float, available_h: float) -> tuple[float, float]:
        vis = [c for c in self.children if c.visible]
        if not vis:
            return (self.width or 0.0, self.height or 0.0)
        if self.flex_wrap == "wrap":
            lines = self._split_wrap_lines(vis, available_w, available_h)
            max_line_main = 0.0
            total_cross = self.gap * max(0, len(lines) - 1)
            for line in lines:
                l_main = self.gap * max(0, len(line) - 1)
                l_cross = 0.0
                for c, cw, ch in line:
                    if self._vertical:
                        if c.flex <= 0.0 or c.height is not None:
                            l_main += ch
                        l_cross = max(l_cross, cw)
                    else:
                        if c.flex <= 0.0 or c.width is not None:
                            l_main += cw
                        l_cross = max(l_cross, ch)
                max_line_main = max(max_line_main, l_main)
                total_cross += l_cross
            if self._vertical:
                return (
                    self.width if self.width is not None else total_cross,
                    self.height if self.height is not None else max_line_main,
                )
            return (
                self.width if self.width is not None else max_line_main,
                self.height if self.height is not None else total_cross,
            )

        total_main = self.gap * max(0, len(vis) - 1)
        max_cross = 0.0
        for c in vis:
            cw, ch = c.measure(available_w, available_h)
            if self._vertical:
                if c.flex <= 0.0 or c.height is not None:
                    total_main += ch
                max_cross = max(max_cross, cw if c.width is not None else 0.0)
            else:
                if c.flex <= 0.0 or c.width is not None:
                    total_main += cw
                max_cross = max(max_cross, ch if c.height is not None else 0.0)
        if max_cross == 0.0:
            max_cross = available_w if self._vertical else available_h
        if self._vertical:
            return (
                self.width if self.width is not None else max_cross,
                self.height if self.height is not None else total_main,
            )
        return (
            self.width if self.width is not None else total_main,
            self.height if self.height is not None else max_cross,
        )

    def _layout_line(
        self,
        items: list[tuple[UINode, float, float]],
        bounds_x: float,
        bounds_y: float,
        avail_main: float,
        avail_cross: float,
    ) -> float:
        total_gap = self.gap * max(0, len(items) - 1)
        sizes, used_main = _solve_flex_line(
            items, avail_main, avail_cross, self.gap, self.align, self._vertical
        )
        gap = self.gap
        cursor = 0.0
        free = max(0.0, avail_main - used_main - total_gap)
        if self.justify == "center":
            cursor = free * 0.5
        elif self.justify == "end":
            cursor = free
        elif self.justify == "space_between" and len(items) > 1:
            gap = self.gap + free / (len(items) - 1)

        max_cross_used = 0.0
        for (c, _mw, _mh), (cw, ch) in zip(items, sizes):
            if self._vertical:
                cx = bounds_x + _align_offset(avail_cross, cw, self.align)
                cy = bounds_y + cursor
                c.layout(Rect(cx, cy, cw, ch))
                cursor += ch + gap
                max_cross_used = max(max_cross_used, cw)
            else:
                cx = bounds_x + cursor
                cy = bounds_y + _align_offset(avail_cross, ch, self.align)
                c.layout(Rect(cx, cy, cw, ch))
                cursor += cw + gap
                max_cross_used = max(max_cross_used, ch)
        return max_cross_used

    def _layout_impl(self, bounds: Rect) -> Rect:
        self.rect = bounds
        vis = [c for c in self.children if c.visible]
        if not vis:
            return self.rect

        avail_main = bounds.height if self._vertical else bounds.width
        avail_cross = bounds.width if self._vertical else bounds.height

        if self.flex_wrap == "wrap":
            lines = self._split_wrap_lines(vis, bounds.width, bounds.height)
            if len(lines) == 1:
                self._layout_line(lines[0], bounds.x, bounds.y, avail_main, avail_cross)
                return self.rect
            cross_cursor = 0.0
            for line in lines:
                line_cross = max(
                    (mw if self._vertical else mh) for _c, mw, mh in line
                )
                line_cross = min(avail_cross, line_cross) if avail_cross > 0.0 else line_cross
                if self._vertical:
                    self._layout_line(
                        line, bounds.x + cross_cursor, bounds.y, avail_main, line_cross
                    )
                else:
                    self._layout_line(
                        line, bounds.x, bounds.y + cross_cursor, avail_main, line_cross
                    )
                cross_cursor += line_cross + self.gap
            return self.rect

        measured = [(c, *c.measure(bounds.width, bounds.height)) for c in vis]
        self._layout_line(measured, bounds.x, bounds.y, avail_main, avail_cross)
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
        rows: int | None = None,
        gap_x: float = 12.0,
        gap_y: float = 12.0,
        row_height: float | None = None,
        width: float | None = None,
        height: float | None = None,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 0.0,
        flex_shrink: float = 1.0,
    ) -> None:
        super().__init__(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=flex,
            flex_shrink=flex_shrink,
            children=children,
        )
        self.columns = max(1, columns)
        self.rows = rows
        self.gap_x = gap_x
        self.gap_y = gap_y
        self.row_height = row_height

    def _attrs_key(self) -> tuple[Any, ...]:
        return (*super()._attrs_key(), self.columns, self.rows, self.gap_x, self.gap_y, self.row_height)

    def _row_count(self, visible_count: int) -> int:
        natural = (visible_count + self.columns - 1) // self.columns
        return max(self.rows or 0, natural)

    def _measure_impl(self, available_w: float, available_h: float) -> tuple[float, float]:
        vis = [c for c in self.children if c.visible]
        if not vis:
            return (self.width or 0.0, self.height or 0.0)
        rows = self._row_count(len(vis))
        rh = self.row_height if self.row_height is not None else 48.0
        total_h = rows * rh + max(0, rows - 1) * self.gap_y
        return (
            self.width if self.width is not None else available_w,
            self.height if self.height is not None else total_h,
        )

    def _layout_impl(self, bounds: Rect) -> Rect:
        self.rect = bounds
        vis = [c for c in self.children if c.visible]
        if not vis:
            return self.rect
        cols = self.columns
        cell_w = max(0.0, (bounds.width - self.gap_x * max(0, cols - 1)) / cols)
        rows = self._row_count(len(vis))
        cell_h = (
            self.row_height
            if self.row_height is not None
            else max(0.0, (bounds.height - self.gap_y * max(0, rows - 1)) / max(1, rows))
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
        adjustment: ScrollAdjustment | None = None,
        width: float | None = None,
        height: float | None = None,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 1.0,
        flex_shrink: float = 1.0,
    ) -> None:
        super().__init__(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=flex,
            flex_shrink=flex_shrink,
            draggable=True,
            children=[child],
        )
        self.child = child
        self.scroll_step = scroll_step
        self.show_scrollbar = show_scrollbar
        self.adjustment: ScrollAdjustment = (
            adjustment
            if adjustment is not None
            else ScrollAdjustment(step_increment=scroll_step)
        )
        if adjustment is not None:
            self.adjustment.step_increment = scroll_step

    @property
    def scroll_offset(self) -> float:
        return self.adjustment.value

    @scroll_offset.setter
    def scroll_offset(self, value: float) -> None:
        new_val = max(0.0, float(value))
        if new_val != self.adjustment.value:
            self.adjustment.value = new_val
            self.invalidate_layout()

    @property
    def content_height(self) -> float:
        return self.adjustment.upper

    @content_height.setter
    def content_height(self, value: float) -> None:
        self.adjustment.upper = max(0.0, float(value))

    @property
    def max_scroll(self) -> float:
        return max(0.0, self.adjustment.upper - self.rect.height)

    def _attrs_key(self) -> tuple[Any, ...]:
        return (*super()._attrs_key(), self.scroll_step, self.show_scrollbar, id(self.adjustment))

    def _refresh_callbacks_from(self, other: UINode) -> None:
        if self.children:
            self.child = self.children[0]
        if isinstance(other, ScrollContainer):
            self.adjustment = other.adjustment

    def _has_scrollbar(self) -> bool:
        return self.show_scrollbar and self.max_scroll > 0.0 and self.rect.height > 0.0

    def _in_scrollbar(self, x: float) -> bool:
        return self._has_scrollbar() and x >= self.rect.x + self.rect.width - 12.0

    def _content_width(self) -> float:
        return max(0.0, self.rect.width - (14.0 if self.show_scrollbar else 0.0))

    def scroll_to_top(self) -> None:
        self.adjustment.scroll_to_top()
        self.invalidate_layout()
        self.layout(self.rect)

    def scroll_to_bottom(self) -> None:
        self.adjustment.scroll_to_bottom()
        self.invalidate_layout()
        self.layout(self.rect)

    def scroll_by(self, delta: float) -> None:
        self.adjustment.step_increment = self.scroll_step
        self.adjustment.scroll_by(delta)
        self.invalidate_layout()
        self.layout(self.rect)

    def _set_scroll_from_y(self, y: float) -> None:
        if self.max_scroll <= 0.0 or self.rect.height <= 0.0:
            return
        ratio = max(0.0, min(1.0, (y - self.rect.y) / self.rect.height))
        self.adjustment.value = ratio * self.max_scroll
        self.invalidate_layout()
        self.layout(self.rect)

    def handle_scroll(self, delta: float) -> bool:
        if self.max_scroll <= 0.0:
            return False
        self.scroll_by(delta)
        return True

    def hit_test(self, x: float, y: float) -> UINode | None:
        if not self.visible or not _contains(self.rect, x, y):
            return None
        if self._in_scrollbar(x):
            return self
        return self.child.hit_test(x, y) or self

    def handle_click(self, x: float, y: float) -> bool:
        if not self.visible or not _contains(self.rect, x, y):
            return False
        if self._in_scrollbar(x):
            self._set_scroll_from_y(y)
            return True
        return self.child.handle_click(x, y)

    def handle_drag(self, x: float, y: float) -> bool:
        if self.max_scroll <= 0.0:
            return False
        self._set_scroll_from_y(y)
        return True

    def handle_hover(self, x: float, y: float) -> bool:
        if not self.visible or not _contains(self.rect, x, y):
            self.child.handle_hover(-1e9, -1e9)
            return False
        return self.child.handle_hover(x, y)

    def _layout_impl(self, bounds: Rect) -> Rect:
        self.rect = bounds
        cw = self._content_width() if self.show_scrollbar else bounds.width
        _, ch = self.child.measure(cw, bounds.height)
        self.adjustment.set_range(ch, bounds.height)
        self.child.layout(
            Rect(bounds.x, bounds.y - self.adjustment.value, cw, max(bounds.height, ch))
        )
        return self.rect

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible:
            return
        if self.child.visible:
            if type(self.child).draw is UINode.draw and self.child.children:
                for item in self.child.children:
                    if item.visible and _within_vertical(item.rect, self.rect):
                        item.draw(backend, theme)
            elif _intersects(self.child.rect, self.rect):
                self.child.draw(backend, theme)
        if self._has_scrollbar():
            track_x = self.rect.x + self.rect.width - 8.0
            backend.draw_rect(
                track_x,
                self.rect.y,
                6.0,
                self.rect.height,
                theme.scrollbar_track,
            )
            thumb_h = max(24.0, self.rect.height * (self.rect.height / self.adjustment.upper))
            ratio = self.adjustment.value / self.max_scroll
            thumb_y = self.rect.y + ratio * (self.rect.height - thumb_h)
            backend.draw_rect(track_x, thumb_y, 6.0, thumb_h, theme.accent_color)
        self.paint_dirty = False


class ImageNode(UINode):
    """Leaf node rendering an image asset."""

    def __init__(
        self,
        asset_id: str,
        *,
        width: float | None = None,
        height: float | None = None,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 0.0,
        flex_shrink: float = 1.0,
    ) -> None:
        super().__init__(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=flex,
            flex_shrink=flex_shrink,
        )
        self.asset_id = asset_id

    def _attrs_key(self) -> tuple[Any, ...]:
        return (*super()._attrs_key(), self.asset_id)

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible or not self.asset_id:
            return
        backend.draw_image(self.asset_id, self.rect.x, self.rect.y, self.rect.width, self.rect.height)
        self.paint_dirty = False


class LabelNode(UINode):
    """Leaf node rendering a single line of text."""

    def __init__(
        self,
        text: str,
        *,
        font_size: int | None = None,
        font_role: str = "body",
        color: Color | None = None,
        color_role: str = "text",
        align_x: str = TextAnchor.LEFT,
        anchor_y: str = TextAnchor.MIDDLE,
        bold: bool = False,
        width: float | None = None,
        height: float | None = 28.0,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 0.0,
        flex_shrink: float = 1.0,
    ) -> None:
        super().__init__(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=flex,
            flex_shrink=flex_shrink,
        )
        self._text = text
        self.font_size = font_size
        self.font_role = font_role
        self.color = color
        self.color_role = color_role
        self.align_x = align_x
        self.anchor_y = anchor_y
        self.bold = bold

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        if self._text != value:
            self._text = value
            self.invalidate_layout()

    def _attrs_key(self) -> tuple[Any, ...]:
        return (
            *super()._attrs_key(),
            self._text,
            self.font_size,
            self.font_role,
            self.color,
            self.color_role,
            self.align_x,
            self.anchor_y,
            self.bold,
        )

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible:
            return
        tx = self.rect.x
        if self.align_x == TextAnchor.CENTER:
            tx = self.rect.x + self.rect.width * 0.5
        elif self.align_x == TextAnchor.RIGHT:
            tx = self.rect.x + self.rect.width
        ty = self.rect.y
        if self.anchor_y == TextAnchor.MIDDLE:
            ty = self.rect.y + self.rect.height * 0.5
        elif self.anchor_y == TextAnchor.BOTTOM:
            ty = self.rect.y + self.rect.height
        fs = self.font_size if self.font_size is not None else theme.font_size_for_role(self.font_role)
        col = self.color if self.color is not None else theme.color_for_role(self.color_role)
        backend.draw_text(
            tx,
            ty,
            self._text,
            font_size=fs,
            color=col,
            bold=self.bold,
            anchor_x=self.align_x,
            anchor_y=self.anchor_y,
        )
        self.paint_dirty = False


def _draw_styled_lines(
    backend: UIDrawBackend,
    rect: Rect,
    lines: list[str],
    tx: float,
    anchor_x: str,
    text_color: Color,
    font_size: int,
    *,
    styled: bool = False,
) -> None:
    line_spacing = font_size * 1.35
    start_y = rect.y + (rect.height - len(lines) * line_spacing) / 2.0 + (font_size * 0.4)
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


class ButtonNode(UINode):
    """Interactive leaf button node."""

    def __init__(
        self,
        text: str,
        action: Callable[[], Any] | None = None,
        *,
        enabled: bool = True,
        selected: bool = False,
        voice: str | None = None,
        font_size: int | None = None,
        font_role: str = "body",
        width: float | None = 300.0,
        height: float | None = 48.0,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 0.0,
        flex_shrink: float = 1.0,
        focus_id: str | None = None,
        focus_group: str | None = None,
        default_focus: bool = False,
        default: bool | None = None,
    ) -> None:
        super().__init__(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=flex,
            flex_shrink=flex_shrink,
            focusable=enabled,
            focus_id=focus_id,
            focus_group=focus_group,
            default_focus=default_focus,
            default=default,
        )
        self._text = text
        self.action = action
        self._enabled = enabled
        self._selected = selected
        self.voice = voice
        self.font_size = font_size
        self.font_role = font_role
        self.hovered = False

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        if self._text != value:
            self._text = value
            self.invalidate_layout()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        if self._enabled != value:
            self._enabled = value
            self.focusable = value
            self.invalidate_paint()

    @property
    def selected(self) -> bool:
        return self._selected

    @selected.setter
    def selected(self, value: bool) -> None:
        if self._selected != value:
            self._selected = value
            self.invalidate_paint()

    def _attrs_key(self) -> tuple[Any, ...]:
        return (
            *super()._attrs_key(),
            self._text,
            self._enabled,
            self._selected,
            self.voice,
            self.font_size,
            self.font_role,
        )

    def _refresh_callbacks_from(self, other: UINode) -> None:
        if isinstance(other, ButtonNode):
            self.action = other.action

    def handle_hover(self, x: float, y: float) -> bool:
        self.hovered = self.visible and self._enabled and _contains(self.rect, x, y)
        return self.hovered

    def handle_click(self, x: float, y: float) -> bool:
        if self.visible and self._enabled and _contains(self.rect, x, y):
            if self.action is not None:
                self.action()
            return True
        return False

    def handle_key(self, key_name: str) -> bool:
        if self.visible and self._enabled and key_name in ("enter", "return", "space", "confirm"):
            if self.action is not None:
                self.action()
            return True
        return False

    def _draw_bg(self, backend: UIDrawBackend, theme: ThemeSpec) -> None:
        active = (self.hovered or self.focused) and self._enabled or self._selected
        if not self._enabled and not self._selected:
            fill = Color(
                theme.button_fill.r * 0.7,
                theme.button_fill.g * 0.7,
                theme.button_fill.b * 0.7,
                theme.button_fill.a * 0.75,
            )
            border = Color(
                theme.button_border.r,
                theme.button_border.g,
                theme.button_border.b,
                theme.button_border.a * 0.5,
            )
            bw = theme.border_width
        else:
            fill = theme.button_hover if active else theme.button_fill
            border = (
                theme.accent_color
                if (self.focused or self._selected)
                else theme.button_border
            )
            bw = max(theme.border_width, 2.0) if (self.focused or self._selected) else theme.border_width
        backend.draw_rect(
            self.rect.x,
            self.rect.y,
            self.rect.width,
            self.rect.height,
            fill,
            border_color=border,
            border_width=bw,
        )

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible:
            return
        self._draw_bg(backend, theme)
        fs = self.font_size if self.font_size is not None else theme.font_size_for_role(self.font_role)
        text_col = theme.button_text if (self._enabled or self._selected) else theme.muted_text_color
        lines = self._text.split("\n")
        tx = self.rect.x + self.rect.width * 0.5
        if len(lines) == 1:
            backend.draw_text(
                tx,
                self.rect.y + self.rect.height * 0.5,
                self._text,
                font_size=fs,
                color=text_col,
                anchor_x=TextAnchor.CENTER,
                anchor_y=TextAnchor.MIDDLE,
            )
            self.paint_dirty = False
            return
        _draw_styled_lines(backend, self.rect, lines, tx, TextAnchor.CENTER, text_col, fs)
        self.paint_dirty = False


class SaveSlotNode(ButtonNode):
    """Specialized button node displaying save/load slot metadata and thumbnail."""

    def __init__(
        self,
        text: str,
        action: Callable[[], Any] | None = None,
        *,
        thumbnail: str | None = None,
        thumbnail_path: Any | None = None,
        enabled: bool = True,
        selected: bool = False,
        width: float | None = None,
        height: float | None = None,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 0.0,
        flex_shrink: float = 1.0,
        focus_id: str | None = None,
        focus_group: str | None = None,
        default_focus: bool = False,
        default: bool | None = None,
    ) -> None:
        super().__init__(
            text,
            action,
            enabled=enabled,
            selected=selected,
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=flex,
            flex_shrink=flex_shrink,
            focus_id=focus_id,
            focus_group=focus_group,
            default_focus=default_focus,
            default=default,
        )
        self.thumbnail = thumbnail
        self.thumbnail_path = thumbnail_path

    def _attrs_key(self) -> tuple[Any, ...]:
        return (*super()._attrs_key(), self.thumbnail)

    def _refresh_callbacks_from(self, other: UINode) -> None:
        super()._refresh_callbacks_from(other)
        if isinstance(other, SaveSlotNode):
            self.thumbnail_path = other.thumbnail_path

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible:
            return
        lines = self._text.split("\n")
        if len(lines) <= 1:
            super().draw(backend, theme)
            return
        self._draw_bg(backend, theme)
        fs = self.font_size if self.font_size is not None else theme.font_size_for_role(self.font_role)
        text_col = theme.button_text if (self._enabled or self._selected) else theme.muted_text_color
        pad = max(8.0, 10.0 * (fs / 16.0))
        tx = self.rect.x + max(12.0, 16.0 * (fs / 16.0))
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
        _draw_styled_lines(
            backend, self.rect, lines, tx, TextAnchor.LEFT, text_col, fs, styled=True
        )
        self.paint_dirty = False


class SliderNode(UINode):
    """Interactive horizontal numeric slider node in ``[0.0, 1.0]``."""

    def __init__(
        self,
        value: float = 0.0,
        on_change: Callable[[float], None] | None = None,
        *,
        width: float | None = 300.0,
        height: float | None = 22.0,
        min_width: float | None = None,
        min_height: float | None = None,
        flex: float = 0.0,
        flex_shrink: float = 1.0,
        focus_id: str | None = None,
        focus_group: str | None = None,
        default_focus: bool = False,
        default: bool | None = None,
    ) -> None:
        super().__init__(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            flex=flex,
            flex_shrink=flex_shrink,
            focusable=True,
            draggable=True,
            focus_id=focus_id,
            focus_group=focus_group,
            default_focus=default_focus,
            default=default,
        )
        self._value: float = max(0.0, min(1.0, float(value)))
        self.on_change = on_change

    @property
    def value(self) -> float:
        return self._value

    @value.setter
    def value(self, val: float) -> None:
        clamped = max(0.0, min(1.0, float(val)))
        if self._value != clamped:
            self._value = clamped
            self.invalidate_paint()

    def _attrs_key(self) -> tuple[Any, ...]:
        return (*super()._attrs_key(), round(self._value, 6))

    def _refresh_callbacks_from(self, other: UINode) -> None:
        if isinstance(other, SliderNode):
            self.on_change = other.on_change

    def _set_value(self, new_val: float) -> None:
        self.value = new_val
        if self.on_change is not None:
            self.on_change(self._value)

    def _set_from_x(self, x: float) -> None:
        if self.rect.width <= 0.0:
            return
        self._set_value((x - self.rect.x) / self.rect.width)

    def handle_click(self, x: float, y: float) -> bool:
        if self.visible and _contains(self.rect, x, y):
            self._set_from_x(x)
            return True
        return False

    def handle_drag(self, x: float, y: float) -> bool:
        self._set_from_x(x)
        return True

    def handle_key(self, key_name: str) -> bool:
        if key_name in ("left", "nav_left"):
            self._set_value(self._value - 0.05)
            return True
        if key_name in ("right", "nav_right"):
            self._set_value(self._value + 0.05)
            return True
        return False

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible:
            return
        border_col = theme.accent_color if self.focused else theme.slider_border
        backend.draw_rect(
            self.rect.x,
            self.rect.y,
            self.rect.width,
            self.rect.height,
            theme.button_fill,
            border_color=border_col,
            border_width=2.0 if self.focused else 1.0,
        )
        backend.draw_rect(
            self.rect.x,
            self.rect.y,
            self.rect.width * self._value,
            self.rect.height,
            theme.primary_color,
        )
        knob_w = max(8.0, self.rect.height * 0.45)
        knob_h = self.rect.height + 4.0
        knob_x = max(
            self.rect.x,
            min(
                self.rect.x + self.rect.width - knob_w,
                self.rect.x + self.rect.width * self._value - knob_w / 2.0,
            ),
        )
        backend.draw_rect(
            knob_x,
            self.rect.y - 2.0,
            knob_w,
            knob_h,
            theme.slider_thumb,
            border_color=border_col,
            border_width=1.0,
        )
        self.paint_dirty = False


def _fallback_measure(text: str, *, font_size: int = 14, **_kw: Any) -> tuple[float, float]:
    return (len(text) * float(font_size) * 0.55, float(font_size))


class HistoryEntryNode(UINode):
    """Dialogue backlog row with optional voice replay button and rollback click target."""

    def __init__(
        self,
        *,
        speaker: str | None,
        emotion: str | None,
        text: str,
        voice_button: ButtonNode | None = None,
        on_activate: Callable[[], bool] | None = None,
        max_lines: int = 3,
        min_row_height: float = 65.0,
        line_pad_y: float = 15.0,
        voice_col_width: float = 40.0,
        font_size: int = 14,
        focus_id: str | None = None,
        focus_group: str | None = None,
    ) -> None:
        children = [voice_button] if voice_button is not None else []
        super().__init__(children=children, focus_id=focus_id, focus_group=focus_group)
        self.speaker = speaker
        self.emotion = emotion
        self.text = text
        self.voice_button = voice_button
        self.on_activate = on_activate
        self.max_lines = max_lines
        self.min_row_height = min_row_height
        self.line_pad_y = line_pad_y
        self.voice_col_width = voice_col_width
        self.font_size = font_size
        self._measure_fn: Callable[..., tuple[float, float]] = _fallback_measure
        self._cached_lines: list[str] = [text]
        self._cached_spk_w: float = 0.0
        self._cached_col_w: float = 0.0
        self._cached_key: tuple[float, int, int] | None = None

    def _attrs_key(self) -> tuple[Any, ...]:
        return (
            *super()._attrs_key(),
            self.speaker,
            self.emotion,
            self.text,
            self.max_lines,
            self.min_row_height,
            self.line_pad_y,
            self.voice_col_width,
            self.font_size,
        )

    def _refresh_callbacks_from(self, other: UINode) -> None:
        self.voice_button = (
            self.children[0] if self.children and isinstance(self.children[0], ButtonNode) else None
        )
        if isinstance(other, HistoryEntryNode):
            self.on_activate = other.on_activate

    def _speaker_label(self) -> str:
        if not self.speaker:
            return ""
        return f"{self.speaker} ({self.emotion})" if self.emotion else self.speaker

    def _compute_wrap(
        self, available_w: float, font_size: int, measure_fn: Callable[..., tuple[float, float]]
    ) -> tuple[list[str], float, float]:
        max_w = max(100.0, available_w - self.voice_col_width)
        spk = self._speaker_label()
        spk_w = 0.0
        col_w = 0.0
        avail_w = max_w
        if spk:
            spk_w = measure_fn(spk, font_size=font_size, bold=True)[0] or len(spk) * 9.0
            col_w = measure_fn(": ", font_size=font_size)[0] or 12.0
            avail_w = max(100.0, max_w - spk_w - col_w)
        wrapped = get_wrapped_lines(self.text, avail_w, measure_fn, font_size=font_size)
        lines = [w[0] if isinstance(w, tuple) else w for w in wrapped] or [self.text]
        return lines, spk_w, col_w

    def sync_measure(
        self, measure_fn: Callable[..., tuple[float, float]], font_size: int
    ) -> bool:
        """Re-wrap text with ``measure_fn``; return True if rendered height changed."""
        self._measure_fn = measure_fn
        self.font_size = font_size
        old_count = min(len(self._cached_lines), self.max_lines)
        key = (round(self.rect.width, 1), font_size, id(measure_fn))
        if self._cached_key != key and self.rect.width > 0.0:
            self._cached_lines, self._cached_spk_w, self._cached_col_w = self._compute_wrap(
                self.rect.width, font_size, measure_fn
            )
            self._cached_key = key
            self.invalidate_layout()
        return min(len(self._cached_lines), self.max_lines) != old_count

    def _measure_impl(self, available_w: float, available_h: float) -> tuple[float, float]:
        lines, spk_w, col_w = self._compute_wrap(available_w, self.font_size, self._measure_fn)
        self._cached_lines = lines
        self._cached_spk_w = spk_w
        self._cached_col_w = col_w
        self._cached_key = (round(available_w, 1), self.font_size, id(self._measure_fn))
        line_h = float(self.font_size) * 1.35
        row_h = max(
            self.min_row_height,
            min(len(lines), self.max_lines) * line_h + self.line_pad_y,
        )
        return (available_w, row_h)

    def _layout_impl(self, bounds: Rect) -> Rect:
        self.rect = bounds
        if self.voice_button is not None:
            bw = self.voice_button.width if self.voice_button.width is not None else 32.0
            bh = self.voice_button.height if self.voice_button.height is not None else 28.0
            self.voice_button.layout(Rect(bounds.x, bounds.y, bw, bh))
        return self.rect

    def handle_click(self, x: float, y: float) -> bool:
        if not self.visible or not _contains(self.rect, x, y):
            return False
        if self.voice_button is not None and self.voice_button.handle_click(x, y):
            return True
        if self.on_activate is not None:
            return bool(self.on_activate())
        return False

    def draw(self, backend: UIDrawBackend, theme: ThemeSpec = DEFAULT_THEME) -> None:
        if not self.visible:
            return
        if self.voice_button is not None and self.voice_button.visible:
            self.voice_button.draw(backend, theme)
        fs = theme.small_font_size
        self.sync_measure(backend.measure_text, fs)
        line_h = float(fs) * 1.35
        title_x = self.rect.x + self.voice_col_width
        curr_y = self.rect.y + 4.0
        spk = self._speaker_label()
        if spk:
            backend.draw_text(
                title_x, curr_y, spk, color=theme.accent_color, font_size=fs, bold=True
            )
            backend.draw_text(
                title_x + self._cached_spk_w,
                curr_y,
                ": ",
                color=theme.accent_color,
                font_size=fs,
            )
            text_x = title_x + self._cached_spk_w + self._cached_col_w
            text_col = theme.text_color
        else:
            text_x = title_x
            text_col = theme.muted_text_color
        for line_idx, line_str in enumerate(self._cached_lines[: self.max_lines]):
            backend.draw_text(
                text_x, curr_y + line_idx * line_h, line_str, color=text_col, font_size=fs
            )
        self.paint_dirty = False
