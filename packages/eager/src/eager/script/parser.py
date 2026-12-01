"""Screenplay DSL parser for Eager-Script."""

from __future__ import annotations

import logging
import re
import shlex
import sys
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from eager.script.ast import (
    ParsedAppend,
    ParsedCall,
    ParsedCharacter,
    ParsedChoiceOption,
    ParsedChoiceSet,
    ParsedDefault,
    ParsedDialogue,
    ParsedElif,
    ParsedElse,
    ParsedEnd,
    ParsedError,
    ParsedFreshBox,
    ParsedHook,
    ParsedIf,
    ParsedInclude,
    ParsedInput,
    ParsedItem,
    ParsedJump,
    ParsedLabel,
    ParsedNarration,
    ParsedReturn,
    ParsedSet,
    ParseError,
)
from eager.script.expr import ExprError, compile_expr
from eager.script.tokens import (
    _TOKEN_PATTERN,
    ParseResult,
    TokenSpan,
    emit_expression_spans,
    emit_hook_spans,
    emit_inline_text_spans,
    strip_inline_comment,
)

logger = logging.getLogger(__name__)

CHOICE_PATTERN = re.compile(r"^\?\s+(.+?)\s*\(([^()]+)\)(?:\s+if\s+(.+))?\s*$")
CHOICE_INLINE_PATTERN = re.compile(r"^\?\s+(.+?)(?:\s+if\s+(.+))?\s*$")
SPEAKER_PATTERN = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_\s\.\-\'\"]*?)(?:\s*\(([^)]+)\))?:(?:\s+(.*)|\s*)$"
)
SET_PATTERN = re.compile(r"^\$\s*([A-Za-z_][A-Za-z0-9_\.]*)\s*(\+=|-=|\*=|/=|%=|=)\s*(.+)$")
DEFAULT_PATTERN = re.compile(r"^@default\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$")
INPUT_PATTERN = re.compile(r'^@input\s+([A-Za-z_][A-Za-z0-9_]*)\s+"([^"]*)"(.*)$')
_CHOICE_META_RE = re.compile(r"\s+\[([^\]]+)\]\s*$")
CHARACTER_PATTERN = re.compile(
    r"^@character\s+([A-Za-z_][A-Za-z0-9_]*)(?:\s+(?:\"([^\"]*)\"|'([^']*)')?(.*))?$"
)
IF_PATTERN = re.compile(r"^@if\s+(.+)$")
ELIF_PATTERN = re.compile(r"^@elif\s+(.+)$")
ELSE_PATTERN = re.compile(r"^@else\s*$")
END_PATTERN = re.compile(r"^@end\s*$")
INCLUDE_PATTERN = re.compile(r"^@include\s+(?:\"([^\"]+)\"|'([^']+)')\s*$")

_UNESCAPE_PATTERN = re.compile(r"\\([#:?\->\/~\\<@\$])")
_SLUG_NON_WORD = re.compile(r"[^\w\s-]")
_SLUG_DASH_SPACE = re.compile(r"[-\s]+")
_EXPR_SYNTAX_HINT = re.compile(r"[=<>!+\-*/%()\[\].:&|^~\"'0-9]")


def slugify(text: str) -> str:
    """Convert display name into a snake_case identifier."""
    return _SLUG_DASH_SPACE.sub("_", _SLUG_NON_WORD.sub("", text).strip().lower())


def _unescape(text: str) -> str:
    return text if "\\" not in text else _UNESCAPE_PATTERN.sub(r"\1", text)


def _leading_indent(raw_line: str) -> int:
    stripped = raw_line.lstrip(" \t")
    return 0 if not stripped else len(raw_line[: len(raw_line) - len(stripped)].expandtabs(4))


def _adjust_span(
    item: ParsedItem, col_offset: int, col_deltas: dict[int, int] | None = None
) -> ParsedItem:
    delta = (
        col_deltas.get(item.line_number - 1, col_offset) if col_deltas is not None else col_offset
    )
    if isinstance(item, ParsedChoiceSet):
        new_opts = tuple(
            replace(
                opt,
                start_col=opt.start_col
                + (
                    col_deltas.get(opt.line_number - 1, col_offset)
                    if col_deltas is not None
                    else col_offset
                ),
                end_col=opt.end_col
                + (
                    col_deltas.get(opt.line_number - 1, col_offset)
                    if col_deltas is not None
                    else col_offset
                ),
                body=tuple(_adjust_span(b, col_offset, col_deltas) for b in opt.body),
            )
            for opt in item.options
        )
        return replace(
            item, start_col=item.start_col + delta, end_col=item.end_col + delta, options=new_opts
        )
    return replace(item, start_col=item.start_col + delta, end_col=item.end_col + delta)


