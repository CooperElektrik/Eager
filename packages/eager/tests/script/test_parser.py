"""Tests for standalone Eager-Script screenplay parser and AST serialization."""

from pathlib import Path

import pytest

from eager.script import (
    ParsedAppend,
    ParsedCall,
    ParsedCharacter,
    ParsedChoiceSet,
    ParsedDefault,
    ParsedDialogue,
    ParsedError,
    ParsedFreshBox,
    ParsedHook,
    ParsedJump,
    ParsedLabel,
    ParsedNarration,
    ParsedReturn,
    ParsedSet,
    ParseError,
    ProjectConfig,
    ScreenplayParser,
    parse,
    parse_iter,
    to_graph,
    validate,
)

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


def test_parser_extracts_all_ast_nodes() -> None:
    """Verify parser extracts all node types in correct sequential order."""
    items = parse(SAMPLE_SCRIPT)
    assert len(items) == 16

    # 1. ParsedLabel with explicit id
    assert isinstance(items[0], ParsedLabel)
    assert items[0].type == "label"
    assert items[0].display_name == "The Clearing"
    assert items[0].name == "clearing_label"

    # 2. ParsedDialogue with voice tag
    assert isinstance(items[1], ParsedDialogue)
    assert items[1].type == "dialogue"
    assert items[1].speaker == "Alice"
    assert items[1].voice == "alice_01.ogg"
    assert items[1].text == "Welcome to the ancient ruins!"
    assert items[1].emotion is None

    # 3. ParsedAppend
    assert isinstance(items[2], ParsedAppend)
    assert items[2].type == "append"
    assert items[2].text == "Look at those carved pillars."

    # 4. ParsedFreshBox
    assert isinstance(items[3], ParsedFreshBox)
    assert items[3].type == "fresh_box"
    assert items[3].text == "Be careful where you step."

    # 5. Grouped ParsedNarration
    assert isinstance(items[4], ParsedNarration)
    assert items[4].type == "narration"
    assert items[4].text == "The wind howls through the stone. A cold chill runs down your spine."

    # 6. ParsedHook
    assert isinstance(items[5], ParsedHook)
    assert items[5].type == "hook"
    assert items[5].hook_name == "inspect_pillars"

    # 7. ParsedChoiceSet with multiple options
    assert isinstance(items[6], ParsedChoiceSet)
    assert items[6].type == "choice_set"
    assert len(items[6].options) == 2
    assert items[6].options[0].type == "choice_option"
    assert items[6].options[0].text == "Examine the glowing runes"
    assert items[6].options[0].target == "runes"
    assert items[6].options[1].text == "Turn back towards town"
    assert items[6].options[1].target == "exit"

    # 8. ParsedLabel
    assert isinstance(items[7], ParsedLabel)
    assert items[7].name == "runes"

    # 9. ParsedNarration
    assert isinstance(items[8], ParsedNarration)
    assert items[8].text == "The runes shimmer with blue light."

    # 10. ParsedCall
    assert isinstance(items[9], ParsedCall)
    assert items[9].type == "call"
    assert items[9].target == "secret_subroutine"

    # 11. ParsedJump
    assert isinstance(items[10], ParsedJump)
    assert items[10].type == "jump"
    assert items[10].target == "clearing_label"

    # 12. ParsedLabel
    assert isinstance(items[11], ParsedLabel)
    assert items[11].name == "secret_subroutine"

    # 13. ParsedDialogue without voice tag
    assert isinstance(items[12], ParsedDialogue)
    assert items[12].speaker == "Alice"
    assert items[12].voice is None
    assert items[12].text == "A hidden compartment opened!"

    # 14. ParsedReturn
    assert isinstance(items[13], ParsedReturn)
    assert items[13].type == "return"

    # 15. ParsedLabel
    assert isinstance(items[14], ParsedLabel)
    assert items[14].name == "exit"

    # 16. ParsedNarration
    assert isinstance(items[15], ParsedNarration)
    assert items[15].text == "You head back to town."


