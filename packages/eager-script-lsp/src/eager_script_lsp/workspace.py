"""Workspace symbol index, document scanner, and AssetCatalog wrapper for Eager-Script LSP."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from eager.core.assets import AUDIO_EXTENSIONS, IMAGE_EXTENSIONS, AssetCatalog
from eager.core.types import CHARACTER_KNOWN_KEYS
from eager.script import (
    EagerScriptError,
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
_ASSET_PREFIX_MAP = {
    "background": ("bg",),
    "image": ("image", "bg"),
    "voice": ("voice",),
    "audio": ("audio",),
}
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
    return None


def _find_anon_scene(items: Any, parent_scene: str, target_line_1: int) -> str | None:
    anon_counter = 0
    for it in items:
        if isinstance(it, ParsedChoiceSet):
            for opt in it.options:
                if not opt.body:
                    continue
                anon_counter += 1
                anon_id = anon_scene_id(parent_scene, anon_counter)
                if any(getattr(sub, "line_number", None) == target_line_1 for sub in opt.body):
                    return anon_id
                if nested := _find_anon_scene(opt.body, anon_id, target_line_1):
                    return nested
    return None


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
        current_label, items_in_scene = None, []
        for item in self.ast_items:
            if isinstance(item, ParsedLabel):
                if current_label is not None and (
                    anon := _find_anon_scene(items_in_scene, current_label, target_line)
                ):
                    return anon
                current_label, items_in_scene = item.name, []
            elif current_label is not None:
                items_in_scene.append(item)
            if getattr(item, "line_number", 0) == target_line:
                return current_label
        if current_label is not None and (
            anon := _find_anon_scene(items_in_scene, current_label, target_line)
        ):
            return anon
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
        self.backgrounds: list[str] = []
        self.images: list[str] = []
        self.audio: list[str] = []
        self.voice: list[str] = []
        self.characters: dict[str, set[str]] = defaultdict(set)
        self.raw_files: dict[str, Path] = {}
        self.file_paths: dict[str, Path] = {}

    def clear(self) -> None:
        self.backgrounds.clear()
        self.images.clear()
        self.audio.clear()
        self.voice.clear()
        self.characters.clear()
        self.raw_files.clear()
        self.file_paths.clear()
        self.catalog.invalidate()

    def scan_assets(self, asset_dir: Path) -> None:
        self.clear()
        self.catalog = AssetCatalog(asset_dir)
        self.catalog._ensure_index()
        if not asset_dir.is_dir():
            return
        img_exts, aud_exts = set(IMAGE_EXTENSIONS) - {""}, set(AUDIO_EXTENSIONS) - {""}
        for p in sorted(asset_dir.rglob("*")):
            if not p.is_file() or p.name.startswith("."):
                continue
            rel = p.relative_to(asset_dir).as_posix()
            self.raw_files[rel] = p
            ext, parts = p.suffix.lower(), Path(rel).parts
            stem_rel = Path(rel).with_suffix("").as_posix()
            if ext in img_exts:
                if parts[0] in ("bg", "backgrounds"):
                    self.backgrounds.append(
                        stem_rel.split("/", 1)[1] if "/" in stem_rel else stem_rel
                    )
                elif parts[0] == "characters":
                    if len(parts) >= 3:
                        cid, expr = parts[1].lower(), Path(parts[2]).stem.lower()
                        self.characters[cid].add(expr)
                        self.file_paths[f"char:{cid}/{expr}"] = p
                    elif len(parts) == 2 and "_" in Path(parts[1]).stem:
                        cid, expr = Path(parts[1]).stem.split("_", 1)
                        self.characters[cid.lower()].add(expr.lower())
                        self.file_paths[f"char:{cid.lower()}/{expr.lower()}"] = p
                else:
                    self.images.append(stem_rel.removeprefix("images/"))
            elif ext in aud_exts:
                if parts[0] == "voice" or (
                    len(parts) >= 2 and parts[0] == "audio" and parts[1] == "voice"
                ):
                    self.voice.extend(
                        (stem_rel.split("voice/", 1)[1] if "voice/" in stem_rel else stem_rel, rel)
                    )
                else:
                    self.audio.append(stem_rel.removeprefix("audio/"))

    def resolve_asset_path(
        self, kind: str | None, identifier: str, *, character: str = ""
    ) -> Path | None:
        if not identifier:
            return None
        try:
            if (
                hit := self.catalog.resolve_by_kind(kind, identifier, character=character)
            ) is not None:
                return hit
        except ValueError:
            return None
        if kind == "character":
            cid = character.strip().lower()
            for ext in IMAGE_EXTENSIONS:
                for p in (
                    f"{cid}/{identifier}{ext}",
                    f"{cid}_{identifier}{ext}",
                    f"characters/{cid}/{identifier}{ext}",
                    f"characters/{cid}_{identifier}{ext}",
                ):
                    if p in self.raw_files:
                        return self.raw_files[p]
            return None
        exts = AUDIO_EXTENSIONS if kind in ("audio", "voice") else IMAGE_EXTENSIONS
        for pre in ("", *_ASSET_PREFIX_MAP.get(kind or "", ())):
            for ext in exts:
                if (
                    k := (f"{pre}/{identifier}{ext}" if pre else f"{identifier}{ext}")
                ) in self.raw_files:
                    return self.raw_files[k]
        return None


@dataclass
class _DocSymbols:
    labels: dict[str, SceneSymbol] = field(default_factory=dict)
    characters: dict[str, CharacterSymbol] = field(default_factory=dict)
    variables: dict[str, VariableSymbol] = field(default_factory=dict)
    references: dict[str, list[tuple[str, Range]]] = field(
        default_factory=lambda: defaultdict(list)
    )


def _extract_doc_symbols(uri: str, doc: ScriptDocument) -> _DocSymbols:
    ds = _DocSymbols()
    for item in doc.ast_items:
        if isinstance(item, ParsedCharacter):
            cid = item.id.lower()
            cs = ds.characters.setdefault(cid, CharacterSymbol(cid, item.name or cid))
            for k, v in item.attrs:
                cs.attrs[k] = v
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
        elif span.kind == "speaker" or (span.kind == "hook_arg" and span.metadata.get("character")):
            cid = (span.metadata.get("character") or span.value).lower()
            cs = ds.characters.setdefault(cid, CharacterSymbol(cid, cid.title()))
            if span.kind == "speaker":
                cs.dialogue_lines += 1
            if expr := span.metadata.get("expression"):
                cs.expressions.add(expr)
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

    if doc.scene_graph:
        for nid, node in doc.scene_graph.nodes.items():
            if sym := ds.labels.get(nid):
                for item in node.body:
                    if (
                        isinstance(item, (ParsedDialogue, ParsedNarration))
                        and len(sym.first_lines) < 3
                    ):
                        sym.first_lines.append(
                            item.text[:60] + ("..." if len(item.text) > 60 else "")
                        )
        for edge in doc.scene_graph.edges:
            if src := ds.labels.get(edge.source):
                src.successors.add(edge.target)
    return ds


class WorkspaceIndex:
    """Global index of scenes, characters, variables, and assets across all scripts."""

    def __init__(self, root_path: Path | None = None) -> None:
        self.root_path = root_path
        self.config: ProjectConfig = ProjectConfig()
        self.documents: dict[str, ScriptDocument] = {}
        self._doc_symbols: dict[str, _DocSymbols] = {}
        self.labels: dict[str, SceneSymbol] = {}
        self.characters: dict[str, CharacterSymbol] = {}
        self.variables: dict[str, VariableSymbol] = {}
        self.references: dict[str, list[tuple[str, Range]]] = defaultdict(list)
        self.asset_index = AssetIndex()
        self.merged_graph: SceneGraph | None = None
        self.merge_errors: list[str] = []
        self._refresh_config()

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
        for es_file in es_files:
            try:
                self.update_document(
                    path_to_uri(es_file),
                    read_file(es_file) if read_file else es_file.read_text(encoding="utf-8"),
                    rebuild=False,
                )
            except OSError:
                pass
        self._rebuild_index()

    def update_document(self, uri: str, text: str, *, rebuild: bool = True) -> ScriptDocument:
        norm = normalize_uri(uri)
        if self._is_excluded_uri(norm):
            return self.documents.get(norm, ScriptDocument(norm, text))
        doc = ScriptDocument(norm, text)
        self.documents[norm] = doc
        self._doc_symbols[norm] = _extract_doc_symbols(norm, doc)
        if rebuild:
            self._rebuild_index()
        return doc

    def remove_document(self, uri: str) -> None:
        norm = normalize_uri(uri)
        self.documents.pop(norm, None)
        self._doc_symbols.pop(norm, None)
        self._rebuild_index()

    def get_document(self, uri: str) -> ScriptDocument | None:
        return self.documents.get(normalize_uri(uri))

    def _rebuild_index(self) -> None:
        self.labels.clear()
        self.characters.clear()
        self.variables.clear()
        self.references.clear()
        self.merge_errors.clear()

        path_to_doc = {uri_to_path(uri).resolve(): doc for uri, doc in self.documents.items()}
        root_dir = self.root_path.resolve() if self.root_path is not None else None

        def _read_doc_or_disk(path: Path) -> str:
            resolved = path.resolve()
            if resolved in path_to_doc:
                return path_to_doc[resolved].text
            return resolved.read_text(encoding="utf-8")

        included_paths: set[Path] = set()
        resolved_doc_graphs: dict[str, SceneGraph] = {}
        for uri, doc in self.documents.items():
            doc_path = uri_to_path(uri).resolve()
            if doc.ast_items:
                try:
                    resolved_items = resolve_includes(
                        doc.ast_items,
                        doc_path.parent,
                        visited={doc_path},
                        root_dir=root_dir or doc_path.parent,
                        included_paths=included_paths,
                        read_file=_read_doc_or_disk,
                    )
                    resolved_doc_graphs[uri] = to_graph(resolved_items)
                except (IncludeError, EagerScriptError, OSError, ValueError) as exc:
                    self.merge_errors.append(str(exc))
                    if doc.scene_graph is not None:
                        resolved_doc_graphs[uri] = doc.scene_graph

        valid_graphs = [
            resolved_doc_graphs[uri]
            for uri in self.documents
            if uri_to_path(uri).resolve() not in included_paths and uri in resolved_doc_graphs
        ]
        entry_uri: str | None = None
        if self.root_path is not None and getattr(self.config, "entry_script", None):
            entry_uri = normalize_uri(
                path_to_uri((self.root_path / self.config.entry_script).resolve())
            )
        if entry_uri and entry_uri in resolved_doc_graphs:
            self.merged_graph = resolved_doc_graphs[entry_uri]
        elif valid_graphs:
            self.merged_graph = valid_graphs[0]
        else:
            self.merged_graph = None

        for uri, doc in self.documents.items():
            if (ds := self._doc_symbols.get(uri)) is None:
                ds = _extract_doc_symbols(uri, doc)
                self._doc_symbols[uri] = ds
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
        for uri in self.documents:
            ds = self._doc_symbols[uri]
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
