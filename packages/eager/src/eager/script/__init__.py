"""Eager-Script screenplay DSL parser and AST library."""

from __future__ import annotations

import sys as _sys

import eager.script.ast as _ast
from eager.script.ast import (
    AstNode,
    EagerScriptError,
    ParsedAppend,
    ParsedCall,
    ParsedCharacter,
    ParsedChoiceOption,
    ParsedChoiceSet,
    ParsedCondJump,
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
    ParsedLocalJump,
    ParsedNarration,
    ParsedReturn,
    ParsedSet,
    ParseError,
    ProjectConfig,
)
from eager.script.graph import EdgeKind, SceneEdge, SceneGraph, SceneNode, parse_graph, to_graph
from eager.script.hooks import BUILTIN_HOOK_NAMES, BUILTIN_HOOKS, HookArgs, parse_hook_args
from eager.script.includes import IncludeError, discover_includes, parse_file, resolve_includes
from eager.script.parser import (
    CHARACTER_PATTERN,
    CHOICE_INLINE_PATTERN,
    CHOICE_PATTERN,
    DEFAULT_PATTERN,
    ELIF_PATTERN,
    ELSE_PATTERN,
    END_PATTERN,
    IF_PATTERN,
    INCLUDE_PATTERN,
    SET_PATTERN,
    SPEAKER_PATTERN,
    ScreenplayParser,
    parse,
    parse_iter,
    parse_with_tokens,
    slugify,
)
from eager.script.tokens import ParseResult, TokenSpan
from eager.script.validator import ValidationError, ValidationResult, validate

_sys.modules.setdefault("eager.script.project", _ast)

__version__ = "0.9.0"

__all__ = [
    "BUILTIN_HOOKS", "BUILTIN_HOOK_NAMES", "CHARACTER_PATTERN", "CHOICE_INLINE_PATTERN",
    "CHOICE_PATTERN", "DEFAULT_PATTERN", "ELIF_PATTERN", "ELSE_PATTERN", "END_PATTERN",
    "IF_PATTERN", "INCLUDE_PATTERN", "SET_PATTERN", "SPEAKER_PATTERN", "AstNode",
    "EagerScriptError", "EdgeKind", "HookArgs", "IncludeError", "ParseError", "ParseResult",
    "ParsedAppend", "ParsedCall", "ParsedCharacter", "ParsedChoiceOption", "ParsedChoiceSet",
    "ParsedCondJump", "ParsedDefault", "ParsedDialogue", "ParsedElif", "ParsedElse",
    "ParsedEnd", "ParsedError", "ParsedFreshBox", "ParsedHook", "ParsedIf", "ParsedInclude",
    "ParsedInput", "ParsedItem", "ParsedJump", "ParsedLabel", "ParsedLocalJump",
    "ParsedNarration", "ParsedReturn", "ParsedSet", "ProjectConfig", "SceneEdge",
    "SceneGraph", "SceneNode", "ScreenplayParser", "TokenSpan", "ValidationError",
    "ValidationResult", "__version__", "discover_includes", "parse", "parse_file",
    "parse_graph", "parse_hook_args", "parse_iter", "parse_with_tokens", "resolve_includes",
    "slugify", "to_graph", "validate",
]
