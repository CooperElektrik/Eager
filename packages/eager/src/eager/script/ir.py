"""Compiled VM instruction IR for Eager-Script execution."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypeAlias

from eager.core.hooks import HookArgs
from eager.script.ast import (
    IfBlockNode,
    IfBranch,
    ParsedAppend,
    ParsedCall,
    ParsedCharacter,
    ParsedChoiceOption,
    ParsedChoiceSet,
    ParsedDefault,
    ParsedDialogue,
    ParsedElif,
    ParsedElse,
    ParsedEnd,
    ParsedError,
    ParsedFreshBox,
    ParsedHook,
    ParsedIf,
    ParsedInclude,
    ParsedInput,
    ParsedItem,
    ParsedJump,
    ParsedLabel,
    ParsedNarration,
    ParsedReturn,
    ParsedRollback,
    ParsedSet,
)

if TYPE_CHECKING:
    from eager.script.graph import SceneGraph

logger = logging.getLogger(__name__)

__all__ = [
    "Call",
    "CondJump",
    "EmitAppend",
    "EmitDialogue",
    "EmitFreshBox",
    "EmitHook",
    "EmitNarration",
    "EvalSet",
    "Jump",
    "LocalJump",
    "PromptChoice",
    "PromptChoiceOption",
    "PromptInput",
    "Return",
    "RollbackGuard",
    "VmInstruction",
    "compile_scene_ir",
    "try_load_cached_graph",
]


@dataclass(frozen=True, slots=True)
class EmitDialogue:
    speaker: str
    text: str
    voice: str | None
    emotion: str | None
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class EmitNarration:
    text: str
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class EmitAppend:
    text: str
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class EmitFreshBox:
    text: str
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class EmitHook:
    hook_name: str
    command: str
    parsed_args: Any
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class EvalSet:
    target: str
    op: str
    expr_src: str
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class CondJump:
    condition: str
    target_index: int
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class LocalJump:
    target_index: int
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class PromptChoiceOption:
    text: str
    target: str | None
    source_line: int
    condition: str | None = None


@dataclass(frozen=True, slots=True)
class PromptChoice:
    options: tuple[PromptChoiceOption, ...]
    source_line: int
    timeout: float | None = None
    default_index: int = 0
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class PromptInput:
    var_name: str
    prompt: str
    default: str
    max_length: int
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class Jump:
    target: str
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class Call:
    target: str
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class Return:
    source_line: int
    source_scene_id: str = ""


@dataclass(frozen=True, slots=True)
class RollbackGuard:
    mode: Literal["block", "fix"]
    source_line: int
    source_scene_id: str = ""


VmInstruction: TypeAlias = (
    EmitDialogue
    | EmitNarration
    | EmitAppend
    | EmitFreshBox
    | EmitHook
    | EvalSet
    | CondJump
    | LocalJump
    | PromptChoice
    | PromptInput
    | Jump
    | Call
    | Return
    | RollbackGuard
)


def compile_scene_ir(body: Sequence[ParsedItem], scene_id: str) -> tuple[VmInstruction, ...]:
    """Compile a hierarchical scene body into a sequence of :data:`VmInstruction` nodes."""
    out: list[VmInstruction] = []

    def _compile_if(node: IfBlockNode) -> None:
        end_jump_indices: list[int] = []
        has_else = bool(node.else_body)
        num_branches = len(node.branches)

        for idx, branch in enumerate(node.branches):
            cond_idx = len(out)
            out.append(CondJump(branch.condition, 0, branch.line_number, scene_id))
            _compile_items(branch.body)
            if has_else or idx < num_branches - 1:
                end_jump_indices.append(len(out))
                out.append(LocalJump(0, branch.line_number, scene_id))
            out[cond_idx] = CondJump(branch.condition, len(out), branch.line_number, scene_id)

        if has_else:
            _compile_items(node.else_body)

        end_target = len(out)
        for j_idx in end_jump_indices:
            lj = out[j_idx]
            assert isinstance(lj, LocalJump)
            out[j_idx] = LocalJump(end_target, lj.source_line, scene_id)

    def _compile_items(items: Sequence[ParsedItem]) -> None:
        for item in items:
            ln = item.line_number
            if isinstance(item, IfBlockNode):
                _compile_if(item)
            elif isinstance(item, ParsedDialogue):
                out.append(
                    EmitDialogue(item.speaker, item.text, item.voice, item.emotion, ln, scene_id)
                )
            elif isinstance(item, ParsedNarration):
                out.append(EmitNarration(item.text, ln, scene_id))
            elif isinstance(item, ParsedAppend):
                out.append(EmitAppend(item.text, ln, scene_id))
            elif isinstance(item, ParsedFreshBox):
                out.append(EmitFreshBox(item.text, ln, scene_id))
            elif isinstance(item, ParsedHook):
                out.append(EmitHook(item.hook_name, item.command, item.parsed_args, ln, scene_id))
            elif isinstance(item, ParsedSet):
                out.append(EvalSet(item.target, item.op, item.expr_src, ln, scene_id))
            elif isinstance(item, ParsedChoiceSet):
                opts = tuple(
                    PromptChoiceOption(opt.text, opt.target, opt.line_number, opt.condition)
                    for opt in item.options
                )
                out.append(PromptChoice(opts, ln, item.timeout, item.default_index, scene_id))
            elif isinstance(item, ParsedInput):
                out.append(
                    PromptInput(
                        item.var_name, item.prompt, item.default, item.max_length, ln, scene_id
                    )
                )
            elif isinstance(item, ParsedJump):
                out.append(Jump(item.target, ln, scene_id))
            elif isinstance(item, ParsedCall):
                out.append(Call(item.target, ln, scene_id))
            elif isinstance(item, ParsedReturn):
                out.append(Return(ln, scene_id))
            elif isinstance(item, ParsedRollback):
                out.append(RollbackGuard(item.mode, ln, scene_id))

    _compile_items(body)
    return tuple(out)


_IR_CACHE_FORMAT_VERSION = 1

_INSTRUCTION_TYPES: dict[str, type[Any]] = {
    cls.__name__: cls
    for cls in (
        EmitDialogue,
        EmitNarration,
        EmitAppend,
        EmitFreshBox,
        EmitHook,
        EvalSet,
        CondJump,
        LocalJump,
        PromptChoice,
        PromptInput,
        Jump,
        Call,
        Return,
        RollbackGuard,
    )
}

_PARSED_TYPES: dict[str, type[Any]] = {
    cls.__name__: cls
    for cls in (
        ParsedAppend,
        ParsedCall,
        ParsedCharacter,
        ParsedChoiceOption,
        ParsedChoiceSet,
        ParsedDefault,
        ParsedDialogue,
        ParsedElif,
        ParsedElse,
        ParsedEnd,
        ParsedError,
        ParsedFreshBox,
        ParsedHook,
        ParsedIf,
        ParsedInclude,
        ParsedInput,
        ParsedJump,
        ParsedLabel,
        ParsedNarration,
        ParsedReturn,
        ParsedRollback,
        ParsedSet,
        IfBlockNode,
    )
}

_HOOK_ARG_FIELDS = frozenset({"positional", "at", "with_", "to", "kwargs", "raw"})

# The exporter tags items as {"op": <type name>, **asdict(item)}. For
# EvalSet/ParsedSet the dataclass field also named "op" (the assignment
# operator, e.g. "=") overwrites the type tag, so those payloads are
# recognised by operator value + field signature instead.
_SET_OPERATORS = frozenset({"+=", "-=", "*=", "/=", "%=", "="})


def _hook_args_from_payload(value: dict[str, Any]) -> HookArgs | None:
    # "op" is the exporter's recursive type tag ("HookArgs"); ignore it.
    if not set(value) <= _HOOK_ARG_FIELDS | {"op"}:
        return None
    positional = value.get("positional", ())
    kwargs = value.get("kwargs", {})
    if not isinstance(positional, (list, tuple)) or not isinstance(kwargs, dict):
        return None
    return HookArgs(
        positional=tuple(positional),
        at=value.get("at"),
        with_=value.get("with_"),
        to=value.get("to"),
        kwargs=dict(kwargs),
        raw=str(value.get("raw", "") or ""),
    )


def _instruction_from_payload(payload: Any) -> VmInstruction | None:
    if not isinstance(payload, dict):
        return None
    cls = _INSTRUCTION_TYPES.get(str(payload.get("op", "")))
    if cls is None:
        if payload.get("op") in _SET_OPERATORS and {
            "target",
            "expr_src",
            "source_line",
            "source_scene_id",
        } <= set(payload):
            cls = EvalSet
        else:
            return None
    field_names = {f.name for f in fields(cls)}
    kwargs = {k: v for k, v in payload.items() if k in field_names}
    if cls is PromptChoice:
        raw_options = kwargs.get("options")
        if not isinstance(raw_options, list):
            return None
        option_fields = {f.name for f in fields(PromptChoiceOption)}
        options: list[PromptChoiceOption] = []
        for raw_option in raw_options:
            if not isinstance(raw_option, dict):
                return None
            try:
                options.append(
                    PromptChoiceOption(**{k: v for k, v in raw_option.items() if k in option_fields})
                )
            except TypeError:
                return None
        kwargs["options"] = tuple(options)
    elif cls is EmitHook and isinstance(kwargs.get("parsed_args"), dict):
        parsed_args = _hook_args_from_payload(kwargs["parsed_args"])
        if parsed_args is None:
            return None
        kwargs["parsed_args"] = parsed_args
    try:
        return cls(**kwargs)  # type: ignore[return-value]
    except TypeError:
        return None


def _parsed_choice_option_from_payload(payload: Any) -> ParsedChoiceOption | None:
    if not isinstance(payload, dict):
        return None
    field_names = {f.name for f in fields(ParsedChoiceOption)}
    kwargs = {k: v for k, v in payload.items() if k in field_names}
    # Nested bodies are type-tagged (exporter serializes recursively), so
    # they reconstruct faithfully via _parsed_item_from_payload.
    raw_body = kwargs.get("body")
    if raw_body is None:
        raw_body = []
    if not isinstance(raw_body, list):
        return None
    body_items: list[Any] = []
    for raw_item in raw_body:
        body_item = _parsed_item_from_payload(raw_item)
        if body_item is None:
            return None
        body_items.append(body_item)
    kwargs["body"] = tuple(body_items)
    try:
        return ParsedChoiceOption(**kwargs)
    except TypeError:
        return None


def _parsed_item_from_payload(payload: Any) -> ParsedItem | None:
    if not isinstance(payload, dict):
        return None
    cls = _PARSED_TYPES.get(str(payload.get("op", "")))
    if cls is None:
        if payload.get("op") in _SET_OPERATORS and {"target", "expr_src", "line_number"} <= set(payload):
            cls = ParsedSet
        else:
            return None
    field_names = {f.name for f in fields(cls)}
    kwargs = {k: v for k, v in payload.items() if k in field_names}
    if cls is ParsedCharacter:
        raw_attrs = kwargs.get("attrs", ())
        if not isinstance(raw_attrs, (list, tuple)):
            return None
        attrs: list[tuple[Any, ...]] = []
        for pair in raw_attrs:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                return None
            attrs.append((pair[0], pair[1]))
        kwargs["attrs"] = tuple(attrs)
    elif cls is ParsedHook and isinstance(kwargs.get("parsed_args"), dict):
        parsed_args = _hook_args_from_payload(kwargs["parsed_args"])
        if parsed_args is None:
            return None
        kwargs["parsed_args"] = parsed_args
    elif cls is ParsedChoiceSet:
        raw_options = kwargs.get("options")
        if not isinstance(raw_options, list):
            return None
        options: list[ParsedChoiceOption] = []
        for raw_option in raw_options:
            option = _parsed_choice_option_from_payload(raw_option)
            if option is None:
                return None
            options.append(option)
        kwargs["options"] = tuple(options)
    elif cls is ParsedChoiceOption:
        option = _parsed_choice_option_from_payload(payload)
        return option  # type: ignore[return-value]
    elif cls is IfBlockNode:
        # Branch/else bodies are type-tagged in the cache payload (exporter
        # serializes recursively), so they reconstruct via
        # _parsed_item_from_payload.
        def _reconstruct_items(raw_items: Any) -> tuple[Any, ...] | None:
            if raw_items is None:
                raw_items = []
            if not isinstance(raw_items, list):
                return None
            items: list[Any] = []
            for raw_item in raw_items:
                reconstructed = _parsed_item_from_payload(raw_item)
                if reconstructed is None:
                    return None
                items.append(reconstructed)
            return tuple(items)

        else_body = _reconstruct_items(kwargs.get("else_body"))
        malformed_clauses = _reconstruct_items(kwargs.get("malformed_clauses"))
        if else_body is None or malformed_clauses is None:
            return None
        raw_branches = kwargs.get("branches")
        if not isinstance(raw_branches, list):
            return None
        branches: list[IfBranch] = []
        for raw_branch in raw_branches:
            if not isinstance(raw_branch, dict):
                return None
            branch_body = _reconstruct_items(raw_branch.get("body"))
            if branch_body is None:
                return None
            try:
                branches.append(
                    IfBranch(
                        condition=str(raw_branch.get("condition", "")),
                        body=branch_body,
                        line_number=int(raw_branch.get("line_number", 0)),
                    )
                )
            except (TypeError, ValueError):
                return None
        kwargs["branches"] = tuple(branches)
        kwargs["else_body"] = else_body
        kwargs["malformed_clauses"] = malformed_clauses
    try:
        return cls(**kwargs)  # type: ignore[return-value]
    except TypeError:
        return None


def _characters_from_payload(value: Any) -> dict[str, Any] | None:
    if value is None:
        return {}
    if not isinstance(value, dict):
        return None
    characters: dict[str, Any] = {}
    for key, entry in value.items():
        if not isinstance(entry, dict):
            return None
        copied = dict(entry)
        attrs = copied.get("attrs")
        if attrs is not None:
            if not isinstance(attrs, dict):
                return None
            copied["attrs"] = dict(attrs)
        characters[str(key)] = copied
    return characters


def try_load_cached_graph(script_path: Path) -> SceneGraph | None:
    """Load a ``<script>.es.ir.json`` cache written by ``compile_script_ir_cache``.

    Returns ``None`` (never raises) when the cache is absent or invalid, so
    callers can fall back to ``parse_file`` + ``to_graph``. Validation: the
    payload must parse as a JSON object, ``format_version`` must equal 1,
    and ``source_sha256`` must match the SHA-256 of the current script
    bytes. The hash covers only the entry script (mirroring the exporter),
    not any ``@include``d files, so hot-reload paths must bypass this cache.

    ``characters`` is ``SceneGraph.characters``: a plain
    ``dict[str, {name, attrs, line_number}]`` (not ``CharacterConfig``
    objects), which round-trips through JSON losslessly. ``defaults`` and
    ``preamble`` are reconstructed from their ``{op, ...asdict}`` payloads;
    a payload item that cannot be reconstructed faithfully (unknown ``op``
    or untagged nested body) rejects the whole cache; ``EvalSet``/``ParsedSet``
    payloads, whose exporter ``op`` tag is clobbered by their own ``op``
    field, are recognised by operator value + field signature. Node
    ``body`` items are reconstructed from the exporter's ``body`` list;
    caches without a body list (written before body serialization) are
    rejected so callers fall back to parsing with a faithful body.
    """
    try:
        from eager.script.graph import EdgeKind, SceneEdge, SceneGraph, SceneNode

        resolved = Path(script_path).resolve()
        cache_path = resolved.with_name(f"{resolved.name}.ir.json")
        if not cache_path.is_file():
            logger.debug("No IR cache beside %s (looked at %s)", resolved, cache_path)
            return None
        source_bytes = resolved.read_bytes()
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            logger.warning("IR cache %s is not a JSON object; ignoring it", cache_path)
            return None
        format_version = payload.get("format_version")
        if format_version != _IR_CACHE_FORMAT_VERSION or isinstance(format_version, bool):
            logger.warning(
                "IR cache %s has unsupported format_version %r (expected %d); ignoring it",
                cache_path,
                format_version,
                _IR_CACHE_FORMAT_VERSION,
            )
            return None
        if payload.get("source_sha256") != hashlib.sha256(source_bytes).hexdigest():
            logger.warning(
                "IR cache %s source_sha256 does not match %s; ignoring it",
                cache_path,
                resolved,
            )
            return None

        raw_nodes = payload.get("nodes")
        if not isinstance(raw_nodes, dict):
            logger.warning("IR cache %s has no nodes object; ignoring it", cache_path)
            return None
        nodes: dict[str, SceneNode] = {}
        for node_id, node_data in raw_nodes.items():
            if not isinstance(node_data, dict):
                logger.warning("IR cache %s node %r is not an object; ignoring it", cache_path, node_id)
                return None
            raw_body = node_data.get("body")
            if not isinstance(raw_body, list):
                logger.warning(
                    "IR cache %s node %r has no body list (pre-body cache?); ignoring it",
                    cache_path,
                    node_id,
                )
                return None
            body_items: list[Any] = []
            for raw_item in raw_body:
                body_item = _parsed_item_from_payload(raw_item)
                if body_item is None:
                    logger.warning(
                        "IR cache %s node %r has an unknown/unreconstructable body item %r; ignoring it",
                        cache_path,
                        node_id,
                        raw_item.get("op") if isinstance(raw_item, dict) else raw_item,
                    )
                    return None
                body_items.append(body_item)
            raw_instructions = node_data.get("instructions", [])
            if not isinstance(raw_instructions, list):
                logger.warning(
                    "IR cache %s node %r instructions are not a list; ignoring it", cache_path, node_id
                )
                return None
            instructions: list[VmInstruction] = []
            for raw_instruction in raw_instructions:
                instruction = _instruction_from_payload(raw_instruction)
                if instruction is None:
                    logger.warning(
                        "IR cache %s node %r has an unknown/unreconstructable instruction %r; ignoring it",
                        cache_path,
                        node_id,
                        raw_instruction.get("op") if isinstance(raw_instruction, dict) else raw_instruction,
                    )
                    return None
                instructions.append(instruction)
            nodes[str(node_id)] = SceneNode(
                id=str(node_data.get("id", node_id)),
                display_name=str(node_data.get("display_name", "")),
                line_number=int(node_data.get("line_number", 0)),
                body=tuple(body_items),
                speakers=tuple(str(s) for s in node_data.get("speakers", [])),
                hooks=tuple(str(h) for h in node_data.get("hooks", [])),
                is_anonymous=bool(node_data.get("is_anonymous", False)),
                instructions=tuple(instructions),
            )

        raw_edges = payload.get("edges")
        if not isinstance(raw_edges, list):
            logger.warning("IR cache %s has no edges list; ignoring it", cache_path)
            return None
        edges: list[SceneEdge] = []
        for raw_edge in raw_edges:
            if not isinstance(raw_edge, dict):
                logger.warning("IR cache %s has a non-object edge; ignoring it", cache_path)
                return None
            edges.append(
                SceneEdge(
                    source=str(raw_edge.get("source", "")),
                    target=str(raw_edge.get("target", "")),
                    kind=EdgeKind(str(raw_edge.get("kind", ""))),
                    label=raw_edge.get("label"),
                    line_number=int(raw_edge.get("line_number", 0)),
                    condition=raw_edge.get("condition"),
                )
            )

        entry = payload.get("entry")
        if entry is not None and not isinstance(entry, str):
            logger.warning("IR cache %s entry is not a string; ignoring it", cache_path)
            return None
        characters = _characters_from_payload(payload.get("characters", {}))
        if characters is None:
            logger.warning("IR cache %s characters are malformed; ignoring it", cache_path)
            return None
        defaults: list[ParsedItem] = []
        for raw_item in payload.get("defaults", []):
            item = _parsed_item_from_payload(raw_item)
            if item is None:
                logger.warning(
                    "IR cache %s has an unreconstructable defaults item %r; ignoring it",
                    cache_path,
                    raw_item.get("op") if isinstance(raw_item, dict) else raw_item,
                )
                return None
            defaults.append(item)
        preamble: list[ParsedItem] = []
        for raw_item in payload.get("preamble", []):
            item = _parsed_item_from_payload(raw_item)
            if item is None:
                logger.warning(
                    "IR cache %s has an unreconstructable preamble item %r; ignoring it",
                    cache_path,
                    raw_item.get("op") if isinstance(raw_item, dict) else raw_item,
                )
                return None
            preamble.append(item)

        return SceneGraph(
            entry=entry,
            nodes=nodes,
            edges=tuple(edges),
            preamble=tuple(preamble),
            characters=characters,
            defaults=tuple(defaults),
        )
    except Exception as exc:  # noqa: BLE001 - cache load must never raise
        logger.warning("Failed to load IR cache for %s: %s", script_path, exc)
        return None
