"""Execution state, snapshot serialization, rollback, backlog, and UI state."""

from __future__ import annotations

import collections
import copy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from eager.core.events import ChoiceOption
from eager.core.storage import dc_from_dict, dc_to_dict
from eager.core.types import Color, ColorParseError

if TYPE_CHECKING:
    from eager.core.audio import AudioMixerSaveState

__all__ = [
    "Backlog",
    "BacklogEntry",
    "CallFrame",
    "Checkpoint",
    "CheckpointHistory",
    "StorySnapshot",
    "UIState",
]


@dataclass(frozen=True, slots=True)
class CallFrame:
    """A return point frame on the narrative subroutine call stack."""

    scene_id: str
    beat_index: int
    kind: str = "call"

    def to_dict(self) -> dict[str, object]:
        return dc_to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CallFrame:
        return dc_from_dict(cls, data)


_IMMUTABLE_TYPES = (int, str, float, bool, type(None), bytes)


def fast_clone(obj: Any) -> Any:
    """Clone nested mutable containers while bypassing immutable primitives."""
    if isinstance(obj, _IMMUTABLE_TYPES):
        return obj
    if isinstance(obj, dict):
        return {k: fast_clone(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [fast_clone(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(fast_clone(v) for v in obj)
    if isinstance(obj, set):
        return {fast_clone(v) for v in obj}
    return copy.deepcopy(obj)


@dataclass(frozen=True, slots=True)
class StorySnapshot:
    """An immutable, serializable snapshot of the narrative execution state."""

    CURRENT_VERSION: ClassVar[int] = 1
    current_scene: str | None
    beat_index: int
    call_stack: tuple[CallFrame, ...]
    variables: dict[str, Any]
    visited_scenes: tuple[str, ...]
    pending_choice_beat: int | None = None
    next_transition_target: str | None = None
    just_entered_scene: bool = False
    is_ended: bool = False
    rng_state: list[Any] | None = None
    preamble_index: int = 0
    preamble_done: bool = False
    version: int = 1

    def to_dict(self) -> dict[str, object]:
        return dc_to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StorySnapshot:
        return cls(
            version=int(data.get("version", 1)),
            current_scene=data.get("current_scene"),
            beat_index=data.get("beat_index", 0),
            call_stack=tuple(CallFrame.from_dict(f) for f in data.get("call_stack", [])),
            variables=fast_clone(data.get("variables", {})),
            visited_scenes=tuple(data.get("visited_scenes", [])),
            pending_choice_beat=data.get("pending_choice_beat"),
            next_transition_target=data.get("next_transition_target"),
            just_entered_scene=data.get("just_entered_scene", False),
            is_ended=data.get("is_ended", False),
            rng_state=fast_clone(data.get("rng_state")),
            preamble_index=data.get("preamble_index", 0),
            preamble_done=data.get("preamble_done", True),
        )


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """Unified state snapshot captured at an interactive point in the story."""

    story: dict[str, Any]
    visual: dict[str, Any]
    audio: dict[str, Any] | AudioMixerSaveState
    backlog_len: int
    ui: dict[str, Any]
    backlog: list[dict[str, Any]] | None = None

    def to_dict(self) -> dict[str, object]:
        d: dict[str, object] = {
            "story": fast_clone(self.story),
            "visual": fast_clone(self.visual),
            "audio": fast_clone(dict(self.audio)),
            "backlog_len": self.backlog_len,
            "ui": fast_clone(self.ui),
        }
        if self.backlog is not None:
            d["backlog"] = fast_clone(self.backlog)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Checkpoint:
        if not isinstance(data, dict):
            raise TypeError(f"Checkpoint data must be a dict, got {type(data).__name__}")
        bl = data.get("backlog_len", 0)
        return cls(
            story=s if isinstance(s := data.get("story"), dict) else {},
            visual=v if isinstance(v := data.get("visual"), dict) else {},
            audio=a if isinstance(a := data.get("audio"), dict) else {},
            backlog_len=int(0 if bl is None else bl),
            ui=u if isinstance(u := data.get("ui"), dict) else {},
            backlog=b if isinstance(b := data.get("backlog"), list) else None,
        )


class CheckpointHistory:
    """Bounded history stack for interactive story checkpoints."""

    def __init__(self, max_history: int = 100) -> None:
        self.max_history = max_history
        self._history: collections.deque[Checkpoint] = collections.deque(maxlen=max_history)
        self._redo: list[Checkpoint] = []

    def push(self, checkpoint: Checkpoint) -> None:
        self._history.append(checkpoint)
        self._redo.clear()

    def pop(self) -> Checkpoint | None:
        return self._history.pop() if self._history else None

    def clear(self) -> None:
        self._history.clear()
        self._redo.clear()

    @property
    def can_rollback(self) -> bool:
        return len(self._history) > 1

    @property
    def can_roll_forward(self) -> bool:
        return bool(self._redo)

    @property
    def depth(self) -> int:
        return len(self._history)

    @property
    def redo_depth(self) -> int:
        return len(self._redo)

    def get_latest(self) -> Checkpoint | None:
        return self._history[-1] if self._history else None

    def step_back(self) -> Checkpoint | None:
        """Pop the current checkpoint onto the redo stack and return the previous one."""
        if not self.can_rollback:
            return None
        self._redo.append(self._history.pop())
        return self._history[-1]

    def step_forward(self) -> Checkpoint | None:
        """Pop a checkpoint from the redo stack back onto history and return it."""
        if not self._redo:
            return None
        cp = self._redo.pop()
        self._history.append(cp)
        return cp

    def find_index_for_backlog_len(self, target_len: int) -> int | None:
        """Return the latest history index whose backlog_len matches *target_len*."""
        for idx in range(len(self._history) - 1, -1, -1):
            if self._history[idx].backlog_len == target_len:
                return idx
        return None


@dataclass(frozen=True, slots=True)
class BacklogEntry:
    """An individual entry recorded in the dialogue backlog."""

    speaker: str | None
    text: str = ""
    voice: str | None = None
    emotion: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return dc_to_dict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BacklogEntry:
        return cls(
            speaker=data.get("speaker"),
            text=data.get("text", ""),
            voice=data.get("voice"),
            emotion=data.get("emotion"),
        )


class Backlog:
    """Bounded chronological collection of dialogue and narration lines."""

    def __init__(self, max_entries: int = 200) -> None:
        self.max_entries = max_entries
        self.entries: list[BacklogEntry] = []

    def add(
        self, speaker: str | None, text: str, voice: str | None = None, emotion: str | None = None
    ) -> None:
        if not (clean_text := text.strip()):
            return
        self.entries.append(
            BacklogEntry(speaker=speaker, text=clean_text, voice=voice, emotion=emotion)
        )
        if len(self.entries) > self.max_entries:
            self.entries.pop(0)

    def append_to_last(self, text: str) -> None:
        if not self.entries:
            self.add(None, text)
            return
        last = self.entries[-1]
        self.entries[-1] = BacklogEntry(
            last.speaker, f"{last.text} {text.strip()}".strip(), last.voice, last.emotion
        )

    def clear(self) -> None:
        self.entries.clear()

    def __len__(self) -> int:
        return len(self.entries)

    def to_list(self) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self.entries]

    @classmethod
    def from_list(cls, data: list[dict[str, Any]], max_entries: int = 200) -> Backlog:
        b = cls(max_entries=max_entries)
        b.entries = [BacklogEntry.from_dict(d) for d in data]
        return b


@dataclass
class UIState:
    """Current state of narrative UI elements (dialogue box, choices, completion status)."""

    speaker: str | None = None
    text: str = ""
    emotion: str | None = None
    choices: list[ChoiceOption] = field(default_factory=list)
    is_finished: bool = False
    side_image: str | None = None
    visible_chars: int | float | None = None
    speaker_color: Color | None = None

    def clear_dialogue(self) -> None:
        self.speaker = self.emotion = self.side_image = self.visible_chars = self.speaker_color = (
            None
        )
        self.text = ""

    def clear_choices(self) -> None:
        self.choices.clear()

    def to_dict(self) -> dict[str, Any]:
        return {
            "speaker": self.speaker,
            "text": self.text,
            "emotion": self.emotion,
            "choices": [c.to_dict() for c in self.choices],
            "is_finished": self.is_finished,
            "side_image": self.side_image,
            "visible_chars": self.visible_chars,
            "speaker_color": self.speaker_color.to_hex()
            if isinstance(self.speaker_color, Color)
            else self.speaker_color,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> UIState:
        raw_color = data.get("speaker_color")
        speaker_color: Color | None = raw_color if isinstance(raw_color, Color) else None
        if isinstance(raw_color, str) and raw_color.startswith("#"):
            try:
                speaker_color = Color.from_hex(raw_color)
            except (ColorParseError, ValueError):
                speaker_color = None
        return cls(
            speaker=data.get("speaker"),
            text=data.get("text", ""),
            emotion=data.get("emotion"),
            choices=[
                ChoiceOption.from_dict(c) if isinstance(c, dict) else c
                for c in data.get("choices", [])
            ],
            is_finished=bool(data.get("is_finished", False)),
            side_image=data.get("side_image"),
            visible_chars=data.get("visible_chars"),
            speaker_color=speaker_color,
        )
