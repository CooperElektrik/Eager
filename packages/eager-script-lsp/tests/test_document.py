"""Unit tests for resilient document scanner, empty/comment edge cases, and column span tracking."""

from __future__ import annotations

from lsprotocol.types import Position

from eager_script_lsp.features import (
    compute_completions,
    compute_definition,
    compute_diagnostics,
    compute_document_symbols,
    compute_hover,
    compute_references,
)
from eager_script_lsp.workspace import ScriptDocument, WorkspaceIndex


def test_scan_valid_document() -> None:
    text = """## Prologue --- prologue
Narrator: Hello world!
~ bg classroom_day with crossfade duration=1.0
~ show hoshiko smile at center
Hoshiko (smile): Are you ready, [player_name]?
? Yes, let's go! (journey_start) if visited('prologue')
> journey_start
"""
    doc = ScriptDocument("file:///test.es", text)
    assert len(doc.syntax_errors) == 0
    assert len(doc.ast_items) > 0
    assert doc.scene_graph is not None
    assert "prologue" in doc.scene_graph.nodes

    tok = doc.get_token_at(0, 5)
    assert tok is not None and tok.kind == "label_title" and tok.value == "Prologue"

    label_id_tok = doc.get_token_at(0, 18)
    assert (
        label_id_tok is not None
        and label_id_tok.kind == "label_id"
        and label_id_tok.value == "prologue"
    )

    hook_name_tok = doc.get_token_at(2, 3)
    assert (
        hook_name_tok is not None
        and hook_name_tok.kind == "hook_name"
        and hook_name_tok.value == "bg"
    )

    speaker_tok = doc.get_token_at(4, 2)
    assert (
        speaker_tok is not None and speaker_tok.kind == "speaker" and speaker_tok.value == "Hoshiko"
    )

    emotion_tok = doc.get_token_at(4, 10)
    assert (
        emotion_tok is not None and emotion_tok.kind == "emotion" and emotion_tok.value == "smile"
    )

    var_tok = doc.get_token_at(4, 35)
    assert var_tok is not None and var_tok.kind == "variable" and var_tok.value == "player_name"

    target_tok = doc.get_token_at(5, 20)
    assert (
        target_tok is not None
        and target_tok.kind == "choice_target"
        and target_tok.value == "journey_start"
    )


def test_scan_resilient_to_incomplete_lines() -> None:
    text = """## Prologue --- prologue
Narrator: Hello
> 
Hoshiko: Mid typing choice below
? 
@if 
Narrator: After errors
"""
    doc = ScriptDocument("file:///broken.es", text)
    error_lines = [err.line for err in doc.syntax_errors]
    assert 2 in error_lines
    assert 4 in error_lines
    assert 5 in error_lines

    assert len(doc.ast_items) > 0
    assert any(getattr(item, "text", "") == "Hello" for item in doc.ast_items)
    assert any(getattr(item, "text", "") == "After errors" for item in doc.ast_items)


def test_malformed_syntax_resilience() -> None:
    """Syntax issues in expressions, empty jumps, and directives are flagged without crashing."""
    cases = [
        ("empty_jump", "## S --- s\n> \n", "Empty jump target"),
        ("empty_call", "## S --- s\n>> \n", "Empty call target"),
        ("empty_if", "## S --- s\n@if \n", "Empty @if expression"),
        ("empty_elif", "## S --- s\n@if x\nNarrator: 1\n@elif \n@end\n", "Empty @elif expression"),
        ("invalid_set", "## S --- s\n$ \n", "Invalid variable syntax"),
        ("invalid_char", "@character\n## S --- s\n", "Invalid @character definition"),
        ("invalid_default", "@default\n## S --- s\n", "Invalid @default syntax"),
    ]

    for name, script, expected_msg in cases:
        doc = ScriptDocument(f"file:///{name}.es", script)
        assert len(doc.syntax_errors) > 0
        assert any(expected_msg in err.message for err in doc.syntax_errors)


