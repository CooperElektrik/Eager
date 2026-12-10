"""Pure, dependency-free parser for Eager screenplay engine hook arguments."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TypeVar

__all__ = [
    "BUILTIN_HOOKS",
    "BUILTIN_HOOK_NAMES",
    "BUILTIN_HOOK_USAGE",
    "HOOK_SCHEMA",
    "VALID_TRANSITIONS",
    "HookArgs",
    "HookKwargSpec",
    "HookParamSpec",
    "HookSpec",
    "extract_hook_interpolations",
    "has_interpolation",
    "parse_hook_args",
    "parse_hook_invocation",
    "validate_hook_args",
]
_VAR_INTERP_RE = re.compile(r"\[[A-Za-z_][A-Za-z0-9_.]*\]")
# Combined scan mirroring runtime interpolation: [[ and ]] are escaped
# literals, only a bare [name] is a variable read (group 1).
_VAR_INTERP_SCAN_RE = re.compile(r"\[\[|\]\]|\[([A-Za-z_][A-Za-z0-9_.]*)\]")


def extract_hook_interpolations(raw: str) -> list[str]:
    """Extract balanced ``{expr}`` interpolation substrings from a hook string."""
    exprs: list[str] = []
    i = 0
    n = len(raw)
    while i < n:
        if raw[i] == "{" and (i == 0 or raw[i - 1] != "\\"):
            depth = 1
            j = i + 1
            quote: str | None = None
            while j < n and depth > 0:
                ch = raw[j]
                if quote is not None:
                    if ch == "\\" and j + 1 < n:
                        j += 2
                        continue
                    if ch == quote:
                        quote = None
                elif ch in ('"', "'"):
                    quote = ch
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        inner = raw[i + 1 : j].strip()
                        if inner:
                            exprs.append(inner)
                        break
                j += 1
            i = j + 1
            continue
        i += 1
    return exprs


def has_interpolation(value: str) -> bool:
    """Return True if *value* contains ``{expr}`` or ``[var]`` dynamic interpolation."""
    if extract_hook_interpolations(value):
        return True
    # [[ / ]] are escaped literals (mirrors runtime _interpolate), so
    # [[gold]] is not a variable read.
    return any(m.group(1) is not None for m in _VAR_INTERP_SCAN_RE.finditer(value))


def _split_hook_tokens(raw_args: str) -> list[str]:
    """Split hook arguments preserving quoted substrings and balanced ``{expr}`` blocks."""
    tokens: list[str] = []
    buf: list[str] = []
    in_token = False
    quote: str | None = None
    brace_depth = 0
    brace_quote: str | None = None
    i = 0
    n = len(raw_args)
    while i < n:
        ch = raw_args[i]
        if quote is not None:
            if ch == "\\" and i + 1 < n and raw_args[i + 1] in (quote, "\\"):
                buf.append(raw_args[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            else:
                buf.append(ch)
            i += 1
            continue
        if brace_depth > 0:
            buf.append(ch)
            if brace_quote is not None:
                if ch == "\\" and i + 1 < n:
                    buf.append(raw_args[i + 1])
                    i += 2
                    continue
                if ch == brace_quote:
                    brace_quote = None
            elif ch in ('"', "'"):
                brace_quote = ch
            elif ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            in_token = True
            i += 1
            continue
        if ch == "{":
            brace_depth = 1
            brace_quote = None
            in_token = True
            buf.append(ch)
            i += 1
            continue
        if ch.isspace():
            if in_token:
                tokens.append("".join(buf))
                buf.clear()
                in_token = False
            i += 1
            continue
        in_token = True
        buf.append(ch)
        i += 1
    if in_token:
        tokens.append("".join(buf))
    return tokens
_T = TypeVar("_T", int, float)
VALID_TRANSITIONS: frozenset[str] = frozenset(
    {
        "cut",
        "fade",
        "crossfade",
        "dissolve",
        "slide_left",
        "slide_right",
        "slide_up",
        "slide_down",
        "wipe_left",
        "wipe_right",
        "iris",
    }
)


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
    tokens = _split_hook_tokens(raw_args)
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


def parse_hook_invocation(raw_hook: str) -> tuple[str, HookArgs]:
    """Split a raw hook invocation string into ``(command, parsed_args)``."""
    raw = raw_hook.strip()
    if not raw:
        return ("", HookArgs())
    parts = raw.split(None, 1)
    cmd = parts[0].lower()
    arg_str = parts[1] if len(parts) > 1 else ""
    return (cmd, parse_hook_args(arg_str))


@dataclass(frozen=True, slots=True)
class HookParamSpec:
    """Declarative specification for a positional hook parameter."""

    name: str
    kind: str = "str"
    optional: bool = False


@dataclass(frozen=True, slots=True)
class HookKwargSpec:
    """Declarative specification for a keyword hook parameter."""

    name: str
    kind: str = "str"
    default: str | None = None


@dataclass(frozen=True, slots=True)
class HookSpec:
    """Declarative specification for a built-in engine hook."""

    name: str
    summary: str
    usage: str
    asset_kind: str | None = None
    asset_arg_index: int = 0
    channel: str | None = None
    positional_params: tuple[HookParamSpec, ...] = ()
    contextual: frozenset[str] = frozenset()
    kwargs_spec: dict[str, HookKwargSpec] = field(default_factory=dict)


def _kw(**specs: str) -> dict[str, HookKwargSpec]:
    return {k: HookKwargSpec(k, v) for k, v in specs.items()}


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
        positional_params=(HookParamSpec("image_id", "asset:background"),),
        contextual=frozenset({"with"}),
        kwargs_spec=_kw(duration="float", transition="transition"),
    ),
    HookSpec(
        "bg_clear",
        "Clear background image",
        "`~ bg_clear [with <transition>] [duration=<seconds>]`",
        contextual=frozenset({"with"}),
        kwargs_spec=_kw(duration="float", transition="transition"),
    ),
    HookSpec(
        "scene",
        "Clear stage and display new background",
        "`~ scene <image_id>`",
        "background",
        0,
        positional_params=(HookParamSpec("image_id", "asset:background"),),
        contextual=frozenset({"with"}),
        kwargs_spec=_kw(duration="float", transition="transition"),
    ),
    HookSpec(
        "show",
        "Show character sprite with emotion, position, and transition",
        "`~ show <char_id> [<emotion>] [at <position>] [with <transition>] [duration=<seconds>] [expression=<emotion>] [pos=<position>]`",
        "character",
        0,
        positional_params=(
            HookParamSpec("char_id", "character"),
            HookParamSpec("emotion", "emotion", optional=True),
        ),
        contextual=frozenset({"at", "with"}),
        kwargs_spec=_kw(
            duration="float",
            expression="emotion",
            emotion="emotion",
            pos="str",
            position="str",
            z="int",
            flip_h="bool",
            flip_v="bool",
            scale="float",
            scale_x="float",
            scale_y="float",
            rotation="float",
            tint="color",
            transition="transition",
        ),
    ),
    HookSpec(
        "hide",
        "Hide character sprite with transition",
        "`~ hide <char_id> [with <transition>] [duration=<seconds>]`",
        positional_params=(HookParamSpec("char_id", "character"),),
        contextual=frozenset({"with"}),
        kwargs_spec=_kw(duration="float", transition="transition"),
    ),
    HookSpec(
        "move",
        "Move character sprite to new position",
        "`~ move <char_id> to <position> [duration=<seconds>] [easing=<func>]`",
        positional_params=(
            HookParamSpec("char_id", "character"),
            HookParamSpec("position", "position", optional=True),
        ),
        contextual=frozenset({"to", "at"}),
        kwargs_spec=_kw(duration="float", easing="easing", pos="str", position="str"),
    ),
    HookSpec(
        "expr",
        "Change character emotion sprite",
        "`~ expr <char_id> <emotion>`",
        "character",
        0,
        positional_params=(
            HookParamSpec("char_id", "character"),
            HookParamSpec("emotion", "emotion"),
        ),
    ),
    HookSpec(
        "image",
        "Display overlay image",
        "`~ image <elem_id> <asset_id> [at <pos>] [layer=<layer>] [anchor=<anchor>] [z=<z>] [opacity=<float>] [duration=<seconds>] [tint=#hex]`",
        "image",
        1,
        positional_params=(HookParamSpec("name", "str"), HookParamSpec("asset", "asset:image")),
        contextual=frozenset({"at"}),
        kwargs_spec=_kw(
            layer="str",
            pos="str",
            anchor="str",
            z="int",
            opacity="float",
            duration="float",
            tint="color",
        ),
    ),
    HookSpec(
        "hide_image",
        "Hide overlay image",
        "`~ hide_image <name> [duration=<seconds>] [layer=<layer>]`",
        kwargs_spec=_kw(duration="float", layer="str"),
    ),
    HookSpec(
        "hide_element",
        "Hide element on layer",
        "`~ hide_element [layer] <name> [duration=<seconds>] [layer=<layer>]`",
        kwargs_spec=_kw(duration="float", layer="str"),
    ),
    HookSpec(
        "scene_bg",
        "Map scene ID to automatic background change",
        "`~ scene_bg <scene_id> <asset> [with <transition>] [duration=<seconds>]`",
        "background",
        1,
        positional_params=(
            HookParamSpec("scene_id", "scene_id"),
            HookParamSpec("asset", "asset:background"),
        ),
        contextual=frozenset({"with"}),
        kwargs_spec=_kw(duration="float", transition="transition"),
    ),
    HookSpec(
        "fade_in",
        "Fade in stage from color",
        "`~ fade_in [duration=<seconds>] [color=#hex]`",
        kwargs_spec=_kw(duration="float", color="color"),
    ),
    HookSpec(
        "fade_out",
        "Fade out stage to color",
        "`~ fade_out [duration=<seconds>] [color=#hex]`",
        kwargs_spec=_kw(duration="float", color="color"),
    ),
    HookSpec(
        "flash",
        "Screen flash effect",
        "`~ flash [duration=<seconds>] [color=#hex]`",
        kwargs_spec=_kw(duration="float", color="color"),
    ),
    HookSpec(
        "shake",
        "Camera shake effect",
        "`~ shake [duration=<seconds>] [intensity=<float>]`",
        kwargs_spec=_kw(duration="float", intensity="float"),
    ),
    HookSpec(
        "camera",
        "Pan or zoom 2D stage camera",
        "`~ camera [x=<px>] [y=<px>] [zoom=<float>] [duration=<sec>] [easing=<func>]` or `~ camera reset [duration=<sec>] [easing=<func>]`",
        kwargs_spec=_kw(x="float", y="float", zoom="float", duration="float", easing="easing"),
    ),
    HookSpec(
        "video",
        "Play cutscene video",
        "`~ video <asset_id> [skippable=true/false]`",
        "video",
        0,
        positional_params=(HookParamSpec("asset_id", "asset:video"),),
        kwargs_spec=_kw(skippable="bool"),
    ),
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
        "audio",
        0,
        "music",
        positional_params=(HookParamSpec("track", "asset:audio"),),
        kwargs_spec=_kw(
            duration="float", volume="float", loop="bool", loop_start="float", loop_end="float"
        ),
    ),
    HookSpec(
        "play",
        "Play audio track on specified channel",
        "`~ play [channel] <track> | [channel=<channel>] track=<track> [fade=<seconds>] [volume=<float>] [loop=true/false]`",
        "audio",
        1,
        kwargs_spec=_kw(
            channel="str",
            track="str",
            fade="float",
            fade_in="float",
            volume="float",
            loop="bool",
            loop_start="float",
            loop_end="float",
        ),
    ),
    HookSpec(
        "pause",
        "Pause audio playback on specified channel or all channels",
        "`~ pause [channel] [channel=<channel>]`",
        kwargs_spec=_kw(channel="str"),
    ),
    HookSpec(
        "resume",
        "Resume audio playback on specified channel or all channels",
        "`~ resume [channel] [channel=<channel>]`",
        kwargs_spec=_kw(channel="str"),
    ),
    HookSpec(
        "stop",
        "Stop audio playback on channel",
        "`~ stop [channel] [fade=<seconds>] [channel=<channel>]`",
        kwargs_spec=_kw(fade="float", fade_out="float", channel="str"),
    ),
    HookSpec(
        "volume",
        "Adjust channel volume",
        "`~ volume <channel|master> <level> | [channel=<channel>] volume=<level>`",
        kwargs_spec=_kw(channel="str", volume="float"),
    ),
    HookSpec(
        "volume_master",
        "Set master audio volume",
        "`~ volume_master <level> | volume=<level>`",
        kwargs_spec=_kw(volume="float"),
    ),
    HookSpec(
        "input",
        "Prompt user for text input into variable",
        "`~ input <var_name> [<prompt>] [default=<value>] [max_length=<int>]`",
        positional_params=(
            HookParamSpec("var_name", "variable"),
            HookParamSpec("prompt", "str", optional=True),
        ),
        kwargs_spec=_kw(default="str", max_length="int"),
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
                kwargs_spec=_kw(
                    track="str",
                    fade="float",
                    fade_in="float",
                    volume="float",
                    loop="bool",
                    loop_start="float",
                    loop_end="float",
                ),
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
                kwargs_spec=_kw(fade="float", fade_out="float"),
            ),
            HookSpec(
                f"volume_{_ch}",
                f"Set {_chan} channel volume",
                f"`~ volume_{_ch} <level> | volume=<level>`",
                channel=_chan,
                kwargs_spec=_kw(volume="float"),
            ),
        )
    )

HOOK_SCHEMA: dict[str, HookSpec] = {s.name: s for s in (*_BASE_HOOKS, *_AUDIO_HOOKS)}
BUILTIN_HOOKS: tuple[tuple[str, str], ...] = tuple(
    (s.name, s.summary) for s in HOOK_SCHEMA.values()
)
BUILTIN_HOOK_USAGE: dict[str, str] = {s.name: s.usage for s in HOOK_SCHEMA.values()}
BUILTIN_HOOK_NAMES: frozenset[str] = frozenset(HOOK_SCHEMA)


def validate_hook_args(hook_name: str, args: HookArgs) -> list[str]:
    """Validate parsed hook arguments against :data:`HOOK_SCHEMA`."""
    spec = HOOK_SCHEMA.get(hook_name.lower())
    if spec is None:
        return []
    errors: list[str] = []
    for k, v in args.kwargs.items():
        if (kspec := spec.kwargs_spec.get(k)) is None:
            continue
        if has_interpolation(v):
            continue
        kind = kspec.kind
        if kind == "float":
            try:
                float(v)
            except ValueError:
                errors.append(f"Hook '{hook_name}': '{k}={v}' must be a number")
        elif kind == "int":
            try:
                int(v)
            except ValueError:
                errors.append(f"Hook '{hook_name}': '{k}={v}' must be an integer")
        elif kind == "bool":
            if v.strip().lower() not in ("true", "1", "yes", "on", "false", "0", "no", "off"):
                errors.append(f"Hook '{hook_name}': '{k}={v}' must be a boolean")
        elif kind == "color":
            from eager.core.types import Color, ColorParseError

            try:
                Color.from_hex(v)
            except (ColorParseError, ValueError, TypeError):
                errors.append(f"Hook '{hook_name}': '{k}={v}' is not a valid hex color")
        elif kind == "easing":
            from eager.core.layout import EASING_MAP

            if v.strip().lower().replace("-", "_") not in EASING_MAP:
                errors.append(f"Hook '{hook_name}': unknown easing '{v}'")
        elif kind == "transition" and v.strip().lower() not in VALID_TRANSITIONS:
            errors.append(f"Hook '{hook_name}': unknown transition '{v}'")
    if (
        args.with_ is not None
        and "with" in spec.contextual
        and not has_interpolation(args.with_)
        and args.with_.strip().lower() not in VALID_TRANSITIONS
    ):
        errors.append(f"Hook '{hook_name}': unknown transition '{args.with_}'")
    return errors
