"""Workspace symbol index, document scanner, and AssetCatalog wrapper for Eager-Script LSP."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Iterator, MutableMapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from eager.core.assets import AssetCatalog
from eager.core.types import CHARACTER_KNOWN_KEYS
from eager.script import (
    EagerScriptError,
    IfBlockNode,
    IncludeError,
    ParsedCharacter,
    ParsedChoiceSet,
    ParsedDefault,
    ParsedDialogue,
    ParsedError,
    ParsedItem,
    ParsedLabel,
    ParsedNarration,
    ProjectConfig,
    SceneGraph,
    iter_ast_includes,
    parse,
    parse_with_tokens,
    resolve_includes,
    to_graph,
)
from eager.script.graph import anon_scene_id
from eager.script.tokens import TokenSpan as CoreTokenSpan
from lsprotocol.types import DiagnosticSeverity, Position, Range
from pygls.uris import from_fs_path, to_fs_path

__all__ = [
    "AssetIndex",
    "CharacterSymbol",
    "DocumentSummary",
    "SceneSymbol",
    "ScriptDocument",
    "SymbolOccurrence",
    "SyntaxIssue",
    "TokenSpan",
    "VariableSymbol",
    "WorkspaceIndex",
    "normalize_uri",
    "path_to_uri",
    "resolve_include_path",
    "resolve_span_asset",
    "uri_to_path",
]
_NON_EXPR_CHAR_KEYS = CHARACTER_KNOWN_KEYS | {"pos", "position", "voice", "name"}
_LABEL_REF_KINDS = frozenset({"jump_target", "call_target", "choice_target", "label_ref"})
_MAX_SYNTAX_ERRORS = 30


def uri_to_path(uri: str) -> Path:
    if uri.startswith("file://"):
        return Path(fs_path) if (fs_path := to_fs_path(uri)) else Path(uri[7:])
    return Path(uri)


def path_to_uri(path: Path) -> str:
    resolved = path.resolve()
    return uri if (uri := from_fs_path(str(resolved))) is not None else resolved.as_uri()


def normalize_uri(uri: str) -> str:
    return path_to_uri(uri_to_path(uri)) if uri.startswith("file://") else uri


def resolve_include_path(doc_uri: str, include_value: str, root_path: Path | None) -> Path | None:
    doc_path = uri_to_path(doc_uri)
    boundary = root_path.resolve() if root_path is not None else doc_path.parent.resolve()
    for raw in [doc_path.parent / include_value] + (
        [boundary / include_value] if root_path is not None else []
    ):
        if (target := raw.resolve()).is_relative_to(boundary) and target.is_file():
            return target
    return None


def resolve_span_asset(span: TokenSpan, workspace: WorkspaceIndex) -> Path | None:
    if span.kind not in ("hook_arg", "emotion", "voice_path"):
        return None
    asset_kind = span.metadata.get("asset_kind") or (
        "character" if span.kind == "emotion" else None
    )
    disk_path = workspace.asset_index.resolve_asset_path(
        asset_kind, span.value, character=span.metadata.get("character", "")
    )
    return disk_path if disk_path is not None and disk_path.is_file() else None


@dataclass(frozen=True, slots=True)
class TokenSpan(CoreTokenSpan):
    @property
    def range(self) -> Range:
        return Range(
            start=Position(line=self.start_line, character=self.start_col),
            end=Position(line=self.end_line, character=self.end_col),
        )


@dataclass(frozen=True, slots=True)
class SymbolOccurrence:
    kind: str
    name: str
    span: TokenSpan
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SyntaxIssue:
    message: str
    line: int
    start_col: int
    end_col: int
    severity: DiagnosticSeverity = DiagnosticSeverity.Error


def _search_item(items: Any, target_line_1: int, col_0: int | None = None) -> ParsedItem | None:
    for item in items:
        if getattr(item, "line_number", None) == target_line_1:
            if col_0 is None:
                return item
            start, end = getattr(item, "start_col", 0), getattr(item, "end_col", 0)
            if start <= col_0 <= end or end == 0:
                return item
        if isinstance(item, ParsedChoiceSet):
            for opt in item.options:
                if opt.body and (found := _search_item(opt.body, target_line_1, col_0)) is not None:
                    return found
        elif isinstance(item, IfBlockNode):
            for br in item.branches:
                if (found := _search_item(br.body, target_line_1, col_0)) is not None:
                    return found
            if (
                item.else_body
                and (found := _search_item(item.else_body, target_line_1, col_0)) is not None
            ):
                return found
    return None


def _find_anon_scene(items: Any, parent_scene: str, target_line_1: int) -> str | None:
    anon_counter = 0

    def _walk(sub_items: Any) -> str | None:
        nonlocal anon_counter
        for it in sub_items:
            if isinstance(it, ParsedChoiceSet):
                for opt in it.options:
                    if not opt.body:
                        continue
                    anon_counter += 1
                    anon_id = anon_scene_id(parent_scene, anon_counter)
                    if _search_item(opt.body, target_line_1) is not None:
                        return _find_anon_scene(opt.body, anon_id, target_line_1) or anon_id
            elif isinstance(it, IfBlockNode):
                for br in it.branches:
                    if hit := _walk(br.body):
                        return hit
                if it.else_body and (hit := _walk(it.else_body)):
                    return hit
        return None

    return _walk(items)


def _collect_first_lines(items: Sequence[ParsedItem], out: list[str], limit: int = 3) -> None:
    for item in items:
        if len(out) >= limit:
            return
        if isinstance(item, (ParsedDialogue, ParsedNarration)):
            out.append(item.text[:60] + ("..." if len(item.text) > 60 else ""))
        elif isinstance(item, IfBlockNode):
            for br in item.branches:
                _collect_first_lines(br.body, out, limit)
            if item.else_body:
                _collect_first_lines(item.else_body, out, limit)


class ScriptDocument:
    """Parsed representation of an Eager-Script (.es) document."""

    def __init__(self, uri: str, text: str, *, allow_includes: bool = True) -> None:
        self.uri, self.text, self.lines = uri, text, text.splitlines()
        self.ast_items: list[ParsedItem] = []
        self.scene_graph: SceneGraph | None = None
        self.spans: list[TokenSpan] = []
        self.syntax_errors: list[SyntaxIssue] = []
        self.scene_spans: dict[str, TokenSpan] = {}
        self.occurrences: list[SymbolOccurrence] = []
        self._by_line: dict[int, list[TokenSpan]] = {}
        self._parse(allow_includes=allow_includes)

    def _parse(self, *, allow_includes: bool = True) -> None:
        res = parse_with_tokens(self.text, recovery=True)
        self.ast_items = res.items
        self.spans = [
            TokenSpan(s.kind, s.start_line, s.start_col, s.end_line, s.end_col, s.value, s.metadata)
            for s in res.spans
        ]
        for s in self.spans:
            self._by_line.setdefault(s.start_line, []).append(s)
        for item in self.ast_items:
            if isinstance(item, ParsedError):
                self.syntax_errors.append(
                    SyntaxIssue(
                        item.message, max(0, item.line_number - 1), item.start_col, item.end_col
                    )
                )
                if len(self.syntax_errors) >= _MAX_SYNTAX_ERRORS:
                    break
        try:
            self.scene_graph = to_graph(self.ast_items)
        except EagerScriptError:
            self.scene_graph = None
        for span in self.spans:
            if span.kind == "label_id":
                self.scene_spans[span.value] = span
                self.occurrences.append(
                    SymbolOccurrence("label_def", span.value, span, span.metadata)
                )
            elif span.kind in _LABEL_REF_KINDS:
                self.occurrences.append(
                    SymbolOccurrence(
                        "label_ref", span.metadata.get("scene_id", span.value), span, span.metadata
                    )
                )
            elif span.kind == "character_id":
                self.occurrences.append(
                    SymbolOccurrence("char_def", span.value.lower(), span, span.metadata)
                )
            elif span.kind == "speaker" or (
                span.kind == "hook_arg" and span.metadata.get("character")
            ):
                self.occurrences.append(
                    SymbolOccurrence(
                        "char_ref",
                        (span.metadata.get("character") or span.value).lower(),
                        span,
                        span.metadata,
                    )
                )
            elif span.kind == "variable":
                role = span.metadata.get("role", "read")
                k = "variable_mutation" if role in ("def", "default", "mutation") else "variable_read"
                self.occurrences.append(SymbolOccurrence(k, span.value, span, span.metadata))
            elif span.kind in ("hook_arg", "emotion", "voice_path") and (
                ak := span.metadata.get("asset_kind")
                or ("character" if span.kind == "emotion" else None)
            ):
                self.occurrences.append(
                    SymbolOccurrence(
                        "asset_ref", span.value, span, {**span.metadata, "asset_kind": ak}
                    )
                )

    def get_token_at(self, line: int, col: int) -> TokenSpan | None:
        hits = [s for s in self._by_line.get(line, ()) if s.contains_position(line, col)]
        return (
            min(hits, key=lambda s: (s.end_line - s.start_line, s.end_col - s.start_col))
            if hits
            else None
        )

    def get_item_at_line(self, line_0: int, col_0: int | None = None) -> ParsedItem | None:
        return _search_item(self.ast_items, line_0 + 1, col_0)

    def get_item_at_position(
        self, pos: Position | int, col: int | None = None
    ) -> ParsedItem | None:
        return (
            self.get_item_at_line(pos, col)
            if isinstance(pos, int)
            else self.get_item_at_line(pos.line, pos.character)
        )

    def get_scene_at_line(self, line_0: int) -> str | None:
        target_line = line_0 + 1
        if self.scene_graph is not None and (hit := self.scene_graph.scene_for_line(target_line)):
            return hit
        current_label, items_in_scene = None, []
        for item in self.ast_items:
            if isinstance(item, ParsedLabel):
                if current_label is not None:
                    if anon := _find_anon_scene(items_in_scene, current_label, target_line):
                        return anon
                    if _search_item(items_in_scene, target_line) is not None:
                        return current_label
                current_label, items_in_scene = item.name, []
            elif current_label is not None:
                items_in_scene.append(item)
            if getattr(item, "line_number", 0) == target_line:
                return current_label
        if current_label is not None:
            if anon := _find_anon_scene(items_in_scene, current_label, target_line):
                return anon
            if _search_item(items_in_scene, target_line) is not None:
                return current_label
        return current_label


@dataclass
class SceneSymbol:
    id: str
    display_name: str
    uri: str
    range: Range
    docstring: str = ""
    first_lines: list[str] = field(default_factory=list)
    predecessors: set[str] = field(default_factory=set)
    successors: set[str] = field(default_factory=set)


@dataclass
class CharacterSymbol:
    id: str
    name: str
    uri: str = ""
    range: Range | None = None
    is_defined: bool = False
    attrs: dict[str, str] = field(default_factory=dict)
    dialogue_lines: int = 0
    expressions: set[str] = field(default_factory=set)


@dataclass
class VariableSymbol:
    name: str
    uri: str | None = None
    range: Range | None = None
    default_val: str | None = None
    mutations: list[tuple[str, Range]] = field(default_factory=list)
    reads: list[tuple[str, Range]] = field(default_factory=list)


class AssetIndex:
    """Thin LSP wrapper around :class:`eager.core.assets.AssetCatalog`."""

    def __init__(self) -> None:
        self.catalog = AssetCatalog()
        self.asset_dir: Path | None = None
        self.backgrounds: list[str] = []
        self.images: list[str] = []
        self.audio: list[str] = []
        self.voice: list[str] = []
        self.videos: list[str] = []
        self.characters: dict[str, set[str]] = defaultdict(set)
        self.raw_files: dict[str, Path] = {}
        self.file_paths: dict[str, Path] = {}

    def clear(self) -> None:
        self.backgrounds.clear()
        self.images.clear()
        self.audio.clear()
        self.voice.clear()
        self.videos.clear()
        self.characters.clear()
        self.raw_files.clear()
        self.file_paths.clear()
        self.catalog.invalidate()

    def _sync_from_catalog(self) -> None:
        """Copy the catalog's (cached) inventory into the wrapper lists/dicts."""
        inv = self.catalog.scan()
        self.backgrounds = list(inv.backgrounds)
        self.images = list(inv.images)
        self.audio = list(inv.audio)
        self.voice = list(inv.voice)
        self.videos = list(inv.videos)
        self.raw_files = dict(inv.raw_files)
        self.file_paths = dict(inv.file_paths)
        self.characters = defaultdict(set, {k: set(v) for k, v in inv.characters.items()})

    def scan_assets(self, asset_dir: Path) -> None:
        self.clear()
        self.asset_dir = asset_dir.resolve()
        self.catalog = AssetCatalog(asset_dir)
        self._sync_from_catalog()

    def invalidate_asset_files(self, paths: Iterable[Path]) -> set[str]:
        """Incrementally refresh cached entries for *paths*; return affected keys.

        Existing files are added/updated and missing files removed in the
        catalog's cached index/inventory via
        :meth:`AssetCatalog.invalidate_paths` — no directory rescan (no
        ``rglob``) happens for ordinary file create/change/delete events.
        A full :meth:`scan_assets` rescan is only used when there is no
        populated catalog for the current base, the catalog points at a
        different base, or a directory path signals a structure change.
        With no base at all, the catalog cache is simply invalidated.
        """
        keys: set[str] = set()
        base = self.asset_dir or (self.catalog.asset_dir if self.catalog.asset_dir else None)
        resolved_paths: list[Path] = []
        for p in paths:
            resolved = p.resolve()
            resolved_paths.append(resolved)
            keys.add(resolved.stem.lower())
            if base is not None and resolved.is_relative_to(base):
                rel = resolved.relative_to(base)
                rel_posix = rel.as_posix().lower()
                rel_no_ext = rel.with_suffix("").as_posix().lower()
                keys.add(rel_posix)
                keys.add(rel_no_ext)
                parts = rel.parts
                if parts and parts[0].lower() in ("bg", "backgrounds", "images", "audio", "voice", "movies", "videos"):
                    sub_no_ext = Path(*parts[1:]).with_suffix("").as_posix().lower() if len(parts) > 1 else ""
                    if sub_no_ext:
                        keys.add(sub_no_ext)
                    if len(parts) > 2 and parts[0].lower() == "audio":
                        keys.add(Path(*parts[2:]).with_suffix("").as_posix().lower())
                if parts and parts[0].lower() == "characters":
                    if len(parts) >= 3:
                        cid = parts[1].lower()
                        expr = Path(*parts[2:]).with_suffix("").as_posix().lower()
                        keys.update((cid, expr, f"{cid}/{expr}"))
                    elif len(parts) == 2:
                        stem = Path(parts[1]).stem.lower()
                        keys.add(stem)
                        if "_" in stem:
                            cid, expr = stem.split("_", 1)
                            keys.update((cid, expr, f"{cid}/{expr}"))
        if base is None:
            self.catalog.invalidate()
        elif self.catalog.asset_dir == base and self.catalog.invalidate_paths(resolved_paths):
            # Cache updated in place; scan() returns the rebuilt cached
            # inventory without walking the tree again.
            self._sync_from_catalog()
        else:
            # No populated catalog for this base, a stale catalog pointing
            # elsewhere, or a directory-structure change: full rescan.
            self.scan_assets(base)
        return keys

    def resolve_asset_path(
        self, kind: str | None, identifier: str, *, character: str = ""
    ) -> Path | None:
        if not identifier:
            return None
        try:
            return self.catalog.resolve_by_kind(kind, identifier, character=character)
        except ValueError:
            return None


