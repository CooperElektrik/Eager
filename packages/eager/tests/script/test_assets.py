"""Tests for asset validation and consistency linter."""

from __future__ import annotations

from pathlib import Path

import pytest

import eager.script
from eager.core.assets import resolve_visual_asset_candidates
from eager.script import ParsedChoiceOption, ParsedChoiceSet, ParsedDialogue, ParsedHook, parse
from eager.script.assets import check_assets, extract_asset_references


def test_extract_asset_references() -> None:
    text = """
@character hero "Hero" asset_prefix=hero_spr default_expression=idle
## Scene --- start
~ bg classroom_day
~ show hero smile at center
Hero (happy): Good morning!
Narrator: Just narration.
~ play bgm theme_song
Hero: {voice:hero_01.ogg} Let's head out.
~ image banner logo_img
"""
    items = eager.script.parse(text)
    graph = eager.script.to_graph(items)
    refs, char_configs = extract_asset_references(graph)

    assert "hero" in char_configs
    assert char_configs["hero"]["asset_prefix"] == "hero_spr"

    kinds = [r.kind for r in refs]
    assert kinds == ["background", "character", "character", "audio", "voice", "image"]

    assert refs[0].identifier == "classroom_day"
    assert refs[1].character_id == "hero"
    assert refs[1].expression == "smile"
    assert refs[2].character_id == "hero"
    assert refs[2].expression == "happy"
    assert refs[3].identifier == "theme_song"
    assert refs[4].identifier == "hero_01.ogg"
    assert refs[5].identifier == "logo_img"


def test_check_assets_all_resolved(tmp_path: Path) -> None:
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    (asset_dir / "bg").mkdir()
    (asset_dir / "bg" / "school.png").write_text("fake_png")
    (asset_dir / "characters").mkdir()
    (asset_dir / "characters" / "alice_smile.png").write_text("fake_png")
    (asset_dir / "audio").mkdir()
    (asset_dir / "audio" / "theme.ogg").write_text("fake_ogg")

    text = """
## Intro --- intro
~ bg school
~ show alice smile
~ play bgm theme
"""
    graph = eager.script.parse_graph(text)
    report = check_assets(graph, asset_dir)

    assert report.is_valid
    assert report.total_references == 3
    assert report.resolved_count == 3
    assert len(report.missing) == 0


def test_check_assets_missing_assets(tmp_path: Path) -> None:
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()

    text = """
## Intro --- intro
~ bg missing_school
~ show alice missing_expr
Alice (crying): Oh no!
~ play sfx missing_sound
"""
    graph = eager.script.parse_graph(text)
    report = check_assets(graph, asset_dir)

    assert not report.is_valid
    assert report.total_references == 4
    assert report.resolved_count == 0
    assert len(report.missing) == 4

    missing_kinds = [m.reference.kind for m in report.missing]
    assert "background" in missing_kinds
    assert "character" in missing_kinds
    assert "audio" in missing_kinds


def test_check_assets_with_prefix_and_default_expression(tmp_path: Path) -> None:
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    (asset_dir / "hoshiko_prefix_smile.png").write_text("fake")

    script = """
@character h "Hoshiko" asset_prefix="hoshiko_prefix" default_expression="smile"

## Start --- start
~ show h
Hoshiko (smile): Hello!
"""
    graph = eager.script.parse_graph(script)
    report = check_assets(graph, asset_dir)
    assert report.is_valid
    assert report.resolved_count == 2
    assert len(report.missing) == 0


def test_check_assets_unused_detection(tmp_path: Path) -> None:
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    (asset_dir / "used.png").write_text("used")
    (asset_dir / "extra.png").write_text("extra")

    text = """
## Scene --- s1
~ bg used
"""
    graph = eager.script.parse_graph(text)
    report = check_assets(graph, asset_dir, check_unused=True)

    assert report.is_valid
    assert report.resolved_count == 1
    assert "extra.png" in report.unused
    assert "used.png" not in report.unused


def test_check_assets_detects_unused_opus_and_m4a(tmp_path: Path) -> None:
    """check_assets(..., check_unused=True) must detect .opus and .m4a files."""
    assets_dir = tmp_path / "assets"
    audio_dir = assets_dir / "audio"
    audio_dir.mkdir(parents=True)
    (audio_dir / "unused_clip.opus").write_bytes(b"opus")
    (audio_dir / "unused_bgm.m4a").write_bytes(b"m4a")

    items = parse("## Start --- start\nHello.\n")
    report = check_assets(items, assets_dir, check_unused=True)
    assert "audio/unused_clip.opus" in report.unused
    assert "audio/unused_bgm.m4a" in report.unused


def test_check_assets_nonexistent_directory(tmp_path: Path) -> None:
    text = """
## Scene --- s1
~ bg classroom
"""
    graph = eager.script.parse_graph(text)
    non_existent = tmp_path / "does_not_exist"
    report = check_assets(graph, non_existent)

    assert not report.is_valid
    assert len(report.missing) == 1
    assert "does not exist" in report.missing[0].message


