"""Unit tests for rich hover information and LSP documentation registries."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from eager.core.hooks import BUILTIN_HOOK_NAMES
from eager.script.expr import BUILTIN_EXPR_FUNCTION_NAMES
from eager.script.tokens import _BUILTIN_FUNCS
from lsprotocol.types import MarkupContent, Position

from eager_script_lsp.features import BUILTIN_EXPR_FUNCS, FUNCTION_DOCS, HOOK_DOCS, compute_hover
from eager_script_lsp.workspace import ScriptDocument, WorkspaceIndex


def test_hover_scene(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    index = make_workspace(None)
    text = """# This is the introductory scene
## Prologue --- prologue
Narrator: Welcome to the world.
Narrator: Let's begin.
"""
    doc = index.update_document((tmp_path / "test.es").as_uri(), text)

    hover = compute_hover(doc, index, Position(line=1, character=18))
    assert hover is not None
    assert isinstance(hover.contents, MarkupContent)
    assert "Prologue" in hover.contents.value
    assert "This is the introductory scene" in hover.contents.value
    assert "Welcome to the world" in hover.contents.value

    # Hover directly on display title 'Prologue' (col 5) instead of id 'prologue' (col 18)
    hover_title = compute_hover(doc, index, Position(line=1, character=5))
    assert hover_title is not None
    assert isinstance(hover_title.contents, MarkupContent)
    assert "Prologue" in hover_title.contents.value
    assert "prologue" in hover_title.contents.value


def test_hover_character(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    index = make_workspace(None)
    text = """@character hoshiko "Hoshiko" color=#ff77aa
## Scene 1 --- s1
Hoshiko: Hi there!
"""
    doc = index.update_document((tmp_path / "test.es").as_uri(), text)

    hover = compute_hover(doc, index, Position(line=2, character=2))
    assert hover is not None
    assert isinstance(hover.contents, MarkupContent)
    assert "Hoshiko" in hover.contents.value
    assert "#ff77aa" in hover.contents.value


def test_hover_outside_document_bounds() -> None:
    """Verify hover outside document bounds returns None safely."""
    doc = ScriptDocument("file:///test.es", "## Scene 1 --- s1\nNarrator: Hello\n")
    index = WorkspaceIndex()
    assert compute_hover(doc, index, Position(line=9999, character=0)) is None
    assert compute_hover(doc, index, Position(line=0, character=9999)) is None


def test_hover_whitespace_and_punctuation() -> None:
    """Verify hovering on colons, separators, and spaces returns None."""
    doc = ScriptDocument("file:///test.es", "## Scene 1 --- s1\nNarrator: Hello\n")
    index = WorkspaceIndex()
    assert compute_hover(doc, index, Position(line=1, character=8)) is None
    assert compute_hover(doc, index, Position(line=0, character=12)) is None


def test_hover_engine_hooks_and_variables(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    """Verify hover displays rich markdown docs for engine hooks and variable statistics."""
    index = make_workspace(None)
    text = """@character hoshiko "Hoshiko" color=#ff77aa
@default score = 100
## Scene 1 --- s1
~ bg school_day
~ shake intensity=1.5
~ show hoshiko smile
~ weather rain
~ play_bgm battle.ogg
$ score += 10
"""
    doc = index.update_document((tmp_path / "test.es").as_uri(), text)

    h_bg = compute_hover(doc, index, Position(line=3, character=3))
    assert h_bg is not None and isinstance(h_bg.contents, MarkupContent)
    assert "Engine Hook: `~ bg`" in h_bg.contents.value

    h_shake = compute_hover(doc, index, Position(line=4, character=3))
    assert h_shake is not None and isinstance(h_shake.contents, MarkupContent)
    assert "Camera shake effect" in h_shake.contents.value

    assert compute_hover(doc, index, Position(line=6, character=3)) is None

    h_play = compute_hover(doc, index, Position(line=7, character=4))
    assert h_play is not None and isinstance(h_play.contents, MarkupContent)
    assert "Engine Hook: `~ play_bgm`" in h_play.contents.value

    h_char = compute_hover(doc, index, Position(line=5, character=8))
    assert h_char is not None and isinstance(h_char.contents, MarkupContent)
    assert "Character: `Hoshiko`" in h_char.contents.value

    h_var = compute_hover(doc, index, Position(line=8, character=3))
    assert h_var is not None and isinstance(h_var.contents, MarkupContent)
    assert "Variable: `$score`" in h_var.contents.value
    assert "**Initial default:** `100`" in h_var.contents.value


def test_hover_builtin_functions(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    """Verify hover displays markdown documentation for built-in expression functions."""
    index = make_workspace(None)
    text = """## Scene 1 --- s1
