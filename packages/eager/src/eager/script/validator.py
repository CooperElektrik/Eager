"""Static validator for parsed Eager-Script screenplay AST."""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from eager.script.ast import ParsedItem

__all__ = ["ValidationError", "ValidationResult", "validate"]


@dataclass(frozen=True, slots=True)
class ValidationError:
    """Represents a validation issue (error or warning)."""

    message: str
    line_number: int
    level: str = "error"
    code: str = ""
    symbol: str | None = None


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Result of validating an Eager-Script script AST."""

    errors: tuple[ValidationError, ...]
    warnings: tuple[ValidationError, ...]

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0


_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PERSISTENT_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def _validate_set_target(target: str, line_number: int) -> ValidationError | None:
    if target.startswith("persistent."):
        key = target[11:]
        if not key or not _PERSISTENT_KEY_RE.match(key):
            return ValidationError(f"Invalid persistent variable target '{target}'", line_number)
        return None
    if not _IDENT_RE.match(target):
        return ValidationError(f"Invalid variable target '{target}'", line_number)
    return None


def validate(
    items: Sequence[ParsedItem],
    *,
    known_hooks: Collection[str] | None = None,
    warn_unknown_hooks: bool = False,
) -> ValidationResult:
    """Validate a parsed screenplay AST for broken links, duplicate labels, and issues."""
    from eager.core.hooks import BUILTIN_HOOK_NAMES, validate_hook_args
    from eager.script.ast import (
        EagerScriptError,
        ParsedCall,
        ParsedCharacter,
        ParsedChoiceSet,
        ParsedCondJump,
        ParsedDefault,
        ParsedDialogue,
        ParsedElif,
        ParsedElse,
        ParsedEnd,
        ParsedHook,
        ParsedIf,
        ParsedJump,
        ParsedLabel,
        ParsedLocalJump,
        ParsedNarration,
        ParsedReturn,
        ParsedSet,
    )
    from eager.script.expr import ExprError, compile_expr
    from eager.script.graph import to_graph

    errors: list[ValidationError] = []
    warnings: list[ValidationError] = []
    allowed_hooks: frozenset[str] = BUILTIN_HOOK_NAMES | frozenset(known_hooks or ())
    labels: dict[str, int] = {}
    references: list[tuple[str, int, str]] = []
    has_return = has_call = current_label_seen = False
    first_call_line = 0

    def _err(msg: str, line: int, code: str = "", symbol: str | None = None) -> None:
        errors.append(ValidationError(msg, line, "error", code=code, symbol=symbol))

    def _warn(msg: str, line: int, code: str = "", symbol: str | None = None) -> None:
        warnings.append(ValidationError(msg, line, "warning", code=code, symbol=symbol))

    def _check_expr(
        expr_src: str, line: int, context: str, prefix: str = "Invalid expression in "
    ) -> None:
        try:
            compile_expr(expr_src)
        except ExprError as e:
            _err(f"{prefix}{context}: {e}", line, code="E_INVALID_EXPR")

    _PREAMBLE_MSGS = {
        ParsedJump: "Jump statement ('>') must appear inside a scene, not in preamble",
        ParsedCall: "Call statement ('>>') must appear inside a scene, not in preamble",
        ParsedReturn: "Return statement ('<<') must appear inside a scene, not in preamble",
        ParsedDialogue: "Dialogue and narration must appear inside a scene, not in preamble",
        ParsedNarration: "Dialogue and narration must appear inside a scene, not in preamble",
        ParsedChoiceSet: "Choice menu ('?') must appear inside a scene, not in preamble",
        ParsedSet: "Variable set statement ('$') must appear inside a scene, not in preamble",
    }

    def _validate_block(block_items: Sequence[Any], *, is_inline: bool) -> None:
        nonlocal has_call, first_call_line, has_return, current_label_seen
        if_stack: list[list[Any]] = []  # [line_number, has_else]
        term_info: tuple[str, int] | None = None
        if_term_stack: list[tuple[str, int] | None] = []

        for item in block_items:
            if isinstance(item, ParsedLabel):
                term_info = None
                if_term_stack.clear()
                if current_label_seen and if_stack:
                    _err(
                        f"Unclosed @if block (started at line {if_stack[-1][0]}) before new scene label",
                        item.line_number,
                        code="E_UNCLOSED_IF",
                    )
                    if_stack.clear()
                current_label_seen = True
                if item.name in labels:
                    _err(
                        f"Duplicate label identifier '{item.name}' (previously defined at line {labels[item.name]})",
                        item.line_number,
                        code="E_DUPLICATE_LABEL",
                        symbol=item.name,
                    )
                else:
                    labels[item.name] = item.line_number
                continue
            if isinstance(item, ParsedIf):
                if term_info is not None:
                    _warn(
                        f"Unreachable code: statement after {term_info[0]} (line {term_info[1]}) will never execute",
                        item.line_number,
                    )
                if_term_stack.append(term_info)
                if is_inline:
                    term_info = None
                if not is_inline and not current_label_seen:
                    _err(
                        "@if block must appear inside a scene, not in preamble",
                        item.line_number,
                        code="E_PREAMBLE_STMT",
                    )
                _check_expr(item.expr_src, item.line_number, "condition" if is_inline else "@if")
                if_stack.append([item.line_number, False])
                continue
            if isinstance(item, ParsedElif):
                term_info = if_term_stack[-1] if if_term_stack else None
                if not if_stack:
                    _err("@elif without matching @if", item.line_number, code="E_UNMATCHED_BRANCH")
                elif if_stack[-1][1]:
                    _err("@elif cannot follow @else", item.line_number, code="E_UNMATCHED_BRANCH")
                else:
                    _check_expr(
                        item.expr_src, item.line_number, "condition" if is_inline else "@elif"
                    )
                continue
            if isinstance(item, ParsedElse):
                term_info = if_term_stack[-1] if if_term_stack else None
                if not if_stack:
                    _err("@else without matching @if", item.line_number, code="E_UNMATCHED_BRANCH")
                elif if_stack[-1][1]:
                    _err("Multiple @else clauses in single @if block", item.line_number)
                else:
                    if_stack[-1][1] = True
                continue
            if isinstance(item, ParsedEnd):
                term_info = if_term_stack.pop() if if_term_stack else None
                if not if_stack:
                    _err("@end without matching @if", item.line_number)
                else:
                    if_stack.pop()
                continue

            if term_info is not None:
                _warn(
                    f"Unreachable code: statement after {term_info[0]} (line {term_info[1]}) will never execute",
                    item.line_number,
                )
                if is_inline:
                    continue
            if (
                not is_inline
                and not current_label_seen
                and (p_msg := _PREAMBLE_MSGS.get(type(item)))
            ):
                _err(p_msg, item.line_number)
            if (
                not is_inline
                and current_label_seen
                and isinstance(item, (ParsedDefault, ParsedCharacter))
            ):
                directive = "@default" if isinstance(item, ParsedDefault) else "@character"
                _err(
                    f"{directive} directive must appear in preamble before any scene label",
                    item.line_number,
                    code="E_MISPLACED_DIRECTIVE",
                )

            if isinstance(item, ParsedJump):
                references.append((item.target, item.line_number, "jump"))
                term_info = ("jump", item.line_number)
            elif isinstance(item, ParsedCall):
                has_call = True
                first_call_line = first_call_line or item.line_number
                references.append((item.target, item.line_number, "call"))
            elif isinstance(item, ParsedReturn):
                has_return = True
                term_info = ("return ('<<')", item.line_number)
            elif isinstance(item, ParsedHook):
                cmd = item.command or (
                    item.hook_name.strip().split(None, 1)[0] if item.hook_name.strip() else ""
                )
                if warn_unknown_hooks and cmd and "[" not in cmd and cmd not in allowed_hooks:
                    _warn(
                        f"Unknown hook '{cmd}' (declare custom hooks under [extensions] in game.toml)",
                        item.line_number,
                    )
                if item.parsed_args is not None and "[" not in item.hook_name:
                    for msg in validate_hook_args(cmd, item.parsed_args):
                        _warn(msg, item.line_number, code="W_INVALID_HOOK_ARG")
            elif isinstance(item, ParsedChoiceSet):
                for opt in item.options:
                    if opt.target is not None:
                        references.append((opt.target, opt.line_number, "choice"))
                    if opt.condition:
                        _check_expr(
                            opt.condition,
                            opt.line_number,
                            f"'{opt.condition}'",
                            "Invalid choice condition ",
                        )
                    if opt.body:
                        _validate_block(opt.body, is_inline=True)
                if not any(opt.body for opt in item.options):
                    term_info = ("choice menu", item.line_number)
            elif isinstance(item, ParsedSet):
                if (target_err := _validate_set_target(item.target, item.line_number)) is not None:
                    errors.append(target_err)
                _check_expr(item.expr_src, item.line_number, "set statement")
            elif isinstance(item, ParsedDefault):
                _check_expr(item.expr_src, item.line_number, "@default")

        for line_num, _ in if_stack:
            _err(f"Unclosed @if block (started at line {line_num})", line_num, code="E_UNCLOSED_IF")

    _validate_block(items, is_inline=False)
    for target, line_num, ref_type in references:
        if target not in labels:
            _err(
                f"Undefined target label '{target}' in {ref_type}",
                line_num,
                code="E_UNDEFINED_LABEL",
                symbol=target,
            )
    if has_call and not has_return:
        _warn(
            "Subroutine call ('>>') found, but script contains no return ('<<')",
            first_call_line,
            code="W_UNRETURNED_CALL",
        )

    if labels and not errors:
        try:
            graph = to_graph(items)
        except EagerScriptError:
            graph = None
        if graph is not None and graph.entry:
            reachable = graph.reachable_from(graph.entry)
            ref_targets = {t for t, _, _ in references}
            for name, line_num in labels.items():
                if name == graph.entry:
                    continue
                if name not in ref_targets:
                    _warn(
                        f"Label '{name}' is defined but never targeted by any jump, call, or choice",
                        line_num,
                        code="W_UNUSED_LABEL",
                        symbol=name,
                    )
                elif name not in reachable:
                    _warn(
                        f"Label '{name}' is unreachable from the script entry point ('{graph.entry}')",
                        line_num,
                        code="W_UNREACHABLE_LABEL",
                        symbol=name,
                    )

            uncond_exits: dict[str, tuple[str, int]] = {}
            for sc in graph.nodes.values():
                if sc.is_anonymous:
                    continue
                has_branch = False
                for node in sc.body:
                    if isinstance(
                        node, (ParsedChoiceSet, ParsedReturn, ParsedCondJump, ParsedLocalJump)
                    ):
                        has_branch = True
                    elif (
                        isinstance(node, ParsedJump)
                        and not has_branch
                        and sc.id not in uncond_exits
                    ):
                        uncond_exits[sc.id] = (node.target, node.line_number)
            visited: set[str] = set()
            reported: set[frozenset[str]] = set()
            for start in labels:
                if start in visited:
                    continue
                path, path_idx, curr = [], {}, start
                while curr in uncond_exits:
                    target, _ = uncond_exits[curr]
                    if target not in labels:
                        break
                    if curr in path_idx:
                        cycle = path[path_idx[curr] :]
                        if (key := frozenset(cycle)) not in reported:
                            reported.add(key)
                            _warn(
                                f"Cyclical traversal detected: {' -> '.join(cycle + [curr])} (unconditional loop with no player choices or exit)",
                                uncond_exits[path[-1]][1],
                                code="W_CYCLE",
                            )
                        break
                    if curr in visited:
                        break
                    visited.add(curr)
                    path_idx[curr] = len(path)
                    path.append(curr)
                    curr = target

    return ValidationResult(errors=tuple(errors), warnings=tuple(warnings))