@dataclass(slots=True)
class DocumentSummary:
    """Compact exported interface summary for closed/unmodified workspace files."""

    uri: str
    labels: dict[str, SceneSymbol] = field(default_factory=dict)
    characters: dict[str, CharacterSymbol] = field(default_factory=dict)
    variables: dict[str, VariableSymbol] = field(default_factory=dict)
    references: dict[str, list[tuple[str, Range]]] = field(
        default_factory=lambda: defaultdict(list)
    )
    char_refs: list[tuple[str, Range, bool]] = field(default_factory=list)
    asset_refs: set[str] = field(default_factory=set)
    include_targets: set[str] = field(default_factory=set)
    scene_spans: dict[str, TokenSpan] = field(default_factory=dict)
    has_return: bool = False


def _asset_keys_for_occurrence(occ: SymbolOccurrence) -> set[str]:
    val = occ.name.strip().lower()
    if not val:
        return set()
    keys = {val}
    if "/" in val:
        keys.add(val.rsplit("/", 1)[-1])
    if "." in val:
        keys.add(val.rsplit(".", 1)[0])
    if char := occ.metadata.get("character"):
        cid = str(char).strip().lower()
        if cid:
            keys.add(cid)
            keys.add(f"{cid}/{val}")
    return keys


def _extract_doc_summary(uri: str, doc: ScriptDocument) -> DocumentSummary:
    ds = DocumentSummary(uri=uri, scene_spans=dict(doc.scene_spans))
    for item in doc.ast_items:
        if isinstance(item, ParsedCharacter):
            cid = item.id.lower()
            cs = ds.characters.setdefault(cid, CharacterSymbol(cid, item.name or cid))
            for k, v in item.attrs:
                cs.attrs[k] = v
                if k == "side_image" and v.strip():
                    ds.asset_refs.add(v.strip().lower())
        elif isinstance(item, ParsedDefault):
            vs = ds.variables.setdefault(item.name, VariableSymbol(item.name))
            vs.default_val = item.expr_src
            if vs.uri is None:
                ln = max(0, item.line_number - 1)
                vs.uri, vs.range = (
                    uri,
                    Range(
                        start=Position(line=ln, character=item.start_col),
                        end=Position(line=ln, character=item.end_col),
                    ),
                )
    for span in doc.spans:
        if span.kind == "label_id":
            doc_lines = []
            li = span.start_line - 1
            while (
                li >= 0
                and doc.lines[li].lstrip().startswith("#")
                and not doc.lines[li].lstrip().startswith("##")
            ):
                doc_lines.append(doc.lines[li].lstrip()[1:].strip())
                li -= 1
            ds.labels[span.value] = SceneSymbol(
                span.value,
                span.metadata.get("display_name", span.value),
                uri,
                span.range,
                docstring="\n".join(reversed(doc_lines)),
            )
            ds.references[span.value].append((uri, span.range))
        elif span.kind in _LABEL_REF_KINDS:
            ds.references[span.metadata.get("scene_id", span.value)].append((uri, span.range))
        elif span.kind == "character_id":
            cid = span.value.lower()
            cs = ds.characters.setdefault(cid, CharacterSymbol(cid, span.metadata.get("name", cid)))
            cs.is_defined, cs.uri, cs.range = True, uri, span.range
            if span.metadata.get("name"):
                cs.name = span.metadata["name"]
            for k, v in span.metadata.get("attrs", {}).items():
                cs.attrs[k] = v
            ds.char_refs.append((cid, span.range, True))
        elif span.kind == "speaker" or (span.kind == "hook_arg" and span.metadata.get("character")):
            cid = (span.metadata.get("character") or span.value).lower()
            cs = ds.characters.setdefault(cid, CharacterSymbol(cid, cid.title()))
            if span.kind == "speaker":
                cs.dialogue_lines += 1
            if expr := span.metadata.get("expression"):
                cs.expressions.add(expr)
            ds.char_refs.append((cid, span.range, False))
        elif span.kind == "variable":
            vs = ds.variables.setdefault(span.value, VariableSymbol(span.value))
            role = span.metadata.get("role", "read")
            if role in ("def", "default"):
                if vs.uri is None or vs.range is None or vs.range.start.line == span.start_line:
                    vs.uri, vs.range, vs.default_val = (
                        uri,
                        span.range,
                        span.metadata.get("default_value", span.metadata.get("default")),
                    )
                else:
                    vs.mutations.append((uri, span.range))
            elif role == "mutation":
                vs.mutations.append((uri, span.range))
            else:
                vs.reads.append((uri, span.range))
        elif span.kind == "return_keyword":
            ds.has_return = True

    for occ in doc.occurrences:
        if occ.kind == "asset_ref":
            ds.asset_refs.update(_asset_keys_for_occurrence(occ))

    if doc.scene_graph:
        for nid, node in doc.scene_graph.nodes.items():
            if sym := ds.labels.get(nid):
                _collect_first_lines(node.body, sym.first_lines)
        for edge in doc.scene_graph.edges:
            if src := ds.labels.get(edge.source):
                src.successors.add(edge.target)
    return ds


