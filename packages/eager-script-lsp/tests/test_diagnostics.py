"""Unit tests for LSP diagnostics engine."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from lsprotocol.types import DiagnosticSeverity, DiagnosticTag

from eager_script_lsp.features import compute_diagnostics
from eager_script_lsp.workspace import ScriptDocument, WorkspaceIndex


def test_diagnostics_broken_links_and_syntax(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    index = make_workspace(None)
    text = """## Start --- start
Narrator: Hello
> non_existent_scene
Narrator: Dead code after jump
"""
    doc = index.update_document((tmp_path / "test.es").as_uri(), text)
    diags = compute_diagnostics(doc, index)

    errors = [d for d in diags if d.severity == DiagnosticSeverity.Error]
    assert any("non_existent_scene" in e.message for e in errors)

    warnings = [d for d in diags if d.severity == DiagnosticSeverity.Warning]
    dead_code_warn = [w for w in warnings if w.tags and DiagnosticTag.Unnecessary in w.tags]
    assert len(dead_code_warn) > 0


def test_diagnostics_cross_file_valid_target(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    index = make_workspace(None)
    doc1 = index.update_document((tmp_path / "f1.es").as_uri(), "## Scene 1 --- s1\n> s2\n")
    index.update_document((tmp_path / "f2.es").as_uri(), "## Scene 2 --- s2\nNarrator: Done\n")

    diags1 = compute_diagnostics(doc1, index)
    errors = [d for d in diags1 if d.severity == DiagnosticSeverity.Error]
    assert not any("s2" in e.message for e in errors)


def test_diagnostics_asset_linter(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    (tmp_path / "assets").mkdir()
    index = make_workspace(None)
    text = """## Scene 1 --- s1
~ bg non_existent_bg
Narrator: Hi
"""
    doc = index.update_document((tmp_path / "test_assets.es").as_uri(), text)

    diags = compute_diagnostics(doc, index)
    asset_diags = [d for d in diags if d.source == "eager-assets"]
    assert len(asset_diags) > 0
    assert "non_existent_bg" in asset_diags[0].message


def test_compute_diagnostics_uses_in_memory_catalog(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets" / "bg"
    assets_dir.mkdir(parents=True)
    (assets_dir / "classroom.png").write_bytes(b"PNG")

    ws = WorkspaceIndex(tmp_path)
    ws.asset_index.scan_assets(tmp_path / "assets")
    (assets_dir / "classroom.png").unlink()

    text = """\
## Start --- start
~ bg classroom
~ bg missing_bg
Narrator: Hello.
"""
    doc = ws.update_document((tmp_path / "main.es").as_uri(), text)
    diags = compute_diagnostics(doc, ws, check_disk_assets=True)
    msgs = [d.message for d in diags]
    assert not any("classroom" in m for m in msgs)
    assert any("missing_bg" in m for m in msgs)


def test_cross_file_character_assets_in_diagnostics(tmp_path: Path) -> None:
    char_dir = tmp_path / "assets" / "characters" / "hero_sprite"
    char_dir.mkdir(parents=True)
    (char_dir / "default.png").write_bytes(b"PNG")

    ws = WorkspaceIndex(tmp_path)
    ws.update_document(
        (tmp_path / "chars.es").as_uri(),
        '@character hero "Hero" asset_prefix="hero_sprite"\n',
    )
    doc2 = ws.update_document(
        (tmp_path / "scene.es").as_uri(),
        "## Start --- start\n~ show hero default\nHero: Hi\n",
    )
    diags = compute_diagnostics(doc2, ws, check_disk_assets=True)
    assert not any("Missing" in d.message or "hero" in d.message.lower() for d in diags)


def test_malformed_unclosed_and_stray_blocks(tmp_path: Path) -> None:
    """Unclosed @if blocks and stray directives produce accurate error diagnostics."""
    index = WorkspaceIndex(tmp_path)

    cases = [
        ("unclosed", "## S --- s\n@if score > 10\nNarrator: Win\n", "Unclosed @if block"),
        (
            "nested_unclosed",
            "## S --- s\n@if a\n@if b\nNarrator: Deep\n@end\n",
            "Unclosed @if block",
        ),
        ("stray_else", "## S --- s\n@else\nNarrator: Stray\n", "@else without matching @if"),
        ("stray_elif", "## S --- s\n@elif x\nNarrator: Stray\n", "@elif without matching @if"),
        ("stray_end", "## S --- s\n@end\nNarrator: Stray\n", "@end without matching @if"),
    ]

    for name, script, expected_msg in cases:
        doc = ScriptDocument((tmp_path / f"{name}.es").as_uri(), script)
        diags = compute_diagnostics(doc, index)
        errors = [d for d in diags if d.severity == DiagnosticSeverity.Error]
        assert any(expected_msg in e.message for e in errors), f"Failed for {name}"
