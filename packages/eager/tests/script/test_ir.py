"""Unit tests for hierarchical AST folding, compiled VM IR, and source-map lookup."""

from __future__ import annotations

import eager.script
import eager.script.ast as script_ast
from eager.script import (
    CondJump,
    EmitDialogue,
    IfBlockNode,
    LocalJump,
    build_ast_tree,
    parse,
    parse_graph,
)
from eager.vm.runtime import StoryVM


def test_build_ast_tree_folds_if_elif_else() -> None:
    items = parse(
        "## Start --- start\n"
        "@if score > 5\n"
        "Narrator: High\n"
        "@elif score > 0\n"
        "Narrator: Mid\n"
        "@else\n"
        "Narrator: Low\n"
        "@end\n"
    )
    tree = build_ast_tree(items)
    if_nodes = [n for n in tree if isinstance(n, IfBlockNode)]
    assert len(if_nodes) == 1
    node = if_nodes[0]
    assert len(node.branches) == 2
    assert node.branches[0].condition == "score > 5"
    assert node.branches[1].condition == "score > 0"
    assert len(node.else_body) == 1


def test_scene_graph_ir_and_scene_for_line() -> None:
    graph = parse_graph(
        "## Start --- start\n"
        "Alice: Hello\n"
        "? Go inside\n"
        "    Narrator: Inside choice\n"
    )
    start_node = graph.nodes["start"]
    assert isinstance(start_node.instructions[0], EmitDialogue)
    assert start_node.instructions[0].source_line == 2
    assert start_node.instructions[0].source_scene_id == "start"

    assert graph.scene_for_line(2) == "start"
    assert graph.scene_for_line(4) == "start__anon_1"

    vm = StoryVM(graph)
    ev1 = vm.step()  # SceneEnterEvent
    ev2 = vm.step()  # DialogueEvent
    assert ev1 is not None and ev2 is not None
    assert ev2.type == "dialogue"


def test_parsed_cond_and_local_jump_removed_from_ast() -> None:
    assert not hasattr(script_ast, "ParsedCondJump")
    assert not hasattr(script_ast, "ParsedLocalJump")
    assert not hasattr(eager.script, "ParsedCondJump")
    assert not hasattr(eager.script, "ParsedLocalJump")


def test_compile_scene_ir_lowers_nested_if_blocks_and_executes() -> None:
    script = """\
@default a = False
@default b = True

## Start --- start
@if a
    Narrator: Branch A
@elif b
    @if a
        Narrator: Nested A
    @else
        Narrator: Nested Else
    @end
@else
    Narrator: Branch Else
@end
Narrator: After
"""
    graph = parse_graph(script)
    start = graph.nodes["start"]
    assert any(isinstance(node, IfBlockNode) for node in start.body)
    assert any(isinstance(instr, CondJump) for instr in start.instructions)
    assert any(isinstance(instr, LocalJump) for instr in start.instructions)

    vm = StoryVM(graph)
    vm.step()  # SceneEnterEvent
    ev1 = vm.step()
    ev2 = vm.step()
    assert ev1 is not None and getattr(ev1, "text", None) == "Nested Else"
    assert ev2 is not None and getattr(ev2, "text", None) == "After"