def test_parser_label_auto_slug() -> None:
    """Verify label without explicit id is automatically slugified."""
    items = parse("## Mysterious Cavern Entrance")
    assert len(items) == 1
    assert isinstance(items[0], ParsedLabel)
    assert items[0].display_name == "Mysterious Cavern Entrance"
    assert items[0].name == "mysterious_cavern_entrance"


def test_parser_empty_label_errors() -> None:
    """Verify parser raises error on empty label definition or missing name/id."""
    with pytest.raises(ParseError) as ctx:
        parse("##    ")
    assert "Empty label definition" in str(ctx.value)

    with pytest.raises(ParseError) as ctx:
        parse("## Scene ---   ")
    assert "Empty label identifier" in str(ctx.value)

    with pytest.raises(ParseError) as ctx:
        parse("##    --- scene_id")
    assert "Empty label display name" in str(ctx.value)


@pytest.mark.parametrize(
    ("source", "expected_msg"),
    [
        (">   ", "Empty jump target"),
        (">", "Empty jump target"),
        (">\n", "Empty jump target"),
        (">>   ", "Empty call target"),
        (">>", "Empty call target"),
        ("~   ", "Empty hook name"),
        ("~", "Empty hook name"),
    ],
)
def test_parser_empty_targets_raise_errors(source: str, expected_msg: str) -> None:
    """Verify jump, call, and hook validate empty targets."""
    with pytest.raises(ParseError) as ctx:
        parse(source)
    assert expected_msg in str(ctx.value)


@pytest.mark.parametrize(
    "source",
    [
        "? This choice is missing a target",
        "## A --- a\n? Just some text\n",
    ],
)
def test_parser_invalid_choice_syntax(source: str) -> None:
    """Verify parser raises ParseError on malformed or targetless choice syntax."""
    with pytest.raises(ParseError) as ctx:
        parse(source)
    assert "Invalid choice syntax" in str(ctx.value)


def test_parser_choice_with_parentheses_in_text() -> None:
    """Verify choice text can contain parentheses and details."""
    items = parse("? Take (small) potion (take_potion)")
    assert len(items) == 1
    assert isinstance(items[0], ParsedChoiceSet)
    opt = items[0].options[0]
    assert opt.text == "Take (small) potion"
    assert opt.target == "take_potion"


def test_parser_comment_and_hash_handling() -> None:
    """Verify inline and standalone comments are stripped without breaking # in dialogue."""
    script = """
    # Standalone comment
    Alice: Hello! # Inline comment
    Bob: Take item #1 and color #ff0000 please.
    Charlie: I code in C# every day.
    """
    items = parse(script)
    assert len(items) == 3
    d0, d1, d2 = items[0], items[1], items[2]
    assert isinstance(d0, ParsedDialogue)
    assert isinstance(d1, ParsedDialogue)
    assert isinstance(d2, ParsedDialogue)
    assert d0.text == "Hello!"
    assert d1.text == "Take item #1 and color #ff0000 please."
    assert d2.speaker == "Charlie"
    assert d2.text == "I code in C# every day."


def test_parser_escaping() -> None:
    """Verify backslash escaping works for reserved symbols."""
    script = r"""
    Alice: Here is a number \#1 and a colon\: not a speaker.
    \- Not an append beat, but narration starting with hyphen.
    \? Not a choice option.
    \> Not a jump.
    """
    items = parse(script)
    assert len(items) == 2
    e0, e1 = items[0], items[1]
    assert isinstance(e0, ParsedDialogue)
    assert isinstance(e1, ParsedNarration)
    assert e0.text == "Here is a number #1 and a colon: not a speaker."
    assert (
        e1.text == "- Not an append beat, but narration starting with hyphen. "
        "? Not a choice option. > Not a jump."
    )


def test_parser_dialogue_emotion() -> None:
    """Verify character dialogue can have optional emotion tag."""
    items = parse("Alice (happy): Good morning, traveler!")
    assert len(items) == 1
    assert isinstance(items[0], ParsedDialogue)
    assert items[0].speaker == "Alice"
    assert items[0].emotion == "happy"
    assert items[0].text == "Good morning, traveler!"


