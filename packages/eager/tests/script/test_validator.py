"""Tests for eager.script validator: structural link and syntax validation."""

from pathlib import Path

from eager.script import ProjectConfig, parse, validate

SAMPLE_SCRIPT = """
## The Clearing --- clearing_label

# This is an ambient comment
Alice: {voice:alice_01.ogg} Welcome to the ancient ruins!
- Look at those carved pillars.
/ Be careful where you step.

The wind howls through the stone.
A cold chill runs down your spine.

~ inspect_pillars

? Examine the glowing runes (runes)
? Turn back towards town (exit)

## Ancient Runes --- runes
The runes shimmer with blue light.
>> secret_subroutine
> clearing_label

## Subroutine --- secret_subroutine
Alice: A hidden compartment opened!
<<

## Town Exit --- exit
You head back to town.
"""


def test_valid_script_passes_validation() -> None:
    items = parse(SAMPLE_SCRIPT)
    result = validate(items)
    assert result.is_valid
    assert len(result.errors) == 0


def test_duplicate_label_error() -> None:
    script = """
    ## Scene One --- scene1
    Alice: Hello
    ## Scene One Again --- scene1
    Alice: Bye
    """
    items = parse(script)
    result = validate(items)
    assert not result.is_valid
    assert any("Duplicate label" in err.message for err in result.errors)


def test_undefined_target_error() -> None:
    script = """
    ## Start --- start
    > nonexistent_target
    ? Option (missing_label)
    """
    items = parse(script)
    result = validate(items)
    assert not result.is_valid
    assert len(result.errors) == 2
    assert any(
        e.code == "E_UNDEFINED_LABEL" and e.symbol == "nonexistent_target"
        for e in result.errors
    )
    assert any("missing_label" in err.message for err in result.errors)


def test_unreturned_call_warning() -> None:
    script = """
    ## Start --- start
    >> my_subroutine
    ## Sub --- my_subroutine
    Alice: Done.
    """
    items = parse(script)
    result = validate(items)
    assert result.is_valid  # Warnings do not invalidate
    assert len(result.warnings) == 1
    assert "Subroutine call" in result.warnings[0].message


def test_cyclical_traversal_warning() -> None:
    # 2-node unconditional loop
    script = """
    ## Intro --- intro
    Alice: Hello
    > tiny_slug

    ## Tiny Slug --- tiny_slug
    Alice: World
    > intro
    """
    items = parse(script)
    result = validate(items)
    assert result.is_valid
    cycle_warnings = [w for w in result.warnings if "Cyclical traversal detected" in w.message]
    assert len(cycle_warnings) == 1
    assert "intro -> tiny_slug -> intro" in cycle_warnings[0].message
    assert cycle_warnings[0].level == "warning"

    # Self-loop
    script_self = """
    ## Intro --- intro
    Alice: Hello
    > intro
    """
    items_self = parse(script_self)
    result_self = validate(items_self)
    cycle_self = [w for w in result_self.warnings if "Cyclical traversal detected" in w.message]
    assert len(cycle_self) == 1
    assert "intro -> intro" in cycle_self[0].message


def test_branching_loop_with_choices_not_flagged() -> None:
    # Game hub looping back via player choices should not be flagged as unconditional cycle
    script = """
    ## Town Square --- town
    Alice: What do you want to do?
    ? Enter tavern (tavern)
    ? Depart town (leave)

    ## Tavern --- tavern
    Bartender: Welcome to the tavern!
    > town

    ## Departure --- leave
    You walk away into the sunset.
    """
    items = parse(script)
    result = validate(items)
    assert result.is_valid
    cycle_warnings = [w for w in result.warnings if "Cyclical traversal detected" in w.message]
    assert len(cycle_warnings) == 0


def test_unreachable_statements_within_scene() -> None:
    # Code after jump
    script_jump = """
    ## Start --- start
    Alice: Hello
    > finish
    Bob: This is unreachable!

    ## Finish --- finish
    Alice: Done.
    """
    result = validate(parse(script_jump))
    unreachable = [
        w for w in result.warnings if "Unreachable code: statement after jump" in w.message
    ]
    assert len(unreachable) == 1

    # Code after return
    script_ret = """
    ## Sub --- sub
    Alice: Inside subroutine
    <<
    Bob: This is unreachable after return!
    """
    result_ret = validate(parse(script_ret))
    unreachable_ret = [
        w for w in result_ret.warnings if "Unreachable code: statement after return" in w.message
    ]
    assert len(unreachable_ret) == 1

    # Code after choice menu
    script_choice = """
    ## Choices --- choices
    ? Option 1 (finish)
    ? Option 2 (finish)
    Alice: This is unreachable after choice menu!

    ## Finish --- finish
    """
    result_choice = validate(parse(script_choice))
    unreachable_choice = [
        w
        for w in result_choice.warnings
        if "Unreachable code: statement after choice menu" in w.message
    ]
    assert len(unreachable_choice) == 1


