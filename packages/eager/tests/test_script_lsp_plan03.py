"""Plan 03 tests: strict unaligned DEDENT, parser recovery, fuzz/corpus, and interpolation-aware schemas.

Despite the historical ``script_lsp`` filename, these exercise the
``eager.script``/``eager.core.hooks`` layers directly (no LSP server imports);
LSP-server tests live in ``packages/eager-script-lsp/tests/``.
"""

from __future__ import annotations

import io
import random
from pathlib import Path
from unittest.mock import patch

import pytest

from eager.cli import main as cli_main
from eager.core.hooks import (
    extract_hook_interpolations,
    has_interpolation,
    parse_hook_args,
    validate_hook_args,
)
from eager.script import (
    IfBlockNode,
    ParsedDefault,
    ParsedDialogue,
    ParsedError,
    ParsedHook,
    ParsedJump,
    ParsedLabel,
    ParsedSet,
    ParseError,
    TokenKind,
    lex,
    parse,
    parse_with_tokens,
    validate,
)
from eager.script.assets import check_assets


def test_unaligned_dedent_hard_error_in_lexer_parser_and_cli(tmp_path: Path) -> None:
    """E_UNALIGNED_DEDENT must always be a hard error in lex/parse/CLI, never a warning."""
    bad_script = (
        "## Intro --- intro\n"
        "? Choose path\n"
        "    Alice: Indented four spaces\n"
        "  Bob: Misaligned two spaces\n"
        "## Ending --- ending\n"
        "Narrator: Safe ending\n"
    )
    tokens = lex(bad_script)
    err_tokens = [t for t in tokens if t.kind == TokenKind.ERROR]
    assert len(err_tokens) == 1
    assert err_tokens[0].error_code == "E_UNALIGNED_DEDENT"
    assert err_tokens[0].line_number == 4

    with pytest.raises(ParseError) as exc_info:
        parse(bad_script, recovery=False)
    assert "E_UNALIGNED_DEDENT" in str(exc_info.value)
    assert exc_info.value.line_number == 4

    script_file = tmp_path / "misaligned.es"
    script_file.write_text(bad_script, encoding="utf-8")
    with patch("sys.stderr", new_callable=io.StringIO) as mock_err:
        code = cli_main(["check", str(script_file)])
    assert code == 1
    assert "E_UNALIGNED_DEDENT" in mock_err.getvalue()


def test_unaligned_dedent_nested_and_recovery_resynchronizes_at_anchor() -> None:
    """In recovery mode, unaligned DEDENT is contained and resynchronizes at structural anchors."""
    script = (
        "## Scene One --- s1\n"
        "? Outer choice\n"
        "    Alice: Level 4\n"
        "    ? Inner choice\n"
        "        Bob: Level 8\n"
        "      Carol: Misaligned level 6\n"
        "    Dave: Ambiguous after error\n"
        "## Scene Two --- s2\n"
        "Narrator: Cleanly recovered scene two!\n"
    )
    items = parse(script, recovery=True)
    errors = [it for it in items if isinstance(it, ParsedError)]
    assert len(errors) == 1
    assert "E_UNALIGNED_DEDENT" in errors[0].message
    assert errors[0].line_number == 6

    labels = [it for it in items if isinstance(it, ParsedLabel)]
    assert [lbl.name for lbl in labels] == ["s1", "s2"]
    assert any(
        isinstance(it, ParsedDialogue) and it.text == "Cleanly recovered scene two!"
        for it in items
    )
    assert not any(
        isinstance(it, ParsedDialogue) and "Misaligned" in it.text for it in items
    )


def test_single_pass_parser_recovery_partial_nodes() -> None:
    """Incomplete @if, hooks, sets, defaults, jumps, and dialogue yield partial ASTs safely."""
    script = (
        "## Start --- start\n"
        "@if \n"
        "    Alice: Inside incomplete if\n"
        "@end\n"
        "@if score > \n"
        "    Bob: Inside partial expr if\n"
        "@end\n"
        "~ \n"
        "$ gold = \n"
        "@default hp = \n"
        "> \n"
        "Alice (): Empty emotion parens\n"
        "Narrator: End of scene\n"
    )
    res = parse_with_tokens(script, recovery=True)
    items = res.items

    errors = [it for it in items if isinstance(it, ParsedError)]
    assert len(errors) >= 5

    if_blocks = [it for it in items if isinstance(it, IfBlockNode)]
    assert len(if_blocks) == 2
    assert if_blocks[0].is_closed is True
    assert if_blocks[1].branches[0].condition == "score >"

    assert any(isinstance(it, ParsedHook) and it.hook_name == "" for it in items)
    assert any(isinstance(it, ParsedSet) and it.target == "gold" for it in items)
    assert any(isinstance(it, ParsedDefault) and it.name == "hp" for it in items)
    assert any(isinstance(it, ParsedJump) and it.target == "" for it in items)
    assert any(
        isinstance(it, ParsedDialogue) and it.speaker == "Alice" and it.text == "Empty emotion parens"
        for it in items
    )
    assert any(isinstance(it, ParsedDialogue) and it.text == "End of scene" for it in items)

    # Directive token spans emitted even for incomplete directives
    dir_spans = [s for s in res.spans if s.kind == "directive"]
    assert any(s.value == "@if" for s in dir_spans)
    assert any(s.value == "@default" for s in dir_spans)