def test_excessive_syntax_errors_recovery_limit() -> None:
    """Scripts with many parse errors cap recovery cleanly without crashing."""
    index = WorkspaceIndex()
    broken_script = "\n".join(["? Option without block"] * 35)
    doc = ScriptDocument("file:///many_errors.es", broken_script)
    assert 0 < len(doc.syntax_errors) <= 30
    diags = compute_diagnostics(doc, index)
    assert len(diags) == len(doc.syntax_errors)


def test_empty_and_whitespace_documents() -> None:
    """Empty and whitespace-only documents do not crash any LSP provider."""
    index = WorkspaceIndex()

    for label, text in [("empty", ""), ("whitespace", "   \n\t  \n  "), ("newlines", "\n\n\n")]:
        doc = ScriptDocument(f"file:///{label}.es", text)
        assert len(doc.syntax_errors) == 0
        assert len(compute_diagnostics(doc, index)) == 0

        pos = Position(line=0, character=0)
        assert compute_hover(doc, index, pos) is None
        assert compute_definition(doc, index, pos) is None
        assert compute_references(doc, index, pos) == []
        if label == "empty":
            assert compute_document_symbols(doc) == []

        comp = compute_completions(doc, index, pos)
        if label == "empty":
            assert len(comp.items) == 0
        else:
            assert any(item.label == "Narrator" for item in comp.items)


def test_implicit_label_slug() -> None:
    text = """## The Ancient Forest
Narrator: Birds sing in the trees.
"""
    doc = ScriptDocument("file:///implicit.es", text)
    assert len(doc.syntax_errors) == 0
    assert "the_ancient_forest" in doc.scene_spans
    tok = doc.scene_spans["the_ancient_forest"]
    assert tok.value == "the_ancient_forest"
    assert tok.metadata["implicit"] is True
    assert tok.metadata["display_name"] == "The Ancient Forest"


def test_expression_string_literal_not_parsed_as_variable() -> None:
    text = """## Start --- start
@if player_class == "warrior" and visited('forest_path')
Narrator: Welcome warrior!
@end
"""
    doc = ScriptDocument("file:///expr_test.es", text)
    var_reads = [occ.name for occ in doc.occurrences if occ.kind == "variable_read"]
    assert "player_class" in var_reads
    assert "warrior" not in var_reads
    assert "forest_path" not in var_reads


def test_inline_comment_inside_quotes() -> None:
    """Verify inline comments, hashes inside quotes, escaped hashes, and standalone comments."""
    text = """## Start --- start
Narrator: "Hello #world" # Real comment
Narrator: Escaped \\#hash is dialogue # Another comment
# Standalone comment
"""
    doc = ScriptDocument("file:///comment_test.es", text)
    comments = [s.value for s in doc.spans if s.kind == "comment"]
    assert len(comments) == 3
    assert "# Real comment" in comments[0]
    assert "# Another comment" in comments[1]
    assert "# Standalone comment" in comments[2]
    dialogue_spans = [s.value for s in doc.spans if s.kind == "dialogue_text"]
    assert any("#world" in d for d in dialogue_spans)


def test_exact_regex_offsets_substring_edge_cases() -> None:
    text = """@character a "a" color=#112233
$ x = x == 1
"""
    doc = ScriptDocument("file:///substring_test.es", text)
    var_mut = next(occ for occ in doc.occurrences if occ.kind == "variable_mutation")
    assert var_mut.span.start_col == 2
    assert var_mut.span.end_col == 3

    color_span = next(s for s in doc.spans if s.kind == "color_literal")
    assert color_span.start_col == 23
    assert color_span.end_col == 30


def test_dotted_persistent_variable_in_expression() -> None:
    text = """$ persistent.ending_a = true
@if persistent.ending_a
    Alice: Unlocked!
@end
"""
    doc = ScriptDocument("file:///persistent_test.es", text)
    mutations = [occ for occ in doc.occurrences if occ.kind == "variable_mutation"]
    assert len(mutations) == 1
    assert mutations[0].name == "persistent.ending_a"

    reads = [occ for occ in doc.occurrences if occ.kind == "variable_read"]
    assert any(occ.name == "persistent.ending_a" for occ in reads)


