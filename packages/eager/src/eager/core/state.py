"""Execution state, snapshot serialization, rollback, backlog, and UI state."""

from __future__ import annotations

import collections
import copy
from dataclasses import dataclass, field, replace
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
    "fast_clone",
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
    """A serializable snapshot of the narrative execution state (dataclass fields are frozen; contained dicts remain mutable)."""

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
    deleted_defaults: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        d = dc_to_dict(self)
        if not self.deleted_defaults:
            d.pop("deleted_defaults", None)
        return d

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
            deleted_defaults=tuple(str(k) for k in data.get("deleted_defaults", ())),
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
    rollback_guard: str | None = None
    roll_forward_index: int | None = None
    backlog_cursor: int | None = None
    backlog_edit_depth: int = 0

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
        if self.rollback_guard is not None:
            d["rollback_guard"] = self.rollback_guard
        if self.roll_forward_index is not None:
            d["roll_forward_index"] = self.roll_forward_index
        if self.backlog_cursor is not None:
            d["backlog_cursor"] = self.backlog_cursor
        if self.backlog_edit_depth:
            d["backlog_edit_depth"] = self.backlog_edit_depth
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Checkpoint:
        if not isinstance(data, dict):
            raise TypeError(f"Checkpoint data must be a dict, got {type(data).__name__}")
        bl = data.get("backlog_len", 0)
        rg = data.get("rollback_guard")
        rfi = data.get("roll_forward_index")
        bc = data.get("backlog_cursor")
        bed = data.get("backlog_edit_depth", 0)
        return cls(
            story=s if isinstance(s := data.get("story"), dict) else {},
            visual=v if isinstance(v := data.get("visual"), dict) else {},
            audio=a if isinstance(a := data.get("audio"), dict) else {},
            backlog_len=int(0 if bl is None else bl),
            ui=u if isinstance(u := data.get("ui"), dict) else {},
            backlog=b if isinstance(b := data.get("backlog"), list) else None,
            rollback_guard=str(rg) if rg in ("block", "fix") else None,
            roll_forward_index=int(rfi)
            if isinstance(rfi, int) and not isinstance(rfi, bool)
            else None,
            backlog_cursor=int(bc) if isinstance(bc, int) and not isinstance(bc, bool) else None,
            backlog_edit_depth=int(0 if bed is None else bed),
        )


