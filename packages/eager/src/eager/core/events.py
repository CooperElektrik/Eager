"""Discrete narrative events emitted by the Eager story virtual machine."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, ClassVar, Protocol, TypeAlias

from eager.core.hooks import HookArgs, parse_hook_args

__all__ = [
    "AppendEvent",
    "ChoiceOption",
    "ChoicePromptEvent",
    "DialogueEvent",
    "EventDispatcher",
    "FreshBoxEvent",
    "HookEvent",
    "InputAction",
    "Keymap",
    "NarrationEvent",
    "SceneEnterEvent",
    "SceneExitEvent",
    "StoryEndEvent",
    "StoryEvent",
    "TextInputPromptEvent",
    "UnhandledHookError",
    "normalize_keysym",
]
logger = logging.getLogger(__name__)


class _TypedNode:
    __slots__ = ()
    _type: ClassVar[str]

    @property
    def type(self) -> str:
        return self._type


@dataclass(frozen=True, slots=True)
class SceneEnterEvent(_TypedNode):
    scene_id: str
    display_name: str
    line_number: int
    _type: ClassVar[str] = "scene_enter"


@dataclass(frozen=True, slots=True)
class DialogueEvent(_TypedNode):
    speaker: str
    text: str
    voice: str | None
    emotion: str | None
    line_number: int
    character_id: str | None = None
    _type: ClassVar[str] = "dialogue"


@dataclass(frozen=True, slots=True)
class AppendEvent(_TypedNode):
    text: str
    line_number: int
    _type: ClassVar[str] = "append"


@dataclass(frozen=True, slots=True)
class FreshBoxEvent(_TypedNode):
    text: str
    line_number: int
    _type: ClassVar[str] = "fresh_box"


@dataclass(frozen=True, slots=True)
class NarrationEvent(_TypedNode):
    text: str
    line_number: int
    _type: ClassVar[str] = "narration"


@dataclass(frozen=True, slots=True)
class ChoiceOption:
    """An individual selectable branch option in a ChoicePromptEvent."""

    index: int
    text: str
    target: str | None = None
    line_number: int = 0
    condition: str | None = None
    enabled: bool = True

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "index": self.index,
            "text": self.text,
            "target": self.target,
            "line_number": self.line_number,
            "enabled": self.enabled,
        }
        if self.condition is not None:
            data["condition"] = self.condition
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ChoiceOption:
        iv, lv, tv, cv = (
            data["index"],
            data.get("line_number", 0),
            data.get("target"),
            data.get("condition"),
        )
        return cls(
            index=int(iv) if isinstance(iv, (int, str)) else 0,
            text=str(data["text"]),
            target=str(tv) if tv is not None else None,
            line_number=int(lv) if isinstance(lv, (int, str)) else 0,
            condition=str(cv) if cv is not None else None,
            enabled=bool(data.get("enabled", True)),
        )


@dataclass(frozen=True, slots=True)
class ChoicePromptEvent(_TypedNode):
    options: tuple[ChoiceOption, ...]
    line_number: int
    timeout: float | None = None
    default_index: int = 0
    locked: bool = False
    roll_forward_index: int | None = None
    _type: ClassVar[str] = "choice_prompt"


@dataclass(frozen=True, slots=True)
class TextInputPromptEvent(_TypedNode):
    var_name: str
    prompt: str
    default: str = ""
    max_length: int = 32
    line_number: int = 0
    _type: ClassVar[str] = "text_input_prompt"


@dataclass(frozen=True, slots=True)
class HookEvent(_TypedNode):
    hook_name: str
    args: str
    line_number: int
    parsed_args: HookArgs | None = field(default=None, compare=False, repr=False)
    _type: ClassVar[str] = "hook"


@dataclass(frozen=True, slots=True)
class SceneExitEvent(_TypedNode):
    scene_id: str
    transition_kind: str
    target: str | None
    line_number: int
    _type: ClassVar[str] = "scene_exit"


@dataclass(frozen=True, slots=True)
class StoryEndEvent(_TypedNode):
    scene_id: str | None
    reason: str
    _type: ClassVar[str] = "story_end"


StoryEvent: TypeAlias = (
    SceneEnterEvent
    | DialogueEvent
    | AppendEvent
    | FreshBoxEvent
    | NarrationEvent
    | ChoicePromptEvent
    | TextInputPromptEvent
    | HookEvent
    | SceneExitEvent
    | StoryEndEvent
)


# ── Event & hook dispatcher ──────────────────────────────────────────────────


class _StepVM(Protocol):
    @property
    def is_ended(self) -> bool: ...
    def step(self) -> StoryEvent | None: ...


class UnhandledHookError(LookupError):
    """Raised when strict_hooks is enabled and a HookEvent has no handler."""


class EventDispatcher:
    """Dispatches narrative events and script engine hooks to registered callbacks."""

    def __init__(self, *, warn_unhandled_hooks: bool = True, strict_hooks: bool = False) -> None:
        self._hook_handlers: dict[str, list[Callable[[HookArgs], Any]]] = {}
        self._event_handlers: dict[type[StoryEvent], list[Callable[[Any], Any]]] = {}
        self._any_hook_handlers: list[Callable[[HookEvent], Any]] = []
        self._any_event_handlers: list[Callable[[StoryEvent], Any]] = []
        self._unhandled_hook_handlers: list[Callable[[HookEvent], Any]] = []
        self.warn_unhandled_hooks, self.strict_hooks = warn_unhandled_hooks, strict_hooks

    def on_hook(
        self, hook_name: str
    ) -> Callable[[Callable[[HookArgs], Any]], Callable[[HookArgs], Any]]:
        def decorator(func: Callable[[HookArgs], Any]) -> Callable[[HookArgs], Any]:
            self._hook_handlers.setdefault(hook_name, []).append(func)
            return func

        return decorator

    def on_event(
        self, event_type: type[StoryEvent]
    ) -> Callable[[Callable[[Any], Any]], Callable[[Any], Any]]:
        def decorator(func: Callable[[Any], Any]) -> Callable[[Any], Any]:
            self._event_handlers.setdefault(event_type, []).append(func)
            return func

        return decorator

    def on_any_hook(self, func: Callable[[HookEvent], Any]) -> Callable[[HookEvent], Any]:
        self._any_hook_handlers.append(func)
        return func

    def on_any_event(self, func: Callable[[StoryEvent], Any]) -> Callable[[StoryEvent], Any]:
        self._any_event_handlers.append(func)
        return func

    def on_unhandled_hook(self, func: Callable[[HookEvent], Any]) -> Callable[[HookEvent], Any]:
        self._unhandled_hook_handlers.append(func)
        return func

    def dispatch(self, event: StoryEvent) -> None:
        """Dispatch a single StoryEvent to all matching registered handlers."""
        for handler in list(self._any_event_handlers):
            handler(event)
        for handler in list(self._event_handlers.get(type(event), ())):
            handler(event)
        if isinstance(event, HookEvent):
            handled = False
            for any_hook in list(self._any_hook_handlers):
                any_hook(event)
                handled = True
            if hook_handlers := self._hook_handlers.get(event.hook_name):
                parsed = (
                    event.parsed_args
                    if event.parsed_args is not None
                    else parse_hook_args(event.args)
                )
                for handler in list(hook_handlers):
                    handler(parsed)
                    handled = True
            if not handled:
                for fallback in list(self._unhandled_hook_handlers):
                    fallback(event)
                    handled = True
                if self.strict_hooks:
                    raise UnhandledHookError(
                        f"Unhandled hook '{event.hook_name}' at line {event.line_number}"
                    )
                if not handled and self.warn_unhandled_hooks:
                    logger.warning(
                        "Unhandled hook %r at line %d", event.hook_name, event.line_number
                    )

    def run_until_pause(self, vm: _StepVM) -> StoryEvent | None:
        """Step the VM and dispatch events until a ChoicePromptEvent, TextInputPromptEvent, or StoryEndEvent is encountered.

        Text input must stop the loop: the VM re-returns the pending
        ``TextInputPromptEvent`` on every ``step()`` until the caller submits
        input, so continuing would spin forever re-dispatching it.
        """
        while not vm.is_ended:
            if (event := vm.step()) is None:
                break
            self.dispatch(event)
            if isinstance(event, (ChoicePromptEvent, TextInputPromptEvent, StoryEndEvent)):
                return event
        return None


# ── Input actions & keymap ───────────────────────────────────────────────────


def normalize_keysym(raw_key: str) -> str:
    """Normalize platform/backend keysym strings to canonical Eager key names."""
    k = raw_key.lower()
    if k.startswith("_") and len(k) == 2 and k[1].isdigit():
        return k[1]
    if k.startswith("num_") and len(k) == 5 and k[4].isdigit():
        return k[4]
    return {
        "return": "enter",
        "num_enter": "enter",
        "prior": "pageup",
        "next": "pagedown",
        "control_l": "ctrl",
        "control_r": "ctrl",
        "lctrl": "ctrl",
        "rctrl": "ctrl",
    }.get(k, k)


class InputAction(str, Enum):
    """Semantic user input actions independent of concrete backend keys."""

    ADVANCE, ROLLBACK, ROLL_FORWARD, CHOOSE = "advance", "rollback", "roll_forward", "choose"
    POINTER_MOVE, POINTER_CLICK, POINTER_RELEASE, SCROLL = (
        "pointer_move",
        "pointer_click",
        "pointer_release",
        "scroll",
    )
    NAV_UP, NAV_DOWN, NAV_LEFT, NAV_RIGHT, CONFIRM, CANCEL = (
        "nav_up",
        "nav_down",
        "nav_left",
        "nav_right",
        "confirm",
        "cancel",
    )
    SKIP_TOGGLE, SKIP_HOLD, SKIP_RELEASE, AUTO_TOGGLE = (
        "skip_toggle",
        "skip_hold",
        "skip_release",
        "auto_toggle",
    )
    QUICK_SAVE, QUICK_LOAD, GAME_MENU, HISTORY, HIDE_UI = (
        "quick_save",
        "quick_load",
        "game_menu",
        "history",
        "hide_ui",
    )
    SCREENSHOT, FULLSCREEN, TEXT_CHAR, TEXT_BACKSPACE = (
        "screenshot",
        "fullscreen",
        "text_char",
        "text_backspace",
    )
    RELOAD, DEBUG_OVERLAY, QUIT = "reload", "debug_overlay", "quit"


class Keymap:
    """Configurable mapping of backend-neutral key identifiers to semantic InputActions."""

    DEFAULT_BINDINGS: ClassVar[dict[str, InputAction]] = {
        "space": InputAction.ADVANCE,
        "enter": InputAction.ADVANCE,
        "return": InputAction.ADVANCE,
        "mouse_left": InputAction.ADVANCE,
        "pageup": InputAction.ROLLBACK,
        "backspace": InputAction.ROLLBACK,
        "mouse_wheel_up": InputAction.ROLLBACK,
        "pagedown": InputAction.ROLL_FORWARD,
        "mouse_wheel_down": InputAction.ROLL_FORWARD,
        "ctrl": InputAction.SKIP_HOLD,
        "lctrl": InputAction.SKIP_HOLD,
        "rctrl": InputAction.SKIP_HOLD,
        "tab": InputAction.SKIP_TOGGLE,
        "a": InputAction.AUTO_TOGGLE,
        "h": InputAction.HIDE_UI,
        "v": InputAction.HISTORY,
        "escape": InputAction.GAME_MENU,
        "mouse_right": InputAction.GAME_MENU,
        "f5": InputAction.QUICK_SAVE,
        "f9": InputAction.QUICK_LOAD,
        "s": InputAction.SCREENSHOT,
        "f": InputAction.FULLSCREEN,
        "f11": InputAction.FULLSCREEN,
        "shift+r": InputAction.RELOAD,
        "f3": InputAction.DEBUG_OVERLAY,
        "up": InputAction.NAV_UP,
        "down": InputAction.NAV_DOWN,
        "left": InputAction.NAV_LEFT,
        "right": InputAction.NAV_RIGHT,
        "q": InputAction.QUIT,
    }

    def __init__(self, bindings: dict[str, InputAction] | None = None) -> None:
        self.bindings: dict[str, InputAction] = dict(self.DEFAULT_BINDINGS)
        if bindings:
            self.bindings.update(bindings)

    def map_key(self, key_name: str) -> InputAction | None:
        return self.bindings.get(normalize_keysym(key_name))

    def bind(self, key_name: str, action: InputAction) -> None:
        self.bindings[normalize_keysym(key_name)] = action

    def unbind(self, key_name: str) -> None:
        self.bindings.pop(normalize_keysym(key_name), None)
