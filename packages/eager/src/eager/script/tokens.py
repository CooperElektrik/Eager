"""Lexical token spans and shared comment/tokenization helpers for Eager-Script."""

from __future__ import annotations

import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from eager.core.hooks import HOOK_SCHEMA
from eager.script.ast import ParsedItem
from eager.script.expr import BUILTIN_EXPR_FUNCTION_NAMES, ExprError, compile_expr
from eager.script.lexer import LexToken, TokenKind, lex, strip_inline_comment

CHOICE_PATTERN = re.compile(r"^\?\s+(.+?)\s*\(([^()]+)\)(?:\s+if\s+(.+))?\s*$")
CHOICE_INLINE_PATTERN = re.compile(r"^\?\s+(.+?)(?:\s+if\s+(.+))?\s*$")
SPEAKER_PATTERN = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_\s\.\-\'\"]*?)(?:\s*\(([^)]+)\))?:(?:\s+(.*)|\s*)$"
)
SET_PATTERN = re.compile(r"^\$\s*([A-Za-z_][A-Za-z0-9_\.]*)\s*(\+=|-=|\*=|/=|%=|=)\s*(.+)$")
DEFAULT_PATTERN = re.compile(r"^@default\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$")
INPUT_PATTERN = re.compile(r'^@input\s+([A-Za-z_][A-Za-z0-9_]*)\s+"([^"]*)"(.*)$')
CHARACTER_PATTERN = re.compile(
    r"^@character\s+([A-Za-z_][A-Za-z0-9_]*)(?:\s+(?:\"([^\"]*)\"|'([^']*)')?(.*))?$"
)
IF_PATTERN = re.compile(r"^@if\s+(.+)$")
ELIF_PATTERN = re.compile(r"^@elif\s+(.+)$")
ELSE_PATTERN = re.compile(r"^@else\s*$")
END_PATTERN = re.compile(r"^@end\s*$")
INCLUDE_PATTERN = re.compile(r"^@include\s+(?:\"([^\"]+)\"|'([^']+)')\s*$")
ROLLBACK_PATTERN = re.compile(r"^@rollback\s+(block|fix)\s*$")

_CHOICE_META_RE = re.compile(r"\s+\[([^\]]+)\]\s*$")
_SLUG_NON_WORD = re.compile(r"[^\w\s-]")
_SLUG_DASH_SPACE = re.compile(r"[-\s]+")
_EXPR_SYNTAX_HINT = re.compile(r"[=<>!+\-*/%()\[\].:&|^~\"'0-9]")

_CALL_FUNC_PATTERN = re.compile(r"\b(visited|seen)\s*\(\s*['\"]([^'\"]+)['\"]\s*\)")
_VAR_INTERPOLATION_PATTERN = re.compile(r"\[([A-Za-z_][A-Za-z0-9_\.]*)\]")
# Mirrors the runtime interpolation scanner (``StoryVM._interpolate``):
# ``[[``/``]]`` are escaped literal brackets, so scanning them together with
# ``[var]`` (left-to-right) keeps ``[[gold]]`` from reading as a variable
# while ``[[[gold]]]`` still reads ``gold`` (escaped ``[``, real ``[gold]``,
# escaped ``]``).
_VAR_INTERPOLATION_SCAN_PATTERN = re.compile(r"\[\[|\]\]|\[([A-Za-z_][A-Za-z0-9_\.]*)\]")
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


def slugify(text: str) -> str:
    """Convert display name into a snake_case identifier."""
    return _SLUG_DASH_SPACE.sub("_", _SLUG_NON_WORD.sub("", text).strip().lower())


def split_choice_meta(line: str) -> tuple[str, str | None]:
    """Strip trailing ``[key=value ...]`` choice metadata from *line*.

    Only a bracket group whose every token is ``key=value`` counts as
    metadata. A trailing ``[var]`` (no ``=``) is choice text to be
    interpolated at runtime, not metadata to discard.
    """
    meta_match = _CHOICE_META_RE.search(line)
    if not meta_match:
        return line, None
    inner = meta_match.group(1).strip()
    tokens = inner.split()
    if not tokens or not all(
        "=" in tok and tok.split("=", 1)[0].strip().isidentifier() for tok in tokens
    ):
        return line, None
    return line[: meta_match.start()], meta_match.group(1)