class CheckpointHistory:
    """Bounded history stack for interactive story checkpoints."""

    __slots__ = ("_history", "_redo", "max_history", "max_saved_history")

    def __init__(self, max_history: int = 100, max_saved_history: int = 20) -> None:
        self.max_history = max_history
        self.max_saved_history = max(0, max_saved_history)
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
        return len(self._history) > 1 and self._history[-1].rollback_guard != "block"

    @property
    def can_roll_forward(self) -> bool:
        return bool(self._redo)

    @property
    def has_fix_guard_in_redo(self) -> bool:
        """True if any checkpoint ahead in the redo stack carries a ``fix`` rollback guard."""
        return any(cp.rollback_guard == "fix" for cp in self._redo)

    @property
    def depth(self) -> int:
        return len(self._history)

    @property
    def redo_depth(self) -> int:
        return len(self._redo)

    def history_entries(self) -> tuple[Checkpoint, ...]:
        """Return a snapshot copy of the history stack, oldest first."""
        return tuple(self._history)

    def redo_entries(self) -> tuple[Checkpoint, ...]:
        """Return a snapshot copy of the redo stack, oldest first."""
        return tuple(self._redo)

    def get_latest(self) -> Checkpoint | None:
        return self._history[-1] if self._history else None

    def record_choice(self, option_index: int) -> None:
        """Record the selected choice index on the active choice checkpoint."""
        if self._history:
            self._history[-1] = replace(self._history[-1], roll_forward_index=option_index)

    def can_rollback_steps(self, steps: int) -> bool:
        """Return True if *steps* consecutive rollbacks can proceed without hitting a block guard."""
        if steps <= 0 or len(self._history) <= steps:
            return False
        n = len(self._history)
        return all(self._history[n - i].rollback_guard != "block" for i in range(1, steps + 1))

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

    def export_saved_history(
        self, limit: int | None = None, *, exclude_latest: bool = True
    ) -> list[Checkpoint]:
        """Return bounded compact checkpoints (without redundant backlog copies) for saving."""
        cap = self.max_saved_history if limit is None else max(0, limit)
        if cap == 0 or not self._history:
            return []
        items = list(self._history)
        if exclude_latest:
            items = items[:-1]
        if not items:
            return []
        selected = items[-cap:]
        return [replace(cp, backlog=None) if cp.backlog is not None else cp for cp in selected]

    def find_index_for_backlog_len(self, target_len: int) -> int | None:
        """Return the latest history index whose backlog_len matches *target_len*."""
        for idx in range(len(self._history) - 1, -1, -1):
            if self._history[idx].backlog_len == target_len:
                return idx
        return None

    def find_index_for_effective_cursor(self, target_cursor: int) -> int | None:
        """Return the latest history index whose effective backlog cursor matches.

        Effective cursor is ``backlog_cursor`` when recorded, else
        ``backlog_len`` (checkpoints captured while the backlog was capped at
        ``max_entries`` store the cursor separately, so matching on
        ``backlog_len`` alone rewargets the wrong checkpoint once entries
        have been trimmed from the visible window).

        Caveat: ``Backlog.add`` physically drops entries beyond
        ``max_entries + rollback_slack`` and shifts its cursor, so
        pre-drop checkpoint cursors are in older coordinates and may no
        longer match.
        """
        for idx in range(len(self._history) - 1, -1, -1):
            cp = self._history[idx]
            effective = cp.backlog_cursor if cp.backlog_cursor is not None else cp.backlog_len
            if effective == target_cursor:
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
    """Shared chronological backlog buffer supporting zero-copy rollback slicing."""

    __slots__ = ("_buffer", "_cursor", "_edit_cursor", "_edit_stack", "_rollback_slack", "max_entries")

    def __init__(self, max_entries: int = 200, *, rollback_slack: int = 500) -> None:
        self.max_entries = max(1, max_entries)
        self._rollback_slack = max(0, rollback_slack)
        self._buffer: list[BacklogEntry] = []
        self._cursor: int = 0
        self._edit_stack: list[tuple[int, BacklogEntry, BacklogEntry]] = []
        self._edit_cursor: int = 0

    @property
    def entries(self) -> list[BacklogEntry]:
        start = max(0, self._cursor - self.max_entries)
        return self._buffer[start : self._cursor]

    @entries.setter
    def entries(self, value: list[BacklogEntry]) -> None:
        self._buffer = list(value)
        self._cursor = len(self._buffer)
        self._edit_stack.clear()
        self._edit_cursor = 0

    @property
    def cursor(self) -> int:
        return self._cursor

    @property
    def edit_depth(self) -> int:
        return self._edit_cursor

    def add(
        self, speaker: str | None, text: str, voice: str | None = None, emotion: str | None = None
    ) -> None:
        if not (clean_text := text.strip()):
            return
        if self._cursor < len(self._buffer):
            del self._buffer[self._cursor :]
        if self._edit_cursor < len(self._edit_stack):
            del self._edit_stack[self._edit_cursor :]
        self._buffer.append(
            BacklogEntry(speaker=speaker, text=clean_text, voice=voice, emotion=emotion)
        )
        self._cursor = len(self._buffer)
        cap = self.max_entries + self._rollback_slack
        if len(self._buffer) > cap:
            drop = len(self._buffer) - cap
            del self._buffer[:drop]
            self._cursor = max(0, self._cursor - drop)
            self._edit_stack = [
                (idx - drop, old_e, new_e)
                for idx, old_e, new_e in self._edit_stack
                if idx >= drop
            ]
            self._edit_cursor = len(self._edit_stack)

    def append_to_last(self, text: str) -> None:
        if self._cursor <= 0:
            self.add(None, text)
            return
        if self._cursor < len(self._buffer):
            del self._buffer[self._cursor :]
        if self._edit_cursor < len(self._edit_stack):
            del self._edit_stack[self._edit_cursor :]
        idx = self._cursor - 1
        last = self._buffer[idx]
        updated = BacklogEntry(
            last.speaker, f"{last.text} {text.strip()}".strip(), last.voice, last.emotion
        )
        self._buffer[idx] = updated
        self._edit_stack.append((idx, last, updated))
        self._edit_cursor = len(self._edit_stack)

    def restore_slice(self, target_cursor: int, *, edit_depth: int | None = None) -> None:
        """Restore the active view slice to *target_cursor* without discarding redo entries."""
        if edit_depth is not None:
            target_edit = max(0, min(edit_depth, len(self._edit_stack)))
            while self._edit_cursor > target_edit:
                self._edit_cursor -= 1
                idx, old_e, _new_e = self._edit_stack[self._edit_cursor]
                if 0 <= idx < len(self._buffer):
                    self._buffer[idx] = old_e
            while self._edit_cursor < target_edit:
                idx, _old_e, new_e = self._edit_stack[self._edit_cursor]
                if 0 <= idx < len(self._buffer):
                    self._buffer[idx] = new_e
                self._edit_cursor += 1
        self._cursor = max(0, min(target_cursor, len(self._buffer)))

    def clear(self) -> None:
        self._buffer.clear()
        self._cursor = 0
        self._edit_stack.clear()
        self._edit_cursor = 0

    def __len__(self) -> int:
        return min(self._cursor, self.max_entries)

    def to_list(self) -> list[dict[str, Any]]:
        return [e.to_dict() for e in self.entries]

    @classmethod
    def from_list(cls, data: list[dict[str, Any]], max_entries: int = 200) -> Backlog:
        b = cls(max_entries=max_entries)
        b._buffer = [BacklogEntry.from_dict(d) for d in data]
        b._cursor = len(b._buffer)
        return b


@dataclass(slots=True)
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
