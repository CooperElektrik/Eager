"""Language server protocol implementation for Eager-Script screenplays."""

from __future__ import annotations

import importlib.metadata
import logging
import threading
from pathlib import Path
from typing import Any

from lsprotocol import types
from pygls.exceptions import JsonRpcRequestCancelled
from pygls.feature_manager import is_thread_function
from pygls.lsp.server import LanguageServer
from pygls.protocol.language_server import LanguageServerProtocol

from eager_script_lsp.features import (
    LEGEND,
    compute_code_actions,
    compute_code_lenses,
    compute_completions,
    compute_definition,
    compute_diagnostics,
    compute_document_links,
    compute_document_symbols,
    compute_folding_ranges,
    compute_formatting,
    compute_hover,
    compute_references,
    compute_rename,
    compute_semantic_tokens,
    compute_workspace_symbols,
)
from eager_script_lsp.workspace import ScriptDocument, WorkspaceIndex, normalize_uri, uri_to_path

_FALLBACK_SERVER_VERSION = "0.10.0"


def _detect_server_version() -> str:
    try:
        return importlib.metadata.version("eager-script-lsp")
    except (importlib.metadata.PackageNotFoundError, ImportError):
        return _FALLBACK_SERVER_VERSION


_SERVER_VERSION = _detect_server_version()

logger = logging.getLogger(__name__)
__all__ = ["EagerLanguageServer", "EagerLanguageServerProtocol", "create_server"]


class EagerLanguageServerProtocol(LanguageServerProtocol):
    """LanguageServerProtocol with cooperative per-request cancellation for threaded handlers."""

    def __init__(self, server: Any, converter: Any) -> None:
        super().__init__(server, converter)
        self._cancel_lock = threading.Lock()
        self._cancel_events: dict[Any, threading.Event] = {}
        self._thread_local = threading.local()

    def is_current_request_cancelled(self) -> bool:
        ev: threading.Event | None = getattr(self._thread_local, "cancel_event", None)
        return ev.is_set() if ev is not None else False

    def _execute_handler(
        self,
        msg_id: Any,
        handler: Any,
        callback: Any,
        args: tuple[Any, ...] | None = None,
        kwargs: dict[str, Any] | None = None,
    ) -> Any:
        if is_thread_function(handler):
            cancel_ev = threading.Event()
            with self._cancel_lock:
                self._cancel_events[msg_id] = cancel_ev
            pos_args = args or ()
            kw_args = kwargs or {}

            def _run_threaded() -> Any:
                self._thread_local.cancel_event = cancel_ev
                try:
                    return handler(*pos_args, **kw_args)
                finally:
                    self._thread_local.cancel_event = None
                    with self._cancel_lock:
                        self._cancel_events.pop(msg_id, None)

            future = self._server.thread_pool.submit(_run_threaded)
            self._request_futures[msg_id] = future

            def _cleanup(_fut: Any) -> None:
                with self._cancel_lock:
                    self._cancel_events.pop(msg_id, None)

            future.add_done_callback(_cleanup)
            future.add_done_callback(callback)
            return None
        return super()._execute_handler(msg_id, handler, callback, args=args, kwargs=kwargs)

    def _handle_cancel_notification(self, msg_id: Any) -> None:
        with self._cancel_lock:
            if (ev := self._cancel_events.get(msg_id)) is not None:
                ev.set()
        super()._handle_cancel_notification(msg_id)


