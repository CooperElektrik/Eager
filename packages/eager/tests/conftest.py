"""Shared pytest fixtures and environment guards for Eager tests."""

from __future__ import annotations

import functools
import importlib.util

import pytest


@functools.lru_cache(maxsize=1)
def _has_opengl2() -> bool:
    """Return True if pyglet is installed and an OpenGL 2.0+ context is available."""
    if importlib.util.find_spec("pyglet") is None:
        return False
    try:
        from pyglet.gl import gl_info

        return bool(gl_info.have_version(2, 0))
    except Exception:  # noqa: BLE001
        return False


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "gl: marks tests that require an OpenGL 2.0+ capable driver and Pyglet context",
    )


def pytest_runtest_setup(item: pytest.Item) -> None:
    if "gl" in item.keywords and not _has_opengl2():
        pytest.skip("OpenGL 2.0+ context not available")