def split_inline_choice(line: str) -> tuple[str, str | None, int, int, int, int] | None:
    """Split an inline choice line into text, optional condition, and relative column spans."""
    full = re.match(r"^\?\s+(.+?)\s*$", line)
    if not full:
        return None
    if cond_match := re.match(r"^\?\s+(.+)\s+if\s+(.+?)\s*$", line):
        cond = cond_match.group(2).strip()
        try:
            compile_expr(cond)
            is_cond = True
        except ExprError:
            is_cond = bool(_EXPR_SYNTAX_HINT.search(cond))
        if is_cond:
            return (
                cond_match.group(1),
                cond,
                cond_match.start(1),
                cond_match.end(1),
                cond_match.start(2),
                cond_match.end(2),
            )
    return (full.group(1), None, full.start(1), full.end(1), 0, 0)


def split_kv_tokens(rest: str | None) -> list[tuple[str, str]]:
    """Split ``key=value`` attributes using shell-like quoting with whitespace fallback."""
    if not rest or not rest.strip():
        return []
    try:
        toks = shlex.split(rest)
    except ValueError:
        toks = rest.split()
    pairs: list[tuple[str, str]] = []
    for tok in toks:
        if "=" in tok:
            k, _, v = tok.partition("=")
            pairs.append((k.strip(), v.strip().strip("\"'")))
    return pairs


def parse_input_options(rest: str | None) -> tuple[str, int]:
    """Extract ``(default_val, max_len)`` from ``@input`` trailing attributes."""
    default_val, max_len = "", 32
    for raw_key, val in split_kv_tokens(rest):
        key = raw_key.lower()
        if key == "default":
            default_val = val
        elif key == "max_length":
            try:
                max_len = max(1, int(val))
            except ValueError:
                pass
    return default_val, max_len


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


def emit_inline_text_spans(
    spans: list[TokenSpan], line_idx: int, text: str, col0: int, *, is_dialogue: bool = False
) -> None:
    """Emit TokenSpans for inline voice tags, beat IDs, colors, text tags, and interpolations.

    Voice semantics mirror the parser (``_parse_dialogue``): only a leading
    ``{voice:...}`` tag (with a non-empty path) on a dialogue/speaker line is
    a real voice tag. Pass ``is_dialogue=True`` for speaker lines only. A
    ``{voice:...}`` anywhere else (mid-line, narration, choice, append/fresh
    lines) is left as an ordinary ``text_tag``, not a ``voice_path`` asset
    reference. Escaped ``[[``/``]]`` brackets are literal text (runtime
    ``_interpolate``), never variable reads.
    """
    voice_tag_range: tuple[int, int] | None = None
    if is_dialogue:
        voice_start = len(text) - len(text.lstrip())
        if (vm := _VOICE_TAG_PATTERN.match(text, voice_start)) and vm.group(1).strip():
            path = vm.group(1).strip()
            p_start = col0 + vm.start(1) + (len(vm.group(1)) - len(vm.group(1).lstrip()))
            voice_tag_range = (vm.start(), vm.end())
            _add(spans, "voice_tag", line_idx, col0 + vm.start(), col0 + vm.end(), vm.group(0))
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
        if (m.start(), m.end()) == voice_tag_range:
            continue
        if not m.group(0).startswith(("{id=", "{color=")):
            _add(spans, "text_tag", line_idx, col0 + m.start(), col0 + m.end(), m.group(0))
    for m in _VAR_INTERPOLATION_SCAN_PATTERN.finditer(text):
        if m.group(1) is None:
            continue  # escaped [[ or ]]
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


def _tokenize_hook_with_spans(text: str, base_offset: int) -> list[tuple[str, int, int]]:
    """Tokenize hook text preserving quotes and balanced ``{expr}`` blocks with offsets."""
    results: list[tuple[str, int, int]] = []
    n = len(text)
    i = 0
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        start = i
        if text[i] in ('"', "'"):
            q = text[i]
            i += 1
            val_start = i
            while i < n and (text[i] != q or text[i - 1] == "\\"):
                i += 1
            val = text[val_start:i]
            if i < n and text[i] == q:
                i += 1
            results.append((val, base_offset + start, base_offset + i))
            continue
        brace_depth = 0
        quote: str | None = None
        while i < n:
            ch = text[i]
            if quote is not None:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            elif brace_depth > 0:
                if ch in ('"', "'"):
                    quote = ch
                elif ch == "{":
                    brace_depth += 1
                elif ch == "}":
                    brace_depth -= 1
            elif ch == "{":
                brace_depth = 1
            elif ch in ('"', "'") and "=" in text[start:i]:
                quote = ch
            elif ch.isspace():
                break
            i += 1
        results.append((text[start:i], base_offset + start, base_offset + i))
    return results


