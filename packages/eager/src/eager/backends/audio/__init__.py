"""Audio playback backends for Eager."""

from __future__ import annotations

from typing import TYPE_CHECKING

from eager.core.audio import NullAudioBackend
from eager.core.types import make_lazy_getattr

__all__ = [
    "NullAudioBackend",
    "PygletAudioBackend",
]

if TYPE_CHECKING:
    from eager.backends.audio.pyglet import PygletAudioBackend

_LAZY_EXPORTS = {
    "PygletAudioBackend": ("eager.backends.audio.pyglet", "PygletAudioBackend"),
}

__getattr__ = make_lazy_getattr(__name__, _LAZY_EXPORTS, globals())
