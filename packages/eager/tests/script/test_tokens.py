"""Unit tests for standalone token-span collection and parse_with_tokens()."""

from __future__ import annotations

import inspect

import pytest

from eager.script import ParsedError, ParseError, ScreenplayParser, parse, parse_with_tokens
from eager.script.tokens import collect_tokens


def test_collect_tokens_matches_parse_with_tokens_across_constructs() -> None:
    script = (
        "# Top comment\n"
        '@include "shared.es"\n'
        "@default score = 10\n"
        '@character alice "Alice" color=#ff88aa\n'
        '@input player_name "Who are you?" default="Hero" max_length=20\n'
        "## Prologue --- prologue\n"
        "Alice (happy): {voice:alice/hi.ogg}{id=beat_1}{b}Hi[/b], [player_name]! {color=#00ff00} # greet\n"
        "- Appended [score] line\n"
        "/ Fresh box line\n"
        "Narration with [score] interpolation.\n"
        "    ~ show alice happy at center with fade duration=0.5 # indented space hook\n"
        "\t~ play_ambient wind_loop\n"
        "@if score >= 10 and visited('prologue')\n"
        "    $ score += 5\n"
        "@elif score == 0\n"
        "    >> helper_sub\n"
        "@else\n"
        "    > ending\n"
        "@end\n"
        "? Pay [score] coins {color=#ffd700} (buy) if score >= 5 [timeout=5.0 default=0]\n"
        "? Ask if she is okay\n"
        "    Alice: I am fine.\n"
        "<<\n"
    )
    standalone_spans = collect_tokens(script)
    res_func = parse_with_tokens(script)
    res_method = ScreenplayParser().parse_with_tokens(script)

    assert res_func.items == parse(script)
    assert res_method == res_func
    assert res_func.spans == standalone_spans

    by_kind: dict[str, list[tuple[int, int, int, str]]] = {}
    for s in standalone_spans:
        by_kind.setdefault(s.kind, []).append((s.start_line, s.start_col, s.end_col, s.value))

    assert (0, 0, 13, "# Top comment") in by_kind["comment"]
    assert any(
        s.kind == "comment" and s.start_line == 6 and s.value == "# greet"
        for s in standalone_spans
    )
    assert (1, 10, 19, "shared.es") in by_kind["include_path"]
    assert (5, 0, 2, "##") in by_kind["label_header"]
    assert (5, 3, 11, "Prologue") in by_kind["label_title"]
    assert (5, 12, 15, "---") in by_kind["label_sep"]
    assert (5, 16, 24, "prologue") in by_kind["label_id"]

    # Indented hook column accuracy (spaces and tab) without shifting drift
    assert (10, 4, 5, "~") in by_kind["hook_marker"]
    assert (10, 6, 10, "show") in by_kind["hook_name"]
    assert (10, 11, 16, "alice") in by_kind["hook_arg"]
    assert (10, 17, 22, "happy") in by_kind["emotion"]
    assert (10, 23, 25, "at") in by_kind["hook_keyword"]
    assert (10, 43, 51, "duration") in by_kind["hook_kwarg_key"]
    assert (10, 52, 55, "0.5") in by_kind["hook_kwarg_val"]
    assert (11, 1, 2, "~") in by_kind["hook_marker"]
    assert (11, 3, 15, "play_ambient") in by_kind["hook_name"]
    assert (11, 16, 25, "wind_loop") in by_kind["hook_arg"]

    # Directives, labels, calls, jumps, returns, markers
    assert any(v == "@default" for _, _, _, v in by_kind["directive"])
    assert any(v == "@character" for _, _, _, v in by_kind["directive"])
    assert any(v == "@input" for _, _, _, v in by_kind["directive"])
    assert any(v == "@if" for _, _, _, v in by_kind["directive"])
    assert any(v == "@elif" for _, _, _, v in by_kind["directive"])
    assert any(v == "@else" for _, _, _, v in by_kind["directive"])
    assert any(v == "@end" for _, _, _, v in by_kind["directive"])
    assert (15, 4, 6, ">>") in by_kind["call_keyword"]
    assert (15, 7, 17, "helper_sub") in by_kind["call_target"]
    assert (17, 4, 5, ">") in by_kind["jump_keyword"]
    assert (17, 6, 12, "ending") in by_kind["jump_target"]
    assert (22, 0, 2, "<<") in by_kind["return_keyword"]
    assert (7, 0, 1, "-") in by_kind["append_marker"]
    assert (8, 0, 1, "/") in by_kind["fresh_box_marker"]

    # Choice with meta + condition + inline prose choice
    assert (19, 37, 40, "buy") in by_kind["choice_target"]
    assert (19, 45, 55, "score >= 5") in by_kind["choice_condition"]
    assert (20, 2, 20, "Ask if she is okay") in by_kind["choice_text"]

    # Inline dialogue tags & metadata
    assert any(s.kind == "voice_path" and s.value == "alice/hi.ogg" for s in standalone_spans)
    assert any(s.kind == "beat_id_tag" and s.value == "beat_1" for s in standalone_spans)
    assert any(s.kind == "text_tag" and s.value == "{b}" for s in standalone_spans)
    assert any(s.kind == "color_literal" and s.value == "#ff88aa" for s in standalone_spans)
    assert any(s.kind == "color_literal" and s.value == "#00ff00" for s in standalone_spans)
    assert any(s.kind == "color_literal" and s.value == "#ffd700" for s in standalone_spans)
    assert any(s.kind == "builtin_func" and s.value == "visited" for s in standalone_spans)
    assert any(
        s.kind == "variable"
        and s.value == "player_name"
        and s.metadata.get("default_value") == repr("Hero")
        for s in standalone_spans
    )


