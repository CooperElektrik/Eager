"""LSP feature providers: completion, diagnostics, hover, navigation, and semantic tokens."""

from __future__ import annotations

import re
from typing import Any

import eager.script
from eager.core.assets import check_assets
from eager.core.hooks import BUILTIN_HOOK_NAMES, BUILTIN_HOOK_USAGE, BUILTIN_HOOKS
from eager.core.layout import LayoutResolver
from eager.core.types import TransitionKind, resolve_character_id
from eager.script.expr import BUILTIN_EXPR_FUNCTIONS
from lsprotocol.types import (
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
)

from eager_script_lsp.workspace import (
    ScriptDocument,
    TokenSpan,
    WorkspaceIndex,
    normalize_uri,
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
    "HOOK_KWARGS",
    "HOOK_POSITIONS",
    "HOOK_TRANSITIONS",
    "INLINE_TAGS",
    "KIND_TO_TOKEN_TYPE",
    "LEGEND",
    "SEMANTIC_TOKEN_MODIFIERS",
    "SEMANTIC_TOKEN_TYPES",
    "compute_completions",
    "compute_definition",
    "compute_diagnostics",
    "compute_document_links",
    "compute_document_symbols",
    "compute_folding_ranges",
    "compute_hover",
    "compute_references",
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
        cid = (tok.metadata.get("character") or tok.value).lower()
        return (tok, "char", workspace.get_character(cid))
    if tok.kind == "variable":
        return (tok, "var", workspace.get_variable(tok.value))
    if tok.kind == "hook_name":
        return (tok, "hook", tok.value)
    if tok.kind == "include_path":
        return (tok, "include", resolve_include_path(doc.uri, tok.value, workspace.root_path))
    return (tok, "other", None)


# ── Hover ─────────────────────────────────────────────────────────────────────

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
    if kind == "var" and sym is not None and sym.uri is not None and sym.range is not None:
        return _loc(sym.uri, sym.range)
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
        cid = (tok.metadata.get("character") or tok.value).lower()
        return [
            _loc(uri, s.range)
            for uri, d in workspace.documents.items()
            for s in d.spans
            if (s.kind == "speaker" and s.value.lower() == cid)
            or (s.kind == "character_id" and include_declaration and s.value.lower() == cid)
            or (s.kind == "hook_arg" and (s.metadata.get("character") or "").lower() == cid)
        ]
    if kind == "var" and sym is not None:
        locs = [_loc(u, r) for u, r in sym.mutations + sym.reads]
        if include_declaration and sym.uri and sym.range:
            locs.append(_loc(sym.uri, sym.range))
        return locs
    return []


def compute_document_symbols(doc: ScriptDocument) -> list[DocumentSymbol]:
    symbols: list[DocumentSymbol] = []
    cur_scene: DocumentSymbol | None = None
    for span in doc.spans:
        rng = span.range
        if span.kind == "label_id":
            cur_scene = _doc_sym(
                span.metadata.get("display_name", span.value),
                SymbolKind.Namespace,
                rng,
                detail=span.value,
            )
            cur_scene.children = []
            symbols.append(cur_scene)
        elif span.kind == "character_id":
            symbols.append(
                _doc_sym(
                    span.metadata.get("name", span.value),
                    SymbolKind.Class,
                    rng,
                    detail=f"@{span.value}",
                )
            )
        elif span.kind == "variable" and span.metadata.get("is_definition"):
            symbols.append(
                _doc_sym(
                    f"${span.value}",
                    SymbolKind.Variable,
                    rng,
                    detail=span.metadata.get("default_val"),
                )
            )
        elif cur_scene is not None and isinstance(cur_scene.children, list):
            if span.kind == "choice_target":
                cur_scene.children.append(
                    _doc_sym(f"* -> {span.value}", SymbolKind.EnumMember, rng)
                )
            elif span.kind in ("jump_target", "call_target"):
                cur_scene.children.append(
                    _doc_sym(
                        f"{'->' if span.kind == 'jump_target' else '=>'} {span.value}",
                        SymbolKind.Function,
                        rng,
                    )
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
            target_m = re.search(
                r"Undefined target label ['\"]?([A-Za-z0-9_-]+)['\"]?", err.message
            )
            if target_m and target_m.group(1) in workspace.labels:
                continue
            diagnostics.append(
                _diag(
                    _find_best_range(
                        doc, max(0, err.line_number - 1), target_m.group(1) if target_m else None
                    ),
                    err.message,
                    DiagnosticSeverity.Error,
                    "eager-validator",
                )
            )
        for warn in val_result.warnings:
            if "Subroutine call" in warn.message and any(
                any(s.kind == "return_keyword" for s in d.spans)
                for d in workspace.documents.values()
            ):
                continue
            if (
                m := re.search(
                    r"Label ['\"]?([A-Za-z0-9_-]+)['\"]? is defined but never targeted",
                    warn.message,
                )
            ) and workspace.references.get(m.group(1)):
                continue
            if (
                (
                    m := re.search(
                        r"Label ['\"]?([A-Za-z0-9_-]+)['\"]? is unreachable from the script entry",
                        warn.message,
                    )
                )
                and (sym := workspace.get_scene(m.group(1)))
                and sym.predecessors
            ):
                continue
            is_unreach = (
                "unreachable" in warn.message.lower() or "dead code" in warn.message.lower()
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
    norm_doc_uri = normalize_uri(doc.uri)
    for name, span in doc.scene_spans.items():
        for other_uri, other_doc in workspace.documents.items():
            if normalize_uri(other_uri) != norm_doc_uri and name in other_doc.scene_spans:
                diagnostics.append(
                    _diag(
                        span.range,
                        f"Duplicate scene label '{name}' already defined in '{other_uri}'",
                        DiagnosticSeverity.Error,
                        "eager-validator",
                    )
                )
                break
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
HOOK_KWARGS = [
    ("duration=", "duration=${1:1.0}"),
    ("easing=", "easing=${1:linear}"),
    ("color=", "color=${1:#ffffff}"),
    ("flip_h=", "flip_h=${1:true}"),
    ("z=", "z=${1:0}"),
    ("fade=", "fade=${1:1.0}"),
    ("volume=", "volume=${1:1.0}"),
    ("loop=", "loop=${1:true}"),
]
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
]
INLINE_TAGS = [
    ("{p=...}", "{p=${1:0.5}}", "Pause typewriter effect"),
    ("{speed=...}", "{speed=${1:2.0}}", "Multiply typewriter speed"),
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


def compute_completions(
    doc: ScriptDocument, workspace: WorkspaceIndex, position: Position
) -> CompletionList:
    if not doc.text.strip():
        return CompletionList(is_incomplete=False, items=[])
    line = doc.lines[position.line] if position.line < len(doc.lines) else ""
    prefix = line[: position.character]
    stripped = prefix.lstrip()
    items: list[CompletionItem] = []

    if m := re.search(r"(?:->|=>|>>|>)\s*([A-Za-z0-9_-]*)$", prefix):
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

    if re.search(r"\[[^\]]*$", prefix) or re.match(r"^\s*(?:\$\s*|@(?:if|elif)\s+)", prefix):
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

    if m := re.search(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\(\s*([A-Za-z0-9_]*)$", stripped):
        cid = resolve_character_id(m.group(1), workspace.characters) or m.group(1).lower()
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
        hook_cmd, rest = m.group(1).lower(), m.group(2)
        if re.search(r"\bwith\s+[a-zA-Z_]*$", rest):
            return CompletionList(
                is_incomplete=False,
                items=[
                    _ci(t, CompletionItemKind.EnumMember, "Transition") for t in HOOK_TRANSITIONS
                ],
            )
        if re.search(r"\b(at|to)\s+[a-zA-Z_]*$", rest):
            return CompletionList(
                is_incomplete=False,
                items=[
                    _ci(p, CompletionItemKind.Constant, "Stage position") for p in HOOK_POSITIONS
                ],
            )
        if hook_cmd in ("bg", "scene") and len(rest.split()) <= 1:
            return CompletionList(
                is_incomplete=False,
                items=[
                    _ci(bg, CompletionItemKind.File, "Background asset")
                    for bg in workspace.asset_index.backgrounds
                ],
            )
        if hook_cmd == "image" and len(rest.split()) >= 1:
            return CompletionList(
                is_incomplete=False,
                items=[
                    _ci(img, CompletionItemKind.File, "Image asset")
                    for img in workspace.asset_index.images
                ],
            )
        if hook_cmd in ("show", "hide", "move", "expr"):
            tokens = rest.split()
            if not tokens or (len(tokens) == 1 and not rest.endswith(" ")):
                return CompletionList(
                    is_incomplete=False,
                    items=[
                        _ci(cid, CompletionItemKind.Class, sym.name)
                        for cid, sym in workspace.characters.items()
                    ],
                )
            if hook_cmd in ("show", "expr"):
                cid = resolve_character_id(tokens[0], workspace.characters) or tokens[0].lower()
                if exprs := workspace.asset_index.characters.get(cid):
                    return CompletionList(
                        is_incomplete=False,
                        items=[
                            _ci(e, CompletionItemKind.EnumMember, f"{cid} expression")
                            for e in sorted(exprs)
                        ],
                    )
        if hook_cmd.startswith("play"):
            src = (
                workspace.asset_index.voice
                if hook_cmd == "play_voice"
                else workspace.asset_index.audio
            )
            return CompletionList(
                is_incomplete=False,
                items=[_ci(a, CompletionItemKind.File, "Audio asset") for a in src],
            )
        return CompletionList(
            is_incomplete=False,
            items=[
                _ci(k, CompletionItemKind.Property, "Hook parameter", snip, snippet=True)
                for k, snip in HOOK_KWARGS
            ],
        )

    if prefix.endswith("{"):
        return CompletionList(
            is_incomplete=False,
            items=[
                _ci(name, CompletionItemKind.Snippet, desc, snip, snippet=True)
                for name, snip, desc in INLINE_TAGS
            ],
        )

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
            1 if s.kind in ("label_id", "character_id") or s.metadata.get("is_definition") else 0
        ) | (8 if s.kind == "builtin_func" else 0)
        dl = s.start_line - prev_line
        dc = s.start_col - prev_char if dl == 0 else s.start_col
        data.extend((dl, dc, length, tok_type, mod))
        prev_line, prev_char = s.start_line, s.start_col
    return SemanticTokens(data=data)


def compute_folding_ranges(doc: ScriptDocument) -> list[FoldingRange]:
    ranges: list[FoldingRange] = []
    scene_start: int | None = None
    if_stack: list[int] = []
    for i, raw in enumerate(doc.lines):
        st = raw.strip()
        if st.startswith("## "):
            if scene_start is not None and i - 1 > scene_start:
                ranges.append(
                    FoldingRange(
                        start_line=scene_start, end_line=i - 1, kind=FoldingRangeKind.Region
                    )
                )
            scene_start = i
        elif st.startswith("@if "):
            if_stack.append(i)
        elif st == "@end" and if_stack:
            if i > (s_line := if_stack.pop()):
                ranges.append(
                    FoldingRange(start_line=s_line, end_line=i, kind=FoldingRangeKind.Region)
                )
        elif st.startswith("? "):
            indent = len(raw) - len(raw.lstrip())
            j = i + 1
            while j < len(doc.lines) and (
                not doc.lines[j].strip()
                or (len(doc.lines[j]) - len(doc.lines[j].lstrip())) > indent
            ):
                j += 1
            end_j = j - 1
            while end_j > i and not doc.lines[end_j].strip():
                end_j -= 1
            if end_j > i:
                ranges.append(
                    FoldingRange(start_line=i, end_line=end_j, kind=FoldingRangeKind.Region)
                )
    if scene_start is not None and len(doc.lines) - 1 > scene_start:
        ranges.append(
            FoldingRange(
                start_line=scene_start, end_line=len(doc.lines) - 1, kind=FoldingRangeKind.Region
            )
        )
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
