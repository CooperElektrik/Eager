"""Rendering and audio backends for Eager (Null and Pyglet)."""

from __future__ import annotations

import sys as _sys
from typing import TYPE_CHECKING

import eager.core.types as _core_types
from eager.backends.renderers.null import NullRenderBackend, NullRenderer
from eager.backends.types import RenderBackend, Renderer, RenderItem, UIDrawBackend
from eager.core.audio import NullAudioBackend
from eager.core.types import make_lazy_getattr

_sys.modules.setdefault("eager.backends.exceptions", _core_types)

__all__ = [
    "NullAudioBackend",
    "NullRenderBackend",
    "NullRenderer",
    "PygletAssetResolver",
    "PygletAudioBackend",
    "PygletRenderer",
    "RenderBackend",
    "RenderItem",
    "Renderer",
    "UIDrawBackend",
]

if TYPE_CHECKING:
    from eager.backends.audio.pyglet import PygletAudioBackend
    from eager.backends.renderers.pyglet import PygletAssetResolver, PygletRenderer

_LAZY: dict[str, tuple[str, str]] = {
    "PygletAssetResolver": ("eager.backends.renderers.pyglet", "PygletAssetResolver"),
    "PygletAudioBackend": ("eager.backends.audio.pyglet", "PygletAudioBackend"),
    "PygletRenderer": ("eager.backends.renderers.pyglet", "PygletRenderer"),
}


__getattr__ = make_lazy_getattr(__name__, _LAZY, globals())
