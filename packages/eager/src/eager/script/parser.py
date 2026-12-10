"""Screenplay DSL parser for Eager-Script."""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Iterator
from dataclasses import replace
from typing import Literal, cast

from eager.core.hooks import HookArgs, parse_hook_invocation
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
    ParsedRollback,
    ParsedSet,
    ParseError,
    build_ast_tree,
)
from eager.script.lexer import LexToken, TokenKind, lex
from eager.script.tokens import (
    CHARACTER_PATTERN,
    CHOICE_INLINE_PATTERN,
    CHOICE_PATTERN,
    DEFAULT_PATTERN,
    ELIF_PATTERN,
    ELSE_PATTERN,
    END_PATTERN,
    IF_PATTERN,
    INCLUDE_PATTERN,
    INPUT_PATTERN,
    ROLLBACK_PATTERN,
    SET_PATTERN,
    SPEAKER_PATTERN,
    ParseResult,
    TokenSpan,
    collect_tokens,
    parse_input_options,
    slugify,
    split_choice_meta,
    split_inline_choice,
    split_kv_tokens,
)

logger = logging.getLogger(__name__)

_UNESCAPE_PATTERN = re.compile(r"\\([#:?\->\/~\\<@\$])")
_TOP_ANCHOR_PREFIXES = (
    "##",
    "?",
    "@if",
    "@elif",
    "@else",
    "@end",
    "@character",
    "@default",
    "@input",
    "@include",
    "@rollback",
)
_PARTIAL_SET_RE = re.compile(
    r"^\$\s*([A-Za-z_][A-Za-z0-9_\.]*)(?:\s*(\+=|-=|\*=|/=|%=|=))?"
)
_PARTIAL_DEFAULT_RE = re.compile(r"^@default\s+([A-Za-z_][A-Za-z0-9_]*)")
_PARTIAL_INCLUDE_RE = re.compile(r'^@include\s+["\']([^"\']*)')
_PARTIAL_SPEAKER_EMPTY_EMOTION_RE = re.compile(
    r"^([A-Za-z_][A-Za-z0-9_\s\.\-\'\"]*?)\s*\(\s*\):(?:\s+(.*)|\s*)$"
)


def _synchronize(
    tokens: list[LexToken], pos: int, *, is_inline: bool, indent_depth: int = 0
) -> int:
    """Advance *pos* to the next unambiguous structural anchor without consuming it."""
    n = len(tokens)
    while pos < n:
        tok = tokens[pos]
        if tok.kind == TokenKind.EOF:
            break
        if is_inline:
            if tok.kind == TokenKind.DEDENT and indent_depth == 0:
                break
            if tok.kind == TokenKind.LINE and tok.indent == 0 and tok.text.startswith("##"):
                break
        elif tok.kind == TokenKind.LINE and tok.indent == 0 and tok.text.startswith(_TOP_ANCHOR_PREFIXES):
            break
        pos += 1
    return pos


def _parse_prefixed_partial(
    line: str, idx: int, start_col: int = 0, end_col: int = 0
) -> ParsedItem | None:
    """Build a guarded partial AST node for incomplete prefixed statements in recovery mode."""
    if line.startswith("##"):
        return None
    if line.startswith(">>"):
        return ParsedCall(target="", line_number=idx, start_col=start_col, end_col=end_col)
    if line.startswith(">"):
        return ParsedJump(target="", line_number=idx, start_col=start_col, end_col=end_col)
    if line.startswith("~"):
        return ParsedHook("", idx, start_col, end_col, command="", parsed_args=HookArgs())
    if line.startswith("$"):
        if m := _PARTIAL_SET_RE.match(line):
            return ParsedSet(m.group(1), m.group(2) or "=", "", idx, start_col, end_col)
        return None
    if line.startswith("@"):
        directive = line.split(None, 1)[0]
        if directive == "@if":
            return ParsedIf(expr_src="", line_number=idx, start_col=start_col, end_col=end_col)
        if directive == "@elif":
            return ParsedElif(expr_src="", line_number=idx, start_col=start_col, end_col=end_col)
        if directive == "@default" and (m := _PARTIAL_DEFAULT_RE.match(line)):
            return ParsedDefault(m.group(1), "", idx, start_col, end_col)
        if directive == "@include" and (m := _PARTIAL_INCLUDE_RE.match(line)):
            return ParsedInclude(m.group(1).strip(), idx, start_col, end_col)
    return None


