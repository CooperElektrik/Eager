"""Playback pacing controller for typewriter reveal, auto-forward, skip mode, and beat tracking."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from eager.core.text import TextReveal
    from eager.session import GameSession

__all__ = ["PlaybackPacer"]


class PlaybackPacer:
    """Coordinates auto-forward, skip-mode, choice timeout, and seen-beat state."""

    def __init__(
        self,
        seen_beats: set[str] | None = None,
        skip_interval: float = 0.03,
        dialogue: Any = None,
    ) -> None:
        self.dialogue: Any = dialogue
        self.skip_mode: bool = False
        self.auto_mode: bool = False
        self._skip_timer: float = 0.0
        self.auto_timer: float = 0.0
        self.skip_interval: float = skip_interval
        self._choice_timeout_remaining: float | None = None
        self._choice_timeout_total: float | None = None
        self._seen_beats_set: set[str] = seen_beats if seen_beats is not None else set()
        self._last_beat_key: str | None = None
        self._current_beat_previously_seen: bool = False

    @property
    def text_reveal(self) -> TextReveal | None:
        """Return the active TextReveal owned by DialogueController, if any."""
        return getattr(self.dialogue, "text_reveal", None) if self.dialogue is not None else None

    def setup_text_reveal(
        self,
        text: str,
        text_speed: float,
        target: Any = None,
        *,
        initial_visible_chars: int = 0,
    ) -> None:
        """Delegate typewriter reveal initialization to DialogueController."""
        dlg = (
            self.dialogue
            if self.dialogue is not None
            else getattr(target, "dialogue_ctrl", target)
        )
        if dlg is not None and hasattr(dlg, "setup_text_reveal"):
            dlg.setup_text_reveal(text, text_speed, initial_visible_chars=initial_visible_chars)

    def complete_text_reveal(self, target: Any = None) -> bool:
        """Finish any active typewriter reveal immediately; return True if it was still running."""
        dlg = (
            self.dialogue
            if self.dialogue is not None
            else getattr(target, "dialogue_ctrl", target)
        )
        if dlg is not None and hasattr(dlg, "complete_text_reveal"):
            return bool(dlg.complete_text_reveal())
        return False

    def sync_choice_timeout(self, prompt: Any) -> None:
        """Sync choice timeout timers from an active ChoicePromptEvent (or None)."""
        raw_timeout = prompt.timeout if prompt is not None else None
        self._choice_timeout_remaining = (
            raw_timeout if (raw_timeout is not None and raw_timeout > 0.0) else None
        )
        self._choice_timeout_total = self._choice_timeout_remaining

    def mark_beat_seen(self, beat_key: str) -> bool:
        """Record *beat_key* as seen; return True if it was newly added."""
        self._last_beat_key = beat_key
        was_seen = beat_key in self._seen_beats_set
        self._current_beat_previously_seen = was_seen
        if not was_seen:
            self._seen_beats_set.add(beat_key)
            return True
        return False

    def sync_beat_seen(self, beat_key: str | None) -> bool:
        """Sync seen-beat tracking for *beat_key* without mutating the seen set."""
        self._last_beat_key = beat_key
        self._current_beat_previously_seen = (
            beat_key in self._seen_beats_set if beat_key is not None else False
        )
        return self._current_beat_previously_seen

    def reset_transient(self, *, clear_playback: bool = False) -> None:
        """Reset transient choice timeouts, text reveal, and optionally playback flags."""
        self._choice_timeout_remaining = None
        self._choice_timeout_total = None
        if self.dialogue is not None:
            self.dialogue.text_reveal = None
        if clear_playback:
            self.skip_mode = False
            self._skip_timer = 0.0
            self.auto_mode = False
            self.auto_timer = 0.0

    def auto_progress(self, session: GameSession) -> float | None:
        """Return normalized auto-forward progress [0.0, 1.0] when auto_mode is active."""
        if not self.auto_mode:
            return None
        base_time = float(getattr(session.preferences, "auto_forward_time", 3.0))
        cur_text = session.dialogue.ui_state.text or ""
        threshold = max(0.001, base_time + min(2.0, len(cur_text) * 0.02))
        return max(0.0, min(1.0, self.auto_timer / threshold))

    def update_timers(self, safe_dt: float, session: GameSession) -> None:
        """Advance choice timeouts, typewriter reveal, skip mode, and auto-forward timers."""
        dlg = session.dialogue
        if (
            dlg.active_choice_prompt is not None
            and self._choice_timeout_remaining is not None
            and not getattr(dlg.active_choice_prompt, "locked", False)
        ):
            self._choice_timeout_remaining -= safe_dt
            if self._choice_timeout_remaining <= 0.0:
                opts = dlg.active_choice_prompt.options
                def_idx = dlg.active_choice_prompt.default_index
                chosen = None
                if 0 <= def_idx < len(opts) and opts[def_idx].enabled:
                    chosen = def_idx
                else:
                    for i, opt in enumerate(opts):
                        if opt.enabled:
                            chosen = i
                            break
                if chosen is not None:
                    session.choose(chosen)
                return

        dlg.step_text_reveal(safe_dt)

        if session.overlay is not None:
            session.overlay.update_toast(safe_dt)

        if self.skip_mode and not session.is_finished:
            dlg.complete_text_reveal()
            if dlg.active_choice_prompt is not None:
                self.skip_mode = False
            else:
                self._skip_timer += safe_dt
                step_interval = self.skip_interval if self.skip_interval > 0.0 else 0.001
                max_skip_per_frame = 32
                advances = 0
                while (
                    self.skip_mode
                    and not session._suspended
                    and not session.is_finished
                    and dlg.active_choice_prompt is None
                    and dlg.active_text_input is None
                    and self._skip_timer >= step_interval
                    and advances < max_skip_per_frame
                ):
                    self._skip_timer -= step_interval
                    advances += 1
                    if (
                        not getattr(session.preferences, "skip_unseen", False)
                        and not self._current_beat_previously_seen
                    ):
                        self.skip_mode = False
                        break

                    session.advance()
                    if (
                        not getattr(session.preferences, "skip_unseen", False)
                        and not self._current_beat_previously_seen
                    ):
                        self.skip_mode = False
                        break
                if advances >= max_skip_per_frame and self._skip_timer >= step_interval:
                    self._skip_timer = step_interval * 0.5
        elif (
            self.auto_mode
            and not session._suspended
            and not session.is_finished
            and dlg.active_choice_prompt is None
            and dlg.active_text_input is None
        ):
            reveal_done = dlg.is_reveal_complete
            voice_playing = session.audio.is_playing("voice")
            if reveal_done and not voice_playing:
                self.auto_timer += safe_dt
                base_time = float(getattr(session.preferences, "auto_forward_time", 3.0))
                cur_text = dlg.ui_state.text or ""
                extra_pause = min(2.0, len(cur_text) * 0.02)
                threshold = base_time + extra_pause
                if self.auto_timer >= threshold:
                    self.auto_timer = 0.0
                    dlg.complete_text_reveal()
                    session.advance()
