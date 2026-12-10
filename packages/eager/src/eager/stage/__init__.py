"""Stage, compositor, and director systems for Eager."""

from __future__ import annotations

from eager.core.types import CharacterConfig
from eager.stage.compositor import ElementState, Layer, Stage, StageCompositor, StageElement
from eager.stage.controllers import AudioController, DialogueController, StageController
from eager.stage.director import StageDirector

__all__ = [
    "AudioController",
    "CharacterConfig",
    "DialogueController",
    "ElementState",
    "Layer",
    "Stage",
    "StageCompositor",
    "StageController",
    "StageDirector",
    "StageElement",
]
