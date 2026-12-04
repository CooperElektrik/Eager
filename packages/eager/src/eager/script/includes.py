"""Include resolution for multi-file Eager-Script screenplays."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

from eager.core.storage import safe_resolve
from eager.script.ast import EagerScriptError, ParsedChoiceSet, ParsedInclude, ParsedItem
from eager.script.parser import parse

logger = logging.getLogger(__name__)
__all__ = ["IncludeError", "discover_includes", "iter_ast_includes", "parse_file", "resolve_includes"]


class IncludeError(EagerScriptError):
    """Raised when an include cannot be resolved, is circular, or violates bounds."""


def _resolve_target(
    inc: ParsedInclude, base: Path, root: Path, visited: set[Path], *, missing_ok: bool = False
) -> Path | None:
    cand = (base / inc.path).resolve()
    rel = str(cand.relative_to(root.resolve())) if cand.is_relative_to(root.resolve()) else inc.path
    target = safe_resolve(root, rel, IncludeError, f"Line {inc.line_number}: @include")
    if not target.is_file():
        if missing_ok:
            return None
        msg = f"Line {inc.line_number}: Included file not found: '{inc.path}' (looked at {target})"
        logger.warning("%s", msg)
        raise IncludeError(msg)
    if target in visited:
        msg = f"Line {inc.line_number}: Circular include detected for '{inc.path}'"
        logger.warning("%s", msg)
        raise IncludeError(msg)
    logger.debug("Resolved @include %r -> %s", inc.path, target)
    return target


def resolve_includes(
    items: Sequence[ParsedItem],
    base_dir: Path | str,
    *,
    visited: set[Path] | None = None,
    root_dir: Path | str | None = None,
    included_paths: set[Path] | None = None,
    read_file: Callable[[Path], str] | None = None,
    get_ast: Callable[[Path], Sequence[ParsedItem]] | None = None,
) -> list[ParsedItem]:
    """Recursively resolve ParsedInclude items by parsing target files and inlining their AST items."""
    base_path = Path(base_dir).resolve()
    root_path = Path(root_dir).resolve() if root_dir is not None else base_path
    visited = set() if visited is None else visited
    reader = read_file or (lambda p: p.read_text(encoding="utf-8"))
    resolved: list[ParsedItem] = []

    for item in items:
        if isinstance(item, ParsedInclude):
            target = _resolve_target(item, base_path, root_path, visited)
            assert target is not None
            if included_paths is not None:
                included_paths.add(target)
            target_items = get_ast(target) if get_ast is not None else parse(reader(target))
            resolved.extend(
                resolve_includes(
                    target_items,
                    target.parent,
                    visited=visited | {target},
                    root_dir=root_path,
                    included_paths=included_paths,
                    read_file=reader,
                    get_ast=get_ast,
                )
            )
        elif isinstance(item, ParsedChoiceSet):
            new_opts = [
                replace(
                    opt,
                    body=tuple(
                        resolve_includes(
                            opt.body,
                            base_path,
                            visited=visited,
                            root_dir=root_path,
                            included_paths=included_paths,
                            read_file=reader,
                            get_ast=get_ast,
                        )
                    ),
                )
                if opt.body
                else opt
                for opt in item.options
            ]
            resolved.append(
                replace(item, options=tuple(new_opts))
                if any(n != o for n, o in zip(new_opts, item.options))
                else item
            )
        else:
            resolved.append(item)
    return resolved


def iter_ast_includes(items: Sequence[ParsedItem]) -> list[ParsedInclude]:
    found: list[ParsedInclude] = []
    for item in items:
        if isinstance(item, ParsedInclude):
            found.append(item)
        elif isinstance(item, ParsedChoiceSet):
            for opt in item.options:
                if opt.body:
                    found.extend(iter_ast_includes(opt.body))
    return found


_iter_ast_includes = iter_ast_includes


def discover_includes(
    file_path: Path | str, *, root_dir: Path | str | None = None, missing_ok: bool = False
) -> list[Path]:
    """Return the entry file followed by all transitively @included files in AST order."""
    entry = Path(file_path).resolve()
    if not entry.is_file():
        return []
    root_path = Path(root_dir).resolve() if root_dir is not None else entry.parent
    discovered: list[Path] = []
    visited: set[Path] = set()

    def walk(current: Path, active: set[Path]) -> None:
        if current in visited or not current.is_file():
            return
        visited.add(current)
        discovered.append(current)
        for inc in _iter_ast_includes(parse(current.read_text(encoding="utf-8"), recovery=True)):
            if (
                target := _resolve_target(
                    inc, current.parent, root_path, active, missing_ok=missing_ok
                )
            ) is not None:
                walk(target, active | {target})

    walk(entry, {entry})
    return discovered


def parse_file(
    file_path: Path | str,
    *,
    resolve_includes_flag: bool = True,
    root_dir: Path | str | None = None,
    included_paths: set[Path] | None = None,
) -> list[ParsedItem]:
    """Parse an .es screenplay file from disk, optionally expanding @include directives."""
    p = Path(file_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"File not found: {p}")
    items = parse(p.read_text(encoding="utf-8"))
    return (
        resolve_includes(
            items, p.parent, visited={p}, root_dir=root_dir, included_paths=included_paths
        )
        if resolve_includes_flag
        else items
    )
