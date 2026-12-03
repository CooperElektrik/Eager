"""Unit tests for the eager-script-lsp CLI."""

from __future__ import annotations

import pytest

from eager_script_lsp.cli import main


def test_cli_main_help(capsys: pytest.CaptureFixture[str]):
    """Verify --help flag prints usage and exits 0."""
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "usage:" in captured.out
    assert "--stdio" in captured.out
