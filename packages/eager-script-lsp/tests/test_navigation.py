"""Unit tests for navigation features (definition, references, symbols, links)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from lsprotocol.types import Location, MarkupContent, Position

from eager_script_lsp.features import (
    compute_definition,
    compute_document_links,
    compute_document_symbols,
    compute_hover,
    compute_references,
)
from eager_script_lsp.workspace import ScriptDocument, WorkspaceIndex, normalize_uri


def test_go_to_definition_and_references(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    index = make_workspace(
        {
            "f1.es": "## Scene One --- s1\n> s2\n",
            "f2.es": "## Scene Two --- s2\nNarrator: Arrived\n? Back (s1)\n",
        }
    )
    f1 = tmp_path / "f1.es"
    f2 = tmp_path / "f2.es"
    doc1 = index.get_document(f1.as_uri())
    assert doc1 is not None

    loc = compute_definition(doc1, index, Position(line=1, character=3))
    assert loc is not None and not isinstance(loc, list)
    assert normalize_uri(loc.uri) == normalize_uri(f2.as_uri())

    doc2 = index.get_document(f2.as_uri())
    assert doc2 is not None
    refs = compute_references(doc2, index, Position(line=2, character=9))
    uris = [normalize_uri(r.uri) for r in refs]
    assert normalize_uri(f1.as_uri()) in uris
    assert normalize_uri(f2.as_uri()) in uris


def test_document_symbols_scene_ranges_duplicate_ids_and_var_roles(tmp_path: Path) -> None:
    text = (
        "@default hp = 10\n"
        "@default max_hp = hp\n"
        "## Scene One --- one\n"
        "$ hp = max_hp + 1\n"
        "? Opt A\n"
        "    Narrator: In A\n"
        ">> s2\n"
        "## Scene One --- one\n"
        "Alice: Second\n"
    )
    ws = WorkspaceIndex(tmp_path)
    doc = ws.update_document((tmp_path / "main.es").as_uri(), text)
    syms = compute_document_symbols(doc)

    preamble = next(s for s in syms if s.name == "Preamble")
    preamble_names = [c.name for c in (preamble.children or [])]
    assert preamble_names == ["$hp", "$max_hp"]

    scenes = [s for s in syms if s.name == "Scene One"]
    assert len(scenes) == 2
    assert scenes[0].range.start.line == 2
    assert scenes[0].range.end.line == 6
    assert (
        scenes[0].range.start.line
        <= scenes[0].selection_range.start.line
        <= scenes[0].range.end.line
    )
    assert (
        scenes[1].range.start.line
        <= scenes[1].selection_range.start.line
        <= scenes[1].range.end.line
    )

    s1_children = [c.name for c in (scenes[0].children or [])]
    assert "$hp" in s1_children
    assert "$max_hp" not in s1_children
    assert "? Opt A" in s1_children
    assert ">> s2" in s1_children


def test_definition_characters_variables_and_assets(tmp_path: Path) -> None:
    """Verify Go to Definition for characters, variables, and media assets."""
    (tmp_path / "assets" / "bg").mkdir(parents=True)
    (tmp_path / "assets" / "bg" / "park.png").write_bytes(b"PNG")

    f1 = tmp_path / "script.es"
    f1.write_text(
        """@character kaori "Kaori"
@default health = 100
## Scene 1 --- s1
Kaori: Hello
$ health -= 10
~ bg park
~ bg missing_park
UnknownSpeaker: Who am I?
$ uninitialized_var = 5
""",
        encoding="utf-8",
    )

    index = WorkspaceIndex(tmp_path)
    index.initialize()
    doc = index.get_document(f1.as_uri())
    assert doc is not None

    loc_char = compute_definition(doc, index, Position(line=3, character=2))
    assert loc_char is not None and not isinstance(loc_char, list)
    assert loc_char.range.start.line == 0

    loc_var = compute_definition(doc, index, Position(line=4, character=3))
    assert loc_var is not None and not isinstance(loc_var, list)
    assert loc_var.range.start.line == 1

    loc_asset = compute_definition(doc, index, Position(line=5, character=6))
    assert loc_asset is not None and not isinstance(loc_asset, list)
    assert loc_asset.uri.endswith("park.png")

    assert compute_definition(doc, index, Position(line=6, character=6)) is None
    assert compute_definition(doc, index, Position(line=7, character=2)) is None

    loc_uninit = compute_definition(doc, index, Position(line=8, character=3))
    assert loc_uninit is not None and not isinstance(loc_uninit, list)
    assert loc_uninit.range.start.line == 8


def test_references_character_and_variable_occurrences(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    """Verify Find References locates all character and variable occurrences across workspace."""
    index = make_workspace(
        {
            "f1.es": """@character hoshiko "Hoshiko"
