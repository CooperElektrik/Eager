"""Directs stage compositor actions from narrative engine events and script hooks."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

from eager.core.audio import AudioMixer
from eager.core.events import (
    AppendEvent,
    ChoicePromptEvent,
    DialogueEvent,
    FreshBoxEvent,
    NarrationEvent,
    SceneEnterEvent,
    SceneExitEvent,
    StoryEndEvent,
)
from eager.core.hooks import parse_hook_args
from eager.core.state import UIState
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
    """Facade bridging Eager events and screenplay hooks to Stage, Audio, and Dialogue controllers."""

    def __init__(
        self,
        compositor: StageCompositor,
        *,
        audio: AudioMixer | None = None,
        ui_state: UIState | None = None,
        unlocks: Any | None = None,
        on_video: Any | None = None,
        is_skip_active: Callable[[], bool] | None = None,
        skip_mode_cb: Callable[[], bool] | None = None,
        dim_inactive_speakers: bool = True,
        dim_color: Color = _SPEAKER_DIM_TINT,
        dim_duration: float = 0.15,
    ) -> None:
        self.compositor = compositor
        self.unlocks = unlocks
        self.stage_ctrl = StageController(
            compositor,
            dim_inactive_speakers=dim_inactive_speakers,
            dim_color=dim_color,
            dim_duration=dim_duration,
            on_video=on_video,
        )
        self.audio_ctrl = AudioController(
            audio,
            is_skip_active=is_skip_active or skip_mode_cb,
            on_track_play=lambda track_id: (
                self.unlocks.unlock_track(track_id) if self.unlocks is not None else None
            ),
        )
        self.dialogue_ctrl = DialogueController(
            self.stage_ctrl, self.audio_ctrl, ui_state=ui_state
        )

    @property
    def ui_state(self) -> UIState:
        return self.dialogue_ctrl.ui_state

    @ui_state.setter
    def ui_state(self, val: UIState) -> None:
        self.dialogue_ctrl.ui_state = val

    @property
    def audio(self) -> AudioMixer | None:
        return self.audio_ctrl.audio

    @audio.setter
    def audio(self, val: AudioMixer | None) -> None:
        self.audio_ctrl.audio = val

    @property
    def video_cb(self) -> Callable[[str, bool], None] | None:
        return self.stage_ctrl.on_video

    @video_cb.setter
    def video_cb(self, val: Callable[[str, bool], None] | None) -> None:
        self.stage_ctrl.on_video = val

    @property
    def on_video(self) -> Callable[[str, bool], None] | None:
        return self.stage_ctrl.on_video

    @on_video.setter
    def on_video(self, val: Callable[[str, bool], None] | None) -> None:
        self.stage_ctrl.on_video = val

    @property
    def is_skip_active(self) -> Callable[[], bool] | None:
        return self.audio_ctrl.is_skip_active

    @is_skip_active.setter
    def is_skip_active(self, val: Callable[[], bool] | None) -> None:
        self.audio_ctrl.is_skip_active = val

    @property
    def characters(self) -> dict[str, CharacterConfig]:
        return self.stage_ctrl.characters

    @property
    def scene_backgrounds(self) -> dict[str, tuple[str, str, float]]:
        return self.stage_ctrl.scene_backgrounds

    @property
    def dim_inactive_speakers(self) -> bool:
        return self.stage_ctrl.dim_inactive_speakers

    @dim_inactive_speakers.setter
    def dim_inactive_speakers(self, val: bool) -> None:
        self.stage_ctrl.dim_inactive_speakers = val

    @property
    def dim_color(self) -> Color:
        return self.stage_ctrl.dim_color

    @dim_color.setter
    def dim_color(self, val: Color) -> None:
        self.stage_ctrl.dim_color = val

    @property
    def dim_duration(self) -> float:
        return self.stage_ctrl.dim_duration

    @dim_duration.setter
    def dim_duration(self, val: float) -> None:
        self.stage_ctrl.dim_duration = val

    @property
    def _dimmed_characters(self) -> set[str]:
        return self.stage_ctrl._dimmed_characters

    def step(self, dt: float) -> None:
        self.compositor.step(dt)

    def finish_animations(self) -> None:
        self.compositor.finish_animations()

    def clear_stage(self) -> None:
        self.stage_ctrl.clear_stage()
        self.ui_state.speaker = None
        self.ui_state.speaker_color = None
        self.ui_state.text = ""
        self.ui_state.side_image = None
        self.ui_state.choices = []
        self.ui_state.is_finished = False

    def save_ui_state(self) -> dict[str, Any]:
        return self.dialogue_ctrl.save_ui_state()

    def restore_ui_state(self, state: dict[str, Any]) -> None:
        self.dialogue_ctrl.restore_ui_state(state)

    def save_visual_state(self, *, include_ui: bool = True) -> dict[str, Any]:
        snap = self.stage_ctrl.save_visual_state()
        if include_ui:
            snap["ui_state"] = self.save_ui_state()
        return snap

    def load_visual_state(self, state: dict[str, Any]) -> None:
        if not state:
            return
        self.stage_ctrl.load_visual_state(state)
        if ui_state := state.get("ui_state"):
            self.restore_ui_state(ui_state)

    def register_character(self, *args: Any, **kwargs: Any) -> CharacterConfig:
        return self.stage_ctrl.register_character(*args, **kwargs)

    def find_character(self, speaker_or_id: str) -> CharacterConfig | None:
        return self.stage_ctrl.find_character(speaker_or_id)

    def register_scene_bg(
        self, scene_id: str, asset_id: str, *, transition: str = "crossfade", duration: float = 0.5
    ) -> None:
        self.stage_ctrl.register_scene_bg(
            scene_id, asset_id, transition=transition, duration=duration
        )

    def resolve_side_image(self, speaker: str, emotion: str | None = None) -> str | None:
        return self.stage_ctrl.resolve_side_image(speaker, emotion)

    def bind(self, dispatcher: EventDispatcherLike) -> None:
        """Register hook handlers and event listeners on an Eager EventDispatcher."""
        self.stage_ctrl.bind_hooks(dispatcher)
        self.audio_ctrl.bind_hooks(dispatcher)
        dispatcher.on_hook("unlock")(self.handle_unlock)
        dispatcher.on_hook("achievement")(self.handle_achievement)
        dispatcher.on_event(SceneEnterEvent)(self.handle_scene_enter_event)
        dispatcher.on_event(SceneExitEvent)(self.handle_scene_exit_event)
        self.dialogue_ctrl.bind_events(dispatcher)

    _UNLOCK_METHODS: ClassVar[dict[str, str]] = {
        "cg": "unlock_cg",
        "track": "unlock_track",
        "music": "unlock_track",
        "bgm": "unlock_track",
        "scene": "unlock_scene",
        "achievement": "unlock_achievement",
    }

    def handle_unlock(self, args: str) -> None:
        if self.unlocks is None:
            return
        parsed = parse_hook_args(args)
        if len(parsed.positional) < 2:
            return
        method = self._UNLOCK_METHODS.get(parsed.positional[0].lower())
        if method is not None:
            getattr(self.unlocks, method)(parsed.positional[1])

    def handle_achievement(self, args: str) -> None:
        if self.unlocks is not None and (pos := parse_hook_args(args).positional):
            self.unlocks.unlock_achievement(pos[0])

    # Thin delegating hook/event methods for direct callers & tests
    def handle_bg(self, args: str) -> None:
        self.stage_ctrl.handle_bg(args)

    def handle_bg_clear(self, args: str) -> None:
        self.stage_ctrl.handle_bg_clear(args)

    def handle_scene(self, args: str) -> None:
        self.stage_ctrl.handle_scene(args)

    def handle_image(self, args: str) -> None:
        self.stage_ctrl.handle_image(args)

    def handle_hide_image(self, args: str) -> None:
        self.stage_ctrl.handle_hide_image(args)

    def handle_hide_element(self, args: str) -> None:
        self.stage_ctrl.handle_hide_element(args)

    def handle_scene_bg(self, args: str) -> None:
        self.stage_ctrl.handle_scene_bg(args)

    def handle_show(self, args: str) -> None:
        self.stage_ctrl.handle_show(args)

    def handle_hide(self, args: str) -> None:
        self.stage_ctrl.handle_hide(args)

    def handle_move(self, args: str) -> None:
        self.stage_ctrl.handle_move(args)

    def handle_expr(self, args: str) -> None:
        self.stage_ctrl.handle_expr(args)

    def handle_fade_in(self, args: str) -> None:
        self.stage_ctrl.handle_fade_in(args)

    def handle_fade_out(self, args: str) -> None:
        self.stage_ctrl.handle_fade_out(args)

    def handle_flash(self, args: str) -> None:
        self.stage_ctrl.handle_flash(args)

    def handle_shake(self, args: str) -> None:
        self.stage_ctrl.handle_shake(args)

    def handle_camera(self, args: str) -> None:
        self.stage_ctrl.handle_camera(args)

    def handle_video(self, args: str) -> None:
        self.stage_ctrl.handle_video(args)

    def handle_crossfade_bgm(self, args: str) -> None:
        self.audio_ctrl.handle_crossfade_bgm(args)

    def handle_play(self, args: str, channel: str | None = None) -> None:
        self.audio_ctrl.handle_play(args, channel=channel)

    def handle_stop(self, args: str, channel: str | None = None) -> None:
        self.audio_ctrl.handle_stop(args, channel=channel)

    def handle_volume(self, args: str, channel: str | None = None) -> None:
        self.audio_ctrl.handle_volume(args, channel=channel)

    def handle_pause(self, args: str, channel: str | None = None) -> None:
        self.audio_ctrl.handle_pause(args, channel=channel)

    def handle_resume(self, args: str, channel: str | None = None) -> None:
        self.audio_ctrl.handle_resume(args, channel=channel)

    def handle_dialogue_event(self, event: DialogueEvent) -> None:
        self.dialogue_ctrl.handle_dialogue_event(event)

    def handle_append_event(self, event: AppendEvent) -> None:
        self.dialogue_ctrl.handle_append_event(event)

    def handle_fresh_box_event(self, event: FreshBoxEvent) -> None:
        self.dialogue_ctrl.handle_fresh_box_event(event)

    def handle_narration_event(self, event: NarrationEvent) -> None:
        self.dialogue_ctrl.handle_narration_event(event)

    def handle_scene_enter_event(self, event: SceneEnterEvent) -> None:
        if event.scene_id and self.unlocks is not None and "__anon_" not in event.scene_id:
            self.unlocks.unlock_scene(event.scene_id)
        self.stage_ctrl.handle_scene_enter_event(event)

    def handle_scene_exit_event(self, event: SceneExitEvent) -> None:
        self.dialogue_ctrl.handle_scene_exit_event(event)

    def handle_choice_prompt_event(self, event: ChoicePromptEvent) -> None:
        self.dialogue_ctrl.handle_choice_prompt_event(event)

    def handle_story_end_event(self, event: StoryEndEvent) -> None:
        self.dialogue_ctrl.handle_story_end_event(event)
