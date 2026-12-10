"""Thin coordinator wiring StageController, AudioController, and DialogueController."""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Callable
from typing import Any, ClassVar

from eager.core.assets import normalize_background_id
from eager.core.audio import AudioMixer
from eager.core.events import DialogueEvent, SceneEnterEvent
from eager.core.hooks import HookArgs, parse_hook_invocation
from eager.core.state import Backlog, UIState
from eager.core.types import CharacterConfig, Color
from eager.script.ir import (
    Call,
    CondJump,
    EmitDialogue,
    EmitHook,
    Jump,
    LocalJump,
    PromptChoice,
)
from eager.stage.compositor import StageCompositor
from eager.stage.controllers import (
    SPEAKER_DIM_TINT,
    AudioController,
    DialogueController,
    EventDispatcherLike,
    StageController,
)

logger = logging.getLogger(__name__)
# CharacterConfig is re-exported here as a deliberate package facade (stage/__init__ does the same).
__all__ = ["CharacterConfig", "StageDirector"]


class StageDirector:
    """Thin coordinator binding Stage, Audio, Dialogue controllers, and unlock hooks."""

    def __init__(
        self,
        compositor: StageCompositor,
        *,
        audio: AudioMixer | None = None,
        ui_state: UIState | None = None,
        backlog: Backlog | None = None,
        unlocks: Any | None = None,
        on_video: Any | None = None,
        is_skip_active: Callable[[], bool] | None = None,
        skip_mode_cb: Callable[[], bool] | None = None,
        get_text_speed: Callable[[], float] | None = None,
        dim_inactive_speakers: bool = True,
        dim_color: Color = SPEAKER_DIM_TINT,
        dim_duration: float = 0.15,
        on_preload: Callable[[str], Any] | None = None,
        recent_asset_limit: int = 32,
    ) -> None:
        self.compositor = compositor
        self.unlocks = unlocks
        self.on_preload: Callable[[str], Any] | None = on_preload
        self._recent_assets: deque[str] = deque(maxlen=max(1, recent_asset_limit))
        self.predicted_assets: tuple[str, ...] = ()
        skip_cb = is_skip_active or skip_mode_cb
        self.stage_ctrl = StageController(
            compositor,
            dim_inactive_speakers=dim_inactive_speakers,
            dim_color=dim_color,
            dim_duration=dim_duration,
            on_video=on_video,
        )
        self.audio_ctrl = AudioController(
            audio,
            is_skip_active=skip_cb,
            on_track_play=lambda track_id: (
                self.unlocks.unlock_track(track_id) if self.unlocks is not None else None
            ),
        )
        self.dialogue_ctrl = DialogueController(
            self.stage_ctrl,
            self.audio_ctrl,
            ui_state=ui_state,
            backlog=backlog,
            get_text_speed=get_text_speed,
            is_skip_active=skip_cb,
        )

    @property
    def ui_state(self) -> UIState:
        return self.dialogue_ctrl.ui_state

    @ui_state.setter
    def ui_state(self, val: UIState) -> None:
        self.dialogue_ctrl.ui_state = val

    def step(self, dt: float) -> None:
        self.compositor.step(dt)

    def finish_animations(self) -> None:
        self.compositor.finish_animations()

    def clear_stage(self) -> None:
        self.stage_ctrl.clear_stage()
        self.dialogue_ctrl.clear_state()

    def bind(self, dispatcher: EventDispatcherLike) -> None:
        """Register hook handlers and event listeners on an Eager EventDispatcher."""
        self.stage_ctrl.bind_hooks(dispatcher)
        self.audio_ctrl.bind_hooks(dispatcher)
        dispatcher.on_hook("unlock")(self.handle_unlock)
        dispatcher.on_hook("achievement")(self.handle_achievement)
        dispatcher.on_event(SceneEnterEvent)(self.handle_scene_enter_event)
        dispatcher.on_event(DialogueEvent)(self._record_dialogue_assets)
        for hook_name in ("bg", "scene", "show", "expr", "image"):
            dispatcher.on_hook(hook_name)(
                lambda args, _hn=hook_name: self._record_hook_assets(_hn, args)
            )
        self.dialogue_ctrl.bind_events(dispatcher)

    def set_preloader(self, preloader: Callable[[str], Any] | None) -> None:
        """Register or replace the texture/asset warming callback used by :meth:`predict`."""
        self.on_preload = preloader

    def _record_recent_asset(self, asset_id: str | None) -> None:
        if asset_id:
            self._recent_assets.append(asset_id)

    def _extract_assets_from_hook(self, hook_name: str, args: HookArgs) -> list[str]:
        out: list[str] = []
        pos = args.positional
        if hook_name in ("bg", "scene") and pos:
            out.append(normalize_background_id(pos[0]))
        elif hook_name == "show" and pos:
            cid, cfg = self.stage_ctrl.resolve_char(pos[0])
            raw_expr = (
                pos[1]
                if len(pos) >= 2
                else (
                    args.get_str("expression")
                    or args.get_str("emotion")
                    or (cfg.default_expression if cfg else "default")
                )
            )
            expr = cfg.resolve_expression(raw_expr) if cfg else raw_expr.strip().lower()
            prefix = cfg.asset_prefix if cfg and cfg.asset_prefix else cid
            out.append(f"{prefix}/{expr}")
        elif hook_name == "expr" and len(pos) >= 2:
            cid, cfg = self.stage_ctrl.resolve_char(pos[0])
            raw_expr = pos[1]
            expr = cfg.resolve_expression(raw_expr) if cfg else raw_expr.strip().lower()
            prefix = cfg.asset_prefix if cfg and cfg.asset_prefix else cid
            out.append(f"{prefix}/{expr}")
        elif hook_name == "image" and len(pos) >= 2:
            out.append(pos[1])
        return out

    def _record_hook_assets(self, hook_name: str, args: HookArgs) -> None:
        for aid in self._extract_assets_from_hook(hook_name, args):
            self._record_recent_asset(aid)

    def _record_dialogue_assets(self, event: DialogueEvent) -> None:
        if event.emotion:
            cfg = self.stage_ctrl.find_character(event.speaker, character_id=event.character_id)
            cid = (
                cfg.character_id
                if cfg is not None
                else (
                    event.character_id.strip().lower()
                    if event.character_id
                    else event.speaker.strip().lower()
                )
            )
            raw_expr = event.emotion.strip().lower()
            expr = cfg.resolve_expression(raw_expr) if cfg is not None else raw_expr
            prefix = cfg.asset_prefix if cfg and cfg.asset_prefix else cid
            self._record_recent_asset(f"{prefix}/{expr}")
        side = self.stage_ctrl.resolve_side_image(
            event.speaker, event.emotion, character_id=event.character_id
        )
        self._record_recent_asset(side)

    def _extract_assets_from_instruction(self, instr: Any) -> list[str]:
        out: list[str] = []
        if isinstance(instr, EmitHook):
            if "[" in instr.hook_name:
                return out
            cmd = instr.command or (instr.hook_name.split(None, 1)[0] if instr.hook_name else "")
            if isinstance(instr.parsed_args, HookArgs):
                parsed = instr.parsed_args
            else:
                _, parsed = parse_hook_invocation(instr.hook_name)
            out.extend(self._extract_assets_from_hook(cmd, parsed))
        elif isinstance(instr, EmitDialogue):
            if instr.emotion:
                cfg = self.stage_ctrl.find_character(instr.speaker)
                cid = cfg.character_id if cfg is not None else instr.speaker.strip().lower()
                raw_expr = instr.emotion.strip().lower()
                expr = cfg.resolve_expression(raw_expr) if cfg is not None else raw_expr
                prefix = cfg.asset_prefix if cfg and cfg.asset_prefix else cid
                out.append(f"{prefix}/{expr}")
            side = self.stage_ctrl.resolve_side_image(instr.speaker, instr.emotion)
            if side:
                out.append(side)
        return out

    def _collect_checkpoint_assets(self, checkpoints: Any, *, max_each: int = 4) -> list[str]:
        out: list[str] = []
        if checkpoints is None:
            return out

        def _entries(public_name: str, private_name: str) -> Any:
            raw = getattr(checkpoints, public_name, None)
            if callable(raw):
                try:
                    return raw()
                except Exception:  # noqa: BLE001 - fall back to the private store
                    return getattr(checkpoints, private_name, ())
            if raw is not None:
                return raw
            return getattr(checkpoints, private_name, ())

        hist = _entries("history_entries", "_history") or ()
        redo = _entries("redo_entries", "_redo") or ()
        for cp in (*list(hist)[-max_each:], *list(redo)[-max_each:]):
            visual = getattr(cp, "visual", None)
            if not isinstance(visual, dict):
                continue
            comp = visual.get("compositor")
            if not isinstance(comp, dict):
                continue
            stage = comp.get("stage")
            if not isinstance(stage, dict):
                continue
            layers = stage.get("layers")
            if not isinstance(layers, dict):
                continue
            for layer_data in layers.values():
                if not isinstance(layer_data, dict):
                    continue
                elems = layer_data.get("elements")
                if not isinstance(elems, dict):
                    continue
                for elem in elems.values():
                    if (
                        isinstance(elem, dict)
                        and isinstance(st := elem.get("state"), dict)
                        and isinstance(aid := st.get("asset_id"), str)
                        and aid
                    ):
                        out.append(aid)
        return out

    def scry(
        self,
        graph: Any,
        scene_id: str | None,
        beat_index: int = 0,
        *,
        lookahead: int = 8,
        include_branches: bool = True,
        include_recent: bool = True,
    ) -> tuple[str, ...]:
        """Scan upcoming IR beats and recent stage history, returning asset IDs to pre-warm."""
        found: list[str] = []
        if graph is not None and scene_id is not None and lookahead > 0:
            nodes = getattr(graph, "nodes", {})
            queue: deque[tuple[str, int, int]] = deque([(scene_id, max(0, beat_index), lookahead)])
            visited: set[tuple[str, int]] = set()
            entered_scenes: set[str] = set()
            while queue:
                sid, idx, budget = queue.popleft()
                if budget <= 0 or (sid, idx) in visited:
                    continue
                visited.add((sid, idx))
                if sid not in entered_scenes:
                    entered_scenes.add(sid)
                    if (bg := self.stage_ctrl.scene_backgrounds.get(sid)) is not None:
                        found.append(bg[0])
                node = nodes.get(sid)
                if node is None:
                    continue
                instrs = getattr(node, "instructions", ())
                if idx >= len(instrs):
                    continue
                instr = instrs[idx]
                found.extend(self._extract_assets_from_instruction(instr))
                if isinstance(instr, LocalJump):
                    queue.append((sid, instr.target_index, budget))
                elif isinstance(instr, CondJump):
                    queue.append((sid, idx + 1, budget - 1))
                    if include_branches:
                        queue.append((sid, instr.target_index, budget - 1))
                elif isinstance(instr, (Jump, Call)):
                    queue.append((instr.target, 0, budget - 1))
                elif isinstance(instr, PromptChoice):
                    if include_branches:
                        for opt in instr.options:
                            if opt.target:
                                queue.append((opt.target, 0, budget - 1))
                else:
                    queue.append((sid, idx + 1, budget - 1))

        if include_recent:
            for layer in self.compositor.stage.layers.values():
                for elem in layer.elements.values():
                    if elem.asset_id:
                        found.append(elem.asset_id)
            found.extend(self._recent_assets)
        return tuple(dict.fromkeys(found))

    def predict(
        self,
        graph: Any | None = None,
        scene_id: str | None = None,
        beat_index: int = 0,
        *,
        lookahead: int = 8,
        include_branches: bool = True,
        include_recent: bool = True,
        checkpoints: Any = None,
    ) -> tuple[str, ...]:
        """Predict upcoming and recent visual assets and warm them via :attr:`on_preload`."""
        assets = list(
            self.scry(
                graph,
                scene_id,
                beat_index,
                lookahead=lookahead,
                include_branches=include_branches,
                include_recent=include_recent,
            )
        )
        if include_recent and checkpoints is not None:
            assets.extend(self._collect_checkpoint_assets(checkpoints))
        deduped = tuple(dict.fromkeys(assets))
        self.predicted_assets = deduped
        if self.on_preload is not None:
            for aid in deduped:
                try:
                    self.on_preload(aid)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Preload callback failed for %r: %s", aid, exc)
        return deduped

    _UNLOCK_METHODS: ClassVar[dict[str, str]] = {
        "cg": "unlock_cg",
        "track": "unlock_track",
        "music": "unlock_track",
        "bgm": "unlock_track",
        "scene": "unlock_scene",
        "achievement": "unlock_achievement",
    }

    def handle_unlock(self, args: HookArgs) -> None:
        if self.unlocks is None or len(args.positional) < 2:
            return
        method = self._UNLOCK_METHODS.get(args.positional[0].lower())
        if method is not None:
            getattr(self.unlocks, method)(args.positional[1])

    def handle_achievement(self, args: HookArgs) -> None:
        if self.unlocks is not None and (pos := args.positional):
            self.unlocks.unlock_achievement(pos[0])

    def handle_scene_enter_event(self, event: SceneEnterEvent) -> None:
        if event.scene_id and self.unlocks is not None and "__anon_" not in event.scene_id:
            self.unlocks.unlock_scene(event.scene_id)
        if (entry := self.stage_ctrl.scene_backgrounds.get(event.scene_id)) is not None:
            self._record_recent_asset(entry[0])
        self.stage_ctrl.handle_scene_enter_event(event)
