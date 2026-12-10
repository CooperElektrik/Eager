"""Directed scene graph model and transformation for Eager-Script screenplay AST."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from eager.script.ast import ParsedItem
    from eager.script.ir import VmInstruction

__all__ = [
    "EdgeKind",
    "SceneEdge",
    "SceneGraph",
    "SceneNode",
    "anon_scene_id",
    "parse_graph",
    "to_graph",
]


class EdgeKind(str, Enum):
    """Transition kind for directed scene transitions."""

    JUMP = "jump"
    CALL = "call"
    CHOICE = "choice"


def anon_scene_id(
    scene_id: str, index: int, existing_nodes: Mapping[str, SceneNode] | None = None
) -> str:
    """Build a unique id for an anonymous scene lowered from an inline choice block."""
    base = f"{scene_id}__anon_{index}"
    if not existing_nodes or base not in existing_nodes:
        return base
    counter = 2
    while f"{base}_{counter}" in existing_nodes:
        counter += 1
    return f"{base}_{counter}"


@dataclass(frozen=True, slots=True)
class SceneNode:
    """A scene (label block) in the narrative graph."""

    id: str
    display_name: str
    line_number: int
    body: tuple[ParsedItem, ...]
    speakers: tuple[str, ...]
    hooks: tuple[str, ...]
    is_anonymous: bool = False
    instructions: tuple[VmInstruction, ...] = ()

    def __post_init__(self) -> None:
        if not self.instructions and self.body:
            from eager.script.ir import compile_scene_ir

            object.__setattr__(self, "instructions", compile_scene_ir(self.body, self.id))


@dataclass(frozen=True, slots=True)
class SceneEdge:
    """A directed transition between scenes."""

    source: str
    target: str
    kind: EdgeKind | str
    label: str | None
    line_number: int
    condition: str | None = None


@dataclass(frozen=True, slots=True)
class SceneGraph:
    """Directed graph of narrative scenes and transitions."""

    entry: str | None
    nodes: dict[str, SceneNode]
    edges: tuple[SceneEdge, ...]
    preamble: tuple[ParsedItem, ...]
    characters: dict[str, Any] = field(default_factory=dict)
    defaults: tuple[ParsedItem, ...] = ()
    _outgoing: dict[str, tuple[str, ...]] = field(init=False, repr=False, compare=False)
    _incoming: dict[str, tuple[str, ...]] = field(init=False, repr=False, compare=False)
    _line_to_scene: dict[int, str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        outgoing: dict[str, dict[str, None]] = {}
        incoming: dict[str, dict[str, None]] = {}
        line_map: dict[int, str] = {}
        for edge in self.edges:
            outgoing.setdefault(edge.source, {})[edge.target] = None
            incoming.setdefault(edge.target, {})[edge.source] = None
        for nid, node in self.nodes.items():
            if not node.is_anonymous and node.line_number > 0:
                line_map.setdefault(node.line_number, nid)
            for instr in node.instructions:
                if instr.source_line > 0 and (node.is_anonymous or instr.source_line not in line_map):
                    line_map[instr.source_line] = instr.source_scene_id or nid
        object.__setattr__(self, "_outgoing", {k: tuple(v) for k, v in outgoing.items()})
        object.__setattr__(self, "_incoming", {k: tuple(v) for k, v in incoming.items()})
        object.__setattr__(self, "_line_to_scene", line_map)

    def scene_for_line(self, line_number: int) -> str | None:
        """Return the scene (or anonymous inline scene) owning 1-based *line_number*."""
        return self._line_to_scene.get(line_number)

    def successors(self, node_id: str) -> list[str]:
        return list(self._outgoing.get(node_id, ()))

    def predecessors(self, node_id: str) -> list[str]:
        return list(self._incoming.get(node_id, ()))

    def reachable_from(self, node_id: str) -> set[str]:
        if node_id not in self.nodes:
            return set()
        visited, queue = {node_id}, deque([node_id])
        while queue:
            for nxt in self._outgoing.get(queue.popleft(), ()):
                if nxt in self.nodes and nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        return visited

    def is_reachable(self, node_id: str) -> bool:
        return bool(self.entry) and node_id in self.reachable_from(self.entry)

    def dead_ends(self) -> list[str]:
        return [
            nid
            for nid, node in self.nodes.items()
            if not node.is_anonymous and not self._outgoing.get(nid)
        ]

    def hubs(self, threshold: int = 2) -> list[str]:
        return [nid for nid in self.nodes if len(self._incoming.get(nid, ())) >= threshold]

    def branching_points(self) -> list[str]:
        return [nid for nid in self.nodes if len(self._outgoing.get(nid, ())) > 1]

    def anonymous_scenes(self) -> list[str]:
        return [nid for nid, node in self.nodes.items() if node.is_anonymous]

    def terminal_scenes(self) -> list[str]:
        from eager.script.ast import IfBlockNode, ParsedReturn

        def _has_return(items: Sequence[ParsedItem]) -> bool:
            for item in items:
                if isinstance(item, ParsedReturn):
                    return True
                if isinstance(item, IfBlockNode) and (
                    any(_has_return(br.body) for br in item.branches)
                    or _has_return(item.else_body)
                ):
                    return True
            return False

        reachable = self.reachable_from(self.entry) if self.entry else set()
        return [
            nid
            for nid in self.nodes
            if nid in reachable
            and not self._outgoing.get(nid)
            and not _has_return(self.nodes[nid].body)
        ]


def _process_scene_body(
    body: Sequence[ParsedItem], scene_id: str, nodes: dict[str, SceneNode], edges: list[SceneEdge]
) -> tuple[tuple[ParsedItem, ...], tuple[str, ...], tuple[str, ...]]:
    """Lower inline choices into anonymous scenes while keeping hierarchical ``IfBlockNode``s."""
    from eager.script.ast import (
        IfBlockNode,
        IfBranch,
        ParsedCall,
        ParsedChoiceSet,
        ParsedDialogue,
        ParsedElif,
        ParsedElse,
        ParsedEnd,
        ParsedHook,
        ParsedJump,
        ParsedReturn,
    )

    speakers: list[str] = []
    hooks: list[str] = []
    anon_counter = 0

    def _combine_cond(levels: tuple[str, ...]) -> str | None:
        if not levels:
            return None
        return levels[0] if len(levels) == 1 else " and ".join(f"({c})" for c in levels)

    def _walk(items: Sequence[ParsedItem], cond_levels: tuple[str, ...]) -> tuple[ParsedItem, ...]:
        nonlocal anon_counter
        out: list[ParsedItem] = []
        active = _combine_cond(cond_levels)

        for item in items:
            if isinstance(item, (ParsedElif, ParsedElse, ParsedEnd)):
                continue
            if isinstance(item, IfBlockNode):
                priors: list[str] = []
                new_branches: list[IfBranch] = []
                for branch in item.branches:
                    parts = [f"not ({p})" for p in priors] + [branch.condition]
                    branch_cond = (
                        parts[0] if len(parts) == 1 else " and ".join(f"({p})" for p in parts)
                    )
                    new_body = _walk(branch.body, cond_levels + (branch_cond,))
                    new_branches.append(replace(branch, body=new_body))
                    priors.append(branch.condition)
                new_else: tuple[ParsedItem, ...] = ()
                if item.else_body:
                    parts = [f"not ({p})" for p in priors]
                    if parts:
                        else_cond = (
                            parts[0] if len(parts) == 1 else " and ".join(f"({p})" for p in parts)
                        )
                        new_else = _walk(item.else_body, cond_levels + (else_cond,))
                    else:
                        new_else = _walk(item.else_body, cond_levels)
                out.append(replace(item, branches=tuple(new_branches), else_body=new_else))
            elif isinstance(item, (ParsedJump, ParsedCall)):
                out.append(item)
                kind = EdgeKind.JUMP if isinstance(item, ParsedJump) else EdgeKind.CALL
                edges.append(
                    SceneEdge(
                        scene_id, item.target, kind, None, item.line_number, condition=active
                    )
                )
            elif isinstance(item, ParsedChoiceSet):
                resolved_opts: list[Any] = []
                for opt in item.options:
                    opt_cond = (
                        (f"{active} and ({opt.condition})" if opt.condition else active)
                        if active
                        else opt.condition
                    )
                    if opt.body:
                        anon_counter += 1
                        anon_id = anon_scene_id(scene_id, anon_counter, nodes)
                        edges.append(
                            SceneEdge(
                                scene_id,
                                anon_id,
                                EdgeKind.CHOICE,
                                opt.text,
                                opt.line_number,
                                condition=opt_cond,
                            )
                        )
                        ab, asp, ahk = _process_scene_body(opt.body, anon_id, nodes, edges)
                        nodes[anon_id] = SceneNode(
                            anon_id,
                            opt.text,
                            opt.line_number,
                            ab + (ParsedReturn(line_number=opt.line_number),),
                            asp,
                            ahk,
                            True,
                        )
                        resolved_opts.append(replace(opt, target=anon_id))
                    else:
                        if opt.target is not None:
                            edges.append(
                                SceneEdge(
                                    scene_id,
                                    opt.target,
                                    EdgeKind.CHOICE,
                                    opt.text,
                                    opt.line_number,
                                    condition=opt_cond,
                                )
                            )
                        resolved_opts.append(opt)
                out.append(replace(item, options=tuple(resolved_opts)))
            else:
                out.append(item)
                if isinstance(item, ParsedDialogue):
                    speakers.append(item.speaker)
                elif isinstance(item, ParsedHook):
                    hooks.append(item.hook_name)
        return tuple(out)

    lowered = _walk(body, ())
    return lowered, tuple(dict.fromkeys(speakers)), tuple(dict.fromkeys(hooks))


def to_graph(items: Sequence[ParsedItem] | Iterable[ParsedItem]) -> SceneGraph:
    """Build a SceneGraph from a sequence or iterator of parsed AST items."""
    from eager.script.ast import (
        ParsedCharacter,
        ParsedDefault,
        ParsedInclude,
        ParsedLabel,
        ParseError,
    )

    preamble: list[ParsedItem] = []
    characters: dict[str, Any] = {}
    defaults: list[ParsedDefault] = []
    first_label: ParsedLabel | None = None
    scene_order: list[tuple[ParsedLabel, list[ParsedItem]]] = []
    current_body: list[ParsedItem] = []

    for item in items:
        if getattr(item, "type", "") == "error" or isinstance(item, ParsedInclude):
            continue
        if type(item) is ParsedLabel:
            if first_label is not None:
                scene_order.append((first_label, current_body))
                current_body = []
            first_label = item
        elif isinstance(item, ParsedCharacter) and first_label is None:
            characters[item.id.lower()] = {
                "name": item.name,
                "attrs": dict(item.attrs),
                "line_number": item.line_number,
            }
            preamble.append(item)
        elif isinstance(item, ParsedDefault) and first_label is None:
            defaults.append(item)
            preamble.append(item)
        elif first_label is None:
            preamble.append(item)
        else:
            current_body.append(item)

    if first_label is None:
        return SceneGraph(
            entry=None,
            nodes={},
            edges=(),
            preamble=tuple(preamble),
            characters=characters,
            defaults=tuple(defaults),
        )

    scene_order.append((first_label, current_body))
    nodes: dict[str, SceneNode] = {}
    edges: list[SceneEdge] = []
    for label, body in scene_order:
        if label.name in nodes:
            raise ParseError(
                f"Duplicate scene label '{label.name}'",
                label.line_number,
                label.start_col,
                label.end_col,
            )
        lowered, speakers, hooks = _process_scene_body(body, label.name, nodes, edges)
        nodes[label.name] = SceneNode(
            label.name, label.display_name, label.line_number, lowered, speakers, hooks
        )
    return SceneGraph(
        entry=scene_order[0][0].name,
        nodes=nodes,
        edges=tuple(edges),
        preamble=tuple(preamble),
        characters=characters,
        defaults=tuple(defaults),
    )


def parse_graph(text: str) -> SceneGraph:
    """Parse screenplay text directly into a SceneGraph."""
    from eager.script.parser import parse

    return to_graph(parse(text))
