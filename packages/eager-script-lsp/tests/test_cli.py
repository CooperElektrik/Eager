"""Unit tests for the eager-script-lsp CLI."""

from __future__ import annotations

import pytest

from eager_script_lsp.cli import build_parser, main


def test_cli_main_help(capsys: pytest.CaptureFixture[str]):
    """Verify --help flag prints usage and exits 0."""
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "usage:" in captured.out
    assert "--stdio" in captured.out
    assert "--asset-dir" in captured.out


def test_cli_parser_accepts_asset_dir() -> None:
    args = build_parser().parse_args(["--asset-dir", "static"])
    assert args.asset_dir == "static"


def test_workspace_index_asset_dir_override(tmp_path) -> None:
    from pathlib import Path

    from eager_script_lsp.workspace import WorkspaceIndex

    assert WorkspaceIndex(tmp_path).asset_dir == tmp_path / "assets"
    assert WorkspaceIndex(tmp_path, asset_dir="static").asset_dir == tmp_path / "static"
    absolute = Path(tmp_path) / "elsewhere"
    assert WorkspaceIndex(tmp_path, asset_dir=str(absolute)).asset_dir == absolute
