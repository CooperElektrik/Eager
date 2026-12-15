"""Core geometry and color types for Eager."""

from __future__ import annotations

import logging
import math
import string
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

__all__ = [
    "BLACK",
    "BLUE",
    "CHARACTER_KNOWN_KEYS",
    "GREEN",
    "RED",
    "TRANSPARENT",
    "WHITE",
    "Anchor",
    "AssetSecurityError",
    "AudioError",
    "BackendError",
    "CharacterConfig",
    "Color",
    "ColorParseError",
    "EagerCoreError",
    "EagerGraphicsError",
    "Rect",
    "RenderError",
    "ScaleMode",
    "StorageError",
    "TransitionKind",
    "Vec2",
    "make_lazy_getattr",
    "resolve_character_id",
]
logger = logging.getLogger(__name__)


def _num(val: object, label: str, err_cls: type[Exception] = ValueError) -> float:
    if not isinstance(val, (int, float, str)):
        raise TypeError(f"{label} must be numbers or numeric strings")
    try:
        return float(val)
    except ValueError as err:
        raise err_cls(f"{label} could not be converted to float: {err}") from err


@dataclass(frozen=True, slots=True)
class Vec2:
    """Immutable 2D vector for coordinates, offsets, and scales."""

    x: float
    y: float

    @staticmethod
    def _coerce_xy(other: object) -> tuple[float, float] | None:
        if isinstance(other, Vec2):
            return (other.x, other.y)
        if isinstance(other, (tuple, list)) and len(other) == 2:
            try:
                return (float(other[0]), float(other[1]))
            except (TypeError, ValueError):
                return None
        return None

    def __add__(self, other: object) -> Vec2:
        return (
            Vec2(self.x + xy[0], self.y + xy[1])
            if (xy := self._coerce_xy(other)) is not None
            else NotImplemented
        )

    def __radd__(self, other: object) -> Vec2:
        return self.__add__(other)

    def __sub__(self, other: object) -> Vec2:
        return (
            Vec2(self.x - xy[0], self.y - xy[1])
            if (xy := self._coerce_xy(other)) is not None
            else NotImplemented
        )

    def __rsub__(self, other: object) -> Vec2:
        if (
            isinstance(other, (tuple, list))
            and len(other) == 2
            and (xy := self._coerce_xy(other)) is not None
        ):
            return Vec2(xy[0] - self.x, xy[1] - self.y)
        return NotImplemented

    def __mul__(self, scalar: object) -> Vec2:
        return (
            Vec2(self.x * scalar, self.y * scalar)
            if isinstance(scalar, (int, float))
            else NotImplemented
        )

    def __rmul__(self, scalar: object) -> Vec2:
        return self.__mul__(scalar)

    def __truediv__(self, scalar: object) -> Vec2:
        if not isinstance(scalar, (int, float)):
            return NotImplemented
        if scalar == 0:
            raise ZeroDivisionError("Cannot divide Vec2 by zero")
        return Vec2(self.x / scalar, self.y / scalar)

    def __neg__(self) -> Vec2:
        return Vec2(-self.x, -self.y)

    def lerp(self, target: Vec2, t: float) -> Vec2:
        return Vec2(self.x + (target.x - self.x) * t, self.y + (target.y - self.y) * t)

    def distance_to(self, other: Vec2) -> float:
        return math.hypot(self.x - other.x, self.y - other.y)

    def to_tuple(self) -> tuple[float, float]:
        return (self.x, self.y)

    def to_dict(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y}

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Vec2:
        if not isinstance(data, Mapping):
            raise TypeError(f"Vec2.from_dict expects a Mapping, got {type(data).__name__}")
        if "x" not in data or "y" not in data:
            raise KeyError(
                f"Vec2.from_dict requires 'x' and 'y' keys, got keys: {list(data.keys())}"
            )
        return cls(_num(data["x"], "Vec2 coordinates"), _num(data["y"], "Vec2 coordinates"))

    @classmethod
    def from_value(cls, val: Vec2 | tuple[float, float] | list[float] | float) -> Vec2:
        if isinstance(val, Vec2):
            return val
        return (
            cls(float(val[0]), float(val[1]))
            if isinstance(val, (tuple, list))
            else cls(float(val), float(val))
        )