def test_parser_non_dialogue_colons() -> None:
    """Verify lines with colons in timestamps or URLs are not treated as character dialogue."""
    script = """
    10:30 PM: the lights went out suddenly.
    Check http://example.com for more info.
    """
    items = parse(script)
    assert len(items) == 1
    assert isinstance(items[0], ParsedNarration)


def test_parser_lines_starting_with_single_angle_bracket() -> None:
    """Verify lines starting with single < are not silently dropped."""
    items = parse("<tag> text </tag>")
    assert len(items) == 1
    assert isinstance(items[0], ParsedNarration)
    assert items[0].text == "<tag> text </tag>"


def test_parse_iter_equivalence() -> None:
    """Verify parse_iter yields exactly identical AST items as parse.

    parse_iter is eager (not streaming): it parses the whole input before
    yielding, so equivalence with parse() is the pinned contract.
    """
    assert parse(SAMPLE_SCRIPT) == list(parse_iter(SAMPLE_SCRIPT))
    assert parse(INLINE_CHOICE_SCRIPT) == list(parse_iter(INLINE_CHOICE_SCRIPT))
    assert parse(SAMPLE_SCRIPT) == list(ScreenplayParser().parse_iter(SAMPLE_SCRIPT))
    assert parse(SAMPLE_SCRIPT, recovery=True) == list(
        parse_iter(SAMPLE_SCRIPT, recovery=True)
    )


def test_character_quoted_attributes_with_spaces() -> None:
    script = '@character hero "Hero" title="The Great Magician" color="#ff0000" role="Protagonist and Leader"'
    items = list(parse_iter(script))
    assert len(items) == 1
    char = items[0]
    assert isinstance(char, ParsedCharacter)
    assert char.id == "hero"
    assert char.name == "Hero"
    attr_dict = dict(char.attrs)
    assert attr_dict.get("title") == "The Great Magician"
    assert attr_dict.get("color") == "#ff0000"
    assert attr_dict.get("role") == "Protagonist and Leader"


INLINE_CHOICE_SCRIPT = """\
## Tavern --- tavern
Bartender: What will it be?

? Order an ale
    $ gold -= 3
    Bartender: Coming right up.
? Ask for water
    Bartender: Suit yourself.

Narrator: You settle by the fire.
"""


def test_parser_attaches_indented_block_to_option() -> None:
    items = parse(INLINE_CHOICE_SCRIPT)
    assert [item.type for item in items] == ["label", "dialogue", "choice_set", "dialogue"]

    choice_set = items[2]
    assert isinstance(choice_set, ParsedChoiceSet)
    assert len(choice_set.options) == 2

    first = choice_set.options[0]
    assert first.text == "Order an ale"
    assert first.target is None
    assert first.is_inline
    assert len(first.body) == 2
    assert isinstance(first.body[0], ParsedSet)
    assert first.body[0].target == "gold"
    assert isinstance(first.body[1], ParsedDialogue)
    assert first.body[1].text == "Coming right up."

    second = choice_set.options[1]
    assert second.target is None
    assert len(second.body) == 1
    assert isinstance(second.body[0], ParsedDialogue)

    assert first.line_number == 4
    assert first.body[0].line_number == 5
    assert first.body[1].line_number == 6
    assert second.line_number == 7


def test_parser_nested_inline_blocks() -> None:
    script = """## Outer --- outer
? Reaction
    Alice: first
    ? Nested
        Bob: deep
    Alice: back
"""
    items = parse(script)
    cs1 = items[1]
    assert isinstance(cs1, ParsedChoiceSet)
    outer = cs1.options[0]
    assert [item.type for item in outer.body] == ["dialogue", "choice_set", "dialogue"]
    nested_cs = outer.body[1]
    assert isinstance(nested_cs, ParsedChoiceSet)
    nested_option = nested_cs.options[0]
    assert nested_option.text == "Nested"
    assert nested_option.target is None
    assert [item.type for item in nested_option.body] == ["dialogue"]
    nested_d = nested_option.body[0]
    assert isinstance(nested_d, ParsedDialogue)
    assert nested_d.text == "deep"


