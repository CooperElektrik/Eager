"""Unit tests for EagerLanguageServer lifecycle, incremental edits, and diagnostics clearing."""

from __future__ import annotations

from pathlib import Path

from lsprotocol import types

from eager_script_lsp.features import BUILTIN_HOOKS
from eager_script_lsp.server import create_server
from eager_script_lsp.workspace import ScriptDocument


def test_server_incremental_edit_and_completion(tmp_path: Path) -> None:
    s = create_server()
    gen = s.protocol.lsp_initialize(
        types.InitializeParams(capabilities=types.ClientCapabilities(), root_uri=tmp_path.as_uri())
    )
    try:
        func, args, kwargs = next(gen)
        gen.send(func(*args, **(kwargs or {})))
    except StopIteration:
        pass
    s.protocol.lsp_initialized(types.InitializedParams())

    uri = (tmp_path / "scene.es").as_uri()
    open_gen = s.protocol.lsp_text_document__did_open(
        types.DidOpenTextDocumentParams(
            text_document=types.TextDocumentItem(
                uri=uri,
                language_id="eager-script",
                version=1,
                text="## Start --- start\nNarrator: Hello\n",
            )
        )
    )
    try:
        for x in open_gen:
            func, a, kw = x
            func(*a, **(kw or {}))
    except TypeError:
        pass

    change_gen = s.protocol.lsp_text_document__did_change(
        types.DidChangeTextDocumentParams(
            text_document=types.VersionedTextDocumentIdentifier(uri=uri, version=2),
            content_changes=[
                types.TextDocumentContentChangePartial(
                    range=types.Range(
                        start=types.Position(line=2, character=0),
                        end=types.Position(line=2, character=0),
                    ),
                    text="~",
                )
            ],
        )
    )
    try:
        for x in change_gen:
            func, a, kw = x
            func(*a, **(kw or {}))
    except TypeError:
        pass

    doc = s.workspace_index.get_document(uri)
    assert doc is not None
    assert len(doc.lines) == 3

    comp_handler = s.protocol.fm.features[types.TEXT_DOCUMENT_COMPLETION]
    comp_res = comp_handler(
        types.CompletionParams(
            text_document=types.TextDocumentIdentifier(uri=uri),
            position=types.Position(line=2, character=1),
        )
    )

    assert len(comp_res.items) == len(BUILTIN_HOOKS)
    bg_item = next(i for i in comp_res.items if i.label == "bg")
    assert bg_item.text_edit is not None
    assert bg_item.text_edit.new_text == "~ bg "
    assert bg_item.filter_text == "~bg"


def test_did_close_untracked_document_publishes_empty_diagnostics(tmp_path: Path) -> None:
    """Closing an untracked or deleted buffer clears diagnostics in the client."""
    s = create_server()
    published_diags: list[types.PublishDiagnosticsParams] = []

    def mock_publish(params: types.PublishDiagnosticsParams) -> None:
        published_diags.append(params)

    s.text_document_publish_diagnostics = mock_publish  # type: ignore[method-assign]

    deleted_uri = (tmp_path / "deleted_nonexistent_buffer.es").as_uri()
    s.workspace_index.documents[deleted_uri] = ScriptDocument(deleted_uri, "## A --- a\n")

    did_close_handler = s.protocol.fm.features[types.TEXT_DOCUMENT_DID_CLOSE]
    did_close_handler(
        types.DidCloseTextDocumentParams(
            text_document=types.TextDocumentIdentifier(uri=deleted_uri)
        )
    )

    assert deleted_uri not in s.workspace_index.documents
    matching = [p for p in published_diags if p.uri == deleted_uri]
    assert len(matching) > 0
    assert len(matching[0].diagnostics) == 0


def test_did_change_defers_graph_merge_until_did_save(tmp_path: Path) -> None:
    s = create_server()
    gen = s.protocol.lsp_initialize(
        types.InitializeParams(capabilities=types.ClientCapabilities(), root_uri=tmp_path.as_uri())
    )
    try:
        func, args, kwargs = next(gen)
        gen.send(func(*args, **(kwargs or {})))
    except StopIteration:
        pass
    s.protocol.lsp_initialized(types.InitializedParams())
    uri = (tmp_path / "scene.es").as_uri()
    s.workspace.put_text_document(
        types.TextDocumentItem(
            uri=uri,
            language_id="eager-script",
            version=1,
            text="## Start --- start\nNarrator: Hi\n",
        )
    )
    s.workspace_index.update_document(uri, "## Start --- start\nNarrator: Hi\n")
    assert s.workspace_index._merged_graph_dirty is False

    did_change = s.protocol.fm.features[types.TEXT_DOCUMENT_DID_CHANGE]
    did_change(
        types.DidChangeTextDocumentParams(
            text_document=types.VersionedTextDocumentIdentifier(uri=uri, version=2),
            content_changes=[
                types.TextDocumentContentChangeWholeDocument(
                    text="## Start --- start\nNarrator: Edited\n"
                )
            ],
        )
    )
    assert s.workspace_index._merged_graph_dirty is True

    did_save = s.protocol.fm.features[types.TEXT_DOCUMENT_DID_SAVE]
    did_save(types.DidSaveTextDocumentParams(text_document=types.TextDocumentIdentifier(uri=uri)))
    assert s.workspace_index._merged_graph_dirty is False


