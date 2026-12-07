"""Unit tests for semantic tokens and folding ranges."""

from __future__ import annotations

from eager_script_lsp.features import (
    compute_folding_ranges,
    compute_semantic_tokens,
)
from eager_script_lsp.workspace import ScriptDocument


def test_folding_ranges_scenes_if_and_choices() -> None:
    text = """\
## Intro --- intro
@if score > 0
    Narrator: High
@end
? "Go left"
    Narrator: You went left.
    ? "Open door"
        Narrator: Inside.
? "Go right"
    Narrator: You went right.
"""
    doc = ScriptDocument("file:///choices.es", text)
    ranges = compute_folding_ranges(doc)
    spans = {(r.start_line, r.end_line) for r in ranges}
    # Scene + @if/@end + outer choice 1 + inner choice + outer choice 2
    assert (0, 9) in spans
    assert (1, 3) in spans
    assert (4, 7) in spans
    assert (6, 7) in spans
    assert (8, 9) in spans


def test_two_space_indented_choice_folding() -> None:
    text = "## Start --- start\n? Option A\n  Alice: Line 1\n  Alice: Line 2\nAlice: After\n"
    doc = ScriptDocument("file:///main.es", text)
    folds = compute_folding_ranges(doc)
    assert any(f.start_line == 1 and f.end_line == 3 for f in folds)


def test_folding_ranges_ast_elif_nested_and_multi_scene() -> None:
    """AST-driven folding handles multiple scenes, @if/@elif/@else, nested choices, and comments."""
    text = """\
## Scene 1 --- s1
@if flag == 1
    ? "Inside if"
        @if nested
            Narrator: Deep
        @end
@elif flag == 2
    Narrator: Branch two
@else
    Narrator: "## Not a label"
@end
? "Target only" (s2)
## Scene 2 --- s2
# ? "Commented choice"
Narrator: End
"""
    doc = ScriptDocument("file:///ast_fold.es", text)
    spans = {(r.start_line, r.end_line) for r in compute_folding_ranges(doc)}
    # Scene 1 (0..11) and Scene 2 (12..14)
    assert (0, 11) in spans
    assert (12, 14) in spans
    # Outer @if..@end (1..10), @elif branch (6..7), inline choice (2..5), nested @if..@end (3..5)
    assert (1, 10) in spans
    assert (6, 7) in spans
    assert (2, 5) in spans
    assert (3, 5) in spans
    # Target-only choice (11) and commented choice (13) must not fold
    assert not any(s == 11 or s == 13 for s, _ in spans)


def test_folding_ranges_unclosed_if_block() -> None:
    text = "## S1 --- s1\n@if score > 0\n    Narrator: Inside\n"
    doc = ScriptDocument("file:///unclosed.es", text)
    spans = {(r.start_line, r.end_line) for r in compute_folding_ranges(doc)}
    assert (0, 2) in spans
    assert (1, 2) in spans


def test_semantic_tokens_no_overlap() -> None:
    text = """## Implicit Title
Narrator: Hello {voice:audio/clip.ogg} world!
~ bg classroom_day
Hoshiko (smile): Hi!
> other
"""
    doc = ScriptDocument("file:///test.es", text)
    tokens = compute_semantic_tokens(doc)
    assert len(tokens.data) > 0
    assert len(tokens.data) % 5 == 0

    current_line = 0
    current_col = 0
    for i in range(0, len(tokens.data), 5):
        delta_line = tokens.data[i]
        delta_col = tokens.data[i + 1]
        length = tokens.data[i + 2]

        if delta_line > 0:
            current_line += delta_line
            current_col = delta_col
        else:
            assert delta_col >= 0
            current_col += delta_col

        assert length > 0
        current_col += length
