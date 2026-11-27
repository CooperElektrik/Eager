"""Parser for Eager screenplay engine hook arguments.

This is a pure, dependency-free parser for the argument tail of a screenplay
hook line (``~ hook_name <args>``).  It understands positional tokens,
contextual keywords (``at``/``with``/``to``), ``key=value`` pairs, and quoted
strings.  Because it belongs to the parsing layer it deliberately knows nothing
about rendering types (such as ``Color``) — callers decode typed values from the
raw string getters.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field

__all__ = [
    "BUILTIN_HOOKS",
    "BUILTIN_HOOK_NAMES",
    "HookArgs",
    "parse_hook_args",
]

BUILTIN_HOOKS: tuple[tuple[str, str], ...] = (
    ("bg", "Change background image with optional transition"),
    ("bg_clear", "Clear background image"),
    ("scene", "Clear stage and display new background"),
    ("show", "Show character sprite with emotion, position, and transition"),
    ("hide", "Hide character sprite with transition"),
    ("move", "Move character sprite to new position"),
    ("expr", "Change character emotion sprite"),
    ("image", "Display overlay image"),
    ("hide_image", "Hide overlay image"),
    ("hide_element", "Hide element on layer"),
    ("scene_bg", "Map scene ID to automatic background change"),
    ("fade_in", "Fade in stage from color"),
    ("fade_out", "Fade out stage to color"),
    ("flash", "Screen flash effect"),
    ("shake", "Screen shake effect"),
    ("camera", "Pan or zoom 2D stage camera"),
    ("video", "Play cutscene video"),
    ("unlock", "Unlock CG, track, scene, or achievement"),
    ("achievement", "Unlock an achievement by ID"),
    ("crossfade_bgm", "Crossfade background music to a new track"),
    ("play", "Play audio track on specified channel"),
    ("play_bgm", "Play background music track on music channel"),
    ("play_music", "Play music track on music channel"),
    ("play_sound", "Play sound effect track on sound channel"),
    ("play_sfx", "Play sound effect track on sound channel"),
    ("play_voice", "Play voice clip on voice channel"),
    ("play_ambient", "Play ambient audio loop on ambient channel"),
    ("pause", "Pause audio playback on specified channel or all channels"),
    ("pause_bgm", "Pause background music"),
    ("pause_music", "Pause music playback"),
    ("pause_sound", "Pause sound effects"),
    ("pause_sfx", "Pause sound effects"),
    ("pause_voice", "Pause voice playback"),
    ("pause_ambient", "Pause ambient audio playback"),
    ("resume", "Resume audio playback on specified channel or all channels"),
    ("resume_bgm", "Resume background music"),
    ("resume_music", "Resume music playback"),
    ("resume_sound", "Resume sound effects"),
    ("resume_sfx", "Resume sound effects"),
    ("resume_voice", "Resume voice playback"),
    ("resume_ambient", "Resume ambient audio playback"),
    ("stop", "Stop audio playback on channel"),
    ("stop_bgm", "Stop music playback"),
    ("stop_music", "Stop music playback"),
    ("stop_sound", "Stop sound effects"),
    ("stop_sfx", "Stop sound effects"),
    ("stop_voice", "Stop voice playback"),
    ("stop_ambient", "Stop ambient audio playback"),
    ("volume", "Adjust channel volume"),
    ("volume_master", "Set master audio volume"),
    ("volume_bgm", "Set music channel volume"),
    ("volume_music", "Set music channel volume"),
    ("volume_sound", "Set sound channel volume"),
    ("volume_sfx", "Set sound channel volume"),
    ("volume_voice", "Set voice channel volume"),
    ("volume_ambient", "Set ambient channel volume"),
    ("nvl", "Switch to NVL full-screen text mode"),
    ("nvl_clear", "Clear NVL text overlay"),
    ("input", "Prompt user for text input into variable"),
)

BUILTIN_HOOK_NAMES: frozenset[str] = frozenset(name for name, _ in BUILTIN_HOOKS)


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
        """Retrieve a string argument by keyword name."""
        return self.kwargs.get(key, default)

    def get_float(self, key: str, default: float = 0.0) -> float:
        """Retrieve a floating-point argument by keyword name."""
        val = self.kwargs.get(key)
        if val is None:
            return default
        try:
            return float(val)
        except ValueError:
            return default

    def get_int(self, key: str, default: int = 0) -> int:
        """Retrieve an integer argument by keyword name."""
        val = self.kwargs.get(key)
        if val is None:
            return default
        try:
            return int(val)
        except ValueError:
            return default

    def get_bool(self, key: str, default: bool = False) -> bool:
        """Retrieve a boolean argument (e.g. true/false/yes/no/1/0)."""
        val = self.kwargs.get(key)
        if val is None:
            return default
        lower = val.strip().lower()
        if lower in ("true", "1", "yes", "on"):
            return True
        if lower in ("false", "0", "no", "off"):
            return False
        return default

    def get_pos_str(self, index: int, default: str | None = None) -> str | None:
        """Retrieve a positional string argument by zero-based index."""
        if 0 <= index < len(self.positional):
            return self.positional[index]
        return default

    def get_pos_int(self, index: int, default: int = 0) -> int:
        """Retrieve a positional integer argument by zero-based index."""
        if 0 <= index < len(self.positional):
            try:
                return int(self.positional[index])
            except ValueError:
                return default
        return default

    def get_pos_float(self, index: int, default: float = 0.0) -> float:
        """Retrieve a positional floating-point argument by zero-based index."""
        if 0 <= index < len(self.positional):
            try:
                return float(self.positional[index])
            except ValueError:
                return default
        return default

    def get_pos_bool(self, index: int, default: bool = False) -> bool:
        """Retrieve a positional boolean argument by zero-based index."""
        if 0 <= index < len(self.positional):
            lower = self.positional[index].strip().lower()
            if lower in ("true", "1", "yes", "on"):
                return True
            if lower in ("false", "0", "no", "off"):
                return False
        return default

    def get_list(self, key: str, sep: str = ",") -> list[str]:
        """Retrieve a delimited list from a keyword argument."""
        val = self.kwargs.get(key)
        if not val:
            return []
        return [item.strip() for item in val.split(sep) if item.strip()]


def parse_hook_args(raw_args: str, *, parse_contextual: bool = True) -> HookArgs:
    """Parse a raw screenplay hook argument string into a structured HookArgs object.

    Handles positional tokens, contextual keywords ('at', 'with', 'to' when
    *parse_contextual* is True), key=value pairs, and quoted strings.
    """
    if not raw_args or not raw_args.strip():
        return HookArgs(raw=raw_args)

    try:
        tokens = shlex.split(raw_args)
    except ValueError:
        # Fallback to simple split if shlex fails on unmatched quotes
        tokens = raw_args.strip().split()

    positional: list[str] = []
    at_val: str | None = None
    with_val: str | None = None
    to_val: str | None = None
    kwargs: dict[str, str] = {}

    idx = 0
    num_tokens = len(tokens)

    while idx < num_tokens:
        tok = tokens[idx]

        # Key-value pair (e.g. duration=1.5 or color=#fff)
        if "=" in tok:
            k, v = tok.split("=", 1)
            k = k.strip()
            if k.isidentifier():
                kwargs[k] = v.strip()
                idx += 1
                continue

        # Contextual keywords: 'at', 'with', 'to'
        if parse_contextual:
            tok_lower = tok.lower()
            if tok_lower == "at" and idx + 1 < num_tokens and "=" not in tokens[idx + 1]:
                at_val = tokens[idx + 1]
                idx += 2
                continue

            if tok_lower == "with" and idx + 1 < num_tokens and "=" not in tokens[idx + 1]:
                with_val = tokens[idx + 1]
                idx += 2
                continue

            if tok_lower == "to" and idx + 1 < num_tokens and "=" not in tokens[idx + 1]:
                to_val = tokens[idx + 1]
                idx += 2
                continue

        # Positional token
        positional.append(tok)
        idx += 1

    return HookArgs(
        positional=tuple(positional),
        at=at_val,
        with_=with_val,
        to=to_val,
        kwargs=kwargs,
        raw=raw_args,
    )

