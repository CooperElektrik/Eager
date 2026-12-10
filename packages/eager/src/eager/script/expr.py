"""Safe expression evaluation engine for Eager-Script screenplay scripts."""

from __future__ import annotations

import ast
import functools
import operator
import re
from collections.abc import Callable, Mapping
from typing import Any

from eager.script.ast import EagerScriptError

__all__ = [
    "BUILTIN_EXPR_FUNCTIONS",
    "BUILTIN_EXPR_FUNCTION_NAMES",
    "PURE_BUILTIN_FUNCTIONS",
    "CompiledExpr",
    "ExprError",
    "compile_expr",
]


class ExprError(EagerScriptError):
    """Raised when an expression fails to compile or evaluate safely."""


_ALLOWED_OPERATORS: dict[type, Callable[..., Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
    ast.Not: operator.not_,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}

BUILTIN_EXPR_FUNCTIONS: tuple[tuple[str, str, str, str], ...] = (
    (
        "visited",
        "visited(label)",
        "visited('${1:scene_id}')",
        "Returns `True` if `scene_id` was visited during the current story session.",
    ),
    (
        "seen",
        "seen(label)",
        "seen('${1:scene_id}')",
        "Returns `True` if `scene_id` was ever visited across all playthroughs (persistent).",
    ),
    (
        "random",
        "random(a, b)",
        "random(${1:1}, ${2:10})",
        "Returns a pseudo-random number between `a` and `b` inclusive (integer when both arguments are ints; defaults `random()` -> int 0 or 1).",
    ),
    (
        "chance",
        "chance(p)",
        "chance(${1:0.5})",
        "Returns `True` with probability `p` (from `0.0` to `1.0`).",
    ),
    ("min", "min(a, b)", "min(${1:a}, ${2:b})", "Returns the smaller of two numbers."),
    ("max", "max(a, b)", "max(${1:a}, ${2:b})", "Returns the larger of two numbers."),
    ("abs", "abs(x)", "abs(${1:x})", "Returns the absolute value of `x`."),
    ("len", "len(x)", "len(${1:x})", "Returns the length of a string."),
    ("int", "int(x)", "int(${1:x})", "Converts `x` to an integer."),
    ("str", "str(x)", "str(${1:x})", "Converts `x` to a string."),
    ("round", "round(x)", "round(${1:x})", "Returns `x` rounded to the nearest integer."),
)
BUILTIN_EXPR_FUNCTION_NAMES: frozenset[str] = frozenset(
    name for name, _, _, _ in BUILTIN_EXPR_FUNCTIONS
)
PURE_BUILTIN_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "min": min,
    "max": max,
    "abs": abs,
    "len": len,
    "int": int,
    "str": str,
    "round": round,
}
_LITERAL_MAP = {"true": "True", "false": "False", "none": "None"}
_LITERAL_REGEX = re.compile(
    r'("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')|(?<![\.\w])\b(true|false|none)\b'
)


class CompiledExpr:
    """A compiled AST expression validated against the safe node whitelist."""

    def __init__(self, source: str, tree: ast.AST) -> None:
        self.source, self.tree = source, tree

    def evaluate(self, env: dict[str, Any]) -> Any:
        return _eval_node(self.tree, env)


@functools.lru_cache(maxsize=1024)
def compile_expr(src: str) -> CompiledExpr:
    """Compile and validate an expression string against the node whitelist."""
    if not (clean_src := src.strip()):
        raise ExprError("Empty expression")
    try:
        parsed = ast.parse(
            _LITERAL_REGEX.sub(
                lambda m: m.group(1) if m.group(1) is not None else _LITERAL_MAP[m.group(2)],
                clean_src,
            ),
            mode="eval",
        )
    except SyntaxError as e:
        raise ExprError(f"Expression syntax error: {e.msg}") from e
    _validate_node(parsed.body)
    return CompiledExpr(clean_src, parsed.body)