class EagerLanguageServer(LanguageServer):
    """Eager-Script Language Server."""

    def __init__(self, *args: Any, asset_dir: str | None = None, **kwargs: Any) -> None:
        kwargs.setdefault("protocol_cls", EagerLanguageServerProtocol)
        super().__init__("eager-script-lsp", _SERVER_VERSION, *args, **kwargs)
        self._asset_dir: str | None = asset_dir
        self.workspace_index: WorkspaceIndex = WorkspaceIndex(Path.cwd(), asset_dir=asset_dir)
        # Intentionally global (U15): most compute_* handlers traverse the
        # shared WorkspaceIndex aggregates (labels/characters/variables/
        # references/asset_index), which mutations rebuild *in place*
        # (WorkspaceIndex._rebuild_symbols clears and repopulates those
        # dicts, flush_graphs mutates graph caches, and merged_graph may
        # flush lazily during a read). Read handlers are not pure either:
        # _get_or_sync_doc can call update_document. A per-document lock
        # alone would therefore still race cross-document reads, and
        # snapshotting the whole index per request is not yet implemented.
        # The one safe narrowing: ScriptDocuments are replaced wholesale
        # by update_document and never mutated after construction, so
        # document-only handlers (document symbols, semantic tokens,
        # folding ranges) snapshot the doc reference under this lock and
        # compute outside it (see the registration loop in create_server).
        self._lock = threading.RLock()
        self._uri_generations: dict[str, int] = {}
        self._workspace_generation: int = 0
        self._debounce_timers: dict[str, threading.Timer] = {}
        self._debounce_delay: float = 0.08

    def bump_uri_generation(self, uri: str) -> int:
        norm = normalize_uri(uri)
        with self._lock:
            gen = self._uri_generations.get(norm, 0) + 1
            self._uri_generations[norm] = gen
            return gen

    def get_uri_generation(self, uri: str) -> int:
        norm = normalize_uri(uri)
        with self._lock:
            return self._uri_generations.get(norm, 0)

    def is_generation_current(self, uri: str, expected_gen: int) -> bool:
        norm = normalize_uri(uri)
        with self._lock:
            return self._uri_generations.get(norm, 0) == expected_gen

    def cancel_debounce_timer(self, uri: str) -> None:
        norm = normalize_uri(uri)
        with self._lock:
            if (timer := self._debounce_timers.pop(norm, None)) is not None:
                timer.cancel()

    def cancel_all_timers(self) -> None:
        with self._lock:
            for timer in self._debounce_timers.values():
                timer.cancel()
            self._debounce_timers.clear()

    def is_request_cancelled(self) -> bool:
        proto = getattr(self, "protocol", None)
        if isinstance(proto, EagerLanguageServerProtocol):
            return proto.is_current_request_cancelled()
        return False

    def raise_if_cancelled(self) -> None:
        if self.is_request_cancelled():
            raise JsonRpcRequestCancelled("Request cancelled")

    def supports_pull_diagnostics(self) -> bool:
        caps = getattr(self, "client_capabilities", None)
        td = getattr(caps, "text_document", None)
        return getattr(td, "diagnostic", None) is not None

    def supports_diagnostic_refresh(self) -> bool:
        caps = getattr(self, "client_capabilities", None)
        ws = getattr(caps, "workspace", None)
        diag = getattr(ws, "diagnostics", None)
        return bool(getattr(diag, "refresh_support", False))


