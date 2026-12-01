"""Unit tests for context-aware completions."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from lsprotocol import types
from lsprotocol.types import Position, TextEdit

from eager_script_lsp.features import compute_completions
from eager_script_lsp.workspace import ScriptDocument, WorkspaceIndex


def test_completion_character_emotions_from_assets(tmp_path: Path) -> None:
    (tmp_path / "assets" / "characters" / "hoshiko").mkdir(parents=True)
    (tmp_path / "assets" / "characters" / "hoshiko" / "smile.png").write_bytes(b"PNG")
    (tmp_path / "assets" / "characters" / "hoshiko" / "surprised.png").write_bytes(b"PNG")

    index = WorkspaceIndex(tmp_path)
    index.initialize()

    doc = ScriptDocument((tmp_path / "test.es").as_uri(), "## Start --- start\nHoshiko (\n")
    comp_list = compute_completions(doc, index, Position(line=1, character=9))
    labels = [item.label for item in comp_list.items]
    assert "smile" in labels
    assert "surprised" in labels


def test_completion_hooks_and_backgrounds(tmp_path: Path) -> None:
    (tmp_path / "assets" / "bg").mkdir(parents=True)
    (tmp_path / "assets" / "bg" / "classroom_day.png").write_bytes(b"PNG")

    index = WorkspaceIndex(tmp_path)
    index.initialize()

    doc = ScriptDocument((tmp_path / "test.es").as_uri(), "## Start --- start\n~ bg ")
    comp_list = compute_completions(doc, index, Position(line=1, character=5))
    labels = [item.label for item in comp_list.items]
    assert "classroom_day" in labels


def test_completion_tilde_trigger(tmp_path: Path) -> None:
    index = WorkspaceIndex(tmp_path)
    index.initialize()

    doc = ScriptDocument((tmp_path / "test.es").as_uri(), "## Start --- start\n~")
    comp_list = compute_completions(doc, index, Position(line=1, character=1))
    labels = [item.label for item in comp_list.items]
    assert "bg" in labels
    assert "show" in labels
    assert "play" in labels
    assert "play_ambient" in labels

    bg_item = next(i for i in comp_list.items if i.label == "bg")
    assert bg_item.text_edit is not None
    assert bg_item.text_edit.new_text == "~ bg "
    assert bg_item.filter_text is not None and "~bg" in bg_item.filter_text

    doc_b = ScriptDocument((tmp_path / "test.es").as_uri(), "## Start --- start\n~b")
    comp_list_b = compute_completions(doc_b, index, Position(line=1, character=2))
    labels_b = [item.label for item in comp_list_b.items]
    assert "bg" in labels_b
    assert "bg_clear" in labels_b


def test_completion_jump_and_directive_triggers(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    index = make_workspace(None)
    doc = index.update_document((tmp_path / "test.es").as_uri(), "## Scene One --- s1\n> \n@\n")

    comp_jump = compute_completions(doc, index, Position(line=1, character=1))
    assert "s1" in [i.label for i in comp_jump.items]

    comp_dir = compute_completions(doc, index, Position(line=2, character=1))
    dir_labels = [i.label for i in comp_dir.items]
    assert "@character" in dir_labels
    assert "@if" in dir_labels
    assert "@include" in dir_labels


def test_completion_tilde_with_space(tmp_path: Path) -> None:
    index = WorkspaceIndex(tmp_path)
    index.initialize()

    doc_space = ScriptDocument(
        (tmp_path / "test.es").as_uri(), "## Start --- start\nNarrator: Hello\n~ "
    )
    comp_list = compute_completions(doc_space, index, Position(line=2, character=2))
    labels = [item.label for item in comp_list.items]
    assert "bg" in labels
    assert "show" in labels
    item_bg = next(i for i in comp_list.items if i.label == "bg")
    assert item_bg.text_edit is not None
    assert item_bg.text_edit.new_text == "bg "

    doc_b = ScriptDocument(
        (tmp_path / "test.es").as_uri(), "## Start --- start\nNarrator: Hello\n~ b"
    )
    comp_list_b = compute_completions(doc_b, index, Position(line=2, character=3))
    assert "bg" in [item.label for item in comp_list_b.items]
    item_b = next(i for i in comp_list_b.items if i.label == "bg")
    assert isinstance(item_b.text_edit, types.TextEdit)
    assert item_b.text_edit.new_text == "bg "
    assert item_b.text_edit.range.start.character == 2
    assert item_b.text_edit.range.end.character == 3


def test_completion_variable_interpolation_and_tags(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    """Verify variable interpolation and inline text tag completions."""
    index = make_workspace(None)
    text = """@default score = 50
