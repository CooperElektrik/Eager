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
    TextInputPromptEvent,
)
from eager.core.hooks import HookArgs
from eager.core.state import Backlog, UIState
from eager.core.text import TextReveal, parse_text_tags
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
__all__ = [
    "SPEAKER_DIM_TINT",
    "AudioController",
    "DialogueController",
    "EventDispatcherLike",
    "StageController",
]

SPEAKER_DIM_TINT = Color(0.75, 0.75, 0.78, 1.0)
_SPEAKER_DIM_TINT = SPEAKER_DIM_TINT  # Back-compat alias for the public constant.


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
    def on_hook(self, hook_name: str, /) -> Callable[[Callable[[HookArgs], object]], object]: ...
    def on_event(self, event_type: Any, /) -> Callable[[Callable[[Any], object]], object]: ...


class StageController:
    """Manages visual stage layers, characters, backgrounds, camera, and screen effects."""

    def __init__(
        self,
        compositor: StageCompositor,
        *,
        dim_inactive_speakers: bool = True,
        dim_color: Color = SPEAKER_DIM_TINT,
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
        normalized_expressions = {
            str(k).strip().lower(): (str(v).strip().lower() if isinstance(v, str) else v)
            for k, v in (expressions or {}).items()
        }
        cfg = CharacterConfig(
            character_id=cid,
            name=name or character_id,
            default_expression=default_expression,
            default_position=default_position,
            color=parsed_color,
            expressions=normalized_expressions,
            asset_prefix=asset_prefix,
            side_image=side_image,
            voice_tag=voice_tag or "",
            text_sound=text_sound or "",
        )
        self.characters[cid] = cfg
        return cfg

    def find_character(
        self, speaker_or_id: str | None = None, *, character_id: str | None = None
    ) -> CharacterConfig | None:
        if character_id and (cid := character_id.strip().lower()) in self.characters:
            return self.characters[cid]
        if not speaker_or_id:
            return None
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

    def resolve_side_image(
        self,
        speaker: str | None,
        emotion: str | None = None,
        *,
        character_id: str | None = None,
    ) -> str | None:
        if (cfg := self.find_character(speaker, character_id=character_id)) is None:
            return None
        if cfg.side_image:
            return cfg.side_image
        if cfg.asset_prefix:
            raw_expr = emotion.strip().lower() if emotion else cfg.default_expression
            return f"{cfg.asset_prefix}_{cfg.resolve_expression(raw_expr)}"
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

    def handle_bg(self, args: HookArgs) -> None:
        if not args.positional:
            return
        asset_id = normalize_background_id(args.positional[0])
        trans = args.with_ or args.get_str("transition", "cut") or "cut"
        self.compositor.set_background(
            asset_id=asset_id,
            transition=trans,
            duration=args.get_float("duration", 0.5 if trans != "cut" else 0.0),
        )

    def handle_bg_clear(self, args: HookArgs) -> None:
        trans = args.with_ or args.get_str("transition", "cut") or "cut"
        self.compositor.clear_background(
            transition=trans,
            duration=args.get_float("duration", 0.5 if trans != "cut" else 0.0),
        )

    def handle_scene(self, args: HookArgs) -> None:
        self.compositor.clear_layer("characters")
        self._dimmed_characters.clear()
        self.handle_bg(args)

    def handle_image(self, args: HookArgs) -> None:
        if len(args.positional) < 2:
            return
        elem_id, asset_id = args.positional[0], args.positional[1]
        self.compositor.show_element(
            args.get_str("layer", "foreground") or "foreground",
            elem_id,
            asset_id,
            position=args.at or args.get_str("pos", "center") or "center",
            anchor=Anchor.from_str(args.get_str("anchor", "center") or "center"),
            opacity=args.get_float("opacity", 1.0),
            duration=args.get_float("duration", 0.0),
            z_index=args.get_int("z", 50),
            tint=_parse_hook_color(args, "tint", WHITE),
        )

    def _hide_element(self, args: HookArgs, *, from_image: bool) -> None:
        pos = list(args.positional)
        if not pos:
            return
        if not from_image and len(pos) >= 2:
            layer, elem_id = pos[0], pos[1]
        else:
            layer, elem_id = args.get_str("layer", "foreground") or "foreground", pos[0]
        self.compositor.hide_element(layer, elem_id, duration=args.get_float("duration", 0.0))

    def handle_hide_image(self, args: HookArgs) -> None:
        self._hide_element(args, from_image=True)

    def handle_hide_element(self, args: HookArgs) -> None:
        self._hide_element(args, from_image=False)

    def handle_scene_bg(self, args: HookArgs) -> None:
        if len(args.positional) < 2:
            return
        trans = args.with_ or args.get_str("transition", "crossfade") or "crossfade"
        self.register_scene_bg(
            args.positional[0],
            args.positional[1],
            transition=trans,
            duration=args.get_float("duration", 0.5),
        )

    def handle_show(self, args: HookArgs) -> None:
        if not args.positional:
            return
        cid, cfg = self.resolve_char(args.positional[0])
        raw_expr = (
            args.positional[1]
            if len(args.positional) >= 2
            else (
                args.get_str("expression")
                or args.get_str("emotion")
                or (cfg.default_expression if cfg else "default")
            )
        )
        expr = cfg.resolve_expression(raw_expr) if cfg else raw_expr.strip().lower()
        pos = (
            args.at
            or args.get_str("pos")
            or args.get_str("position")
            or (cfg.default_position if cfg else "center")
        )
        trans = args.with_ or args.get_str("transition", "fade") or "fade"
        self.compositor.show_character(
            cid,
            expr,
            position=pos,
            transition=trans,
            duration=args.get_float("duration", 0.3),
            z_index=args.get_int("z", 0),
            flip_h=args.get_bool("flip_h", False),
            flip_v=args.get_bool("flip_v", False),
            scale=args.get_float("scale", 1.0),
            scale_x=_opt_float(args, "scale_x"),
            scale_y=_opt_float(args, "scale_y"),
            rotation=args.get_float("rotation", 0.0),
            tint=_parse_hook_color(args, "tint", WHITE),
            asset_prefix=cfg.asset_prefix if cfg else None,
        )

    def handle_hide(self, args: HookArgs) -> None:
        if not args.positional:
            return
        cid, _ = self.resolve_char(args.positional[0])
        trans = args.with_ or args.get_str("transition", "fade") or "fade"
        self.compositor.hide_character(
            cid, transition=trans, duration=args.get_float("duration", 0.3)
        )

    def handle_move(self, args: HookArgs) -> None:
        if not args.positional:
            return
        cid, _ = self.resolve_char(args.positional[0])
        target_pos = (
            args.to
            or args.at
            or (args.positional[1] if len(args.positional) >= 2 else None)
            or args.get_str("pos")
            or args.get_str("position")
        )
        if target_pos is None:
            return
        easing = args.get_str("easing", "ease_in_out_quad") or "ease_in_out_quad"
        try:
            self.compositor.move_character(
                cid,
                target_pos,
                duration=args.get_float("duration", 0.5),
                easing=easing,
            )
        except ValueError:
            self.compositor.move_character(
                cid,
                target_pos,
                duration=args.get_float("duration", 0.5),
                easing="ease_in_out_quad",
            )

    def handle_expr(self, args: HookArgs) -> None:
        if len(args.positional) < 2:
            return
        cid, cfg = self.resolve_char(args.positional[0])
        raw_expr = args.positional[1]
        self.compositor.set_expression(
            cid,
            cfg.resolve_expression(raw_expr) if cfg else raw_expr.strip().lower(),
            asset_prefix=cfg.asset_prefix if cfg else None,
        )

    def _screen_effect(
        self, args: HookArgs, fn: Callable[..., None], default_dur: float, default_color: Color
    ) -> None:
        fn(
            duration=args.get_float("duration", default_dur),
            color=_parse_hook_color(args, "color", default_color),
        )

    def handle_fade_in(self, args: HookArgs) -> None:
        self._screen_effect(args, self.compositor.fade_in, 1.0, BLACK)

    def handle_fade_out(self, args: HookArgs) -> None:
        self._screen_effect(args, self.compositor.fade_out, 1.0, BLACK)

    def handle_flash(self, args: HookArgs) -> None:
        self._screen_effect(args, self.compositor.flash, 0.15, WHITE)

    def handle_shake(self, args: HookArgs) -> None:
        self.compositor.shake(
            intensity=args.get_float("intensity", 1.0),
            duration=args.get_float("duration", 0.3),
        )

    def handle_camera(self, args: HookArgs) -> None:
        if args.positional and args.positional[0].lower() == "reset":
            self.compositor.reset_camera(
                duration=args.get_float("duration", 0.5),
                easing=args.get_str("easing", "ease_in_out_quad") or "ease_in_out_quad",
            )
            return
        if args.positional and args.positional[0].lower() == "pan":
            # "pan" is accepted as an explicit no-op token; camera motion is
            # driven by x=/y=/zoom= kwargs. Positional coordinates after
            # "pan" are not a supported syntax, so warn instead of silently
            # ignoring them.
            if len(args.positional) > 1:
                logger.warning(
                    "Unknown ~camera positional coordinates %r ignored; "
                    "use x=/y= kwargs to pan the camera",
                    args.positional[1:],
                )
        elif args.positional:
            logger.warning(
                "Unknown ~camera positional %r ignored; use x=/y=/zoom= kwargs",
                args.positional[0],
            )
        self.compositor.set_camera(
            x=_opt_float(args, "x"),
            y=_opt_float(args, "y"),
            zoom=_opt_float(args, "zoom"),
            duration=args.get_float("duration", 0.5),
            easing=args.get_str("easing", "ease_in_out_quad") or "ease_in_out_quad",
        )

    def handle_video(self, args: HookArgs) -> None:
        if args.positional and self.on_video is not None:
            self.on_video(args.positional[0], args.get_bool("skippable", True))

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

    def update_speaker_dimming(
        self, active_speaker: str | None, *, character_id: str | None = None
    ) -> None:
        if not self.dim_inactive_speakers or (
            char_layer := self.compositor.stage.get_layer("characters")
        ) is None:
            return
        if active_speaker is None and not character_id:
            self.restore_dimmed_speakers()
            return
        active_eid = self._resolve_speaker_element_id(
            active_speaker or "", character_id=character_id
        )
        for eid, elem in char_layer.elements.items():
            if eid == active_eid:
                if eid in self._dimmed_characters:
                    self._set_char_tint(elem, WHITE)
                    self._dimmed_characters.discard(eid)
            elif eid not in self._dimmed_characters and elem.state.tint == WHITE:
                self._set_char_tint(elem, self.dim_color)
                self._dimmed_characters.add(eid)

    def _resolve_speaker_element_id(
        self, speaker: str, *, character_id: str | None = None
    ) -> str:
        low = speaker.strip().lower()
        cid_low = character_id.strip().lower() if character_id else None
        if (char_layer := self.compositor.stage.get_layer("characters")) is None:
            return cid_low or low
        if cid_low and char_layer.has_element(cid_low):
            return cid_low
        if low and char_layer.has_element(low):
            return low
        if (cfg := self.find_character(speaker, character_id=character_id)) is not None:
            if char_layer.has_element(cfg.character_id):
                return cfg.character_id
            if cfg.asset_prefix and char_layer.has_element(cfg.asset_prefix):
                return cfg.asset_prefix
        return cid_low or low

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

    def play_text_sound(self, text_sound: str | None) -> None:
        if self.audio is None:
            return
        sound = text_sound.strip() if isinstance(text_sound, str) else ""
        if not sound:
            return
        if self.is_skip_active is not None and self.is_skip_active():
            return
        self.audio.play("sound", sound)

    def handle_crossfade_bgm(self, args: HookArgs) -> None:
        if self.audio is None:
            return
        if not args.positional:
            return
        track = args.positional[0]
        self.audio.crossfade_bgm(
            track,
            duration=args.get_float("duration", 1.0),
            volume=_opt_float(args, "volume"),
            loop=args.get_bool("loop", True),
            loop_start=_opt_float(args, "loop_start"),
            loop_end=_opt_float(args, "loop_end"),
        )
        if self.on_track_play is not None:
            self.on_track_play(track)

    def handle_play(self, args: HookArgs, channel: str | None = None) -> None:
        if self.audio is None:
            return
        pos, kw = args.positional, args.kwargs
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
            loop=args.get_bool("loop") if "loop" in kw else None,
            fade_in=args.get_float("fade", args.get_float("fade_in", 0.0)),
            volume=_opt_float(args, "volume"),
            loop_start=_opt_float(args, "loop_start"),
            loop_end=_opt_float(args, "loop_end"),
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
        ).strip().lower()

    def handle_stop(self, args: HookArgs, channel: str | None = None) -> None:
        if self.audio is None:
            return
        chan = self._resolve_audio_channel(args, channel, "all")
        fade_out = args.get_float("fade", args.get_float("fade_out", 0.0))
        if chan == "all":
            self.audio.stop_all(fade_out=fade_out)
        else:
            self.audio.stop(chan, fade_out=fade_out)

    def handle_volume(self, args: HookArgs, channel: str | None = None) -> None:
        if self.audio is None:
            return
        pos = args.positional
        if channel is not None:
            chan, val_str = channel, (pos[0] if pos else args.get_str("volume"))
        elif len(pos) >= 2:
            chan, val_str = pos[0], pos[1]
        elif len(pos) == 1:
            chan, val_str = args.get_str("channel", "master") or "master", pos[0]
        else:
            chan, val_str = args.get_str("channel", "master") or "master", args.get_str("volume")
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

    def _pause_resume(self, args: HookArgs, channel: str | None, *, resume: bool) -> None:
        if self.audio is None:
            return
        chan = self._resolve_audio_channel(args, channel, "all")
        if chan == "all":
            if resume:
                self.audio.resume_all()
            else:
                self.audio.pause_all()
        elif resume:
            self.audio.resume(chan)
        else:
            self.audio.pause(chan)

    def handle_pause(self, args: HookArgs, channel: str | None = None) -> None:
        self._pause_resume(args, channel, resume=False)

    def handle_resume(self, args: HookArgs, channel: str | None = None) -> None:
        self._pause_resume(args, channel, resume=True)


