"""Unit tests for Eager CLI commands."""

import io
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from eager.cli import main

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


def test_cli_check_command_assets(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import argparse

    from eager.cli import _cmd_check

    script_file = tmp_path / "main.es"
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    (asset_dir / "classroom.png").write_text("fake")

    script_file.write_text(
        """
## Start --- start
~ bg classroom
Narrator: All good.
""",
        encoding="utf-8",
    )

    args = argparse.Namespace(
        script=str(script_file),
        assets=True,
        asset_dir=str(asset_dir),
    )
    exit_code = _cmd_check(args)
    assert exit_code == 0

    captured = capsys.readouterr()
    assert "Script validation PASSED" in captured.out
    assert "All referenced assets resolved successfully" in captured.out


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


def test_cli_run_passes_asset_dir_to_pyglet_player(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