@if visited("s1") and chance(0.5)
Narrator: Hello
@end
"""
    doc = index.update_document((tmp_path / "test.es").as_uri(), text)

    h_vis = compute_hover(doc, index, Position(line=1, character=6))
    assert h_vis is not None and isinstance(h_vis.contents, MarkupContent)
    assert "visited" in h_vis.contents.value

    h_chance = compute_hover(doc, index, Position(line=1, character=24))
    assert h_chance is not None and isinstance(h_chance.contents, MarkupContent)
    assert "chance" in h_chance.contents.value


def test_hover_disk_asset_resolution(tmp_path: Path) -> None:
    """Verify asset hover shows disk path and file size when asset exists on disk."""
    (tmp_path / "assets" / "bg").mkdir(parents=True)
    (tmp_path / "assets" / "bg" / "courtyard.png").write_bytes(b"PNG_DATA_SAMPLE")

    index = WorkspaceIndex(tmp_path)
    index.initialize()
    doc = index.update_document(
        (tmp_path / "test.es").as_uri(), "## S1 --- s1\n~ bg courtyard\n~ bg missing_bg\n"
    )

    h_exist = compute_hover(doc, index, Position(line=1, character=6))
    assert h_exist is not None and isinstance(h_exist.contents, MarkupContent)
    assert "Asset: `courtyard`" in h_exist.contents.value
    assert "courtyard.png" in h_exist.contents.value

    assert compute_hover(doc, index, Position(line=2, character=6)) is None


def test_unicode_and_multibyte_document_handling(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    """Verify full unicode compatibility: Japanese, emoji, and column offsets."""
    from eager_script_lsp.features import compute_diagnostics

    index = make_workspace(None)
    text = """# 🌸 桜の物語
@character hoshiko "星子" color=#ff77aa
## 第一章：旅立ち --- ch1_start
Narrator: こんにちは世界！ ✨
> ch1_end

## 終わり --- ch1_end
Narrator: おしまい
"""
    doc = index.update_document((tmp_path / "unicode.es").as_uri(), text)
    assert len(doc.syntax_errors) == 0
    assert len(compute_diagnostics(doc, index)) == 0

    hover_scene = compute_hover(doc, index, Position(line=2, character=5))
    assert hover_scene is not None and isinstance(hover_scene.contents, MarkupContent)
    assert "第一章：旅立ち" in hover_scene.contents.value

    hover_char = compute_hover(doc, index, Position(line=1, character=13))
    assert hover_char is not None and isinstance(hover_char.contents, MarkupContent)
    assert "星子" in hover_char.contents.value


def test_complex_nested_expression_tokens_and_hover() -> None:
    """Verify nested expressions properly generate builtin_func spans and hover docs."""
    index = WorkspaceIndex()
    script = """## S1 --- s1
@if visited("s1") and (len("test") > 0 or seen("s1"))
Narrator: Logic passed
@end
"""
    doc = ScriptDocument("file:///nested_expr.es", script)
    assert len(doc.syntax_errors) == 0

    values = [s.value for s in doc.spans if s.kind == "builtin_func"]
    assert "visited" in values
    assert "len" in values
    assert "seen" in values

    h_len = compute_hover(doc, index, Position(line=1, character=24))
    assert h_len is not None and isinstance(h_len.contents, MarkupContent)
    assert "len" in h_len.contents.value


def test_builtin_hook_and_expr_function_registry_parity() -> None:
    """LSP hook docs, completion builtins, and hover function docs stay in sync with script/core."""
    assert set(HOOK_DOCS.keys()) == set(BUILTIN_HOOK_NAMES)
    completion_fn_names = {sig.split("(", 1)[0] for sig, _, _ in BUILTIN_EXPR_FUNCS}
    assert completion_fn_names == set(BUILTIN_EXPR_FUNCTION_NAMES)
    assert set(FUNCTION_DOCS.keys()) == set(BUILTIN_EXPR_FUNCTION_NAMES)
    assert set(_BUILTIN_FUNCS) == set(BUILTIN_EXPR_FUNCTION_NAMES)