def test_inline_option_with_condition() -> None:
    items = parse("""## S --- s
? Sneak in if has_key
    Narrator: You slip inside.
""")
    cs = items[1]
    assert isinstance(cs, ParsedChoiceSet)
    opt = cs.options[0]
    assert opt.text == "Sneak in"
    assert opt.condition == "has_key"
    assert len(opt.body) == 1


def test_target_and_block_combination_rejected() -> None:
    with pytest.raises(ParseError) as ctx:
        parse("## A --- a\n? Go (somewhere)\n    Alice: hi\n")
    assert "cannot combine" in str(ctx.value)


def test_inline_block_with_comments_and_blank_lines() -> None:
    script = """\
## Tavern --- tavern
? Order
    # first comment
    $ gold -= 3

    # second comment
    Bartender: Coming up.
? Leave
    > nowhere
"""
    items = parse(script)
    choice_set = items[1]
    assert isinstance(choice_set, ParsedChoiceSet)
    assert len(choice_set.options) == 2
    first = choice_set.options[0]
    assert len(first.body) == 2
    assert first.body[0].type == "set"
    assert first.body[1].type == "dialogue"


def test_inline_block_with_tabs_and_spaces() -> None:
    script = "## A --- a\n? Choice\n    $ a = 1\n\t$ b = 2\n"
    items = parse(script)
    cs = items[1]
    assert isinstance(cs, ParsedChoiceSet)
    opt = cs.options[0]
    assert len(opt.body) == 2
    b0, b1 = opt.body[0], opt.body[1]
    assert isinstance(b0, ParsedSet)
    assert b0.target == "a"
    assert isinstance(b1, ParsedSet)
    assert b1.target == "b"


def test_deeply_nested_inline_choices() -> None:
    """Parser and scene lowering must cleanly handle deeply nested choice trees (up to depth 50)."""
    depth = 50
    lines = ["## start"]
    for d in range(depth):
        indent = "    " * d
        lines.append(f"{indent}? Option depth {d}")
        lines.append(f"{indent}    Alice: Dialogue at level {d}")

    script = "\n".join(lines)
    items = parse(script)
    assert len(items) == 2  # ParsedLabel + ParsedChoiceSet
    assert isinstance(items[1], ParsedChoiceSet)

    graph = to_graph(items)
    assert len(graph.anonymous_scenes()) == depth
    assert graph.entry == "start"


# Empty Screenplay Lines
def test_parser_empty_and_whitespace_input() -> None:
    """Parsing empty or whitespace-only strings produces empty AST list."""
    assert parse("") == []
    assert parse("   \n\n\t  \n   \r\n") == []


def test_parser_consecutive_blank_lines_flush_properly() -> None:
    """Multiple consecutive empty lines between statements flush narration properly."""
    script = """
    Line 1 narration.


    Line 2 narration.



    Alice: Hello!
    """
    items = parse(script)
    assert len(items) == 3

    assert isinstance(items[0], ParsedNarration)
    assert items[0].text == "Line 1 narration."

    assert isinstance(items[1], ParsedNarration)
    assert items[1].text == "Line 2 narration."

    assert isinstance(items[2], ParsedDialogue)
    assert items[2].speaker == "Alice"
    assert items[2].text == "Hello!"


# Unmatched Braces
def test_parser_unclosed_voice_tag_handled_gracefully() -> None:
    """Unclosed {voice: tag does not crash parser; treated as regular text."""
    script = "Alice: {voice:alice_01 Unclosed voice tag line"
    items = parse(script)
    assert len(items) == 1

    assert isinstance(items[0], ParsedDialogue)
    assert items[0].speaker == "Alice"
    assert items[0].voice is None
    assert items[0].text == "{voice:alice_01 Unclosed voice tag line"


