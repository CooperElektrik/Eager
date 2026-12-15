"""LSP feature providers: completion, diagnostics, hover, navigation, and semantic tokens."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

import eager.script
from eager.core.hooks import (
    BUILTIN_HOOK_NAMES,
    BUILTIN_HOOK_USAGE,
    BUILTIN_HOOKS,
    HOOK_SCHEMA,
    HookSpec,
)
from eager.core.layout import EASING_MAP, LayoutResolver
from eager.core.types import TransitionKind, resolve_character_id
from eager.script import IfBlockNode, ParsedChoiceSet, ParsedItem, ParsedLabel
from eager.script.assets import check_assets
from eager.script.expr import BUILTIN_EXPR_FUNCTIONS
from lsprotocol.types import (
    CodeAction,
    CodeActionKind,
    CodeLens,
    Command,
    CompletionItem,
    CompletionItemKind,
    CompletionList,
    Diagnostic,
    DiagnosticSeverity,
    DiagnosticTag,
    DocumentLink,
    DocumentSymbol,
    FoldingRange,
    FoldingRangeKind,
    Hover,
    InsertTextFormat,
    Location,
    MarkupContent,
    MarkupKind,
    Position,
    Range,
    SemanticTokens,
    SemanticTokensLegend,
    SymbolInformation,
    SymbolKind,
    TextEdit,
    WorkspaceEdit,
)

from eager_script_lsp.workspace import (
    ScriptDocument,
    TokenSpan,
    WorkspaceIndex,
    path_to_uri,
    resolve_include_path,
    resolve_span_asset,
)

__all__ = [
    "BUILTIN_EXPR_FUNCS",
    "BUILTIN_HOOKS",
    "DIRECTIVES",
    "FUNCTION_DOCS",
    "HOOK_DOCS",
    "HOOK_POSITIONS",
    "HOOK_TRANSITIONS",
    "INLINE_TAGS",
    "KIND_TO_TOKEN_TYPE",
    "LEGEND",
    "SEMANTIC_TOKEN_MODIFIERS",
    "SEMANTIC_TOKEN_TYPES",
    "compute_code_actions",
    "compute_code_lenses",
    "compute_completions",
    "compute_definition",
    "compute_diagnostics",
    "compute_document_links",
    "compute_document_symbols",
    "compute_folding_ranges",
    "compute_formatting",
    "compute_hover",
    "compute_references",
    "compute_rename",
    "compute_semantic_tokens",
    "compute_workspace_symbols",
]

# ── Shared Symbol Resolver ────────────────────────────────────────────────────

_ZERO_RANGE = Range(start=Position(line=0, character=0), end=Position(line=0, character=0))
_SCENE_KINDS = frozenset(
    {"label_id", "label_title", "jump_target", "call_target", "choice_target", "label_ref"}
)
_CHAR_KINDS = frozenset({"character_id", "character_name", "speaker"})


def _resolve_symbol_at(
    doc: ScriptDocument, workspace: WorkspaceIndex, pos: Position
) -> tuple[TokenSpan, str, Any] | None:
    tok = doc.get_token_at(pos.line, pos.character)
    if tok is None:
        return None
    if tok.kind in _SCENE_KINDS:
        sid = tok.metadata.get("scene_id", tok.value) if tok.metadata else tok.value
        return (tok, "scene", workspace.get_scene(sid))
    if tok.kind in _CHAR_KINDS or (tok.kind == "hook_arg" and tok.metadata.get("character")):
        raw = tok.metadata.get("character_id") or tok.metadata.get("character") or tok.value
        cid = resolve_character_id(raw, workspace.characters) or raw.lower()
        return (tok, "char", workspace.get_character(cid))
    if tok.kind == "variable":
        return (tok, "var", workspace.get_variable(tok.value))
    if tok.kind == "hook_name":
        return (tok, "hook", tok.value)
    if tok.kind == "directive":
        return (tok, "directive", tok.value)
    if tok.kind == "keyword" and tok.value in ("block", "fix"):
        return (tok, "rollback_mode", tok.value)
    if tok.kind == "include_path":
        return (tok, "include", resolve_include_path(doc.uri, tok.value, workspace.root_path))
    return (tok, "other", None)


# ── Hover ─────────────────────────────────────────────────────────────────────

DIRECTIVE_DOCS: dict[str, str] = {
    "@default": "**Directive: `@default <var> = <expr>`**\n\nDeclare an initial default story variable in the preamble.",
    "@character": "**Directive: `@character <id> \"<Name>\" [key=value ...]`**\n\nRegister character display metadata and sprite defaults in the preamble.",
    "@input": "**Directive: `@input <var> \"<Prompt>\" [default=...] [max_length=N]`**\n\nPrompt the player for text input into a variable.",
    "@if": "**Directive: `@if <condition>`**\n\nBegin a conditional screenplay branch block.",
    "@elif": "**Directive: `@elif <condition>`**\n\nConditional else-if branch inside an `@if` block.",
    "@else": "**Directive: `@else`**\n\nFallback branch inside an `@if` block.",
    "@end": "**Directive: `@end`**\n\nClose the enclosing `@if` block.",
    "@include": "**Directive: `@include \"<path.es>\"`**\n\nInclude and inline another `.es` screenplay file.",
    "@rollback": (
        "**Directive: `@rollback <block|fix>`**\n\n"
        "Control player rollback behavior at this point in a scene:\n"
        "- `@rollback block`: Prevent rolling back past this guard.\n"
        "- `@rollback fix`: Commit state and disallow rolling back past this checkpoint."
    ),
}
ROLLBACK_MODE_DOCS: dict[str, str] = {
    "block": "**Rollback Mode: `block`**\n\nBlocks the player from rolling back past this `@rollback block` boundary.",
    "fix": "**Rollback Mode: `fix`**\n\nFixes/commits story state at this `@rollback fix` checkpoint, preventing rollback past it.",
}

HOOK_DOCS: dict[str, str] = {
    name: f"**Engine Hook: `~ {name}`**\n\n{summary}."
    + (f"\n\n*Usage:* {BUILTIN_HOOK_USAGE[name]}" if name in BUILTIN_HOOK_USAGE else "")
    for name, summary in BUILTIN_HOOKS
}
FUNCTION_DOCS: dict[str, str] = {
    name: f"**Built-in Function: `{sig}`**\n\n{doc}" for name, sig, _, doc in BUILTIN_EXPR_FUNCTIONS
}


def _md_hover(text: str, rng: Range) -> Hover:
    return Hover(contents=MarkupContent(kind=MarkupKind.Markdown, value=text), range=rng)


def compute_hover(
    doc: ScriptDocument, workspace: WorkspaceIndex, position: Position
) -> Hover | None:
    resolved = _resolve_symbol_at(doc, workspace, position)
    if resolved is None:
        return None
    tok, kind, sym = resolved
    if kind == "scene" and sym is not None:
        md = [
            f"### Scene: `{sym.display_name}` (`{sym.id}`)",
            f"**Location:** `{sym.uri}`",
            *([f"> {sym.docstring}\n"] if sym.docstring else []),
            f"**Topology:** {len(sym.predecessors)} incoming · {len(sym.successors)} outgoing transitions",
            *(
                ["\n**Dialogue Preview:**", *(f"- *{ln}*" for ln in sym.first_lines)]
                if sym.first_lines
                else []
            ),
        ]
        return _md_hover("\n".join(md), tok.range)
    if kind == "char" and sym is not None:
        md = [
            f"### Character: `{sym.name}` (`{sym.id}`)",
            f"- **Lines spoken:** {sym.dialogue_lines}",
        ]
        if sym.attrs:
            md.append("- **Attributes:**")
            md.extend(
                f"  - `{k}`: `{v}` 🎨"
                if k == "color" and v.startswith("#")
                else f"  - `{k}`: `{v}`"
                for k, v in sym.attrs.items()
            )
        if sprites := workspace.asset_index.characters.get(sym.id):
            md.append(f"- **Sprite expressions:** {', '.join(sorted(sprites))}")
        return _md_hover("\n".join(md), tok.range)
    if kind == "var":
        if sym is not None:
            return _md_hover(
                f"### Variable: `${tok.value}`\n- **Initial default:** `{sym.default_val or 'undefined'}`\n- **Mutations:** {len(sym.mutations)} site(s)\n- **Reads:** {len(sym.reads)} site(s)",
                tok.range,
            )
        if tok.value in workspace.config.computed_vars:
            return _md_hover(
                f"### Computed Variable: `${tok.value}`\n\n{workspace.config.computed_vars[tok.value] or 'Read-only Python-backed computed variable.'}",
                tok.range,
            )
    if kind == "hook":
        if doc_text := HOOK_DOCS.get(tok.value):
            return _md_hover(doc_text, tok.range)
        if tok.value in workspace.config.custom_hooks:
            return _md_hover(
                f"**Custom Hook: `~ {tok.value}`**\n\n{workspace.config.custom_hooks[tok.value] or 'Custom hook declared in `game.toml`.'}",
                tok.range,
            )
    if kind == "directive" and (doc_text := DIRECTIVE_DOCS.get(tok.value)):
        return _md_hover(doc_text, tok.range)
    if kind == "rollback_mode" and (doc_text := ROLLBACK_MODE_DOCS.get(tok.value)):
        return _md_hover(doc_text, tok.range)
    if tok.value in FUNCTION_DOCS:
        return _md_hover(FUNCTION_DOCS[tok.value], tok.range)
    if (disk_path := resolve_span_asset(tok, workspace)) is not None:
        md = [
            f"### Asset: `{tok.value}`",
            f"- **File:** `{disk_path.as_posix()}`",
            f"- **Size:** {disk_path.stat().st_size:,} bytes",
        ]
        if disk_path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            md.append(f"\n![preview]({disk_path.as_uri()})")
        return _md_hover("\n".join(md), tok.range)
    return None


# ── Navigation ────────────────────────────────────────────────────────────────


def _loc(uri: str, rng: Range = _ZERO_RANGE) -> Location:
    return Location(uri=uri, range=rng)


def _doc_sym(name: str, kind: SymbolKind, rng: Range, detail: str | None = None) -> DocumentSymbol:
    return DocumentSymbol(name=name, kind=kind, range=rng, selection_range=rng, detail=detail)


def compute_definition(
    doc: ScriptDocument, workspace: WorkspaceIndex, position: Position
) -> Location | list[Location] | None:
    resolved = _resolve_symbol_at(doc, workspace, position)
    if resolved is None:
        return None
    tok, kind, sym = resolved
    if kind == "scene" and tok.kind != "label_id" and sym is not None:
        return _loc(sym.uri, sym.range)
    if kind == "char" and sym is not None and sym.is_defined and sym.range is not None:
        return _loc(sym.uri, sym.range)
    if kind == "var" and sym is not None:
        if sym.uri is not None and sym.range is not None:
            return _loc(sym.uri, sym.range)
        if sym.mutations:
            return _loc(sym.mutations[0][0], sym.mutations[0][1])
    if kind == "include" and sym is not None:
        return _loc(path_to_uri(sym))
    if (asset_path := resolve_span_asset(tok, workspace)) is not None:
        return _loc(path_to_uri(asset_path))
    return None


def compute_references(
    doc: ScriptDocument,
    workspace: WorkspaceIndex,
    position: Position,
    *,
    include_declaration: bool = True,
) -> list[Location]:
    resolved = _resolve_symbol_at(doc, workspace, position)
    if resolved is None:
        return []
    tok, kind, sym = resolved
    if kind == "scene":
        sid = tok.metadata.get("scene_id", tok.value) if tok.metadata else tok.value
        locs = [_loc(u, r) for u, r in workspace.references.get(sid, ())]
        if not include_declaration and sym is not None:
            locs = [loc for loc in locs if not (loc.uri == sym.uri and loc.range == sym.range)]
        return locs
    if kind == "char":
        raw = tok.metadata.get("character_id") or tok.metadata.get("character") or tok.value
        cid = (
            sym.id if sym is not None else resolve_character_id(raw, workspace.characters)
        ) or raw.lower()
        return [
            _loc(u, r)
            for u, r in workspace.iter_character_reference_locations(
                cid, include_declaration=include_declaration
            )
        ]
    if kind == "var" and sym is not None:
        locs = [_loc(u, r) for u, r in sym.mutations + sym.reads]
        if include_declaration and sym.uri and sym.range:
            locs.append(_loc(sym.uri, sym.range))
        return locs
    return []


def compute_document_symbols(doc: ScriptDocument) -> list[DocumentSymbol]:
    symbols: list[DocumentSymbol] = []
    preamble_children: list[DocumentSymbol] = []
    cur_scene: DocumentSymbol | None = None
    cur_children: list[DocumentSymbol] = []
    for span in doc.spans:
        rng = span.range
        if span.kind == "character_id":
            preamble_children.append(
                _doc_sym(
                    span.metadata.get("name") or span.value,
                    SymbolKind.Class,
                    rng,
                    detail=f"@{span.value}",
                )
            )
        elif (
            span.kind == "variable"
            and cur_scene is None
            and (
                span.metadata.get("is_definition")
                or span.metadata.get("role") in ("def", "default")
            )
        ):
            preamble_children.append(
                _doc_sym(
                    f"${span.value}",
                    SymbolKind.Variable,
                    rng,
                    detail=span.metadata.get("default_value", span.metadata.get("default_val")),
                )
            )
        elif span.kind == "label_title":
            if cur_scene is not None:
                prev_end_line = max(cur_scene.range.start.line, span.start_line - 1)
                prev_end_char = (
                    len(doc.lines[prev_end_line]) if prev_end_line < len(doc.lines) else 0
                )
                cur_scene.range = Range(
                    start=cur_scene.range.start,
                    end=Position(line=prev_end_line, character=prev_end_char),
                )
                cur_scene.children = cur_children
                symbols.append(cur_scene)
            id_span = next(
                (s for s in doc.spans if s.kind == "label_id" and s.start_line == span.start_line),
                span,
            )
            end_line = max(span.start_line, len(doc.lines) - 1)
            end_char = len(doc.lines[end_line]) if end_line < len(doc.lines) else 0
            cur_scene = DocumentSymbol(
                name=span.value,
                kind=SymbolKind.Namespace,
                range=Range(
                    start=Position(line=span.start_line, character=0),
                    end=Position(line=end_line, character=end_char),
                ),
                selection_range=id_span.range,
                detail=id_span.value,
            )
            cur_children = []
        elif cur_scene is not None:
            if span.kind == "choice_text":
                cur_children.append(_doc_sym(f"? {span.value}", SymbolKind.EnumMember, rng))
            elif span.kind in ("jump_target", "call_target"):
                cur_children.append(
                    _doc_sym(
                        f"{'>' if span.kind == 'jump_target' else '>>'} {span.value}",
                        SymbolKind.Function,
                        rng,
                    )
                )
            elif (
                span.kind == "variable"
                and span.start_line > cur_scene.selection_range.start.line
                and span.metadata.get("role") in ("mutation", "def", "default")
            ):
                cur_children.append(
                    _doc_sym(f"${span.value}", SymbolKind.Variable, rng, detail="Variable mutation")
                )
    if cur_scene is not None:
        cur_scene.children = cur_children
        symbols.append(cur_scene)
    if preamble_children:
        symbols.insert(
            0,
            DocumentSymbol(
                name="Preamble",
                kind=SymbolKind.Namespace,
                range=Range(
                    start=Position(line=0, character=0),
                    end=preamble_children[-1].range.end,
                ),
                selection_range=_ZERO_RANGE,
                children=preamble_children,
            ),
        )
    return symbols


def compute_workspace_symbols(
    workspace: WorkspaceIndex, query: str = ""
) -> list[SymbolInformation]:
    q = query.strip().lower()
    results: list[SymbolInformation] = []
    for sym in workspace.labels.values():
        if not q or q in sym.id.lower() or q in sym.display_name.lower():
            results.append(
                SymbolInformation(
                    name=sym.display_name,
                    kind=SymbolKind.Namespace,
                    location=_loc(sym.uri, sym.range),
                )
            )
    for c in workspace.characters.values():
        if (
            c.is_defined
            and c.range is not None
            and (not q or q in c.id.lower() or q in c.name.lower())
        ):
            results.append(
                SymbolInformation(name=c.name, kind=SymbolKind.Class, location=_loc(c.uri, c.range))
            )
    for v in workspace.variables.values():
        if v.uri is not None and v.range is not None and (not q or q in v.name.lower()):
            results.append(
                SymbolInformation(
                    name=f"${v.name}", kind=SymbolKind.Variable, location=_loc(v.uri, v.range)
                )
            )
    return results


# ── Diagnostics ───────────────────────────────────────────────────────────────


def _diag(
    rng: Range,
    message: str,
    severity: DiagnosticSeverity,
    source: str,
    tags: list[DiagnosticTag] | None = None,
) -> Diagnostic:
    return Diagnostic(range=rng, message=message, severity=severity, source=source, tags=tags)


def _find_best_range(doc: ScriptDocument, line_0: int, target_text: str | None = None) -> Range:
    if line_0 >= len(doc.lines):
        return Range(
            start=Position(line=line_0, character=0), end=Position(line=line_0, character=0)
        )
    line_text = doc.lines[line_0]
    if target_text:
        for s in doc.spans:
            if s.start_line == line_0 and (s.value == target_text or target_text in s.value):
                return s.range
        if (idx := line_text.find(target_text)) != -1:
            return Range(
                start=Position(line=line_0, character=idx),
                end=Position(line=line_0, character=idx + len(target_text)),
            )
    stripped = line_text.strip()
    start_col = line_text.find(stripped) if stripped else 0
    return Range(
        start=Position(line=line_0, character=start_col),
        end=Position(
            line=line_0, character=start_col + len(stripped) if stripped else len(line_text)
        ),
    )


def compute_diagnostics(
    doc: ScriptDocument, workspace: WorkspaceIndex, *, check_disk_assets: bool = True
) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    for issue in doc.syntax_errors:
        sc = max(0, issue.start_col)
        ec = (
            min(max(sc + 1, issue.end_col), len(doc.lines[issue.line]))
            if issue.line < len(doc.lines)
            else max(sc + 1, issue.end_col)
        )
        diagnostics.append(
            _diag(
                Range(
                    start=Position(line=issue.line, character=sc),
                    end=Position(line=issue.line, character=ec),
                ),
                issue.message,
                issue.severity,
                "eager-syntax",
            )
        )
    if doc.ast_items:
        val_result = eager.script.validate(
            doc.ast_items, known_hooks=workspace.config.custom_hooks.keys(), warn_unknown_hooks=True
        )
        for err in val_result.errors:
            if err.code == "E_UNDEFINED_LABEL" and err.symbol and err.symbol in workspace.labels:
                continue
            diagnostics.append(
                _diag(
                    _find_best_range(doc, max(0, err.line_number - 1), err.symbol),
                    err.message,
                    DiagnosticSeverity.Error,
                    "eager-validator",
                )
            )
        for warn in val_result.warnings:
            if warn.code == "W_UNRETURNED_CALL" and workspace.has_any_return():
                continue
            if (
                warn.code == "W_UNUSED_LABEL"
                and warn.symbol
                and workspace.references.get(warn.symbol)
            ):
                continue
            if (
                warn.code == "W_UNREACHABLE_LABEL"
                and warn.symbol
                and (sym := workspace.get_scene(warn.symbol))
                and sym.predecessors
            ):
                continue
            is_unreach = (
                warn.code == "W_UNREACHABLE_LABEL"
                or "unreachable" in warn.message.lower()
                or "dead code" in warn.message.lower()
            )
            diagnostics.append(
                _diag(
                    _find_best_range(doc, max(0, warn.line_number - 1)),
                    warn.message,
                    DiagnosticSeverity.Warning,
                    "eager-validator",
                    [DiagnosticTag.Unnecessary] if is_unreach else None,
                )
            )
    for name, span in doc.scene_spans.items():
        if (other_uri := workspace.find_duplicate_scene(name, exclude_uri=doc.uri)) is not None:
            diagnostics.append(
                _diag(
                    span.range,
                    f"Duplicate scene label '{name}' already defined in '{other_uri}'",
                    DiagnosticSeverity.Error,
                    "eager-validator",
                )
            )
    if check_disk_assets and workspace.asset_dir.is_dir() and (doc.scene_graph or doc.ast_items):
        extra_chars = {
            cid: {"name": sym.name, "attrs": dict(sym.attrs)}
            for cid, sym in workspace.characters.items()
            if sym.is_defined
        }
        for issue in check_assets(
            doc.scene_graph or doc.ast_items,
            workspace.asset_dir,
            extra_characters=extra_chars,
            catalog=workspace.asset_index.catalog,
        ).missing:
            ref = issue.reference
            diagnostics.append(
                _diag(
                    _find_best_range(doc, max(0, ref.line_number - 1), ref.identifier),
                    f"Missing {ref.kind} asset '{ref.identifier}' (expected e.g. {', '.join(issue.expected_paths[:3])})",
                    DiagnosticSeverity.Warning,
                    "eager-assets",
                )
            )
    return diagnostics


# ── Completion ────────────────────────────────────────────────────────────────

HOOK_POSITIONS = list(LayoutResolver.STANDARD_CHARACTER_POSITIONS)
HOOK_TRANSITIONS = [t.value for t in TransitionKind]
_AUDIO_CHANNELS = ("bgm", "music", "sound", "sfx", "voice", "ambient")
_HOOK_ARG_TOKEN_RE = re.compile(r'"([^"]*)"|\'([^\']*)\'|(\S+)')
_KWARG_DEFAULT_SNIPPET: dict[str, str] = {
    "float": "1.0",
    "int": "0",
    "bool": "true",
    "color": "#ffffff",
    "easing": "linear",
    "transition": "fade",
}
DIRECTIVES = [
    ("default", "@default ${1:var} = ${2:value}", "Declare a default story variable"),
    (
        "character",
        '@character ${1:id} "${2:Name}" color=${3:#ffffff}',
        "Register character metadata",
    ),
    ("if", "@if ${1:condition}", "Conditional branch block"),
    ("elif", "@elif ${1:condition}", "Else-if branch block"),
    ("else", "@else", "Else branch block"),
    ("end", "@end", "End conditional block"),
    ("include", '@include "${1:path.es}"', "Include another .es screenplay file"),
    ("rollback", "@rollback ${1|block,fix|}", "Control player rollback behavior (block or fix)"),
]
INLINE_TAGS = [
    ("{p=...}", "{p=${1:0.5}}", "Pause typewriter effect"),
    ("{cps=...}", "{cps=${1:25.0}}${2:text}{/cps}", "Set typewriter speed (chars/sec)"),
    ("{color=#...}", "{color=${1:#ff8800}}${2:text}{/color}", "Colored text span"),
    ("{b}...{/b}", "{b}${1:text}{/b}", "Bold text span"),
    ("{i}...{/i}", "{i}${1:text}{/i}", "Italic text span"),
    ("{voice:...}", "{voice:${1:clip_id}}", "Play voice line"),
    ("{id=...}", "{id=${1:beat_id}}", "Stable beat identifier for i18n"),
]
BUILTIN_EXPR_FUNCS = [(sig, snip, doc) for _, sig, snip, doc in BUILTIN_EXPR_FUNCTIONS]


def _ci(
    label: str,
    kind: CompletionItemKind,
    detail: str | None = None,
    insert_text: str | None = None,
    snippet: bool = False,
    sort_text: str | None = None,
) -> CompletionItem:
    return CompletionItem(
        label=label,
        kind=kind,
        detail=detail,
        insert_text=insert_text or label,
        insert_text_format=InsertTextFormat.Snippet if snippet else InsertTextFormat.PlainText,
        sort_text=sort_text,
    )


def _complete_hook_kind(
    kind: str, workspace: WorkspaceIndex, *, char_tok: str = ""
) -> list[CompletionItem]:
    if kind == "character":
        return [
            _ci(cid, CompletionItemKind.Class, sym.name)
            for cid, sym in workspace.characters.items()
        ]
    if kind == "emotion":
        if not char_tok:
            return []
        cid = resolve_character_id(char_tok, workspace.characters) or char_tok.lower()
        return [
            _ci(e, CompletionItemKind.EnumMember, f"{cid} expression")
            for e in sorted(workspace.asset_index.characters.get(cid, ()))
        ]
    if kind == "asset:background":
        return [
            _ci(bg, CompletionItemKind.File, "Background asset")
            for bg in workspace.asset_index.backgrounds
        ]
    if kind == "asset:image":
        return [
            _ci(img, CompletionItemKind.File, "Image asset")
            for img in workspace.asset_index.images
        ]
    if kind == "asset:audio":
        return [
            _ci(a, CompletionItemKind.File, "Audio asset") for a in workspace.asset_index.audio
        ]
    if kind == "asset:voice":
        return [
            _ci(v, CompletionItemKind.File, "Voice asset")
            for v in dict.fromkeys(workspace.asset_index.voice)
        ]
    if kind == "asset:video":
        videos = (
            getattr(workspace.asset_index, "videos", ())
            or workspace.asset_index.catalog.scan().videos
        )
        return [_ci(vid, CompletionItemKind.File, "Video asset") for vid in videos]
    if kind == "position":
        return [_ci(p, CompletionItemKind.Constant, "Stage position") for p in HOOK_POSITIONS]
    if kind == "transition":
        return [_ci(t, CompletionItemKind.EnumMember, "Transition") for t in HOOK_TRANSITIONS]
    if kind == "easing":
        return [
            _ci(e, CompletionItemKind.EnumMember, "Easing function") for e in sorted(EASING_MAP)
        ]
    if kind == "bool":
        return [_ci(b, CompletionItemKind.Value, "Boolean") for b in ("true", "false")]
    if kind == "scene_id":
        return [
            _ci(sid, CompletionItemKind.Reference, sym.display_name)
            for sid, sym in workspace.labels.items()
        ]
    if kind == "variable":
        return [
            _ci(v, CompletionItemKind.Variable, f"Default: {sym.default_val or 'unset'}")
            for v, sym in workspace.variables.items()
        ]
    return []


def _tokenize_hook_rest(rest: str) -> tuple[list[str], str]:
    matches = list(_HOOK_ARG_TOKEN_RE.finditer(rest))
    if not matches:
        return [], ""
    if not rest or rest[-1].isspace():
        completed = [
            m.group(1) if m.group(1) is not None else (m.group(2) if m.group(2) is not None else m.group(3))
            for m in matches
        ]
        return completed, ""
    completed = [
        m.group(1) if m.group(1) is not None else (m.group(2) if m.group(2) is not None else m.group(3))
        for m in matches[:-1]
    ]
    return completed, matches[-1].group(0)


def _complete_hook_args(
    hook_cmd: str, rest: str, workspace: WorkspaceIndex
) -> list[CompletionItem]:
    spec: HookSpec | None = HOOK_SCHEMA.get(hook_cmd)
    if spec is None:
        return []

    completed, current = _tokenize_hook_rest(rest)
    positional_args: list[str] = []
    used_contextual: set[str] = set()
    used_kwargs: set[str] = set()
    pending_contextual: str | None = None

    for tok in completed:
        if pending_contextual is not None:
            if "=" not in tok:
                used_contextual.add(pending_contextual)
                pending_contextual = None
                continue
            pending_contextual = None
        if "=" in tok:
            if k := tok.split("=", 1)[0].strip():
                used_kwargs.add(k)
        elif tok.lower() in spec.contextual:
            pending_contextual = tok.lower()
        else:
            positional_args.append(tok)

    if "=" in current:
        k, _, _ = current.partition("=")
        if (kspec := spec.kwargs_spec.get(k.strip())) is not None:
            return _complete_hook_kind(kspec.kind, workspace)
        return []

    if pending_contextual is not None:
        if pending_contextual == "with":
            return _complete_hook_kind("transition", workspace)
        if pending_contextual in ("at", "to"):
            return _complete_hook_kind("position", workspace)
        return []

    items: list[CompletionItem] = []
    arg_idx = len(positional_args)

    if spec.name == "play":
        if arg_idx == 0:
            items.extend(
                _ci(ch, CompletionItemKind.EnumMember, "Audio channel") for ch in _AUDIO_CHANNELS
            )
            items.extend(_complete_hook_kind("asset:audio", workspace))
            return items
        if arg_idx == 1 and positional_args[0].lower() in _AUDIO_CHANNELS:
            kind = "asset:voice" if positional_args[0].lower() == "voice" else "asset:audio"
            return _complete_hook_kind(kind, workspace)
    elif not spec.positional_params and spec.asset_kind is not None:
        if arg_idx == spec.asset_arg_index:
            return _complete_hook_kind(f"asset:{spec.asset_kind}", workspace)
    elif spec.name in ("pause", "resume", "stop", "volume") and arg_idx == 0:
        items.extend(
            _ci(ch, CompletionItemKind.EnumMember, "Audio channel") for ch in _AUDIO_CHANNELS
        )
        if spec.name == "volume":
            items.append(_ci("master", CompletionItemKind.EnumMember, "Master volume"))
            return items
        if spec.name in ("pause", "resume"):
            return items
    elif arg_idx < len(spec.positional_params):
        pspec = spec.positional_params[arg_idx]
        char_tok = ""
        if pspec.kind == "emotion":
            char_idx = next(
                (
                    i
                    for i in range(arg_idx - 1, -1, -1)
                    if spec.positional_params[i].kind == "character"
                ),
                None,
            )
            if char_idx is not None and char_idx < len(positional_args):
                char_tok = positional_args[char_idx]
        items.extend(_complete_hook_kind(pspec.kind, workspace, char_tok=char_tok))
        if not pspec.optional:
            return items

    for kw in sorted(spec.contextual - used_contextual):
        items.append(_ci(kw, CompletionItemKind.Keyword, "Hook clause", f"{kw} "))
    for k, kspec in spec.kwargs_spec.items():
        if k not in used_kwargs:
            default_val = (
                kspec.default
                if kspec.default is not None
                else _KWARG_DEFAULT_SNIPPET.get(kspec.kind, "val")
            )
            items.append(
                _ci(
                    f"{k}=",
                    CompletionItemKind.Property,
                    f"Hook parameter ({kspec.kind})",
                    f"{k}=${{1:{default_val}}}",
                    snippet=True,
                )
            )
    return items


def compute_completions(
    doc: ScriptDocument, workspace: WorkspaceIndex, position: Position
) -> CompletionList:
    if not doc.text or position.line >= len(doc.lines):
        return CompletionList(is_incomplete=False, items=[])
    line = doc.lines[position.line]
    prefix = line[: position.character]
    stripped = prefix.lstrip()
    items: list[CompletionItem] = []

    if m := (
        re.search(r"(?:>>|>)\s*([A-Za-z0-9_-]*)$", prefix)
        or re.search(r"^\s*\?\s*[^()]*\(\s*([A-Za-z0-9_-]*)$", prefix)
    ):
        typed = m.group(1)
        replace_rng = Range(
            start=Position(line=position.line, character=position.character - len(typed)),
            end=Position(line=position.line, character=position.character),
        )
        for sid, sym in workspace.labels.items():
            if not typed or sid.startswith(typed):
                items.append(
                    CompletionItem(
                        label=sid,
                        kind=CompletionItemKind.Reference,
                        detail=sym.display_name,
                        text_edit=TextEdit(range=replace_rng, new_text=sid),
                    )
                )
        return CompletionList(is_incomplete=False, items=items)

    if re.search(r"\[[A-Za-z0-9_.]*$", prefix):
        bracket_col = prefix.rfind("[")
        edit_range = Range(
            start=Position(line=position.line, character=bracket_col),
            end=Position(line=position.line, character=position.character),
        )
        for v, sym in workspace.variables.items():
            items.append(
                CompletionItem(
                    label=v,
                    kind=CompletionItemKind.Variable,
                    detail=f"Default: {sym.default_val or 'unset'}",
                    text_edit=TextEdit(range=edit_range, new_text=f"[{v}]"),
                    filter_text=f"[{v}",
                )
            )
        for cv, desc in workspace.config.computed_vars.items():
            if cv not in workspace.variables:
                items.append(
                    CompletionItem(
                        label=cv,
                        kind=CompletionItemKind.Variable,
                        detail=desc or "Computed variable (game.toml)",
                        text_edit=TextEdit(range=edit_range, new_text=f"[{cv}]"),
                        filter_text=f"[{cv}",
                    )
                )
        return CompletionList(is_incomplete=False, items=items)

    if re.match(r"^\s*(?:\$\s*|@(?:if|elif)\s+)", prefix):
        if m := re.search(r"\b(?:visited|seen)\s*\(\s*['\"]([^'\"]*)$", prefix):
            return CompletionList(
                is_incomplete=False,
                items=[
                    _ci(sid, CompletionItemKind.Reference, sym.display_name)
                    for sid, sym in workspace.labels.items()
                    if not m.group(1) or sid.startswith(m.group(1))
                ],
            )
        items.extend(
            _ci(v, CompletionItemKind.Variable, f"Default: {sym.default_val or 'unset'}")
            for v, sym in workspace.variables.items()
        )
        items.extend(
            _ci(cv, CompletionItemKind.Variable, desc or "Computed variable (game.toml)")
            for cv, desc in workspace.config.computed_vars.items()
        )
        items.extend(
            _ci(fn, CompletionItemKind.Function, doc, snip, snippet=True)
            for fn, snip, doc in BUILTIN_EXPR_FUNCS
        )
        return CompletionList(is_incomplete=False, items=items)

    if m := re.search(r"^([A-Za-z_][A-Za-z0-9_\s]*?)\s*\(\s*([A-Za-z0-9_]*)$", stripped):
        speaker = m.group(1).strip()
        cid = resolve_character_id(speaker, workspace.characters) or speaker.lower()
        return CompletionList(
            is_incomplete=False,
            items=[
                _ci(e, CompletionItemKind.EnumMember, f"{cid} expression")
                for e in sorted(workspace.asset_index.characters.get(cid, ()))
            ],
        )

    if re.search(r"(?:^|\s)@([a-zA-Z_]*)$", prefix) or stripped.startswith("@"):
        if stripped.startswith("@character ") and not re.search(
            r"@character\s+[A-Za-z_][A-Za-z0-9_]*\s*$", prefix
        ):
            return CompletionList(
                is_incomplete=False,
                items=[
                    _ci(
                        f"{k}=",
                        CompletionItemKind.Property,
                        "Character attribute",
                        f"{k}=${{1:val}}",
                        snippet=True,
                    )
                    for k in workspace.get_character_attr_names()
                ],
            )
        if re.match(r"^@character\s*$", stripped):
            return CompletionList(is_incomplete=False, items=[])
        if m_rb := re.match(r"^@rollback\s+([a-zA-Z_]*)$", stripped):
            typed_rb = m_rb.group(1).lower()
            rb_items = [
                _ci("block", CompletionItemKind.Keyword, "Block rolling back past this point"),
                _ci("fix", CompletionItemKind.Keyword, "Commit state and fix rollback checkpoint"),
            ]
            return CompletionList(
                is_incomplete=False,
                items=[it for it in rb_items if not typed_rb or it.label.startswith(typed_rb)],
            )
        return CompletionList(
            is_incomplete=False,
            items=[
                _ci(f"@{kw}", CompletionItemKind.Keyword, desc, snip, snippet=True)
                for kw, snip, desc in DIRECTIVES
            ],
        )

    if m := re.search(r"^\s*~(\s*)([a-zA-Z0-9_]*)$", prefix):
        has_sp = bool(m.group(1))
        span_len = len(m.group(2)) if has_sp else len(m.group(0).lstrip())
        replace_rng = Range(
            start=Position(line=position.line, character=position.character - span_len),
            end=Position(line=position.line, character=position.character),
        )
        fmt = (lambda n: f"{n} ") if has_sp else (lambda n: f"~ {n} ")
        items.extend(
            CompletionItem(
                label=name,
                kind=CompletionItemKind.Function,
                detail=desc,
                filter_text=f"~{name}",
                text_edit=TextEdit(range=replace_rng, new_text=fmt(name)),
                sort_text=f"0_{name}",
            )
            for name, desc in BUILTIN_HOOKS
        )
        items.extend(
            CompletionItem(
                label=name,
                kind=CompletionItemKind.Function,
                detail=desc or "Custom hook (game.toml)",
                filter_text=f"~{name}",
                text_edit=TextEdit(range=replace_rng, new_text=fmt(name)),
                sort_text=f"1_{name}",
            )
            for name, desc in workspace.config.custom_hooks.items()
            if name not in BUILTIN_HOOK_NAMES
        )
        return CompletionList(is_incomplete=False, items=items)

    if m := re.match(r"^\s*~\s+([a-zA-Z_][a-zA-Z0-9_]*)\s+(.*)$", prefix):
        return CompletionList(
            is_incomplete=False,
            items=_complete_hook_args(m.group(1).lower(), m.group(2), workspace),
        )

    if re.search(r"\{[a-zA-Z0-9_:]*$", prefix):
        brace_col = prefix.rfind("{")
        edit_range = Range(
            start=Position(line=position.line, character=brace_col),
            end=Position(line=position.line, character=position.character),
        )
        for name, snip, desc in INLINE_TAGS:
            items.append(
                CompletionItem(
                    label=name,
                    kind=CompletionItemKind.Snippet,
                    detail=desc,
                    text_edit=TextEdit(range=edit_range, new_text=snip),
                    filter_text=f"{{{name.lstrip('{')}",
                    insert_text_format=InsertTextFormat.Snippet,
                )
            )
        for v in sorted(set(workspace.asset_index.voice)):
            items.append(
                CompletionItem(
                    label=f"voice:{v}",
                    kind=CompletionItemKind.File,
                    detail="Voice Clip Asset",
                    text_edit=TextEdit(range=edit_range, new_text=f"{{voice:{v}}}"),
                    filter_text=f"{{voice:{v}",
                )
            )
        return CompletionList(is_incomplete=False, items=items)

    if not stripped or re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", stripped):
        items.extend(
            _ci(cid, CompletionItemKind.Class, f"Character: {sym.name}", f"{sym.name}: ")
            for cid, sym in workspace.characters.items()
        )
        items.append(_ci("Narrator", CompletionItemKind.Keyword, "Narration block", "Narrator: "))
        items.extend(
            _ci(f"@{kw}", CompletionItemKind.Keyword, desc, snip, snippet=True)
            for kw, snip, desc in DIRECTIVES
        )
    return CompletionList(is_incomplete=False, items=items)


# ── Semantic Tokens, Folding, Links ──────────────────────────────────────────

SEMANTIC_TOKEN_TYPES = [
    "namespace",
    "class",
    "enumMember",
    "function",
    "variable",
    "keyword",
    "string",
    "macro",
    "comment",
]
SEMANTIC_TOKEN_MODIFIERS = ["declaration", "definition", "readonly", "defaultLibrary"]
LEGEND = SemanticTokensLegend(
    token_types=SEMANTIC_TOKEN_TYPES, token_modifiers=SEMANTIC_TOKEN_MODIFIERS
)
KIND_TO_TOKEN_TYPE: dict[str, int] = {
    "label_header": 5,
    "label_title": 0,
    "label_sep": 5,
    "label_id": 0,
    "jump_keyword": 5,
    "jump_target": 0,
    "call_keyword": 5,
    "call_target": 0,
    "return_keyword": 5,
    "choice_bullet": 5,
    "choice_target": 0,
    "speaker": 1,
    "character_id": 1,
    "character_name": 1,
    "emotion": 2,
    "hook_marker": 5,
    "hook_name": 3,
    "builtin_func": 3,
    "hook_keyword": 5,
    "hook_arg": 6,
    "directive": 5,
    "keyword": 5,
    "include_path": 6,
    "variable": 4,
    "set_op": 5,
    "text_tag": 7,
    "voice_tag": 7,
    "voice_path": 6,
    "beat_id_tag": 7,
    "color_literal": 6,
    "comment": 8,
}


def compute_semantic_tokens(doc: ScriptDocument) -> SemanticTokens:
    data: list[int] = []
    prev_line = prev_char = 0
    for s in sorted(doc.spans, key=lambda x: (x.start_line, x.start_col)):
        if (tok_type := KIND_TO_TOKEN_TYPE.get(s.kind)) is None or (
            length := max(0, s.end_col - s.start_col)
        ) == 0:
            continue
        mod = (
            1
            if s.kind in ("label_id", "character_id")
            or s.metadata.get("is_definition")
            or s.metadata.get("role") == "def"
            else 0
        ) | (8 if s.kind == "builtin_func" else 0)
        dl = s.start_line - prev_line
        dc = s.start_col - prev_char if dl == 0 else s.start_col
        data.extend((dl, dc, length, tok_type, mod))
        prev_line, prev_char = s.start_line, s.start_col
    return SemanticTokens(data=data)


def _node_last_line_0(item: ParsedItem) -> int:
    if isinstance(item, IfBlockNode):
        if item.is_closed and item.end_line > 0:
            return item.end_line - 1
        last = max(0, item.line_number - 1)
        for br in item.branches:
            last = max(last, br.line_number - 1, _ast_last_line_0(br.body))
        if item.else_body:
            last = max(last, _ast_last_line_0(item.else_body))
        return last
    if isinstance(item, ParsedChoiceSet):
        last = max(0, item.line_number - 1)
        for opt in item.options:
            last = max(last, opt.line_number - 1)
            if opt.body:
                last = max(last, _ast_last_line_0(opt.body))
        return last
    return max(-1, getattr(item, "line_number", 0) - 1)


def _ast_last_line_0(items: Sequence[ParsedItem]) -> int:
    return max((_node_last_line_0(it) for it in items), default=-1)


def compute_folding_ranges(doc: ScriptDocument) -> list[FoldingRange]:
    if not doc.ast_items:
        return []
    ranges: list[FoldingRange] = []

    def _walk_items(items: Sequence[ParsedItem]) -> None:
        for item in items:
            if isinstance(item, IfBlockNode):
                start_0 = item.line_number - 1
                end_0 = (
                    item.end_line - 1
                    if item.is_closed and item.end_line > 0
                    else _node_last_line_0(item)
                )
                if end_0 > start_0:
                    ranges.append(
                        FoldingRange(
                            start_line=start_0, end_line=end_0, kind=FoldingRangeKind.Region
                        )
                    )
                for br in item.branches[1:]:
                    br_start = br.line_number - 1
                    br_end = _ast_last_line_0(br.body)
                    if br_end > br_start:
                        ranges.append(
                            FoldingRange(
                                start_line=br_start, end_line=br_end, kind=FoldingRangeKind.Region
                            )
                        )
                for br in item.branches:
                    _walk_items(br.body)
                if item.else_body:
                    _walk_items(item.else_body)
            elif isinstance(item, ParsedChoiceSet):
                for opt in item.options:
                    if opt.body:
                        opt_start = opt.line_number - 1
                        opt_end = _ast_last_line_0(opt.body)
                        if opt_end > opt_start:
                            ranges.append(
                                FoldingRange(
                                    start_line=opt_start,
                                    end_line=opt_end,
                                    kind=FoldingRangeKind.Region,
                                )
                            )
                        _walk_items(opt.body)

    scene_start: int | None = None
    for item in doc.ast_items:
        if isinstance(item, ParsedLabel):
            label_0 = item.line_number - 1
            if scene_start is not None and label_0 - 1 > scene_start:
                ranges.append(
                    FoldingRange(
                        start_line=scene_start,
                        end_line=label_0 - 1,
                        kind=FoldingRangeKind.Region,
                    )
                )
            scene_start = label_0
    if scene_start is not None and len(doc.lines) - 1 > scene_start:
        ranges.append(
            FoldingRange(
                start_line=scene_start,
                end_line=len(doc.lines) - 1,
                kind=FoldingRangeKind.Region,
            )
        )

    _walk_items(doc.ast_items)
    return ranges


def compute_document_links(doc: ScriptDocument, workspace: WorkspaceIndex) -> list[DocumentLink]:
    links: list[DocumentLink] = []
    for span in doc.spans:
        if span.kind == "include_path":
            if target := resolve_include_path(doc.uri, span.value, workspace.root_path):
                links.append(
                    DocumentLink(
                        range=span.range, target=path_to_uri(target), tooltip=f"Open {span.value}"
                    )
                )
        elif (asset := resolve_span_asset(span, workspace)) is not None:
            links.append(
                DocumentLink(
                    range=span.range, target=path_to_uri(asset), tooltip=f"Asset: {asset.name}"
                )
            )
    return links


_RENAME_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_QUOTED_LABEL_RE = re.compile(r"'([A-Za-z_][A-Za-z0-9_]*)'")


def compute_code_lenses(doc: ScriptDocument) -> list[CodeLens]:
    """Return 'Play from here' CodeLens items above every non-anonymous scene."""
    lenses: list[CodeLens] = []
    for sp in sorted(doc.scene_spans.values(), key=lambda s: s.range.start.line):
        line = sp.range.start.line
        lenses.append(
            CodeLens(
                range=Range(start=Position(line=line, character=0), end=Position(line=line, character=0)),
                command=Command(
                    title="▶ Play from here",
                    command="eager.warpAndPlay",
                    arguments=[doc.uri, sp.value],
                ),
            )
        )
    return lenses


def compute_rename(
    doc: ScriptDocument,
    workspace: WorkspaceIndex,
    position: Position,
    new_name: str,
) -> WorkspaceEdit | None:
    """Rename a symbol across the workspace when *new_name* is a valid identifier."""
    if not _RENAME_IDENT_RE.match(new_name):
        return None
    refs = compute_references(doc, workspace, position, include_declaration=True)
    if not refs:
        return None
    changes: dict[str, list[TextEdit]] = {}
    for loc in refs:
        changes.setdefault(loc.uri, []).append(TextEdit(range=loc.range, new_text=new_name))
    return WorkspaceEdit(changes=changes)


def compute_code_actions(
    doc: ScriptDocument,
    workspace: WorkspaceIndex,
    _range: Range,
    diagnostics: Sequence[Diagnostic],
) -> list[CodeAction]:
    """Provide QuickFix code actions for undefined scene labels."""
    del workspace
    actions: list[CodeAction] = []
    lines = doc.text.splitlines()
    end_line = len(lines)
    end_char = len(lines[-1]) if lines else 0
    insert_pos = Position(line=max(0, end_line - 1 if lines else 0), character=end_char)
    seen_labels: set[str] = set()
    for diag in diagnostics:
        if diag.code != "E_UNDEFINED_LABEL":
            continue
        m = _QUOTED_LABEL_RE.search(diag.message)
        if m is None:
            continue
        label = m.group(1)
        if label in seen_labels:
            continue
        seen_labels.add(label)
        display = label.replace("_", " ").title()
        snippet = f"\n\n## {display} --- {label}\nNarrator: ...\n"
        actions.append(
            CodeAction(
                title=f"Create scene '{label}'",
                kind=CodeActionKind.QuickFix,
                diagnostics=[diag],
                edit=WorkspaceEdit(
                    changes={
                        doc.uri: [
                            TextEdit(
                                range=Range(start=insert_pos, end=insert_pos),
                                new_text=snippet,
                            )
                        ]
                    }
                ),
            )
        )
    return actions


def compute_formatting(doc: ScriptDocument, *, tab_size: int = 4) -> list[TextEdit]:
    """Normalize leading tabs, trailing whitespace, and trailing newline."""
    if not doc.text:
        return []
    indent_unit = " " * max(1, tab_size)
    raw_lines = doc.text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    formatted_lines: list[str] = []
    for raw in raw_lines:
        stripped_end = raw.rstrip()
        leading_len = len(stripped_end) - len(stripped_end.lstrip(" \t"))
        prefix = stripped_end[:leading_len].replace("\t", indent_unit)
        formatted_lines.append(prefix + stripped_end[leading_len:])
    formatted = "\n".join(formatted_lines).rstrip("\n") + "\n"
    if formatted == doc.text:
        return []
    orig_lines = doc.text.splitlines(keepends=True)
    if orig_lines and not orig_lines[-1].endswith(("\n", "\r")):
        end_line = len(orig_lines) - 1
        end_char = len(orig_lines[-1])
    else:
        end_line = len(orig_lines)
        end_char = 0
    return [
        TextEdit(
            range=Range(
                start=Position(line=0, character=0),
                end=Position(line=end_line, character=end_char),
            ),
            new_text=formatted,
        )
    ]