def _parse_label(line: str, line_number: int, start_col: int = 0, end_col: int = 0) -> ParsedLabel:
    rest = line[2:].strip()
    if not rest:
        raise ParseError("Empty label definition", line_number, start_col, end_col)
    if "---" in rest:
        display, name = (p.strip() for p in rest.split("---", 1))
        if not display:
            raise ParseError("Empty label display name", line_number, start_col, end_col)
        if not name:
            raise ParseError("Empty label identifier", line_number, start_col, end_col)
        return ParsedLabel(sys.intern(name), display, line_number, start_col, end_col)
    slug = sys.intern(slugify(rest))
    if not slug:
        raise ParseError(
            f"Invalid label '{rest}' cannot be converted to a valid identifier",
            line_number,
            start_col,
            end_col,
        )
    return ParsedLabel(slug, rest, line_number, start_col, end_col)


def _split_inline_choice(line: str) -> tuple[str, str | None, int, int, int, int] | None:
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


def _parse_choice_meta(
    line: str, line_number: int, start_col: int, end_col: int
) -> tuple[str, float | None, int]:
    meta_match = _CHOICE_META_RE.search(line)
    if not meta_match:
        return line, None, 0
    core_line, timeout, default_index = line[: meta_match.start()], None, 0
    for token in meta_match.group(1).split():
        if "=" not in token:
            continue
        k, _, v = token.partition("=")
        key, val = k.strip().lower(), v.strip()
        if key == "timeout":
            try:
                if (t := float(val)) > 0.0:
                    timeout = t
            except ValueError as exc:
                raise ParseError(
                    f"Invalid choice timeout '{val}'", line_number, start_col, end_col
                ) from exc
        elif key == "default":
            try:
                default_index = max(0, int(val))
            except ValueError as exc:
                raise ParseError(
                    f"Invalid choice default index '{val}'", line_number, start_col, end_col
                ) from exc
    return core_line, timeout, default_index


def _parse_choice(
    line: str, line_number: int, start_col: int = 0, end_col: int = 0
) -> ParsedChoiceOption:
    core_line, timeout, default_index = _parse_choice_meta(line, line_number, start_col, end_col)
    if match := CHOICE_PATTERN.match(core_line):
        text = _unescape(match.group(1).strip())
        raw_target: str | None = match.group(2).strip()
        condition = match.group(3).strip() if match.group(3) else None
    else:
        inline_parts = _split_inline_choice(core_line)
        if inline_parts is None:
            raise ParseError(
                "Invalid choice syntax. Expected '? Text (target_label)' or '? Text' with an indented block",
                line_number,
                start_col,
                end_col,
            )
        text, condition = _unescape(inline_parts[0].strip()), inline_parts[1]
        raw_target = None
    if not text:
        raise ParseError("Empty choice text", line_number, start_col, end_col)
    if raw_target is not None and not raw_target:
        raise ParseError("Empty choice target", line_number, start_col, end_col)
    return ParsedChoiceOption(
        text,
        sys.intern(raw_target) if raw_target else None,
        line_number,
        condition,
        timeout=timeout,
        default_index=default_index,
        start_col=start_col,
        end_col=end_col,
    )


def _parse_dialogue(
    speaker: str,
    raw_text: str,
    emotion: str | None,
    line_number: int,
    start_col: int = 0,
    end_col: int = 0,
) -> ParsedDialogue:
    voice, text = None, raw_text.strip()
    if (
        text.startswith("{voice:")
        and (end_idx := text.find("}", 7)) != -1
        and (v := text[7:end_idx].strip())
    ):
        voice, text = v, text[end_idx + 1 :].strip()
    return ParsedDialogue(
        sys.intern(_unescape(speaker)),
        _unescape(text),
        voice,
        line_number,
        sys.intern(emotion) if emotion else None,
        start_col,
        end_col,
    )


