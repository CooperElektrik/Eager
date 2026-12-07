"""Thin coordinator wiring StageController, AudioController, and DialogueController."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

from eager.core.audio import AudioMixer
from eager.core.events import SceneEnterEvent
from eager.core.hooks import HookArgs
from eager.core.state import Backlog, UIState
from eager.core.types import CharacterConfig, Color
from eager.stage.compositor import StageCompositor
from eager.stage.controllers import (
    _SPEAKER_DIM_TINT,
    AudioController,
    DialogueController,
    EventDispatcherLike,
    StageController,
)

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
        dim_color: Color = _SPEAKER_DIM_TINT,
        dim_duration: float = 0.15,
    ) -> None:
        self.compositor = compositor
        self.unlocks = unlocks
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
        self.dialogue_ctrl.bind_events(dispatcher)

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
        self.stage_ctrl.handle_scene_enter_event(event)
