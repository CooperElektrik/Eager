"""Unit tests for hierarchical AST folding, compiled VM IR, and source-map lookup."""

from __future__ import annotations

from eager.script import (
    EmitDialogue,
    IfBlockNode,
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
