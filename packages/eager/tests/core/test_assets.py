"""Tests for asset validation and consistency linter."""

from __future__ import annotations

from pathlib import Path

import eager.script
from eager.core.assets import check_assets, extract_asset_references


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


def test_check_assets_with_prefix(tmp_path: Path) -> None:
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    (asset_dir / "hoshiko_swim_smile.png").write_text("data")

    text = """
@character hoshiko "Hoshiko" asset_prefix=hoshiko_swim
## Detour --- detour
~ show hoshiko smile
Hoshiko (smile): Hello!
"""
    graph = eager.script.parse_graph(text)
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


def test_check_assets_with_scene_graph_character_attrs(tmp_path: Path) -> None:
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
    assert len(report.missing) == 0


def test_check_assets_inline_choice_body(tmp_path: Path) -> None:
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    (asset_dir / "secret.png").write_text("fake")

    # Raw ParsedChoiceSet with inline body
    from eager.script import ParsedChoiceOption, ParsedChoiceSet, ParsedDialogue, ParsedHook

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


def test_extract_asset_references_ambient_and_track_kwarg() -> None:
    import eager.script

    script = """## Start --- start
~ play ambient rain_loop
~ play music track=theme_main
<<
"""
    graph = eager.script.parse_graph(script)
    refs, _ = extract_asset_references(graph)
    audio_refs = [(r.channel, r.identifier) for r in refs if r.kind == "audio"]
    assert ("ambient", "rain_loop") in audio_refs
    assert ("music", "theme_main") in audio_refs


def test_check_assets_blocks_path_traversal(tmp_path: Path) -> None:
    import eager.script
    from eager.core.assets import check_assets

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
    import eager.script
    from eager.core.assets import (
        check_assets,
        extract_asset_references,
        resolve_visual_asset_candidates,
    )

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