def test_choice_text_scans_inline_tags_and_variables() -> None:
    text = """## Start --- start
? Pay [gold] coins {color=#ffd700} (buy) if gold >= 10
"""
    doc = ScriptDocument("file:///choice_tags.es", text)
    reads = [occ for occ in doc.occurrences if occ.kind == "variable_read"]
    assert any(occ.name == "gold" for occ in reads)
    colors = [s for s in doc.spans if s.kind == "color_literal"]
    assert any(s.value == "#ffd700" for s in colors)


def test_include_directive_syntax_and_masking() -> None:
    text = '@include "other.es"\n## Start --- start\nNarrator: Hi\n'
    doc = ScriptDocument("file:///main.es", text)
    assert len(doc.syntax_errors) == 0
    inc_spans = [s for s in doc.spans if s.kind == "include_path"]
    assert len(inc_spans) == 1
    assert inc_spans[0].value == "other.es"

    bad_text = "@include\n## Start --- start\n"
    bad_doc = ScriptDocument("file:///bad.es", bad_text)
    assert len(bad_doc.syntax_errors) == 1
    assert "Invalid @include syntax" in bad_doc.syntax_errors[0].message


def test_inline_choice_ast_lookup_and_scene_resolution() -> None:
    text = """## Scene 1 --- s1
? Choice A
    Alice: Inside choice!
"""
    doc = ScriptDocument("file:///choice.es", text)
    item = doc.get_item_at_line(2)
    assert item is not None
    assert getattr(item, "speaker", None) == "Alice"
    assert doc.get_scene_at_line(2) == "s1__anon_1"


def test_scan_append_and_fresh_box_variants() -> None:
    text = """## Start --- start
-text
-\ttabbed
/
/fresh
"""
    doc = ScriptDocument("file:///boxes.es", text)
    assert len(doc.syntax_errors) == 0
    appends = [s for s in doc.spans if s.kind == "append_marker"]
    assert len(appends) == 2
    fresh = [s for s in doc.spans if s.kind == "fresh_box_marker"]
    assert len(fresh) == 2


def test_get_item_at_position_and_enriched_syntax_errors() -> None:
    text = """## Start --- start
    Alice: Hello there!
? Option 1 (start)
"""
    doc = ScriptDocument("file:///pos.es", text)
    assert doc.get_item_at_position(1, 0) is None
    item = doc.get_item_at_position(1, 4)
    assert item is not None
    assert getattr(item, "speaker", None) == "Alice"
    assert doc.get_item_at_position(1, 15) is not None
    assert doc.get_item_at_position(1, 30) is None

    bad_text = "    @unknown_directive bar\n"
    bad_doc = ScriptDocument("file:///bad_dir.es", bad_text)
    assert len(bad_doc.syntax_errors) >= 1
    err = bad_doc.syntax_errors[0]
    assert err.line == 0
    assert err.start_col == 4
    assert err.end_col == 26


def test_document_scans_scene_bg_play_ambient_and_ignores_stop_volume_assets() -> None:
    text = """~ scene_bg intro bg_park
## Intro --- intro
~ play_ambient wind_loop
~ play music track=theme_main
~ stop music
~ volume music 0.5
<<
"""
    doc = ScriptDocument("file:///hooks.es", text)
    label_refs = [o.name for o in doc.occurrences if o.kind == "label_ref"]
    assert "intro" in label_refs

    asset_refs = [
        (o.metadata.get("asset_kind"), o.name) for o in doc.occurrences if o.kind == "asset_ref"
    ]
    assert ("background", "bg_park") in asset_refs
    assert ("audio", "wind_loop") in asset_refs
    assert ("audio", "theme_main") in asset_refs
    assert not any(name in ("music", "0.5") for _, name in asset_refs)


def test_document_lookup_inside_if_block_and_inline_choice() -> None:
    text = """## Scene 1 --- s1
@if score > 0
    ? Choice A
        Alice: Inside if-choice!
    Narrator: After choice
@end
"""
    doc = ScriptDocument("file:///if_lookup.es", text)
    item = doc.get_item_at_line(3)
    assert item is not None
    assert getattr(item, "speaker", None) == "Alice"
    assert doc.get_scene_at_line(3) == "s1__anon_1"
    assert doc.get_scene_at_line(4) == "s1"
