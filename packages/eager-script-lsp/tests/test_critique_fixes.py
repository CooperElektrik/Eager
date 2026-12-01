"""Regression tests for LSP folding, in-memory asset diagnostics, and incremental indexing."""

from __future__ import annotations

from pathlib import Path

from eager_script_lsp.features import compute_diagnostics, compute_folding_ranges
from eager_script_lsp.workspace import ScriptDocument, WorkspaceIndex


def test_folding_ranges_for_question_mark_choices() -> None:
    text = """\
## Intro --- intro
? "Go left"
    Narrator: You went left.
    ? "Open door"
        Narrator: Inside.
? "Go right"
    Narrator: You went right.
"""
    doc = ScriptDocument("file:///choices.es", text)
    ranges = compute_folding_ranges(doc)
    spans = {(r.start_line, r.end_line) for r in ranges}
    # Scene + outer choice 1 + inner choice + outer choice 2
    assert (0, 6) in spans
    assert (1, 4) in spans
    assert (3, 4) in spans
    assert (5, 6) in spans


def test_compute_diagnostics_uses_in_memory_catalog(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets" / "bg"
    assets_dir.mkdir(parents=True)
    (assets_dir / "classroom.png").write_bytes(b"PNG")

    ws = WorkspaceIndex(tmp_path)
    ws.asset_index.scan_assets(tmp_path / "assets")
    # Remove file from disk after scanning to prove diagnostics use in-memory catalog
    (assets_dir / "classroom.png").unlink()

    text = """\
## Start --- start
~ bg classroom
~ bg missing_bg
Narrator: Hello.
"""
    doc = ws.update_document("file:///main.es", text)
    diags = compute_diagnostics(doc, ws, check_disk_assets=True)
    msgs = [d.message for d in diags]
    assert not any("classroom" in m for m in msgs)
    assert any("missing_bg" in m for m in msgs)


def test_incremental_workspace_index_update_and_remove() -> None:
    ws = WorkspaceIndex()
    ws.update_document("file:///a.es", "## Scene A --- a\nNarrator: Hi.\n")
    ws.update_document("file:///b.es", "## Scene B --- b\n> a\n")
    assert "a" in ws.labels
    assert "b" in ws.labels
    assert "b" in ws.labels["a"].predecessors

    ws.remove_document("file:///b.es")
    assert "b" not in ws.labels
    assert "b" not in ws.labels["a"].predecessors
