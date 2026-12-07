"""Unit tests for SceneGraph model and transformation."""

import pytest

from eager.script import (
    IfBlockNode,
    ParsedChoiceSet,
    ParsedDialogue,
    ParsedHook,
    ParsedNarration,
    ParsedReturn,
    parse,
    parse_graph,
    parse_iter,
    to_graph,
)

SAMPLE_SCRIPT = """
## Courtyard --- courtyard

Narrator: Rain pours down against the stone pavement.
- You pull your cloak tighter around your shoulders.

Guard: Who goes there? State your business.

? Announce yourself peacefully (peaceful_entry)
? Draw your sword (combat_start)

## Peaceful Entry --- peaceful_entry
~ play_chime
Guard: Welcome, traveler. Enter freely.
> finish

## Combat Start --- combat_start
Guard (angry): You will regret this!
>> trigger_combat
> finish

## Finished --- finish
Narrator: The gates close behind you.
"""

SUBROUTINE_SCRIPT = """
## Main --- main
Hero: We need to inspect this artifact.
>> inspect_item
> the_end

## Inspect Item --- inspect_item
Narrator: A shimmering ancient relic.
~ glow_effect
<<

## The End --- the_end
Narrator: Done.
"""


def test_basic_graph_construction() -> None:
    graph = parse_graph(SAMPLE_SCRIPT)

    assert graph.entry == "courtyard"
    assert len(graph.nodes) == 4
    assert "courtyard" in graph.nodes
    assert "peaceful_entry" in graph.nodes
    assert "combat_start" in graph.nodes
    assert "finish" in graph.nodes

    # Check node attributes
    cy = graph.nodes["courtyard"]
    assert cy.id == "courtyard"
    assert cy.display_name == "Courtyard"
    assert cy.line_number == 2
    assert cy.speakers == ("Narrator", "Guard")
    assert cy.hooks == ()
    assert len(cy.body) > 0

    pe = graph.nodes["peaceful_entry"]
    assert pe.speakers == ("Guard",)
    assert pe.hooks == ("play_chime",)

    # Check edges
    assert len(graph.edges) == 5

    choice_edges = [e for e in graph.edges if e.kind == "choice"]
    assert len(choice_edges) == 2
    assert choice_edges[0].source == "courtyard"
    assert choice_edges[0].target == "peaceful_entry"
    assert choice_edges[0].label == "Announce yourself peacefully"

    assert choice_edges[1].source == "courtyard"
    assert choice_edges[1].target == "combat_start"
    assert choice_edges[1].label == "Draw your sword"

    call_edges = [e for e in graph.edges if e.kind == "call"]
    assert len(call_edges) == 1
    assert call_edges[0].source == "combat_start"
    assert call_edges[0].target == "trigger_combat"

    jump_edges = [e for e in graph.edges if e.kind == "jump"]
    assert len(jump_edges) == 2


def test_preamble() -> None:
    script_with_preamble = """
# Script setup
Once upon a time, before the story began...
~ init_system

## Chapter 1 --- ch1
Alice: Hello!
"""
    graph = parse_graph(script_with_preamble)
    assert graph.entry == "ch1"
    assert len(graph.preamble) == 2
    assert isinstance(graph.preamble[0], ParsedNarration)
    assert isinstance(graph.preamble[1], ParsedHook)


def test_successors_and_predecessors() -> None:
    graph = parse_graph(SAMPLE_SCRIPT)

    assert graph.successors("courtyard") == ["peaceful_entry", "combat_start"]
    assert graph.successors("peaceful_entry") == ["finish"]
    assert graph.successors("finish") == []

    assert graph.predecessors("finish") == ["peaceful_entry", "combat_start"]
    assert graph.predecessors("courtyard") == []


def test_reachability() -> None:
    script = """
## Start --- start
> branch_a

## Branch A --- branch_a
> finish

## Orphan Scene --- orphan
> finish

## Finish --- finish
Narrator: Done.
"""
    graph = parse_graph(script)
    assert graph.entry == "start"

    assert graph.is_reachable("start")
    assert graph.is_reachable("branch_a")
    assert graph.is_reachable("finish")
    assert not graph.is_reachable("orphan")

    assert graph.reachable_from("start") == {"start", "branch_a", "finish"}
    assert graph.reachable_from("orphan") == {"orphan", "finish"}
    assert graph.reachable_from("non_existent") == set()


