"""AST node definitions and project configuration for Eager-Script. (Nodes carry no to_dict/from_dict serialization helpers.)"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, ClassVar, Literal, Protocol, TypeAlias, runtime_checkable


class EagerScriptError(Exception):
    """Base exception for all errors raised within eager.script."""


class ParseError(EagerScriptError):
    """Raised when screenplay syntax is invalid."""

    line_number: int
    start_col: int
    end_col: int

    def __init__(
        self, message: str, line_number: int, start_col: int = 0, end_col: int = 0
    ) -> None:
        super().__init__(f"Line {line_number}: {message}")
        self.line_number, self.start_col, self.end_col = line_number, start_col, end_col


@runtime_checkable
class AstNode(Protocol):
    """Protocol for all parsed Eager-Script AST nodes."""

    line_number: int
    start_col: int
    end_col: int

    @property
    def type(self) -> str: ...


class _TypedNode:
    __slots__ = ()
    _type: ClassVar[str]

    @property
    def type(self) -> str:
        return self._type


@dataclass(frozen=True, slots=True)
class ParsedInclude(_TypedNode, AstNode):
    path: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "include"


@dataclass(frozen=True, slots=True)
class ParsedRollback(_TypedNode, AstNode):
    mode: Literal["block", "fix"]
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "rollback"


@dataclass(frozen=True, slots=True)
class ParsedError(_TypedNode, AstNode):
    message: str
    line_number: int
    line_text: str = ""
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "error"


@dataclass(frozen=True, slots=True)
class ParsedLabel(_TypedNode, AstNode):
    name: str
    display_name: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "label"


@dataclass(frozen=True, slots=True)
class ParsedDialogue(_TypedNode, AstNode):
    speaker: str
    text: str
    voice: str | None
    line_number: int
    emotion: str | None = None
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "dialogue"


@dataclass(frozen=True, slots=True)
class ParsedAppend(_TypedNode, AstNode):
    text: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "append"


@dataclass(frozen=True, slots=True)
class ParsedFreshBox(_TypedNode, AstNode):
    text: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "fresh_box"


@dataclass(frozen=True, slots=True)
class ParsedNarration(_TypedNode, AstNode):
    text: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "narration"


@dataclass(frozen=True, slots=True)
class ParsedChoiceOption(_TypedNode, AstNode):
    text: str
    target: str | None
    line_number: int
    condition: str | None = None
    body: tuple[ParsedItem, ...] = ()
    timeout: float | None = None
    default_index: int = 0
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "choice_option"

    @property
    def is_inline(self) -> bool:
        return bool(self.body)


@dataclass(frozen=True, slots=True)
class ParsedChoiceSet(_TypedNode, AstNode):
    options: tuple[ParsedChoiceOption, ...]
    line_number: int
    timeout: float | None = None
    default_index: int = 0
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "choice_set"


@dataclass(frozen=True, slots=True)
class ParsedJump(_TypedNode, AstNode):
    target: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "jump"


@dataclass(frozen=True, slots=True)
class ParsedCall(_TypedNode, AstNode):
    target: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "call"


@dataclass(frozen=True, slots=True)
class ParsedReturn(_TypedNode, AstNode):
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "return"


@dataclass(frozen=True, slots=True)
class ParsedHook(_TypedNode, AstNode):
    hook_name: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    command: str = field(default="", compare=False)
    parsed_args: Any = field(default=None, compare=False)
    _type: ClassVar[str] = "hook"


@dataclass(frozen=True, slots=True)
class ParsedSet(_TypedNode, AstNode):
    target: str
    op: str
    expr_src: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "set"


@dataclass(frozen=True, slots=True)
class ParsedDefault(_TypedNode, AstNode):
    name: str
    expr_src: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "default"


@dataclass(frozen=True, slots=True)
class ParsedInput(_TypedNode, AstNode):
    var_name: str
    prompt: str
    default: str = ""
    max_length: int = 32
    line_number: int = 0
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "input"


@dataclass(frozen=True, slots=True)
class ParsedCharacter(_TypedNode, AstNode):
    id: str
    name: str
    attrs: tuple[tuple[str, str], ...]
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "character"


@dataclass(frozen=True, slots=True)
class ParsedIf(_TypedNode, AstNode):
    expr_src: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "if"


@dataclass(frozen=True, slots=True)
class ParsedElif(_TypedNode, AstNode):
    expr_src: str
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "elif"


@dataclass(frozen=True, slots=True)
class ParsedElse(_TypedNode, AstNode):
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "else"


@dataclass(frozen=True, slots=True)
class ParsedEnd(_TypedNode, AstNode):
    line_number: int
    start_col: int = 0
    end_col: int = 0
    _type: ClassVar[str] = "end"


@dataclass(frozen=True, slots=True)
class IfBranch:
    """A single conditional branch inside an :class:`IfBlockNode`."""

    condition: str
    body: tuple[ParsedItem, ...]
    line_number: int


@dataclass(frozen=True, slots=True)
class IfBlockNode(_TypedNode, AstNode):
    """Hierarchical AST representation of an ``@if / @elif / @else / @end`` block."""

    branches: tuple[IfBranch, ...]
    else_body: tuple[ParsedItem, ...] = ()
    line_number: int = 0
    end_line: int = 0
    start_col: int = 0
    end_col: int = 0
    is_closed: bool = True
    malformed_clauses: tuple[ParsedElif | ParsedElse, ...] = ()
    _type: ClassVar[str] = "if_block"


ParsedItem: TypeAlias = (
    ParsedLabel
    | ParsedDialogue
    | ParsedAppend
    | ParsedFreshBox
    | ParsedNarration
    | ParsedChoiceOption
    | ParsedChoiceSet
    | ParsedJump
    | ParsedCall
    | ParsedReturn
    | ParsedHook
    | ParsedSet
    | ParsedDefault
    | ParsedInput
    | ParsedCharacter
    | ParsedIf
    | ParsedElif
    | ParsedElse
    | ParsedEnd
    | IfBlockNode
    | ParsedInclude
    | ParsedRollback
    | ParsedError
)

__all__ = [
    "AstNode",
    "EagerScriptError",
    "IfBlockNode",
    "IfBranch",
    "ParseError",
    "ParsedAppend",
    "ParsedCall",
    "ParsedCharacter",
    "ParsedChoiceOption",
    "ParsedChoiceSet",
    "ParsedDefault",
    "ParsedDialogue",
    "ParsedElif",
    "ParsedElse",
    "ParsedEnd",
    "ParsedError",
    "ParsedFreshBox",
    "ParsedHook",
    "ParsedIf",
    "ParsedInclude",
    "ParsedInput",
    "ParsedItem",
    "ParsedJump",
    "ParsedLabel",
    "ParsedNarration",
    "ParsedReturn",
    "ParsedRollback",
    "ParsedSet",
    "ProjectConfig",
    "build_ast_tree",
    "resolve_project_entry",
]


def resolve_project_entry(
    target: Path, *, config: ProjectConfig | None = None
) -> tuple[Path, ProjectConfig]:
    """Resolve an entry ``.es`` script and :class:`ProjectConfig` from a file or project directory."""
    from eager.core.storage import safe_resolve

    toml_dir = target if target.is_dir() else target.resolve().parent
    toml_path = toml_dir / "game.toml"
    cfg = (
        config
        if config is not None
        else (ProjectConfig.load(toml_path) if toml_path.exists() else ProjectConfig())
    )
    if not target.is_dir():
        return target, cfg
    script_path = safe_resolve(
        target.resolve(), cfg.entry_script or "main.es", ValueError, "entry_script"
    )
    if not script_path.exists():
        es_files = sorted(target.glob("*.es"))
        if not es_files:
            raise FileNotFoundError(f"No .es script found in '{target}'.")
        script_path = es_files[0]
    return script_path, cfg


def _parse_extension_map(raw: object) -> dict[str, str]:
    if isinstance(raw, list):
        return {str(item).strip(): "" for item in raw if isinstance(item, str) and item.strip()}
    if isinstance(raw, dict):
        return {str(k).strip(): str(v) for k, v in raw.items() if str(k).strip()}
    return {}


@dataclass
class ProjectConfig:
    """Settings defined in game.toml."""

    title: str = "Untitled Project"
    version: str = "0.1.0"
    author: str = "Anonymous"
    entry_script: str = "main.es"
    virtual_width: int = 1920
    virtual_height: int = 1080
    scene_backgrounds: dict[str, tuple[str, str, float]] = field(default_factory=dict)
    scale_mode: str = "letterbox"
    custom_hooks: dict[str, str] = field(default_factory=dict)
    computed_vars: dict[str, str] = field(default_factory=dict)
    theme: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, toml_path: Path) -> ProjectConfig:
        """Load and parse game.toml configuration file."""
        import tomllib

        if not toml_path.exists():
            return cls()
        with open(toml_path, "rb") as f:
            data = tomllib.load(f)
        game, win = data.get("game", {}), data.get("window", {})
        pres = data.get("presentation", {}) or data.get("stage", {})
        scene_bgs: dict[str, tuple[str, str, float]] = {}
        if isinstance(scenes := data.get("scenes", {}), dict):
            for sc_id, sd in scenes.items():
                if isinstance(sd, dict) and "background" in sd:
                    scene_bgs[str(sc_id)] = (
                        str(sd["background"]),
                        str(sd.get("transition", "crossfade")),
                        float(sd.get("duration", 0.5)),
                    )
                elif isinstance(sd, str):
                    scene_bgs[str(sc_id)] = (sd, "crossfade", 0.5)
        ext = data.get("extensions", {})
        ext = ext if isinstance(ext, dict) else {}
        theme_data: dict[str, Any] = {}
        raw_theme = data.get("theme")
        if isinstance(raw_theme, dict):
            theme_data = dict(raw_theme)
        elif isinstance(raw_theme, str) and raw_theme.strip():
            base_dir = toml_path.resolve().parent
            cand = (base_dir / raw_theme.strip()).resolve()
            if cand.is_relative_to(base_dir) and cand.is_file():
                try:
                    if cand.suffix.lower() == ".json":
                        import json

                        loaded = json.loads(cand.read_text(encoding="utf-8"))
                    else:
                        with open(cand, "rb") as tf:
                            loaded = tomllib.load(tf)
                    if isinstance(loaded, dict):
                        theme_data = dict(loaded)
                except Exception as exc:  # noqa: BLE001
                    import logging

                    logging.getLogger(__name__).warning("Failed to load theme file %s: %s", cand, exc)
        return cls(
            title=game.get("title", "Untitled Project"),
            version=game.get("version", "0.1.0"),
            author=game.get("author", "Anonymous"),
            entry_script=game.get("entry_script", "main.es"),
            virtual_width=int(win.get("width", 1920)),
            virtual_height=int(win.get("height", 1080)),
            scene_backgrounds=scene_bgs,
            scale_mode=str(win.get("scale_mode") or pres.get("scale_mode", "letterbox")),
            custom_hooks=_parse_extension_map(ext.get("custom_hooks")),
            computed_vars=_parse_extension_map(ext.get("computed_vars")),
            theme=theme_data,
        )


def build_ast_tree(items: Sequence[ParsedItem]) -> tuple[ParsedItem, ...]:
    """Fold flat ``ParsedIf / ParsedElif / ParsedElse / ParsedEnd`` markers into :class:`IfBlockNode`s."""
    # Each frame: [if_item, branches_list, cur_cond, cur_line, cur_body, in_else, else_body, malformed]
    stack: list[list[Any]] = []
    root: list[ParsedItem] = []

    def _cur_target() -> list[Any]:
        if not stack:
            return root
        top = stack[-1]
        return top[6] if top[5] else top[4]

    def _pop_frame(end_line: int, end_col: int, *, is_closed: bool) -> None:
        top = stack.pop()
        if not top[5]:
            top[1].append(IfBranch(top[2], tuple(top[4]), top[3]))
        if_item: ParsedIf = top[0]
        if not is_closed and not if_item.expr_src:
            target = _cur_target()
            target.append(if_item)
            for br in top[1]:
                target.extend(br.body)
            target.extend(top[6])
            return
        _cur_target().append(
            IfBlockNode(
                branches=tuple(top[1]),
                else_body=tuple(top[6]),
                line_number=if_item.line_number,
                end_line=end_line,
                start_col=if_item.start_col,
                end_col=end_col,
                is_closed=is_closed,
                malformed_clauses=tuple(top[7]),
            )
        )

    for item in items:
        if isinstance(item, ParsedError):
            root.append(item)
        elif isinstance(item, ParsedLabel):
            while stack:
                top_if: ParsedIf = stack[-1][0]
                _pop_frame(0, top_if.end_col, is_closed=False)
            root.append(item)
        elif isinstance(item, ParsedIf):
            stack.append([item, [], item.expr_src, item.line_number, [], False, [], []])
        elif isinstance(item, ParsedElif):
            if not stack:
                root.append(item)
                continue
            top = stack[-1]
            if top[5]:
                top[7].append(item)
            else:
                top[1].append(IfBranch(top[2], tuple(top[4]), top[3]))
                top[2], top[3], top[4] = item.expr_src, item.line_number, []
        elif isinstance(item, ParsedElse):
            if not stack:
                root.append(item)
                continue
            top = stack[-1]
            if top[5]:
                top[7].append(item)
            else:
                top[1].append(IfBranch(top[2], tuple(top[4]), top[3]))
                top[4] = []
                top[5] = True
        elif isinstance(item, ParsedEnd):
            if not stack:
                root.append(item)
                continue
            _pop_frame(item.line_number, item.end_col, is_closed=True)
        elif isinstance(item, ParsedChoiceSet):
            new_opts = tuple(
                replace(opt, body=build_ast_tree(opt.body)) if opt.body else opt
                for opt in item.options
            )
            _cur_target().append(replace(item, options=new_opts))
        else:
            _cur_target().append(item)

    while stack:
        top_if = stack[-1][0]
        _pop_frame(0, top_if.end_col, is_closed=False)
    return tuple(root)