def _emit_hook_interpolations(
    spans: list[TokenSpan], line_idx: int, content_line: str, hook_offset: int
) -> None:
    """Emit expression and variable spans for ``{expr}`` and ``[var]`` inside hook text."""
    segment = content_line[hook_offset:]
    i = 0
    n = len(segment)
    occupied: list[tuple[int, int]] = []
    while i < n:
        if segment[i] == "{" and (i == 0 or segment[i - 1] != "\\"):
            depth = 1
            j = i + 1
            quote: str | None = None
            while j < n and depth > 0:
                ch = segment[j]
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
                        inner = segment[i + 1 : j]
                        if inner.strip():
                            emit_expression_spans(spans, line_idx, inner, hook_offset + i + 1)
                        occupied.append((i, j + 1))
                        break
                j += 1
            i = j + 1
            continue
        i += 1

    for m in _VAR_INTERPOLATION_SCAN_PATTERN.finditer(segment):
        if m.group(1) is None:
            continue  # escaped [[ or ]] — literal bracket, not a variable read
        ms, me = m.start(), m.end()
        if any(os <= ms and me <= oe for os, oe in occupied):
            continue
        _add(
            spans,
            "variable",
            line_idx,
            hook_offset + m.start(1),
            hook_offset + m.end(1),
            m.group(1),
            {"role": "read"},
        )


def emit_hook_spans(
    spans: list[TokenSpan], line_idx: int, content_line: str, hook_offset: int
) -> None:
    """Emit TokenSpans for a hook invocation and its positional/keyword arguments."""
    raw = _tokenize_hook_with_spans(content_line[hook_offset:], hook_offset)
    if not raw:
        return
    hook, h_s, h_e = raw[0]
    if "{" not in hook and "[" not in hook:
        _add(spans, "hook_name", line_idx, h_s, h_e, hook)
    args = raw[1:]
    spec = HOOK_SCHEMA.get(hook.lower())

    if hook == "play" or hook.startswith("play_"):
        _emit_audio_hook_spans(spans, line_idx, hook, args)
    elif hook in ("stop", "pause", "resume", "volume") or hook.startswith(
        ("stop_", "pause_", "resume_", "volume_")
    ):
        for tok, t_s, t_e in args:
            if "=" not in tok and "{" not in tok and "[" not in tok:
                _add(spans, "hook_arg", line_idx, t_s, t_e, tok)
    elif spec is not None and spec.positional_params:
        pos_args = [
            (tok, t_s, t_e)
            for tok, t_s, t_e in args
            if "=" not in tok and tok not in spec.contextual
        ]
        char_name = ""
        for idx, pspec in enumerate(spec.positional_params):
            if idx >= len(pos_args):
                break
            tok, t_s, t_e = pos_args[idx]
            if "{" in tok or "[" in tok:
                continue
            if pspec.kind == "character":
                char_name = tok.lower()
                _add(spans, "hook_arg", line_idx, t_s, t_e, tok, {"character": char_name})
            elif pspec.kind == "emotion":
                _add(spans, "emotion", line_idx, t_s, t_e, tok, {"character": char_name})
            elif pspec.kind == "scene_id":
                _add(spans, "jump_target", line_idx, t_s, t_e, tok)
            elif pspec.kind == "variable":
                _add(spans, "variable", line_idx, t_s, t_e, tok, {"role": "mutation"})
            elif pspec.kind.startswith("asset:"):
                ak = pspec.kind.split(":", 1)[1]
                _add(spans, "hook_arg", line_idx, t_s, t_e, tok, {"asset_kind": ak})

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

    _emit_hook_interpolations(spans, line_idx, content_line, hook_offset)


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
            if "{" not in args[1][0] and "[" not in args[1][0]:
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
            if "{" not in f_tok and "[" not in f_tok:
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