def test_unreachable_scene_cluster() -> None:
    # Scenes referencing each other but disconnected from script entry point
    script = """
    ## Main --- main
    Alice: Welcome to main story
    > finish

    ## Finish --- finish
    Alice: Goodbye

    ## Island A --- island_a
    Alice: Secret island A
    > island_b

    ## Island B --- island_b
    Alice: Secret island B
    > island_a
    """
    result = validate(parse(script))
    unreachable_scenes = [
        w for w in result.warnings if "unreachable from the script entry point" in w.message
    ]
    assert len(unreachable_scenes) == 2
    warned_labels = {w.message for w in unreachable_scenes}
    assert any("island_a" in msg for msg in warned_labels)
    assert any("island_b" in msg for msg in warned_labels)


def test_if_branches_do_not_falsely_trigger_unreachable_or_cycle_warnings() -> None:
    script = """
    ## Main --- main
    @if cond == 1
        > target_a
    @elif cond == 2
        > target_b
    @else
        > target_c
    @end
    Alice: After if block
    > finish

    ## Target A --- target_a
    Alice: At target A
    > main

    ## Target B --- target_b
    Alice: At target B
    > finish

    ## Target C --- target_c
    Alice: At target C
    > finish

    ## Finish --- finish
    Alice: All done
    """
    result = validate(parse(script))
    unreachable_warnings = [w for w in result.warnings if "Unreachable code" in w.message]
    assert unreachable_warnings == []

    unreachable_scene_warnings = [
        w for w in result.warnings if "unreachable from the script entry point" in w.message
    ]
    assert unreachable_scene_warnings == []

    cycle_warnings = [w for w in result.warnings if "Cyclical traversal detected" in w.message]
    assert cycle_warnings == []


def test_validator_inline_blocks() -> None:
    valid_inline = """\
## Tavern --- tavern
Bartender: What will it be?

? Order an ale
    $ gold -= 3
    Bartender: Coming right up.
? Ask for water
    Bartender: Suit yourself.

Narrator: You settle by the fire.
"""
    result = validate(parse(valid_inline))
    assert result.is_valid
    assert [w for w in result.warnings if "Unreachable" in w.message] == []

    bad_target = validate(parse("## A --- a\n? Go\n    > nowhere\n"))
    assert not bad_target.is_valid
    assert any("nowhere" in err.message for err in bad_target.errors)

    bad_expr = validate(parse("## A --- a\n? Go\n    $ x = 1 +\n"))
    assert not bad_expr.is_valid
    assert any("Invalid expression" in err.message for err in bad_expr.errors)

    unclosed_if = validate(parse("## A --- a\n? Go\n    @if cond\n        Alice: hi\n"))
    assert not unclosed_if.is_valid
    assert any("Unclosed @if block" in err.message for err in unclosed_if.errors)


def test_validator_detects_unclosed_if_and_syntax_error() -> None:
    script = """
## Scene --- scene
@if 1 > 0
Alice: Hello
"""
    res = validate(parse(script))
    assert not res.is_valid
    assert any("Unclosed @if block" in e.message for e in res.errors)

    script_err = """
## Scene --- scene
@if (invalid syntax ==
Alice: Hello
@end
"""
    res_err = validate(parse(script_err))
    assert not res_err.is_valid
    assert any("Invalid expression" in e.message for e in res_err.errors)


def test_validator_dead_if_preamble_and_set_targets() -> None:
    script = (
        "Dialogue in preamble\n"
        "## Start --- start\n"
        "$ foo.bar = 1\n"
        "> start\n"
        "@if True\n"
        "> secret\n"
        "@end\n"
        "## Secret --- secret\n"
        "Never reached\n"
    )
    res = validate(parse(script))
    assert any("preamble" in e.message for e in res.errors)
    assert any("Invalid variable target" in e.message for e in res.errors)
    assert any("Unreachable code" in w.message for w in res.warnings)
    assert any(
        "never targeted" in w.message or "unreachable" in w.message.lower() for w in res.warnings
    )