class DialogueController:
    """Manages dialogue UIState, typewriter TextReveal, Backlog, and active prompts."""

    def __init__(
        self,
        stage_ctrl: StageController,
        audio_ctrl: AudioController,
        ui_state: UIState | None = None,
        *,
        backlog: Backlog | None = None,
        backlog_max_entries: int = 200,
        get_text_speed: Callable[[], float] | None = None,
        is_skip_active: Callable[[], bool] | None = None,
    ) -> None:
        self.stage_ctrl = stage_ctrl
        self.audio_ctrl = audio_ctrl
        self.ui_state = ui_state if ui_state is not None else UIState()
        self.backlog = backlog if backlog is not None else Backlog(max_entries=backlog_max_entries)
        self.text_reveal: TextReveal | None = None
        self.active_choice_prompt: ChoicePromptEvent | None = None
        self.active_text_input: TextInputPromptEvent | None = None
        self.text_input_buffer: str = ""
        self.get_text_speed = get_text_speed
        self.is_skip_active = is_skip_active
        self._active_text_sound: str = ""
        self._last_text_sound_chars: int = 0
        self._text_sound_played: bool = False

    def _reset_text_sound(self, sound: object = "") -> None:
        self._active_text_sound = sound.strip() if isinstance(sound, str) else ""
        self._last_text_sound_chars = 0
        self._text_sound_played = False

    def _is_skipping(self) -> bool:
        cb = (
            self.is_skip_active
            if self.is_skip_active is not None
            else self.audio_ctrl.is_skip_active
        )
        return bool(cb()) if cb is not None else False

    def _text_speed(self) -> float:
        return float(self.get_text_speed()) if self.get_text_speed is not None else 0.0

    @property
    def is_reveal_complete(self) -> bool:
        """True when there is no active typewriter reveal or it has finished."""
        return self.text_reveal is None or self.text_reveal.is_complete

    def setup_text_reveal(
        self,
        text: str,
        text_speed: float | None = None,
        *,
        initial_visible_chars: int = 0,
    ) -> None:
        """Initialize or immediately complete typewriter reveal for *text*."""
        speed = self._text_speed() if text_speed is None else float(text_speed)
        if self._is_skipping() or not text or speed <= 0.0:
            self.text_reveal = None
            self.ui_state.visible_chars = None
            self._last_text_sound_chars = 0
            self._text_sound_played = False
            return
        self.text_reveal = TextReveal(
            parse_text_tags(text),
            chars_per_second=speed,
            initial_visible_chars=initial_visible_chars,
        )
        self._last_text_sound_chars = int(self.text_reveal.visible_chars)
        self._text_sound_played = False
        if self.text_reveal.is_complete:
            self.ui_state.visible_chars = None
        else:
            self.ui_state.visible_chars = int(self.text_reveal.visible_chars)

    def step_text_reveal(self, dt: float) -> None:
        """Advance active typewriter reveal by *dt* seconds and sync UIState."""
        if self.text_reveal is not None and not self.text_reveal.is_complete:
            self.text_reveal.update(dt)
            if self.text_reveal.is_complete:
                self.ui_state.visible_chars = None
            else:
                self.ui_state.visible_chars = int(self.text_reveal.visible_chars)
            self._maybe_play_text_sound()

    def _sound_still_playing(self, sound: str) -> bool:
        audio = self.audio_ctrl.audio
        if audio is None:
            return False
        is_playing = getattr(audio, "is_playing", None)
        if not callable(is_playing):
            return False
        try:
            if not is_playing("sound"):
                return False
        except Exception:  # noqa: BLE001 - a duck-typed fake must not break reveal
            return False
        channels = getattr(audio, "channels", None)
        if isinstance(channels, dict):
            chan = channels.get("sound")
            current = getattr(chan, "current_asset", None) if chan is not None else None
            if current is not None:
                return bool(current == sound)
        return True

    def _maybe_play_text_sound(self) -> None:
        # AudioMixer.play() unconditionally restarts its channel, so only
        # tick when new characters appeared and this clip is not already
        # playing on the sound channel (checked after our first tick).
        if self.text_reveal is None or not self._active_text_sound:
            return
        if self.audio_ctrl.audio is None or self._is_skipping():
            return
        visible = int(self.text_reveal.visible_chars)
        if visible <= self._last_text_sound_chars:
            return
        if self._text_sound_played and self._sound_still_playing(self._active_text_sound):
            return
        self.audio_ctrl.play_text_sound(self._active_text_sound)
        self._text_sound_played = True
        self._last_text_sound_chars = visible

    def complete_text_reveal(self) -> bool:
        """Finish any active typewriter reveal immediately; return True if it was still running."""
        if self.text_reveal is not None and not self.text_reveal.is_complete:
            self.text_reveal.complete_immediately()
            self.ui_state.visible_chars = None
            return True
        if self.text_reveal is not None and self.ui_state.visible_chars is not None:
            self.ui_state.visible_chars = None
        return False

    def clear_prompts(self) -> None:
        """Clear active choice/text-input prompts and typewriter reveal state."""
        self.active_choice_prompt = None
        self.active_text_input = None
        self.text_input_buffer = ""
        self.text_reveal = None
        self._reset_text_sound()

    def clear_state(self, *, clear_backlog: bool = False) -> None:
        """Reset dialogue UIState, active prompts, and optionally the backlog."""
        self.ui_state.clear_dialogue()
        self.ui_state.clear_choices()
        self.ui_state.is_finished = False
        self.clear_prompts()
        if clear_backlog:
            self.backlog.clear()

    def save_ui_state(self) -> dict[str, Any]:
        return self.ui_state.to_dict()

    def restore_ui_state(self, state: dict[str, Any]) -> None:
        self.ui_state = UIState.from_dict(state)

    def restore_checkpoint_state(
        self,
        ui_data: dict[str, Any],
        *,
        backlog_data: list[dict[str, Any]] | None = None,
        backlog_len: int | None = None,
        pending_choice: ChoicePromptEvent | None = None,
        pending_text_input: TextInputPromptEvent | None = None,
    ) -> None:
        """Restore UIState, backlog, and active prompt state from a checkpoint."""
        self.ui_state = UIState.from_dict(ui_data)
        self.ui_state.visible_chars = None
        self.text_reveal = None
        self._reset_text_sound()
        if backlog_data is not None:
            self.backlog = Backlog.from_list(backlog_data, max_entries=self.backlog.max_entries)
        elif backlog_len is not None and len(self.backlog.entries) > backlog_len:
            self.backlog.entries = self.backlog.entries[:backlog_len]
        self.active_choice_prompt = pending_choice
        self.active_text_input = pending_text_input
        self.text_input_buffer = pending_text_input.default if pending_text_input is not None else ""

    def bind_events(self, dispatcher: EventDispatcherLike) -> None:
        for evt, handler in (
            (DialogueEvent, self.handle_dialogue_event),
            (AppendEvent, self.handle_append_event),
            (FreshBoxEvent, self.handle_fresh_box_event),
            (NarrationEvent, self.handle_narration_event),
            (ChoicePromptEvent, self.handle_choice_prompt_event),
            (TextInputPromptEvent, self.handle_text_input_prompt_event),
            (SceneExitEvent, self.handle_scene_exit_event),
            (StoryEndEvent, self.handle_story_end_event),
        ):
            dispatcher.on_event(evt)(handler)

    def handle_dialogue_event(self, event: DialogueEvent) -> None:
        cfg = self.stage_ctrl.find_character(event.speaker, character_id=event.character_id)
        if event.emotion:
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
            self.stage_ctrl.compositor.set_expression(
                cid, expr, asset_prefix=cfg.asset_prefix if cfg is not None else None
            )
        self.stage_ctrl.update_speaker_dimming(event.speaker, character_id=event.character_id)
        self.ui_state.speaker = cfg.name if cfg is not None and cfg.name else event.speaker
        self.ui_state.speaker_color = cfg.color if cfg is not None else None
        self.ui_state.emotion = event.emotion
        self.ui_state.text = event.text
        self.ui_state.side_image = self.stage_ctrl.resolve_side_image(
            event.speaker, event.emotion, character_id=event.character_id
        )
        self.ui_state.choices = []
        self.clear_prompts()
        voice_tag = getattr(cfg, "voice_tag", "") if cfg is not None else ""
        tag_clean = voice_tag.strip() if isinstance(voice_tag, str) else ""
        effective_voice = event.voice or tag_clean or None
        self._reset_text_sound(getattr(cfg, "text_sound", "") if cfg is not None else "")
        self.audio_ctrl.play_dialogue_voice(effective_voice)
        self.backlog.add(event.speaker, event.text, voice=effective_voice, emotion=event.emotion)
        self.setup_text_reveal(event.text)

    def handle_append_event(self, event: AppendEvent) -> None:
        prev_text = self.ui_state.text
        prev_text_sound = self._active_text_sound
        initial_chars = len(parse_text_tags(prev_text).plain_text) if prev_text else 0
        self.ui_state.text = f"{prev_text or ''} {event.text}".strip()
        self.ui_state.clear_choices()
        self.clear_prompts()
        self._reset_text_sound(prev_text_sound)
        self.backlog.append_to_last(event.text)
        self.setup_text_reveal(self.ui_state.text, initial_visible_chars=initial_chars)

    def handle_fresh_box_event(self, event: FreshBoxEvent) -> None:
        self.ui_state.text = event.text
        self.ui_state.clear_choices()
        self.clear_prompts()
        self.backlog.add(None, event.text)
        self.setup_text_reveal(event.text)

    def handle_narration_event(self, event: NarrationEvent) -> None:
        self.stage_ctrl.restore_dimmed_speakers()
        self.ui_state.speaker = None
        self.ui_state.speaker_color = None
        self.ui_state.emotion = None
        self.ui_state.side_image = None
        self.ui_state.text = event.text
        self.ui_state.clear_choices()
        self.clear_prompts()
        if self.audio_ctrl.audio is not None:
            self.audio_ctrl.audio.stop("voice")
        self.backlog.add(None, event.text)
        self.setup_text_reveal(event.text)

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
        self.active_choice_prompt = event
        self.text_reveal = None
        self.ui_state.visible_chars = None
        self._reset_text_sound()

    def handle_text_input_prompt_event(self, event: TextInputPromptEvent) -> None:
        self.active_text_input = event
        self.text_input_buffer = event.default
        self.text_reveal = None
        self.ui_state.visible_chars = None
        self._reset_text_sound()

    def handle_scene_exit_event(self, _event: SceneExitEvent) -> None:
        self.ui_state.clear_dialogue()
        self.ui_state.clear_choices()
        self.clear_prompts()
        self.stage_ctrl.restore_dimmed_speakers()
        if self.audio_ctrl.audio is not None:
            self.audio_ctrl.audio.stop("voice")

    def handle_story_end_event(self, _event: StoryEndEvent) -> None:
        self.stage_ctrl.restore_dimmed_speakers()
        self.ui_state.is_finished = True
        self.text_reveal = None
        self.ui_state.visible_chars = None
        self._reset_text_sound()
        if self.audio_ctrl.audio is not None:
            self.audio_ctrl.audio.stop("voice")