def test_parser_unclosed_inline_markup_tags() -> None:
    """Unclosed formatting braces in dialogue and narration parse without error."""
    script = """
    Alice: Hello {b bold without closing brace
    Bob: Another {color=#ff0000 unclosed color
    A chill {size=20 runs down the spine.
    """
    items = parse(script)
    assert len(items) == 3

    assert isinstance(items[0], ParsedDialogue)
    assert items[0].text == "Hello {b bold without closing brace"

    assert isinstance(items[1], ParsedDialogue)
    assert items[1].text == "Another {color=#ff0000 unclosed color"

    assert isinstance(items[2], ParsedNarration)
    assert items[2].text == "A chill {size=20 runs down the spine."

    lone_items = parse("Alice: Closing brace } without open { or matched {}")
    assert len(lone_items) == 1
    assert isinstance(lone_items[0], ParsedDialogue)
    assert lone_items[0].text == "Closing brace } without open { or matched {}"


def test_parser_jump_with_special_characters_and_numbers() -> None:
    """Jump targets with hyphens, underscores, dots, and numbers parse cleanly."""
    script = """
    > scene-part-2
    > 100_intro_scene
    > chapter.1.sub
    """
    items = parse(script)
    assert len(items) == 3

    assert isinstance(items[0], ParsedJump)
    assert items[0].target == "scene-part-2"

    assert isinstance(items[1], ParsedJump)
    assert items[1].target == "100_intro_scene"

    assert isinstance(items[2], ParsedJump)
    assert items[2].target == "chapter.1.sub"


def test_parser_jump_with_inline_comment() -> None:
    """Jump statement followed by inline comment strips comment cleanly."""
    script = "> target_scene # jump to target scene"
    items = parse(script)
    assert len(items) == 1

    assert isinstance(items[0], ParsedJump)
    assert items[0].target == "target_scene"


@pytest.mark.parametrize(
    ("script", "expected_types", "expected_substrings"),
    [
        pytest.param(
            """
            ## 第一章 --- chapter_1
            Alice: こんにちは、旅人さん。
            Bob (smile): やあ！
            桜の花びらが静かに風に舞っている。
            - そして、夜が明けた。
            / 新しい一日が始まる。
            ~ 背景 "神社"
            ? 探索する (explore)
            ? 立ち去る (leave)
            """,
            ["label", "dialogue", "dialogue", "narration", "append", "fresh_box", "hook", "choice_set"],
            ["第一章", "こんにちは、旅人さん。", "やあ！", "桜の花びらが静かに風に舞っている。", "そして、夜が明けた。", "新しい一日が始まる。", '背景 "神社"', "探索する", "立ち去る"],
            id="cjk",
        ),
        pytest.param(
            """
            Eleonore (tres_emu): C'est magnifique, mon cher ami!
            Muller (frohlich): Wunderbar!
            El niño corrió hacia la cabaña.
            """,
            ["dialogue", "dialogue", "narration"],
            ["C'est magnifique, mon cher ami!", "Wunderbar!", "El niño corrió hacia la cabaña."],
            id="european_accents",
        ),
        pytest.param(
            "Tatyana (joy): Здравствуйте, добро пожаловать!",
            ["dialogue"],
            ["Tatyana", "Здравствуйте, добро пожаловать!"],
            id="cyrillic",
        ),
        pytest.param(
            """
            A gentle breeze 🍃 whispers through the grove ✨.
            ? Attack with sword ⚔️ (attack)
            ? Defend with shield 🛡️ (defend)
            """,
            ["narration", "choice_set"],
            ["🍃", "✨", "⚔️", "🛡️"],
            id="emoji_symbols",
        ),
    ],
)
def test_parser_unicode_scripts(
    script: str, expected_types: list[str], expected_substrings: list[str]
) -> None:
    """Parser supports CJK, accented European, Cyrillic, and emoji/symbol scripts."""
    items = parse(script)
    assert [it.type for it in items] == expected_types
    serialized = repr(items)
    for sub in expected_substrings:
        assert sub in serialized


