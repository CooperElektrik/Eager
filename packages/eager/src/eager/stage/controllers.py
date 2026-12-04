"""Domain controllers for stage visuals, audio playback, and dialogue/UI state."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Protocol, overload

from eager.core.assets import normalize_background_id
from eager.core.audio import AudioMixer
from eager.core.events import (
    AppendEvent,
    ChoiceOption,
    ChoicePromptEvent,
    DialogueEvent,
    FreshBoxEvent,
    NarrationEvent,
    SceneEnterEvent,
    SceneExitEvent,
    StoryEndEvent,
)
from eager.core.hooks import HookArgs, parse_hook_args
from eager.core.state import UIState
from eager.core.types import (
    BLACK,
    WHITE,
    Anchor,
    CharacterConfig,
    Color,
    ColorParseError,
    resolve_character_id,
)
from eager.stage.compositor import StageCompositor

logger = logging.getLogger(__name__)
__all__ = ["AudioController", "DialogueController", "StageController"]

_SPEAKER_DIM_TINT = Color(0.75, 0.75, 0.78, 1.0)


@overload
def _parse_hook_color(args: HookArgs, key: str, default: Color) -> Color: ...
@overload
def _parse_hook_color(args: HookArgs, key: str, default: None) -> Color | None: ...


def _parse_hook_color(args: HookArgs, key: str, default: Color | None) -> Color | None:
    raw = args.kwargs.get(key)
    if raw is None:
        return default
    try:
        return Color.from_hex(raw)
    except (ColorParseError, ValueError, TypeError):
        return default


def _opt_float(args: HookArgs, key: str) -> float | None:
    return args.get_float(key) if key in args.kwargs else None


class EventDispatcherLike(Protocol):
    def on_hook(self, hook_name: str, /) -> Callable[[Callable[[str], object]], object]: ...
    def on_event(self, event_type: Any, /) -> Callable[[Callable[[Any], object]], object]: ...


class StageController:
    """Manages visual stage layers, characters, backgrounds, camera, and screen effects."""

    def __init__(
        self,
        compositor: StageCompositor,
        *,
        dim_inactive_speakers: bool = True,
        dim_color: Color = _SPEAKER_DIM_TINT,
        dim_duration: float = 0.15,
        on_video: Callable[[str, bool], None] | None = None,
    ) -> None:
        self.compositor = compositor
        self.characters: dict[str, CharacterConfig] = {}
        self.scene_backgrounds: dict[str, tuple[str, str, float]] = {}
        self.dim_inactive_speakers = dim_inactive_speakers
        self.dim_color = dim_color
        self.dim_duration = dim_duration
        self._dimmed_characters: set[str] = set()
        self.on_video = on_video

    def clear_stage(self) -> None:
        self.compositor.clear()
        self._dimmed_characters.clear()

    def save_visual_state(self) -> dict[str, Any]:
        return {
            "compositor": self.compositor.save_state(),
            "scene_backgrounds": {
                k: [v[0], v[1], float(v[2])] for k, v in self.scene_backgrounds.items()
            },
            "dimmed_characters": sorted(self._dimmed_characters),
        }

    def load_visual_state(self, state: dict[str, Any]) -> None:
        if comp_state := state.get("compositor"):
            self.compositor.load_state(comp_state)
        if isinstance(bg_state := state.get("scene_backgrounds"), dict):
            self.scene_backgrounds = {
                str(k): (str(v[0]), str(v[1]), float(v[2]))
                for k, v in bg_state.items()
                if isinstance(v, (list, tuple)) and len(v) == 3
            }
        self._dimmed_characters = {str(x) for x in state.get("dimmed_characters", ())}

    def register_character(
        self,
        character_id: str,
        name: str | None = None,
        *,
        default_expression: str = "default",
        default_position: str = "center",
        color: Color | str | None = None,
        expressions: dict[str, str] | None = None,
        asset_prefix: str | None = None,
        voice_tag: str | None = None,
        side_image: str | None = None,
        text_sound: str | None = None,
    ) -> CharacterConfig:
        cid = character_id.strip().lower()
        parsed_color = Color.from_hex(color) if isinstance(color, str) else color
        cfg = CharacterConfig(
            character_id=cid,
            name=name or character_id,
            default_expression=default_expression,
            default_position=default_position,
            color=parsed_color,
            expressions=expressions or {},
            asset_prefix=asset_prefix,
            side_image=side_image,
        )
        self.characters[cid] = cfg
        return cfg

    def find_character(self, speaker_or_id: str) -> CharacterConfig | None:
        if (cid := resolve_character_id(speaker_or_id, self.characters)) is not None:
            return self.characters.get(cid)
        return None

    def resolve_char(self, raw_id: str) -> tuple[str, CharacterConfig | None]:
        cfg = self.find_character(raw_id)
        return (cfg.character_id if cfg is not None else raw_id.strip().lower()), cfg

    def register_scene_bg(
        self, scene_id: str, asset_id: str, *, transition: str = "crossfade", duration: float = 0.5
    ) -> None:
        self.scene_backgrounds[scene_id] = (
            normalize_background_id(asset_id),
            transition,
            duration,
        )

    def resolve_side_image(self, speaker: str, emotion: str | None = None) -> str | None:
        if not speaker or (cfg := self.find_character(speaker)) is None:
            return None
        if cfg.side_image:
            return cfg.side_image
        if emotion:
            return f"{cfg.asset_prefix or cfg.character_id}_{cfg.expressions.get(emotion, emotion)}"
        return None

    def bind_hooks(self, dispatcher: EventDispatcherLike) -> None:
        for name in (
            "bg",
            "bg_clear",
            "scene",
            "scene_bg",
            "image",
            "hide_image",
            "hide_element",
            "show",
            "hide",
            "move",
            "expr",
            "fade_in",
            "fade_out",
            "flash",
            "shake",
            "camera",
            "video",
        ):
            dispatcher.on_hook(name)(getattr(self, f"handle_{name}"))

    def handle_bg(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if not parsed.positional:
            return
        asset_id = normalize_background_id(parsed.positional[0])
        trans = parsed.with_ or parsed.get_str("transition", "cut") or "cut"
        self.compositor.set_background(
            asset_id=asset_id,
            transition=trans,
            duration=parsed.get_float("duration", 0.5 if trans != "cut" else 0.0),
        )

    def handle_bg_clear(self, args: str) -> None:
        parsed = parse_hook_args(args)
        trans = parsed.with_ or parsed.get_str("transition", "cut") or "cut"
        self.compositor.clear_background(
            transition=trans,
            duration=parsed.get_float("duration", 0.5 if trans != "cut" else 0.0),
        )

    def handle_scene(self, args: str) -> None:
        if (char_layer := self.compositor.stage.get_layer("characters")) is not None:
            char_layer.clear()
        self._dimmed_characters.clear()
        self.handle_bg(args)

    def handle_image(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if len(parsed.positional) < 2:
            return
        elem_id, asset_id = parsed.positional[0], parsed.positional[1]
        self.compositor.show_element(
            parsed.get_str("layer", "foreground") or "foreground",
            elem_id,
            asset_id,
            position=parsed.at or parsed.get_str("pos", "center") or "center",
            anchor=Anchor.from_str(parsed.get_str("anchor", "center") or "center"),
            opacity=parsed.get_float("opacity", 1.0),
            duration=parsed.get_float("duration", 0.0),
            z_index=parsed.get_int("z", 0),
        )

    def _hide_element(self, args: str, *, from_image: bool) -> None:
        parsed = parse_hook_args(args)
        pos = list(parsed.positional)
        if not pos:
            return
        if not from_image and len(pos) >= 2:
            layer, elem_id = pos[0], pos[1]
        else:
            layer, elem_id = parsed.get_str("layer", "foreground") or "foreground", pos[0]
        self.compositor.hide_element(layer, elem_id, duration=parsed.get_float("duration", 0.0))

    def handle_hide_image(self, args: str) -> None:
        self._hide_element(args, from_image=True)

    def handle_hide_element(self, args: str) -> None:
        self._hide_element(args, from_image=False)

    def handle_scene_bg(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if len(parsed.positional) < 2:
            return
        trans = parsed.with_ or parsed.get_str("transition", "crossfade") or "crossfade"
        self.register_scene_bg(
            parsed.positional[0],
            parsed.positional[1],
            transition=trans,
            duration=parsed.get_float("duration", 0.5),
        )

    def handle_show(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if not parsed.positional:
            return
        cid, cfg = self.resolve_char(parsed.positional[0])
        raw_expr = (
            parsed.positional[1]
            if len(parsed.positional) >= 2
            else (
                parsed.get_str("expression")
                or parsed.get_str("emotion")
                or (cfg.default_expression if cfg else "default")
            )
        )
        expr = (cfg.expressions.get(raw_expr, raw_expr) if cfg else raw_expr).strip().lower()
        pos = (
            parsed.at
            or parsed.get_str("pos")
            or parsed.get_str("position")
            or (cfg.default_position if cfg else "center")
        )
        trans = parsed.with_ or parsed.get_str("transition", "fade") or "fade"
        self.compositor.show_character(
            cid,
            expr,
            position=pos,
            transition=trans,
            duration=parsed.get_float("duration", 0.3),
            z_index=parsed.get_int("z", 0),
            flip_h=parsed.get_bool("flip_h", False),
            flip_v=parsed.get_bool("flip_v", False),
            scale=parsed.get_float("scale", 1.0),
            scale_x=_opt_float(parsed, "scale_x"),
            scale_y=_opt_float(parsed, "scale_y"),
            rotation=parsed.get_float("rotation", 0.0),
            tint=_parse_hook_color(parsed, "tint", WHITE),
            asset_prefix=cfg.asset_prefix if cfg else None,
        )

    def handle_hide(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if not parsed.positional:
            return
        cid, _ = self.resolve_char(parsed.positional[0])
        trans = parsed.with_ or parsed.get_str("transition", "fade") or "fade"
        self.compositor.hide_character(
            cid, transition=trans, duration=parsed.get_float("duration", 0.3)
        )

    def handle_move(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if not parsed.positional:
            return
        cid, _ = self.resolve_char(parsed.positional[0])
        target_pos = (
            parsed.to
            or parsed.at
            or (parsed.positional[1] if len(parsed.positional) >= 2 else None)
            or parsed.get_str("pos")
            or parsed.get_str("position")
        )
        if target_pos is None:
            return
        easing = parsed.get_str("easing", "ease_in_out_quad") or "ease_in_out_quad"
        try:
            self.compositor.move_character(
                cid,
                target_pos,
                duration=parsed.get_float("duration", 0.5),
                easing=easing,
            )
        except ValueError:
            self.compositor.move_character(
                cid,
                target_pos,
                duration=parsed.get_float("duration", 0.5),
                easing="ease_in_out_quad",
            )

    def handle_expr(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if len(parsed.positional) < 2:
            return
        cid, cfg = self.resolve_char(parsed.positional[0])
        raw_expr = parsed.positional[1]
        self.compositor.set_expression(
            cid,
            cfg.expressions.get(raw_expr, raw_expr) if cfg else raw_expr,
            asset_prefix=cfg.asset_prefix if cfg else None,
        )

    def _screen_effect(
        self, args: str, fn: Callable[..., None], default_dur: float, default_color: Color
    ) -> None:
        parsed = parse_hook_args(args)
        fn(
            duration=parsed.get_float("duration", default_dur),
            color=_parse_hook_color(parsed, "color", default_color),
        )

    def handle_fade_in(self, args: str) -> None:
        self._screen_effect(args, self.compositor.fade_in, 1.0, BLACK)

    def handle_fade_out(self, args: str) -> None:
        self._screen_effect(args, self.compositor.fade_out, 1.0, BLACK)

    def handle_flash(self, args: str) -> None:
        self._screen_effect(args, self.compositor.flash, 0.15, WHITE)

    def handle_shake(self, args: str) -> None:
        parsed = parse_hook_args(args)
        self.compositor.shake(
            intensity=parsed.get_float("intensity", 1.0),
            duration=parsed.get_float("duration", 0.3),
        )

    def handle_camera(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if parsed.positional and parsed.positional[0].lower() == "reset":
            self.compositor.reset_camera(
                duration=parsed.get_float("duration", 0.5),
                easing=parsed.get_str("easing", "ease_in_out_quad") or "ease_in_out_quad",
            )
            return
        self.compositor.set_camera(
            x=_opt_float(parsed, "x"),
            y=_opt_float(parsed, "y"),
            zoom=_opt_float(parsed, "zoom"),
            duration=parsed.get_float("duration", 0.5),
            easing=parsed.get_str("easing", "ease_in_out_quad") or "ease_in_out_quad",
        )

    def handle_video(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if parsed.positional and self.on_video is not None:
            self.on_video(parsed.positional[0], parsed.get_bool("skippable", True))

    def _set_char_tint(self, elem: Any, target_tint: Color) -> None:
        if self.dim_duration > 0.0:
            self.compositor.timeline.add_tween(
                elem.state, "tint", target_tint, duration=self.dim_duration
            )
        else:
            self.compositor.timeline.cancel_tweens_for(elem.state, "tint")
            elem.state.tint = target_tint

    def restore_dimmed_speakers(self) -> None:
        if not self._dimmed_characters:
            return
        if (char_layer := self.compositor.stage.get_layer("characters")) is not None:
            for eid in self._dimmed_characters:
                if (elem := char_layer.get_element(eid)) is not None:
                    self._set_char_tint(elem, WHITE)
        self._dimmed_characters.clear()

    def update_speaker_dimming(self, active_speaker: str | None) -> None:
        if not self.dim_inactive_speakers or (
            char_layer := self.compositor.stage.get_layer("characters")
        ) is None:
            return
        if active_speaker is None:
            self.restore_dimmed_speakers()
            return
        active_eid = self._resolve_speaker_element_id(active_speaker)
        for eid, elem in char_layer.elements.items():
            if eid == active_eid:
                if eid in self._dimmed_characters:
                    self._set_char_tint(elem, WHITE)
                    self._dimmed_characters.discard(eid)
            elif eid not in self._dimmed_characters and elem.state.tint == WHITE:
                self._set_char_tint(elem, self.dim_color)
                self._dimmed_characters.add(eid)

    def _resolve_speaker_element_id(self, speaker: str) -> str:
        low = speaker.strip().lower()
        if (char_layer := self.compositor.stage.get_layer("characters")) is None:
            return low
        if char_layer.has_element(low):
            return low
        if (cfg := self.find_character(speaker)) is not None:
            if char_layer.has_element(cfg.character_id):
                return cfg.character_id
            if cfg.asset_prefix and char_layer.has_element(cfg.asset_prefix):
                return cfg.asset_prefix
        return low

    def handle_scene_enter_event(self, event: SceneEnterEvent) -> None:
        if (entry := self.scene_backgrounds.get(event.scene_id)) is not None:
            asset_id, trans, dur = entry
            self.compositor.set_background(asset_id=asset_id, transition=trans, duration=dur)

    def handle_scene_exit_event(self, _event: SceneExitEvent) -> None:
        self.restore_dimmed_speakers()


class AudioController:
    """Manages audio mixer hooks and dialogue voice playback."""

    def __init__(
        self,
        audio: AudioMixer | None = None,
        *,
        is_skip_active: Callable[[], bool] | None = None,
        on_track_play: Callable[[str], None] | None = None,
    ) -> None:
        self.audio = audio
        self.is_skip_active = is_skip_active
        self.on_track_play = on_track_play

    def bind_hooks(self, dispatcher: EventDispatcherLike) -> None:
        for name in ("crossfade_bgm", "play", "stop", "pause", "resume", "volume"):
            dispatcher.on_hook(name)(getattr(self, f"handle_{name}"))
        for raw_ch, can_ch in (
            ("bgm", "music"),
            ("music", "music"),
            ("sfx", "sound"),
            ("sound", "sound"),
            ("ambient", "ambient"),
            ("voice", "voice"),
        ):
            for prefix, fn in (
                ("play", self.handle_play),
                ("stop", self.handle_stop),
                ("pause", self.handle_pause),
                ("resume", self.handle_resume),
                ("volume", self.handle_volume),
            ):
                dispatcher.on_hook(f"{prefix}_{raw_ch}")(
                    lambda args, _fn=fn, _ch=can_ch: _fn(args, channel=_ch)
                )
        dispatcher.on_hook("volume_master")(lambda args: self.handle_volume(args, channel="master"))

    def play_dialogue_voice(self, voice: str | None) -> None:
        if self.audio is None:
            return
        if voice and not (self.is_skip_active is not None and self.is_skip_active()):
            self.audio.play("voice", voice)
        elif not voice and self.audio.is_playing("voice"):
            self.audio.stop("voice")

    def handle_crossfade_bgm(self, args: str) -> None:
        if self.audio is None:
            return
        parsed = parse_hook_args(args)
        if not parsed.positional:
            return
        self.audio.crossfade_bgm(
            parsed.positional[0],
            duration=parsed.get_float("duration", 1.0),
            volume=_opt_float(parsed, "volume"),
            loop=parsed.get_bool("loop", True),
            loop_start=_opt_float(parsed, "loop_start"),
            loop_end=_opt_float(parsed, "loop_end"),
        )

    def handle_play(self, args: str, channel: str | None = None) -> None:
        if self.audio is None:
            return
        parsed = parse_hook_args(args)
        pos, kw = parsed.positional, parsed.kwargs
        if channel is not None:
            chan = self.audio.normalize_channel(channel)
            asset_id = pos[0] if pos else kw.get("track")
        elif len(pos) >= 2:
            chan, asset_id = self.audio.normalize_channel(pos[0]), pos[1]
        elif len(pos) == 1:
            chan, asset_id = self.audio.normalize_channel(kw.get("channel", "music")), pos[0]
        elif "track" in kw:
            chan, asset_id = self.audio.normalize_channel(kw.get("channel", "music")), kw["track"]
        else:
            return
        if not asset_id:
            return
        if chan in ("sound", "voice") and self.is_skip_active is not None and self.is_skip_active():
            return
        self.audio.play(
            chan,
            asset_id,
            loop=parsed.get_bool("loop") if "loop" in kw else None,
            fade_in=parsed.get_float("fade", parsed.get_float("fade_in", 0.0)),
            volume=_opt_float(parsed, "volume"),
            loop_start=_opt_float(parsed, "loop_start"),
            loop_end=_opt_float(parsed, "loop_end"),
        )
        if chan == "music" and self.on_track_play is not None:
            self.on_track_play(asset_id)

    @staticmethod
    def _resolve_audio_channel(parsed: HookArgs, channel: str | None, default: str) -> str:
        return (
            channel
            or (parsed.positional[0] if parsed.positional else None)
            or parsed.get_str("channel")
            or default
        )

    def handle_stop(self, args: str, channel: str | None = None) -> None:
        if self.audio is None:
            return
        parsed = parse_hook_args(args)
        chan = self._resolve_audio_channel(parsed, channel, "music")
        self.audio.stop(chan, fade_out=parsed.get_float("fade", parsed.get_float("fade_out", 0.0)))

    def handle_volume(self, args: str, channel: str | None = None) -> None:
        if self.audio is None:
            return
        parsed = parse_hook_args(args)
        pos = parsed.positional
        if channel is not None:
            chan, val_str = channel, (pos[0] if pos else parsed.get_str("volume"))
        elif len(pos) >= 2:
            chan, val_str = pos[0], pos[1]
        elif len(pos) == 1:
            chan, val_str = parsed.get_str("channel", "master") or "master", pos[0]
        else:
            chan, val_str = parsed.get_str("channel", "master") or "master", parsed.get_str("volume")
        if val_str is None:
            return
        try:
            vol = float(val_str)
        except ValueError:
            return
        if chan.lower() == "master":
            self.audio.set_master_volume(vol)
        else:
            self.audio.set_volume(chan, vol)

    def _pause_resume(self, args: str, channel: str | None, *, resume: bool) -> None:
        if self.audio is None:
            return
        chan = self._resolve_audio_channel(parse_hook_args(args), channel, "")
        if resume:
            self.audio.resume(chan)
        else:
            self.audio.pause(chan)

    def handle_pause(self, args: str, channel: str | None = None) -> None:
        self._pause_resume(args, channel, resume=False)

    def handle_resume(self, args: str, channel: str | None = None) -> None:
        self._pause_resume(args, channel, resume=True)


class DialogueController:
    """Manages dialogue textbox UIState, choices, and speaker/voice coordination."""

    def __init__(
        self,
        stage_ctrl: StageController,
        audio_ctrl: AudioController,
        ui_state: UIState | None = None,
    ) -> None:
        self.stage_ctrl = stage_ctrl
        self.audio_ctrl = audio_ctrl
        self.ui_state = ui_state if ui_state is not None else UIState()

    def save_ui_state(self) -> dict[str, Any]:
        return self.ui_state.to_dict()

    def restore_ui_state(self, state: dict[str, Any]) -> None:
        self.ui_state = UIState.from_dict(state)

    def bind_events(self, dispatcher: EventDispatcherLike) -> None:
        for evt, handler in (
            (DialogueEvent, self.handle_dialogue_event),
            (AppendEvent, self.handle_append_event),
            (FreshBoxEvent, self.handle_fresh_box_event),
            (NarrationEvent, self.handle_narration_event),
            (ChoicePromptEvent, self.handle_choice_prompt_event),
            (StoryEndEvent, self.handle_story_end_event),
        ):
            dispatcher.on_event(evt)(handler)

    def handle_dialogue_event(self, event: DialogueEvent) -> None:
        cfg = self.stage_ctrl.find_character(event.speaker)
        if event.emotion:
            cid = cfg.character_id if cfg is not None else event.speaker.strip().lower()
            expr = cfg.expressions.get(event.emotion, event.emotion) if cfg is not None else event.emotion
            self.stage_ctrl.compositor.set_expression(
                cid, expr, asset_prefix=cfg.asset_prefix if cfg is not None else None
            )
        self.stage_ctrl.update_speaker_dimming(event.speaker)
        self.ui_state.speaker = cfg.name if cfg is not None else event.speaker
        self.ui_state.speaker_color = cfg.color if cfg is not None else None
        self.ui_state.emotion = event.emotion
        self.ui_state.text = event.text
        self.ui_state.side_image = self.stage_ctrl.resolve_side_image(event.speaker, event.emotion)
        self.ui_state.choices = []
        self.audio_ctrl.play_dialogue_voice(event.voice)

    def handle_append_event(self, event: AppendEvent) -> None:
        self.ui_state.text = f"{self.ui_state.text or ''} {event.text}".strip()
        self.ui_state.clear_choices()

    def handle_fresh_box_event(self, event: FreshBoxEvent) -> None:
        self.ui_state.text = event.text
        self.ui_state.clear_choices()

    def handle_narration_event(self, event: NarrationEvent) -> None:
        self.stage_ctrl.restore_dimmed_speakers()
        self.ui_state.speaker = None
        self.ui_state.speaker_color = None
        self.ui_state.emotion = None
        self.ui_state.side_image = None
        self.ui_state.text = event.text
        self.ui_state.clear_choices()
        if self.audio_ctrl.audio is not None:
            self.audio_ctrl.audio.stop("voice")

    def handle_choice_prompt_event(self, event: ChoicePromptEvent) -> None:
        self.ui_state.choices = [
            ChoiceOption(
                index=o.index,
                text=o.text,
                target=o.target,
                enabled=o.enabled,
                condition=o.condition,
            )
            for o in event.options
        ]

    def handle_scene_exit_event(self, _event: SceneExitEvent) -> None:
        self.ui_state.clear_dialogue()
        self.ui_state.clear_choices()
        self.stage_ctrl.restore_dimmed_speakers()
        if self.audio_ctrl.audio is not None:
            self.audio_ctrl.audio.stop("voice")

    def handle_story_end_event(self, _event: StoryEndEvent) -> None:
        self.stage_ctrl.restore_dimmed_speakers()
        self.ui_state.is_finished = True
        if self.audio_ctrl.audio is not None:
            self.audio_ctrl.audio.stop("voice")
