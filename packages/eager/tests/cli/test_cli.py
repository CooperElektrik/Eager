"""Unit tests for Eager CLI commands."""

import io
import os
import sys
import tempfile
import types
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from eager.cli import build_parser, main

TEST_SCRIPT = """
## Courtyard --- courtyard
Guard: State your business.
? Enter peacefully (peace)
? Draw sword (fight)

## Peace --- peace
Guard: Welcome traveler.

## Fight --- fight
Guard: En garde!
"""


def test_cli_test_run_command() -> None:
    with tempfile.NamedTemporaryFile("w+", suffix=".es", delete=False) as f:
        f.write(TEST_SCRIPT)
        path = f.name

    try:
        with patch("sys.stdout", new_callable=io.StringIO) as mock_out:
            code = main(["test-run", path])
            assert code == 0
            output = mock_out.getvalue()
            assert "Test run completed" in output
            assert "ended: True" in output
    finally:
        Path(path).unlink(missing_ok=True)


def test_cli_file_not_found() -> None:
    with patch("sys.stderr", new_callable=io.StringIO) as mock_err:
        code = main(["check", "non_existent_file.es"])
        assert code == 1
        assert "not found" in mock_err.getvalue().lower()


def test_cli_new_default_template() -> None:
    with tempfile.TemporaryDirectory() as tmp_dir:
        proj_path = Path(tmp_dir) / "test_novel"
        with patch("sys.stdout", new_callable=io.StringIO) as mock_out:
            code = main(["new", str(proj_path)])
            assert code == 0
            out = mock_out.getvalue()
            assert "Created new Eager project" in out

        assert (proj_path / "game.toml").is_file()
        assert (proj_path / "main.es").is_file()
        assert (proj_path / "assets" / "bg" / "classroom.jpg").is_file()
        assert (proj_path / "assets" / "characters" / "guide" / "default.png").is_file()

        # Validate that the generated project passes validation with 0 errors
        with patch("sys.stdout", new_callable=io.StringIO) as mock_out:
            check_code = main(["check", str(proj_path), "--assets"])
            assert check_code == 0
            check_out = mock_out.getvalue()
            assert "validation PASSED" in check_out
            assert "All referenced assets resolved successfully" in check_out


def test_cli_new_existing_dir() -> None:
    with tempfile.TemporaryDirectory() as tmp_dir:
        proj_path = Path(tmp_dir) / "existing"
        proj_path.mkdir()
        with patch("sys.stderr", new_callable=io.StringIO) as mock_err:
            code = main(["new", str(proj_path)])
            assert code == 1
            assert "already exists" in mock_err.getvalue()


def test_cmd_run_passes_config() -> None:
    pytest.importorskip("pyglet")
    with tempfile.TemporaryDirectory() as tmp_dir:
        proj_path = Path(tmp_dir) / "themed_proj"
        proj_path.mkdir()
        (proj_path / "game.toml").write_text(
            """[game]
title = "Test Story"
entry_script = "story.es"
""",
            encoding="utf-8",
        )
        (proj_path / "story.es").write_text(
            "## Start --- start\nNarrator: Hello\n",
            encoding="utf-8",
        )
        with (
            patch("eager.session.GameSession") as mock_session_cls,
            patch("eager.ui.pyglet_player.PygletPlayer"),
        ):
            code = main(["run", str(proj_path)])
            assert code == 0
            mock_session_cls.assert_called_once()
            call_kwargs = mock_session_cls.call_args.kwargs
            assert "config" in call_kwargs
            cfg = call_kwargs["config"]
            assert cfg.title == "Test Story"


