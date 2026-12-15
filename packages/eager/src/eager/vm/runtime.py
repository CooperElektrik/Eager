"""Core virtual machine for executing Eager-Script narrative scene graphs."""

from __future__ import annotations

import logging
import operator
import os
import re
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Literal

from eager.core.events import (
    AppendEvent,
    ChoiceOption,
    ChoicePromptEvent,
    DialogueEvent,
    FreshBoxEvent,
    HookEvent,
    NarrationEvent,
    SceneEnterEvent,
    SceneExitEvent,
    StoryEndEvent,
    StoryEvent,
    TextInputPromptEvent,
)
from eager.core.hooks import parse_hook_invocation
from eager.core.state import CallFrame, StorySnapshot, fast_clone
from eager.core.types import resolve_character_id
from eager.script import (
    Call,
    CondJump,
    EmitAppend,
    EmitDialogue,
    EmitFreshBox,
    EmitHook,
    EmitNarration,
    EvalSet,
    Jump,
    LocalJump,
    ParsedCharacter,
    ParsedDefault,
    ParsedHook,
    PromptChoice,
    PromptInput,
    Return,
    RollbackGuard,
)
from eager.script.expr import BUILTIN_EXPR_FUNCTION_NAMES, ExprError, compile_expr
from eager.vm.store import StoreDict

_MASK32, _MASK64, _MULT64, _DEFAULT_SEQ = (
    0xFFFFFFFF,
    0xFFFFFFFFFFFFFFFF,
    6364136223846793005,
    0xDA3E39CB94B95BDB,
)


class PCG32:
    """PCG-XSH-RR 32-bit PRNG with 128 bits of serializable state (state, inc)."""

    __slots__ = ("_inc", "_state")

    def __init__(self, seed: int | None = None, *, seq: int = _DEFAULT_SEQ) -> None:
        self._state, self._inc = 0, 1
        self.seed(seed, seq=seq)

    def seed(self, seed: int | None = None, *, seq: int = _DEFAULT_SEQ) -> None:
        if seed is None:
            seed = int.from_bytes(os.urandom(8), "little")
        self._state, self._inc = 0, (((seq & _MASK64) << 1) | 1) & _MASK64
        self._next_u32()
        self._state = (self._state + (seed & _MASK64)) & _MASK64
        self._next_u32()

    def _next_u32(self) -> int:
        old = self._state
        self._state = (old * _MULT64 + self._inc) & _MASK64
        xorshifted = (((old >> 18) ^ old) >> 27) & _MASK32
        rot = (old >> 59) & 0x1F
        return ((xorshifted >> rot) | (xorshifted << ((-rot) & 31))) & _MASK32

    def _randbelow(self, n: int) -> int:
        if n <= 0:
            raise ValueError("n must be positive")
        if n <= 1 << 32:
            threshold = (1 << 32) % n
            while (r := self._next_u32()) < threshold:
                pass
            return r % n
        k = n.bit_length()
        words = (k + 31) // 32
        while True:
            r = 0
            for _ in range(words):
                r = (r << 32) | self._next_u32()
            if (r := r >> (words * 32 - k)) < n:
                return r

    def random(self) -> float:
        return (((self._next_u32() >> 5) << 26) | (self._next_u32() >> 6)) / 9007199254740992.0

    def randint(self, a: int, b: int) -> int:
        if a > b:
            raise ValueError(f"empty range for randint({a}, {b})")
        return a + self._randbelow(b - a + 1)

    def uniform(self, a: float, b: float) -> float:
        return a + (b - a) * self.random()

    def getstate(self) -> list[int]:
        return [self._state, self._inc]

    def setstate(self, state: Sequence[int] | Any) -> None:
        if not isinstance(state, Sequence) or isinstance(state, (str, bytes)) or len(state) != 2:
            raise ValueError("PCG32 state must be a 2-element [state, inc] sequence")
        s, inc = state[0], state[1]
        if (
            isinstance(s, bool)
            or not isinstance(s, int)
            or isinstance(inc, bool)
            or not isinstance(inc, int)
        ):
            raise TypeError("PCG32 state elements must be integers")
        self._state, self._inc = s & _MASK64, (inc & _MASK64) | 1


if TYPE_CHECKING:
    from eager.script.graph import SceneGraph

logger = logging.getLogger(__name__)
__all__ = ["PCG32", "EagerRuntimeError", "StoryRuntimeError", "StoryVM"]


class EagerRuntimeError(Exception):
    """Base exception for all errors raised within eager.vm."""


class StoryRuntimeError(EagerRuntimeError):
    """Raised when an illegal operation or invalid state occurs during story execution."""


