"""Pure, dependency-free parser for Eager screenplay engine hook arguments."""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field
from typing import TypeVar

__all__ = [
    "BUILTIN_HOOKS",
    "BUILTIN_HOOK_NAMES",
    "BUILTIN_HOOK_USAGE",
    "HOOK_SCHEMA",
    "HookArgs",
    "HookSpec",
    "parse_hook_args",
]
_T = TypeVar("_T", int, float)


def _parse_bool(val: str | None, default: bool) -> bool:
    if val is None:
        return default
    if (lower := val.strip().lower()) in ("true", "1", "yes", "on"):
        return True
    return False if lower in ("false", "0", "no", "off") else default


def _parse_typed(raw: str | None, conv: type[_T], default: _T) -> _T:
    if raw is None:
        return default
    try:
        return conv(raw)
    except ValueError:
        return default


@dataclass(frozen=True, slots=True)
class HookArgs:
    """Structured representation of parsed engine hook arguments."""

    positional: tuple[str, ...] = ()
    at: str | None = None
    with_: str | None = None
    to: str | None = None
    kwargs: dict[str, str] = field(default_factory=dict)
    raw: str = field(default="", compare=False, repr=False)

    def get_str(self, key: str, default: str | None = None) -> str | None:
        return self.kwargs.get(key, default)

    def get_float(self, key: str, default: float = 0.0) -> float:
        return _parse_typed(self.kwargs.get(key), float, default)

    def get_int(self, key: str, default: int = 0) -> int:
        return _parse_typed(self.kwargs.get(key), int, default)

    def get_bool(self, key: str, default: bool = False) -> bool:
        return _parse_bool(self.kwargs.get(key), default)

    def get_pos_str(self, index: int, default: str | None = None) -> str | None:
        return self.positional[index] if 0 <= index < len(self.positional) else default

    def get_pos_int(self, index: int, default: int = 0) -> int:
        return _parse_typed(self.get_pos_str(index), int, default)

    def get_pos_float(self, index: int, default: float = 0.0) -> float:
        return _parse_typed(self.get_pos_str(index), float, default)

    def get_pos_bool(self, index: int, default: bool = False) -> bool:
        return _parse_bool(self.get_pos_str(index), default)

    def get_list(self, key: str, sep: str = ",") -> list[str]:
        return (
            [item.strip() for item in val.split(sep) if item.strip()]
            if (val := self.kwargs.get(key))
            else []
        )


def parse_hook_args(raw_args: str, *, parse_contextual: bool = True) -> HookArgs:
    """Parse a raw screenplay hook argument string into a structured HookArgs object."""
    if not raw_args or not raw_args.strip():
        return HookArgs(raw=raw_args)
    try:
        tokens = shlex.split(raw_args)
    except ValueError:
        tokens = raw_args.strip().split()
    positional: list[str] = []
    ctx: dict[str, str | None] = {"at": None, "with": None, "to": None}
    kwargs: dict[str, str] = {}
    idx, num_tokens = 0, len(tokens)
    while idx < num_tokens:
        tok = tokens[idx]
        if "=" in tok and (k := tok.split("=", 1)[0].strip()).isidentifier():
            kwargs[k] = tok.split("=", 1)[1].strip()
            idx += 1
        elif (
            parse_contextual
            and (tl := tok.lower()) in ctx
            and idx + 1 < num_tokens
            and "=" not in tokens[idx + 1]
        ):
            ctx[tl] = tokens[idx + 1]
            idx += 2
        else:
            positional.append(tok)
            idx += 1
    return HookArgs(tuple(positional), ctx["at"], ctx["with"], ctx["to"], kwargs, raw_args)


@dataclass(frozen=True, slots=True)
class HookSpec:
    """Declarative specification for a built-in engine hook."""

    name: str
    summary: str
    usage: str
    asset_kind: str | None = None
    asset_arg_index: int = 0
    channel: str | None = None


_AUDIO_CHANNELS = (
    ("bgm", "background music", "music"),
    ("music", "music", "music"),
    ("sound", "sound effects", "sound"),
    ("sfx", "sound effects", "sound"),
    ("voice", "voice", "voice"),
    ("ambient", "ambient audio", "ambient"),
)