def test_dead_ends_and_terminals() -> None:
    graph = parse_graph(SAMPLE_SCRIPT)
    assert graph.dead_ends() == ["finish"]
    assert graph.terminal_scenes() == ["finish"]

    # In a script with subroutines
    sub_graph = parse_graph(SUBROUTINE_SCRIPT)
    # inspect_item has no outgoing jump/choice, but ends with << (return)
    assert sub_graph.dead_ends() == ["inspect_item", "the_end"]
    # inspect_item is a subroutine returning, so terminal_scenes should only be the_end
    assert sub_graph.terminal_scenes() == ["the_end"]


def test_hubs_and_branching_points() -> None:
    graph = parse_graph(SAMPLE_SCRIPT)
    # finish has in-degree 2
    assert graph.hubs(threshold=2) == ["finish"]
    assert graph.hubs(threshold=3) == []

    # courtyard has 2 successors; combat_start has 2 successors (trigger_combat, finish)
    assert graph.branching_points() == ["courtyard", "combat_start"]


def test_empty_and_preamble_only_graph() -> None:
    empty_graph = to_graph([])
    assert empty_graph.entry is None
    assert empty_graph.nodes == {}
    assert empty_graph.edges == ()
    assert empty_graph.preamble == ()

    preamble_graph = parse_graph("Narrator: Just some narration without scenes.")
    assert preamble_graph.entry is None
    assert preamble_graph.nodes == {}
    assert preamble_graph.edges == ()
    assert len(preamble_graph.preamble) == 1


def test_to_graph_from_iterator() -> None:
    graph_from_list = parse_graph(SAMPLE_SCRIPT)
    graph_from_iter = to_graph(parse_iter(SAMPLE_SCRIPT))
    assert graph_from_list == graph_from_iter


INLINE_CHOICE_GRAPH_SCRIPT = """\
## Tavern --- tavern
Bartender: What will it be?
? Order an ale
    $ gold -= 3
    Bartender: Coming right up.
? Ask for water
    Bartender: Suit yourself.
Narrator: You settle by the fire.
> nightfall

## Nightfall --- nightfall
Narrator: The night deepens.
"""


def test_lowered_nodes_and_edges() -> None:
    graph = parse_graph(INLINE_CHOICE_GRAPH_SCRIPT)
    assert graph.anonymous_scenes() == ["tavern__anon_1", "tavern__anon_2"]

    anon = graph.nodes["tavern__anon_1"]
    assert anon.is_anonymous
    assert anon.display_name == "Order an ale"
    assert anon.speakers == ("Bartender",)
    assert isinstance(anon.body[-1], ParsedReturn)

    # Option targets are rewritten to the anonymous scene ids.
    choice_set = next(
        item for item in graph.nodes["tavern"].body if isinstance(item, ParsedChoiceSet)
    )
    assert choice_set.options[0].target == "tavern__anon_1"
    assert choice_set.options[1].target == "tavern__anon_2"

    choice_edges = [e for e in graph.edges if e.kind == "choice"]
    assert len(choice_edges) == 2
    assert choice_edges[0].target == "tavern__anon_1"
    assert choice_edges[0].label == "Order an ale"


def test_successors_and_terminals() -> None:
    graph = parse_graph(INLINE_CHOICE_GRAPH_SCRIPT)
    assert "tavern__anon_1" in graph.successors("tavern")
    # Anonymous scenes return to the menu, so they are not terminal scenes or dead ends.
    assert "tavern__anon_1" not in graph.terminal_scenes()
    assert "tavern__anon_1" not in graph.dead_ends()
    assert "nightfall" in graph.terminal_scenes()


def test_anonymous_jump_inside_block_leaves_scene() -> None:
    script = """\
## A --- a
? Go
    > b

## B --- b
Narrator: done
"""
    graph = parse_graph(script)
    anon_id = graph.anonymous_scenes()[0]
    jump_edges = [e for e in graph.edges if e.source == anon_id and e.kind == "jump"]
    assert len(jump_edges) == 1
    assert jump_edges[0].target == "b"


