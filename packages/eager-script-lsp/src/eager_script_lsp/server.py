"""Language server protocol implementation for Eager-Script screenplays."""

from __future__ import annotations

import importlib.metadata
import logging
from pathlib import Path
from typing import Any

from lsprotocol import types
from pygls.lsp.server import LanguageServer

from eager_script_lsp.features import (
    LEGEND,
    compute_completions,
    compute_definition,
    compute_diagnostics,
    compute_document_links,
    compute_document_symbols,
    compute_folding_ranges,
    compute_hover,
    compute_references,
    compute_semantic_tokens,
    compute_workspace_symbols,
)
from eager_script_lsp.workspace import ScriptDocument, WorkspaceIndex, uri_to_path

try:
    _SERVER_VERSION: str = importlib.metadata.version("eager-script-lsp")
except (importlib.metadata.PackageNotFoundError, ImportError):
    _SERVER_VERSION = "0.9.0"

logger = logging.getLogger(__name__)
__all__ = ["EagerLanguageServer", "create_server"]


class EagerLanguageServer(LanguageServer):
    """Eager-Script Language Server."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__("eager-script-lsp", _SERVER_VERSION, *args, **kwargs)
        self.workspace_index: WorkspaceIndex = WorkspaceIndex(Path.cwd())


def create_server() -> EagerLanguageServer:
    """Create and configure an EagerLanguageServer instance with all LSP features."""
    server = EagerLanguageServer()

    def _get_or_sync_doc(uri: str) -> ScriptDocument | None:
        if (doc := server.workspace_index.get_document(uri)) is not None:
            return doc
        try:
            return server.workspace_index.update_document(
                uri, server.workspace.get_text_document(uri).source
            )
        except (KeyError, ValueError, OSError) as e:
            logger.debug("Could not sync doc from workspace for %s: %s", uri, e)
            return None

    def _validate_and_publish(uri: str, *, check_disk_assets: bool = True) -> None:
        if (doc := _get_or_sync_doc(uri)) is not None:
            diags = compute_diagnostics(
                doc, server.workspace_index, check_disk_assets=check_disk_assets
            )
            server.text_document_publish_diagnostics(
                types.PublishDiagnosticsParams(uri=uri, diagnostics=diags)
            )

    def _validate_all() -> None:
        for doc_uri in list(server.workspace_index.documents):
            if not server.workspace_index._is_excluded_uri(doc_uri):
                _validate_and_publish(doc_uri)

    def _sync_and_validate(
        uri: str,
        fallback_text: str | None = None,
        *,
        all_docs: bool = True,
        check_assets: bool = True,
        rebuild_graphs: bool = True,
    ) -> None:
        try:
            text = server.workspace.get_text_document(uri).source
        except (KeyError, ValueError, OSError):
            if fallback_text is None:
                return
            text = fallback_text
        server.workspace_index.update_document(uri, text, rebuild_graphs=rebuild_graphs)
        if all_docs:
            _validate_all()
        else:
            _validate_and_publish(uri, check_disk_assets=check_assets)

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
        server.workspace_index = WorkspaceIndex(root)
        server.workspace_index.initialize()

    @server.feature(types.TEXT_DOCUMENT_DID_OPEN)
    def on_did_open(params: types.DidOpenTextDocumentParams) -> None:
        uri = params.text_document.uri
        existing = server.workspace_index.get_document(uri)
        if existing is not None and existing.text == params.text_document.text:
            _validate_and_publish(uri)
            return
        _sync_and_validate(uri, params.text_document.text)

    @server.feature(types.TEXT_DOCUMENT_DID_CHANGE)
    def on_did_change(params: types.DidChangeTextDocumentParams) -> None:
        fb = (
            params.content_changes[-1].text
            if params.content_changes and getattr(params.content_changes[-1], "range", None) is None
            else None
        )
        _sync_and_validate(
            params.text_document.uri,
            fb,
            all_docs=False,
            check_assets=False,
            rebuild_graphs=False,
        )

    @server.feature(types.TEXT_DOCUMENT_DID_SAVE)
    def on_did_save(params: types.DidSaveTextDocumentParams) -> None:
        _sync_and_validate(params.text_document.uri)

    @server.feature(types.TEXT_DOCUMENT_DID_CLOSE)
    def on_did_close(params: types.DidCloseTextDocumentParams) -> None:
        uri, path = params.text_document.uri, uri_to_path(params.text_document.uri)
        if path.exists():
            try:
                server.workspace_index.update_document(uri, path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError) as e:
                logger.debug("Failed to reload closed doc from disk for %s: %s", uri, e)
        else:
            server.workspace_index.remove_document(uri)
            server.text_document_publish_diagnostics(
                types.PublishDiagnosticsParams(uri=uri, diagnostics=[])
            )
        _validate_all()

    @server.feature(
        types.TEXT_DOCUMENT_COMPLETION,
        types.CompletionOptions(
            trigger_characters=[">", "?", "~", "@", "$", "[", "{", "(", ":", " ", "=", "/"],
            resolve_provider=False,
        ),
    )
    def on_completion(params: types.CompletionParams) -> types.CompletionList:
        return (
            compute_completions(doc, server.workspace_index, params.position)
            if (doc := _get_or_sync_doc(params.text_document.uri))
            else types.CompletionList(is_incomplete=False, items=[])
        )

    @server.feature(types.WORKSPACE_SYMBOL)
    def on_workspace_symbol(params: types.WorkspaceSymbolParams) -> list[types.SymbolInformation]:
        return compute_workspace_symbols(server.workspace_index, params.query)

    for feat, opts, fn, default in (
        (
            types.TEXT_DOCUMENT_HOVER,
            None,
            lambda d, p: compute_hover(d, server.workspace_index, p.position),
            None,
        ),
        (
            types.TEXT_DOCUMENT_DEFINITION,
            None,
            lambda d, p: compute_definition(d, server.workspace_index, p.position),
            None,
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
        ),
        (types.TEXT_DOCUMENT_DOCUMENT_SYMBOL, None, lambda d, _p: compute_document_symbols(d), []),
        (
            types.TEXT_DOCUMENT_SEMANTIC_TOKENS_FULL,
            LEGEND,
            lambda d, _p: compute_semantic_tokens(d),
            types.SemanticTokens(data=[]),
        ),
        (types.TEXT_DOCUMENT_FOLDING_RANGE, None, lambda d, _p: compute_folding_ranges(d), []),
        (
            types.TEXT_DOCUMENT_DOCUMENT_LINK,
            types.DocumentLinkOptions(resolve_provider=False),
            lambda d, _p: compute_document_links(d, server.workspace_index),
            [],
        ),
    ):

        def _reg(f: str = feat, o: Any = opts, handler: Any = fn, dflt: Any = default) -> None:
            @server.feature(f, o)
            def _h(params: Any) -> Any:
                return (
                    handler(doc, params)
                    if (doc := _get_or_sync_doc(params.text_document.uri))
                    else dflt
                )

        _reg()

    return server