_INTERPOLATION_PATTERN = re.compile(r"\[\[|\]\]|\[([a-zA-Z_][a-zA-Z0-9_\.]*)\]")
_RESERVED_COMPUTED_NAMES: frozenset[str] = BUILTIN_EXPR_FUNCTION_NAMES | {"persistent"}
_AUG_OPS: dict[str, Callable[[Any, Any], Any]] = {
    "+=": operator.add,
    "-=": operator.sub,
    "*=": operator.mul,
    "/=": operator.truediv,
    "%=": operator.mod,
}


class _EvalEnv(dict[str, Any]):
    """Expression env where VM builtins win in call position only.

    ``eager.script.expr._eval_node`` resolves a bare ``Name`` via
    ``name in env`` / ``env[name]`` but resolves a ``Call`` target via
    ``env.get(name)`` (pure builtins such as ``min`` are checked before
    that). Overriding only :meth:`get` for the VM-provided names therefore
    gives: ``visited('scene')`` always calls the VM builtin, while bare
    ``visited`` still reads the user variable when one exists
    (``@default visited = False`` + ``@if visited``). Bare access falls
    back to the builtin callable when no user variable shadows it,
    matching the previous ``setdefault`` behaviour.
    """

    def __init__(
        self,
        *args: Any,
        call_builtins: Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._call_builtins: dict[str, Any] = dict(call_builtins or {})

    def get(self, key: Any, default: Any = None) -> Any:
        if key in self._call_builtins:
            return self._call_builtins[key]
        return super().get(key, default)


class StoryVM:
    """Headless story virtual machine executing an Eager-Script SceneGraph."""

    def __init__(
        self,
        graph: SceneGraph,
        *,
        initial_state: StorySnapshot | None = None,
        rng_seed: int | None = None,
        persistent: Any | None = None,
        initial_variables: dict[str, Any] | None = None,
        computed_vars: Mapping[str, Callable[[], Any]] | None = None,
    ) -> None:
        self._graph = graph
        self._current_scene_id: str | None = None
        self._beat_index: int = 0
        self._call_stack: list[CallFrame] = []
        self._variables: StoreDict = StoreDict(initial_variables)
        self._computed_vars: dict[str, Callable[[], Any]] = {}
        if computed_vars:
            for cname, cgetter in computed_vars.items():
                self.bind_computed(cname, cgetter)
        if persistent is not None:
            self._persistent: Any = persistent
        else:
            from eager.core.storage import PersistentData

            self._persistent = PersistentData()
        self._visited_scenes: set[str] = set()
        self._rng = PCG32(rng_seed)
        self._persistent_dirty = self._is_ended = self._just_entered_scene = self._preamble_done = (
            False
        )
        self._pending_choice: ChoicePromptEvent | None = None
        self._pending_text_input: TextInputPromptEvent | None = None
        self.translate_fn: Callable[[str], str] | None = None
        self._next_transition_target: str | None = None
        self._preamble_index: int = 0
        self._pending_rollback_guard: Literal["block", "fix"] | None = None

        self.apply_graph_defaults()
        if initial_state is not None:
            self.load(initial_state)
        elif self._graph.entry:
            self._enter_scene(self._graph.entry)

    @property
    def persistent(self) -> Any:
        return self._persistent

    @persistent.setter
    def persistent(self, val: Any) -> None:
        self._persistent = val

    @property
    def graph(self) -> SceneGraph:
        return self._graph

    @graph.setter
    def graph(self, new_graph: SceneGraph) -> None:
        self._graph = new_graph

    @property
    def current_scene_id(self) -> str | None:
        return self._current_scene_id

    @current_scene_id.setter
    def current_scene_id(self, scene_id: str | None) -> None:
        self._current_scene_id = scene_id

    @property
    def beat_index(self) -> int:
        return self._beat_index

    @beat_index.setter
    def beat_index(self, index: int) -> None:
        self._beat_index = max(0, index)

    @property
    def is_ended(self) -> bool:
        return self._is_ended

    @property
    def pending_choice(self) -> ChoicePromptEvent | None:
        return self._pending_choice

    @property
    def pending_text_input(self) -> TextInputPromptEvent | None:
        return self._pending_text_input

    @property
    def variables(self) -> StoreDict:
        return self._variables

    @property
    def visited_scenes(self) -> set[str]:
        return set(self._visited_scenes)

    @property
    def computed_variables(self) -> tuple[str, ...]:
        return tuple(self._computed_vars)

    def apply_graph_defaults(self) -> None:
        for d in self._graph.defaults or ():
            if isinstance(d, ParsedDefault):
                if d.name in self._computed_vars:
                    raise StoryRuntimeError(
                        f"Cannot assign to read-only computed variable '{d.name}'"
                    )
                if d.name == "persistent":
                    continue
                if d.name not in self._variables and d.name not in self._variables._deleted_defaults:
                    self._variables.set_default(d.name, self._evaluate_expr(d.expr_src))

    def _is_seen(self, scene_id: str) -> bool:
        if isinstance(self._persistent, MutableMapping):
            seen_list = self._persistent.get("_seen_scenes")
            if isinstance(seen_list, (list, set, tuple)):
                return scene_id in seen_list
        return scene_id in self._visited_scenes

    def _get_eval_env(self) -> dict[str, Any]:
        """Build the expression environment.

        Shadowing rule for the VM builtins (``visited``/``seen``/
        ``random``/``chance``): in call position they always resolve to
        the VM builtin, even when a user variable shares the name; bare
        name access keeps the user variable (see :class:`_EvalEnv`).
        """
        vm_builtins: dict[str, Any] = {
            "visited": lambda sid: sid in self._visited_scenes,
            "seen": self._is_seen,
            "random": lambda a=0, b=1: (
                self._rng.randint(a, b)
                if isinstance(a, int) and isinstance(b, int)
                else self._rng.uniform(a, b)
            ),
            "chance": lambda p: self._rng.random() < (p / 100.0 if p > 1 else p),
        }
        env = _EvalEnv(dict(self._variables), call_builtins=vm_builtins)
        for cname, cgetter in self._computed_vars.items():
            env[cname] = cgetter()
        env["persistent"] = self._persistent
        for builtin_name, builtin in vm_builtins.items():
            env.setdefault(builtin_name, builtin)
        return env

    def _evaluate_expr(self, expr_src: str) -> Any:
        return compile_expr(expr_src).evaluate(self._get_eval_env())

    def _interpolate(self, text: str) -> str:
        if self.translate_fn is not None and text:
            text = self.translate_fn(text)
        if not text or "[" not in text:
            return text

        def repl(match: re.Match[str]) -> str:
            full = match.group(0)
            if full in ("[[", "]]"):
                return full[0]
            var_name = match.group(1)
            if var_name.startswith("_"):
                return f"[{var_name}]"
            if "." in var_name:
                parts = var_name.split(".")
                if any(p.startswith("_") for p in parts):
                    return f"[{var_name}]"
                p0 = parts[0]
                curr: Any = (
                    self._persistent
                    if p0 == "persistent"
                    else (
                        self._computed_vars[p0]()
                        if p0 in self._computed_vars
                        else self._variables.get(p0)
                        if p0 in self._variables
                        else None
                    )
                )
                if curr is None and p0 not in (
                    "persistent",
                    *self._computed_vars,
                    *self._variables,
                ):
                    return f"[{var_name}]"
                for p in parts[1:]:
                    if curr is not None and (isinstance(curr, dict) or hasattr(curr, "get")):
                        curr = curr.get(p)
                    elif hasattr(curr, p):
                        curr = getattr(curr, p)
                    else:
                        return f"[{var_name}]"
                return str(curr) if curr is not None else ""
            if var_name in self._computed_vars:
                val = self._computed_vars[var_name]()
                return str(val) if val is not None else ""
            return (
                str(self._variables[var_name]) if var_name in self._variables else f"[{var_name}]"
            )

        return _INTERPOLATION_PATTERN.sub(repl, text)

    def interpolate(self, text: str) -> str:
        return self._interpolate(text)

    def _set_persistent_var(self, key: str, value: Any) -> None:
        if self._persistent is None:
            from eager.core.storage import PersistentData

            self._persistent = PersistentData()
        p = self._persistent
        if hasattr(p, "__setitem__"):
            p[key] = value
        else:
            setattr(p, key, value)
        if hasattr(p, "save") and callable(p.save):
            try:
                p.save()
            except OSError:
                pass

    def _get_persistent_var(self, key: str, default: Any = None) -> Any:
        p = self._persistent
        if p is None:
            return default
        return (
            p.get(key, default)
            if hasattr(p, "get") and callable(p.get)
            else getattr(p, key, default)
        )

    def bind_computed(self, name: str, getter: Callable[[], Any]) -> None:
        if not isinstance(name, str) or not name.isidentifier() or name.startswith("_"):
            raise ValueError(f"Invalid computed variable name {name!r}")
        if name in _RESERVED_COMPUTED_NAMES:
            raise ValueError(f"Cannot bind reserved name {name!r} as a computed variable")
        if not callable(getter):
            raise TypeError(f"Computed variable getter for {name!r} must be callable")
        self._computed_vars[name] = getter

    def unbind_computed(self, name: str) -> None:
        self._computed_vars.pop(name, None)

    def set_variable(self, name: str, value: Any) -> None:
        if name in self._computed_vars:
            raise StoryRuntimeError(f"Cannot assign to read-only computed variable '{name}'")
        if name == "persistent":
            self._persistent = value
        elif name.startswith("persistent."):
            self._set_persistent_var(name[11:], value)
        else:
            self._variables[name] = value

    def get_variable(self, name: str, default: Any = None) -> Any:
        if name in self._computed_vars:
            return self._computed_vars[name]()
        if name == "persistent":
            return self._persistent
        if name.startswith("persistent."):
            return self._get_persistent_var(name[11:], default)
        return self._variables.get(name, default)

    def _build_choice_prompt(self, item: PromptChoice) -> ChoicePromptEvent:
        options: list[ChoiceOption] = []
        for i, opt in enumerate(item.options):
            enabled = True
            if opt.condition:
                try:
                    enabled = bool(self._evaluate_expr(opt.condition))
                except (ExprError, Exception) as exc:  # noqa: BLE001
                    logger.warning(
                        "Error evaluating choice condition '%s' at line %d: %s",
                        opt.condition,
                        opt.source_line,
                        exc,
                    )
                    enabled = False
            options.append(
                ChoiceOption(
                    i,
                    self._interpolate(opt.text),
                    opt.target,
                    opt.source_line,
                    opt.condition,
                    enabled,
                )
            )
        effective_timeout = (
            item.timeout if (item.timeout is not None and item.timeout > 0.0) else None
        )
        return ChoicePromptEvent(tuple(options), item.source_line, effective_timeout, item.default_index)

    def _make_input_prompt(self, item: PromptInput) -> TextInputPromptEvent:
        return TextInputPromptEvent(
            item.var_name,
            self._interpolate(item.prompt),
            self._interpolate(item.default),
            item.max_length,
            item.source_line,
        )

    def consume_rollback_guard(self) -> Literal["block", "fix"] | None:
        """Return and clear any pending rollback guard encountered since the last checkpoint."""
        guard = self._pending_rollback_guard
        self._pending_rollback_guard = None
        return guard

    def set_pending_choice_rollback_state(
        self, *, locked: bool, roll_forward_index: int | None
    ) -> None:
        """Attach rollback lock and roll-forward index metadata to the active choice prompt."""
        if self._pending_choice is not None:
            self._pending_choice = replace(
                self._pending_choice,
                locked=locked,
                roll_forward_index=roll_forward_index,
            )

    def save(self) -> StorySnapshot:
        pending_beat = (
            self._beat_index - 1
            if (self._pending_choice is not None or self._pending_text_input is not None)
            and self._beat_index > 0
            else None
        )
        vars_to_save, deleted_defaults = self._variables.export_mutable()
        return StorySnapshot(
            current_scene=self._current_scene_id,
            beat_index=self._beat_index,
            call_stack=tuple(self._call_stack),
            variables=vars_to_save,
            visited_scenes=tuple(self._visited_scenes),
            pending_choice_beat=pending_beat,
            next_transition_target=self._next_transition_target,
            just_entered_scene=self._just_entered_scene,
            is_ended=self._is_ended,
            rng_state=self._rng.getstate(),
            preamble_index=self._preamble_index,
            preamble_done=self._preamble_done,
            deleted_defaults=deleted_defaults,
        )

    def _find_beat_for_ui_text(
        self, instructions: Sequence[Any], hint_beat: int, ui_text: str | None
    ) -> int | None:
        if not ui_text:
            return None
        matches: list[int] = []
        for idx, instr in enumerate(instructions):
            if isinstance(instr, (EmitDialogue, EmitNarration, EmitAppend, EmitFreshBox)):
                raw_txt = instr.text
                if raw_txt == ui_text or self._interpolate(raw_txt) == ui_text:
                    matches.append(idx + 1)
        if not matches:
            return None
        return min(matches, key=lambda b: abs(b - hint_beat))

    def _recover_call_stack(self, stack: Sequence[CallFrame]) -> list[CallFrame]:
        recovered: list[CallFrame] = []
        for frame in stack:
            sid = frame.scene_id
            if sid not in self._graph.nodes and "__anon_" in sid:
                base = sid.split("__anon_", 1)[0]
                if base in self._graph.nodes:
                    recovered.append(CallFrame(base, 0, frame.kind))
                continue
            if (node := self._graph.nodes.get(sid)) is not None:
                clamped = max(0, min(frame.beat_index, len(node.instructions)))
                recovered.append(CallFrame(sid, clamped, frame.kind))
        return recovered

    def _resolve_scene_recovery(
        self,
        snapshot: StorySnapshot,
        *,
        scene_name: str | None = None,
        ui_text: str | None = None,
    ) -> tuple[str | None, int, list[CallFrame], bool]:
        """Resolve scene and beat index, falling back to named labels if scripts shifted."""
        stack = self._recover_call_stack(snapshot.call_stack)
        if snapshot.current_scene is None:
            return None, snapshot.beat_index, stack, False

        if (node := self._graph.nodes.get(snapshot.current_scene)) is not None:
            beat = snapshot.beat_index
            n_instr = len(node.instructions)
            if beat < 0 or beat > n_instr:
                matched = self._find_beat_for_ui_text(node.instructions, beat, ui_text)
                beat = matched if matched is not None else max(0, min(beat, n_instr))
            elif ui_text and beat > 0 and snapshot.pending_choice_beat is None:
                prev_instr = node.instructions[beat - 1]
                prev_matches = isinstance(
                    prev_instr, (EmitDialogue, EmitNarration, EmitAppend, EmitFreshBox)
                ) and (
                    prev_instr.text == ui_text or self._interpolate(prev_instr.text) == ui_text
                )
                if not prev_matches:
                    matched = self._find_beat_for_ui_text(node.instructions, beat, ui_text)
                    if matched is not None:
                        beat = matched
            return snapshot.current_scene, beat, stack, False

        # Named-label recovery fallback for missing/shifted scenes
        if "__anon_" in snapshot.current_scene:
            for i in range(len(stack) - 1, -1, -1):
                if (cand_node := self._graph.nodes.get(stack[i].scene_id)) is not None and not cand_node.is_anonymous:
                    fb_beat = stack[i].beat_index
                    return stack[i].scene_id, fb_beat, stack[:i], True
            base = snapshot.current_scene.split("__anon_", 1)[0]
            if base in self._graph.nodes:
                return base, 0, stack, True

        if scene_name:
            clean = scene_name.strip().casefold()
            for nid, cand in self._graph.nodes.items():
                if not cand.is_anonymous and cand.display_name.strip().casefold() == clean:
                    matched = self._find_beat_for_ui_text(cand.instructions, snapshot.beat_index, ui_text)
                    return nid, (matched if matched is not None else 0), stack, True

        for visited_id in reversed(snapshot.visited_scenes):
            if (cand := self._graph.nodes.get(visited_id)) is not None and not cand.is_anonymous:
                return visited_id, 0, stack, True

        raise StoryRuntimeError(
            f"Cannot restore snapshot: scene '{snapshot.current_scene}' not in SceneGraph."
        )

    def load(
        self,
        snapshot: StorySnapshot,
        *,
        scene_name: str | None = None,
        ui_text: str | None = None,
    ) -> None:
        target_scene, target_beat, recovered_stack, recovered = self._resolve_scene_recovery(
            snapshot, scene_name=scene_name, ui_text=ui_text
        )
        self._current_scene_id = target_scene
        self._beat_index = target_beat
        self._call_stack = recovered_stack
        self._visited_scenes = {sid for sid in snapshot.visited_scenes if sid in self._graph.nodes}
        if target_scene is not None:
            self._visited_scenes.add(target_scene)
        if snapshot.rng_state is not None:
            try:
                self._rng.setstate(snapshot.rng_state)
            except (TypeError, ValueError) as exc:
                logger.warning("Failed to restore PRNG state: %s", exc)

        # Overlay saved mutable state, then apply post-init defaults (with restored RNG/visited)
        self._variables.reset_for_load()
        for k, v in snapshot.variables.items():
            if k != "persistent" and not k.startswith("persistent."):
                self._variables[k] = fast_clone(v)
        for k in snapshot.deleted_defaults:
            self._variables._deleted_defaults.add(k)
        self.apply_graph_defaults()
        for k in snapshot.deleted_defaults:
            self._variables.pop(k, None)
        self._pending_choice = self._pending_text_input = None
        self._pending_rollback_guard = None
        self._next_transition_target = (
            snapshot.next_transition_target
            if snapshot.next_transition_target in self._graph.nodes
            else None
        )
        self._just_entered_scene = snapshot.just_entered_scene
        self._preamble_index, self._preamble_done, self._is_ended = (
            snapshot.preamble_index,
            snapshot.preamble_done,
            snapshot.is_ended,
        )
        if not recovered and snapshot.pending_choice_beat is not None and self._current_scene_id is not None:
            scene = self._graph.nodes.get(self._current_scene_id)
            if scene and scene.instructions:
                pb = snapshot.pending_choice_beat
                instr = scene.instructions[pb] if 0 <= pb < len(scene.instructions) else None
                if not isinstance(instr, (PromptChoice, PromptInput)):
                    prompt_indices = [
                        i
                        for i, ins in enumerate(scene.instructions)
                        if isinstance(ins, (PromptChoice, PromptInput))
                    ]
                    if prompt_indices:
                        pb = min(prompt_indices, key=lambda idx: abs(idx - pb))
                        instr = scene.instructions[pb]
                        self._beat_index = pb + 1
                if isinstance(instr, PromptChoice):
                    self._pending_choice = self._build_choice_prompt(instr)
                elif isinstance(instr, PromptInput):
                    self._pending_text_input = self._make_input_prompt(instr)

    def _pop_inline_frames(self) -> None:
        while self._call_stack and self._call_stack[-1].kind == "inline":
            self._call_stack.pop()

    def jump(self, scene_id: str) -> None:
        if scene_id not in self._graph.nodes:
            raise StoryRuntimeError(f"Cannot jump to unknown scene '{scene_id}'")
        target_node = self._graph.nodes.get(scene_id)
        if target_node is not None and not target_node.is_anonymous:
            self._pop_inline_frames()
        self._pending_choice = self._pending_text_input = None
        self._enter_scene(scene_id)

    def call(self, scene_id: str) -> None:
        if scene_id not in self._graph.nodes:
            raise StoryRuntimeError(f"Cannot call unknown subroutine scene '{scene_id}'")
        if self._current_scene_id is not None:
            self._call_stack.append(CallFrame(self._current_scene_id, self._beat_index))
        self._pending_choice = self._pending_text_input = None
        self._enter_scene(scene_id)

    def submit_text_input(self, value: str) -> None:
        if self._pending_text_input is None:
            raise StoryRuntimeError("No text input prompt currently active.")
        sanitized = "".join(
            ch for ch in value if ch not in "{}" and ord(ch) >= 32
        )[: self._pending_text_input.max_length]
        cleaned = sanitized if sanitized.strip() else self._pending_text_input.default
        self.set_variable(self._pending_text_input.var_name, cleaned)
        self._pending_text_input = None

    def choose(self, choice: int | str) -> None:
        if self._pending_choice is None:
            raise StoryRuntimeError("No choice prompt currently active to choose from.")
        opts = self._pending_choice.options
        if isinstance(choice, int):
            if not (0 <= choice < len(opts)):
                raise StoryRuntimeError(f"Choice index {choice} out of range (0..{len(opts) - 1})")
            opt = opts[choice]
            if not opt.enabled:
                raise StoryRuntimeError(
                    f"Cannot select disabled choice index {choice} ('{opt.text}')"
                )
        else:
            opt = next((o for o in opts if o.target == choice or o.text == choice), None)
            if opt is None:
                raise StoryRuntimeError(f"Choice target '{choice}' not found among active choices.")
            if not opt.enabled:
                raise StoryRuntimeError(f"Cannot select disabled choice '{choice}'")
        if opt.target is None:
            raise StoryRuntimeError(f"Choice '{choice}' has no valid target scene.")
        if opt.target not in self._graph.nodes:
            # Validate before mutating any state below (pending prompt cleared,
            # inline frames popped/pushed): a bad target must leave the VM
            # exactly as it was so the choice can be retried.
            raise StoryRuntimeError(f"Choice '{choice}' targets unknown scene '{opt.target}'.")
        if (
            self._pending_choice.locked
            and self._pending_choice.roll_forward_index is not None
            and opt.index != self._pending_choice.roll_forward_index
        ):
            raise StoryRuntimeError(
                f"Cannot change locked choice to index {opt.index} after rollback "
                f"(locked at index {self._pending_choice.roll_forward_index})."
            )
        self._pending_choice = None
        target_node = self._graph.nodes.get(opt.target)
        if (
            target_node is not None
            and target_node.is_anonymous
            and self._current_scene_id is not None
        ):
            self._call_stack.append(CallFrame(self._current_scene_id, self._beat_index, "inline"))
        else:
            self._pop_inline_frames()
        self.jump(opt.target)

    def _enter_scene(self, scene_id: str) -> None:
        self._current_scene_id, self._beat_index = scene_id, 0
        self._visited_scenes.add(scene_id)
        if isinstance(self._persistent, MutableMapping):
            seen_list = self._persistent.get("_seen_scenes")
            if not isinstance(seen_list, list):
                seen_list = []
                self._persistent["_seen_scenes"] = seen_list
                self._persistent_dirty = True
            if scene_id not in seen_list:
                seen_list.append(scene_id)
                self._persistent_dirty = True
        self._just_entered_scene, self._is_ended, self._next_transition_target = True, False, None

    def _expand_hook_exprs(self, text: str) -> str:
        """Expand balanced ``{expr}`` spans using the safe expression evaluator.

        Mirrors the scanner in :func:`eager.core.hooks.extract_hook_interpolations`
        (quote-aware, ``\\{`` escaped). Spans that fail to compile/evaluate are
        left literal with a warning, matching missing-``[var]`` behaviour.
        """
        if "{" not in text:
            return text
        out: list[str] = []
        i, n = 0, len(text)
        while i < n:
            if text[i] != "{" or (i > 0 and text[i - 1] == "\\"):
                out.append(text[i])
                i += 1
                continue
            depth = 1
            j = i + 1
            quote: str | None = None
            while j < n and depth > 0:
                ch = text[j]
                if quote is not None:
                    if ch == "\\" and j + 1 < n:
                        j += 2
                        continue
                    if ch == quote:
                        quote = None
                elif ch in ('"', "'"):
                    quote = ch
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if depth != 0:
                out.append(text[i:])
                break
            inner = text[i + 1 : j].strip()
            if not inner:
                out.append(text[i : j + 1])
            else:
                try:
                    value = compile_expr(inner).evaluate(self._get_eval_env())
                except Exception as exc:  # noqa: BLE001 - leave literal, like missing [var]
                    logger.warning("Failed to evaluate hook expression {%s}: %s", inner, exc)
                    out.append(text[i : j + 1])
                else:
                    out.append("" if value is None else str(value))
            i = j + 1
        return "".join(out)

    def _make_hook_event(self, item: EmitHook | ParsedHook) -> HookEvent:
        line_num = item.source_line if isinstance(item, EmitHook) else item.line_number
        raw_name = item.hook_name
        if "[" not in raw_name and "{" not in raw_name and self.translate_fn is None:
            # Static fast path: reuse compile-time parsed_args, but normalize
            # the command case (parser lowercases; raw hook_name may not).
            parts = raw_name.split(None, 1)
            return HookEvent(
                parts[0].lower() if parts else "",
                parts[1] if len(parts) > 1 else "",
                line_num,
                parsed_args=item.parsed_args,
            )
        expanded = self._interpolate(self._expand_hook_exprs(raw_name))
        cmd, parsed_args = parse_hook_invocation(expanded)
        return HookEvent(cmd, parsed_args.raw, line_num, parsed_args=parsed_args)

    def _make_hook_or_input_event(self, item: EmitHook | ParsedHook) -> StoryEvent:
        """Build a hook event, converting ``~ input`` into a text prompt.

        ``~ input <var> [<prompt>]`` is the hook form of ``@input``: a stage
        handler cannot pause VM execution, so the VM intercepts it here and
        returns the same ``TextInputPromptEvent`` machinery (pending state,
        sanitisation on submit, session/UI/headless handling) as the
        directive form. Arguments arrive already ``[var]``/``{expr}``
        interpolated by :meth:`_make_hook_event`.
        """
        event = self._make_hook_event(item)
        if event.hook_name != "input":
            return event
        parsed = event.parsed_args
        var_name = parsed.positional[0].strip() if parsed and parsed.positional else ""
        if not var_name or not var_name.isidentifier():
            raise StoryRuntimeError(
                f"~ input requires a variable name at line {event.line_number}"
            )
        prompt = ""
        if parsed is not None:
            if len(parsed.positional) > 1:
                prompt = parsed.positional[1]
            else:
                prompt = parsed.get_str("prompt") or ""
        default = (parsed.get_str("default") if parsed is not None else None) or ""
        max_length = parsed.get_int("max_length", 32) if parsed is not None else 32
        if max_length <= 0:
            max_length = 32
        self._pending_text_input = TextInputPromptEvent(
            var_name, prompt, default, max_length, event.line_number
        )
        return self._pending_text_input

    def _pop_call_stack(self, scene_id: str, line_number: int, reason: str) -> StoryEvent:
        if self._call_stack:
            frame = self._call_stack.pop()
            self._current_scene_id, self._beat_index = frame.scene_id, frame.beat_index
            return SceneExitEvent(
                scene_id=scene_id,
                transition_kind="return",
                target=frame.scene_id,
                line_number=line_number,
            )
        self._is_ended = True
        return StoryEndEvent(scene_id=scene_id, reason=reason)

    def _exec_set(self, item: EvalSet) -> None:
        val = self._evaluate_expr(item.expr_src)
        target, op = item.target, item.op
        default_cur = 0 if op in ("+=", "-=") else 1
        is_pers = target.startswith("persistent.")
        key = target[11:] if is_pers else target
        if is_pers and (not key or "." in key or key.startswith("_")):
            raise StoryRuntimeError(
                f"Invalid persistent variable target '{target}' at line {item.source_line}"
            )
        if not is_pers and ("." in key or not key.isidentifier()):
            raise StoryRuntimeError(
                f"Invalid variable target '{target}' at line {item.source_line}"
            )
        if not is_pers and key == "persistent":
            raise StoryRuntimeError(
                f"Invalid variable target 'persistent' at line {item.source_line}: "
                "use 'persistent.<key>' to write persistent data"
            )
        if not is_pers and key in self._computed_vars:
            raise StoryRuntimeError(
                f"Cannot assign to read-only computed variable '{key}' at line {item.source_line}"
            )
        if op != "=" and op not in _AUG_OPS:
            raise StoryRuntimeError(
                f"Unknown assignment operator '{op}' at line {item.source_line}"
            )
        try:
            if op == "=":
                new_val = val
            else:
                cur = (
                    self._get_persistent_var(key, default_cur)
                    if is_pers
                    else self._variables.get(key, default_cur)
                )
                new_val = _AUG_OPS[op](default_cur if cur is None else cur, val)
            if is_pers:
                self._set_persistent_var(key, new_val)
                self._persistent_dirty = True
            else:
                self._variables[key] = new_val
        except (ZeroDivisionError, TypeError, ValueError) as exc:
            raise StoryRuntimeError(
                f"Error executing '{target} {op} ...' at line {item.source_line}: {exc}"
            ) from exc

    def step(self) -> StoryEvent | None:
        if self._is_ended:
            return None
        if self._pending_choice is not None:
            return self._pending_choice
        if self._pending_text_input is not None:
            return self._pending_text_input
        if self._next_transition_target is not None:
            target, self._next_transition_target = self._next_transition_target, None
            self._enter_scene(target)
        if not self._preamble_done:
            while self._preamble_index < len(self._graph.preamble):
                p_item = self._graph.preamble[self._preamble_index]
                self._preamble_index += 1
                if isinstance(p_item, ParsedHook):
                    return self._make_hook_or_input_event(p_item)
                if isinstance(p_item, (ParsedCharacter, ParsedDefault)):
                    continue
                # Anything else in the preamble (dialogue, @input, append,
                # jumps, ...) has no runtime meaning and must not vanish
                # silently; the validator reports these as errors too.
                raise StoryRuntimeError(
                    f"Unsupported preamble statement {type(p_item).__name__!r} "
                    f"at line {getattr(p_item, 'line_number', '?')}"
                )
            self._preamble_done = True
        if self._current_scene_id is None:
            self._is_ended = True
            return StoryEndEvent(scene_id=None, reason="no_entry")
        scene = self._graph.nodes.get(self._current_scene_id)
        if scene is None:
            self._is_ended = True
            return StoryEndEvent(scene_id=self._current_scene_id, reason="dead_end")
        if self._just_entered_scene:
            self._just_entered_scene = False
            return SceneEnterEvent(scene.id, scene.display_name, scene.line_number)

        while self._beat_index < len(scene.instructions):
            instr = scene.instructions[self._beat_index]
            if isinstance(instr, EvalSet):
                self._exec_set(instr)
                self._beat_index += 1
                continue
            if isinstance(instr, CondJump):
                self._beat_index = (
                    self._beat_index + 1
                    if self._evaluate_expr(instr.condition)
                    else instr.target_index
                )
                continue
            if isinstance(instr, LocalJump):
                self._beat_index = instr.target_index
                continue
            if isinstance(instr, RollbackGuard):
                if self._pending_rollback_guard != "block":
                    self._pending_rollback_guard = instr.mode
                self._beat_index += 1
                continue
            self._beat_index += 1
            if isinstance(instr, EmitDialogue):
                raw_sp = self._interpolate(instr.speaker)
                cid = (
                    resolve_character_id(raw_sp, self._graph.characters)
                    if self._graph.characters
                    else None
                )
                cfg = self._graph.characters.get(cid) if cid and self._graph.characters else None
                cfg_name = cfg.get("name") if isinstance(cfg, Mapping) else None
                disp_sp = cfg_name if isinstance(cfg_name, str) else raw_sp
                return DialogueEvent(
                    disp_sp,
                    self._interpolate(instr.text),
                    instr.voice,
                    instr.emotion,
                    instr.source_line,
                    cid or raw_sp.strip().lower(),
                )
            if isinstance(instr, (EmitNarration, EmitAppend, EmitFreshBox)):
                ev_cls = (
                    NarrationEvent
                    if isinstance(instr, EmitNarration)
                    else AppendEvent
                    if isinstance(instr, EmitAppend)
                    else FreshBoxEvent
                )
                return ev_cls(text=self._interpolate(instr.text), line_number=instr.source_line)
            if isinstance(instr, EmitHook):
                return self._make_hook_or_input_event(instr)
            if isinstance(instr, PromptChoice):
                self._pending_choice = self._build_choice_prompt(instr)
                return self._pending_choice
            if isinstance(instr, PromptInput):
                self._pending_text_input = self._make_input_prompt(instr)
                return self._pending_text_input
            if isinstance(instr, Jump):
                if scene.is_anonymous:
                    self._pop_inline_frames()
                self._next_transition_target = instr.target
                return SceneExitEvent(scene.id, "jump", instr.target, instr.source_line)
            if isinstance(instr, Call):
                self._call_stack.append(CallFrame(scene.id, self._beat_index))
                self._next_transition_target = instr.target
                return SceneExitEvent(scene.id, "call", instr.target, instr.source_line)
            if isinstance(instr, Return):
                return self._pop_call_stack(scene.id, instr.source_line, "completed")
        return self._pop_call_stack(scene.id, scene.line_number, "terminal")