def _unescape(text: str) -> str:
    return text if "\\" not in text else _UNESCAPE_PATTERN.sub(r"\1", text)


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


def _parse_choice_meta(
    line: str, line_number: int, start_col: int, end_col: int
) -> tuple[str, float | None, int]:
    core_line, meta_str = split_choice_meta(line)
    if meta_str is None:
        return core_line, None, 0
    timeout, default_index = None, 0
    for token in meta_str.split():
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
        inline_parts = split_inline_choice(core_line)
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


def _parse_directive(line: str, idx: int, start_col: int, end_col: int) -> ParsedItem:
    directive = line.split(None, 1)[0]
    if directive == "@default":
        if not (m := DEFAULT_PATTERN.match(line)):
            raise ParseError(
                "Invalid @default syntax. Expected '@default name = expr'", idx, start_col, end_col
            )
        return ParsedDefault(m.group(1).strip(), m.group(2).strip(), idx, start_col, end_col)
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
        return ParsedCharacter(
            cid_c, disp, tuple(split_kv_tokens(rest)), idx, start_col, end_col
        )
    if directive == "@input":
        if not (m := INPUT_PATTERN.match(line)):
            raise ParseError(
                'Invalid @input syntax. Expected \'@input var_name "Prompt" [default="..."] [max_length=32]\'',
                idx,
                start_col,
                end_col,
            )
        vn, prompt_text, rest = m.groups()
        default_val, max_len = parse_input_options(rest)
        return ParsedInput(vn.strip(), prompt_text, default_val, max_len, idx, start_col, end_col)
    if directive in ("@if", "@elif"):
        pat, cls = (IF_PATTERN, ParsedIf) if directive == "@if" else (ELIF_PATTERN, ParsedElif)
        if not (m := pat.match(line)) or not m.group(1).strip():
            raise ParseError(f"Empty {directive} expression", idx, start_col, end_col)
        return cls(expr_src=m.group(1).strip(), line_number=idx, start_col=start_col, end_col=end_col)
    if directive in ("@else", "@end"):
        pat, cls = (ELSE_PATTERN, ParsedElse) if directive == "@else" else (END_PATTERN, ParsedEnd)
        if not pat.match(line):
            raise ParseError(
                f"Invalid {directive} syntax. Expected '{directive}'", idx, start_col, end_col
            )
        return cls(line_number=idx, start_col=start_col, end_col=end_col)
    if directive == "@include":
        if not (m := INCLUDE_PATTERN.match(line)):
            raise ParseError(
                "Invalid @include syntax. Expected '@include \"filename.es\"'",
                idx,
                start_col,
                end_col,
            )
        ip = m.group(1) if m.group(1) is not None else m.group(2)
        return ParsedInclude(ip.strip(), idx, start_col, end_col)
    if directive == "@rollback":
        if not (m := ROLLBACK_PATTERN.match(line)):
            raise ParseError(
                "Invalid @rollback syntax. Expected '@rollback block' or '@rollback fix'",
                idx,
                start_col,
                end_col,
            )
        return ParsedRollback(cast(Literal["block", "fix"], m.group(1)), idx, start_col, end_col)
    raise ParseError(f"Unknown directive '{directive}'", idx, start_col, end_col)


