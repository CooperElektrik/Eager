"""Rendering and audio backends for Eager (Null and Pyglet)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from eager.backends.renderers.null import NullRenderer
from eager.backends.types import Frame, Renderer, RenderItem, UIDrawBackend
from eager.core.audio import NullAudioBackend
from eager.core.types import make_lazy_getattr

__all__ = [
    "Frame",
    "NullAudioBackend",
    "NullRenderer",
    "PygletAssetResolver",
    "PygletAudioBackend",
    "PygletRenderer",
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


def __dir__() -> list[str]:
    return sorted(__all__)
