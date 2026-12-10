"""Save/load, quicksave/quickload, and rollback controller for GameSession."""

from __future__ import annotations

import inspect
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any, Protocol

from eager.core.audio import AudioMixer
from eager.core.events import (
    DialogueEvent,
    NarrationEvent,
    SceneEnterEvent,
    StoryEndEvent,
)
from eager.core.saves import Checkpoint, SaveManager
from eager.core.state import CheckpointHistory, StorySnapshot
from eager.core.types import resolve_character_id
from eager.vm.runtime import StoryRuntimeError

logger = logging.getLogger(__name__)
__all__ = ["SaveController", "SaveSessionHost"]


class SaveSessionHost(Protocol):
    """Minimal host surface required by :class:`SaveController`."""

    vm: Any
    director: Any
    stage_ctrl: Any
    dialogue: Any
    audio: AudioMixer
    pacer: Any
    save_manager: SaveManager
    checkpoints: CheckpointHistory
    overlay: Any
    renderer: Any
    _last_renderer: Any
    _playtime: float
    _last_event: Any
    is_finished: bool
    mode: str

    def apply_preferences(self) -> None: ...
    def _reset_transient_state(self, *, mode: str | None = None, is_finished: bool | None = None) -> None: ...


class SaveController:
    """Manages save slots, quicksaves, checkpoints, rollback, and thumbnails."""

    def __init__(self, host: SaveSessionHost) -> None:
        self.host = host
        self._after_load_hooks: list[Callable[..., Any]] = []

    def register_after_load(self, hook: Callable[..., Any]) -> Callable[..., Any]:
        """Register a callback invoked after loading a save slot into the live session."""
        self._after_load_hooks.append(hook)
        return hook

    def _run_after_load_hooks(self, meta: Any) -> None:
        for hook in self._after_load_hooks:
            try:
                sig = inspect.signature(hook)
                params = [
                    p
                    for p in sig.parameters.values()
                    if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
                ]
                has_varargs = any(p.kind == p.VAR_POSITIONAL for p in sig.parameters.values())
                if has_varargs or len(params) >= 2:
                    hook(self.host, meta)
                elif len(params) == 1:
                    hook(self.host)
                else:
                    hook()
            except (TypeError, ValueError):
                hook(self.host)

    def capture_checkpoint(self, *, include_backlog: bool = False) -> Checkpoint:
        h = self.host
        visual = (
            h.stage_ctrl.save_visual_state()
            if hasattr(h.stage_ctrl, "save_visual_state")
            else h.director.save_visual_state(include_ui=False)
        )
        ui = (
            h.dialogue.save_ui_state()
            if getattr(h, "_has_director_dialogue", True)
            else h.director.save_ui_state()
        )
        guard = h.vm.consume_rollback_guard() if hasattr(h.vm, "consume_rollback_guard") else None
        backlog_obj = h.dialogue.backlog
        bl_len = len(backlog_obj)
        bl_cursor = getattr(backlog_obj, "cursor", bl_len)
        bl_edit = getattr(backlog_obj, "edit_depth", 0)
        return Checkpoint(
            story=h.vm.save().to_dict(),
            visual=visual,
            audio=h.audio.save_state(),
            backlog_len=bl_len,
            ui=ui,
            backlog=backlog_obj.to_list() if include_backlog else None,
            rollback_guard=guard,
            roll_forward_index=None,
            backlog_cursor=bl_cursor if bl_cursor != bl_len else None,
            backlog_edit_depth=bl_edit,
        )

    def restore_checkpoint(self, checkpoint: Checkpoint, *, scene_name: str | None = None) -> None:
        h = self.host
        snap = StorySnapshot.from_dict(checkpoint.story)
        ui_text = checkpoint.ui.get("text") if isinstance(checkpoint.ui, dict) else None
        if hasattr(h.vm, "set_pending_choice_rollback_state"):
            h.vm.load(
                snap,
                scene_name=scene_name,
                ui_text=ui_text if isinstance(ui_text, str) else None,
            )
        else:
            h.vm.load(snap)
        if hasattr(h.stage_ctrl, "load_visual_state"):
            if checkpoint.visual:
                h.stage_ctrl.load_visual_state(checkpoint.visual)
        else:
            h.director.load_visual_state(checkpoint.visual)
        h.audio.load_state(checkpoint.audio)
        h.apply_preferences()
        h._reset_transient_state()
        if not getattr(h, "_has_director_dialogue", True):
            h.director.restore_ui_state(checkpoint.ui)
        if h.vm.pending_choice is not None:
            is_locked = h.checkpoints.has_fix_guard_in_redo
            rf_idx = checkpoint.roll_forward_index
            if (is_locked or rf_idx is not None) and hasattr(
                h.vm, "set_pending_choice_rollback_state"
            ):
                h.vm.set_pending_choice_rollback_state(
                    locked=is_locked,
                    roll_forward_index=rf_idx,
                )
        backlog_obj = h.dialogue.backlog
        if checkpoint.backlog is not None:
            h.dialogue.restore_checkpoint_state(
                checkpoint.ui,
                backlog_data=checkpoint.backlog,
                backlog_len=checkpoint.backlog_len,
                pending_choice=h.vm.pending_choice,
                pending_text_input=getattr(h.vm, "pending_text_input", None),
            )
        elif hasattr(backlog_obj, "restore_slice"):
            target_cursor = (
                checkpoint.backlog_cursor
                if checkpoint.backlog_cursor is not None
                else checkpoint.backlog_len
            )
            backlog_obj.restore_slice(target_cursor, edit_depth=checkpoint.backlog_edit_depth)
            h.dialogue.restore_checkpoint_state(
                checkpoint.ui,
                backlog_data=None,
                backlog_len=None,
                pending_choice=h.vm.pending_choice,
                pending_text_input=getattr(h.vm, "pending_text_input", None),
            )
        else:
            h.dialogue.restore_checkpoint_state(
                checkpoint.ui,
                backlog_data=None,
                backlog_len=checkpoint.backlog_len,
                pending_choice=h.vm.pending_choice,
                pending_text_input=getattr(h.vm, "pending_text_input", None),
            )
        h.pacer.sync_choice_timeout(h.dialogue.active_choice_prompt)
        h.is_finished = h.vm.is_ended
        h.mode = "ended" if h.is_finished else "game"
        scene_id = h.vm.current_scene_id
        beat_key = f"{scene_id}:{h.vm.beat_index}" if scene_id is not None else None
        h.pacer.sync_beat_seen(beat_key)
        if hasattr(h.director, "predict"):
            h.director.predict(
                getattr(h, "graph", None),
                scene_id,
                h.vm.beat_index,
                checkpoints=h.checkpoints,
            )
        # I19: re-sync the overlay immediately so hit-testing in the window
        # between restore and next draw does not use stale choice/dialogue.
        overlay = getattr(h, "overlay", None)
        if overlay is not None and hasattr(overlay, "sync"):
            overlay.sync(h.dialogue.ui_state, h.dialogue.active_choice_prompt)
        # Checkpoints do not serialize the host's last event, so re-derive it
        # from the restored state. Without this a fresh session loading a
        # slot looks unstarted (``has_started`` is False, so quitting skips
        # the autosave) and a roll-forward can report the pre-rollback event.
        h._last_event = self._restored_last_event()

    def _restored_last_event(self) -> Any:
        """Reconstruct a meaningful last event from the just-restored state.

        Priority: active choice/text-input prompt, then story end, then the
        restored dialogue/narration text; otherwise a scene-enter sentinel
        for the restored scene (or a story-end sentinel when there is no
        scene), so ``has_started`` is true after any successful restore.
        This is derived state only -- the save/checkpoint schema is unchanged.
        """
        h = self.host
        dialogue = h.dialogue
        prompt = getattr(dialogue, "active_choice_prompt", None)
        if prompt is not None:
            return prompt
        text_input = getattr(dialogue, "active_text_input", None)
        if text_input is not None:
            return text_input
        scene_id = getattr(h.vm, "current_scene_id", None)
        if getattr(h, "is_finished", False) or getattr(h.vm, "is_ended", False):
            return StoryEndEvent(scene_id=scene_id, reason="restored")
        ui_state = getattr(dialogue, "ui_state", None)
        text = getattr(ui_state, "text", "") or ""
        if text:
            instr = self._restored_text_instruction(text)
            raw_line = getattr(instr, "source_line", 0) if instr is not None else 0
            line_number = (
                raw_line if isinstance(raw_line, int) and not isinstance(raw_line, bool) else 0
            )
            speaker = getattr(ui_state, "speaker", None)
            if speaker:
                voice = getattr(instr, "voice", None) if instr is not None else None
                character_id = self._restored_character_id(instr)
                return DialogueEvent(
                    speaker=speaker,
                    text=text,
                    voice=voice if isinstance(voice, str) or voice is None else None,
                    emotion=getattr(ui_state, "emotion", None),
                    line_number=line_number,
                    character_id=character_id,
                )
            return NarrationEvent(text=text, line_number=line_number)
        if scene_id is not None:
            graph = getattr(h.vm, "graph", None)
            nodes = getattr(graph, "nodes", None)
            node = nodes.get(scene_id) if isinstance(nodes, Mapping) else None
            raw_line = getattr(node, "line_number", 0) if node is not None else 0
            line_number = (
                raw_line if isinstance(raw_line, int) and not isinstance(raw_line, bool) else 0
            )
            return SceneEnterEvent(
                scene_id=scene_id,
                display_name=str(getattr(node, "display_name", scene_id) or scene_id),
                line_number=line_number,
            )
        return StoryEndEvent(scene_id=None, reason="restored")

    def _restored_text_instruction(self, text: str) -> Any | None:
        """Find the scene instruction whose (interpolated) text was restored.

        Mirrors the VM's UI-text beat recovery: prefer the match closest
        to the restored beat. Returns ``None`` for stub hosts or when the
        restored text (e.g. an append-merged box) matches no instruction.
        """
        h = self.host
        scene_id = getattr(h.vm, "current_scene_id", None)
        if scene_id is None:
            return None
        graph = getattr(h.vm, "graph", None)
        nodes = getattr(graph, "nodes", None)
        node = nodes.get(scene_id) if isinstance(nodes, Mapping) else None
        instructions = getattr(node, "instructions", None)
        if not isinstance(instructions, (list, tuple)):
            return None
        raw_beat = getattr(h.vm, "beat_index", 0)
        beat = raw_beat if isinstance(raw_beat, int) and not isinstance(raw_beat, bool) else 0
        interpolate = getattr(h.vm, "interpolate", None)
        best: Any | None = None
        best_distance: int | None = None
        for idx, instr in enumerate(instructions):
            raw_text = getattr(instr, "text", None)
            if not isinstance(raw_text, str):
                continue
            matched = raw_text == text
            if not matched and callable(interpolate):
                try:
                    matched = interpolate(raw_text) == text
                except Exception:  # noqa: BLE001 - fall back to no match
                    matched = False
            if not matched:
                continue
            distance = abs(idx - (beat - 1))
            if best_distance is None or distance < best_distance:
                best, best_distance = instr, distance
        return best

    def _restored_character_id(self, instr: Any | None) -> str | None:
        """Recover the character id for a matched dialogue instruction, if any."""
        if instr is None:
            return None
        raw_speaker = getattr(instr, "speaker", None)
        if not isinstance(raw_speaker, str) or not raw_speaker.strip():
            return None
        interpolate = getattr(self.host.vm, "interpolate", None)
        speaker = raw_speaker
        if callable(interpolate):
            try:
                interpolated = interpolate(raw_speaker)
            except Exception:  # noqa: BLE001 - keep the raw speaker
                interpolated = raw_speaker
            speaker = interpolated
        if not isinstance(speaker, str):
            return None
        characters = getattr(getattr(self.host.vm, "graph", None), "characters", None)
        if isinstance(characters, dict):
            try:
                resolved = resolve_character_id(speaker, characters)
            except Exception:  # noqa: BLE001 - fall back to the raw name
                resolved = None
            if resolved:
                return resolved
        return speaker.strip().lower() or None

    def save_metadata(self) -> dict[str, Any]:
        h = self.host
        scene_id = h.vm.current_scene_id
        node = h.vm.graph.nodes.get(scene_id) if scene_id is not None else None
        return {
            "playtime_seconds": h._playtime,
            "scene_name": node.display_name if node is not None else "",
        }

    def restore_slot(
        self,
        slot_name: str,
        cp: Checkpoint | None,
        meta: Any,
        *,
        history: Sequence[Checkpoint] = (),
    ) -> bool:
        if cp is None:
            logger.debug("Load failed: slot %r not found or empty", slot_name)
            return False
        h = self.host
        prev_playtime = h._playtime
        try:
            self.restore_checkpoint(
                cp,
                scene_name=getattr(meta, "scene_name", None) if meta is not None else None,
            )
        except (StoryRuntimeError, KeyError, ValueError) as exc:
            logger.warning("Failed to restore save slot %r: %s", slot_name, exc)
            h._playtime = prev_playtime
            return False
        logger.info("Loaded game from slot %r", slot_name)
        if meta is not None:
            h._playtime = meta.playtime_seconds
        h.checkpoints.clear()
        max_prior = max(0, h.checkpoints.max_history - 1)
        if history and max_prior > 0:
            for prior_cp in history[-max_prior:]:
                h.checkpoints.push(prior_cp)
        h.checkpoints.push(replace(cp, backlog=None) if cp.backlog is not None else cp)
        self._run_after_load_hooks(meta)
        return True

    def capture_slot_thumbnail(self, slot_name: str) -> None:
        h = self.host
        r = h.renderer or h._last_renderer
        if r is None or not hasattr(r, "save_frame"):
            return
        thumb_path = h.save_manager.thumbnail_path(slot_name)
        try:
            r.save_frame(thumb_path)
            if hasattr(r, "asset_resolver") and hasattr(r.asset_resolver, "evict"):
                r.asset_resolver.evict(f"__thumb_{slot_name}")
        except Exception as exc:  # noqa: BLE001
            logger.debug("Failed to capture thumbnail for %r: %s", slot_name, exc)

    def save_game(self, slot_name: str) -> Any:
        logger.info("Saving game to slot %r", slot_name)
        self.capture_slot_thumbnail(slot_name)
        cp = self.capture_checkpoint(include_backlog=True)
        hist = self.host.checkpoints.export_saved_history(exclude_latest=True)
        return self.host.save_manager.save_slot(
            slot_name,
            cp,
            metadata_extra=self.save_metadata(),
            history=hist,
        )

    def load_game(self, slot_name: str) -> bool:
        sm = self.host.save_manager
        if hasattr(sm, "load_slot_data"):
            loaded = sm.load_slot_data(slot_name)
            if loaded is not None:
                return self.restore_slot(
                    slot_name, loaded.checkpoint, loaded.metadata, history=loaded.history
                )
            return False
        return self.restore_slot(slot_name, sm.load_slot(slot_name), sm.get_slot_metadata(slot_name))

    def delete_save_slot(self, slot_name: str) -> bool:
        return self.host.save_manager.delete_slot(slot_name)

    def quicksave(self) -> Any:
        h = self.host
        cp = self.capture_checkpoint(include_backlog=True)
        hist = h.checkpoints.export_saved_history(exclude_latest=True)
        result = h.save_manager.quicksave(cp, history=hist, **self.save_metadata())
        self.capture_slot_thumbnail(result.slot_name)
        if h.overlay is not None:
            h.overlay.show_toast("Saved to quickslot", 2.0)
        return result

    def quickload(self) -> bool:
        h = self.host
        sm = h.save_manager
        slot = sm._latest_rotated_slot("quick", sm.max_quicksaves)
        if hasattr(sm, "quickload_data"):
            loaded = sm.quickload_data()
            ok = (
                self.restore_slot(
                    slot or "quick",
                    loaded.checkpoint,
                    loaded.metadata,
                    history=loaded.history,
                )
                if loaded is not None
                else False
            )
        else:
            meta = sm.get_slot_metadata(slot) if slot is not None else None
            ok = self.restore_slot(slot or "quick", sm.quickload(), meta)
        if ok and h.overlay is not None:
            h.overlay.show_toast("Loaded quickslot", 2.0)
        return ok

    @property
    def can_rollback(self) -> bool:
        return self.host.checkpoints.can_rollback

    @property
    def can_roll_forward(self) -> bool:
        return self.host.checkpoints.can_roll_forward

    def rollback(self) -> bool:
        prev = self.host.checkpoints.step_back()
        if prev is None:
            return False
        logger.debug("Rolling back to previous checkpoint")
        self.restore_checkpoint(prev)
        return True

    def roll_forward(self) -> bool:
        nxt = self.host.checkpoints.step_forward()
        if nxt is None:
            return False
        logger.debug("Rolling forward to next checkpoint")
        self.restore_checkpoint(nxt)
        return True

    def rollback_to_backlog_index(self, entry_index: int) -> bool:
        h = self.host
        # entry_index is an absolute backlog cursor position (HistoryScreen
        # passes cursor - len(visible) + idx); match on the checkpoint's
        # effective cursor, not the capped backlog_len.
        target_idx = h.checkpoints.find_index_for_effective_cursor(entry_index + 1)
        if target_idx is None:
            return False
        steps = h.checkpoints.depth - 1 - target_idx
        if steps <= 0 or not h.checkpoints.can_rollback_steps(steps):
            return False
        for _ in range(steps):
            if not self.rollback():
                return False
        return True