def _parse_prefixed(line: str, idx: int, start_col: int = 0, end_col: int = 0) -> ParsedItem | None:
    if line.startswith("##"):
        return _parse_label(line, idx, start_col=start_col, end_col=end_col)
    if line.startswith(">>"):
        target = line[2:].strip()
        if not target:
            raise ParseError("Empty call target", idx, start_col, end_col)
        return ParsedCall(target=sys.intern(target), line_number=idx, start_col=start_col, end_col=end_col)
    if line.startswith("<<"):
        return ParsedReturn(idx, start_col, end_col)
    if line.startswith(">"):
        target = line[1:].strip()
        if not target:
            raise ParseError("Empty jump target", idx, start_col, end_col)
        return ParsedJump(target=sys.intern(target), line_number=idx, start_col=start_col, end_col=end_col)
    if line.startswith("~"):
        hook = line[1:].strip()
        if not hook:
            raise ParseError("Empty hook name", idx, start_col, end_col)
        cmd, parsed_args = parse_hook_invocation(hook)
        return ParsedHook(hook, idx, start_col, end_col, command=cmd, parsed_args=parsed_args)
    if line.startswith("-"):
        return ParsedAppend(
            text=_unescape(line[1:].strip()), line_number=idx, start_col=start_col, end_col=end_col
        )
    if line.startswith("/"):
        return ParsedFreshBox(
            text=_unescape(line[1:].strip()), line_number=idx, start_col=start_col, end_col=end_col
        )
    if line.startswith("$"):
        if not (m := SET_PATTERN.match(line)):
            raise ParseError(
                "Invalid variable syntax. Expected '$ target = expr' or '$ target += expr'",
                idx,
                start_col,
                end_col,
            )
        return ParsedSet(
            m.group(1).strip(), m.group(2).strip(), m.group(3).strip(), idx, start_col, end_col
        )
    if line.startswith("@"):
        return _parse_directive(line, idx, start_col, end_col)
    return None