@default affinity = 10
## Scene 1 --- s1
Hoshiko: Hi
~ show hoshiko smile
$ affinity += 5
"""
        }
    )
    doc = index.get_document((tmp_path / "f1.es").as_uri())
    assert doc is not None

    refs_char = compute_references(doc, index, Position(line=3, character=2))
    assert len(refs_char) >= 3

    refs_var = compute_references(doc, index, Position(line=5, character=3))
    assert len(refs_var) >= 2


def test_references_character_name_display_speaker_and_hook_arg(tmp_path: Path) -> None:
    text = (
        '@character alice "Alice Wonderland"\n'
        "## Start --- start\n"
        "~ show alice happy\n"
        "Alice Wonderland: Hi!\n"
    )
    ws = WorkspaceIndex(tmp_path)
    uri = (tmp_path / "main.es").as_uri()
    doc = ws.update_document(uri, text)

    locs_name = compute_references(
        doc, ws, Position(line=0, character=19), include_declaration=True
    )
    assert len(locs_name) >= 3

    locs_hook = compute_references(doc, ws, Position(line=2, character=8), include_declaration=True)
    assert len(locs_hook) >= 3

    locs_spk = compute_references(doc, ws, Position(line=3, character=2), include_declaration=True)
    assert len(locs_spk) >= 3


def test_document_symbols_empty_document() -> None:
    """Verify document symbols returns empty list on empty documents without error."""
    doc = ScriptDocument("file:///empty.es", "")
    assert compute_document_symbols(doc) == []


def test_navigation_out_of_bounds_queries() -> None:
    """Verify definition and reference queries return None/empty when position is out of bounds."""
    index = WorkspaceIndex()
    doc = ScriptDocument("file:///test.es", "## Scene 1 --- s1\nNarrator: Hello\n")

    oob = Position(line=9999, character=9999)
    assert compute_definition(doc, index, oob) is None
    assert compute_references(doc, index, oob) == []


def test_include_directive_definition_and_links(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    index = make_workspace(
        {
            "included.es": "## Included --- inc\nNarrator: In included\n",
            "main.es": '@include "included.es"\n## Start --- start\n> inc\n',
        }
    )
    f_inc = tmp_path / "included.es"
    f_main = tmp_path / "main.es"
    doc = index.get_document(f_main.as_uri())
    assert doc is not None

    loc = compute_definition(doc, index, Position(line=0, character=12))
    assert loc is not None and isinstance(loc, Location)
    assert normalize_uri(loc.uri) == normalize_uri(f_inc.as_uri())

    links = compute_document_links(doc, index)
    assert any(
        link.target is not None and normalize_uri(link.target) == normalize_uri(f_inc.as_uri())
        for link in links
    )


def test_include_and_asset_traversal_blocked(tmp_path: Path) -> None:
    outer = tmp_path.resolve()
    (outer / "secret.es").write_text("## Secret --- sec\nNarrator: Secret\n", encoding="utf-8")
    (outer / "secret.png").write_bytes(b"PNG")

    project = outer / "project"
    (project / "assets").mkdir(parents=True)
    f_main = project / "main.es"
    f_main.write_text(
        '@include "../secret.es"\n## Start --- start\n~ bg ../secret.png\nNarrator: Hi\n',
        encoding="utf-8",
    )

    index = WorkspaceIndex(project)
    index.initialize()
    doc = index.get_document(f_main.as_uri())
    assert doc is not None

    assert compute_definition(doc, index, Position(line=0, character=12)) is None
    assert compute_document_links(doc, index) == []
    assert index.asset_index.resolve_asset_path("background", "../secret.png") is None


def test_workspace_and_features_resolve_image_hook_assets(tmp_path: Path) -> None:
    assets_dir = tmp_path / "assets"
    images_dir = assets_dir / "images"
    images_dir.mkdir(parents=True)
    badge = images_dir / "badge.png"
    badge.write_bytes(b"\x89PNG\r\n\x1a\n")

    script_file = tmp_path / "main.es"
    text = "## Intro --- intro\n~ image ui_badge badge\n<<\n"
    script_file.write_text(text, encoding="utf-8")

    ws = WorkspaceIndex(tmp_path)
    ws.initialize()
    doc = ws.get_document(script_file.as_uri())
    assert doc is not None

    assert "badge" in ws.asset_index.images
    assert ws.asset_index.resolve_asset_path("image", "badge") == badge

    pos = Position(line=1, character=18)
    defn = compute_definition(doc, ws, pos)
    assert isinstance(defn, Location) and defn.uri == badge.as_uri()

    hov = compute_hover(doc, ws, pos)
    assert hov is not None and isinstance(hov.contents, MarkupContent)
    assert "badge.png" in hov.contents.value

    links = compute_document_links(doc, ws)
    assert any(lnk.target == badge.as_uri() for lnk in links)