_NAMED_COLORS: dict[str, tuple[float, float, float, float]] = {
    "white": (1.0, 1.0, 1.0, 1.0),
    "black": (0.0, 0.0, 0.0, 1.0),
    "red": (1.0, 0.0, 0.0, 1.0),
    "green": (0.0, 1.0, 0.0, 1.0),
    "blue": (0.0, 0.0, 1.0, 1.0),
    "yellow": (1.0, 1.0, 0.0, 1.0),
    "cyan": (0.0, 1.0, 1.0, 1.0),
    "magenta": (1.0, 0.0, 1.0, 1.0),
    "transparent": (0.0, 0.0, 0.0, 0.0),
}


@dataclass(frozen=True, slots=True)
class Color:
    """Immutable RGBA color with normalized float components [0.0, 1.0]."""

    r: float
    g: float
    b: float
    a: float = 1.0

    def __post_init__(self) -> None:
        for ch in ("r", "g", "b", "a"):
            object.__setattr__(self, ch, max(0.0, min(1.0, float(getattr(self, ch)))))

    def with_alpha(self, alpha: float) -> Color:
        return Color(self.r, self.g, self.b, alpha)

    def lerp(self, target: Color, t: float) -> Color:
        return Color(
            self.r + (target.r - self.r) * t,
            self.g + (target.g - self.g) * t,
            self.b + (target.b - self.b) * t,
            self.a + (target.a - self.a) * t,
        )

    def to_rgba_bytes(self) -> tuple[int, int, int, int]:
        return (round(self.r * 255), round(self.g * 255), round(self.b * 255), round(self.a * 255))

    def to_hex(self, include_alpha: bool = True) -> str:
        r, g, b, a = self.to_rgba_bytes()
        return (
            f"#{r:02x}{g:02x}{b:02x}{a:02x}"
            if include_alpha and a < 255
            else f"#{r:02x}{g:02x}{b:02x}"
        )

    def to_dict(self) -> dict[str, float]:
        return {"r": self.r, "g": self.g, "b": self.b, "a": self.a}

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Color:
        if not isinstance(data, Mapping):
            raise TypeError(f"Color.from_dict expects a Mapping, got {type(data).__name__}")
        if missing := [k for k in ("r", "g", "b") if k not in data]:
            raise KeyError(
                f"Color.from_dict missing required keys {missing}, got keys: {list(data.keys())}"
            )
        return cls(
            *(
                _num(v, "Color channels", ColorParseError)
                for v in (data["r"], data["g"], data["b"], data.get("a", 1.0))
            )
        )

    @classmethod
    def from_hex(cls, hex_str: str) -> Color:
        """Parse hex color string (e.g. '#fff', '#ffffff', '#ffffff80', 'black')."""
        lower = hex_str.lower().strip()
        if lower in _NAMED_COLORS:
            return cls(*_NAMED_COLORS[lower])
        s = lower.removeprefix("#")
        if not s or not all(ch in string.hexdigits for ch in s):
            raise ColorParseError(f"Invalid hex color string: '{hex_str}'")
        if len(s) in (3, 4):
            s = "".join(ch * 2 for ch in s)
        if len(s) == 6:
            s += "ff"
        if len(s) == 8:
            return cls(*(int(s[i : i + 2], 16) / 255.0 for i in (0, 2, 4, 6)))
        raise ColorParseError(f"Invalid hex color string: '{hex_str}'")

    @classmethod
    def from_bytes(cls, r: int, g: int, b: int, a: int = 255) -> Color:
        return cls(r / 255.0, g / 255.0, b / 255.0, a / 255.0)


WHITE, BLACK, TRANSPARENT = (
    Color(1.0, 1.0, 1.0, 1.0),
    Color(0.0, 0.0, 0.0, 1.0),
    Color(0.0, 0.0, 0.0, 0.0),
)
RED, GREEN, BLUE = Color(1.0, 0.0, 0.0, 1.0), Color(0.0, 1.0, 0.0, 1.0), Color(0.0, 0.0, 1.0, 1.0)


