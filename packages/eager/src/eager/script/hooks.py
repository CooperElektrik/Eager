"""Re-export hook parser and declarative hook registry from eager.core.hooks."""

from __future__ import annotations

from eager.core.hooks import (
    BUILTIN_HOOK_NAMES,
    BUILTIN_HOOK_USAGE,
    BUILTIN_HOOKS,
    HOOK_SCHEMA,
    HookArgs,
    HookSpec,
    parse_hook_args,
)

__all__ = [
    "BUILTIN_HOOKS",
    "BUILTIN_HOOK_NAMES",
    "BUILTIN_HOOK_USAGE",
    "HOOK_SCHEMA",
    "HookArgs",
    "HookSpec",
    "parse_hook_args",
]
