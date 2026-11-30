"""Rendering backends for Eager."""

from __future__ import annotations

from typing import TYPE_CHECKING

from eager.backends.renderers.null import NullRenderBackend, NullRenderer
from eager.core.types import make_lazy_getattr

__all__ = [
    "NullRenderBackend",
    "NullRenderer",
    "PygletAssetResolver",
    "PygletRenderer",
]

if TYPE_CHECKING:
    from eager.backends.renderers.pyglet import PygletAssetResolver, PygletRenderer

_LAZY: dict[str, tuple[str, str]] = {
    "PygletAssetResolver": ("eager.backends.renderers.pyglet", "PygletAssetResolver"),
    "PygletRenderer": ("eager.backends.renderers.pyglet", "PygletRenderer"),
}

__getattr__ = make_lazy_getattr(__name__, _LAZY, globals())