def test_ast_source_span_tracking() -> None:
    """AST items track exact 0-based column ranges (start_col, end_col)."""
    script = """\
    ## Start --- start_label
    Alice (happy): Hello world! # greeting
        Bob: Hey Alice.
    A quiet breeze passes through the trees.
    ? Choose red (red_scene)
    ? Choose blue (blue_scene)
    > next_scene
    >> subroutine_call
    <<
    ~ fade_in
    - continued speech
    / fresh text box
    $ score += 10
    @default affinity = 5
    @character hero "Protagonist" class=mage
    """
    items = parse(script)
    label = items[0]
    assert isinstance(label, ParsedLabel)
    assert label.start_col == 4
    assert label.end_col == 28

    alice = items[1]
    assert isinstance(alice, ParsedDialogue)
    assert alice.start_col == 4
    assert alice.end_col == 31  # before inline comment

    bob = items[2]
    assert isinstance(bob, ParsedDialogue)
    assert bob.start_col == 8
    assert bob.end_col == 23

    narration = items[3]
    assert isinstance(narration, ParsedNarration)
    assert narration.start_col == 4
    assert narration.end_col == 44

    choices = items[4]
    assert isinstance(choices, ParsedChoiceSet)
    assert choices.start_col == 4
    assert choices.options[0].start_col == 4
    assert choices.options[0].end_col == 28
    assert choices.options[1].start_col == 4
    assert choices.options[1].end_col == 30

    jump = items[5]
    assert isinstance(jump, ParsedJump)
    assert jump.start_col == 4
    assert jump.end_col == 16

    call = items[6]
    assert isinstance(call, ParsedCall)
    assert call.start_col == 4
    assert call.end_col == 22

    ret = items[7]
    assert isinstance(ret, ParsedReturn)
    assert ret.start_col == 4
    assert ret.end_col == 6

    hook = items[8]
    assert isinstance(hook, ParsedHook)
    assert hook.start_col == 4
    assert hook.end_col == 13

    append = items[9]
    assert isinstance(append, ParsedAppend)
    assert append.start_col == 4
    assert append.end_col == 22

    fresh = items[10]
    assert isinstance(fresh, ParsedFreshBox)
    assert fresh.start_col == 4
    assert fresh.end_col == 20

    set_stmt = items[11]
    assert isinstance(set_stmt, ParsedSet)
    assert set_stmt.start_col == 4
    assert set_stmt.end_col == 17

    default_stmt = items[12]
    assert isinstance(default_stmt, ParsedDefault)
    assert default_stmt.start_col == 4
    assert default_stmt.end_col == 25

    char_stmt = items[13]
    assert isinstance(char_stmt, ParsedCharacter)
    assert char_stmt.start_col == 4
    assert char_stmt.end_col == 44


def test_ast_recovery_error_spans() -> None:
    """Recovery mode populates start_col and end_col on ParsedError."""
    script = "    @unknown_directive foo"
    items = parse(script, recovery=True)
    assert len(items) == 1
    err = items[0]
    assert isinstance(err, ParsedError)
    assert err.start_col == 4
    assert err.end_col == 26


def test_inline_comment_quote_and_apostrophe_handling() -> None:
    """Verify runtime parse() and parse_with_tokens() share quote-aware comment stripping."""
    from eager.script import parse_with_tokens

    script = (
        'Alice: Welcome to "#1 Diner"\n'
        'Alice: "Hello # world" # real comment\n'
        "Alice: It's fine # another comment\n"
        "Alice: It's Bob's # third comment\n"
    )
    items = parse(script)
    result = parse_with_tokens(script)
    assert items == result.items
    assert len(items) == 4
    assert isinstance(items[0], ParsedDialogue)
    assert items[0].text == 'Welcome to "#1 Diner"'
    assert isinstance(items[1], ParsedDialogue)
    assert items[1].text == '"Hello # world"'
    assert isinstance(items[2], ParsedDialogue)
    assert items[2].text == "It's fine"
    assert isinstance(items[3], ParsedDialogue)
    assert items[3].text == "It's Bob's"

    comments = [s.value for s in result.spans if s.kind == "comment"]
    assert comments == ["# real comment", "# another comment", "# third comment"]