def _validate_node(node: ast.AST) -> None:
    if isinstance(node, (ast.Constant, ast.Name)):
        return
    if isinstance(node, ast.Attribute):
        if isinstance(node.value, ast.Name) and node.value.id == "persistent":
            if node.attr.startswith("_"):
                raise ExprError(f"Access to private or dunder attribute '{node.attr}' is forbidden")
            return
        raise ExprError(f"Attribute access '{getattr(node, 'attr', '')}' is forbidden")
    if isinstance(node, ast.UnaryOp):
        if type(node.op) not in _ALLOWED_OPERATORS:
            raise ExprError(f"Unary operator {type(node.op).__name__} is not allowed")
        _validate_node(node.operand)
    elif isinstance(node, ast.BinOp):
        if type(node.op) not in _ALLOWED_OPERATORS:
            raise ExprError(f"Binary operator {type(node.op).__name__} is not allowed")
        _validate_node(node.left)
        _validate_node(node.right)
    elif isinstance(node, ast.Compare):
        _validate_node(node.left)
        for op, comp in zip(node.ops, node.comparators):
            if type(op) not in _ALLOWED_OPERATORS:
                raise ExprError(f"Comparison operator {type(op).__name__} is not allowed")
            _validate_node(comp)
    elif isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ExprError("Calls to complex expressions or attributes are forbidden")
        if node.func.id not in BUILTIN_EXPR_FUNCTION_NAMES:
            raise ExprError(f"Function '{node.func.id}' is not in the whitelist")
        for sub in [*node.args, *(kw.value for kw in node.keywords)]:
            _validate_node(sub)
    elif isinstance(node, (ast.IfExp, ast.BoolOp, ast.List, ast.Tuple)):
        subs = (
            (node.test, node.body, node.orelse)
            if isinstance(node, ast.IfExp)
            else (node.values if isinstance(node, ast.BoolOp) else node.elts)
        )
        for sub in subs:
            _validate_node(sub)
    else:
        raise ExprError(f"AST node '{type(node).__name__}' is not allowed in expressions")


def _eval_node(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    # NOTE: bare Name resolves via `in`/`[]` while Call resolves via
    # `env.get(...)` below. StoryVM._EvalEnv relies on this split so VM
    # builtins (visited/seen/random/chance) win in call position even when
    # a user variable shadows the same name, while bare access still sees
    # the user variable. Do not unify the two lookups without updating
    # StoryVM._get_eval_env accordingly.
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise ExprError(f"Variable '{node.id}' is not defined")
    if isinstance(node, ast.Attribute):
        p = env.get("persistent")
        if p is None:
            return None
        try:
            return p.get(node.attr) if isinstance(p, Mapping) else getattr(p, node.attr)
        except AttributeError:
            return None
    if isinstance(node, ast.IfExp):
        return _eval_node(node.body if _eval_node(node.test, env) else node.orelse, env)
    if isinstance(node, ast.List):
        return [_eval_node(el, env) for el in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_eval_node(el, env) for el in node.elts)
    if isinstance(node, ast.BoolOp):
        is_and, res = isinstance(node.op, ast.And), isinstance(node.op, ast.And)
        for val in node.values:
            res = _eval_node(val, env)
            if (not res) if is_and else res:
                return res
        return res
    try:
        if isinstance(node, ast.UnaryOp):
            return _ALLOWED_OPERATORS[type(node.op)](_eval_node(node.operand, env))
        if isinstance(node, ast.BinOp):
            return _ALLOWED_OPERATORS[type(node.op)](
                _eval_node(node.left, env), _eval_node(node.right, env)
            )
        if isinstance(node, ast.Compare):
            left_val = _eval_node(node.left, env)
            for op, comp in zip(node.ops, node.comparators):
                comp_val = _eval_node(comp, env)
                if not _ALLOWED_OPERATORS[type(op)](left_val, comp_val):
                    return False
                left_val = comp_val
            return True
        if isinstance(node, ast.Call):
            assert isinstance(node.func, ast.Name)
            fn = PURE_BUILTIN_FUNCTIONS.get(node.func.id) or env.get(node.func.id)
            if fn is None:
                raise ExprError(
                    f"Function '{node.func.id}' is not provided in execution environment"
                )
            return fn(
                *[_eval_node(a, env) for a in node.args],
                **{kw.arg: _eval_node(kw.value, env) for kw in node.keywords if kw.arg is not None},
            )
    except ZeroDivisionError as exc:
        raise ExprError(f"Division by zero: {exc}") from exc
    except (ArithmeticError, TypeError, ValueError) as exc:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            raise ExprError(f"Function call '{node.func.id}' failed: {exc}") from exc
        kind = (
            "Unary"
            if isinstance(node, ast.UnaryOp)
            else ("Binary" if isinstance(node, ast.BinOp) else "Comparison")
        )
        raise ExprError(f"{kind} operation failed: {exc}") from exc
    raise ExprError(f"Unsupported node type: {type(node).__name__}")
