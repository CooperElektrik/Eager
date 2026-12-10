"""Easing functions, animation timeline/tweens, and resolution/viewport layout."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Protocol, TypeAlias, runtime_checkable

from eager.core.types import Color, Rect, ScaleMode, Vec2

logger = logging.getLogger(__name__)
EasingFunc: TypeAlias = Callable[[float], float]
PositionFactory: TypeAlias = Callable[[int, int], Vec2]

__all__ = [
    "EASING_MAP",
    "EasingFunc",
    "IdentifiableAsset",
    "IdentifiableElement",
    "LayoutResolver",
    "PositionFactory",
    "Timeline",
    "Tween",
    "ViewportTransform",
    "ease_in_back",
    "ease_in_bounce",
    "ease_in_cubic",
    "ease_in_expo",
    "ease_in_out_back",
    "ease_in_out_bounce",
    "ease_in_out_cubic",
    "ease_in_out_expo",
    "ease_in_out_quad",
    "ease_in_out_quart",
    "ease_in_out_sine",
    "ease_in_quad",
    "ease_in_quart",
    "ease_in_sine",
    "ease_out_back",
    "ease_out_bounce",
    "ease_out_cubic",
    "ease_out_expo",
    "ease_out_quad",
    "ease_out_quart",
    "ease_out_sine",
    "get_easing",
    "linear",
    "scale_font_size",
]


def _rev(f: EasingFunc) -> EasingFunc:
    return lambda t: 1.0 - f(1.0 - t)


def _in_out(f_in: EasingFunc, f_out: EasingFunc) -> EasingFunc:
    return lambda t: 0.5 * f_in(2.0 * t) if t < 0.5 else 0.5 * (1.0 + f_out(2.0 * t - 1.0))


def linear(t: float) -> float:
    return t


def ease_in_quad(t: float) -> float:
    return t * t


ease_out_quad = _rev(ease_in_quad)
ease_in_out_quad = _in_out(ease_in_quad, ease_out_quad)


def ease_in_cubic(t: float) -> float:
    return t * t * t


ease_out_cubic = _rev(ease_in_cubic)
ease_in_out_cubic = _in_out(ease_in_cubic, ease_out_cubic)


def ease_in_quart(t: float) -> float:
    return t * t * t * t


ease_out_quart = _rev(ease_in_quart)
ease_in_out_quart = _in_out(ease_in_quart, ease_out_quart)


def ease_in_sine(t: float) -> float:
    return 1.0 - math.cos((t * math.pi) / 2.0)


ease_out_sine = _rev(ease_in_sine)
ease_in_out_sine = _in_out(ease_in_sine, ease_out_sine)


def ease_in_expo(t: float) -> float:
    return 0.0 if t <= 0.0 else math.pow(2.0, 10.0 * (t - 1.0))


ease_out_expo = _rev(ease_in_expo)
ease_in_out_expo = _in_out(ease_in_expo, ease_out_expo)


def ease_in_back(t: float, s: float = 1.70158) -> float:
    return t * t * ((s + 1.0) * t - s)


def ease_out_back(t: float, s: float = 1.70158) -> float:
    t1 = t - 1.0
    return t1 * t1 * ((s + 1.0) * t1 + s) + 1.0


def ease_in_out_back(t: float, s: float = 1.70158) -> float:
    s2, t2 = s * 1.525, t * 2.0
    if t2 < 1.0:
        return 0.5 * (t2 * t2 * ((s2 + 1.0) * t2 - s2))
    t3 = t2 - 2.0
    return 0.5 * (t3 * t3 * ((s2 + 1.0) * t3 + s2) + 2.0)


def ease_out_bounce(t: float) -> float:
    n1, d1 = 7.5625, 2.75
    if t < 1.0 / d1:
        return n1 * t * t
    if t < 2.0 / d1:
        t1 = t - 1.5 / d1
        return n1 * t1 * t1 + 0.75
    if t < 2.5 / d1:
        t2 = t - 2.25 / d1
        return n1 * t2 * t2 + 0.9375
    t3 = t - 2.625 / d1
    return n1 * t3 * t3 + 0.984375


ease_in_bounce = _rev(ease_out_bounce)
ease_in_out_bounce = _in_out(ease_in_bounce, ease_out_bounce)

EASING_MAP: dict[str, EasingFunc] = {
    name: obj for name, obj in globals().items() if name == "linear" or name.startswith("ease_")
}


def get_easing(name_or_func: str | EasingFunc | None) -> EasingFunc:
    """Retrieve an easing function by name, or return the function if already callable.

    ``None`` resolves to ``linear``. Names are normalized (strip/lower,
    ``-`` -> ``_``); unknown names raise :class:`ValueError`.
    """
    if name_or_func is None:
        return linear
    if callable(name_or_func):
        return name_or_func
    if (func := EASING_MAP.get(name_or_func.strip().lower().replace("-", "_"))) is not None:
        return func
    logger.debug(
        "Unknown easing function requested: %r (available: %s)", name_or_func, sorted(EASING_MAP)
    )
    raise ValueError(f"Unknown easing function: '{name_or_func}'")


@runtime_checkable
class IdentifiableElement(Protocol):
    element_id: str


@runtime_checkable
class IdentifiableAsset(Protocol):
    asset_id: str


@dataclass
class Tween:
    """An active parameter interpolation targeting an object property."""

    target: Any
    property_name: str
    start_value: Any
    end_value: Any
    duration: float
    easing: EasingFunc = linear
    delay: float = 0.0
    elapsed: float = 0.0
    on_complete: Callable[[], Any] | None = None
    on_update: Callable[[Any], Any] | None = None
    finished: bool = False
    metadata: Any = None

    def finish(self) -> None:
        if self.finished:
            return
        self.finished = True
        self._apply_value(self.end_value)
        if self.on_update is not None:
            self.on_update(self.end_value)
        if self.on_complete is not None:
            self.on_complete()

    def update(self, dt: float) -> bool:
        if self.finished:
            return False
        self.elapsed += dt
        if self.elapsed < self.delay:
            return True
        active_time = self.elapsed - self.delay
        if self.duration <= 0.0 or active_time >= self.duration:
            self.finish()
            return False
        current_val = self._interpolate(
            self.start_value,
            self.end_value,
            self.easing(max(0.0, min(1.0, active_time / self.duration))),
        )
        self._apply_value(current_val)
        if self.on_update is not None:
            self.on_update(current_val)
        return True

    def _interpolate(self, start: Any, end: Any, t: float) -> Any:
        if isinstance(start, (Vec2, Color)) and type(start) is type(end):
            return start.lerp(end, t)
        if isinstance(start, (int, float)) and isinstance(end, (int, float)):
            return float(start) + (float(end) - float(start)) * t
        return end if t >= 1.0 else start

    def _apply_value(self, val: Any) -> None:
        if hasattr(self.target, self.property_name):
            setattr(self.target, self.property_name, val)
        elif isinstance(self.target, dict):
            self.target[self.property_name] = val


class Timeline:
    """Manages concurrent tweens and drives animation updates."""

    def __init__(self) -> None:
        self._tweens: list[Tween] = []

    @property
    def active_count(self) -> int:
        return len(self._tweens)

    def active_tweens(self) -> list[dict[str, Any]]:
        summaries: list[dict[str, Any]] = []
        for tw in self._tweens:
            prog = (
                1.0
                if tw.duration <= 0.0
                else min(1.0, max(0.0, tw.elapsed - tw.delay) / tw.duration)
            )
            rem, t = max(0.0, tw.duration - (tw.elapsed - tw.delay)), tw.target
            tid = (
                t.element_id
                if isinstance(t, IdentifiableElement)
                else (t.asset_id if isinstance(t, IdentifiableAsset) else repr(t)[:80])
            )
            summaries.append(
                {
                    "target": tid,
                    "property": tw.property_name,
                    "progress": round(prog, 4),
                    "duration": round(tw.duration, 4),
                    "remaining": round(rem, 4),
                    "delay": round(tw.delay, 4),
                }
            )
        return summaries

    def iter_tweens(self) -> Iterator[Tween]:
        """Yield live ``Tween`` objects (a snapshot list — safe to iterate
        while tweens are added/removed). Public counterpart to the private
        ``_tweens`` list for callers that need the objects themselves
        (``active_tweens()`` returns summary dicts only)."""
        return iter(list(self._tweens))

    def add_tween(
        self,
        target: Any,
        property_name: str,
        end_value: Any,
        duration: float,
        *,
        start_value: Any = None,
        easing: EasingFunc = linear,
        delay: float = 0.0,
        on_complete: Callable[[], Any] | None = None,
        on_update: Callable[[Any], Any] | None = None,
        metadata: Any = None,
    ) -> Tween:
        if start_value is None:
            if hasattr(target, property_name):
                start_value = getattr(target, property_name)
            elif isinstance(target, dict):
                start_value = target.get(property_name)
            else:
                raise AttributeError(f"Cannot read initial property '{property_name}' from target")
        tween = Tween(
            target,
            property_name,
            start_value,
            end_value,
            max(0.0, duration),
            easing,
            max(0.0, delay),
            on_complete=on_complete,
            on_update=on_update,
            metadata=metadata,
        )
        self.cancel_tweens_for(target, property_name)
        if duration <= 0.0 and delay <= 0.0:
            tween.update(0.0)
            return tween
        self._tweens.append(tween)
        return tween

    def cancel_tweens_for(self, target: Any, property_name: str | None = None) -> None:
        remaining: list[Tween] = []
        for t in self._tweens:
            if t.target is target and (property_name is None or t.property_name == property_name):
                t.finished = True
            else:
                remaining.append(t)
        self._tweens = remaining

    def has_tweens(self, target: Any = None) -> bool:
        return (
            bool(self._tweens) if target is None else any(t.target is target for t in self._tweens)
        )

    def update(self, dt: float) -> None:
        if not self._tweens:
            return
        for tween in list(self._tweens):
            if not tween.finished:
                tween.update(dt)
        self._tweens = [t for t in self._tweens if not t.finished]

    def finish_all(self) -> None:
        iterations = 0
        while self._tweens and iterations < 100:
            iterations += 1
            current = list(self._tweens)
            self._tweens.clear()
            for tween in current:
                if not tween.finished:
                    tween.finish()

    def flush(self) -> None:
        self.finish_all()

    def clear(self) -> None:
        for t in self._tweens:
            t.finished = True
        self._tweens.clear()


@dataclass(frozen=True, slots=True)
class ViewportTransform:
    """Coordinate transformation between virtual stage space and physical window pixels."""

    scale_x: float
    scale_y: float
    offset_x: float
    offset_y: float
    viewport_width: float
    viewport_height: float

    @property
    def scale(self) -> float:
        return self.scale_x

    @property
    def dest_rect(self) -> Rect:
        return Rect(self.offset_x, self.offset_y, self.viewport_width, self.viewport_height)

    def virtual_to_screen(self, v_pos: Vec2 | tuple[float, float]) -> Vec2:
        vx, vy = (v_pos.x, v_pos.y) if isinstance(v_pos, Vec2) else v_pos
        return Vec2(self.offset_x + vx * self.scale_x, self.offset_y + vy * self.scale_y)

    def to_screen(self, x: float, y: float) -> tuple[float, float]:
        return self.virtual_to_screen((x, y)).to_tuple()

    def screen_to_virtual(self, s_pos: Vec2 | tuple[float, float]) -> Vec2:
        sx, sy = (s_pos.x, s_pos.y) if isinstance(s_pos, Vec2) else s_pos
        return Vec2((sx - self.offset_x) / self.scale_x, (sy - self.offset_y) / self.scale_y)

    def to_virtual(self, x: float, y: float) -> tuple[float, float]:
        return self.screen_to_virtual((x, y)).to_tuple()


class LayoutResolver:
    """Manages virtual stage resolution, semantic named positions, and viewport scaling."""

    STANDARD_CHARACTER_POSITIONS: tuple[str, ...] = (
        "left",
        "center_left",
        "center",
        "center_right",
        "right",
        "far_left",
        "far_right",
        "offscreen_left",
        "offscreen_right",
        "offscreen_top",
        "offscreen_bottom",
    )

    def __init__(
        self, virtual_width: int = 1920, virtual_height: int = 1080, ground_y: float = 1080.0
    ) -> None:
        self.virtual_width, self.virtual_height, self.ground_y = (
            virtual_width,
            virtual_height,
            ground_y,
        )
        self._custom_positions: dict[str, Vec2 | PositionFactory] = {}

    def register_position(
        self, name: str, pos: Vec2 | tuple[float, float] | PositionFactory
    ) -> None:
        self._custom_positions[name.strip().lower().replace("-", "_")] = (
            pos if callable(pos) else Vec2.from_value(pos)
        )

    def resolve_position(
        self, position: str | Vec2 | tuple[float, float], *, default_y: float | None = None
    ) -> Vec2:
        """Resolve a position specification (name or coordinates) to a concrete virtual Vec2."""
        if isinstance(position, Vec2):
            return position
        if isinstance(position, (tuple, list)):
            return Vec2.from_value(position)
        name = position.strip().lower().replace("-", "_")
        if name in self._custom_positions:
            val = self._custom_positions[name]
            return val(self.virtual_width, self.virtual_height) if callable(val) else val
        gy, w, h = (
            (default_y if default_y is not None else self.ground_y),
            float(self.virtual_width),
            float(self.virtual_height),
        )
        named = {
            "left": Vec2(w * 0.25, gy),
            "center_left": Vec2(w * 0.375, gy),
            "center": Vec2(w * 0.50, gy),
            "center_right": Vec2(w * 0.625, gy),
            "right": Vec2(w * 0.75, gy),
            "far_left": Vec2(w * 0.10, gy),
            "far_right": Vec2(w * 0.90, gy),
            "offscreen_left": Vec2(-w * 0.25, gy),
            "offscreen_right": Vec2(w * 1.25, gy),
            "offscreen_top": Vec2(w * 0.50, -h * 0.25),
            "offscreen_bottom": Vec2(w * 0.50, h * 1.25),
            "top_left": Vec2(0.0, 0.0),
            "top_center": Vec2(w * 0.5, 0.0),
            "top_right": Vec2(w, 0.0),
            "middle_left": Vec2(0.0, h * 0.5),
            "middle_center": Vec2(w * 0.5, h * 0.5),
            "middle_right": Vec2(w, h * 0.5),
            "bottom_left": Vec2(0.0, h),
            "bottom_center": Vec2(w * 0.5, h),
            "bottom_right": Vec2(w, h),
        }
        if name in named:
            return named[name]
        if "," in name:
            try:
                return Vec2(*(float(p.strip()) for p in name.split(",", 1)))
            except ValueError:
                pass
        return Vec2(w * 0.5, gy)

    def compute_viewport(
        self, screen_width: int, screen_height: int, mode: ScaleMode = ScaleMode.LETTERBOX
    ) -> ViewportTransform:
        """Compute virtual-to-screen transform for a target window size."""
        vw, vh, sw, sh = (
            float(self.virtual_width),
            float(self.virtual_height),
            float(screen_width),
            float(screen_height),
        )
        sx_r, sy_r = sw / vw, sh / vh
        if mode == ScaleMode.STRETCH:
            sx, sy = sx_r, sy_r
        else:
            sx = sy = (
                max(sx_r, sy_r)
                if mode == ScaleMode.CROP
                else (
                    sx_r
                    if mode == ScaleMode.FIT_WIDTH
                    else (sy_r if mode == ScaleMode.FIT_HEIGHT else min(sx_r, sy_r))
                )
            )
        view_w, view_h = vw * sx, vh * sy
        return ViewportTransform(sx, sy, (sw - view_w) / 2.0, (sh - view_h) / 2.0, view_w, view_h)

    compute_viewport_transform = compute_viewport


def scale_font_size(base_size: float, viewport_height: int) -> int:
    """Scale a base font size proportionally with viewport height (reference 720p)."""
    return max(1, round(float(base_size) * (float(viewport_height) / 720.0)))