class ScreenplayParser:
    """Parses Eager-Script screenplay text into a sequence of parsed AST items."""

    def __init__(self, *, recovery: bool = False) -> None:
        self.recovery = recovery

    def _parse_stream(
        self, tokens: list[LexToken], pos: int, *, is_inline: bool
    ) -> tuple[list[ParsedItem], int]:
        items: list[ParsedItem] = []
        nar_buf: list[str] = []
        nar_line = nar_start = nar_end = 0
        choice_buf: list[ParsedChoiceOption] = []
        choice_bodies: list[list[ParsedItem]] = []

        def _flush_narration() -> None:
            if nar_buf:
                items.append(
                    ParsedNarration(
                        text=_unescape(" ".join(nar_buf)),
                        line_number=nar_line,
                        start_col=nar_start,
                        end_col=nar_end,
                    )
                )
                nar_buf.clear()

        def _flush_choices() -> None:
            if not choice_buf:
                return
            first, to, d_idx = choice_buf[0], None, 0
            for o in choice_buf:
                if o.timeout is not None and to is None:
                    to, d_idx = o.timeout, o.default_index
                    break
            opts = tuple(
                replace(o, body=tuple(b)) if b else o for o, b in zip(choice_buf, choice_bodies)
            )
            items.append(
                ParsedChoiceSet(
                    options=opts,
                    line_number=first.line_number,
                    timeout=to,
                    default_index=d_idx,
                    start_col=first.start_col,
                    end_col=choice_buf[-1].end_col,
                )
            )
            choice_buf.clear()
            choice_bodies.clear()

        def _flush_all() -> None:
            _flush_narration()
            _flush_choices()

        indent_depth = 0
        n = len(tokens)
        while pos < n:
            tok = tokens[pos]
            if tok.kind == TokenKind.EOF:
                _flush_all()
                break
            if tok.kind == TokenKind.ERROR:
                if not self.recovery:
                    raise ParseError(tok.text, tok.line_number, tok.start_col, tok.end_col)
                _flush_all()
                items.append(
                    ParsedError(
                        tok.text,
                        tok.line_number,
                        tok.content_line.strip() or tok.text,
                        tok.start_col,
                        tok.end_col,
                    )
                )
                pos += 1
                if (
                    pos < n
                    and tokens[pos].kind == TokenKind.LINE
                    and tokens[pos].line_number == tok.line_number
                ):
                    pos += 1
                pos = _synchronize(
                    tokens, pos, is_inline=is_inline, indent_depth=indent_depth
                )
                continue
            if tok.kind == TokenKind.DEDENT:
                pos += 1
                if indent_depth > 0:
                    indent_depth -= 1
                    continue
                _flush_all()
                if is_inline:
                    break
                continue
            if tok.kind == TokenKind.INDENT:
                if is_inline:
                    indent_depth += 1
                pos += 1
                continue
            if tok.kind == TokenKind.BLANK:
                _flush_all()
                pos += 1
                continue
            if tok.kind == TokenKind.COMMENT:
                if not choice_buf:
                    _flush_all()
                pos += 1
                continue

            clean, idx, start_col, end_col = tok.text, tok.line_number, tok.start_col, tok.end_col
            c0 = clean[0]
            if c0 != "?" and choice_buf:
                try:
                    _flush_choices()
                except ParseError as pe:
                    if not self.recovery:
                        raise
                    items.append(
                        ParsedError(
                            str(pe),
                            pe.line_number,
                            clean,
                            getattr(pe, "start_col", start_col),
                            getattr(pe, "end_col", end_col),
                        )
                    )

            try:
                if c0 == "?":
                    _flush_narration()
                    try:
                        opt = _parse_choice(clean, idx, start_col=start_col, end_col=end_col)
                    except ParseError as pe:
                        if not self.recovery:
                            raise
                        items.append(
                            ParsedError(
                                str(pe),
                                pe.line_number,
                                clean,
                                getattr(pe, "start_col", start_col),
                                getattr(pe, "end_col", end_col),
                            )
                        )
                        opt = ParsedChoiceOption(
                            "",
                            None,
                            idx,
                            start_col=start_col,
                            end_col=end_col,
                        )
                    pos += 1
                    look = pos
                    had_blank = False
                    while look < n and tokens[look].kind in (TokenKind.BLANK, TokenKind.COMMENT):
                        if tokens[look].kind == TokenKind.BLANK:
                            had_blank = True
                        look += 1
                    if look < n and tokens[look].kind == TokenKind.INDENT:
                        if opt.target is not None:
                            raise ParseError(
                                f"Choice option '{opt.text}' cannot combine a '(target)' with an indented block",
                                opt.line_number,
                                opt.start_col,
                                opt.end_col,
                            )
                        pos = look + 1  # consume intervening blanks/comments and INDENT
                        body_raw, pos = self._parse_stream(tokens, pos, is_inline=True)
                        valid_body: list[ParsedItem] = []
                        inline_errors: list[ParsedError] = []
                        for sub_item in body_raw:
                            if isinstance(sub_item, ParsedError):
                                inline_errors.append(sub_item)
                            elif isinstance(sub_item, (ParsedLabel, ParsedDefault, ParsedCharacter)):
                                msg = "Scene labels and preamble directives are not allowed inside an inline choice block"
                                if self.recovery:
                                    inline_errors.append(
                                        ParsedError(
                                            msg,
                                            sub_item.line_number,
                                            start_col=sub_item.start_col,
                                            end_col=sub_item.end_col,
                                        )
                                    )
                                else:
                                    raise ParseError(
                                        msg,
                                        sub_item.line_number,
                                        sub_item.start_col,
                                        sub_item.end_col,
                                    )
                            else:
                                valid_body.append(sub_item)
                        choice_buf.append(opt)
                        choice_bodies.append(valid_body)
                        items.extend(inline_errors)
                        if (
                            pos > 1
                            and tokens[pos - 1].kind == TokenKind.DEDENT
                            and tokens[pos - 2].kind == TokenKind.BLANK
                        ):
                            _flush_choices()
                    else:
                        if opt.target is None:
                            if not self.recovery:
                                raise ParseError(
                                    f"Invalid choice syntax: option '{opt.text}' needs a '(target)' or an indented block",
                                    opt.line_number,
                                    opt.start_col,
                                    opt.end_col,
                                )
                            if opt.text:
                                items.append(
                                    ParsedError(
                                        f"Invalid choice syntax: option '{opt.text}' needs a '(target)' or an indented block",
                                        opt.line_number,
                                        clean,
                                        opt.start_col,
                                        opt.end_col,
                                    )
                                )
                        choice_buf.append(opt)
                        choice_bodies.append([])
                        if had_blank:
                            _flush_choices()
                    continue

                if c0 in "#><~-/$@":
                    try:
                        item = _parse_prefixed(clean, idx, start_col=start_col, end_col=end_col)
                    except ParseError as pe:
                        if not self.recovery:
                            raise
                        items.append(
                            ParsedError(
                                str(pe),
                                pe.line_number,
                                clean,
                                getattr(pe, "start_col", start_col),
                                getattr(pe, "end_col", end_col),
                            )
                        )
                        if (
                            partial := _parse_prefixed_partial(
                                clean, idx, start_col=start_col, end_col=end_col
                            )
                        ) is not None:
                            _flush_narration()
                            items.append(partial)
                        pos += 1
                        continue
                    if item is not None:
                        _flush_narration()
                        items.append(item)
                        pos += 1
                        continue

                if ":" in clean and (m := SPEAKER_PATTERN.match(clean)):
                    speaker, emotion, raw_text = m.groups()
                    _flush_narration()
                    items.append(
                        _parse_dialogue(
                            speaker.strip(),
                            (raw_text or "").strip(),
                            emotion,
                            idx,
                            start_col=start_col,
                            end_col=end_col,
                        )
                    )
                    pos += 1
                    continue

                if (
                    self.recovery
                    and ":" in clean
                    and (m_empty := _PARTIAL_SPEAKER_EMPTY_EMOTION_RE.match(clean))
                ):
                    speaker_raw, raw_text = m_empty.groups()
                    _flush_narration()
                    items.append(
                        _parse_dialogue(
                            speaker_raw.strip(),
                            (raw_text or "").strip(),
                            None,
                            idx,
                            start_col=start_col,
                            end_col=end_col,
                        )
                    )
                    pos += 1
                    continue

                if not nar_buf:
                    nar_line, nar_start = idx, start_col
                nar_end = end_col
                nar_buf.append(clean)
            except ParseError as pe:
                if not self.recovery:
                    raise
                logger.debug("Recovered parse error at line %d: %s", pe.line_number, pe)
                items.append(
                    ParsedError(
                        str(pe),
                        pe.line_number,
                        clean,
                        getattr(pe, "start_col", start_col),
                        getattr(pe, "end_col", end_col),
                    )
                )
            pos += 1

        try:
            _flush_all()
        except ParseError as pe:
            if not self.recovery:
                raise
            items.append(
                ParsedError(
                    str(pe),
                    pe.line_number,
                    start_col=getattr(pe, "start_col", 0),
                    end_col=getattr(pe, "end_col", 0),
                )
            )
        return items, pos

    def parse(self, text: str) -> list[ParsedItem]:
        items, _ = self._parse_stream(lex(text), 0, is_inline=False)
        return list(build_ast_tree(items))

    def parse_iter(self, text: str) -> Iterator[ParsedItem]:
        """Return an iterator over the parsed items for *text*.

        Note: this is eager, not streaming/incremental. The whole input is
        lexed and parsed and ``build_ast_tree`` is folded over it before the
        first item is yielded; the returned iterator simply walks the
        resulting list. Equivalent to ``iter(self.parse(text))``.
        """
        return iter(self.parse(text))

    def parse_with_tokens(self, text: str) -> ParseResult:
        tokens = lex(text)
        items, _ = self._parse_stream(tokens, 0, is_inline=False)
        ast_items = list(build_ast_tree(items))
        return ParseResult(items=ast_items, spans=collect_tokens(text, lex_tokens=tokens))


def parse(text: str, *, recovery: bool = False) -> list[ParsedItem]:
    return ScreenplayParser(recovery=recovery).parse(text)


def parse_iter(text: str, *, recovery: bool = False) -> Iterator[ParsedItem]:
    """Return an iterator over the parsed items for *text*.

    Note: this is eager, not streaming/incremental. The whole input is
    parsed (including ``build_ast_tree``) before the first item is yielded;
    see :meth:`ScreenplayParser.parse_iter`.
    """
    return ScreenplayParser(recovery=recovery).parse_iter(text)


def parse_with_tokens(text: str, *, recovery: bool = False) -> ParseResult:
    return ScreenplayParser(recovery=recovery).parse_with_tokens(text)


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
    "ParseError",
    "ParseResult",
    "ScreenplayParser",
    "TokenSpan",
    "parse",
    "parse_iter",
    "parse_with_tokens",
    "slugify",
]
