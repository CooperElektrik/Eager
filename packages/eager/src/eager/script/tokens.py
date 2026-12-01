"""Lexical token spans and shared comment/tokenization helpers for Eager-Script."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from eager.script.ast import ParsedItem
from eager.script.expr import BUILTIN_EXPR_FUNCTION_NAMES

_CALL_FUNC_PATTERN = re.compile(r"\b(visited|seen)\s*\(\s*['\"]([^'\"]+)['\"]\s*\)")
_VAR_INTERPOLATION_PATTERN = re.compile(r"\[([A-Za-z_][A-Za-z0-9_\.]*)\]")
_TAG_PATTERN = re.compile(r"\{([^\}]+)\}")
_VOICE_TAG_PATTERN = re.compile(r"\{voice:([^}]+)\}")
_COLOR_TAG_PATTERN = re.compile(r"\{color=(#[0-9a-fA-F]{3,8})\}")
_BEAT_ID_TAG_PATTERN = re.compile(r"\{id=([a-zA-Z0-9_-]+)\}")
_TOKEN_PATTERN = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')
_STRING_LITERAL_PATTERN = re.compile(r"(\"[^\"]*\"|'[^']*')")
_IDENT_PATTERN = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)\b")

_BUILTIN_FUNCS = BUILTIN_EXPR_FUNCTION_NAMES
_EXPR_KEYWORDS = frozenset({"True", "False", "None", "and", "or", "not", "is", "in", "persistent"})
_AUDIO_CHANNELS = frozenset({"bgm", "music", "sound", "sfx", "voice", "ambient"})


@dataclass(frozen=True, slots=True)
class TokenSpan:
    """A range within a screenplay document associated with a semantic token or syntax element."""

    kind: str
    start_line: int
    start_col: int
    end_line: int
    end_col: int
    value: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def contains_position(self, line: int, col: int) -> bool:
        if line < self.start_line or line > self.end_line:
            return False
        if line == self.start_line and col < self.start_col:
            return False
        return not (line == self.end_line and col > self.end_col)


@dataclass(frozen=True, slots=True)
class ParseResult:
    """Combined AST items and token spans produced by parsing a screenplay."""

    items: list[ParsedItem]
    spans: list[TokenSpan]


def _add(
    spans: list[TokenSpan],
    kind: str,
    line: int,
    s: int,
    e: int,
    val: str,
    meta: dict[str, Any] | None = None,
) -> None:
    spans.append(TokenSpan(kind, line, s, line, e, val, meta if meta is not None else {}))


def _has_closing_quote(text: str, start_idx: int, quote_char: str) -> bool:
    idx = start_idx + 1
    while idx < len(text):
        if text[idx] == quote_char and text[idx - 1] != "\\":
            return True
        idx += 1
    return False


def strip_inline_comment(raw_line: str) -> tuple[str, int | None]:
    """Split a raw source line into ``(content_line, comment_start_col)``."""
    if "#" not in raw_line:
        return raw_line, None
    stripped = raw_line.lstrip(" \t")
    if stripped.startswith("#") and not stripped.startswith("##"):
        return "", len(raw_line) - len(stripped)

    in_quote: str | None = None
    line_len = len(raw_line)
    for idx, ch in enumerate(raw_line):
        if ch in ('"', "'") and (idx == 0 or raw_line[idx - 1] != "\\"):
            if in_quote == ch:
                in_quote = None
            elif in_quote is None:
                if (
                    ch == "'"
                    and 0 < idx < line_len - 1
                    and raw_line[idx - 1].isalnum()
                    and raw_line[idx + 1].isalnum()
                ):
                    continue
                if _has_closing_quote(raw_line, idx, ch):
                    in_quote = ch
        elif (
            ch == "#"
            and in_quote is None
            and idx > 0
            and raw_line[idx - 1] in (" ", "\t")
            and (idx < 2 or raw_line[idx - 2] != "\\")
            and (idx + 1 == line_len or raw_line[idx + 1] in (" ", "\t"))
        ):
            return raw_line[:idx].rstrip(), idx
    return raw_line, None


def emit_inline_text_spans(spans: list[TokenSpan], line_idx: int, text: str, col0: int) -> None:
    """Emit TokenSpans for inline voice tags, beat IDs, colors, text tags, and interpolations."""
    for m in _VOICE_TAG_PATTERN.finditer(text):
        path = m.group(1).strip()
        p_start = col0 + m.start(1)
        _add(spans, "voice_tag", line_idx, col0 + m.start(), col0 + m.end(), m.group(0))
        _add(
            spans,
            "voice_path",
            line_idx,
            p_start,
            p_start + len(path),
            path,
            {"asset_kind": "voice"},
        )
    for m in _BEAT_ID_TAG_PATTERN.finditer(text):
        _add(spans, "beat_id_tag", line_idx, col0 + m.start(), col0 + m.end(), m.group(1))
    for m in _COLOR_TAG_PATTERN.finditer(text):
        c_start = col0 + m.start(1)
        _add(spans, "color_literal", line_idx, c_start, c_start + len(m.group(1)), m.group(1))
    for m in _TAG_PATTERN.finditer(text):
        if not m.group(0).startswith(("{voice:", "{id=", "{color=")):
            _add(spans, "text_tag", line_idx, col0 + m.start(), col0 + m.end(), m.group(0))
    for m in _VAR_INTERPOLATION_PATTERN.finditer(text):
        _add(
            spans,
            "variable",
            line_idx,
            col0 + m.start(1),
            col0 + m.end(1),
            m.group(1),
            {"role": "read"},
        )


def emit_expression_spans(spans: list[TokenSpan], line_idx: int, expr_str: str, col0: int) -> None:
    """Emit TokenSpans for scene label refs, built-in functions, and variable reads."""
    for m in _CALL_FUNC_PATTERN.finditer(expr_str):
        t_start = col0 + m.start(2)
        _add(spans, "label_ref", line_idx, t_start, t_start + len(m.group(2)), m.group(2))
    clean_expr = _STRING_LITERAL_PATTERN.sub(lambda m: " " * len(m.group(0)), expr_str)
    for m in _IDENT_PATTERN.finditer(clean_expr):
        ident, i_start, i_end = m.group(1), col0 + m.start(1), col0 + m.end(1)
        if ident in _BUILTIN_FUNCS:
            _add(spans, "builtin_func", line_idx, i_start, i_end, ident)
        elif ident not in _EXPR_KEYWORDS:
            _add(spans, "variable", line_idx, i_start, i_end, ident, {"role": "read"})


def emit_hook_spans(
    spans: list[TokenSpan], line_idx: int, content_line: str, hook_offset: int
) -> None:
    """Emit TokenSpans for a hook invocation and its positional/keyword arguments."""
    raw = [
        (m.group(1) or m.group(2) or m.group(3), hook_offset + m.start(), hook_offset + m.end())
        for m in _TOKEN_PATTERN.finditer(content_line[hook_offset:])
    ]
    if not raw:
        return
    hook, h_s, h_e = raw[0]
    _add(spans, "hook_name", line_idx, h_s, h_e, hook)
    args = raw[1:]

    if hook in ("bg", "scene") and args:
        _add(
            spans,
            "hook_arg",
            line_idx,
            args[0][1],
            args[0][2],
            args[0][0],
            {"asset_kind": "background"},
        )
    elif hook == "scene_bg":
        if args:
            _add(spans, "jump_target", line_idx, args[0][1], args[0][2], args[0][0])
        if len(args) >= 2 and "=" not in args[1][0]:
            _add(
                spans,
                "hook_arg",
                line_idx,
                args[1][1],
                args[1][2],
                args[1][0],
                {"asset_kind": "background"},
            )
    elif hook == "image" and len(args) >= 2 and "=" not in args[1][0]:
        _add(
            spans, "hook_arg", line_idx, args[1][1], args[1][2], args[1][0], {"asset_kind": "image"}
        )
    elif hook in ("show", "hide", "move", "expr") and args:
        ch, c_s, c_e = args[0]
        _add(spans, "hook_arg", line_idx, c_s, c_e, ch, {"character": ch.lower()})
        if (
            len(args) > 1
            and not args[1][0].startswith(("at", "with", "to"))
            and "=" not in args[1][0]
        ):
            _add(
                spans,
                "emotion",
                line_idx,
                args[1][1],
                args[1][2],
                args[1][0],
                {"character": ch.lower()},
            )
    elif hook == "play" or hook.startswith("play_"):
        _emit_audio_hook_spans(spans, line_idx, hook, args)
    elif hook in ("stop", "pause", "resume", "volume") or hook.startswith(
        ("stop_", "pause_", "resume_", "volume_")
    ):
        for tok, t_s, t_e in args:
            if "=" not in tok:
                _add(spans, "hook_arg", line_idx, t_s, t_e, tok)
    elif hook == "input" and args:
        _add(spans, "variable", line_idx, args[0][1], args[0][2], args[0][0], {"role": "mutation"})

    for tok, t_s, t_e in args:
        if tok in ("at", "with", "to"):
            _add(spans, "hook_keyword", line_idx, t_s, t_e, tok)
        elif "=" in tok:
            k, _, v = tok.partition("=")
            k_e = t_s + len(k)
            _add(spans, "hook_kwarg_key", line_idx, t_s, k_e, k)
            _add(
                spans,
                "color_literal" if v.startswith("#") else "hook_kwarg_val",
                line_idx,
                k_e + 1,
                t_e,
                v,
            )


def _emit_audio_hook_spans(
    spans: list[TokenSpan], line_idx: int, hook: str, args: list[tuple[str, int, int]]
) -> None:
    is_short = hook.startswith("play_")
    chan_def = hook.removeprefix("play_") if is_short else "music"
    emitted = False
    if args:
        f_tok, f_s, f_e = args[0]
        is_chan = (not is_short) and f_tok in _AUDIO_CHANNELS
        if is_chan and len(args) > 1 and "=" not in args[1][0]:
            _add(
                spans,
                "hook_arg",
                line_idx,
                args[1][1],
                args[1][2],
                args[1][0],
                {"asset_kind": "audio", "channel": f_tok},
            )
            emitted = True
        elif not is_chan and "=" not in f_tok:
            _add(
                spans,
                "hook_arg",
                line_idx,
                f_s,
                f_e,
                f_tok,
                {"asset_kind": "audio", "channel": chan_def},
            )
            emitted = True
    if not emitted:
        chan_val = next(
            (
                t.split("=", 1)[1].strip("\"'") or chan_def
                for t, _, _ in args
                if t.startswith("channel=")
            ),
            chan_def,
        )
        for tok, t_s, _ in args:
            if tok.startswith("track="):
                val = tok.split("=", 1)[1].strip("\"'")
                if val:
                    vs = t_s + 6 + (1 if tok[6:].startswith(('"', "'")) else 0)
                    _add(
                        spans,
                        "hook_arg",
                        line_idx,
                        vs,
                        vs + len(val),
                        val,
                        {"asset_kind": "audio", "channel": chan_val},
                    )
                    break


__all__ = [
    "ParseResult",
    "TokenSpan",
    "emit_expression_spans",
    "emit_hook_spans",
    "emit_inline_text_spans",
    "strip_inline_comment",
]