@dataclass(frozen=True, slots=True)
class Rect:
    """Axis-aligned rectangle in 2D space."""

    x: float
    y: float
    width: float
    height: float

    @property
    def left(self) -> float:
        return self.x

    @property
    def top(self) -> float:
        return self.y

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    @property
    def center(self) -> Vec2:
        return Vec2(self.x + self.width / 2.0, self.y + self.height / 2.0)

    def contains(self, point: Vec2 | tuple[float, float]) -> bool:
        px, py = (point.x, point.y) if isinstance(point, Vec2) else point
        return self.left <= px <= self.right and self.top <= py <= self.bottom

    def intersects(self, other: Rect) -> bool:
        return not (
            self.right < other.left
            or self.left > other.right
            or self.bottom < other.top
            or self.top > other.bottom
        )


class Anchor(str, Enum):
    """Anchor alignment reference point within an element's bounding box."""

    TOP_LEFT, TOP_CENTER, TOP_RIGHT = "top_left", "top_center", "top_right"
    CENTER_LEFT, CENTER, CENTER_RIGHT = "center_left", "center", "center_right"
    BOTTOM_LEFT, BOTTOM_CENTER, BOTTOM_RIGHT = "bottom_left", "bottom_center", "bottom_right"

    def get_offset_factor(self) -> tuple[float, float]:
        return _ANCHOR_OFFSETS[self]

    @classmethod
    def from_str(cls, val: str) -> Anchor:
        clean = val.strip().lower().replace("-", "_")
        for member in cls:
            if member.value == clean or member.name.lower() == clean:
                return member
        aliases = {
            "top": Anchor.TOP_CENTER,
            "bottom": Anchor.BOTTOM_CENTER,
            "left": Anchor.CENTER_LEFT,
            "right": Anchor.CENTER_RIGHT,
            "middle": Anchor.CENTER,
        }
        if clean in aliases:
            return aliases[clean]
        raise ValueError(f"Unknown anchor value: '{val}'")


_ANCHOR_OFFSETS: dict[Anchor, tuple[float, float]] = {
    Anchor.TOP_LEFT: (0.0, 0.0),
    Anchor.TOP_CENTER: (0.5, 0.0),
    Anchor.TOP_RIGHT: (1.0, 0.0),
    Anchor.CENTER_LEFT: (0.0, 0.5),
    Anchor.CENTER: (0.5, 0.5),
    Anchor.CENTER_RIGHT: (1.0, 0.5),
    Anchor.BOTTOM_LEFT: (0.0, 1.0),
    Anchor.BOTTOM_CENTER: (0.5, 1.0),
    Anchor.BOTTOM_RIGHT: (1.0, 1.0),
}


class ScaleMode(str, Enum):
    """Viewport scaling mode when mapping virtual stage to screen dimensions."""

    LETTERBOX, STRETCH, CROP, FIT_WIDTH, FIT_HEIGHT = (
        "letterbox",
        "stretch",
        "crop",
        "fit_width",
        "fit_height",
    )

    @classmethod
    def from_str(cls, val: str) -> ScaleMode:
        """Parse a scale mode name or alias (``"cover"`` -> ``CROP``)."""
        clean = val.strip().lower().replace("-", "_")
        if clean == "cover":
            return cls.CROP
        for member in cls:
            if member.value == clean or member.name.lower() == clean:
                return member
        raise ValueError(f"Unknown scale mode value: '{val}'")


class TransitionKind(str, Enum):
    """Standard visual transition types."""

    CUT, FADE, CROSSFADE, DISSOLVE = "cut", "fade", "crossfade", "dissolve"
    SLIDE_LEFT, SLIDE_RIGHT, SLIDE_UP, SLIDE_DOWN = (
        "slide_left",
        "slide_right",
        "slide_up",
        "slide_down",
    )
    WIPE_LEFT, WIPE_RIGHT, IRIS = "wipe_left", "wipe_right", "iris"

    @classmethod
    def from_str(cls, val: str) -> TransitionKind:
        clean = val.strip().lower().replace("-", "_")
        match = next((m for m in cls if m.value == clean or m.name.lower() == clean), None)
        if match is not None:
            return match
        logger.warning("Unknown transition kind %r; falling back to 'cut'", val)
        return cls.CUT