class ScreenplayParser:
    """Parses Eager-Script screenplay text into a sequence of parsed AST items."""

    def __init__(self, *, recovery: bool = False, collect_tokens: bool = False) -> None:
        self.recovery, self._collect_tokens = recovery, collect_tokens
        self.tokens: list[TokenSpan] = []
        self._narration_buffer: list[str] = []
        self._narration_line = self._narration_start_col = self._narration_end_col = 0
        self._choice_buffer: list[ParsedChoiceOption] = []
        self._choice_bodies: list[list[ParsedItem]] = []

    def _flush_narration(self) -> list[ParsedItem]:
        if not self._narration_buffer:
            return []
        combined = (
            self._narration_buffer[0]
            if len(self._narration_buffer) == 1
            else " ".join(self._narration_buffer)
        )
        self._narration_buffer.clear()
        return [
            ParsedNarration(
                _unescape(combined),
                self._narration_line,
                self._narration_start_col,
                self._narration_end_col,
            )
        ]

    def _flush_choices(self) -> list[ParsedItem]:
        if not self._choice_buffer:
            return []
        first_line, first_start, last_end = (
            self._choice_buffer[0].line_number,
            self._choice_buffer[0].start_col,
            self._choice_buffer[-1].end_col,
        )
        options: list[ParsedChoiceOption] = []
        try:
            for opt, body in zip(self._choice_buffer, self._choice_bodies):
                if opt.target is None and not body:
                    raise ParseError(
                        f"Invalid choice syntax: option '{opt.text}' needs a '(target)' or an indented block",
                        opt.line_number,
                        opt.start_col,
                        opt.end_col,
                    )
                options.append(replace(opt, body=tuple(body)) if body else opt)
        finally:
            self._choice_buffer.clear()
            self._choice_bodies.clear()
        timeout, default_index = next(
            ((o.timeout, o.default_index) for o in options if o.timeout is not None), (None, 0)
        )
        return [
            ParsedChoiceSet(
                tuple(options), first_line, timeout, default_index, first_start, last_end
            )
        ]

    def _flush_all(self) -> list[ParsedItem]:
        return self._flush_narration() + self._flush_choices()

    def _tok(
        self, kind: str, line_0: int, s: int, e: int, val: str, meta: dict[str, Any] | None = None
    ) -> None:
        if self._collect_tokens:
            self.tokens.append(
                TokenSpan(kind, line_0, s, line_0, e, val, meta if meta is not None else {})
            )

    def _emit_label_tokens(self, clean: str, line_0: int, start_col: int) -> None:
        self._tok("label_header", line_0, start_col, start_col + 2, "##")
        rest = clean[2:].strip()
        if not rest:
            return
        if "---" in rest:
            disp, _, label_id = rest.partition("---")
            disp_clean, id_clean = disp.strip(), label_id.strip()
            if not disp_clean or not id_clean:
                return
            d_s = start_col + clean.find(disp_clean, 2)
            self._tok(
                "label_title",
                line_0,
                d_s,
                d_s + len(disp_clean),
                disp_clean,
                {"scene_id": id_clean},
            )
            sep_s = start_col + clean.find("---", d_s - start_col + len(disp_clean))
            self._tok("label_sep", line_0, sep_s, sep_s + 3, "---")
            id_s = start_col + clean.find(id_clean, sep_s - start_col + 3)
            self._tok(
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
            self._tok(
                "label_title",
                line_0,
                d_s,
                d_s + len(rest),
                rest,
                {"scene_id": slug, "implicit": True},
            )
            self._tok(
                "label_id",
                line_0,
                d_s,
                d_s + len(rest),
                slug,
                {"display_name": rest, "implicit": True},
            )

    def _build_choice(
        self, clean: str, idx: int, start_col: int = 0, end_col: int = 0
    ) -> ParsedChoiceOption:
        if self._collect_tokens:
            line_0 = idx - 1
            self._tok("choice_bullet", line_0, start_col, start_col + 1, "?")
            if m := CHOICE_PATTERN.match(clean):
                raw_opt, t_s = m.group(1).strip(), start_col + m.start(1)
                self._tok("choice_text", line_0, t_s, start_col + m.end(1), raw_opt)
                emit_inline_text_spans(self.tokens, line_0, raw_opt, t_s)
                self._tok(
                    "choice_target",
                    line_0,
                    start_col + m.start(2),
                    start_col + m.end(2),
                    m.group(2).strip(),
                )
                if m.group(3):
                    cond, c_s = m.group(3).strip(), start_col + m.start(3)
                    self._tok("choice_condition", line_0, c_s, start_col + m.end(3), cond)
                    emit_expression_spans(self.tokens, line_0, cond, c_s)
            elif (ip := _split_inline_choice(clean)) and ip[0].strip():
                raw_opt, t_s = ip[0].strip(), start_col + ip[2]
                self._tok("choice_text", line_0, t_s, start_col + ip[3], raw_opt)
                emit_inline_text_spans(self.tokens, line_0, raw_opt, t_s)
                if ip[1]:
                    c_s = start_col + ip[4]
                    self._tok("choice_condition", line_0, c_s, start_col + ip[5], ip[1])
                    emit_expression_spans(self.tokens, line_0, ip[1], c_s)
        return _parse_choice(clean, idx, start_col=start_col, end_col=end_col)

    def _parse_target_directive(
        self,
        line: str,
        idx: int,
        start_col: int,
        end_col: int,
        prefix: str,
        kw_kind: str,
        target_kind: str,
        err_msg: str,
        cls: type[ParsedJump | ParsedCall],
    ) -> ParsedJump | ParsedCall:
        line_0 = idx - 1
        self._tok(kw_kind, line_0, start_col, start_col + len(prefix), prefix)
        target = line[len(prefix) :].strip()
        if not target:
            raise ParseError(err_msg, idx, start_col, end_col)
        t_s = start_col + line.find(target, len(prefix))
        self._tok(target_kind, line_0, t_s, t_s + len(target), target)
        return cls(target=sys.intern(target), line_number=idx, start_col=start_col, end_col=end_col)

    def _parse_text_marker(
        self,
        line: str,
        idx: int,
        start_col: int,
        end_col: int,
        marker: str,
        marker_kind: str,
        cls: type[ParsedAppend | ParsedFreshBox],
    ) -> ParsedAppend | ParsedFreshBox:
        line_0 = idx - 1
        self._tok(marker_kind, line_0, start_col, start_col + 1, marker)
        text_part = line[1:].strip()
        if self._collect_tokens and text_part:
            t_s = start_col + line.find(text_part, 1)
            self._tok("dialogue_text", line_0, t_s, t_s + len(text_part), text_part)
            emit_inline_text_spans(self.tokens, line_0, text_part, t_s)
        return cls(text=_unescape(text_part), line_number=idx, start_col=start_col, end_col=end_col)

    def _parse_prefixed(
        self, line: str, idx: int, start_col: int = 0, end_col: int = 0
    ) -> ParsedItem | None:
        line_0, collect = idx - 1, self._collect_tokens
        if line.startswith("##"):
            if collect:
                self._emit_label_tokens(line, line_0, start_col)
            return _parse_label(line, idx, start_col=start_col, end_col=end_col)
        if line.startswith(">>"):
            return self._parse_target_directive(
                line,
                idx,
                start_col,
                end_col,
                ">>",
                "call_keyword",
                "call_target",
                "Empty call target",
                ParsedCall,
            )
        if line.startswith("<<"):
            self._tok("return_keyword", line_0, start_col, start_col + 2, "<<")
            return ParsedReturn(idx, start_col, end_col)
        if line.startswith(">"):
            return self._parse_target_directive(
                line,
                idx,
                start_col,
                end_col,
                ">",
                "jump_keyword",
                "jump_target",
                "Empty jump target",
                ParsedJump,
            )
        if line.startswith("~"):
            self._tok("hook_marker", line_0, start_col, start_col + 1, "~")
            hook = line[1:].strip()
            if not hook:
                raise ParseError("Empty hook name", idx, start_col, end_col)
            if collect:
                emit_hook_spans(self.tokens, line_0, line, line.find(hook, 1))
                if start_col:
                    self._shift_recent_tokens_after(line_0, start_col)
            return ParsedHook(hook, idx, start_col, end_col)
        if line.startswith("-"):
            return self._parse_text_marker(
                line, idx, start_col, end_col, "-", "append_marker", ParsedAppend
            )
        if line.startswith("/"):
            return self._parse_text_marker(
                line, idx, start_col, end_col, "/", "fresh_box_marker", ParsedFreshBox
            )
        if line.startswith("$"):
            self._tok("variable_set_marker", line_0, start_col, start_col + 1, "$")
            if not (m := SET_PATTERN.match(line)):
                raise ParseError(
                    "Invalid variable syntax. Expected '$ target = expr' or '$ target += expr'",
                    idx,
                    start_col,
                    end_col,
                )
            t_c, op_c, e_c = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
            if collect:
                self._tok(
                    "variable",
                    line_0,
                    start_col + m.start(1),
                    start_col + m.end(1),
                    t_c,
                    {"role": "mutation"},
                )
                self._tok("set_op", line_0, start_col + m.start(2), start_col + m.end(2), op_c)
                e_s = start_col + m.start(3)
                self._tok("expr", line_0, e_s, start_col + m.end(3), e_c)
                emit_expression_spans(self.tokens, line_0, e_c, e_s)
            return ParsedSet(t_c, op_c, e_c, idx, start_col, end_col)
        if line.startswith("@"):
            directive = line.split(None, 1)[0]
            if directive == "@default":
                if not (m := DEFAULT_PATTERN.match(line)):
                    raise ParseError(
                        "Invalid @default syntax. Expected '@default name = expr'",
                        idx,
                        start_col,
                        end_col,
                    )
                vn, ec = m.group(1).strip(), m.group(2).strip()
                if collect:
                    self._tok("directive", line_0, start_col, start_col + 8, "@default")
                    self._tok(
                        "variable",
                        line_0,
                        start_col + m.start(1),
                        start_col + m.end(1),
                        vn,
                        {"role": "def", "is_definition": True, "default_value": ec},
                    )
                    e_s = start_col + m.start(2)
                    self._tok("expr", line_0, e_s, start_col + m.end(2), ec)
                    emit_expression_spans(self.tokens, line_0, ec, e_s)
                return ParsedDefault(vn, ec, idx, start_col, end_col)
            if directive == "@character":
                if not (m := CHARACTER_PATTERN.match(line)):
                    raise ParseError(
                        "Invalid @character definition. Expected '@character id \"Name\" key=value ...'",
                        idx,
                        start_col,
                        end_col,
                    )
                cid, nd, ns, rest = m.groups()
                cid_c, disp = cid.strip(), (nd or ns or cid).strip()
                if collect:
                    self._tok("directive", line_0, start_col, start_col + 10, "@character")
                    self._tok(
                        "character_id",
                        line_0,
                        start_col + m.start(1),
                        start_col + m.end(1),
                        cid_c,
                        {"name": nd or ns or "", "raw_attrs": rest or ""},
                    )
                    ng = 2 if nd is not None else (3 if ns is not None else None)
                    if ng is not None:
                        self._tok(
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
                                    self._tok("color_literal", line_0, vo, vo + len(v), v)
                attrs: list[tuple[str, str]] = []
                if rest:
                    try:
                        toks = shlex.split(rest)
                    except ValueError:
                        toks = rest.split()
                    for tok in toks:
                        if "=" in tok:
                            k, v = tok.split("=", 1)
                            attrs.append((k.strip(), v.strip().strip("\"'")))
                return ParsedCharacter(cid_c, disp, tuple(attrs), idx, start_col, end_col)
            if directive == "@input":
                if not (m := INPUT_PATTERN.match(line)):
                    raise ParseError(
                        'Invalid @input syntax. Expected \'@input var_name "Prompt" [default="..."] [max_length=32]\'',
                        idx,
                        start_col,
                        end_col,
                    )
                vn, prompt_text, rest = m.groups()
                default_val, max_len = "", 32
                if rest and rest.strip():
                    try:
                        toks = shlex.split(rest)
                    except ValueError:
                        toks = rest.split()
                    for tok in toks:
                        if "=" in tok:
                            k, _, v = tok.partition("=")
                            key, val = k.strip().lower(), v.strip().strip("\"'")
                            if key == "default":
                                default_val = val
                            elif key == "max_length":
                                try:
                                    max_len = max(1, int(val))
                                except ValueError:
                                    pass
                self._tok("directive", line_0, start_col, start_col + 6, "@input")
                self._tok(
                    "variable",
                    line_0,
                    start_col + m.start(1),
                    start_col + m.end(1),
                    vn.strip(),
                    {"role": "def", "is_definition": True, "default_value": repr(default_val)},
                )
                return ParsedInput(
                    vn.strip(), prompt_text, default_val, max_len, idx, start_col, end_col
                )
            if directive in ("@if", "@elif"):
                pat, cls = (
                    (IF_PATTERN, ParsedIf) if directive == "@if" else (ELIF_PATTERN, ParsedElif)
                )
                if not (m := pat.match(line)) or not m.group(1).strip():
                    raise ParseError(f"Empty {directive} expression", idx, start_col, end_col)
                ec = m.group(1).strip()
                self._tok("directive", line_0, start_col, start_col + len(directive), directive)
                if collect:
                    e_s = start_col + m.start(1)
                    self._tok("expr", line_0, e_s, start_col + m.end(1), ec)
                    emit_expression_spans(self.tokens, line_0, ec, e_s)
                return cls(expr_src=ec, line_number=idx, start_col=start_col, end_col=end_col)
            if directive in ("@else", "@end"):
                pat, cls = (
                    (ELSE_PATTERN, ParsedElse) if directive == "@else" else (END_PATTERN, ParsedEnd)
                )
                if not pat.match(line):
                    raise ParseError(
                        f"Invalid {directive} syntax. Expected '{directive}'",
                        idx,
                        start_col,
                        end_col,
                    )
                self._tok("directive", line_0, start_col, start_col + len(directive), directive)
                return cls(line_number=idx, start_col=start_col, end_col=end_col)
            if directive == "@include":
                if not (m := INCLUDE_PATTERN.match(line)):
                    raise ParseError(
                        "Invalid @include syntax. Expected '@include \"filename.es\"'",
                        idx,
                        start_col,
                        end_col,
                    )
                pg = 1 if m.group(1) is not None else 2
                ip = m.group(pg)
                self._tok("directive", line_0, start_col, start_col + 8, "@include")
                self._tok(
                    "include_path", line_0, start_col + m.start(pg), start_col + m.end(pg), ip
                )
                return ParsedInclude(ip.strip(), idx, start_col, end_col)
            self._tok("directive", line_0, start_col, start_col + len(line), line)
            raise ParseError(f"Unknown directive '{line.split()[0]}'", idx, start_col, end_col)
        return None

    def _iter_raw_lines(self, text: str) -> Iterator[tuple[int, str]]:
        start, text_len, find, idx = 0, len(text), text.find, 0
        while start < text_len:
            idx += 1
            end = find("\n", start)
            if end == -1:
                yield idx, text[start:]
                break
            yield (
                idx,
                text[start : end - 1] if end > start and text[end - 1] == "\r" else text[start:end],
            )
            start = end + 1

    def _shift_recent_tokens_after(self, line_0: int, col_offset: int) -> None:
        for i in range(len(self.tokens) - 1, -1, -1):
            tok = self.tokens[i]
            if tok.start_line != line_0 or tok.kind == "hook_marker":
                break
            self.tokens[i] = replace(
                tok, start_col=tok.start_col + col_offset, end_col=tok.end_col + col_offset
            )

    def _parse_inline_block(
        self, block: list[tuple[int, str]]
    ) -> tuple[tuple[ParsedItem, ...], list[ParsedError]]:
        first_line = block[0][0]
        base_indent = next((_leading_indent(r) for _, r in block if r.strip()), 0)
        stripped: list[str] = []
        col_deltas: dict[int, int] = {}
        for line_num, raw in block:
            if not raw.strip():
                stripped.append("")
                col_deltas[line_num - 1] = 0
                continue
            indent_len = len(raw) - len(raw.lstrip(" \t"))
            expanded = raw[:indent_len].expandtabs(4) + raw[indent_len:]
            sl = (
                expanded[base_indent:]
                if indent_len >= base_indent or len(raw[:indent_len].expandtabs(4)) >= base_indent
                else raw.lstrip()
            )
            stripped.append(sl)
            col_deltas[line_num - 1] = indent_len - (len(sl) - len(sl.lstrip(" \t")))

        sub = type(self)(recovery=self.recovery, collect_tokens=self._collect_tokens)
        nested = sub.parse("\n" * (first_line - 1) + "\n".join(stripped))
        if self._collect_tokens:
            for tok in sub.tokens:
                d = col_deltas.get(tok.start_line, base_indent)
                self.tokens.append(
                    replace(tok, start_col=tok.start_col + d, end_col=tok.end_col + d)
                )

        valid_items: list[ParsedItem] = []
        inline_errors: list[ParsedError] = []
        for item in nested:
            if isinstance(item, ParsedError):
                d = col_deltas.get(item.line_number - 1, base_indent)
                inline_errors.append(
                    replace(item, start_col=item.start_col + d, end_col=item.end_col + d)
                )
            elif isinstance(item, (ParsedLabel, ParsedDefault, ParsedCharacter)):
                d = col_deltas.get(item.line_number - 1, base_indent)
                msg = "Scene labels and preamble directives are not allowed inside an inline choice block"
                if self.recovery:
                    inline_errors.append(
                        ParsedError(
                            msg,
                            item.line_number,
                            start_col=item.start_col + d,
                            end_col=item.end_col + d,
                        )
                    )
                else:
                    raise ParseError(msg, item.line_number, item.start_col, item.end_col)
            else:
                valid_items.append(_adjust_span(item, base_indent, col_deltas))
        return tuple(valid_items), inline_errors

    def _parse(self, text: str) -> Iterator[ParsedItem]:
        self.tokens.clear()
        self._narration_buffer.clear()
        self._narration_line = self._narration_start_col = self._narration_end_col = 0
        self._choice_buffer.clear()
        self._choice_bodies.clear()
        line_iter = self._iter_raw_lines(text)
        pending: tuple[int, str] | None = None

        while True:
            if pending is not None:
                idx, raw_line = pending
                pending = None
            elif (nxt := next(line_iter, None)) is None:
                break
            else:
                idx, raw_line = nxt

            if not raw_line.strip():
                yield from self._flush_all()
                continue
            content_line, comment_col = strip_inline_comment(raw_line)
            if comment_col is not None:
                self._tok("comment", idx - 1, comment_col, len(raw_line), raw_line[comment_col:])
            clean = content_line.strip()
            if not clean:
                if not (comment_col is not None and self._choice_buffer):
                    yield from self._flush_all()
                continue

            start_col = len(content_line) - len(content_line.lstrip(" \t"))
            end_col, c0 = start_col + len(clean), clean[0]
            if c0 != "?" and self._choice_buffer:
                try:
                    yield from self._flush_choices()
                except ParseError as pe:
                    if not self.recovery:
                        raise
                    yield ParsedError(
                        str(pe),
                        pe.line_number,
                        clean,
                        getattr(pe, "start_col", start_col),
                        getattr(pe, "end_col", end_col),
                    )

            try:
                if c0 == "?":
                    if self._narration_buffer:
                        yield from self._flush_narration()
                    opt = self._build_choice(clean, idx, start_col=start_col, end_col=end_col)
                    c_indent = _leading_indent(raw_line)
                    block: list[tuple[int, str]] = []
                    leading_blanks: list[tuple[int, str]] = []
                    while (nxt := next(line_iter, None)) is not None:
                        nidx, nraw = nxt
                        if not nraw.strip():
                            (block if block else leading_blanks).append((nidx, nraw))
                        elif _leading_indent(nraw) > c_indent:
                            if leading_blanks:
                                block.extend(leading_blanks)
                                leading_blanks.clear()
                            block.append((nidx, nraw))
                        else:
                            pending = (nidx, nraw)
                            break
                    had_trailing = False
                    while block and not block[-1][1].strip():
                        block.pop()
                        had_trailing = True
                    if block:
                        if opt.target is not None:
                            raise ParseError(
                                f"Choice option '{opt.text}' cannot combine a '(target)' with an indented block",
                                opt.line_number,
                                opt.start_col,
                                opt.end_col,
                            )
                        body_items, inline_errors = self._parse_inline_block(block)
                        self._choice_buffer.append(opt)
                        self._choice_bodies.append(list(body_items))
                        if inline_errors:
                            yield from inline_errors
                        if had_trailing:
                            yield from self._flush_choices()
                    else:
                        if opt.target is None:
                            raise ParseError(
                                f"Invalid choice syntax: option '{opt.text}' needs a '(target)' or an indented block",
                                opt.line_number,
                                opt.start_col,
                                opt.end_col,
                            )
                        self._choice_buffer.append(opt)
                        self._choice_bodies.append([])
                        if leading_blanks:
                            yield from self._flush_choices()
                    continue

                if (
                    c0 in "#><~-/$@"
                    and (
                        item := self._parse_prefixed(
                            clean, idx, start_col=start_col, end_col=end_col
                        )
                    )
                    is not None
                ):
                    if self._narration_buffer:
                        yield from self._flush_narration()
                    yield item
                    continue

                if ":" in clean and (m := SPEAKER_PATTERN.match(clean)):
                    speaker, emotion, raw_text = m.groups()
                    if self._narration_buffer:
                        yield from self._flush_narration()
                    if self._collect_tokens:
                        line_0 = idx - 1
                        s_s, s_e = start_col + m.start(1), start_col + m.end(1)
                        self._tok("speaker", line_0, s_s, s_e, speaker)
                        after_sp = s_e
                        if emotion:
                            e_s, e_e = start_col + m.start(2), start_col + m.end(2)
                            self._tok(
                                "emotion", line_0, e_s, e_e, emotion, {"character": speaker.lower()}
                            )
                            after_sp = e_e
                        if (colon_idx := content_line.find(":", after_sp)) != -1:
                            self._tok("colon", line_0, colon_idx, colon_idx + 1, ":")
                            if raw_text:
                                t_s = start_col + m.start(3)
                                self._tok(
                                    "dialogue_text", line_0, t_s, t_s + len(raw_text), raw_text
                                )
                                emit_inline_text_spans(self.tokens, line_0, raw_text, t_s)
                    yield _parse_dialogue(
                        speaker.strip(),
                        (raw_text or "").strip(),
                        emotion,
                        idx,
                        start_col=start_col,
                        end_col=end_col,
                    )
                    continue

                if self._collect_tokens:
                    self._tok("dialogue_text", idx - 1, start_col, start_col + len(clean), clean)
                    emit_inline_text_spans(self.tokens, idx - 1, clean, start_col)
                if not self._narration_buffer:
                    self._narration_line, self._narration_start_col = idx, start_col
                self._narration_end_col = end_col
                self._narration_buffer.append(clean)
            except ParseError as pe:
                if not self.recovery:
                    raise
                logger.debug("Recovered parse error at line %d: %s", pe.line_number, pe)
                yield ParsedError(
                    str(pe),
                    pe.line_number,
                    clean,
                    getattr(pe, "start_col", start_col),
                    getattr(pe, "end_col", end_col),
                )

        try:
            yield from self._flush_all()
        except ParseError as pe:
            if not self.recovery:
                raise
            yield ParsedError(
                str(pe),
                pe.line_number,
                start_col=getattr(pe, "start_col", 0),
                end_col=getattr(pe, "end_col", 0),
            )

    def parse(self, text: str) -> list[ParsedItem]:
        return list(self._parse(text))

    def parse_iter(self, text: str) -> Iterator[ParsedItem]:
        return self._parse(text)


def parse(text: str, *, recovery: bool = False) -> list[ParsedItem]:
    return ScreenplayParser(recovery=recovery).parse(text)


def parse_iter(text: str, *, recovery: bool = False) -> Iterator[ParsedItem]:
    return ScreenplayParser(recovery=recovery).parse_iter(text)


def parse_with_tokens(text: str, *, recovery: bool = False) -> ParseResult:
    parser = ScreenplayParser(recovery=recovery, collect_tokens=True)
    return ParseResult(items=parser.parse(text), spans=list(parser.tokens))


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
    "SET_PATTERN",
    "SPEAKER_PATTERN",
    "ParseResult",
    "ScreenplayParser",
    "TokenSpan",
    "parse",
    "parse_iter",
    "parse_with_tokens",
    "slugify",
]
