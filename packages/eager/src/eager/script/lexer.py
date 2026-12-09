"""Two-phase indentation-aware lexer for Eager-Script screenplays."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

__all__ = ["LexToken", "ScreenplayLexer", "TokenKind", "lex", "strip_inline_comment"]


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


class TokenKind(str, Enum):
    """Concrete token kinds emitted by :class:`ScreenplayLexer`."""

    INDENT = "INDENT"
    DEDENT = "DEDENT"
    BLANK = "BLANK"
    COMMENT = "COMMENT"
    LINE = "LINE"
    ERROR = "ERROR"
    EOF = "EOF"


@dataclass(frozen=True, slots=True)
class LexToken:
    """A single lexical token with exact 1-based line and 0-based column spans."""

    kind: TokenKind
    line_number: int
    start_col: int
    end_col: int
    text: str
    indent: int = 0
    content_line: str = ""
    comment: str | None = None
    comment_col: int | None = None
    raw_len: int = 0
    error_code: str = ""


class ScreenplayLexer:
    """Produces a flat stream of :class:`LexToken` objects with INDENT/DEDENT tokens."""

    def lex(self, text: str) -> list[LexToken]:
        tokens: list[LexToken] = []
        indent_stack: list[int] = [0]
        last_line = 0

        for idx, raw_line in enumerate(text.splitlines(), start=1):
            last_line = idx
            raw_len = len(raw_line)
            if not raw_line.strip():
                tokens.append(
                    LexToken(
                        TokenKind.BLANK,
                        idx,
                        0,
                        raw_len,
                        "",
                        indent_stack[-1],
                        raw_len=raw_len,
                    )
                )
                continue

            content_line, comment_col = strip_inline_comment(raw_line)
            comment_str = raw_line[comment_col:] if comment_col is not None else None
            clean = content_line.strip()
            if not clean:
                tokens.append(
                    LexToken(
                        TokenKind.COMMENT,
                        idx,
                        comment_col if comment_col is not None else 0,
                        raw_len,
                        comment_str or "",
                        indent_stack[-1],
                        comment=comment_str,
                        comment_col=comment_col,
                        raw_len=raw_len,
                    )
                )
                continue

            start_col = len(content_line) - len(content_line.lstrip(" \t"))
            indent = len(content_line[:start_col].expandtabs(4))
            end_col = start_col + len(clean)

            if indent > indent_stack[-1]:
                indent_stack.append(indent)
                tokens.append(LexToken(TokenKind.INDENT, idx, 0, start_col, "", indent))
            else:
                while indent < indent_stack[-1]:
                    indent_stack.pop()
                    tokens.append(
                        LexToken(TokenKind.DEDENT, idx, 0, start_col, "", indent_stack[-1])
                    )
                if indent != indent_stack[-1]:
                    expected = indent_stack[-1]
                    tokens.append(
                        LexToken(
                            TokenKind.ERROR,
                            idx,
                            0,
                            end_col,
                            f"E_UNALIGNED_DEDENT: Unaligned dedent to column {indent} (expected indent {expected})",
                            indent,
                            content_line=content_line,
                            raw_len=raw_len,
                            error_code="E_UNALIGNED_DEDENT",
                        )
                    )

            tokens.append(
                LexToken(
                    TokenKind.LINE,
                    idx,
                    start_col,
                    end_col,
                    clean,
                    indent,
                    content_line=content_line,
                    comment=comment_str,
                    comment_col=comment_col,
                    raw_len=raw_len,
                )
            )

        eof_line = max(1, last_line)
        while len(indent_stack) > 1:
            indent_stack.pop()
            tokens.append(LexToken(TokenKind.DEDENT, eof_line, 0, 0, "", indent_stack[-1]))
        tokens.append(LexToken(TokenKind.EOF, eof_line, 0, 0, "", 0))
        return tokens


def lex(text: str) -> list[LexToken]:
    """Tokenize *text* into a list of :class:`LexToken` objects."""
    return ScreenplayLexer().lex(text)