def test_nested_inline_blocks_lower_recursively() -> None:
    script = """\
## Outer --- outer
? Reaction
    Alice: first
    ? Nested
        Bob: deep
    Alice: back
"""
    graph = parse_graph(script)
    assert sorted(graph.anonymous_scenes()) == ["outer__anon_1", "outer__anon_1__anon_1"]
    assert graph.nodes["outer__anon_1__anon_1"].is_anonymous


def test_inline_choice_anon_ids_stable_across_line_edits() -> None:
    base = """\
## Intro | intro
? "Go left"
    Narrator: Left.
? "Go right"
    Narrator: Right.
"""
    edited = """\
## Intro | intro
# Added comment

# Another blank line above
? "Go left"
    Narrator: Left.
? "Go right"
    Narrator: Right.
"""
    assert parse_graph(base).anonymous_scenes() == parse_graph(edited).anonymous_scenes()


def test_graph_elif_else_cumulative_condition_accumulation() -> None:
    script = """
## Main --- main
@if a
    > scene_a
@elif b
    > scene_b
@elif c
    > scene_c
@else
    > scene_d
@end
"""
    graph = parse_graph(script)
    edges = {e.target: e.condition for e in graph.edges if e.kind == "jump"}

    assert edges["scene_a"] == "a"
    assert edges["scene_b"] == "(not (a)) and (b)"
    assert edges["scene_c"] == "(not (a)) and (not (b)) and (c)"
    assert edges["scene_d"] == "(not (a)) and (not (b)) and (not (c))"


def test_unclosed_if_block_flushes_body_to_scene_graph() -> None:
    # During live editing in IDE/LSP, script may end before @end
    script = """
## Main --- main
Alice: Hello
@if a
    Alice: Inside unclosed if
"""
    graph = parse_graph(script)
    main_node = graph.nodes["main"]
    if_nodes = [b for b in main_node.body if isinstance(b, IfBlockNode)]
    assert len(if_nodes) == 1
    assert not if_nodes[0].is_closed
    assert any(
        isinstance(b, ParsedDialogue) and b.text == "Inside unclosed if"
        for b in if_nodes[0].branches[0].body
    )


def test_scene_node_preserves_if_block_and_lowers_nested_inline_choices() -> None:
    script = """
## Main --- main
@if score > 5
    ? High option
        Alice: High inline
@else
    ? Low option
        Alice: Low inline
    <<
@end
"""
    graph = parse_graph(script)
    main_node = graph.nodes["main"]
    if_nodes = [b for b in main_node.body if isinstance(b, IfBlockNode)]
    assert len(if_nodes) == 1
    if_node = if_nodes[0]
    assert isinstance(if_node.branches[0].body[0], ParsedChoiceSet)
    assert if_node.branches[0].body[0].options[0].target == "main__anon_1"
    assert isinstance(if_node.else_body[0], ParsedChoiceSet)
    assert if_node.else_body[0].options[0].target == "main__anon_2"
    assert main_node.speakers == ()
    assert graph.nodes["main__anon_1"].speakers == ("Alice",)
    assert "main__anon_1" in graph.nodes
    assert "main__anon_2" in graph.nodes
    choice_edges = {e.target: e.condition for e in graph.edges if e.kind == "choice"}
    assert choice_edges["main__anon_1"] == "score > 5"
    assert choice_edges["main__anon_2"] == "not (score > 5)"
    assert "main" not in graph.terminal_scenes()


def test_stray_top_level_elif_else_end_do_not_truncate_scene() -> None:
    script = "## Start --- start\n@elif True\n@else\n@end\nAlice: Still here!\n"
    graph = to_graph(parse(script))
    body = graph.nodes["start"].body
    assert any(isinstance(item, ParsedDialogue) and item.text == "Still here!" for item in body)


def test_duplicate_scene_labels_raise_parse_error() -> None:
    from eager.script.ast import ParseError

    script = "## Intro --- intro\nFirst\n## Intro Again --- intro\nSecond\n"
    with pytest.raises(ParseError, match="Duplicate scene label 'intro'"):
        parse_graph(script)


def test_misplaced_default_and_character_not_hoisted_from_scene() -> None:
    script = "## Start --- start\n@default x = 1\n@character alice \"Alice\"\nHi\n"
    graph = parse_graph(script)
    assert graph.defaults == ()
    assert graph.characters == {}