def test_project_config_extensions_and_validator(tmp_path: Path) -> None:
    toml_path = tmp_path / "game.toml"
    toml_path.write_text(
        """
[game]
title = "RPG Demo"

[extensions]
custom_hooks = { start_battle = "Launch battle", roll_check = "Roll skill check" }
computed_vars = ["party_hp", "inventory"]
""",
        encoding="utf-8",
    )
    cfg = ProjectConfig.load(toml_path)
    assert cfg.custom_hooks == {
        "start_battle": "Launch battle",
        "roll_check": "Roll skill check",
    }
    assert cfg.computed_vars == {"party_hp": "", "inventory": ""}

    items = parse(
        """
## Start --- start
~ start_battle goblin
~ unknown_typo arg
~ [dynamic_hook]
"""
    )
    res_default = validate(items)
    assert len(res_default.warnings) == 0

    res_strict = validate(items, known_hooks=cfg.custom_hooks.keys(), warn_unknown_hooks=True)
    assert len(res_strict.warnings) == 1
    assert "unknown_typo" in res_strict.warnings[0].message


def test_validator_flags_misplaced_directives_and_uses_gt_for_jump() -> None:
    res_jump = validate(parse("> missing\n## Start --- start\nHi\n"))
    assert any("('>')" in e.message for e in res_jump.errors)

    res_misplaced = validate(
        parse("## Start --- start\n@default x = 1\n@character a \"A\"\nHi\n")
    )
    codes = [e.code for e in res_misplaced.errors]
    assert codes.count("E_MISPLACED_DIRECTIVE") == 2


def test_validator_recursive_if_block_diagnostics() -> None:
    # Stray @elif, @else, @end
    stray_res = validate(parse("## S --- s\n@elif a\n@else\n@end\nAlice: ok\n"))
    msgs = [e.message for e in stray_res.errors]
    assert "@elif without matching @if" in msgs
    assert "@else without matching @if" in msgs
    assert "@end without matching @if" in msgs

    # @elif after @else and multiple @else
    bad_order = validate(
        parse(
            "## S --- s\n"
            "@if a\n"
            "Alice: 1\n"
            "@else\n"
            "Alice: 2\n"
            "@elif b\n"
            "Alice: 3\n"
            "@else\n"
            "Alice: 4\n"
            "@end\n"
        )
    )
    bad_msgs = [e.message for e in bad_order.errors]
    assert "@elif cannot follow @else" in bad_msgs
    assert "Multiple @else clauses in single @if block" in bad_msgs

    # Unclosed @if before new label
    unclosed_before_label = validate(
        parse("## S1 --- s1\n@if cond\nAlice: 1\n## S2 --- s2\nAlice: 2\n")
    )
    assert any(e.code == "E_UNCLOSED_IF" for e in unclosed_before_label.errors)

    # Unreachable inside one branch does not leak outside, while branch dead code is warned
    branch_reach = validate(
        parse(
            "## S --- s\n"
            "@if cond\n"
            "    > s\n"
            "    Alice: Dead inside branch\n"
            "@end\n"
            "Alice: Reachable after @end\n"
        )
    )
    assert len(branch_reach.warnings) == 1
    assert branch_reach.warnings[0].line_number == 4


def test_preamble_input_append_and_fresh_box_are_errors() -> None:
    for stmt in ('@input name "Who?"', "- appended text", "/ fresh box"):
        result = validate(parse(f"{stmt}\n## S --- s\nAlice: Hi\n"))
        assert any("preamble" in e.message for e in result.errors), stmt


def test_duplicate_character_warns() -> None:
    result = validate(
        parse(
            '@character alice "Alice" color=#f00\n'
            '@character Alice "Alice Two" color=#0f0\n'
            "## S --- s\nAlice: Hi\n"
        )
    )
    assert any(w.code == "W_DUPLICATE_CHARACTER" for w in result.warnings)


def test_non_positive_choice_timeout_warns() -> None:
    for bad_timeout in ("0", "-2"):
        result = validate(
            parse(
                f"## S --- s\n"
                f"? Wait (a) [timeout={bad_timeout}]\n"
                f"? Go (a)\n"
                f"## A --- a\nNarrator: Done.\n"
            )
        )
        assert any(w.code == "W_INVALID_CHOICE_TIMEOUT" for w in result.warnings), bad_timeout