def create_server(asset_dir: str | None = None) -> EagerLanguageServer:
    """Create and configure an EagerLanguageServer instance with all LSP features."""
    server = EagerLanguageServer(asset_dir=asset_dir)

    def _get_or_sync_doc(uri: str) -> ScriptDocument | None:
        with server._lock:
            if (doc := server.workspace_index.get_document(uri)) is not None:
                return doc
            try:
                return server.workspace_index.update_document(
                    uri, server.workspace.get_text_document(uri).source
                )
            except (KeyError, ValueError, OSError) as e:
                logger.debug("Could not sync doc from workspace for %s: %s", uri, e)
                return None

    def _validate_and_publish(
        uri: str,
        *,
        check_disk_assets: bool = True,
        expected_gen: int | None = None,
    ) -> None:
        if server.supports_pull_diagnostics():
            return
        if server.is_request_cancelled():
            return
        if expected_gen is not None and not server.is_generation_current(uri, expected_gen):
            return
        with server._lock:
            doc = _get_or_sync_doc(uri)
            if doc is None:
                return
            if expected_gen is not None and not server.is_generation_current(uri, expected_gen):
                return
            diags = compute_diagnostics(
                doc, server.workspace_index, check_disk_assets=check_disk_assets
            )
        if server.is_request_cancelled():
            return
        if expected_gen is not None and not server.is_generation_current(uri, expected_gen):
            return
        server.text_document_publish_diagnostics(
            types.PublishDiagnosticsParams(uri=uri, diagnostics=diags)
        )

    def _validate_uris(uris: list[str] | set[str], *, check_disk_assets: bool = True) -> None:
        if server.supports_pull_diagnostics():
            if server.supports_diagnostic_refresh():
                try:
                    server.workspace_diagnostic_refresh(None)
                except Exception:
                    logger.debug("workspace/diagnostic/refresh failed", exc_info=True)
            return
        for doc_uri in list(uris):
            if server.is_request_cancelled():
                return
            if not server.workspace_index._is_excluded_uri(doc_uri):
                _validate_and_publish(doc_uri, check_disk_assets=check_disk_assets)

    def _validate_all() -> None:
        with server._lock:
            targets = list(server.workspace_index.open_documents.keys())
            if not targets:
                targets = list(server.workspace_index.summaries.keys())
        _validate_uris(targets)

    def _sync_and_validate(
        uri: str,
        fallback_text: str | None = None,
        *,
        all_docs: bool = True,
        check_assets: bool = True,
        rebuild_graphs: bool = True,
    ) -> None:
        with server._lock:
            try:
                text = server.workspace.get_text_document(uri).source
            except (KeyError, ValueError, OSError):
                if fallback_text is None:
                    return
                text = fallback_text
            server.workspace_index.update_document(
                uri, text, rebuild_graphs=rebuild_graphs, is_open=True
            )
            gen = server.bump_uri_generation(uri)
            if rebuild_graphs:
                server._workspace_generation += 1
        if all_docs:
            _validate_all()
        else:
            _validate_and_publish(uri, check_disk_assets=check_assets, expected_gen=gen)

    @server.feature(types.INITIALIZE)
    def on_initialize(params: types.InitializeParams) -> None:
        root = (
            uri_to_path(params.root_uri)
            if params.root_uri
            else (
                uri_to_path(params.workspace_folders[0].uri)
                if params.workspace_folders
                else Path.cwd()
            )
        )
        with server._lock:
            server.workspace_index = WorkspaceIndex(root, asset_dir=server._asset_dir)
            server.workspace_index.initialize()
            server._workspace_generation += 1

    @server.feature(types.SHUTDOWN)
    def on_shutdown(_params: Any = None) -> None:
        server.cancel_all_timers()

    @server.feature(types.TEXT_DOCUMENT_DID_OPEN)
    @server.thread()
    def on_did_open(params: types.DidOpenTextDocumentParams) -> None:
        uri = params.text_document.uri
        server.cancel_debounce_timer(uri)
        with server._lock:
            existing = server.workspace_index.open_documents.get(normalize_uri(uri))
        if existing is not None and existing.text == params.text_document.text:
            _validate_and_publish(uri)
            return
        _sync_and_validate(uri, params.text_document.text)

    @server.feature(types.TEXT_DOCUMENT_DID_CHANGE)
    def on_did_change(params: types.DidChangeTextDocumentParams) -> None:
        uri = params.text_document.uri
        fb = (
            params.content_changes[-1].text
            if params.content_changes and getattr(params.content_changes[-1], "range", None) is None
            else None
        )
        with server._lock:
            try:
                text = server.workspace.get_text_document(uri).source
            except (KeyError, ValueError, OSError):
                if fb is None:
                    return
                text = fb
            server.workspace_index.update_document(uri, text, rebuild_graphs=False, is_open=True)
            gen = server.bump_uri_generation(uri)

        if server.supports_pull_diagnostics():
            return

        server.cancel_debounce_timer(uri)
        if server._debounce_delay <= 0:
            _validate_and_publish(uri, check_disk_assets=False, expected_gen=gen)
            return

        norm = normalize_uri(uri)

        def _run_debounced() -> None:
            with server._lock:
                server._debounce_timers.pop(norm, None)
            _validate_and_publish(uri, check_disk_assets=False, expected_gen=gen)

        timer = threading.Timer(server._debounce_delay, _run_debounced)
        timer.daemon = True
        with server._lock:
            server._debounce_timers[norm] = timer
        timer.start()

    @server.feature(types.TEXT_DOCUMENT_DID_SAVE)
    @server.thread()
    def on_did_save(params: types.DidSaveTextDocumentParams) -> None:
        server.cancel_debounce_timer(params.text_document.uri)
        _sync_and_validate(params.text_document.uri)

    @server.feature(types.TEXT_DOCUMENT_DID_CLOSE)
    @server.thread()
    def on_did_close(params: types.DidCloseTextDocumentParams) -> None:
        uri, path = params.text_document.uri, uri_to_path(params.text_document.uri)
        server.cancel_debounce_timer(uri)
        with server._lock:
            server.bump_uri_generation(uri)
            server._workspace_generation += 1
            if path.exists():
                try:
                    server.workspace_index.close_document(uri, path.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError) as e:
                    logger.debug("Failed to reload closed doc from disk for %s: %s", uri, e)
                    server.workspace_index.close_document(uri, None)
            else:
                server.workspace_index.close_document(uri, None)
                server.text_document_publish_diagnostics(
                    types.PublishDiagnosticsParams(uri=uri, diagnostics=[])
                )
        _validate_all()

    @server.feature(types.WORKSPACE_DID_CHANGE_WATCHED_FILES)
    @server.thread()
    def on_did_change_watched_files(params: types.DidChangeWatchedFilesParams) -> None:
        with server._lock:
            affected = server.workspace_index.invalidate_watched_files(params.changes)
            server._workspace_generation += 1
            open_targets = [
                u for u in affected if u in server.workspace_index.open_documents
            ]
        if open_targets:
            _validate_uris(open_targets, check_disk_assets=True)
        elif affected and server.supports_pull_diagnostics() and server.supports_diagnostic_refresh():
            try:
                server.workspace_diagnostic_refresh(None)
            except Exception:
                logger.debug("workspace/diagnostic/refresh failed", exc_info=True)

    @server.feature(
        types.TEXT_DOCUMENT_DIAGNOSTIC,
        types.DiagnosticOptions(inter_file_dependencies=True, workspace_diagnostics=False),
    )
    @server.thread()
    def on_diagnostic(
        params: types.DocumentDiagnosticParams,
    ) -> types.RelatedFullDocumentDiagnosticReport | types.RelatedUnchangedDocumentDiagnosticReport:
        server.raise_if_cancelled()
        uri = params.text_document.uri
        with server._lock:
            doc = _get_or_sync_doc(uri)
            result_id = f"{server._workspace_generation}:{server.get_uri_generation(uri)}"
            if doc is not None and params.previous_result_id == result_id:
                return types.RelatedUnchangedDocumentDiagnosticReport(result_id=result_id)
            diags = (
                compute_diagnostics(doc, server.workspace_index, check_disk_assets=True)
                if doc is not None
                else []
            )
        server.raise_if_cancelled()
        return types.RelatedFullDocumentDiagnosticReport(items=diags, result_id=result_id)

    @server.feature(
        types.TEXT_DOCUMENT_COMPLETION,
        types.CompletionOptions(
            trigger_characters=[">", "?", "~", "@", "$", "[", "{", "(", ":", " ", "=", "/"],
            resolve_provider=False,
        ),
    )
    @server.thread()
    def on_completion(params: types.CompletionParams) -> types.CompletionList:
        server.raise_if_cancelled()
        with server._lock:
            if (doc := _get_or_sync_doc(params.text_document.uri)) is None:
                return types.CompletionList(is_incomplete=False, items=[])
            res = compute_completions(doc, server.workspace_index, params.position)
        server.raise_if_cancelled()
        return res

    @server.feature(types.WORKSPACE_SYMBOL)
    @server.thread()
    def on_workspace_symbol(params: types.WorkspaceSymbolParams) -> list[types.SymbolInformation]:
        server.raise_if_cancelled()
        with server._lock:
            res = compute_workspace_symbols(server.workspace_index, params.query)
        server.raise_if_cancelled()
        return res

    # The trailing flag marks document-only handlers: their compute_*
    # functions read only the ScriptDocument, which update_document
    # replaces wholesale (never mutates), so the doc reference fetched
    # under the lock is a safe snapshot and they may compute outside it.
    # All other handlers read shared WorkspaceIndex state and keep the
    # global lock for the whole compute (see the _lock comment above).
    for feat, opts, fn, default, doc_only in (
        (
            types.TEXT_DOCUMENT_HOVER,
            None,
            lambda d, p: compute_hover(d, server.workspace_index, p.position),
            None,
            False,
        ),
        (
            types.TEXT_DOCUMENT_DEFINITION,
            None,
            lambda d, p: compute_definition(d, server.workspace_index, p.position),
            None,
            False,
        ),
        (
            types.TEXT_DOCUMENT_REFERENCES,
            None,
            lambda d, p: compute_references(
                d,
                server.workspace_index,
                p.position,
                include_declaration=p.context.include_declaration,
            ),
            [],
            False,
        ),
        (
            types.TEXT_DOCUMENT_DOCUMENT_SYMBOL,
            None,
            lambda d, _p: compute_document_symbols(d),
            [],
            True,
        ),
        (
            types.TEXT_DOCUMENT_SEMANTIC_TOKENS_FULL,
            LEGEND,
            lambda d, _p: compute_semantic_tokens(d),
            types.SemanticTokens(data=[]),
            True,
        ),
        (types.TEXT_DOCUMENT_FOLDING_RANGE, None, lambda d, _p: compute_folding_ranges(d), [], True),
        (
            types.TEXT_DOCUMENT_DOCUMENT_LINK,
            types.DocumentLinkOptions(resolve_provider=False),
            lambda d, _p: compute_document_links(d, server.workspace_index),
            [],
            False,
        ),
        (
            types.TEXT_DOCUMENT_CODE_LENS,
            types.CodeLensOptions(resolve_provider=False),
            lambda d, _p: compute_code_lenses(d),
            [],
            True,
        ),
        (
            types.TEXT_DOCUMENT_RENAME,
            None,
            lambda d, p: compute_rename(d, server.workspace_index, p.position, p.new_name),
            None,
            False,
        ),
        (
            types.TEXT_DOCUMENT_CODE_ACTION,
            types.CodeActionOptions(code_action_kinds=[types.CodeActionKind.QuickFix]),
            lambda d, p: compute_code_actions(
                d, server.workspace_index, p.range, p.context.diagnostics
            ),
            [],
            False,
        ),
        (
            types.TEXT_DOCUMENT_FORMATTING,
            None,
            lambda d, p: compute_formatting(d, tab_size=p.options.tab_size),
            [],
            True,
        ),
    ):

        def _reg(
            f: str = feat,
            o: Any = opts,
            handler: Any = fn,
            dflt: Any = default,
            doc_snapshot: bool = doc_only,
        ) -> None:
            @server.feature(f, o)
            @server.thread()
            def _h(params: Any) -> Any:
                server.raise_if_cancelled()
                if doc_snapshot:
                    with server._lock:
                        doc = _get_or_sync_doc(params.text_document.uri)
                    if doc is None:
                        return dflt
                    res = handler(doc, params)
                else:
                    with server._lock:
                        if (doc := _get_or_sync_doc(params.text_document.uri)) is None:
                            return dflt
                        res = handler(doc, params)
                server.raise_if_cancelled()
                return res

        _reg()

    return server
