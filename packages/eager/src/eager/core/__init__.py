"""Shared, dependency-free leaf subsystems for the Eager narrative engine."""

from __future__ import annotations

import sys as _sys

import eager.core.events as _events
import eager.core.layout as _layout
import eager.core.state as _state
import eager.core.storage as _storage
import eager.core.types as _types
from eager.core.assets import (
    AUDIO_EXTENSIONS,
    IMAGE_EXTENSIONS,
    AssetCatalog,
    AssetCheckReport,
    AssetKind,
    AssetReference,
    MissingAssetIssue,
    check_assets,
    extract_asset_references,
    resolve_candidate_paths,
)
from eager.core.audio import AudioBackend, AudioMixer, ChannelState, NullAudioBackend
from eager.core.events import (
    AppendEvent,
    ChoiceOption,
    ChoicePromptEvent,
    DialogueEvent,
    EventDispatcher,
    FreshBoxEvent,
    HookEvent,
    InputAction,
    Keymap,
    NarrationEvent,
    SceneEnterEvent,
    SceneExitEvent,
    StoryEndEvent,
    StoryEvent,
    TextInputPromptEvent,
    normalize_keysym,
)
from eager.core.layout import (
    EASING_MAP,
    EasingFunc,
    LayoutResolver,
    PositionFactory,
    Timeline,
    Tween,
    ViewportTransform,
    get_easing,
    linear,
)
from eager.core.saves import SaveData, SaveManager, SaveMetadata
from eager.core.state import (
    Backlog,
    BacklogEntry,
    CallFrame,
    Checkpoint,
    CheckpointHistory,
    StorySnapshot,
    UIState,
)
from eager.core.storage import (
    PersistentData,
    Preferences,
    TranslationTable,
    UnlockRegistry,
    atomic_write_json,
    get_default_save_dir,
    list_available_locales,
    load_locale_table,
    safe_read_json,
)
from eager.core.text import (
    FormattedText,
    PausePoint,
    SpeedPoint,
    TextAnchor,
    TextReveal,
    TextSegment,
    clear_wrap_cache,
    get_wrapped_lines,
    parse_text_tags,
    wrap_text,
)
from eager.core.types import (
    BLACK,
    BLUE,
    GREEN,
    RED,
    TRANSPARENT,
    WHITE,
    Anchor,
    AudioError,
    CharacterConfig,
    Color,
    ColorParseError,
    EagerCoreError,
    Rect,
    ScaleMode,
    StorageError,
    TransitionKind,
    Vec2,
)

for _alias, _target in {
    "eager.core.backlog": _state,
    "eager.core.ui_state": _state,
    "eager.core.persistent": _storage,
    "eager.core.preferences": _storage,
    "eager.core.unlocks": _storage,
    "eager.core.i18n": _storage,
    "eager.core.exceptions": _types,
    "eager.core.characters": _types,
    "eager.core._lazy": _types,
    "eager.core.dispatcher": _events,
    "eager.core.input": _events,
    "eager.core.easing": _layout,
    "eager.core.timeline": _layout,
}.items():
    _sys.modules.setdefault(_alias, _target)

__version__ = "0.9.0"

__all__ = [
    "AUDIO_EXTENSIONS", "BLACK", "BLUE", "EASING_MAP", "GREEN", "IMAGE_EXTENSIONS", "RED", "TRANSPARENT", "WHITE",
    "Anchor", "AppendEvent", "AssetCatalog", "AssetCheckReport", "AssetKind", "AssetReference", "AudioBackend", "AudioError",
    "AudioMixer", "Backlog", "BacklogEntry", "CallFrame", "ChannelState", "CharacterConfig", "Checkpoint",
    "CheckpointHistory", "ChoiceOption", "ChoicePromptEvent", "Color", "ColorParseError", "DialogueEvent", "EagerCoreError",
    "EasingFunc", "EventDispatcher", "FormattedText", "FreshBoxEvent", "HookEvent", "InputAction", "Keymap",
    "LayoutResolver", "MissingAssetIssue", "NarrationEvent", "NullAudioBackend", "PausePoint", "PersistentData",
    "PositionFactory", "Preferences", "Rect", "SaveData", "SaveManager", "SaveMetadata", "ScaleMode",
    "SceneEnterEvent", "SceneExitEvent", "SpeedPoint", "StorageError", "StoryEndEvent", "StoryEvent", "StorySnapshot",
    "TextAnchor", "TextInputPromptEvent", "TextReveal", "TextSegment", "Timeline", "TransitionKind", "TranslationTable",
    "Tween", "UIState", "UnlockRegistry", "Vec2", "ViewportTransform", "atomic_write_json", "check_assets",
    "clear_wrap_cache", "extract_asset_references", "get_default_save_dir", "get_easing", "get_wrapped_lines",
    "linear", "list_available_locales", "load_locale_table", "normalize_keysym", "parse_text_tags",
    "resolve_candidate_paths", "safe_read_json", "wrap_text",
]
