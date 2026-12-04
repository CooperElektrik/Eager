"""Unit tests for the two-phase indentation-aware ScreenplayLexer."""

from __future__ import annotations

from eager.script.lexer import TokenKind, lex


def test_lexer_emits_indent_dedent_and_exact_spans() -> None:
    src = (
        "## Start --- start\n"
        "? Outer\n"
        "    Narrator: Inside # inline comment\n"
        "\t? Inner\n"
        "\t    > end\n"
        "\n"
        "Narrator: After\n"
    )
    tokens = lex(src)
    kinds = [t.kind for t in tokens]
    assert kinds == [
        TokenKind.LINE,
        TokenKind.LINE,
        TokenKind.INDENT,
        TokenKind.LINE,
        TokenKind.LINE,
        TokenKind.INDENT,
        TokenKind.LINE,
        TokenKind.BLANK,
        TokenKind.DEDENT,
        TokenKind.DEDENT,
        TokenKind.LINE,
        TokenKind.EOF,
    ]
    narr_tok = tokens[3]
    assert narr_tok.line_number == 3
    assert narr_tok.start_col == 4
    assert narr_tok.text == "Narrator: Inside"
    assert narr_tok.comment == "# inline comment"
