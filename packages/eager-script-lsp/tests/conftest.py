"""Shared pytest fixtures for eager-script-lsp tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from eager_script_lsp.workspace import WorkspaceIndex


@pytest.fixture
def make_workspace(tmp_path: Path) -> Callable[[dict[str, str] | None], WorkspaceIndex]:
    """Return a factory creating a WorkspaceIndex rooted at tmp_path."""

    def _factory(files: dict[str, str] | None = None) -> WorkspaceIndex:
        ws = WorkspaceIndex(tmp_path)
        if files:
            for rel_path, content in files.items():
                target = tmp_path / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            ws.initialize()
        return ws

    return _factory
