"""Plan 03 LSP tests: concurrency, pull diagnostics, two-tier caching, watchers, and dual-AST."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from lsprotocol import types
from pygls.exceptions import JsonRpcRequestCancelled
from pygls.feature_manager import is_thread_function

from eager_script_lsp.features import (
    compute_completions,
    compute_diagnostics,
    compute_document_symbols,
    compute_hover,
    compute_references,
    compute_semantic_tokens,
)
from eager_script_lsp.server import create_server
from eager_script_lsp.workspace import AssetIndex, ScriptDocument, WorkspaceIndex, path_to_uri


def _init_server(server, root_path: Path, *, pull_diag: bool = False) -> None:
    td_caps = types.TextDocumentClientCapabilities(
        diagnostic=types.DiagnosticClientCapabilities() if pull_diag else None
    )
    ws_caps = types.WorkspaceClientCapabilities(
        diagnostics=types.DiagnosticWorkspaceClientCapabilities(refresh_support=True)
        if pull_diag
        else None
    )
    gen = server.protocol.lsp_initialize(
        types.InitializeParams(
            capabilities=types.ClientCapabilities(text_document=td_caps, workspace=ws_caps),
            root_uri=root_path.as_uri(),
        )
    )
    try:
        func, args, kwargs = next(gen)
        gen.send(func(*args, **(kwargs or {})))
    except StopIteration:
        pass
    server.protocol.lsp_initialized(types.InitializedParams())


def test_server_pull_diagnostics_and_unchanged_report(tmp_path: Path) -> None:
    """LSP 3.17 textDocument/diagnostic returns full/unchanged reports and suppresses redundant pushes."""
    (tmp_path / "main.es").write_text("## Start --- start\n> missing_target\n", encoding="utf-8")
    s = create_server()
    published: list[types.PublishDiagnosticsParams] = []
    s.__dict__["text_document_publish_diagnostics"] = published.append
    _init_server(s, tmp_path, pull_diag=True)

    uri = (tmp_path / "main.es").as_uri()
    open_gen = s.protocol.lsp_text_document__did_open(
        types.DidOpenTextDocumentParams(
            text_document=types.TextDocumentItem(
                uri=uri,
                language_id="eager-script",
                version=1,
                text="## Start --- start\n> missing_target\n",
            )
        )
    )
    try:
        for fn, a, kw in open_gen:
            fn(*a, **(kw or {}))
    except TypeError:
        pass
    # Pull-capable client should not receive redundant push diagnostics on open
    assert published == []

    diag_handler = s.protocol.fm.features[types.TEXT_DOCUMENT_DIAGNOSTIC]
    assert is_thread_function(diag_handler)

    rep1 = diag_handler(
        types.DocumentDiagnosticParams(text_document=types.TextDocumentIdentifier(uri=uri))
    )
    assert isinstance(rep1, types.RelatedFullDocumentDiagnosticReport)
    assert any("missing_target" in d.message for d in rep1.items)
    assert rep1.result_id is not None

    rep2 = diag_handler(
        types.DocumentDiagnosticParams(
            text_document=types.TextDocumentIdentifier(uri=uri),
            previous_result_id=rep1.result_id,
        )
    )
    assert isinstance(rep2, types.RelatedUnchangedDocumentDiagnosticReport)
    assert rep2.result_id == rep1.result_id

    # Edit removes the broken jump -> result_id changes and full report clears error
    change_gen = s.protocol.lsp_text_document__did_change(
        types.DidChangeTextDocumentParams(
            text_document=types.VersionedTextDocumentIdentifier(uri=uri, version=2),
            content_changes=[
                types.TextDocumentContentChangeWholeDocument(
                    text="## Start --- start\nNarrator: Fixed\n"
                )
            ],
        )
    )
    try:
        for fn, a, kw in change_gen:
            fn(*a, **(kw or {}))
    except TypeError:
        pass

    rep3 = diag_handler(
        types.DocumentDiagnosticParams(
            text_document=types.TextDocumentIdentifier(uri=uri),
            previous_result_id=rep1.result_id,
        )
    )
    assert isinstance(rep3, types.RelatedFullDocumentDiagnosticReport)
    assert rep3.items == []
    assert rep3.result_id != rep1.result_id


def test_server_threaded_handlers_and_cancel_request(tmp_path: Path) -> None:
    """Heavy handlers run via @server.thread() and cooperate with $/cancelRequest."""
    s = create_server()
    _init_server(s, tmp_path, pull_diag=False)

    for feat in (
        types.TEXT_DOCUMENT_DID_OPEN,
        types.TEXT_DOCUMENT_DID_SAVE,
        types.TEXT_DOCUMENT_DID_CLOSE,
        types.WORKSPACE_DID_CHANGE_WATCHED_FILES,
        types.TEXT_DOCUMENT_DIAGNOSTIC,
        types.TEXT_DOCUMENT_COMPLETION,
        types.WORKSPACE_SYMBOL,
    ):
        assert is_thread_function(s.protocol.fm.features[feat])

    started = threading.Event()
    cancelled_seen = threading.Event()

    @s.feature("custom/slow_test")
    @s.thread()
    def _slow(_params: object) -> str:
        started.set()
        for _ in range(100):
            if s.is_request_cancelled():
                cancelled_seen.set()
                s.raise_if_cancelled()
            time.sleep(0.01)
        return "done"

    responses: list[tuple[object, object]] = []

    def _cb(fut) -> None:
        try:
            responses.append(("ok", fut.result()))
        except JsonRpcRequestCancelled:
            responses.append(("cancelled", None))

    s.protocol._execute_handler("req-99", _slow, _cb, args=(None,))
    assert started.wait(timeout=2.0)
    s.protocol._handle_cancel_notification("req-99")
    assert cancelled_seen.wait(timeout=2.0)
    deadline = time.monotonic() + 2.0
    while not responses and time.monotonic() < deadline:
        time.sleep(0.01)
    assert responses == [("cancelled", None)]
    s.thread_pool.shutdown(wait=True)


def test_server_debounced_did_change_supersedes_stale_validation(tmp_path: Path) -> None:
    """Rapid didChange keystrokes cancel prior debounce timers and never publish stale diagnostics."""
    s = create_server()
    s._debounce_delay = 0.04
    published: list[types.PublishDiagnosticsParams] = []
    s.__dict__["text_document_publish_diagnostics"] = published.append
    _init_server(s, tmp_path, pull_diag=False)

    uri = (tmp_path / "rapid.es").as_uri()
    s.workspace.put_text_document(
        types.TextDocumentItem(
            uri=uri,
            language_id="eager-script",
            version=1,
            text="## Start --- start\n> bad_target\n",
        )
    )
    did_change = s.protocol.fm.features[types.TEXT_DOCUMENT_DID_CHANGE]
    did_change(
        types.DidChangeTextDocumentParams(
            text_document=types.VersionedTextDocumentIdentifier(uri=uri, version=1),
            content_changes=[
                types.TextDocumentContentChangeWholeDocument(text="## Start --- start\n> bad_target\n")
            ],
        )
    )
    # Immediately supersede with valid text before debounce timer fires
    s.workspace.put_text_document(
        types.TextDocumentItem(
            uri=uri,
            language_id="eager-script",
            version=2,
            text="## Start --- start\nNarrator: Good\n",
        )
    )
    did_change(
        types.DidChangeTextDocumentParams(
            text_document=types.VersionedTextDocumentIdentifier(uri=uri, version=2),
            content_changes=[
                types.TextDocumentContentChangeWholeDocument(text="## Start --- start\nNarrator: Good\n")
            ],
        )
    )
    time.sleep(0.15)
    assert len(published) == 1
    assert published[0].diagnostics == []


def test_two_tier_workspace_caching_and_reactive_watched_files(tmp_path: Path) -> None:
    """Closed files hold only lean summaries; watched file events selectively invalidate dependents."""
    (tmp_path / "assets" / "bg").mkdir(parents=True)
    (tmp_path / "assets" / "bg" / "forest.png").write_bytes(b"PNG")
    (tmp_path / "a.es").write_text(
        '@character alice "Alice"\n## Scene A --- scene_a\n~ bg missing_park\nAlice: In A\n',
        encoding="utf-8",
    )
    (tmp_path / "b.es").write_text(
        "## Scene B --- scene_b\n~ bg forest\nAlice: In B\n",
        encoding="utf-8",
    )

    ws = WorkspaceIndex(tmp_path)
    ws.initialize()

    uri_a = path_to_uri(tmp_path / "a.es")
    uri_b = path_to_uri(tmp_path / "b.es")

    # Closed files are in summaries, NOT retained as full ASTs in open_documents
    assert uri_a in ws.summaries and uri_b in ws.summaries
    assert ws.open_documents == {}
    assert "scene_a" in ws.labels and "scene_b" in ws.labels

    # Open buffer promotes to open_documents; close demotes back to summary
    doc_a = ws.update_document(uri_a, (tmp_path / "a.es").read_text(encoding="utf-8"), is_open=True)
    assert uri_a in ws.open_documents
    assert len(compute_references(doc_a, ws, types.Position(line=3, character=1))) == 3

    ws.close_document(uri_a, (tmp_path / "a.es").read_text(encoding="utf-8"))
    assert uri_a not in ws.open_documents
    assert uri_a in ws.summaries

    # Adding missing_park.png selectively invalidates ONLY a.es (not b.es)
    park_file = tmp_path / "assets" / "bg" / "missing_park.png"
    park_file.write_bytes(b"PNG")
    affected = ws.invalidate_watched_files(
        [types.FileEvent(uri=park_file.as_uri(), type=types.FileChangeType.Created)]
    )
    assert uri_a in affected
    assert uri_b not in affected
    assert "missing_park" in ws.asset_index.backgrounds

    # Removing forest.png selectively invalidates ONLY b.es (not a.es)
    forest_file = tmp_path / "assets" / "bg" / "forest.png"
    forest_file.unlink()
    affected2 = ws.invalidate_watched_files(
        [types.FileEvent(uri=forest_file.as_uri(), type=types.FileChangeType.Deleted)]
    )
    assert uri_b in affected2
    assert uri_a not in affected2


def test_server_watched_files_only_revalidates_affected_open_docs(tmp_path: Path) -> None:
    """workspace/didChangeWatchedFiles revalidates only dependent open documents."""
    (tmp_path / "assets" / "bg").mkdir(parents=True)
    (tmp_path / "a.es").write_text("## A --- a\n~ bg park\n", encoding="utf-8")
    (tmp_path / "b.es").write_text("## B --- b\nNarrator: Independent\n", encoding="utf-8")

    s = create_server()
    published: list[types.PublishDiagnosticsParams] = []
    s.__dict__["text_document_publish_diagnostics"] = published.append
    _init_server(s, tmp_path, pull_diag=False)

    uri_a = path_to_uri(tmp_path / "a.es")
    uri_b = path_to_uri(tmp_path / "b.es")
    s.workspace_index.update_document(uri_a, "## A --- a\n~ bg park\n", is_open=True)
    s.workspace_index.update_document(uri_b, "## B --- b\nNarrator: Independent\n", is_open=True)

    park_png = tmp_path / "assets" / "bg" / "park.png"
    park_png.write_bytes(b"PNG")
    published.clear()

    watched_handler = s.protocol.fm.features[types.WORKSPACE_DID_CHANGE_WATCHED_FILES]
    watched_handler(
        types.DidChangeWatchedFilesParams(
            changes=[types.FileEvent(uri=park_png.as_uri(), type=types.FileChangeType.Created)]
        )
    )
    assert [p.uri for p in published] == [uri_a]
    assert published[0].diagnostics == []


def test_rollback_completions_hover_semantic_tokens_and_hook_expr_hover(tmp_path: Path) -> None:
    """@rollback block/fix completions, hover, semantic tokens, and hook {expr} hover work."""
    ws = WorkspaceIndex(tmp_path)
    text = (
        '@character alice "Alice Wonderland"\n'
        "@default fade_t = 0.5\n"
        "## Surface Title --- surface_id\n"
        "@rollback block\n"
        "@rollback fix\n"
        "@rollback \n"
        "~ bg park duration={fade_t + 0.2}\n"
        "Alice Wonderland: Hello\n"
    )
    doc = ws.update_document((tmp_path / "main.es").as_uri(), text)

    # Surface names preserved in document symbols
    syms = compute_document_symbols(doc)
    scene_sym = next(s for s in syms if s.kind == types.SymbolKind.Namespace and s.name != "Preamble")
    assert scene_sym.name == "Surface Title"
    assert scene_sym.detail == "surface_id"

    # @rollback in directive completion list & sub-completions for block/fix
    dir_comp = compute_completions(
        ScriptDocument("file:///d.es", "@"), ws, types.Position(line=0, character=1)
    )
    assert any(it.label == "@rollback" for it in dir_comp.items)

    rb_comp = compute_completions(doc, ws, types.Position(line=5, character=10))
    assert {it.label for it in rb_comp.items} == {"block", "fix"}

    # Hover on @rollback and on block / fix
    h_dir = compute_hover(doc, ws, types.Position(line=3, character=3))
    assert h_dir is not None and isinstance(h_dir.contents, types.MarkupContent)
    assert "@rollback" in h_dir.contents.value

    h_block = compute_hover(doc, ws, types.Position(line=3, character=12))
    assert h_block is not None and isinstance(h_block.contents, types.MarkupContent)
    assert "block" in h_block.contents.value.lower()

    h_fix = compute_hover(doc, ws, types.Position(line=4, character=11))
    assert h_fix is not None and isinstance(h_fix.contents, types.MarkupContent)
    assert "fix" in h_fix.contents.value.lower()

    # Hover on variable inside hook {expr} interpolation
    h_var = compute_hover(doc, ws, types.Position(line=6, character=22))
    assert h_var is not None and isinstance(h_var.contents, types.MarkupContent)
    assert "$fade_t" in h_var.contents.value

    # Semantic tokens must remain strictly monotonic (non-overlapping)
    sem = compute_semantic_tokens(doc)
    assert len(sem.data) > 0 and len(sem.data) % 5 == 0
    for i in range(0, len(sem.data), 5):
        if sem.data[i] == 0 and i > 0:
            assert sem.data[i + 1] >= 0

    # No false-positive hook warnings for interpolation
    diags = compute_diagnostics(doc, ws, check_disk_assets=False)
    assert not any("duration" in d.message for d in diags)


def test_incremental_workspace_reindex_benchmark(tmp_path: Path) -> None:
    """Incremental single-file update in a 50-file workspace stays well under 200 ms."""
    for idx in range(50):
        (tmp_path / f"ch_{idx:02d}.es").write_text(
            f"## Chapter {idx} --- ch_{idx}\nNarrator: Line 1.\nNarrator: Line 2.\n> ch_{(idx + 1) % 50}\n",
            encoding="utf-8",
        )
    ws = WorkspaceIndex(tmp_path)
    ws.initialize()
    assert len(ws.labels) == 50
    assert ws.open_documents == {}

    target_uri = (tmp_path / "ch_25.es").as_uri()
    t0 = time.perf_counter()
    ws.update_document(
        target_uri,
        "## Chapter 25 --- ch_25\nNarrator: Updated line.\n> ch_26\n",
        is_open=True,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 200.0, f"Incremental re-index took {elapsed_ms:.1f} ms"


def test_asset_index_invalidate_one_png_does_not_rescan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """invalidate_asset_files updates one PNG incrementally: no scan_assets, no rglob (U13/C11)."""
    assets_dir = tmp_path / "assets"
    (assets_dir / "bg").mkdir(parents=True)
    (assets_dir / "bg" / "park.png").write_bytes(b"PNG")
    (assets_dir / "bg" / "forest.png").write_bytes(b"PNG")

    idx = AssetIndex()
    idx.scan_assets(assets_dir)
    assert set(idx.backgrounds) == {"park", "forest"}

    scan_calls: list[Path] = []
    orig_scan_assets = idx.scan_assets

    def _counting_scan_assets(asset_dir: Path) -> None:
        scan_calls.append(asset_dir)
        orig_scan_assets(asset_dir)

    monkeypatch.setattr(idx, "scan_assets", _counting_scan_assets)

    rglob_calls: list[str] = []
    orig_rglob = Path.rglob

    def _counting_rglob(self: Path, pattern: str) -> object:
        rglob_calls.append(pattern)
        return orig_rglob(self, pattern)

    monkeypatch.setattr(Path, "rglob", _counting_rglob)

    # Created PNG: affected keys identical to the former full-rescan behaviour.
    beach = assets_dir / "bg" / "beach.png"
    beach.write_bytes(b"PNG")
    keys = idx.invalidate_asset_files([beach])
    assert keys == {"beach", "bg/beach", "bg/beach.png"}
    assert scan_calls == []
    assert rglob_calls == []
    assert "beach" in idx.backgrounds
    assert idx.resolve_asset_path("background", "beach") == beach.resolve()

    # Deleted PNG: removed from the cached inventory, still no rescan.
    (assets_dir / "bg" / "park.png").unlink()
    keys = idx.invalidate_asset_files([assets_dir / "bg" / "park.png"])
    assert keys == {"park", "bg/park", "bg/park.png"}
    assert scan_calls == []
    assert rglob_calls == []
    assert "park" not in idx.backgrounds
    assert "forest" in idx.backgrounds
    assert idx.resolve_asset_path("background", "park") is None