def test_broken_input_truncation_corpus_and_fuzz_zero_crashes() -> None:
    """Truncating at any line/char offset or fuzzing malformed lines never crashes parser/validator."""
    rich_corpus = (
        '@character alice "Alice" color=#ff77aa\n'
        "@default hp = 100\n"
        '@include "sub.es"\n'
        "## Prologue --- prologue\n"
        '@if hp > 50 and visited("prologue")\n'
        "    ~ show alice smile at center with dissolve duration=0.5\n"
        "    Alice (smile): {voice:a1.ogg} Ready [hp]?\n"
        "    ? Take the left path\n"
        "        $ hp -= 10\n"
        "        @rollback block\n"
        "        > ending\n"
        "    ? Stay put (ending) if hp >= 10\n"
        "@elif hp > 0\n"
        "    Narrator: Barely standing.\n"
        "@else\n"
        "    > ending\n"
        "@end\n"
        "## Ending --- ending\n"
        "Narrator: Fin.\n"
    )
    # Every prefix truncation at step=5 chars
    for idx in range(0, len(rich_corpus) + 1, 5):
        prefix = rich_corpus[:idx]
        res = parse_with_tokens(prefix, recovery=True)
        assert isinstance(res.items, list)
        val = validate(res.items)
        assert isinstance(val.errors, tuple)

    # Seeded broken-input fuzzing
    rng = random.Random(42)
    fragments = [
        "## ",
        "## Title --- ",
        "? ",
        "? Choice (target",
        "    ? Nested",
        "  Misaligned",
        "        Deep indent",
        "@if ",
        "@if (a + ",
        "@elif",
        "@else extra",
        "@end extra",
        "@rollback",
        "@rollback invalid",
        "@default ",
        "@default x =",
        "@character",
        "@input x \"unclosed",
        "@include 'unclosed",
        "~",
        "~ bg {unclosed",
        "~ show alice \"unclosed",
        "$",
        "$ x =",
        ">",
        ">>",
        "<<",
        "Alice (",
        "Alice (): hi",
        "Alice: {voice:unclosed",
        "# comment",
        "",
    ]
    for _ in range(40):
        sample = "\n".join(rng.choices(fragments, k=25))
        res = parse_with_tokens(sample, recovery=True)
        assert isinstance(res.items, list)
        val = validate(res.items)
        assert isinstance(val.errors, tuple)


def test_interpolation_aware_hook_parsing_and_schema_validation(tmp_path: Path) -> None:
    """{expr} and [var] interpolations avoid false schema/asset errors while validating inner exprs."""
    assert extract_hook_interpolations("bg {bg_name} duration={base + 0.5}") == [
        "bg_name",
        "base + 0.5",
    ]
    assert has_interpolation("{dur}") is True
    assert has_interpolation("[dur]") is True
    assert has_interpolation("fade") is False

    args = parse_hook_args('park duration={base_dur + 0.5} with {trans_mode} tint="[tint_col]"')
    assert args.positional == ("park",)
    assert args.with_ == "{trans_mode}"
    assert args.kwargs["duration"] == "{base_dur + 0.5}"
    assert args.kwargs["tint"] == "[tint_col]"
    assert validate_hook_args("bg", args) == []
    assert validate_hook_args("show", args) == []

    # Valid interpolations produce zero hook arg warnings and zero missing-asset warnings
    valid_script = (
        "## Start --- start\n"
        "~ bg {bg_var} with {trans_var} duration={fade_t + 0.25}\n"
        "~ show alice [mood] flip_h={is_flipped} z=[layer_z]\n"
        "~ play_bgm [track_name] volume={vol * 0.5}\n"
        "~ flash color={flash_hex} duration=[flash_dur]\n"
        "~ {dynamic_hook} foo\n"
    )
    items = parse(valid_script)
    res = validate(items, warn_unknown_hooks=True)
    assert res.errors == ()
    assert res.warnings == ()

    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    report = check_assets(items, assets_dir)
    assert report.is_valid
    assert report.missing == ()

    # Invalid inner expression inside {expr} is still caught as E_INVALID_EXPR,
    # and static invalid kwargs on the same line as [var] are still caught as W_INVALID_HOOK_ARG
    invalid_script = (
        "## Start --- start\n"
        "~ bg {bg_name} duration={1 + }\n"
        "~ bg [bg_var] duration=not_a_number\n"
    )
    bad_res = validate(parse(invalid_script))
    assert any(e.code == "E_INVALID_EXPR" and e.line_number == 2 for e in bad_res.errors)
    assert any(w.code == "W_INVALID_HOOK_ARG" and w.line_number == 3 for w in bad_res.warnings)
