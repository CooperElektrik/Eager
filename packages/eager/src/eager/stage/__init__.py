"""Stage, compositor, and director systems for Eager."""

from __future__ import annotations

import sys as _sys

import eager.stage.compositor as _compositor
from eager.stage.compositor import ElementState, Layer, Stage, StageCompositor, StageElement
from eager.stage.director import StageDirector

_sys.modules.setdefault("eager.stage.stage", _compositor)

__all__ = [
    "ElementState",
    "Layer",
    "Stage",
    "StageCompositor",
    "StageDirector",
    "StageElement",
]
