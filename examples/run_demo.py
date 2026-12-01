#!/usr/bin/env python3
"""Launcher for the bundled 'demo_story.es' example.

Note: ``demo_story.es`` uses only built-in engine features and can also be run
directly without this script via::

    uv run eager run examples/demo_story.es
"""

from __future__ import annotations

import argparse
from pathlib import Path

from eager.session import GameSession

DEFAULT_SCRIPT = Path(__file__).resolve().parent / "demo_story.es"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the Eager demo_story.es example.")
    parser.add_argument(
        "script", nargs="?", default=str(DEFAULT_SCRIPT), help="Path to a .es script"
    )
    parser.add_argument(
        "--headless", action="store_true", help="Run headlessly via NullRenderBackend"
    )
    parser.add_argument(
        "--choice", type=int, default=0, help="Auto-choice index in --headless mode"
    )
    args = parser.parse_args()

    script_path = Path(args.script)
    asset_dir = script_path.resolve().parent / "assets"
    session = GameSession(
        script_path,
        backend="null" if args.headless else "pyglet",
        asset_dir=asset_dir if asset_dir.is_dir() else None,
        headless=args.headless,
    )

    if args.headless:
        from eager.backends.renderers.null import NullRenderBackend
        from eager.cli import _run_headless

        session.mode = "game"
        return _run_headless(session, NullRenderBackend(), auto_choice=args.choice)

    from eager.ui.pyglet_player import PygletPlayer

    session.screens.show("title", session)
    session.mode = "title"
    PygletPlayer(
        session=session,
        width=session.virtual_width,
        height=session.virtual_height,
        title="Eager Demo",
        asset_dir=asset_dir if asset_dir.is_dir() else None,
    ).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
