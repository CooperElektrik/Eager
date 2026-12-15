"""Tests for UI/UX bug fixes and improvements across player, overlay, screens, and session."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from eager.backends.renderers.null import NullRenderer
from eager.core.events import InputAction
from eager.core.text import measure_text_advance, parse_text_tags, wrap_formatted_text
from eager.core.types import WHITE, Rect
from eager.script import parse_graph
from eager.session import GameSession
from eager.ui.components import ChoiceMenu, UIOverlay
from eager.ui.screens import ExtrasScreen, SaveLoadScreen


@pytest.mark.gl
def test_text_input_key_guard_and_pyglet_on_text(tmp_path: Path) -> None:
    """@input blocks game keybindings (q, a, s, space) and accepts Pyglet on_text."""
    pyglet = pytest.importorskip("pyglet")
    from eager.ui.pyglet_player import PygletPlayer

    script = """
    ## Start --- start
    @input name "Enter name" default=""
    Narrator: Hello {name}!
    """
    session = GameSession(parse_graph(script), save_dir=tmp_path)
    player = PygletPlayer(session=session, visible=False)
    try:
        assert session.active_text_input is not None
        # 'q', 'a', 's', 'space' must not quit/auto/screenshot while typing
        player.on_key_press(pyglet.window.key.Q, 0)
        player.on_key_press(pyglet.window.key.A, 0)
        assert not player._quit_dispatched
        assert not session.pacer.auto_mode

        player.on_text("Ada ")
        player.on_text("Lovelace!")
        assert session.text_input_buffer == "Ada Lovelace!"

        player.on_key_press(pyglet.window.key.BACKSPACE, 0)
        assert session.text_input_buffer == "Ada Lovelace"

        player.on_key_press(pyglet.window.key.ENTER, 0)
        assert session.active_text_input is None
        assert session.vm.variables["name"] == "Ada Lovelace"
    finally:
        player.close()


def test_ui_letterbox_bounds_and_4k_scaling() -> None:
    """UIOverlay and components stay inside letterbox bounds and scale at 4K."""
    bounds = Rect(160.0, 0.0, 1600.0, 900.0)
    overlay = UIOverlay(1920, 900)
    overlay.set_viewport(1920, 900, bounds=bounds)

    box_rect = overlay.dialogue_box.layout().box
    assert box_rect[0] == pytest.approx(160.0)
    assert box_rect[2] == pytest.approx(1600.0)
    assert box_rect[1] + box_rect[3] == pytest.approx(900.0)

    qm_items = overlay.quick_menu.layout()
    assert qm_items[-1][2] + qm_items[-1][4] <= 1760.0

    # 4K scaling increases ChoiceMenu button height proportionally (44 * 3 = 132)
    menu = ChoiceMenu(3840, 2160)
    from eager.core.events import ChoiceOption

    menu.set_options([ChoiceOption(0, "Option 1", "t1")])
    assert menu.layout()[0][3] == pytest.approx(44.0 * 3.0)


def test_styled_text_measure_advance_and_wrap() -> None:
    """measure_text_advance preserves trailing spaces and wrap_formatted_text accounts for bold/size."""
    def fake_measure(text: str, font_size: int = 14, bold: bool = False, **_kw: Any) -> tuple[float, float]:
        # Simulate FreeType stripping trailing spaces
        stripped = text.strip(" ")
        char_w = float(font_size) * (0.7 if bold else 0.5)
        if text == "a a":
            return (char_w * 3.0, float(font_size))
        if text == "aa":
            return (char_w * 2.0, float(font_size))
        return (len(stripped) * char_w, float(font_size))

    adv = measure_text_advance("Hello ", fake_measure, font_size=14)
    assert adv == pytest.approx(6 * 7.0)

    formatted = parse_text_tags("Hello {size=2.0}{b}WORLD{/b}{/size} today")
    lines = wrap_formatted_text(formatted, 120.0, fake_measure, font_size=14)
    assert len(lines) >= 2


def test_roll_forward_and_rollback_badge(tmp_path: Path) -> None:
    """ROLL_FORWARD redoes rolled-back checkpoints and shows ROLLBACK badge."""
    script = """
    ## Start --- start
    Alice: Line 1
    Alice: Line 2
    Alice: Line 3
    """
    session = GameSession(parse_graph(script), save_dir=tmp_path)
    session.advance()
    session.advance()
    session.advance()
    assert session.director.ui_state.text == "Line 3"

    assert session.rollback() is True
    assert session.director.ui_state.text == "Line 2"
    assert session.can_roll_forward is True

    renderer = NullRenderer()
    session.draw(renderer, 1280, 720)
    assert any(c["kind"] == "text" and c["text"] == "ROLLBACK" for c in renderer.ui_calls)

    assert session.handle_input(InputAction.ROLL_FORWARD) is True
    assert session.director.ui_state.text == "Line 3"
    assert session.can_roll_forward is False


def test_hot_reload_and_debug_overlay(tmp_path: Path) -> None:
    """Shift+R reloads script from disk and F3 toggles debug overlay HUD."""
    es_path = tmp_path / "story.es"
    es_path.write_text("## Start --- start\nAlice: Version 1\n", encoding="utf-8")

    session = GameSession(es_path, save_dir=tmp_path / "saves")
    session.advance()
    assert session.director.ui_state.text == "Version 1"

    es_path.write_text("## Start --- start\nAlice: Version 2\n", encoding="utf-8")
    assert session.handle_input(InputAction.RELOAD) is True
    assert session.overlay.toast_text == "Script & Assets Reloaded"

    assert session.handle_input(InputAction.DEBUG_OVERLAY) is True
    assert session.debug_overlay is True
    renderer = NullRenderer()
    session.draw(renderer, 1280, 720)
    assert any(c["kind"] == "text" and "Scene: start" in c["text"] for c in renderer.ui_calls)


def test_speaker_dimming_and_custom_tint_preserved(tmp_path: Path) -> None:
    """Non-speaking characters dim to 0.75 while custom-tinted characters are untouched."""
    script = """
    ## Start --- start
    ~ show alice at left with cut
    ~ show bob at right tint=#ff0000 with cut
    ~ show carol at center with cut
    Alice: Hello!
    Carol: Hi!
    """
    session = GameSession(parse_graph(script), save_dir=tmp_path)
    session.advance()
    char_layer = session.compositor.stage.get_layer("characters")
    assert char_layer is not None
    chars = char_layer.elements
    session.director.finish_animations()
    assert chars["alice"].state.tint == WHITE
    assert chars["carol"].state.tint.r == pytest.approx(0.75)
    # Bob had custom red tint; should not be overwritten
    assert chars["bob"].state.tint.r == pytest.approx(1.0)
    assert chars["bob"].state.tint.g == pytest.approx(0.0)


def test_save_thumbnail_cleanup_and_pagination(tmp_path: Path) -> None:
    """SaveManager cleans up sibling .png thumbnails and SaveLoadScreen/ExtrasScreen paginate."""
    script = "## Start --- start\nAlice: Saved!\n"
    session = GameSession(parse_graph(script), save_dir=tmp_path)
    session.advance()
    session.save_game("slot_1")
    thumb = session.save_manager.thumbnail_path("slot_1")
    thumb.write_bytes(b"pngdata")
    assert session.delete_save_slot("slot_1") is True
    assert not thumb.exists()

    scr = SaveLoadScreen("save")
    scr.on_enter(session)
    assert any(b.text == "Next >" for b in scr.buttons)

    for i in range(15):
        session.unlocks.unlock_cg(f"cg_{i}")
    extras = ExtrasScreen()
    extras.on_enter(session)
    assert any(b.text == "Next >" for b in extras.buttons)


@pytest.mark.gl
def test_procedural_placeholder_textures_are_distinct() -> None:
    """Missing assets generate distinct deterministic procedural textures."""
    pytest.importorskip("pyglet")
    from eager.backends.renderers.pyglet import PygletAssetResolver

    resolver = PygletAssetResolver()
    t1 = resolver.get_texture("alice/happy", 32, 32)
    t2 = resolver.get_texture("bob/sad", 32, 32)
    d1 = t1.get_image_data().get_data("RGBA", 32 * 4)
    d2 = t2.get_image_data().get_data("RGBA", 32 * 4)
    assert d1 != d2
