"""Playback pacing controller for typewriter reveal, auto-forward, skip mode, and beat tracking."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from eager.core.text import TextReveal, parse_text_tags

if TYPE_CHECKING:
    from eager.session import GameSession

__all__ = ["PlaybackPacer"]


class PlaybackPacer:
    """Owns typewriter reveal, auto-forward, skip-mode, choice timeout, and seen-beat state."""

    def __init__(self, seen_beats: set[str] | None = None, skip_interval: float = 0.03) -> None:
        self.text_reveal: TextReveal | None = None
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

    def setup_text_reveal(
        self,
        text: str,
        text_speed: float,
        director: Any,
        *,
        initial_visible_chars: int = 0,
    ) -> None:
        """Initialize or immediately complete typewriter reveal for *text*."""
        if self.skip_mode or not text or text_speed <= 0.0:
            self.text_reveal = None
            director.ui_state.visible_chars = None
            return
        self.text_reveal = TextReveal(
            parse_text_tags(text),
            chars_per_second=text_speed,
            initial_visible_chars=initial_visible_chars,
        )
        if self.text_reveal.is_complete:
            director.ui_state.visible_chars = None
        else:
            director.ui_state.visible_chars = int(self.text_reveal.visible_chars)

    def complete_text_reveal(self, director: Any) -> bool:
        """Finish any active typewriter reveal immediately; return True if it was still running."""
        if self.text_reveal is not None and not self.text_reveal.is_complete:
            self.text_reveal.complete_immediately()
            director.ui_state.visible_chars = None
            return True
        return False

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
        self.text_reveal = None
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
        cur_text = session.director.ui_state.text or ""
        threshold = max(0.001, base_time + min(2.0, len(cur_text) * 0.02))
        return max(0.0, min(1.0, self.auto_timer / threshold))

    def update_timers(self, safe_dt: float, session: GameSession) -> None:
        """Advance choice timeouts, typewriter reveal, skip mode, and auto-forward timers."""
        if session.active_choice_prompt is not None and self._choice_timeout_remaining is not None:
            self._choice_timeout_remaining -= safe_dt
            if self._choice_timeout_remaining <= 0.0:
                opts = session.active_choice_prompt.options
                def_idx = session.active_choice_prompt.default_index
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

        if self.text_reveal is not None and not self.text_reveal.is_complete:
            self.text_reveal.update(safe_dt)
            if self.text_reveal.is_complete:
                session.director.ui_state.visible_chars = None
            else:
                session.director.ui_state.visible_chars = int(self.text_reveal.visible_chars)

        if session.overlay is not None:
            session.overlay.update_toast(safe_dt)

        if self.skip_mode and not session.is_finished:
            if self.text_reveal is not None:
                self.text_reveal.complete_immediately()
                session.director.ui_state.visible_chars = None
            if session.active_choice_prompt is not None:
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
                    and session.active_choice_prompt is None
                    and session.active_text_input is None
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
            and session.active_choice_prompt is None
            and session.active_text_input is None
        ):
            reveal_done = self.text_reveal is None or self.text_reveal.is_complete
            voice_playing = session.audio.is_playing("voice")
            if reveal_done and not voice_playing:
                self.auto_timer += safe_dt
                base_time = float(getattr(session.preferences, "auto_forward_time", 3.0))
                cur_text = session.director.ui_state.text or ""
                extra_pause = min(2.0, len(cur_text) * 0.02)
                threshold = base_time + extra_pause
                if self.auto_timer >= threshold:
                    self.auto_timer = 0.0
                    if self.text_reveal is not None:
                        self.text_reveal.complete_immediately()
                        session.director.ui_state.visible_chars = None
                    session.advance()
