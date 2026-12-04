"""Save/load, quicksave/quickload, and rollback controller for GameSession."""

from __future__ import annotations

import logging
from typing import Any, Protocol

from eager.core.audio import AudioMixer
from eager.core.saves import Checkpoint, SaveManager
from eager.core.state import Backlog, CheckpointHistory, StorySnapshot
from eager.vm.runtime import StoryRuntimeError

logger = logging.getLogger(__name__)
__all__ = ["SaveController", "SaveSessionHost"]


class SaveSessionHost(Protocol):
    """Minimal host surface required by :class:`SaveController`."""

    vm: Any
    director: Any
    audio: AudioMixer
    backlog: Backlog
    pacer: Any
    save_manager: SaveManager
    checkpoints: CheckpointHistory
    overlay: Any
    renderer: Any
    _last_renderer: Any
    _playtime: float
    active_choice_prompt: Any
    active_text_input: Any
    text_input_buffer: str
    is_finished: bool
    mode: str

    def apply_preferences(self) -> None: ...
    def _reset_transient_state(self, *, mode: str | None = None, is_finished: bool | None = None) -> None: ...


class SaveController:
    """Manages save slots, quicksaves, checkpoints, rollback, and thumbnails."""

    def __init__(self, host: SaveSessionHost) -> None:
        self.host = host

    def capture_checkpoint(self) -> Checkpoint:
        h = self.host
        return Checkpoint(
            story=h.vm.save().to_dict(),
            visual=h.director.save_visual_state(include_ui=False),
            audio=h.audio.save_state(),
            backlog_len=len(h.backlog),
            ui=h.director.save_ui_state(),
            backlog=h.backlog.to_list(),
        )

    def restore_checkpoint(self, checkpoint: Checkpoint) -> None:
        h = self.host
        h.vm.load(StorySnapshot.from_dict(checkpoint.story))
        h.director.load_visual_state(checkpoint.visual)
        h.audio.load_state(checkpoint.audio)
        h.apply_preferences()
        h.director.restore_ui_state(checkpoint.ui)
        h.director.ui_state.visible_chars = None
        h._reset_transient_state()
        if checkpoint.backlog is not None:
            h.backlog = Backlog.from_list(
                checkpoint.backlog, max_entries=h.backlog.max_entries
            )
        elif len(h.backlog.entries) > checkpoint.backlog_len:
            h.backlog.entries = h.backlog.entries[: checkpoint.backlog_len]
        h.active_choice_prompt = h.vm.pending_choice
        h.pacer._choice_timeout_remaining = (
            h.active_choice_prompt.timeout if h.active_choice_prompt is not None else None
        )
        h.pacer._choice_timeout_total = h.pacer._choice_timeout_remaining
        h.active_text_input = getattr(h.vm, "pending_text_input", None)
        h.text_input_buffer = (
            h.active_text_input.default if h.active_text_input is not None else ""
        )
        h.is_finished = h.vm.is_ended
        h.mode = "ended" if h.is_finished else "game"
        scene_id = h.vm.current_scene_id
        if scene_id is not None:
            beat_key = f"{scene_id}:{h.vm.beat_index}"
            h.pacer._last_beat_key = beat_key
            h.pacer._current_beat_previously_seen = beat_key in h.pacer._seen_beats_set
        else:
            h.pacer._last_beat_key = None
            h.pacer._current_beat_previously_seen = False

    def save_metadata(self) -> dict[str, Any]:
        h = self.host
        scene_id = h.vm.current_scene_id
        node = h.vm.graph.nodes.get(scene_id) if scene_id is not None else None
        return {
            "playtime_seconds": h._playtime,
            "scene_name": node.display_name if node is not None else "",
        }

    def restore_slot(self, slot_name: str, cp: Checkpoint | None, meta: Any) -> bool:
        if cp is None:
            logger.debug("Load failed: slot %r not found or empty", slot_name)
            return False
        h = self.host
        prev_playtime = h._playtime
        try:
            self.restore_checkpoint(cp)
        except (StoryRuntimeError, KeyError, ValueError) as exc:
            logger.warning("Failed to restore save slot %r: %s", slot_name, exc)
            h._playtime = prev_playtime
            return False
        logger.info("Loaded game from slot %r", slot_name)
        if meta is not None:
            h._playtime = meta.playtime_seconds
        h.checkpoints.clear()
        h.checkpoints.push(cp)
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
        return self.host.save_manager.save_slot(
            slot_name, self.capture_checkpoint(), metadata_extra=self.save_metadata()
        )

    def load_game(self, slot_name: str) -> bool:
        sm = self.host.save_manager
        return self.restore_slot(slot_name, sm.load_slot(slot_name), sm.get_slot_metadata(slot_name))

    def delete_save_slot(self, slot_name: str) -> bool:
        return self.host.save_manager.delete_slot(slot_name)

    def quicksave(self) -> Any:
        h = self.host
        result = h.save_manager.quicksave(self.capture_checkpoint(), **self.save_metadata())
        self.capture_slot_thumbnail(result.slot_name)
        if h.overlay is not None:
            h.overlay.show_toast("Saved to quickslot", 2.0)
        return result

    def quickload(self) -> bool:
        h = self.host
        slot = h.save_manager._latest_rotated_slot("quick", h.save_manager.max_quicksaves)
        meta = h.save_manager.get_slot_metadata(slot) if slot is not None else None
        ok = self.restore_slot(slot or "quick", h.save_manager.quickload(), meta)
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
        target_idx = h.checkpoints.find_index_for_backlog_len(entry_index + 1)
        if target_idx is None:
            return False
        steps = h.checkpoints.depth - 1 - target_idx
        if steps <= 0:
            return False
        for _ in range(steps):
            if not self.rollback():
                return False
        return True