def test_check_assets_inline_choice_body() -> None:
    choice_item = ParsedChoiceSet(
        options=(
            ParsedChoiceOption(
                text="Open chest",
                target=None,
                line_number=2,
                body=(
                    ParsedHook(hook_name="bg secret", line_number=3),
                    ParsedDialogue(
                        speaker="Hero", text="Found it!", emotion="happy", voice=None, line_number=4
                    ),
                ),
            ),
        ),
        line_number=2,
    )

    refs, _ = extract_asset_references([choice_item])
    bg_refs = [r for r in refs if r.kind == "background"]
    assert len(bg_refs) == 1
    assert bg_refs[0].identifier == "secret"
    char_refs = [r for r in refs if r.kind == "character"]
    assert len(char_refs) == 1
    assert char_refs[0].expression == "happy"


def test_extract_asset_references_ambient_track_kwarg_and_channel_alias() -> None:
    script = """## Start --- start
~ play ambient rain_loop
~ play music track=theme_main
~ play channel=bgm track=boss_theme
<<
"""
    graph = eager.script.parse_graph(script)
    refs, _ = extract_asset_references(graph)
    audio_refs = [(r.channel, r.identifier) for r in refs if r.kind == "audio"]
    assert ("ambient", "rain_loop") in audio_refs
    assert ("music", "theme_main") in audio_refs
    assert ("music", "boss_theme") in audio_refs


def test_check_assets_blocks_path_traversal(tmp_path: Path) -> None:
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    outside = tmp_path / "secret.png"
    outside.write_bytes(b"PNG")

    script = """## Start --- start
~ bg ../secret.png
Narrator: Hello.
"""
    graph = eager.script.parse_graph(script)
    report = check_assets(graph, asset_dir)
    assert report.resolved_count == 0
    assert len(report.missing) == 1


def test_side_image_not_double_counted_and_subdir_assets_resolve(tmp_path: Path) -> None:
    asset_dir = tmp_path / "assets"
    (asset_dir / "characters").mkdir(parents=True)
    (asset_dir / "bg" / "interiors").mkdir(parents=True)
    (asset_dir / "images" / "ui").mkdir(parents=True)
    (asset_dir / "audio" / "music").mkdir(parents=True)
    (asset_dir / "characters" / "hero_side.png").write_bytes(b"PNG")
    (asset_dir / "bg" / "interiors" / "room.png").write_bytes(b"PNG")
    (asset_dir / "images" / "ui" / "badge.png").write_bytes(b"PNG")
    (asset_dir / "audio" / "music" / "theme.ogg").write_bytes(b"OggS")

    script = """@character hero "Hero" side_image=hero_side
## Start --- start
~ bg interiors/room
~ image badge ui/badge
~ play_bgm theme
Hero: Hello!
"""
    graph = eager.script.parse_graph(script)
    refs, _ = extract_asset_references(graph)
    side_refs = [r for r in refs if r.identifier == "hero_side"]
    assert len(side_refs) == 1
    assert any(r.kind == "audio" and r.channel == "music" and r.identifier == "theme" for r in refs)

    report = check_assets(graph, asset_dir)
    assert report.missing == ()
    assert report.resolved_count == 4

    assert "bg/interiors/room.png" in resolve_visual_asset_candidates("interiors/room")
    assert "images/ui/badge.png" in resolve_visual_asset_candidates("ui/badge")


def test_asset_catalog_scan_and_resolve_video_and_kinds(tmp_path: Path) -> None:
    import pytest

    from eager.core.assets import AssetCatalog, normalize_background_id

    assert normalize_background_id("forest") == "bg/forest"
    assert normalize_background_id("bg/forest") == "bg/forest"
    assert normalize_background_id("backgrounds/forest") == "backgrounds/forest"
    assert normalize_background_id("interiors/room") == "interiors/room"

    assets_dir = tmp_path / "assets"
    (assets_dir / "bg").mkdir(parents=True)
    (assets_dir / "bg" / "park.png").write_bytes(b"png")
    (assets_dir / "images").mkdir(parents=True)
    (assets_dir / "images" / "badge.png").write_bytes(b"png")
    (assets_dir / "characters" / "alice").mkdir(parents=True)
    (assets_dir / "characters" / "alice" / "happy.png").write_bytes(b"png")
    (assets_dir / "audio" / "voice").mkdir(parents=True)
    (assets_dir / "audio" / "voice" / "line1.ogg").write_bytes(b"ogg")
    (assets_dir / "movies").mkdir(parents=True)
    (assets_dir / "movies" / "intro.mp4").write_bytes(b"mp4")

    cat = AssetCatalog(assets_dir)
    inv = cat.scan()
    assert "park" in inv.backgrounds
    assert "badge" in inv.images
    assert "happy" in inv.characters.get("alice", frozenset())
    assert "line1" in inv.voice
    assert "intro" in inv.videos

    assert cat.resolve_video("intro") == (assets_dir / "movies" / "intro.mp4").resolve()
    assert cat.resolve_by_kind("video", "intro") == (assets_dir / "movies" / "intro.mp4").resolve()
    assert cat.resolve_by_kind("image", "badge") == (assets_dir / "images" / "badge.png").resolve()
    with pytest.raises(ValueError):
        cat.resolve_video("../secret")