class _DocumentStoreView(MutableMapping[str, ScriptDocument]):
    """Dict-like view over open buffers + lazily hydrated closed workspace files."""

    def __init__(self, index: WorkspaceIndex) -> None:
        self._index = index

    def __getitem__(self, uri: str) -> ScriptDocument:
        doc = self._index.get_document(uri)
        if doc is None:
            raise KeyError(uri)
        return doc

    def __setitem__(self, uri: str, doc: ScriptDocument) -> None:
        norm = normalize_uri(uri)
        self._index._register_open_document(norm, doc)

    def __delitem__(self, uri: str) -> None:
        norm = normalize_uri(uri)
        if norm not in self._index._summaries and norm not in self._index._open_docs:
            raise KeyError(uri)
        self._index.remove_document(norm)

    def __iter__(self) -> Iterator[str]:
        seen: set[str] = set()
        for u in list(self._index._summaries):
            seen.add(u)
            yield u
        for u in list(self._index._open_docs):
            if u not in seen:
                yield u

    def __len__(self) -> int:
        return len(set(self._index._summaries) | set(self._index._open_docs))

    def __contains__(self, uri: object) -> bool:
        if not isinstance(uri, str):
            return False
        norm = normalize_uri(uri)
        return norm in self._index._summaries or norm in self._index._open_docs