## Scene 1 --- s1
Narrator: Player has [
Narrator: Text with {
"""
    doc = index.update_document((tmp_path / "test.es").as_uri(), text)

    comp_var = compute_completions(doc, index, Position(line=2, character=22))
    assert "score" in [i.label for i in comp_var.items]

    comp_tag = compute_completions(doc, index, Position(line=3, character=21))
    labels_tag = [i.label for i in comp_tag.items]
    assert "{b}...{/b}" in labels_tag
    assert "{color=#...}" in labels_tag


def test_completion_expressions_in_set_and_if(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    """Verify variable and builtin function completions inside '$ var = <cursor>' and '@if <cursor>'."""
    index = make_workspace(None)
    text = """@default score = 10
## S1 --- s1
$ score = 
@if 
"""
    doc = index.update_document((tmp_path / "test.es").as_uri(), text)

    comp_set = compute_completions(doc, index, Position(line=2, character=10))
    labels_set = [i.label for i in comp_set.items]
    assert "score" in labels_set
    assert "visited(label)" in labels_set
    assert "chance(p)" in labels_set

    comp_if = compute_completions(doc, index, Position(line=3, character=4))
    labels_if = [i.label for i in comp_if.items]
    assert "score" in labels_if
    assert "visited(label)" in labels_if
    assert "@character" not in labels_if
    assert "@if" not in labels_if


def test_completion_partial_jump_filtering(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    """Verify partial typing after jump operator filters scene labels and replaces correctly."""
    index = make_workspace(None)
    text = """## Scene Alpha --- alpha
## Scene Beta --- beta
> al
"""
    doc = index.update_document((tmp_path / "test.es").as_uri(), text)

    comp = compute_completions(doc, index, Position(line=2, character=4))
    labels = [i.label for i in comp.items]
    assert "alpha" in labels
    assert "beta" not in labels

    alpha_item = next(i for i in comp.items if i.label == "alpha")
    assert isinstance(alpha_item.text_edit, types.TextEdit)
    assert alpha_item.text_edit.new_text == "alpha"
    assert alpha_item.text_edit.range.start.character == 2
    assert alpha_item.text_edit.range.end.character == 4


def test_completion_visited_and_seen_functions(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    """Verify typing inside visited('...') or seen('...') suggests scene labels."""
    index = make_workspace(None)
    text = """## Intro --- intro
## Ending --- ending
@if visited('in
"""
    doc = index.update_document((tmp_path / "test.es").as_uri(), text)

    comp = compute_completions(doc, index, Position(line=2, character=14))
    labels = [i.label for i in comp.items]
    assert "intro" in labels
    assert "ending" not in labels


def test_completion_choice_inline_target(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    """Verify typing inside '? Option (<cursor>)' suggests scene labels."""
    index = make_workspace(None)
    text = """## Scene 1 --- s1
## Scene 2 --- s2
? Go to next (s
"""
    doc = index.update_document((tmp_path / "test.es").as_uri(), text)

    comp = compute_completions(doc, index, Position(line=2, character=15))
    labels = [i.label for i in comp.items]
    assert "s1" in labels
    assert "s2" in labels


def test_completions_text_edit_for_tags_vars_and_speaker_display_name(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets" / "characters" / "alice"
    assets_dir.mkdir(parents=True)
    (assets_dir / "happy.png").write_bytes(b"PNG")
    (tmp_path / "assets" / "voice").mkdir(parents=True)
    (tmp_path / "assets" / "voice" / "intro.ogg").write_bytes(b"OGG")

    text = (
        '@character alice "Alice Wonderland"\n'
        "@default gold = 10\n"
        "## Start --- start\n"
        "Alice Wonderland (ha\n"
        "Alice: {vo\n"
        "Alice: [go\n"
    )
    ws = WorkspaceIndex(tmp_path)
    ws.asset_index.scan_assets(tmp_path / "assets")
    doc = ws.update_document((tmp_path / "main.es").as_uri(), text)

    emo_res = compute_completions(doc, ws, Position(line=3, character=20))
    assert any(it.label == "happy" for it in emo_res.items)

    tag_res = compute_completions(doc, ws, Position(line=4, character=10))
    voice_item = next(it for it in tag_res.items if it.label == "voice:intro")
    assert isinstance(voice_item.text_edit, TextEdit)
    assert voice_item.text_edit.range.start.character == 7
    assert voice_item.text_edit.new_text == "{voice:intro}"

    var_res = compute_completions(doc, ws, Position(line=5, character=10))
    gold_item = next(it for it in var_res.items if it.label == "gold")
    assert isinstance(gold_item.text_edit, TextEdit)
    assert gold_item.text_edit.range.start.character == 7
    assert gold_item.text_edit.new_text == "[gold]"