def test_screenplay_parser_is_decoupled_from_token_collection() -> None:
    parser = ScreenplayParser()
    assert not hasattr(parser, "_collect_tokens")
    assert not hasattr(parser, "tokens")
    assert not hasattr(parser, "_tok")
    assert not hasattr(parser, "_shift_recent_tokens_after")


def test_parse_with_tokens_strict_raises_and_recovery_collects_tokens() -> None:
    bad_script = "## Start --- start\n    @unknown_cmd foo\nAlice: Still here\n"
    with pytest.raises(ParseError):
        parse_with_tokens(bad_script, recovery=False)

    recovered = parse_with_tokens(bad_script, recovery=True)
    assert any(isinstance(it, ParsedError) for it in recovered.items)
    assert any(s.kind == "directive" and s.value == "@unknown_cmd foo" for s in recovered.spans)
    assert any(s.kind == "speaker" and s.value == "Alice" for s in recovered.spans)


def test_collect_tokens_signature_has_no_items_parameter() -> None:
    assert "items" not in inspect.signature(collect_tokens).parameters
    script = "## S --- s\nAlice: Hi [score]\n"
    assert collect_tokens(script) == parse_with_tokens(script).spans


def test_escaped_brackets_are_not_variable_reads() -> None:
    # Runtime ``_interpolate`` treats ``[[``/``]]`` as literal brackets, so
    # ``[[gold]]`` must not produce a variable span, while a real ``[score]``
    # alongside it must. ``[[[gold]]]`` is escaped ``[``, a real ``[gold]``
    # read, and escaped ``]`` — matching the runtime's left-to-right scan.
    script = (
        "## S --- s\n"
        "Alice: Escaped [[gold]] and real [score], triple [[[gold]]] end\n"
        "Plain narration [[silver]] and [copper].\n"
        "? Escaped [[gold]] choice [score] (buy)\n"
        "~ show alice happy speed=[[gold]] pace=[score]\n"
    )
    variables = [s.value for s in collect_tokens(script) if s.kind == "variable"]
    assert variables == ["score", "gold", "copper", "score", "score"]
    assert "silver" not in variables


def test_voice_tag_spans_only_for_leading_dialogue_tag() -> None:
    # Parser ``_parse_dialogue`` only extracts a leading ``{voice:...}`` on
    # speaker lines; mid-line / non-dialogue occurrences are ordinary text.
    script = (
        "## S --- s\n"
        "Alice: Hello {voice:alice/mid.ogg} world\n"
        "Bob: {voice:bob/lead.ogg} Leading\n"
        "Carol:   {voice:carol/lead.ogg} Spaced lead\n"
        "Dave: {voice: } Empty path\n"
        "{voice:plain.ogg} Plain narration line\n"
        "- {voice:append.ogg} Appended line\n"
        "? {voice:choice.ogg} Choice text (buy)\n"
    )
    spans = collect_tokens(script)
    assert [s.value for s in spans if s.kind == "voice_path"] == [
        "bob/lead.ogg",
        "carol/lead.ogg",
    ]
    assert [s.value for s in spans if s.kind == "voice_tag"] == [
        "{voice:bob/lead.ogg}",
        "{voice:carol/lead.ogg}",
    ]
    text_tags = [s.value for s in spans if s.kind == "text_tag"]
    assert "{voice:alice/mid.ogg}" in text_tags
    assert "{voice:plain.ogg}" in text_tags
    assert "{voice:append.ogg}" in text_tags
    assert "{voice:choice.ogg}" in text_tags