def test_cli_check_valid_script(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = """## Start --- start
Narrator: All good.
> end
## End --- end
Narrator: Done.
"""
    sf = tmp_path / "valid.es"
    sf.write_text(script, encoding="utf-8")

    code = main(["check", str(sf)])
    assert code == 0
    captured = capsys.readouterr()
    assert "PASSED" in captured.out


def test_cli_check_invalid_script(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = """## Start
Narrator: Broken jump.
> nonexistent_target
"""
    sf = tmp_path / "invalid.es"
    sf.write_text(script, encoding="utf-8")

    code = main(["check", str(sf)])
    assert code == 1
    captured = capsys.readouterr()
    assert "FAILED" in captured.out
    assert "nonexistent_target" in captured.out


def test_cli_test_run_all_paths(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = """## Start
Narrator: Choose a door.
? Door 1 (door1)
? Door 2 (door2)

## Door 1 --- door1
Narrator: Entered door 1.
? Left (left)
? Right (right)

## Door 2 --- door2
Narrator: Entered door 2.

## Left --- left
Narrator: Left ending.

## Right --- right
Narrator: Right ending.
"""
    sf = tmp_path / "branching.es"
    sf.write_text(script, encoding="utf-8")

    code = main(["test-run", str(sf), "--all-paths"])
    assert code == 0
    captured = capsys.readouterr()
    assert "All-paths exploration completed" in captured.out
    # There are 3 leaves: (Door 1 -> Left), (Door 1 -> Right), (Door 2)
    assert "3 paths explored" in captured.out


def test_cli_test_run_all_paths_cyclic_hub_and_random_choice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cyclic_script = """## Hub --- hub
Narrator: Investigation hub.
? Inspect desk (desk)
? Leave (leave)

## Desk --- desk
Narrator: Nothing new here.
> hub

## Leave --- leave
Narrator: Goodbye.
"""
    sf = tmp_path / "cyclic.es"
    sf.write_text(cyclic_script, encoding="utf-8")

    code = main(["test-run", str(sf), "--all-paths"])
    assert code == 0
    captured = capsys.readouterr()
    assert "All-paths exploration completed: 2 paths explored" in captured.out

    random_script = """## Start --- start
Narrator: Roll the dice.
? Lucky [chance(0.5)] (win)
? Safe (safe)

## Win --- win
Narrator: Won!

## Safe --- safe
Narrator: Safe!
"""
    rf = tmp_path / "random_choice.es"
    rf.write_text(random_script, encoding="utf-8")
    assert main(["test-run", str(rf), "--all-paths"]) == 0


def test_cli_test_run_handles_errors_and_entry_traversal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad_toml = tmp_path / "game.toml"
    bad_toml.write_text('[game]\nentry_script = "../outside.es"\n', encoding="utf-8")
    (tmp_path / "main.es").write_text("## Start --- start\nNarrator: Hi.\n", encoding="utf-8")

    code = main(["test-run", str(tmp_path)])
    assert code == 1
    captured = capsys.readouterr()
    assert "Path traversal detected" in captured.err

    broken_es = tmp_path / "broken.es"
    broken_es.write_text(
        '@include "missing_file.es"\n## Start --- start\nNarrator: Hi.\n', encoding="utf-8"
    )
    assert main(["test-run", str(broken_es)]) == 1


def test_cli_run_scale_mode_cover_and_crop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("pyglet")
    from eager.core.types import ScaleMode

    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nNarrator: Hi.\n", encoding="utf-8")

    captured_modes: list[ScaleMode] = []

    class FakePlayer:
        def __init__(self, **kwargs: Any) -> None:
            captured_modes.append(kwargs["scale_mode"])

        def run(self) -> None:
            pass

    monkeypatch.setattr("eager.ui.pyglet_player.PygletPlayer", FakePlayer)
    assert main(["run", str(script), "--backend", "pyglet", "--scale-mode", "cover"]) == 0
    assert main(["run", str(script), "--backend", "pyglet", "--scale-mode", "fit_width"]) == 0
    assert captured_modes == [ScaleMode.CROP, ScaleMode.FIT_WIDTH]


def test_cli_run_null_handles_text_input(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = tmp_path / "main.es"
    script.write_text(
        '## Start --- start\n@input name "Your name?"\nNarrator: Hi there.\n', encoding="utf-8"
    )
    code = main(["run", str(script), "--backend", "null", "--max-steps", "50"])
    assert code == 0
    assert "ended=True" in capsys.readouterr().out


def test_cli_test_run_handles_text_input(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = tmp_path / "main.es"
    script.write_text(
        '## Start --- start\n@input name "Your name?"\nNarrator: Hi there.\n', encoding="utf-8"
    )
    code = main(["test-run", str(script)])
    assert code == 0
    assert "ended: True" in capsys.readouterr().out


def test_cli_check_assets_missing_dir_reports_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = tmp_path / "main.es"
    script.write_text("## Start --- start\n~ bg castle\nNarrator: Hi.\n", encoding="utf-8")
    code = main(["check", str(script), "--assets"])
    assert code == 1
    out = capsys.readouterr().out
    assert "MISSING ASSET" in out
    assert "FAILED" in out


def test_cli_check_assets_no_refs_no_dir_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nNarrator: Hi.\n", encoding="utf-8")
    assert main(["check", str(script), "--assets"]) == 0
    assert "PASSED" in capsys.readouterr().out


def test_cli_run_passes_asset_dir_to_pyglet_player(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("pyglet")
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nNarrator: Hi.\n", encoding="utf-8")

    captured_asset_dirs: list[Any] = []

    class FakePlayer:
        def __init__(self, **kwargs: Any) -> None:
            captured_asset_dirs.append(kwargs.get("asset_dir"))

        def run(self) -> None:
            pass

    monkeypatch.setattr("eager.ui.pyglet_player.PygletPlayer", FakePlayer)
    assert main(["run", str(script), "--backend", "pyglet"]) == 0
    assert captured_asset_dirs == [str(asset_dir.resolve())]


def test_cli_play_parser_accepts_warp_and_watch() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["play", "story.es", "--backend", "null", "--warp", "courtyard", "--watch"]
    )
    assert args.command == "play"
    assert args.target == "story.es"
    assert args.backend == "null"
    assert args.warp == "courtyard"
    assert args.watch is True

    defaults = parser.parse_args(["play", "story.es"])
    assert defaults.backend == "pyglet"
    assert defaults.warp is None
    assert defaults.watch is False


def test_cli_play_null_warp_enters_target_scene(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from eager.session import GameSession

    script = tmp_path / "main.es"
    script.write_text(
        "## Start --- start\nNarrator: Beginning.\n> other\n\n"
        "## Other --- other\nNarrator: Elsewhere.\n\n"
        "## Target --- target\nNarrator: Warped here.\n",
        encoding="utf-8",
    )
    instances: list[Any] = []

    class RecordingSession(GameSession):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self.warped_to: list[str] = []
            self.scene_after_warp: str | None = None
            instances.append(self)

        def replay_scene(self, scene_id: str, **kwargs: Any) -> Any:
            result = super().replay_scene(scene_id, **kwargs)
            self.warped_to.append(scene_id)
            self.scene_after_warp = self.vm.current_scene_id
            return result

    monkeypatch.setattr("eager.session.GameSession", RecordingSession)
    code = main(["play", str(script), "--backend", "null", "--warp", "target", "--watch"])
    assert code == 0
    assert len(instances) == 1
    assert instances[0].warped_to == ["target"]
    assert instances[0].scene_after_warp == "target"
    assert "ended=True" in capsys.readouterr().out


def test_cli_play_unknown_warp_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nNarrator: Hi.\n", encoding="utf-8")
    code = main(["play", str(script), "--backend", "null", "--warp", "missing_scene"])
    assert code == 1
    err = capsys.readouterr().err
    assert "Unknown scene" in err
    assert "missing_scene" in err


def test_cli_missing_pyglet_exits_1_with_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # No importorskip: simulate a missing pyglet install by making the
    # pyglet_player module import raise ImportError (None in sys.modules).
    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nNarrator: Hi.\n", encoding="utf-8")
    monkeypatch.setitem(sys.modules, "eager.ui.pyglet_player", None)

    assert main(["run", str(script), "--backend", "pyglet"]) == 1
    err = capsys.readouterr().err
    assert 'pip install "eager[gui]"' in err
    assert "Traceback" not in err

    assert main(["play", str(script), "--backend", "pyglet", "--warp", "start"]) == 1
    err = capsys.readouterr().err
    assert 'pip install "eager[gui]"' in err
    assert "Traceback" not in err


def test_cli_watch_poll_detects_mtime_change(tmp_path: Path) -> None:
    from eager.cli import _poll_script_watch, _script_mtimes

    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nNarrator: Hi.\n", encoding="utf-8")
    paths = [script]
    mtimes = _script_mtimes(paths)
    assert _poll_script_watch(paths, mtimes) is False
    stat = script.stat()
    os.utime(script, (stat.st_atime, stat.st_mtime + 10))
    assert _poll_script_watch(paths, mtimes) is True
    assert _poll_script_watch(paths, mtimes) is False


def _install_fake_player_module(
    monkeypatch: pytest.MonkeyPatch, player_cls: Any
) -> types.ModuleType:
    import eager.ui as ui_pkg

    fake_module = types.ModuleType("eager.ui.pyglet_player")
    fake_module.__dict__["PygletPlayer"] = player_cls
    monkeypatch.setitem(sys.modules, "eager.ui.pyglet_player", fake_module)
    monkeypatch.setattr(ui_pkg, "pyglet_player", fake_module, raising=False)
    return fake_module


def test_cli_play_pyglet_forwards_watch_paths_when_supported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nNarrator: Hi.\n", encoding="utf-8")
    captured: dict[str, Any] = {}

    class FakePlayer:
        def __init__(self, **kwargs: Any) -> None:
            captured["kwargs"] = kwargs

        def run(self) -> None:
            pass

    _install_fake_player_module(monkeypatch, FakePlayer)
    assert main(["play", str(script), "--backend", "pyglet", "--warp", "start", "--watch"]) == 0
    watch_paths = captured["kwargs"]["watch_paths"]
    assert len(watch_paths) == 1
    assert Path(watch_paths[0]).resolve() == script.resolve()

    # Without --watch the player must not receive watch_paths at all.
    captured.clear()
    assert main(["play", str(script), "--backend", "pyglet", "--warp", "start"]) == 0
    assert "watch_paths" not in captured["kwargs"]


def test_cli_play_pyglet_watch_unsupported_warns_and_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nNarrator: Hi.\n", encoding="utf-8")

    class LegacyPlayer:
        # Mirrors the pre-watch_paths PygletPlayer signature (no **kwargs).
        def __init__(
            self,
            *,
            session: Any,
            width: int = 1280,
            height: int = 720,
            title: str = "Eager Visual Novel (Pyglet)",
            asset_dir: str | Path | None = None,
            scale_mode: Any = None,
            uncapped: bool = False,
        ) -> None:
            pass

        def run(self) -> None:
            pass

    _install_fake_player_module(monkeypatch, LegacyPlayer)
    code = main(["play", str(script), "--backend", "pyglet", "--warp", "start", "--watch"])
    assert code == 0
    err = capsys.readouterr().err
    assert "Warning: --watch" in err
    assert "watch_paths" in err


def test_cli_play_watch_collects_includes_and_game_toml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chapter = tmp_path / "chapter.es"
    chapter.write_text("## Chapter --- chapter\nNarrator: In chapter.\n", encoding="utf-8")
    main_es = tmp_path / "main.es"
    main_es.write_text(
        '## Start --- start\n@include "chapter.es"\nNarrator: Main.\n', encoding="utf-8"
    )
    game_toml = tmp_path / "game.toml"
    game_toml.write_text('[game]\ntitle = "Watch Test"\nentry_script = "main.es"\n', encoding="utf-8")

    captured: dict[str, Any] = {}

    class FakePlayer:
        def __init__(self, **kwargs: Any) -> None:
            captured["kwargs"] = kwargs

        def run(self) -> None:
            pass

    _install_fake_player_module(monkeypatch, FakePlayer)
    assert main(["play", str(tmp_path), "--backend", "pyglet", "--watch"]) == 0
    watched = [Path(p).resolve() for p in captured["kwargs"]["watch_paths"]]
    assert main_es.resolve() in watched
    assert chapter.resolve() in watched
    assert game_toml.resolve() in watched


def test_cli_i18n_extract_check_and_doctor(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = tmp_path / "main.es"
    script.write_text('## Start --- start\nAlice: Hello.\n? Go (start)\n', encoding="utf-8")
    out_json = tmp_path / "locales" / "ja.json"

    assert main(["i18n", "extract", str(script), "-o", str(out_json)]) == 0
    assert out_json.is_file()
    assert '"Hello.": "Hello."' in out_json.read_text(encoding="utf-8")

    assert main(["i18n", "check", str(script), "--strict"]) == 0
    assert main(["doctor"]) == 0
    doc_out = capsys.readouterr().out
    assert "eager:" in doc_out
    assert "python:" in doc_out


def test_cli_export_forwards_to_build_export() -> None:
    assert main(["export", "--", "--help"]) == 0
