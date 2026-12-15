"""Unit tests for multi-file workspace indexing and graph topology."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from eager_script_lsp.features import compute_diagnostics
from eager_script_lsp.workspace import AssetIndex, WorkspaceIndex, path_to_uri


def test_workspace_index_multi_file(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    (tmp_path / "assets" / "bg").mkdir(parents=True)
    (tmp_path / "assets" / "bg" / "classroom_day.png").write_bytes(b"PNG")
    (tmp_path / "assets" / "characters" / "hoshiko").mkdir(parents=True)
    (tmp_path / "assets" / "characters" / "hoshiko" / "smile.png").write_bytes(b"PNG")

    index = make_workspace(
        {
            "ch1.es": """# The opening chapter
## Chapter 1 --- ch1
@character hoshiko "Hoshiko" color=#ff77aa
@default score = 10
Narrator: Welcome!
~ bg classroom_day
~ show hoshiko smile
Hoshiko: Let's move to chapter 2!
$ score += 5
> ch2
""",
            "ch2.es": """## Chapter 2 --- ch2
Hoshiko: Here we are in chapter 2!
Narrator: Score is [score].
? Go back (ch1)
""",
        }
    )

    assert "ch1" in index.labels
    assert "ch2" in index.labels
    assert index.labels["ch1"].docstring == "The opening chapter"
    assert "hoshiko" in index.characters
    assert index.characters["hoshiko"].attrs.get("color") == "#ff77aa"
    assert "score" in index.variables
    assert index.variables["score"].default_val == "10"
    assert len(index.variables["score"].mutations) >= 1

    assert "ch2" in index.labels["ch1"].successors
    assert "ch1" in index.labels["ch2"].predecessors

    assert "classroom_day" in index.asset_index.backgrounds
    assert "smile" in index.asset_index.characters.get("hoshiko", set())


def test_workspace_index_entry_script_priority_and_sorting(
    make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex],
) -> None:
    index = make_workspace(
        {
            "game.toml": '[game]\nentry_script = "act1.es"\n',
            "act2.es": "## Act2 --- act2\nNarrator: Act 2\n",
            "act1.es": "## Act1 --- act1\nNarrator: Act 1\n",
            "act0.es": "## Act0 --- act0\nNarrator: Act 0\n",
        }
    )

    docs = list(index.documents.keys())
    assert docs[0].endswith("act1.es")
    assert index.merged_graph is not None
    assert index.merged_graph.entry == "act1"


def test_workspace_index_ignores_external_symlinks(tmp_path: Path) -> None:
    outside = tmp_path / "outside.es"
    outside.write_text("## Outside --- outside\nNarrator: Outside\n", encoding="utf-8")

    ws_dir = tmp_path / "workspace"
    ws_dir.mkdir()
    (ws_dir / "main.es").write_text("## Main --- main\nNarrator: Main\n", encoding="utf-8")
    symlink = ws_dir / "external.es"
    try:
        symlink.symlink_to(outside)
    except OSError:
        pytest.skip("Symlinks not supported")

    index = WorkspaceIndex(ws_dir)
    index.initialize()

    doc_paths = list(index.documents.keys())
    assert any(p.endswith("main.es") for p in doc_paths)
    assert not any("outside" in p or "external" in p for p in doc_paths)


def test_workspace_index_inlines_scene_include(
    make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex],
) -> None:
    index = make_workspace(
        {
            "shared_intro.es": "Narrator: Shared intro.\n",
            "main.es": '## Prologue --- prologue\n@include "shared_intro.es"\nNarrator: Main line.\n',
        }
    )

    assert index.merged_graph is not None
    assert len(index.merge_errors) == 0
    body_texts = [getattr(item, "text", "") for item in index.merged_graph.nodes["prologue"].body]
    assert body_texts == ["Shared intro.", "Main line."]


def test_workspace_normalizes_uri_and_merges_cross_file_symbols(
    tmp_path: Path, make_workspace: Callable[[dict[str, str] | None], WorkspaceIndex]
) -> None:
    index = make_workspace(
        {
            "a_use.es": "## SceneA --- sa\nHero: Hi\n$ score += 1\n",
            "b_def.es": '@character hero "Hero Name" happy="smile_1"\n@default score = 0\n## SceneB --- sb\n> sa\n',
        }
    )
    f_a = tmp_path / "a_use.es"
    f_b = tmp_path / "b_def.es"

    raw_uri = f_a.as_uri().replace("a_use", "a%5Fuse")
    index.update_document(raw_uri, f_a.read_text(encoding="utf-8"))
    assert len(index.documents) == 2

    doc_a = index.get_document(f_a.as_uri())
    assert doc_a is not None
    dupes = [d for d in compute_diagnostics(doc_a, index) if "Duplicate scene label" in d.message]
    assert dupes == []

    hero_sym = index.get_character("hero")
    assert hero_sym is not None and hero_sym.is_defined and hero_sym.dialogue_lines == 1
    assert hero_sym.attrs.get("happy") == "smile_1"
    score_sym = index.get_variable("score")
    assert score_sym is not None and len(score_sym.mutations) == 1

    index.update_document(
        f_b.as_uri(), '@character hero "Hero Name"\n@default score = 0\n## SceneB --- sb\n> sa\n'
    )
    assert "happy" not in index.asset_index.characters.get("hero", set())


def test_asset_index_scans_flat_character_and_audio_voice(tmp_path: Path) -> None:
    """AssetIndex.scan_assets() must index characters/alice_smile.png and audio/voice/clip.ogg."""
    assets_dir = tmp_path / "assets"
    (assets_dir / "characters").mkdir(parents=True)
    (assets_dir / "characters" / "alice_smile.png").write_bytes(b"png")
    (assets_dir / "audio" / "voice").mkdir(parents=True)
    (assets_dir / "audio" / "voice" / "clip.ogg").write_bytes(b"ogg")

    idx = AssetIndex()
    idx.scan_assets(assets_dir)

    assert "alice" in idx.characters
    assert "smile" in idx.characters["alice"]
    assert "char:alice/smile" in idx.file_paths
    assert "clip" in idx.voice
    assert "audio/voice/clip.ogg" in idx.voice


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


def test_workspace_index_incremental_graph_caching(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import eager.script.includes as inc_mod

    (tmp_path / "shared.es").write_text("Narrator: Shared\n", encoding="utf-8")
    (tmp_path / "main.es").write_text(
        '## Main --- main\n@include "shared.es"\n', encoding="utf-8"
    )
    (tmp_path / "other.es").write_text("## Other --- other\nNarrator: Other\n", encoding="utf-8")

    ws = WorkspaceIndex(tmp_path)
    ws.initialize()
    assert ws.merged_graph is not None

    def _forbid_parse(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("includes.parse() should not be called for cached workspace docs")

    monkeypatch.setattr(inc_mod, "parse", _forbid_parse)

    # Updating other.es should not recompute main.es's resolved graph
    main_uri = path_to_uri(tmp_path / "main.es")
    other_uri = path_to_uri(tmp_path / "other.es")
    shared_uri = path_to_uri(tmp_path / "shared.es")
    prev_main_graph = ws._resolved_doc_graphs[main_uri]

    ws.update_document(other_uri, "## Other --- other\nNarrator: Updated\n")
    assert ws._resolved_doc_graphs[main_uri] is prev_main_graph

    # Updating shared.es with rebuild_graphs=False defers graph merging until flush_graphs/merged_graph
    ws.update_document(shared_uri, "Narrator: Shared v2\n", rebuild_graphs=False)
    assert ws._merged_graph_dirty is True
    assert main_uri in ws._graph_dirty

    _ = ws.merged_graph
    assert ws._merged_graph_dirty is False
    assert ws._resolved_doc_graphs[main_uri] is not prev_main_graph
