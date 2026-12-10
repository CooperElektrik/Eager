#!/usr/bin/env python3
"""Launcher for the 'After the Bell' example project.

Uses the engine's own GameSession and PygletPlayer (or headless NullRenderer
with ``--headless``) and only wires the Python escape hatches that cannot be
expressed purely in ``.es`` / ``game.toml``:
  - Computed variables (``club_points``, ``inventory``)
  - Custom hooks (``roll_check``, ``arcade_challenge``)
  - Custom non-dismissible ``ArcadeScreen`` with ``suspend`` / ``resume``

Missing-assets limitation: background/sprite assets resolve via ``assets/``
(a symlink to ``../assets``) when present, and the launcher passes
``asset_dir=None`` when it is not. The video (``studio_intro``) and BGM
tracks referenced by ``main.es`` are shipped as tiny 1-second placeholders
(silent ``.wav`` files under ``assets/audio/`` and a black ``.mp4`` under
``assets/video/``) so the hooks resolve and ``eager check --assets`` passes;
replace them with real media for any production use.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from eager.core.events import ChoicePromptEvent, TextInputPromptEvent
from eager.core.types import ScaleMode
from eager.script.ast import ProjectConfig
from eager.session import GameSession
from eager.ui.screens import Screen

DEMO_DIR = Path(__file__).resolve().parent


class ArcadeScreen(Screen):
    """Non-dismissible mini-game screen that auto-resolves after a brief delay."""

    def __init__(self) -> None:
        super().__init__("arcade")
        self.dismissible = False
        self._elapsed = 0.0

    def on_enter(self, session: Any = None) -> None:
        self._elapsed = 0.0

    def on_cancel(self, session: Any = None) -> bool:
        return False

    def update(self, dt: float, session: Any = None) -> None:
        self._elapsed += dt
        if self._elapsed >= 1.0 and session is not None and session.is_suspended:
            session.screens.hide(session)
            session.resume(result="plushie")


def create_session(
    *, backend: str = "pyglet", locale: str | None = None
) -> GameSession:
    """Create a GameSession and wire the project's Python escape hatches."""
    cfg = ProjectConfig.load(DEMO_DIR / "game.toml")
    asset_dir = DEMO_DIR / "assets"
    state: dict[str, Any] = {"club_points": 120, "inventory": ["student_id", "train_pass"]}

    session = GameSession(
        DEMO_DIR,
        backend=backend,
        asset_dir=asset_dir if asset_dir.is_dir() else None,
        config=cfg,
        headless=(backend == "null"),
    )
    session.bind_computed("club_points", lambda: state["club_points"])
    session.bind_computed("inventory", lambda: list(state["inventory"]))
    session.screens.register(ArcadeScreen())
    session.register_hook(
        "roll_check", lambda args: args.get_int("dc", 10) <= 10, parse_args=True
    )

    def _launch_arcade(_args: Any) -> None:
        state["club_points"] -= 20
        session.suspend("arcade")
        session.screens.show("arcade", session)

    session.register_hook("arcade_challenge", _launch_arcade, parse_args=True)
    if locale:
        session.set_locale(locale)
    return session


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the After the Bell example.")
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run headlessly without opening a window",
    )
    parser.add_argument("--locale", default=None, help="Locale code (e.g. 'ja')")
    parser.add_argument(
        "--choice", type=int, default=0, help="Auto-choice index in --headless mode"
    )
    args = parser.parse_args()

    if args.headless:
        session = create_session(backend="null", locale=args.locale)
        session.mode = "game"
        steps = 0
        while not session.is_finished and steps < 2000:
            ev = session.advance()
            steps += 1
            if ev is None:
                break
            session.update(1.0 / 60.0)
            if session.is_suspended:
                session.screens.update(1.1, session)
            elif isinstance(ev, TextInputPromptEvent) or session.active_text_input is not None:
                session.submit_text_input("Kai")
            elif isinstance(ev, ChoicePromptEvent) or session.active_choice_prompt is not None:
                prompt = (
                    ev
                    if isinstance(ev, ChoicePromptEvent)
                    else session.active_choice_prompt
                )
                assert prompt is not None
                enabled = [option.index for option in prompt.options if option.enabled]
                if not enabled:
                    break
                session.choose(args.choice if args.choice in enabled else enabled[0])
        print(f"Headless run completed: {steps} steps, ended={session.is_finished}.")
        return 0 if session.is_finished else 1

    from eager.ui.pyglet_player import PygletPlayer

    session = create_session(backend="pyglet", locale=args.locale)
    session.screens.show("title", session)
    session.mode = "title"
    config = session.config
    assert config is not None
    PygletPlayer(
        session=session,
        width=session.virtual_width,
        height=session.virtual_height,
        title=config.title,
        asset_dir=DEMO_DIR / "assets" if (DEMO_DIR / "assets").is_dir() else None,
        # "cover" is a config/CLI spelling only; the enum value is CROP.
        scale_mode=(
            ScaleMode.CROP
            if config.scale_mode == "cover"
            else ScaleMode(config.scale_mode)
        ),
    ).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