def _drive_initialize(s, tmp_path: Path) -> types.InitializeResult:
    """Run the pygls initialize handshake and capture the InitializeResult."""
    gen = s.protocol.lsp_initialize(
        types.InitializeParams(capabilities=types.ClientCapabilities(), root_uri=tmp_path.as_uri())
    )
    try:
        func, args, kwargs = next(gen)
        gen.send(func(*args, **(kwargs or {})))
    except StopIteration as exc:
        result = exc.value
        assert isinstance(result, types.InitializeResult)
        s.protocol.lsp_initialized(types.InitializedParams())
        return result
    raise AssertionError("lsp_initialize generator did not terminate with an InitializeResult")


def test_initialize_advertises_registered_capabilities(tmp_path: Path) -> None:
    """InitializeResult capabilities must advertise each feature create_server registers (T12)."""
    s = create_server()
    caps = _drive_initialize(s, tmp_path).capabilities

    assert caps.completion_provider is not None
    triggers = caps.completion_provider.trigger_characters or []
    for ch in (">", "?", "~", "@", "$", "[", "{", "(", ":", " ", "=", "/"):
        assert ch in triggers

    assert caps.hover_provider is not None
    assert caps.definition_provider is not None
    assert caps.references_provider is not None
    assert caps.document_symbol_provider is not None

    assert caps.diagnostic_provider is not None
    assert caps.diagnostic_provider.inter_file_dependencies is True

    assert caps.semantic_tokens_provider is not None
    assert caps.semantic_tokens_provider.full
    legend_types = caps.semantic_tokens_provider.legend.token_types
    assert "namespace" in legend_types and "comment" in legend_types

    assert caps.folding_range_provider is not None
    assert caps.document_link_provider is not None
    assert caps.workspace_symbol_provider is not None


def test_initialize_advertises_implemented_and_omits_unimplemented_capabilities(
    tmp_path: Path,
) -> None:
    """Inlay hints stay unadvertised while rename, code actions, code lens, and formatting are active."""
    s = create_server()
    caps = _drive_initialize(s, tmp_path).capabilities

    assert caps.inlay_hint_provider is None
    assert caps.rename_provider is not None
    assert caps.code_action_provider is not None
    assert caps.code_lens_provider is not None
    assert caps.document_formatting_provider is not None

    features = s.protocol.fm.features
    assert types.TEXT_DOCUMENT_INLAY_HINT not in features
    assert types.TEXT_DOCUMENT_RENAME in features
    assert types.TEXT_DOCUMENT_CODE_ACTION in features
    assert types.TEXT_DOCUMENT_CODE_LENS in features
    assert types.TEXT_DOCUMENT_FORMATTING in features


def test_initialize_then_hover_round_trip(tmp_path: Path) -> None:
    """Smoke (T14): create_server + initialize + one hover round-trip."""
    s = create_server()
    result = _drive_initialize(s, tmp_path)
    assert result.capabilities.hover_provider is not None

    uri = (tmp_path / "scene.es").as_uri()
    text = (
        '@character alice "Alice Wonderland"\n'
        "@default fade_t = 0.5\n"
        "## Surface Title --- surface_id\n"
        "@rollback block\n"
        "Alice Wonderland: Hello\n"
    )
    s.workspace.put_text_document(
        types.TextDocumentItem(uri=uri, language_id="eager-script", version=1, text=text)
    )
    s.workspace_index.update_document(uri, text, is_open=True)

    hover_handler = s.protocol.fm.features[types.TEXT_DOCUMENT_HOVER]
    hover = hover_handler(
        types.HoverParams(
            text_document=types.TextDocumentIdentifier(uri=uri),
            position=types.Position(line=3, character=3),
        )
    )
    assert hover is not None
    assert isinstance(hover.contents, types.MarkupContent)
    assert "@rollback" in hover.contents.value