def test_parse_with_tokens_inline_block_and_recovery() -> None:
    """Verify parse_with_tokens() preserves exact columns in inline blocks and recovers errors."""
    from eager.script import parse_with_tokens

    script = "## Start --- start\n? Choose\n\tAlice: Inside tab block\n\t$ invalid %%%\n\t> start\n"
    result = parse_with_tokens(script, recovery=True)
    speakers = [s for s in result.spans if s.kind == "speaker"]
    assert len(speakers) == 1
    assert speakers[0].start_line == 2
    assert speakers[0].start_col == 1
    assert speakers[0].end_col == 6

    errors = [it for it in result.items if isinstance(it, ParsedError)]
    assert len(errors) == 1
    assert errors[0].line_number == 4


def test_parser_choice_edge_cases_and_recovery_cascade() -> None:
    # 1. Blank lines between choice options split them into separate ParsedChoiceSet items
    script_blanks = "## Start --- start\n? First (a)\n\n? Second (b)\n"
    items_blanks = parse(script_blanks)
    choice_sets = [it for it in items_blanks if isinstance(it, ParsedChoiceSet)]
    assert len(choice_sets) == 2

    # 2. Recovery mode must not cascade forever after an indented comment under an empty '?'
    script_recovery = (
        "## Start --- start\n"
        "? Broken option\n"
        "    # indented comment\n"
        "Alice: Next line should still parse\n"
    )
    recovered = parse(script_recovery, recovery=True)
    errors = [it for it in recovered if isinstance(it, ParsedError)]
    dialogues = [it for it in recovered if isinstance(it, ParsedDialogue)]
    assert len(errors) == 1
    assert len(dialogues) == 1
    assert dialogues[0].text == "Next line should still parse"

    # 3. English 'if' inside choice prose must not be hijacked as a condition
    script_prose = "## Start --- start\n? Ask if she is okay\n    Alice: I'm fine.\n"
    prose_items = parse(script_prose)
    prose_choices = [it for it in prose_items if isinstance(it, ParsedChoiceSet)]
    assert len(prose_choices) == 1
    assert prose_choices[0].options[0].text == "Ask if she is okay"
    assert prose_choices[0].options[0].condition is None


def test_inline_choice_menus_separated_by_blank_lines_do_not_merge() -> None:
    script = "## Start --- start\n? First A\n    Alice: A\n\n? Second B\n    Alice: B\n"
    items = parse(script)
    choice_sets = [it for it in items if isinstance(it, ParsedChoiceSet)]
    assert len(choice_sets) == 2
    assert choice_sets[0].options[0].text == "First A"
    assert choice_sets[1].options[0].text == "Second B"


def test_inline_choice_preserves_malformed_condition_for_validation() -> None:
    script = "## Start --- start\n? Open door if a === b\n    Alice: Opened\n"
    items = parse(script)
    choice_sets = [it for it in items if isinstance(it, ParsedChoiceSet)]
    assert len(choice_sets) == 1
    assert choice_sets[0].options[0].text == "Open door"
    assert choice_sets[0].options[0].condition == "a === b"
    res = validate(items)
    assert not res.is_valid
    assert any("Invalid choice condition" in e.message for e in res.errors)


def test_bare_character_and_directive_word_boundaries() -> None:
    items = parse("@character alice\n## Start --- start\nAlice: Hi\n")
    chars = [it for it in items if isinstance(it, ParsedCharacter)]
    assert len(chars) == 1
    assert chars[0].id == "alice"
    assert chars[0].name == "alice"

    with pytest.raises(ParseError, match="Unknown directive '@default_x'"):
        parse("@default_x = 1\n## Start --- start\nHi\n")


def test_tab_indented_inline_block_ast_columns() -> None:
    script = "## Start --- start\n? Go\n\tAlice: Hello\n"
    items = parse(script)
    choice_sets = [it for it in items if isinstance(it, ParsedChoiceSet)]
    dlg = choice_sets[0].options[0].body[0]
    assert isinstance(dlg, ParsedDialogue)
    assert dlg.start_col == 1


def test_project_config_defaults(tmp_path: Path) -> None:
    non_existent = tmp_path / "game.toml"
    cfg = ProjectConfig.load(non_existent)
    assert cfg.title == "Untitled Project"
    assert cfg.virtual_width == 1920
    assert cfg.virtual_height == 1080


