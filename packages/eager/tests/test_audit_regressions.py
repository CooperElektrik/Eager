"""Regression tests for bugs uncovered during the legacy-code audit."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from eager.backends.types import UIDrawBackend
from eager.core.assets import check_assets, extract_asset_references
from eager.core.state import UIState
from eager.core.types import Color
from eager.script.parser import parse
from eager.session import GameSession
from eager.ui.components import UIOverlay
from eager.ui.screens import ConfirmModalScreen


class _ColorRecordingBackend:
    """Minimal UIDrawBackend recording rect and text colors."""

    def __init__(self) -> None:
        self.rect_colors: list[Color] = []

    def draw_rect(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        color: Color,
        *,
        border_color: Color | None = None,
        border_width: float = 0.0,
        radius: float = 0.0,
        **kwargs: Any,
    ) -> None:
        self.rect_colors.append(color)
        if border_color is not None:
            self.rect_colors.append(border_color)

    def draw_gradient_rect(self, *args: Any, **kwargs: Any) -> None:
        pass

    def draw_text(self, *args: Any, **kwargs: Any) -> None:
        pass

    def measure_text(self, text: str, **kwargs: Any) -> tuple[float, float]:
        return (float(len(text) * 8), 24.0)


def test_single_pass_translation_no_double_translate(tmp_path: Path) -> None:
    """Chained locale keys {'A': 'B', 'B': 'C'} must translate 'A' -> 'B' once, not 'C'."""
    locales_dir = tmp_path / "locales"
    locales_dir.mkdir()
    (locales_dir / "ja.json").write_text('{"A": "B", "B": "C"}', encoding="utf-8")

    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nA\n", encoding="utf-8")

    session = GameSession(
        script,
        save_dir=tmp_path / "saves",
        headless=True,
    )
    session.set_locale("ja")
    event = session.advance()
    assert event is not None
    assert getattr(event, "text", None) == "B"


def test_extract_asset_references_play_channel_bgm_alias() -> None:
    """'~ play channel=bgm track=...' must normalize 'bgm' -> 'music'."""
    items = parse("## Start --- start\n~ play channel=bgm track=theme_main\n")
    refs, _ = extract_asset_references(items)
    assert len(refs) == 1
    assert refs[0].channel == "music"
    assert refs[0].identifier == "theme_main"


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


def test_ui_components_and_confirm_modal_use_normalized_byte_colors() -> None:
    """Timed-choice bar, text-input modal, and ConfirmModalScreen must not clamp to solid white."""
    backend: UIDrawBackend | Any = _ColorRecordingBackend()
    overlay = UIOverlay(1280, 720)
    ui_state = UIState(text="Pick", speaker="Alice")

    class _Opt:
        def __init__(self, text: str) -> None:
            self.text = text
            self.enabled = True

    class _Prompt:
        def __init__(self) -> None:
            self.options = [_Opt("Yes")]

    overlay.draw(
        backend,
        ui_state,
        choice_prompt=_Prompt(),
        choice_timeout_ratio=0.5,
        text_input_prompt="Enter name:",
        text_input_value="Bob",
    )
    # Verify non-white RGB channels exist (previously clamped to 1.0)
    assert any(c.r < 0.5 and c.g < 0.5 and c.b < 0.5 for c in backend.rect_colors)

    modal_backend: UIDrawBackend | Any = _ColorRecordingBackend()
    modal = ConfirmModalScreen()
    modal.draw(modal_backend, 1280, 720)
    assert any(c.r < 0.5 and c.g < 0.5 and c.b < 0.5 for c in modal_backend.rect_colors)