# ── Exceptions ───────────────────────────────────────────────────────────────


class EagerCoreError(Exception):
    """Base exception for all errors raised within eager.core."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args)
        for key, value in kwargs.items():
            setattr(self, key, value)


class AudioError(EagerCoreError):
    """Raised when an audio operation, asset resolution, or backend fails."""


class ColorParseError(EagerCoreError):
    """Raised when parsing or constructing a Color fails."""


class StorageError(EagerCoreError):
    """Raised when atomic write or persistent storage operations fail."""


class BackendError(EagerCoreError):
    """Base exception for backend initialization, rendering, and asset errors."""


class EagerGraphicsError(EagerCoreError):
    """Base exception for all errors raised within presentation/rendering layers."""


class RenderError(EagerGraphicsError, RuntimeError):  # pyright: ignore[reportUnsafeMultipleInheritance]
    """Raised when a rendering or compositor operation fails."""


class AssetSecurityError(EagerGraphicsError, ValueError):  # pyright: ignore[reportUnsafeMultipleInheritance]
    """Raised when an asset path traversal or security violation is detected."""


# ── Characters ───────────────────────────────────────────────────────────────

CHARACTER_KNOWN_KEYS: frozenset[str] = frozenset(
    {
        "asset_prefix",
        "default_expression",
        "default_position",
        "side_image",
        "color",
        "voice_tag",
        "text_sound",
    }
)


def resolve_character_id(raw_speaker: str, characters: Any) -> str | None:
    """Resolve a raw speaker string by character ID or case-insensitive display name."""
    if not (clean := raw_speaker.strip()):
        return None
    if (lower := clean.lower()) in characters:
        return lower
    if clean in characters:
        return clean
    for cid, cfg in characters.items():
        name = (
            cfg.name
            if hasattr(cfg, "name")
            else (cfg.get("name") if isinstance(cfg, Mapping) else None)
        )
        if isinstance(name, str) and name.strip().lower() == lower:
            return str(cid)
    return None


@dataclass
class CharacterConfig:
    """Registration metadata for a story character."""

    character_id: str
    name: str | None = None
    asset_prefix: str | None = None
    default_expression: str = "default"
    default_position: str = "center"
    side_image: str | None = None
    color: Color | None = None
    expressions: dict[str, str] = field(default_factory=dict)
    voice_tag: str = ""
    text_sound: str = ""

    def resolve_expression(self, expr: str) -> str:
        """Resolve an expression string, expanding any alias configured for the character.

        Lookup is normalized (strip + lower) on both the requested
        expression and the configured alias keys/values, so ``happy``,
        ``Happy`` and ``" happy "`` all resolve the same way. Storage
        only for ``voice_tag``/``text_sound``; playback semantics live
        elsewhere.
        """
        expr_clean = expr.strip().lower() if expr else ""
        if not expr_clean:
            return expr_clean
        mapped: object = self.expressions.get(expr_clean)
        if mapped is None:
            # Fall back to a normalized scan for configs constructed
            # directly (not via register_character normalization).
            for key, value in self.expressions.items():
                if isinstance(key, str) and key.strip().lower() == expr_clean:
                    mapped = value
                    break
        if isinstance(mapped, str):
            return mapped.strip().lower()
        return expr_clean if mapped is None else str(mapped).strip().lower()


# ── Lazy export helper ───────────────────────────────────────────────────────


def make_lazy_getattr(
    module_name: str,
    exports: Any,
    target_globals: dict[str, object],
) -> Any:
    """Build a ``__getattr__`` function that lazily imports and caches *exports*."""
    import importlib

    def __getattr__(name: str) -> object:
        if name in exports:
            mod_path, attr_name = exports[name]
            val = getattr(importlib.import_module(mod_path), attr_name)
            target_globals[name] = val
            return val
        raise AttributeError(f"module {module_name!r} has no attribute {name!r}")

    return __getattr__