class WorkspaceIndex:
    """Global index of scenes, characters, variables, and assets across all scripts."""

    def __init__(
        self, root_path: Path | None = None, *, asset_dir: Path | str | None = None
    ) -> None:
        self.root_path = root_path
        self._asset_dir_override: Path | None = Path(asset_dir) if asset_dir is not None else None
        self.config: ProjectConfig = ProjectConfig()
        self._open_docs: dict[str, ScriptDocument] = {}
        self._summaries: dict[str, DocumentSummary] = {}
        self._doc_symbols: dict[str, DocumentSummary] = self._summaries
        self.documents: MutableMapping[str, ScriptDocument] = _DocumentStoreView(self)
        self.labels: dict[str, SceneSymbol] = {}
        self.characters: dict[str, CharacterSymbol] = {}
        self.variables: dict[str, VariableSymbol] = {}
        self.references: dict[str, list[tuple[str, Range]]] = defaultdict(list)
        self.asset_index = AssetIndex()
        self._path_to_uri: dict[Path, str] = {}
        self._include_deps: dict[str, set[str]] = {}
        self._reverse_include_deps: dict[str, set[str]] = defaultdict(set)
        self._doc_label_refs: dict[str, set[str]] = {}
        self._reverse_label_refs: dict[str, set[str]] = defaultdict(set)
        self._doc_var_refs: dict[str, set[str]] = {}
        self._reverse_var_refs: dict[str, set[str]] = defaultdict(set)
        self._doc_asset_refs: dict[str, set[str]] = {}
        self._reverse_asset_refs: dict[str, set[str]] = defaultdict(set)
        self._resolved_doc_graphs: dict[str, SceneGraph] = {}
        self._doc_included_paths: dict[str, set[Path]] = {}
        self._doc_merge_errors: dict[str, list[str]] = {}
        self._graph_dirty: set[str] = set()
        self._merged_graph: SceneGraph | None = None
        self._merge_errors: list[str] = []
        self._merged_graph_dirty: bool = False
        self._refresh_config()

    @property
    def open_documents(self) -> dict[str, ScriptDocument]:
        """Full parsed AST documents for actively open/edited editor buffers."""
        return self._open_docs

    @property
    def summaries(self) -> dict[str, DocumentSummary]:
        """Compact exported interface summaries for all indexed workspace files."""
        return self._summaries

    @property
    def merged_graph(self) -> SceneGraph | None:
        if self._merged_graph_dirty:
            self.flush_graphs()
        return self._merged_graph

    @merged_graph.setter
    def merged_graph(self, value: SceneGraph | None) -> None:
        self._merged_graph = value
        self._merged_graph_dirty = False

    @property
    def merge_errors(self) -> list[str]:
        if self._merged_graph_dirty:
            self.flush_graphs()
        return self._merge_errors

    @merge_errors.setter
    def merge_errors(self, value: list[str]) -> None:
        self._merge_errors = value

    def initialize(self, root_path: Path | str | None = None) -> None:
        if root_path is not None:
            self.root_path = Path(root_path)
        self.scan_workspace()

    def _is_excluded_uri(self, uri: str) -> bool:
        p = uri_to_path(uri).resolve()
        if self.root_path is not None:
            root_res = self.root_path.resolve()
            parts = p.relative_to(root_res).parts if p.is_relative_to(root_res) else p.parts
        else:
            parts = p.parts
        return any(
            part.startswith(".")
            or part in ("node_modules", "__pycache__", ".venv", "venv", "dist", "build")
            for part in parts
        )

    @property
    def asset_dir(self) -> Path:
        if self._asset_dir_override is not None:
            if self._asset_dir_override.is_absolute() or self.root_path is None:
                return self._asset_dir_override
            return self.root_path / self._asset_dir_override
        return (self.root_path / "assets") if self.root_path is not None else Path("assets")

    def _refresh_config(self) -> None:
        if self.root_path and (toml := self.root_path / "game.toml").is_file():
            self.config = ProjectConfig.load(toml)
        if self.root_path:
            self.asset_index.scan_assets(self.asset_dir)

    def scan_workspace(self, read_file: Callable[[Path], str] | None = None) -> None:
        self._refresh_config()
        if not self.root_path or not self.root_path.is_dir():
            return
        root_res = self.root_path.resolve()
        es_files: list[Path] = []
        for es_file in sorted(self.root_path.rglob("*.es")):
            if not es_file.is_file():
                continue
            rel_parts = es_file.relative_to(self.root_path).parts
            if any(
                part.startswith(".")
                or part in ("node_modules", "__pycache__", ".venv", "venv", "dist", "build")
                for part in rel_parts
            ):
                continue
            resolved = es_file.resolve()
            if not resolved.is_relative_to(root_res):
                continue
            es_files.append(resolved)
        if getattr(self.config, "entry_script", None):
            entry_file = (self.root_path / self.config.entry_script).resolve()
            if entry_file.is_relative_to(root_res) and entry_file in es_files:
                es_files.remove(entry_file)
                es_files.insert(0, entry_file)
        scanned_docs: dict[str, ScriptDocument] = {}
        for es_file in es_files:
            try:
                uri = path_to_uri(es_file)
                doc = self.update_document(
                    uri,
                    read_file(es_file) if read_file else es_file.read_text(encoding="utf-8"),
                    rebuild=False,
                    is_open=False,
                )
                scanned_docs[normalize_uri(uri)] = doc
            except OSError:
                pass
        self.flush_graphs(doc_override=scanned_docs)
        self._rebuild_symbols()

    def _extract_doc_include_uris(self, uri: str, doc: ScriptDocument) -> set[str]:
        doc_path = uri_to_path(uri).resolve()
        root_dir = self.root_path.resolve() if self.root_path is not None else doc_path.parent
        targets: set[str] = set()
        for inc in iter_ast_includes(doc.ast_items):
            cand = (doc_path.parent / inc.path).resolve()
            if cand.is_relative_to(root_dir):
                targets.add(normalize_uri(path_to_uri(cand)))
        return targets

    def _collect_dependents(self, uri: str) -> set[str]:
        visited: set[str] = set()
        queue: deque[str] = deque([uri])
        while queue:
            cur = queue.popleft()
            if cur in visited:
                continue
            visited.add(cur)
            for dep in self._reverse_include_deps.get(cur, ()):
                if dep not in visited:
                    queue.append(dep)
        return {u for u in visited if u in self._summaries or u in self._open_docs}

    def _update_include_edges(self, uri: str, doc: ScriptDocument) -> set[str]:
        for old_target in self._include_deps.pop(uri, ()):
            self._reverse_include_deps[old_target].discard(uri)
        new_targets = self._extract_doc_include_uris(uri, doc)
        self._include_deps[uri] = new_targets
        for target in new_targets:
            self._reverse_include_deps[target].add(uri)
        return self._collect_dependents(uri)

    def _clear_reverse_refs(self, uri: str) -> None:
        for lid in self._doc_label_refs.pop(uri, ()):
            self._reverse_label_refs[lid].discard(uri)
        for vid in self._doc_var_refs.pop(uri, ()):
            self._reverse_var_refs[vid].discard(uri)
        for aid in self._doc_asset_refs.pop(uri, ()):
            self._reverse_asset_refs[aid].discard(uri)

    def _update_reverse_refs(self, uri: str, summary: DocumentSummary) -> None:
        self._clear_reverse_refs(uri)
        lrefs = set(summary.labels.keys()) | set(summary.references.keys())
        vrefs = set(summary.variables.keys())
        arefs = set(summary.asset_refs)
        self._doc_label_refs[uri] = lrefs
        self._doc_var_refs[uri] = vrefs
        self._doc_asset_refs[uri] = arefs
        for lid in lrefs:
            self._reverse_label_refs[lid].add(uri)
        for vid in vrefs:
            self._reverse_var_refs[vid].add(uri)
        for aid in arefs:
            self._reverse_asset_refs[aid].add(uri)

    def _register_open_document(self, norm: str, doc: ScriptDocument) -> None:
        self._open_docs[norm] = doc
        summary = _extract_doc_summary(norm, doc)
        summary.include_targets = self._extract_doc_include_uris(norm, doc)
        self._summaries[norm] = summary
        self._path_to_uri[uri_to_path(norm).resolve()] = norm
        self._update_reverse_refs(norm, summary)

    def dependent_uris_for_labels(self, labels: Iterable[str]) -> set[str]:
        out: set[str] = set()
        for lid in labels:
            out.update(self._reverse_label_refs.get(lid, ()))
        return out

    def dependent_uris_for_variables(self, variables: Iterable[str]) -> set[str]:
        out: set[str] = set()
        for vid in variables:
            out.update(self._reverse_var_refs.get(vid, ()))
        return out

    def dependent_uris_for_assets(self, asset_ids: Iterable[str]) -> set[str]:
        out: set[str] = set()
        for aid in asset_ids:
            out.update(self._reverse_asset_refs.get(aid.lower(), ()))
        return out

    def update_document(
        self,
        uri: str,
        text: str,
        *,
        rebuild: bool = True,
        rebuild_graphs: bool = True,
        is_open: bool = True,
    ) -> ScriptDocument:
        norm = normalize_uri(uri)
        if self._is_excluded_uri(norm):
            return self._open_docs.get(norm, ScriptDocument(norm, text))
        doc = ScriptDocument(norm, text)
        if is_open:
            self._open_docs[norm] = doc
        else:
            self._open_docs.pop(norm, None)
        summary = _extract_doc_summary(norm, doc)
        summary.include_targets = self._extract_doc_include_uris(norm, doc)
        self._summaries[norm] = summary
        self._path_to_uri[uri_to_path(norm).resolve()] = norm
        self._update_reverse_refs(norm, summary)
        affected = self._update_include_edges(norm, doc)
        self._graph_dirty.update(affected)
        self._merged_graph_dirty = True
        if rebuild:
            if rebuild_graphs:
                self.flush_graphs(doc_override={norm: doc} if not is_open else None)
            self._rebuild_symbols()
        return doc

    def close_document(self, uri: str, disk_text: str | None = None) -> None:
        """Demote an open document to a lean summary on close, or remove if deleted."""
        norm = normalize_uri(uri)
        self._open_docs.pop(norm, None)
        if disk_text is not None:
            self.update_document(norm, disk_text, rebuild=True, is_open=False)
        else:
            self.remove_document(norm)

    def remove_document(self, uri: str) -> None:
        norm = normalize_uri(uri)
        affected = self._collect_dependents(norm)
        self._open_docs.pop(norm, None)
        self._summaries.pop(norm, None)
        self._resolved_doc_graphs.pop(norm, None)
        self._doc_included_paths.pop(norm, None)
        self._doc_merge_errors.pop(norm, None)
        self._graph_dirty.discard(norm)
        self._path_to_uri.pop(uri_to_path(norm).resolve(), None)
        self._clear_reverse_refs(norm)
        for old_target in self._include_deps.pop(norm, ()):
            self._reverse_include_deps[old_target].discard(norm)
        self._reverse_include_deps.pop(norm, None)
        self._graph_dirty.update(
            u for u in affected if u != norm and (u in self._summaries or u in self._open_docs)
        )
        self._merged_graph_dirty = True
        self.flush_graphs()
        self._rebuild_symbols()

    def get_document(self, uri: str) -> ScriptDocument | None:
        norm = normalize_uri(uri)
        if (open_doc := self._open_docs.get(norm)) is not None:
            return open_doc
        if norm in self._summaries:
            path = uri_to_path(norm)
            if path.is_file():
                try:
                    return ScriptDocument(norm, path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError):
                    return None
        return None

    def flush_graphs(self, *, doc_override: dict[str, ScriptDocument] | None = None) -> None:
        if not self._graph_dirty and not self._merged_graph_dirty:
            return
        root_dir = self.root_path.resolve() if self.root_path is not None else None
        overrides = doc_override or {}

        def _get_ast(path: Path) -> Sequence[ParsedItem]:
            resolved = path.resolve()
            if (u := self._path_to_uri.get(resolved)) is not None and (
                d := overrides.get(u) or self._open_docs.get(u)
            ) is not None:
                return d.ast_items
            return parse(resolved.read_text(encoding="utf-8"), recovery=True)

        for uri in list(self._graph_dirty):
            self._graph_dirty.discard(uri)
            doc = overrides.get(uri) or self.get_document(uri)
            if doc is None:
                continue
            self._doc_merge_errors[uri] = []
            doc_inc: set[Path] = set()
            self._doc_included_paths[uri] = doc_inc
            doc_path = uri_to_path(uri).resolve()
            if doc.ast_items:
                try:
                    resolved_items = resolve_includes(
                        doc.ast_items,
                        doc_path.parent,
                        visited={doc_path},
                        root_dir=root_dir or doc_path.parent,
                        included_paths=doc_inc,
                        get_ast=_get_ast,
                    )
                    self._resolved_doc_graphs[uri] = to_graph(resolved_items)
                except (IncludeError, EagerScriptError, OSError, ValueError) as exc:
                    self._doc_merge_errors[uri] = [str(exc)]
                    if doc.scene_graph is not None:
                        self._resolved_doc_graphs[uri] = doc.scene_graph
                    else:
                        self._resolved_doc_graphs.pop(uri, None)
            else:
                self._resolved_doc_graphs.pop(uri, None)

        all_uris = list(self._summaries)
        self._merge_errors = [
            err for uri in all_uris for err in self._doc_merge_errors.get(uri, ())
        ]
        included_paths: set[Path] = set()
        for inc_set in self._doc_included_paths.values():
            included_paths.update(inc_set)

        valid_graphs = [
            self._resolved_doc_graphs[uri]
            for uri in all_uris
            if uri_to_path(uri).resolve() not in included_paths
            and uri in self._resolved_doc_graphs
        ]
        entry_uri: str | None = None
        if self.root_path is not None and getattr(self.config, "entry_script", None):
            entry_uri = normalize_uri(
                path_to_uri((self.root_path / self.config.entry_script).resolve())
            )
        if entry_uri and entry_uri in self._resolved_doc_graphs:
            self._merged_graph = self._resolved_doc_graphs[entry_uri]
        elif valid_graphs:
            self._merged_graph = valid_graphs[0]
        else:
            self._merged_graph = None
        self._merged_graph_dirty = False

    def _rebuild_index(self) -> None:
        self.flush_graphs()
        self._rebuild_symbols()

    def _rebuild_symbols(self) -> None:
        self.labels.clear()
        self.characters.clear()
        self.variables.clear()
        self.references.clear()

        for uri, ds in list(self._summaries.items()):
            for lid, lsym in ds.labels.items():
                self.labels[lid] = SceneSymbol(
                    lsym.id,
                    lsym.display_name,
                    lsym.uri,
                    lsym.range,
                    docstring=lsym.docstring,
                    first_lines=list(lsym.first_lines),
                    successors=set(lsym.successors),
                )
            for ref_id, ref_list in ds.references.items():
                self.references[ref_id].extend(ref_list)
            for cid, dcs in ds.characters.items():
                if not dcs.is_defined:
                    continue
                cs = self.characters.setdefault(cid, CharacterSymbol(cid, dcs.name))
                cs.is_defined, cs.uri, cs.range = True, dcs.uri, dcs.range
                if dcs.name and dcs.name != cid.title():
                    cs.name = dcs.name
                cs.attrs.update(dcs.attrs)
                cs.dialogue_lines += dcs.dialogue_lines
                cs.expressions.update(dcs.expressions)
            for vid, dvs in ds.variables.items():
                vs = self.variables.setdefault(vid, VariableSymbol(vid))
                if dvs.default_val is not None:
                    vs.default_val = dvs.default_val
                if vs.uri is None and dvs.uri is not None:
                    vs.uri, vs.range = dvs.uri, dvs.range
                vs.mutations.extend(dvs.mutations)
                vs.reads.extend(dvs.reads)
        for ds in list(self._summaries.values()):
            for cid, dcs in ds.characters.items():
                if dcs.is_defined:
                    continue
                target = self.characters.get(cid)
                if target is None:
                    target = next(
                        (
                            sym
                            for sym in self.characters.values()
                            if sym.is_defined and sym.name.strip().lower() == cid
                        ),
                        None,
                    )
                if target is None:
                    target = self.characters.setdefault(cid, CharacterSymbol(cid, dcs.name))
                if dcs.name and dcs.name != cid.title() and target.name == target.id.title():
                    target.name = dcs.name
                target.attrs.update(dcs.attrs)
                target.dialogue_lines += dcs.dialogue_lines
                target.expressions.update(dcs.expressions)
        for lid, lsym in self.labels.items():
            for tgt in lsym.successors:
                if dst := self.labels.get(tgt):
                    dst.predecessors.add(lid)

    def has_any_return(self) -> bool:
        return any(ds.has_return for ds in self._summaries.values())

    def find_duplicate_scene(self, scene_id: str, *, exclude_uri: str) -> str | None:
        norm_excl = normalize_uri(exclude_uri)
        for other_uri, ds in self._summaries.items():
            if other_uri != norm_excl and scene_id in ds.scene_spans:
                return other_uri
        return None

    def iter_character_reference_locations(
        self, cid: str, *, include_declaration: bool = True
    ) -> list[tuple[str, Range]]:
        from eager.core.types import resolve_character_id

        locs: list[tuple[str, Range]] = []
        for uri, ds in self._summaries.items():
            for raw_cid, rng, is_decl in ds.char_refs:
                if is_decl and not include_declaration:
                    continue
                resolved = raw_cid if is_decl else (resolve_character_id(raw_cid, self.characters) or raw_cid)
                if resolved == cid:
                    locs.append((uri, rng))
        return locs

    def invalidate_watched_files(self, changes: Sequence[Any]) -> set[str]:
        """Selectively invalidate caches and return only dependent script URIs."""
        affected: set[str] = set()
        asset_paths: list[Path] = []
        script_changed = False
        config_changed = False
        asset_root = self.asset_dir.resolve() if self.root_path is not None else None

        for ev in changes:
            ev_uri = getattr(ev, "uri", None)
            if not ev_uri:
                continue
            ev_type = getattr(ev, "type", 2)
            change_val = int(getattr(ev_type, "value", ev_type))
            p = uri_to_path(ev_uri).resolve()

            if p.name == "game.toml" and (
                self.root_path is None or p == (self.root_path / "game.toml").resolve()
            ):
                config_changed = True
                continue
            if asset_root is not None and p.is_relative_to(asset_root):
                asset_paths.append(p)
                continue
            if p.suffix.lower() != ".es":
                continue

            norm = normalize_uri(ev_uri)
            if self._is_excluded_uri(norm):
                continue

            if change_val == 3:  # Deleted
                old_summary = self._summaries.get(norm)
                affected.update(self._collect_dependents(norm))
                if old_summary is not None:
                    affected.update(self.dependent_uris_for_labels(old_summary.labels.keys()))
                    affected.update(self.dependent_uris_for_variables(old_summary.variables.keys()))
                self.remove_document(norm)
                affected.discard(norm)
                script_changed = True
            else:  # Created (1) or Changed (2)
                if norm not in self._open_docs and p.is_file():
                    try:
                        text = p.read_text(encoding="utf-8")
                        old_summary = self._summaries.get(norm)
                        self.update_document(norm, text, rebuild=False, is_open=False)
                        new_summary = self._summaries.get(norm)
                        affected.update(self._collect_dependents(norm))
                        labels = set(old_summary.labels if old_summary else ()) | set(
                            new_summary.labels if new_summary else ()
                        )
                        vars_ = set(old_summary.variables if old_summary else ()) | set(
                            new_summary.variables if new_summary else ()
                        )
                        affected.update(self.dependent_uris_for_labels(labels))
                        affected.update(self.dependent_uris_for_variables(vars_))
                        script_changed = True
                    except (OSError, UnicodeDecodeError):
                        pass
                elif norm in self._open_docs:
                    affected.update(self._collect_dependents(norm))

        if config_changed:
            if self.root_path and (toml := self.root_path / "game.toml").is_file():
                self.config = ProjectConfig.load(toml)
            affected.update(self._open_docs.keys())
        if asset_paths:
            asset_keys = self.asset_index.invalidate_asset_files(asset_paths)
            affected.update(self.dependent_uris_for_assets(asset_keys))
        if script_changed:
            self._rebuild_index()
        return affected

    def get_scene(self, scene_id: str) -> SceneSymbol | None:
        return self.labels.get(scene_id)

    def get_character(self, char_id: str) -> CharacterSymbol | None:
        if (low := char_id.lower()) in self.characters:
            return self.characters[low]
        return next((sym for sym in self.characters.values() if sym.name.lower() == low), None)

    def get_variable(self, name: str) -> VariableSymbol | None:
        return self.variables.get(name)

    def get_character_attr_names(self) -> list[str]:
        return sorted(_NON_EXPR_CHAR_KEYS | {k for c in self.characters.values() for k in c.attrs})