def test_project_config_load(tmp_path: Path) -> None:
    toml_path = tmp_path / "game.toml"
    toml_path.write_text(
        """
[game]
title = "My Epic VN"
version = "1.2.3"
author = "Dev"
entry_script = "act1.es"

[window]
width = 1280
height = 720
""",
        encoding="utf-8",
    )
    cfg = ProjectConfig.load(toml_path)
    assert cfg.title == "My Epic VN"
    assert cfg.version == "1.2.3"
    assert cfg.author == "Dev"
    assert cfg.entry_script == "act1.es"
    assert cfg.virtual_width == 1280
    assert cfg.virtual_height == 720


def test_compile_time_hook_parsing_and_validation() -> None:
    from eager.script import ParsedHook, parse, validate

    items = parse(
        "## Start --- start\n"
        "~ show alice happy at left with fade duration=0.5\n"
        "~ show alice duration=abc\n"
        "~ move alice to right easing=nonexistent_easing\n"
        "~ bg forest with bogus_trans\n"
        "~ fade_in color=nothex\n"
    )
    hooks = [it for it in items if isinstance(it, ParsedHook)]
    assert len(hooks) == 5
    assert hooks[0].command == "show"
    assert hooks[0].parsed_args is not None
    assert hooks[0].parsed_args.positional == ("alice", "happy")
    assert hooks[0].parsed_args.at == "left"
    assert hooks[0].parsed_args.with_ == "fade"
    assert hooks[0].parsed_args.get_float("duration") == 0.5

    res = validate(items)
    codes = [w.code for w in res.warnings]
    assert codes.count("W_INVALID_HOOK_ARG") == 4


def test_parser_emits_hierarchical_if_block_nodes_directly() -> None:
    from eager.script import IfBlockNode, ParsedElif, ParsedElse, ParsedEnd, ParsedIf

    script = (
        "## Start --- start\n"
        "@if x > 0\n"
        "Alice: Positive\n"
        "@else\n"
        "? Choose\n"
        "    @if y\n"
        "        Alice: Nested in choice\n"
        "    @end\n"
        "@end\n"
    )
    items = parse(script)
    assert items == list(parse_iter(script))
    assert not any(
        isinstance(it, (ParsedIf, ParsedElif, ParsedElse, ParsedEnd)) for it in items
    )
    if_nodes = [it for it in items if isinstance(it, IfBlockNode)]
    assert len(if_nodes) == 1
    assert if_nodes[0].is_closed
    choice_set = if_nodes[0].else_body[0]
    assert isinstance(choice_set, ParsedChoiceSet)
    assert isinstance(choice_set.options[0].body[0], IfBlockNode)


def test_parser_unclosed_if_closes_before_next_label_and_hoists_recovery_errors() -> None:
    from eager.script import IfBlockNode

    script = (
        "## First --- first\n"
        "@if cond\n"
        "    $ broken %%%\n"
        "## Second --- second\n"
        "Bob: Safe\n"
    )
    items = parse(script, recovery=True)
    errors = [it for it in items if isinstance(it, ParsedError)]
    labels = [it for it in items if isinstance(it, ParsedLabel)]
    if_nodes = [it for it in items if isinstance(it, IfBlockNode)]
    assert len(errors) == 1
    assert [lbl.name for lbl in labels] == ["first", "second"]
    assert len(if_nodes) == 1
    assert not if_nodes[0].is_closed


def test_inline_choice_trailing_var_bracket_is_text_not_meta() -> None:
    # "? Go to [place]" must keep [place] for runtime interpolation; only
    # key=value bracket groups are choice metadata.
    script = (
        "## Start --- start\n"
        "? Go to [place]\n"
        "    Narrator: Going.\n"
        "? Hurry [timeout=5]\n"
        "    Narrator: Hurrying.\n"
    )
    items = parse(script)
    choice_set = next(it for it in items if isinstance(it, ParsedChoiceSet))
    texts = [opt.text for opt in choice_set.options]
    assert texts == ["Go to [place]", "Hurry"]
    assert choice_set.options[1].timeout == 5.0