def _emit_label_spans(spans: list[TokenSpan], line_0: int, clean: str, start_col: int) -> None:
    _add(spans, "label_header", line_0, start_col, start_col + 2, "##")
    rest = clean[2:].strip()
    if not rest:
        return
    if "---" in rest:
        disp, _, label_id = rest.partition("---")
        disp_clean, id_clean = disp.strip(), label_id.strip()
        if not disp_clean or not id_clean:
            return
        d_s = start_col + clean.find(disp_clean, 2)
        _add(spans, "label_title", line_0, d_s, d_s + len(disp_clean), disp_clean, {"scene_id": id_clean})
        sep_s = start_col + clean.find("---", d_s - start_col + len(disp_clean))
        _add(spans, "label_sep", line_0, sep_s, sep_s + 3, "---")
        id_s = start_col + clean.find(id_clean, sep_s - start_col + 3)
        _add(
            spans,
            "label_id",
            line_0,
            id_s,
            id_s + len(id_clean),
            id_clean,
            {"display_name": disp_clean, "implicit": False},
        )
        return
    if slug := slugify(rest):
        d_s = start_col + clean.find(rest, 2)
        _add(
            spans,
            "label_title",
            line_0,
            d_s,
            d_s + len(rest),
            rest,
            {"scene_id": slug, "implicit": True},
        )
        _add(
            spans,
            "label_id",
            line_0,
            d_s,
            d_s + len(rest),
            slug,
            {"display_name": rest, "implicit": True},
        )


def _emit_choice_spans(spans: list[TokenSpan], line_0: int, clean: str, start_col: int) -> None:
    _add(spans, "choice_bullet", line_0, start_col, start_col + 1, "?")
    core_line, _ = split_choice_meta(clean)
    if m := CHOICE_PATTERN.match(core_line):
        raw_opt, t_s = m.group(1).strip(), start_col + m.start(1)
        _add(spans, "choice_text", line_0, t_s, start_col + m.end(1), raw_opt)
        emit_inline_text_spans(spans, line_0, raw_opt, t_s)
        _add(
            spans,
            "choice_target",
            line_0,
            start_col + m.start(2),
            start_col + m.end(2),
            m.group(2).strip(),
        )
        if m.group(3):
            cond, c_s = m.group(3).strip(), start_col + m.start(3)
            _add(spans, "choice_condition", line_0, c_s, start_col + m.end(3), cond)
            emit_expression_spans(spans, line_0, cond, c_s)
    elif (ip := split_inline_choice(core_line)) and ip[0].strip():
        raw_opt, t_s = ip[0].strip(), start_col + ip[2]
        _add(spans, "choice_text", line_0, t_s, start_col + ip[3], raw_opt)
        emit_inline_text_spans(spans, line_0, raw_opt, t_s)
        if ip[1]:
            c_s = start_col + ip[4]
            _add(spans, "choice_condition", line_0, c_s, start_col + ip[5], ip[1])
            emit_expression_spans(spans, line_0, ip[1], c_s)


def _emit_target_directive_spans(
    spans: list[TokenSpan],
    line_0: int,
    clean: str,
    start_col: int,
    prefix: str,
    kw_kind: str,
    target_kind: str,
) -> None:
    _add(spans, kw_kind, line_0, start_col, start_col + len(prefix), prefix)
    if target := clean[len(prefix) :].strip():
        t_s = start_col + clean.find(target, len(prefix))
        _add(spans, target_kind, line_0, t_s, t_s + len(target), target)


def _emit_text_marker_spans(
    spans: list[TokenSpan],
    line_0: int,
    clean: str,
    start_col: int,
    marker: str,
    marker_kind: str,
) -> None:
    _add(spans, marker_kind, line_0, start_col, start_col + 1, marker)
    if text_part := clean[1:].strip():
        t_s = start_col + clean.find(text_part, 1)
        _add(spans, "dialogue_text", line_0, t_s, t_s + len(text_part), text_part)
        emit_inline_text_spans(spans, line_0, text_part, t_s)


def _emit_set_spans(spans: list[TokenSpan], line_0: int, clean: str, start_col: int) -> None:
    _add(spans, "variable_set_marker", line_0, start_col, start_col + 1, "$")
    if not (m := SET_PATTERN.match(clean)):
        if pm := re.match(r"^\$\s*([A-Za-z_][A-Za-z0-9_\.]*)", clean):
            _add(
                spans,
                "variable",
                line_0,
                start_col + pm.start(1),
                start_col + pm.end(1),
                pm.group(1),
                {"role": "mutation"},
            )
        return
    t_c, op_c, e_c = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
    _add(
        spans,
        "variable",
        line_0,
        start_col + m.start(1),
        start_col + m.end(1),
        t_c,
        {"role": "mutation"},
    )
    _add(spans, "set_op", line_0, start_col + m.start(2), start_col + m.end(2), op_c)
    e_s = start_col + m.start(3)
    _add(spans, "expr", line_0, e_s, start_col + m.end(3), e_c)
    emit_expression_spans(spans, line_0, e_c, e_s)


