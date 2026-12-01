"""UI components, screens, and player shells for Eager."""

from __future__ import annotations

from typing import TYPE_CHECKING

from eager.core.types import make_lazy_getattr
from eager.ui.components import (
    ChoiceMenu,
    ChoiceMenuStyle,
    DialogueBox,
    DialogueBoxLayout,
    EndNotice,
    QuickMenu,
    TextboxStyle,
    UIOverlay,
)
from eager.ui.screens import (
    Button,
    ConfirmModalScreen,
    ExtrasScreen,
    GameMenuScreen,
    Grid,
    HistoryScreen,
    Label,
    PreferencesScreen,
    SaveLoadScreen,
    SaveSlotButton,
    Screen,
    ScreenManager,
    Slider,
    TitleScreen,
)

__all__ = [
    "Button",
    "ChoiceMenu",
    "ChoiceMenuStyle",
    "ConfirmModalScreen",
    "DialogueBox",
    "DialogueBoxLayout",
    "EndNotice",
    "ExtrasScreen",
    "GameMenuScreen",
    "Grid",
    "HistoryScreen",
    "Label",
    "PreferencesScreen",
    "PygletPlayer",
    "QuickMenu",
    "SaveLoadScreen",
    "SaveSlotButton",
    "Screen",
    "ScreenManager",
    "Slider",
    "TextboxStyle",
    "TitleScreen",
    "UIOverlay",
]

if TYPE_CHECKING:
    from eager.ui.pyglet_player import PygletPlayer

_LAZY = {
    "PygletPlayer": ("eager.ui.pyglet_player", "PygletPlayer"),
}


__getattr__ = make_lazy_getattr(__name__, _LAZY, globals())
