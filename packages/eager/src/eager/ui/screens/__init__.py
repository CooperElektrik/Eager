"""Immediate-mode UI widgets, screen base classes, and built-in screens."""

from __future__ import annotations

from eager.ui.screens.builtin import (
    ConfirmModalScreen,
    ExtrasScreen,
    GameMenuScreen,
    HistoryScreen,
    PreferencesScreen,
    SaveLoadScreen,
    TitleScreen,
)
from eager.ui.screens.screen import Screen, ScreenManager
from eager.ui.screens.widgets import Button, Grid, Label, SaveSlotButton, Slider

__all__ = [
    "Button",
    "ConfirmModalScreen",
    "ExtrasScreen",
    "GameMenuScreen",
    "Grid",
    "HistoryScreen",
    "Label",
    "PreferencesScreen",
    "SaveLoadScreen",
    "SaveSlotButton",
    "Screen",
    "ScreenManager",
    "Slider",
    "TitleScreen",
]
