"""UI components, screens, and player shells for Eager."""

from __future__ import annotations

from typing import TYPE_CHECKING

from eager.core.types import make_lazy_getattr
from eager.ui.components import UIOverlay

if TYPE_CHECKING:
    from eager.ui.pyglet_player import PygletPlayer

__all__ = ["PygletPlayer", "UIOverlay"]

_LAZY = {"PygletPlayer": ("eager.ui.pyglet_player", "PygletPlayer")}

__getattr__ = make_lazy_getattr(__name__, _LAZY, globals())


def __dir__() -> list[str]:
    return sorted(__all__)
