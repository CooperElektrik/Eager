"""Tests for CodeLens, Rename, CodeAction, and Formatting LSP providers."""

from __future__ import annotations

from pathlib import Path

from lsprotocol.types import (
    CodeActionKind,
    Diagnostic,
    DiagnosticSeverity,
    Position,
    Range,
)

from eager_script_lsp.features import (
    compute_code_actions,
    compute_code_lenses,
    compute_formatting,
    compute_rename,
)
from eager_script_lsp.workspace import WorkspaceIndex, path_to_uri


def test_compute_code_lenses_emits_warp_and_play_per_scene(tmp_path: Path) -> None:
    ws = WorkspaceIndex(tmp_path)
    uri = path_to_uri(tmp_path / "main.es")
    doc = ws.update_document(
        uri,
        "## Intro --- intro\nNarrator: Hello.\n\n## Ending --- ending\nNarrator: Bye.\n",
    )
    lenses = compute_code_lenses(doc)
    assert len(lenses) == 2
    assert lenses[0].range.start.line == 0
    assert lenses[0].command is not None
    assert lenses[0].command.command == "eager.warpAndPlay"
    assert lenses[0].command.arguments == [uri, "intro"]
    assert lenses[1].range.start.line == 3
    assert lenses[1].command is not None
    assert lenses[1].command.arguments == [uri, "ending"]


def test_compute_rename_updates_scene_across_documents(tmp_path: Path) -> None:
    ws = WorkspaceIndex(tmp_path)
    uri_main = path_to_uri(tmp_path / "main.es")
    uri_ch = path_to_uri(tmp_path / "ch1.es")
    doc_main = ws.update_document(uri_main, "## Start --- start\n> target_scene\n")
    ws.update_document(uri_ch, "## Target --- target_scene\nNarrator: Here.\n")

    # Invalid identifier is rejected
    assert compute_rename(doc_main, ws, Position(line=1, character=3), "123-bad") is None

    edit = compute_rename(doc_main, ws, Position(line=1, character=3), "renamed_scene")
    assert edit is not None and edit.changes is not None
    assert uri_main in edit.changes
    assert uri_ch in edit.changes
    assert all(te.new_text == "renamed_scene" for edits in edit.changes.values() for te in edits)


def test_compute_code_actions_offers_scene_scaffold_for_undefined_label(tmp_path: Path) -> None:
    ws = WorkspaceIndex(tmp_path)
    uri = path_to_uri(tmp_path / "main.es")
    doc = ws.update_document(uri, "## Start --- start\n> missing_epilogue\n")
    diag = Diagnostic(
        range=Range(start=Position(line=1, character=0), end=Position(line=1, character=18)),
        message="Jump targets undefined label 'missing_epilogue'",
        severity=DiagnosticSeverity.Error,
        code="E_UNDEFINED_LABEL",
    )
    actions = compute_code_actions(doc, ws, diag.range, [diag])
    assert len(actions) == 1
    assert actions[0].kind == CodeActionKind.QuickFix
    assert actions[0].title == "Create scene 'missing_epilogue'"
    assert actions[0].edit is not None and actions[0].edit.changes is not None
    assert "## Missing Epilogue --- missing_epilogue" in actions[0].edit.changes[uri][0].new_text


def test_compute_formatting_normalizes_tabs_and_trailing_whitespace(tmp_path: Path) -> None:
    ws = WorkspaceIndex(tmp_path)
    uri = path_to_uri(tmp_path / "main.es")

    clean_doc = ws.update_document(uri, "## Start --- start\nNarrator: Clean.\n")
    assert compute_formatting(clean_doc) == []

    dirty_doc = ws.update_document(uri, "## Start --- start   \r\n\tNarrator: Tabbed.  ")
    edits = compute_formatting(dirty_doc, tab_size=4)
    assert len(edits) == 1
    assert edits[0].new_text == "## Start --- start\n    Narrator: Tabbed.\n"
    assert edits[0].range.end.line == 1
    assert edits[0].range.end.character == len("\tNarrator: Tabbed.  ")

    trailing_nl_doc = ws.update_document(uri, "## Start --- start   \n\tNarrator: Tabbed.  \n")
    edits_nl = compute_formatting(trailing_nl_doc, tab_size=4)
    assert len(edits_nl) == 1
    assert edits_nl[0].range.end.line == 2
    assert edits_nl[0].range.end.character == 0