_BASE_HOOKS: tuple[HookSpec, ...] = (
    HookSpec(
        "bg",
        "Change background image with optional transition",
        "`~ bg <image_id> [with <transition>] [duration=<seconds>]`",
        "background",
        0,
    ),
    HookSpec(
        "bg_clear",
        "Clear background image",
        "`~ bg_clear [with <transition>] [duration=<seconds>]`",
    ),
    HookSpec(
        "scene", "Clear stage and display new background", "`~ scene <image_id>`", "background", 0
    ),
    HookSpec(
        "show",
        "Show character sprite with emotion, position, and transition",
        "`~ show <char_id> [<emotion>] [at <position>] [with <transition>] [duration=<seconds>]`",
        "character",
        0,
    ),
    HookSpec(
        "hide",
        "Hide character sprite with transition",
        "`~ hide <char_id> [with <transition>] [duration=<seconds>]`",
    ),
    HookSpec(
        "move",
        "Move character sprite to new position",
        "`~ move <char_id> to <position> [duration=<seconds>] [easing=<func>]`",
    ),
    HookSpec(
        "expr", "Change character emotion sprite", "`~ expr <char_id> <emotion>`", "character", 0
    ),
    HookSpec(
        "image",
        "Display overlay image",
        "`~ image <name> <asset> [at <pos>] [z=<z>] [opacity=<float>] [duration=<seconds>] [tint=#hex]`",
        "image",
        1,
    ),
    HookSpec(
        "hide_image",
        "Hide overlay image",
        "`~ hide_image <name> [duration=<seconds>] [layer=<layer>]`",
    ),
    HookSpec(
        "hide_element",
        "Hide element on layer",
        "`~ hide_element [layer] <name> [duration=<seconds>]`",
    ),
    HookSpec(
        "scene_bg",
        "Map scene ID to automatic background change",
        "`~ scene_bg <scene_id> <asset> [with <transition>] [duration=<seconds>]`",
        "background",
        1,
    ),
    HookSpec(
        "fade_in", "Fade in stage from color", "`~ fade_in [duration=<seconds>] [color=#hex]`"
    ),
    HookSpec(
        "fade_out", "Fade out stage to color", "`~ fade_out [duration=<seconds>] [color=#hex]`"
    ),
    HookSpec("flash", "Screen flash effect", "`~ flash [duration=<seconds>] [color=#hex]`"),
    HookSpec("shake", "Camera shake effect", "`~ shake [duration=<seconds>] [intensity=<float>]`"),
    HookSpec(
        "camera",
        "Pan or zoom 2D stage camera",
        "`~ camera pan [x=<px>] [y=<px>] [zoom=<float>] [duration=<sec>]` or `~ camera reset [duration=<sec>]`",
    ),
    HookSpec("video", "Play cutscene video", "`~ video <asset_id> [skippable=true/false]`"),
    HookSpec(
        "unlock",
        "Unlock CG, track, scene, or achievement",
        "`~ unlock <cg|track|scene|achievement> <id>`",
    ),
    HookSpec("achievement", "Unlock an achievement by ID", "`~ achievement <id>`"),
    HookSpec(
        "crossfade_bgm",
        "Crossfade background music to a new track",
        "`~ crossfade_bgm <track> [duration=<seconds>] [volume=<float>]`",
    ),
    HookSpec(
        "play",
        "Play audio track on specified channel",
        "`~ play [channel] <track> [fade=<seconds>] [volume=<float>] [loop=true/false]`",
        "audio",
        1,
    ),
    HookSpec(
        "pause", "Pause audio playback on specified channel or all channels", "`~ pause [channel]`"
    ),
    HookSpec(
        "resume",
        "Resume audio playback on specified channel or all channels",
        "`~ resume [channel]`",
    ),
    HookSpec("stop", "Stop audio playback on channel", "`~ stop [channel] [fade=<seconds>]`"),
    HookSpec("volume", "Adjust channel volume", "`~ volume <channel|master> <level>`"),
    HookSpec("volume_master", "Set master audio volume", "`~ volume_master <level>`"),
    HookSpec("nvl", "Switch to NVL full-screen text mode", "`~ nvl`"),
    HookSpec("nvl_clear", "Clear NVL text overlay", "`~ nvl_clear`"),
    HookSpec(
        "input", "Prompt user for text input into variable", "`~ input <var_name> [<prompt>]`"
    ),
)

_AUDIO_HOOKS: list[HookSpec] = []
for _ch, _desc, _chan in _AUDIO_CHANNELS:
    _play_usage = (
        f"`~ play_{_ch} <track> [volume=<float>]`"
        if _ch == "voice"
        else f"`~ play_{_ch} <track> [fade=<seconds>] [volume=<float>] [loop=true/false]`"
    )
    _AUDIO_HOOKS.extend(
        (
            HookSpec(
                f"play_{_ch}",
                f"Play {_desc} track on {_chan} channel",
                _play_usage,
                "voice" if _chan == "voice" else "audio",
                0,
                _chan,
            ),
            HookSpec(f"pause_{_ch}", f"Pause {_desc} playback", f"`~ pause_{_ch}`", channel=_chan),
            HookSpec(
                f"resume_{_ch}", f"Resume {_desc} playback", f"`~ resume_{_ch}`", channel=_chan
            ),
            HookSpec(
                f"stop_{_ch}",
                f"Stop {_desc} playback",
                f"`~ stop_{_ch} [fade=<seconds>]`",
                channel=_chan,
            ),
            HookSpec(
                f"volume_{_ch}",
                f"Set {_chan} channel volume",
                f"`~ volume_{_ch} <level>`",
                channel=_chan,
            ),
        )
    )

HOOK_SCHEMA: dict[str, HookSpec] = {s.name: s for s in (*_BASE_HOOKS, *_AUDIO_HOOKS)}
BUILTIN_HOOKS: tuple[tuple[str, str], ...] = tuple(
    (s.name, s.summary) for s in HOOK_SCHEMA.values()
)
BUILTIN_HOOK_USAGE: dict[str, str] = {s.name: s.usage for s in HOOK_SCHEMA.values()}
BUILTIN_HOOK_NAMES: frozenset[str] = frozenset(HOOK_SCHEMA)
