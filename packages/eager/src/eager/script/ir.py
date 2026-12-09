"""Compiled VM instruction IR for Eager-Script execution."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypeAlias

from eager.script.ast import (
    IfBlockNode,
    ParsedAppend,
    ParsedCall,
    ParsedChoiceSet,
    ParsedDialogue,
    ParsedFreshBox,
    ParsedHook,
    ParsedInput,
    ParsedItem,
    ParsedJump,
    ParsedNarration,
    ParsedReturn,
    ParsedRollback,
    ParsedSet,
)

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