def test_extract_asset_references_walks_if_blocks_recursively() -> None:
    script = """\
## Start --- start
@if has_map
    ~ bg forest
    Alice (happy): Found the trail!
@elif has_torch
    ~ show bob worried
    ? Light the torch
        ~ play sfx match_strike
@else
    Bob: {voice:bob_lost.ogg} Too dark to see.
@end
"""
    refs_ast, _ = extract_asset_references(parse(script))
    refs_graph, _ = extract_asset_references(eager.script.parse_graph(script))

    for refs in (refs_ast, refs_graph):
        ids = [(r.kind, r.identifier) for r in refs]
        assert ("background", "forest") in ids
        assert ("character", "alice/happy") in ids
        assert ("character", "bob/worried") in ids
        assert ("audio", "match_strike") in ids
        assert ("voice", "bob_lost.ogg") in ids


def test_extract_crossfade_and_video_refs() -> None:
    text = """
## Scene --- start
~ crossfade_bgm theme.ogg
~ video intro
"""
    refs, _ = extract_asset_references(eager.script.to_graph(eager.script.parse(text)))
    by_kind = {(getattr(r.kind, "value", r.kind), r.identifier) for r in refs}
    assert ("audio", "theme.ogg") in by_kind
    assert ("video", "intro") in by_kind


def test_check_assets_flags_missing_video_and_crossfade(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    text = """
## Scene --- start
~ crossfade_bgm theme.ogg
~ video intro
"""
    graph = eager.script.to_graph(eager.script.parse(text))
    report = check_assets(graph, tmp_path / "assets")
    missing_ids = {m.reference.identifier for m in report.missing}
    assert missing_ids == {"theme.ogg", "intro"}


def test_plain_reference_resolves_oversample_file(tmp_path: Path) -> None:
    # A plain "classroom" reference must find a shipped classroom@2x.png.
    bg_dir = tmp_path / "assets" / "bg"
    bg_dir.mkdir(parents=True)
    (bg_dir / "classroom@2x.png").write_bytes(b"x")
    text = """
## Scene --- start
~ bg classroom
"""
    graph = eager.script.to_graph(eager.script.parse(text))
    report = check_assets(graph, tmp_path / "assets")
    assert report.missing == ()
    assert report.resolved_count == 1


def test_candidate_paths_include_oversample_variants() -> None:
    cands = resolve_visual_asset_candidates("classroom")
    assert "bg/classroom@2x.png" in cands or "classroom@2x.png" in cands


def test_asset_catalog_invalidate_paths_no_rescan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """invalidate_paths updates cached index/inventory without any rglob rescan (U13)."""
    from eager.core.assets import AssetCatalog

    assets_dir = tmp_path / "assets"
    (assets_dir / "bg").mkdir(parents=True)
    (assets_dir / "bg" / "park.png").write_bytes(b"png")
    (assets_dir / "bg" / "forest.png").write_bytes(b"png")

    cat = AssetCatalog(assets_dir)
    assert cat.scan().backgrounds == ("forest", "park")

    def _forbid_rglob(_path: Path, pattern: str) -> None:
        raise AssertionError(f"invalidate_paths must not rescan via rglob({pattern!r})")

    monkeypatch.setattr(Path, "rglob", _forbid_rglob)

    # Created file appears in the cached inventory with no rescan.
    beach = assets_dir / "bg" / "beach.png"
    beach.write_bytes(b"png")
    assert cat.invalidate_paths([beach]) is True
    assert "beach" in cat.scan().backgrounds
    assert cat.resolve_by_kind("background", "beach") == beach.resolve()

    # Deleted file disappears from inventory and resolution.
    (assets_dir / "bg" / "park.png").unlink()
    assert cat.invalidate_paths([assets_dir / "bg" / "park.png"]) is True
    assert "park" not in cat.scan().backgrounds
    assert cat.resolve_by_kind("background", "park") is None
    assert "bg/park.png" not in cat.scan().raw_files


def test_asset_catalog_invalidate_paths_fallback_cases(tmp_path: Path) -> None:
    """No populated cache / directory path signal a full rescan; remove_paths forces removal."""
    from eager.core.assets import AssetCatalog

    assets_dir = tmp_path / "assets"
    (assets_dir / "bg").mkdir(parents=True)
    (assets_dir / "bg" / "park.png").write_bytes(b"png")

    # Cache never populated -> caller must scan.
    cold = AssetCatalog(assets_dir)
    assert cold.invalidate_paths([assets_dir / "bg" / "park.png"]) is False
    assert cold.remove_paths([assets_dir / "bg" / "park.png"]) is False

    cat = AssetCatalog(assets_dir)
    assert cat.scan().backgrounds == ("park",)
    # Directory path = structure change -> False, cache untouched.
    assert cat.invalidate_paths([assets_dir / "bg"]) is False
    assert cat.scan().backgrounds == ("park",)
    # remove_paths drops the entry even though the file still exists.
    assert cat.remove_paths([assets_dir / "bg" / "park.png"]) is True
    assert cat.scan().backgrounds == ()
    assert cat.scan().raw_files == {}