def _emit_character_spans(
    spans: list[TokenSpan], line_0: int, clean: str, start_col: int
) -> None:
    if not (m := CHARACTER_PATTERN.match(clean)):
        return
    cid, nd, ns, rest = m.groups()
    cid_c = cid.strip()
    _add(spans, "directive", line_0, start_col, start_col + 10, "@character")
    _add(
        spans,
        "character_id",
        line_0,
        start_col + m.start(1),
        start_col + m.end(1),
        cid_c,
        {"name": nd or ns or "", "raw_attrs": rest or ""},
    )
    ng = 2 if nd is not None else (3 if ns is not None else None)
    if ng is not None:
        _add(
            spans,
            "character_name",
            line_0,
            start_col + m.start(ng),
            start_col + m.end(ng),
            m.group(ng).strip(),
            {"character_id": cid_c.lower()},
        )
    if rest:
        ao = start_col + m.start(4)
        for tm in _TOKEN_PATTERN.finditer(rest):
            tv = tm.group(1) or tm.group(2) or tm.group(3)
            if "=" in tv:
                k, _, v = tv.partition("=")
                if v.startswith("#"):
                    vo = ao + tm.start() + len(k) + 1
                    _add(spans, "color_literal", line_0, vo, vo + len(v), v)


def _emit_directive_spans(
    spans: list[TokenSpan], line_0: int, clean: str, start_col: int
) -> None:
    directive = clean.split(None, 1)[0]
    if directive == "@default":
        _add(spans, "directive", line_0, start_col, start_col + 8, "@default")
        if m := DEFAULT_PATTERN.match(clean):
            vn, ec = m.group(1).strip(), m.group(2).strip()
            _add(
                spans,
                "variable",
                line_0,
                start_col + m.start(1),
                start_col + m.end(1),
                vn,
                {"role": "def", "is_definition": True, "default_value": ec},
            )
            e_s = start_col + m.start(2)
            _add(spans, "expr", line_0, e_s, start_col + m.end(2), ec)
            emit_expression_spans(spans, line_0, ec, e_s)
        return
    if directive == "@character":
        if CHARACTER_PATTERN.match(clean):
            _emit_character_spans(spans, line_0, clean, start_col)
        else:
            _add(spans, "directive", line_0, start_col, start_col + 10, "@character")
        return
    if directive == "@input":
        _add(spans, "directive", line_0, start_col, start_col + 6, "@input")
        if m := INPUT_PATTERN.match(clean):
            vn, _prompt, rest = m.groups()
            default_val, _ = parse_input_options(rest)
            _add(
                spans,
                "variable",
                line_0,
                start_col + m.start(1),
                start_col + m.end(1),
                vn.strip(),
                {"role": "def", "is_definition": True, "default_value": repr(default_val)},
            )
        return
    if directive in ("@if", "@elif"):
        _add(spans, "directive", line_0, start_col, start_col + len(directive), directive)
        pat = IF_PATTERN if directive == "@if" else ELIF_PATTERN
        if (m := pat.match(clean)) and (ec := m.group(1).strip()):
            e_s = start_col + m.start(1)
            _add(spans, "expr", line_0, e_s, start_col + m.end(1), ec)
            emit_expression_spans(spans, line_0, ec, e_s)
        return
    if directive in ("@else", "@end"):
        _add(spans, "directive", line_0, start_col, start_col + len(directive), directive)
        return
    if directive == "@include":
        _add(spans, "directive", line_0, start_col, start_col + 8, "@include")
        if m := INCLUDE_PATTERN.match(clean):
            pg = 1 if m.group(1) is not None else 2
            ip = m.group(pg)
            _add(spans, "include_path", line_0, start_col + m.start(pg), start_col + m.end(pg), ip)
        return
    if directive == "@rollback":
        _add(spans, "directive", line_0, start_col, start_col + 9, "@rollback")
        if m := ROLLBACK_PATTERN.match(clean):
            mode = m.group(1)
            _add(spans, "keyword", line_0, start_col + m.start(1), start_col + m.end(1), mode)
        return
    _add(spans, "directive", line_0, start_col, start_col + len(clean), clean)


