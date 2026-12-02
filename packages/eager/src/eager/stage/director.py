"""Directs stage compositor actions from narrative engine events and script hooks."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Protocol, overload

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
    CharacterConfig,
    Color,
    ColorParseError,
    resolve_character_id,
)
from eager.stage.compositor import StageCompositor

logger = logging.getLogger(__name__)
__all__ = ["CharacterConfig", "StageDirector"]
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


class _EventDispatcherLike(Protocol):
    def on_hook(self, hook_name: str, /) -> Callable[[Callable[[str], object]], object]: ...
    def on_event(self, event_type: Any, /) -> Callable[[Callable[[Any], object]], object]: ...


class StageDirector:
    """Bridges Eager events and screenplay script hooks to the StageCompositor."""

    def __init__(
        self,
        compositor: StageCompositor,
        *,
        audio: AudioMixer | None = None,
        skip_mode_cb: Callable[[], bool] | None = None,
        unlocks: Any | None = None,
        video_cb: Callable[[str, bool], None] | None = None,
    ) -> None:
        self.compositor = compositor
        self.audio = audio
        self.skip_mode_cb = skip_mode_cb
        self.unlocks = unlocks
        self.video_cb = video_cb
        self.characters: dict[str, CharacterConfig] = {}
        self.scene_backgrounds: dict[str, tuple[str, str, float]] = {}
        self.ui_state: UIState = UIState()
        self.dim_inactive_speakers: bool = True
        self._dimmed_characters: set[str] = set()

    def step(self, dt: float) -> None:
        self.compositor.step(dt)

    def finish_animations(self) -> None:
        self.compositor.finish_animations()

    def clear_stage(self) -> None:
        logger.debug("Clearing stage and resetting UI state")
        self._dimmed_characters.clear()
        self.compositor.clear()
        self.ui_state.clear_dialogue()
        self.ui_state.clear_choices()
        self.ui_state.is_finished = False

    def save_ui_state(self) -> dict[str, Any]:
        return self.ui_state.to_dict()

    def restore_ui_state(self, state: dict[str, Any]) -> None:
        self.ui_state = UIState.from_dict(state)

    def save_visual_state(self, *, include_ui: bool = True) -> dict[str, Any]:
        state: dict[str, Any] = {
            "compositor": self.compositor.save_state(),
            "scene_backgrounds": {
                k: [v[0], v[1], float(v[2])] for k, v in self.scene_backgrounds.items()
            },
            "dimmed_characters": sorted(self._dimmed_characters),
        }
        if include_ui:
            state["ui_state"] = self.save_ui_state()
        return state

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
        if ui_state := state.get("ui_state"):
            self.ui_state = UIState.from_dict(ui_state)

    def register_character(
        self,
        character_id: str,
        *,
        name: str | None = None,
        asset_prefix: str | None = None,
        default_expression: str = "default",
        default_position: str = "center",
        side_image: str | None = None,
        color: str | Color | None = None,
        expressions: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> None:
        """Register default configuration for a character."""
        cid = character_id.strip().lower()
        parsed_color: Color | None = color if isinstance(color, Color) else None
        if isinstance(color, str):
            try:
                parsed_color = Color.from_hex(color)
            except (ColorParseError, ValueError, TypeError):
                parsed_color = None
        exprs = dict(expressions) if expressions is not None else {}
        exprs.update({k: v for k, v in kwargs.items() if isinstance(v, str)})
        self.characters[cid] = CharacterConfig(
            character_id=cid,
            name=name,
            asset_prefix=asset_prefix,
            default_expression=default_expression,
            default_position=default_position,
            side_image=side_image,
            color=parsed_color,
            expressions=exprs,
        )

    def find_character(
        self, speaker: str | None, *, character_id: str | None = None
    ) -> CharacterConfig | None:
        if character_id and (cid := character_id.strip().lower()) in self.characters:
            return self.characters[cid]
        if not speaker:
            return None
        cid = resolve_character_id(speaker, self.characters)
        return self.characters.get(cid) if cid is not None else None

    def _resolve_char(self, raw_id: str) -> tuple[str, CharacterConfig | None]:
        cfg = self.find_character(raw_id)
        return (cfg.character_id if cfg is not None else raw_id.strip().lower()), cfg

    def register_scene_bg(
        self, scene_id: str, asset_id: str, *, transition: str = "crossfade", duration: float = 0.5
    ) -> None:
        norm = (
            f"bg/{asset_id}"
            if "/" not in asset_id and not asset_id.startswith(("bg/", "backgrounds/"))
            else asset_id
        )
        self.scene_backgrounds[scene_id] = (norm, transition, duration)

    def bind(self, dispatcher: _EventDispatcherLike) -> None:
        """Register hook handlers and event listeners on an Eager EventDispatcher."""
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
            "unlock",
            "achievement",
            "crossfade_bgm",
            "play",
            "stop",
            "pause",
            "resume",
            "volume",
        ):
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

        for evt, handler in (
            (DialogueEvent, self.handle_dialogue_event),
            (AppendEvent, self.handle_append_event),
            (FreshBoxEvent, self.handle_fresh_box_event),
            (NarrationEvent, self.handle_narration_event),
            (SceneEnterEvent, self.handle_scene_enter_event),
            (SceneExitEvent, self.handle_scene_exit_event),
            (ChoicePromptEvent, self.handle_choice_prompt_event),
            (StoryEndEvent, self.handle_story_end_event),
        ):
            dispatcher.on_event(evt)(handler)

    def handle_bg(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if not parsed.positional:
            return
        asset_id = parsed.positional[0]
        if "/" not in asset_id:
            asset_id = f"bg/{asset_id}"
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
            transition=trans, duration=parsed.get_float("duration", 0.5 if trans != "cut" else 0.0)
        )

    def handle_scene(self, args: str) -> None:
        if char_layer := self.compositor.stage.get_layer("characters"):
            for elem in list(char_layer.elements.values()):
                self.compositor.timeline.cancel_tweens_for(elem.state)
            char_layer.clear()
        self.handle_bg(args)

    def handle_image(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if len(parsed.positional) < 2:
            return
        self.compositor.show_element(
            layer=parsed.get_str("layer", "foreground") or "foreground",
            element_id=parsed.positional[0].strip(),
            asset_id=parsed.positional[1].strip(),
            position=parsed.at or "center",
            opacity=parsed.get_float("opacity", 1.0),
            duration=parsed.get_float("duration", 0.0),
            z_index=parsed.get_int("z", 50),
            tint=_parse_hook_color(parsed, "tint", WHITE),
        )

    def _hide_element(self, args: str, *, from_image: bool) -> None:
        parsed = parse_hook_args(args)
        pos = parsed.positional
        if len(pos) >= 2:
            layer, name = pos[0].strip(), pos[1].strip()
        elif len(pos) == 1:
            layer, name = "foreground", pos[0].strip()
        else:
            return
        if from_image:
            layer = parsed.get_str("layer", "foreground") or "foreground"
        self.compositor.hide_element(
            layer=layer, element_id=name, duration=parsed.get_float("duration", 0.0)
        )

    def handle_hide_image(self, args: str) -> None:
        self._hide_element(args, from_image=True)

    def handle_hide_element(self, args: str) -> None:
        self._hide_element(args, from_image=False)

    def handle_scene_bg(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if len(parsed.positional) < 2:
            return
        self.register_scene_bg(
            parsed.positional[0].strip(),
            parsed.positional[1].strip(),
            transition=parsed.with_ or "crossfade",
            duration=parsed.get_float("duration", 0.5),
        )

    def handle_show(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if not parsed.positional:
            return
        char_id, cfg = self._resolve_char(parsed.positional[0])
        expr = (
            parsed.positional[1].strip().lower()
            if len(parsed.positional) > 1
            else (cfg.default_expression if cfg else "default")
        )
        if cfg is not None:
            expr = cfg.resolve_expression(expr)
        self.compositor.show_character(
            character_id=char_id,
            expression=expr,
            position=parsed.at or (cfg.default_position if cfg else "center"),
            transition=parsed.with_ or parsed.get_str("transition", "fade") or "fade",
            duration=parsed.get_float("duration", 0.3),
            flip_h=parsed.get_bool("flip_h", False),
            flip_v=parsed.get_bool("flip_v", False),
            scale=parsed.get_float("scale", 1.0),
            scale_x=parsed.get_float("scale_x") if "scale_x" in parsed.kwargs else None,
            scale_y=parsed.get_float("scale_y") if "scale_y" in parsed.kwargs else None,
            rotation=parsed.get_float("rotation", 0.0),
            tint=_parse_hook_color(parsed, "tint", WHITE),
            z_index=parsed.get_int("z", 0),
            asset_prefix=cfg.asset_prefix if cfg and cfg.asset_prefix else None,
        )

    def handle_hide(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if not parsed.positional:
            return
        char_id, _ = self._resolve_char(parsed.positional[0])
        self.compositor.hide_character(
            character_id=char_id,
            transition=parsed.with_ or parsed.get_str("transition", "fade") or "fade",
            duration=parsed.get_float("duration", 0.3),
        )

    def handle_move(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if not parsed.positional:
            return
        char_id, _ = self._resolve_char(parsed.positional[0])
        dest = parsed.to or (parsed.positional[1] if len(parsed.positional) > 1 else "center")
        dur, easing = (
            parsed.get_float("duration", 0.5),
            parsed.get_str("easing", "ease_in_out_quad") or "ease_in_out_quad",
        )
        try:
            self.compositor.move_character(
                character_id=char_id, position=dest, duration=dur, easing=easing
            )
        except ValueError:
            logger.warning(
                "Unknown easing %r in ~ move; falling back to 'ease_in_out_quad'", easing
            )
            self.compositor.move_character(
                character_id=char_id, position=dest, duration=dur, easing="ease_in_out_quad"
            )

    def handle_expr(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if len(parsed.positional) < 2:
            return
        char_id, cfg = self._resolve_char(parsed.positional[0])
        expr = (
            cfg.resolve_expression(parsed.positional[1].strip().lower())
            if cfg
            else parsed.positional[1].strip().lower()
        )
        self.compositor.set_expression(
            char_id, expr, asset_prefix=cfg.asset_prefix if cfg and cfg.asset_prefix else None
        )

    def _screen_effect(
        self, args: str, method: str, default_dur: float, default_color: Color
    ) -> None:
        parsed = parse_hook_args(args)
        getattr(self.compositor, method)(
            duration=parsed.get_float("duration", default_dur),
            color=_parse_hook_color(parsed, "color", default_color),
        )

    def handle_fade_in(self, args: str) -> None:
        self._screen_effect(args, "fade_in", 1.0, BLACK)

    def handle_fade_out(self, args: str) -> None:
        self._screen_effect(args, "fade_out", 1.0, BLACK)

    def handle_flash(self, args: str) -> None:
        self._screen_effect(args, "flash", 0.15, WHITE)

    def handle_shake(self, args: str) -> None:
        parsed = parse_hook_args(args)
        self.compositor.shake(
            intensity=parsed.get_float("intensity", 1.0), duration=parsed.get_float("duration", 0.3)
        )

    def handle_camera(self, args: str) -> None:
        parsed = parse_hook_args(args)
        action = (parsed.positional[0].lower() if parsed.positional else "pan").strip()
        dur, easing = (
            parsed.get_float("duration", 0.5),
            parsed.get_str("easing", "ease_in_out_quad") or "ease_in_out_quad",
        )
        if action == "reset":
            self.compositor.reset_camera(duration=dur, easing=easing)
            return
        self.compositor.set_camera(
            x=parsed.get_float("x") if "x" in parsed.kwargs else None,
            y=parsed.get_float("y") if "y" in parsed.kwargs else None,
            zoom=parsed.get_float("zoom") if "zoom" in parsed.kwargs else None,
            duration=dur,
            easing=easing,
        )

    def handle_video(self, args: str) -> None:
        parsed = parse_hook_args(args)
        if parsed.positional and self.video_cb is not None:
            self.video_cb(parsed.positional[0], parsed.get_bool("skippable", True))

    def handle_unlock(self, args: str) -> None:
        if self.unlocks is None:
            return
        parsed = parse_hook_args(args)
        if len(parsed.positional) < 2:
            return
        kind, item_id = parsed.positional[0].lower(), parsed.positional[1]
        if kind == "cg":
            self.unlocks.unlock_cg(item_id)
        elif kind in ("track", "music", "bgm"):
            self.unlocks.unlock_track(item_id)
        elif kind == "scene":
            self.unlocks.unlock_scene(item_id)
        elif kind == "achievement":
            self.unlocks.unlock_achievement(item_id)

    def handle_achievement(self, args: str) -> None:
        if self.unlocks is not None and (pos := parse_hook_args(args).positional):
            self.unlocks.unlock_achievement(pos[0])

    def handle_crossfade_bgm(self, args: str) -> None:
        if self.audio is None:
            return
        parsed = parse_hook_args(args)
        if not parsed.positional:
            return
        asset_id = parsed.positional[0]
        self.audio.crossfade_bgm(
            asset_id,
            duration=parsed.get_float("duration", 1.0),
            volume=parsed.get_float("volume") if "volume" in parsed.kwargs else None,
            loop_start=parsed.get_float("loop_start") if "loop_start" in parsed.kwargs else None,
            loop_end=parsed.get_float("loop_end") if "loop_end" in parsed.kwargs else None,
        )
        if self.unlocks is not None:
            self.unlocks.unlock_track(asset_id)

    def _is_skip_active(self) -> bool:
        if self.skip_mode_cb is None:
            return False
        try:
            return bool(self.skip_mode_cb())
        except (RuntimeError, AttributeError, TypeError):
            return False

    def handle_play(self, args: str, channel: str | None = None) -> None:
        if self.audio is None:
            return
        parsed = parse_hook_args(args)
        track_arg = parsed.get_str("track")
        if channel is None:
            if parsed.positional:
                raw_ch = parsed.positional[0].strip().lower()
                track = track_arg or (
                    parsed.positional[1].strip() if len(parsed.positional) > 1 else ""
                )
            elif chan_kw := parsed.get_str("channel"):
                raw_ch, track = chan_kw.strip().lower(), track_arg or ""
            else:
                return
        else:
            raw_ch = channel.strip().lower()
            track = track_arg or (parsed.positional[0].strip() if parsed.positional else "")

        target_ch = self.audio.normalize_channel(raw_ch)
        if not track:
            return
        if self._is_skip_active() and (
            target_ch in ("sound", "voice") or target_ch.startswith(("sound_", "voice_"))
        ):
            return

        vol_raw = parsed.get_str("volume")
        try:
            volume = float(vol_raw) if vol_raw is not None else None
        except ValueError:
            volume = None

        self.audio.play(
            target_ch,
            track,
            loop=parsed.get_bool("loop") if "loop" in parsed.kwargs else None,
            fade_in=parsed.get_float("fade", 0.0) or parsed.get_float("fade_in", 0.0),
            volume=volume,
            loop_start=parsed.get_float("loop_start") if "loop_start" in parsed.kwargs else None,
            loop_end=parsed.get_float("loop_end") if "loop_end" in parsed.kwargs else None,
        )
        if target_ch == "music" and self.unlocks is not None:
            self.unlocks.unlock_track(track)

    @staticmethod
    def _resolve_audio_channel(parsed: HookArgs, channel: str | None, default: str) -> str:
        return (
            channel.strip().lower()
            if channel is not None
            else (parsed.positional[0].strip().lower() if parsed.positional else default)
        )

    def handle_stop(self, args: str, channel: str | None = None) -> None:
        if self.audio is None:
            return
        parsed = parse_hook_args(args)
        target = self._resolve_audio_channel(parsed, channel, "all")
        fade_out = parsed.get_float("fade", 0.0) or parsed.get_float("fade_out", 0.0)
        if target == "all":
            self.audio.stop_all(fade_out=fade_out)
        else:
            self.audio.stop(target, fade_out=fade_out)

    def handle_volume(self, args: str, channel: str | None = None) -> None:
        if self.audio is None:
            return
        parsed = parse_hook_args(args)
        if channel is None:
            if len(parsed.positional) < 2:
                return
            target_ch, raw_vol = parsed.positional[0].strip().lower(), parsed.positional[1].strip()
        else:
            target_ch = channel.strip().lower()
            raw_vol = parsed.get_str("volume") or (
                parsed.positional[0].strip() if parsed.positional else None
            )
        if raw_vol is None:
            return
        try:
            vol = float(raw_vol)
            if target_ch == "master":
                self.audio.set_master_volume(vol)
            else:
                self.audio.set_volume(target_ch, vol)
        except ValueError:
            pass

    def _pause_resume(self, args: str, channel: str | None, *, resume: bool) -> None:
        if self.audio is None:
            return
        target = self._resolve_audio_channel(parse_hook_args(args), channel, "all")
        all_fn, one_fn = ("resume_all", "resume") if resume else ("pause_all", "pause")
        if target == "all":
            getattr(self.audio, all_fn)()
        else:
            getattr(self.audio, one_fn)(target)

    def handle_pause(self, args: str, channel: str | None = None) -> None:
        self._pause_resume(args, channel, resume=False)

    def handle_resume(self, args: str, channel: str | None = None) -> None:
        self._pause_resume(args, channel, resume=True)

    def resolve_side_image(
        self, speaker: str | None, emotion: str | None = None, *, character_id: str | None = None
    ) -> str | None:
        cfg = self.find_character(speaker, character_id=character_id)
        if cfg and cfg.side_image:
            return cfg.side_image
        if cfg and cfg.asset_prefix:
            expr = cfg.resolve_expression(
                emotion.strip().lower() if emotion else cfg.default_expression
            )
            return f"{cfg.asset_prefix}_{expr}"
        return None

    def handle_dialogue_event(self, event: DialogueEvent) -> None:
        speaker, emotion = event.speaker, event.emotion
        voice = getattr(event, "voice", None)
        char_id = getattr(event, "character_id", None)
        cfg = self.find_character(speaker, character_id=char_id)
        self.ui_state.speaker, self.ui_state.text, self.ui_state.emotion = (
            speaker,
            event.text,
            emotion,
        )
        self.ui_state.side_image = self.resolve_side_image(speaker, emotion, character_id=char_id)
        self.ui_state.speaker_color = cfg.color if cfg else None
        self.ui_state.clear_choices()

        if speaker and emotion:
            target_id = self._resolve_speaker_element_id(speaker, character_id=char_id) or (
                cfg.character_id if cfg is not None else (char_id or speaker.strip().lower())
            )
            expr = emotion.strip().lower()
            resolved_expr = cfg.resolve_expression(expr) if cfg is not None else expr
            self.compositor.set_expression(
                target_id,
                resolved_expr,
                asset_prefix=cfg.asset_prefix if cfg and cfg.asset_prefix else None,
            )

        if self.audio is not None:
            if voice and not self._is_skip_active():
                self.audio.play("voice", str(voice), loop=False)
            else:
                self.audio.stop("voice")

        self._update_speaker_dimming(speaker, character_id=char_id)

    def _set_char_tint(self, elem: Any, target_tint: Color) -> None:
        if elem.state.tint == target_tint:
            return
        if self._is_skip_active():
            self.compositor.timeline.cancel_tweens_for(elem.state, "tint")
            elem.state.tint = target_tint
        else:
            self.compositor.timeline.add_tween(elem.state, "tint", target_tint, duration=0.15)

    def _restore_dimmed_speakers(self) -> None:
        if not self._dimmed_characters:
            return
        char_layer = self.compositor.stage.get_layer("characters")
        if char_layer is not None:
            for eid in list(self._dimmed_characters):
                if (elem := char_layer.elements.get(eid)) is not None:
                    self._set_char_tint(elem, WHITE)
        self._dimmed_characters.clear()

    def _update_speaker_dimming(
        self, speaker: str | None, *, character_id: str | None = None
    ) -> None:
        if not self.dim_inactive_speakers:
            return
        char_layer = self.compositor.stage.get_layer("characters")
        if char_layer is None or len(char_layer.elements) < 2:
            self._restore_dimmed_speakers()
            return
        active_id = self._resolve_speaker_element_id(speaker, character_id=character_id)
        if active_id is None:
            self._restore_dimmed_speakers()
            return
        for eid, elem in char_layer.elements.items():
            if eid == active_id:
                if eid in self._dimmed_characters:
                    self._dimmed_characters.discard(eid)
                    self._set_char_tint(elem, WHITE)
            elif elem.state.tint == WHITE or eid in self._dimmed_characters:
                self._dimmed_characters.add(eid)
                self._set_char_tint(elem, _SPEAKER_DIM_TINT)

    def _resolve_speaker_element_id(
        self, speaker: str | None, *, character_id: str | None = None
    ) -> str | None:
        char_layer = self.compositor.stage.get_layer("characters")
        if char_layer is None:
            return None
        if character_id:
            cid = character_id.strip().lower()
            if cid in char_layer.elements:
                return cid
            if (cfg := self.characters.get(cid)) and cfg.character_id in char_layer.elements:
                return cfg.character_id
        if not speaker:
            return None
        candidate = speaker.strip().lower()
        if candidate in char_layer.elements:
            return candidate
        if (
            cid := resolve_character_id(speaker, self.characters)
        ) is not None and cid in char_layer.elements:
            return cid
        for key in char_layer.elements:
            if key.lower() == candidate:
                return key
        return None

    def handle_append_event(self, event: AppendEvent) -> None:
        self.ui_state.text = f"{self.ui_state.text or ''} {event.text}".strip()
        self.ui_state.clear_choices()

    def handle_fresh_box_event(self, event: FreshBoxEvent) -> None:
        self.ui_state.text = event.text
        self.ui_state.clear_choices()

    def handle_narration_event(self, event: NarrationEvent) -> None:
        self.ui_state.speaker = self.ui_state.emotion = self.ui_state.side_image = None
        self.ui_state.text = event.text
        self.ui_state.clear_choices()
        self._restore_dimmed_speakers()
        if self.audio is not None:
            self.audio.stop("voice")

    def handle_scene_enter_event(self, event: SceneEnterEvent) -> None:
        scene_id = event.scene_id
        if scene_id and self.unlocks is not None and "__anon_" not in scene_id:
            self.unlocks.unlock_scene(scene_id)
        if scene_id and scene_id in self.scene_backgrounds:
            asset_id, trans, dur = self.scene_backgrounds[scene_id]
            logger.debug("Applying scene_bg %r for scene %r", asset_id, scene_id)
            self.compositor.set_background(asset_id, transition=trans, duration=dur)

    def handle_scene_exit_event(self, event: SceneExitEvent) -> None:
        self.ui_state.clear_dialogue()
        self.ui_state.clear_choices()
        if self.audio is not None:
            self.audio.stop("voice")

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

    def handle_story_end_event(self, event: StoryEndEvent) -> None:
        self.ui_state.is_finished = True
        if self.audio is not None:
            self.audio.stop("voice")
