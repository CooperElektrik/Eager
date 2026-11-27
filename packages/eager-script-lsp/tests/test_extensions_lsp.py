"""Tests for [extensions] custom_hooks & computed_vars in eager-script-lsp."""

from __future__ import annotations

from pathlib import Path

from eager.script.project import ProjectConfig
from lsprotocol.types import DiagnosticSeverity, MarkupContent, Position

from eager_script_lsp.document import ScriptDocument
from eager_script_lsp.features.completion import compute_completions
from eager_script_lsp.features.diagnostics import compute_diagnostics
from eager_script_lsp.features.hover import compute_hover
from eager_script_lsp.workspace import WorkspaceIndex, path_to_uri


def test_lsp_extensions_completion_hover_and_diagnostics(tmp_path: Path) -> None:
    (tmp_path / "game.toml").write_text(
        """
[game]
title = "RPG"

[extensions]
custom_hooks = { start_battle = "Launch turn-based combat" }
computed_vars = { party_hp = "Total party HP" }
""",
        encoding="utf-8",
    )
    main_es = tmp_path / "main.es"
    content = """## Start --- start
~ start_battle goblin
~ unknown_hook_typo
@if party_hp > 0
    Narrator: [party_hp]
@end
"""
    main_es.write_text(content, encoding="utf-8")

    ws = WorkspaceIndex(tmp_path)
    ws.config = ProjectConfig.load(tmp_path / "game.toml")
    uri = path_to_uri(main_es)
    doc = ScriptDocument(uri, content)

    # Diagnostics: start_battle is allowed, unknown_hook_typo emits a warning
    diags = compute_diagnostics(doc, ws, check_disk_assets=False)
    warnings = [d for d in diags if d.severity == DiagnosticSeverity.Warning]
    assert any("unknown_hook_typo" in w.message for w in warnings)
    assert not any("start_battle" in w.message for w in warnings)

    # Completion: ~ s... includes start_battle; [p... includes party_hp
    hook_comp = compute_completions(doc, ws, Position(line=1, character=3))
    assert any(item.label == "start_battle" for item in hook_comp.items)

    var_comp = compute_completions(doc, ws, Position(line=4, character=15))
    assert any(item.label == "party_hp" for item in var_comp.items)

    # Hover: start_battle and party_hp show [extensions] docs
    hook_hover = compute_hover(doc, ws, Position(line=1, character=5))
    assert hook_hover is not None
    assert isinstance(hook_hover.contents, MarkupContent)
    assert "Launch turn-based combat" in hook_hover.contents.value

    var_hover = compute_hover(doc, ws, Position(line=4, character=16))
    assert var_hover is not None
    assert isinstance(var_hover.contents, MarkupContent)
    assert "Total party HP" in var_hover.contents.value