def _emit_speaker_spans(
    spans: list[TokenSpan], line_0: int, tok: LexToken, m: re.Match[str]
) -> None:
    start_col = tok.start_col
    speaker, emotion, raw_text = m.groups()
    s_s, s_e = start_col + m.start(1), start_col + m.end(1)
    _add(spans, "speaker", line_0, s_s, s_e, speaker)
    after_sp = s_e
    if emotion:
        e_s, e_e = start_col + m.start(2), start_col + m.end(2)
        _add(spans, "emotion", line_0, e_s, e_e, emotion, {"character": speaker.lower()})
        after_sp = e_e
    if (colon_idx := tok.content_line.find(":", after_sp)) != -1:
        _add(spans, "colon", line_0, colon_idx, colon_idx + 1, ":")
        if raw_text:
            t_s = start_col + m.start(3)
            _add(spans, "dialogue_text", line_0, t_s, t_s + len(raw_text), raw_text)
            emit_inline_text_spans(spans, line_0, raw_text, t_s, is_dialogue=True)


def _emit_line_spans(spans: list[TokenSpan], tok: LexToken) -> None:
    line_0 = tok.line_number - 1
    if tok.comment is not None and tok.comment_col is not None:
        _add(spans, "comment", line_0, tok.comment_col, tok.raw_len, tok.comment)

    clean, start_col = tok.text, tok.start_col
    c0 = clean[0]
    if c0 == "?":
        _emit_choice_spans(spans, line_0, clean, start_col)
    elif clean.startswith("##"):
        _emit_label_spans(spans, line_0, clean, start_col)
    elif clean.startswith(">>"):
        _emit_target_directive_spans(spans, line_0, clean, start_col, ">>", "call_keyword", "call_target")
    elif clean.startswith("<<"):
        _add(spans, "return_keyword", line_0, start_col, start_col + 2, "<<")
    elif clean.startswith(">"):
        _emit_target_directive_spans(spans, line_0, clean, start_col, ">", "jump_keyword", "jump_target")
    elif clean.startswith("~"):
        _add(spans, "hook_marker", line_0, start_col, start_col + 1, "~")
        if hook := clean[1:].strip():
            emit_hook_spans(spans, line_0, tok.content_line, start_col + clean.find(hook, 1))
    elif clean.startswith("-"):
        _emit_text_marker_spans(spans, line_0, clean, start_col, "-", "append_marker")
    elif clean.startswith("/"):
        _emit_text_marker_spans(spans, line_0, clean, start_col, "/", "fresh_box_marker")
    elif clean.startswith("$"):
        _emit_set_spans(spans, line_0, clean, start_col)
    elif clean.startswith("@"):
        _emit_directive_spans(spans, line_0, clean, start_col)
    elif ":" in clean and (m := SPEAKER_PATTERN.match(clean)):
        _emit_speaker_spans(spans, line_0, tok, m)
    else:
        _add(spans, "dialogue_text", line_0, start_col, start_col + len(clean), clean)
        emit_inline_text_spans(spans, line_0, clean, start_col)


def collect_tokens(
    source: str,
    *,
    lex_tokens: Sequence[LexToken] | None = None,
) -> list[TokenSpan]:
    """Collect semantic :class:`TokenSpan` entries from Eager-Script *source*.

    Spans are derived purely from lexing *source*; no AST items are needed
    (or accepted).
    """
    tokens = lex(source) if lex_tokens is None else lex_tokens
    spans: list[TokenSpan] = []
    for tok in tokens:
        if tok.kind == TokenKind.COMMENT:
            if tok.comment is not None:
                _add(
                    spans,
                    "comment",
                    tok.line_number - 1,
                    tok.comment_col or tok.start_col,
                    tok.end_col,
                    tok.comment,
                )
        elif tok.kind == TokenKind.LINE:
            _emit_line_spans(spans, tok)
    return spans


__all__ = [
    "CHARACTER_PATTERN",
    "CHOICE_INLINE_PATTERN",
    "CHOICE_PATTERN",
    "DEFAULT_PATTERN",
    "ELIF_PATTERN",
    "ELSE_PATTERN",
    "END_PATTERN",
    "IF_PATTERN",
    "INCLUDE_PATTERN",
    "INPUT_PATTERN",
    "ROLLBACK_PATTERN",
    "SET_PATTERN",
    "SPEAKER_PATTERN",
    "ParseResult",
    "TokenSpan",
    "collect_tokens",
    "emit_expression_spans",
    "emit_hook_spans",
    "emit_inline_text_spans",
    "parse_input_options",
    "slugify",
    "split_choice_meta",
    "split_inline_choice",
    "split_kv_tokens",
    "strip_inline_comment",
]
