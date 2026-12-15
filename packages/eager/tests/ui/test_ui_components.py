"""Tests for the renderer-agnostic UI components in eager.ui.components."""

from __future__ import annotations

from pathlib import Path

import pytest

from eager.backends.renderers.null import NullRenderer
from eager.core.events import ChoiceOption
from eager.core.state import UIState
from eager.core.types import Color
from eager.ui.components import (
    ChoiceMenu,
    ChoiceMenuStyle,
    DialogueBox,
    DialogueBoxLayout,
    EndNotice,
    QuickMenu,
    TextAnchor,
    TextboxStyle,
    UIOverlay,
)

# ── DialogueBox ────────────────────────────────────────────────────────────


def test_dialogue_box_is_docked_at_the_bottom() -> None:
    # Default cinematic mode spans full width and docks flush to the bottom edge
    box = DialogueBox(1280, 720)
    box.set_content(None, "Hello")
    cx, cy, cw, ch = box.layout().box

    assert cy + ch == pytest.approx(720)
    assert cx == pytest.approx(0)
    assert cw == pytest.approx(1280)


def test_dialogue_box_cinematic_draw_emits_gradient_and_inline_text() -> None:
    backend = NullRenderer()
    box = DialogueBox(1280, 720)
    box.set_content("Meris", "You have returned.")

    box.draw(backend)

    grads = [c for c in backend.ui_calls if c["kind"] == "gradient_rect"]
    texts = [c for c in backend.ui_calls if c["kind"] == "text"]

    # Two-stage background gradient scrim (top fade + lower plate)
    assert len(grads) == 2
    # Speaker name, dialogue text, and clean advance indicator
    assert len(texts) == 3
    assert texts[0]["text"] == "Meris"
    assert texts[1]["text"] == "You have returned."
    assert texts[2]["text"] == "▾"


def test_dialogue_box_draw_is_a_noop_without_text() -> None:
    backend = NullRenderer()
    DialogueBox(1280, 720).draw(backend)
    assert backend.ui_calls == []


def test_dialogue_box_draws_multiline_wrapped_text() -> None:
    from eager.ui.components import wrap_text

    backend = NullRenderer()
    box = DialogueBox(1280, 720)
    # text_max_w is ~1072 px. With NullRenderer measure_text (len * 14 * 0.5 = len * 7 px),
    # a line needs > 154 characters to wrap.
    long_text = (
        "This is an exceptionally long dialogue line written specifically to ensure that "
        "the automatic word-wrapping logic in DialogueBox will break it across multiple distinct lines "
        "even when measured by the NullRenderer monospace-estimate implementation."
    )
    box.set_content("Alice", long_text)
    box.draw(backend)

    # Filter text calls for lines that are not the nameplate or arrow
    text_calls = [c for c in backend.ui_calls if c["kind"] == "text"]
    dialogue_lines = [c for c in text_calls if c["text"] not in ("Alice", "▾")]

    assert len(dialogue_lines) >= 2
    # Verify line height vertical spacing
    line_spacing = dialogue_lines[1]["y"] - dialogue_lines[0]["y"]
    assert line_spacing == pytest.approx(box.style.text_font_size * 1.35)

    # Directly verify wrap_text function
    wrapped = wrap_text("Short text", 200, backend.measure_text, font_size=14)
    assert wrapped == [("Short text", 0, 10)]

    wrapped_broken = wrap_text("Line 1\nLine 2", 200, backend.measure_text, font_size=14)
    assert wrapped_broken == [("Line 1", 0, 6), ("Line 2", 7, 13)]


def test_formatted_text_wrapping_with_consecutive_spaces_and_long_words() -> None:
    backend = NullRenderer()
    box = DialogueBox(1280, 720)
    # Consecutive spaces + inline style tags + overlong word
    box.set_content(
        "Alice",
        "Hello    {b}brave{/b} supercalifragilisticexpialidocious {color=#ff0000}world{/color}!",
    )
    box.draw(backend)

    # All text pieces should be drawn without find() returning -1 misalignment
    drawn_texts = [c["text"] for c in backend.ui_calls if c["kind"] == "text"]
    assert "brave" in drawn_texts
    assert "world" in drawn_texts


def test_wrap_cache_distinguishes_backends_and_fonts() -> None:
    from eager.core.text import _WRAP_CACHE
    from eager.ui.components import get_wrapped_lines

    _WRAP_CACHE.clear()

    class RendererA:
        def measure_text(self, text: str, font_size: int = 14) -> tuple[float, float]:
            return (len(text) * 10.0, 14.0)

    class RendererB:
        def measure_text(self, text: str, font_size: int = 14) -> tuple[float, float]:
            return (len(text) * 20.0, 14.0)

    r_a = RendererA()
    r_b = RendererB()

    text = "hello world from eager engine"
    res_a = get_wrapped_lines(text, 120.0, r_a.measure_text, font_size=14)
    res_b = get_wrapped_lines(text, 120.0, r_b.measure_text, font_size=14)

    assert len(_WRAP_CACHE) == 2
    assert res_a != res_b


def test_wrap_cache_bounded_lru_eviction() -> None:
    from eager.core.text import _WRAP_CACHE
    from eager.ui.components import get_wrapped_lines

    _WRAP_CACHE.clear()

    def dummy_measure(text: str, font_size: int = 14) -> tuple[float, float]:
        return (len(text) * 10.0, 14.0)

    for i in range(520):
        get_wrapped_lines(f"test line {i}", 100.0, dummy_measure, font_size=14)

    assert len(_WRAP_CACHE) == 512


def test_textbox_style_scaling_helpers() -> None:
    style = TextboxStyle(
        min_margin=20.0,
        margin_ratio=0.05,
        min_height=110.0,
        height_ratio=0.22,
    )

    assert style.box_height(720) == pytest.approx(158)
    assert style.box_height(200) == pytest.approx(110)


# ── ChoiceMenu ─────────────────────────────────────────────────────────────


def _options(n: int) -> tuple[ChoiceOption, ...]:
    return tuple(ChoiceOption(i, f"Option {i}", f"target_{i}") for i in range(n))


def test_choice_menu_layout_is_centered_and_stacked() -> None:
    menu = ChoiceMenu(1280, 720)
    menu.set_options(_options(3))

    rects = menu.layout()
    assert len(rects) == 3

    xs = {r[0] for r in rects}
    assert len(xs) == 1, "all buttons share one column"

    # Strictly increasing y: option 0 on top, last option at the bottom.
    ys = [r[1] for r in rects]
    assert ys == sorted(ys)
    assert ys[1] - ys[0] == pytest.approx(44 + 12)


def test_choice_menu_hit_test_matches_drawn_geometry() -> None:
    menu = ChoiceMenu(1280, 720)
    menu.set_options(_options(3))

    for index, (bx, by, bw, bh) in enumerate(menu.layout()):
        # Centre of each button resolves to its own index.
        assert menu.hit_test(bx + bw / 2, by + bh / 2) == index


def test_choice_menu_style_button_width_cap() -> None:
    style = ChoiceMenuStyle(button_width=600, button_width_ratio=0.6)
    # Capped at the absolute maximum on wide viewports.
    assert style.button_width_for(4000) == pytest.approx(600)
    # Proportional on narrow ones.
    assert style.button_width_for(800) == pytest.approx(480)


def test_choice_menu_option_text_is_vertically_centred() -> None:
    backend = NullRenderer()
    menu = ChoiceMenu(1280, 720)
    menu.set_options(_options(1))

    menu.draw(backend)
    label = next(c for c in backend.ui_calls if c["kind"] == "text")

    _, by, _, bh = menu.layout()[0]
    assert label["anchor_y"] == TextAnchor.MIDDLE
    assert label["y"] == pytest.approx(by + bh / 2)


def test_choice_menu_disabled_options_rendering_and_hit_test() -> None:
    backend = NullRenderer()
    menu = ChoiceMenu(1280, 720)
    opts = (
        ChoiceOption(0, "Normal Option", "scene_a", enabled=True),
        ChoiceOption(1, "Locked Option", "scene_b", enabled=False),
    )
    menu.set_options(opts)

    # 1. Hit test on enabled option succeeds
    r0 = menu.layout()[0]
    assert menu.hit_test(r0[0] + r0[2] / 2, r0[1] + r0[3] / 2) == 0

    # 2. Hit test on disabled option returns None (click ignored)
    r1 = menu.layout()[1]
    assert menu.hit_test(r1[0] + r1[2] / 2, r1[1] + r1[3] / 2) is None

    # 3. Draw produces muted text color with lock prefix on disabled option
    menu.draw(backend)
    texts = [c for c in backend.ui_calls if c["kind"] == "text"]
    assert len(texts) == 2
    assert texts[0]["text"] == "Normal Option"
    assert texts[0]["color"] == menu.style.text_color.to_hex()

    assert texts[1]["text"].startswith(menu.style.lock_symbol)
    assert "Locked Option" in texts[1]["text"]
    assert texts[1]["color"] == menu.style.disabled_text_color.to_hex()


def test_ui_choice_menu_zero_and_many_options() -> None:
    # 1. Zero options (empty choice box)
    menu_empty = ChoiceMenu(1280, 720)
    menu_empty.set_options([])
    backend = NullRenderer()
    menu_empty.draw(backend)
    assert len(backend.ui_calls) == 0

    # 2. Large choice list (15 choices)
    many_choices = [
        ChoiceOption(index=i, text=f"Option {i}", target=f"target_{i}", enabled=True)
        for i in range(15)
    ]
    menu_many = ChoiceMenu(1280, 720)
    menu_many.set_options(many_choices)
    menu_many.draw(backend)
    assert len(backend.ui_calls) > 0
    assert menu_many.hit_test(-100, -100) is None
    assert menu_many.hit_test(2000, 2000) is None

    menu_many.clear()
    assert menu_many.layout() == ()
    menu_many.set_options(many_choices)
    menu_many.set_options(None)
    assert menu_many.layout() == ()


# ── EndNotice ──────────────────────────────────────────────────────────────


def test_end_notice_banner_is_docked_above_the_bottom_gap() -> None:
    notice = EndNotice(1280, 720)
    bx, by, bw, bh = notice.layout()

    assert bx == 0
    assert bw == 1280
    assert by + bh == pytest.approx(720 - 30)


def test_end_notice_draw_centres_its_message() -> None:
    backend = NullRenderer()
    EndNotice(1280, 720).draw(backend)

    rect = next(c for c in backend.ui_calls if c["kind"] == "rect")
    label = next(c for c in backend.ui_calls if c["kind"] == "text")

    assert rect["width"] == pytest.approx(1280)
    assert label["anchor_x"] == TextAnchor.CENTER
    assert label["anchor_y"] == TextAnchor.MIDDLE
    assert label["x"] == pytest.approx(640)
    assert label["text"] == EndNotice.DEFAULT_MESSAGE


# ── UIOverlay ──────────────────────────────────────────────────────────────


class _FakePrompt:
    def __init__(self, options: tuple[ChoiceOption, ...]) -> None:
        self.options = options


def test_overlay_cinematic_mode_draws_layers() -> None:
    backend = NullRenderer()
    overlay = UIOverlay(1280, 720)

    ui = UIState(speaker="Meris", text="Choose.")
    overlay.draw(backend, ui, _FakePrompt(_options(2)))

    grads = [c for c in backend.ui_calls if c["kind"] == "gradient_rect"]
    rects = [c for c in backend.ui_calls if c["kind"] == "rect"]
    # 2 gradient scrim stages + 2 choice button rects
    assert len(grads) == 2
    assert len(rects) == 2


def test_overlay_hides_textbox_when_finished() -> None:
    backend = NullRenderer()
    overlay = UIOverlay(1280, 720)

    ui = UIState(speaker="Meris", text="Goodbye.", is_finished=True)
    overlay.draw(backend, ui, None)

    labels = [c["text"] for c in backend.ui_calls if c["kind"] == "text"]
    assert "Goodbye." not in labels
    assert EndNotice.DEFAULT_MESSAGE in labels

    backend_override = NullRenderer()
    overlay.draw(backend_override, UIState(speaker="Meris", text="Still going."), None, is_finished=True)
    override_labels = [c["text"] for c in backend_override.ui_calls if c["kind"] == "text"]
    assert "Still going." not in override_labels


def test_overlay_advance_arrow_visibility_with_and_without_choices() -> None:
    backend = NullRenderer()
    overlay = UIOverlay(1280, 720)

    ui = UIState(speaker="Meris", text="Choose.")
    overlay.draw(backend, ui, _FakePrompt(_options(1)))

    labels = [c["text"] for c in backend.ui_calls if c["kind"] == "text"]
    assert overlay.dialogue_box.style.arrow_symbol not in labels

    backend_no_choices = NullRenderer()
    overlay.draw(backend_no_choices, ui, None)
    labels_no_choices = [c["text"] for c in backend_no_choices.ui_calls if c["kind"] == "text"]
    assert overlay.dialogue_box.style.arrow_symbol in labels_no_choices


def test_overlay_sync_clears_menu_when_prompt_is_none() -> None:
    overlay = UIOverlay(1280, 720)
    overlay.sync(UIState(text="Choose."), _FakePrompt(_options(2)))
    assert overlay.choice_menu.options

    overlay.sync(UIState(text="No longer a choice."), None)
    assert overlay.choice_menu.options == ()


def test_overlay_draw_is_idempotent_across_frames() -> None:
    backend = NullRenderer()
    overlay = UIOverlay(1280, 720)
    ui = UIState(speaker="Meris", text="Steady.")

    overlay.draw(backend, ui, None)
    first = list(backend.ui_calls)

    backend.clear_ui_calls()
    overlay.draw(backend, ui, None)

    assert backend.ui_calls == first


# ── Layout type contract ───────────────────────────────────────────────────


def test_dialogue_box_layout_contains() -> None:
    layout = DialogueBoxLayout(
        box=(10.0, 20.0, 100.0, 50.0),
        nameplate=None,
        show_arrow=True,
    )
    assert layout.contains(50, 40)
    assert not layout.contains(0, 0)
    assert not layout.contains(200, 40)


def test_dialogue_box_typewriter_reveal_draws_partial_text_and_hides_arrow() -> None:
    backend = NullRenderer()
    box = DialogueBox(1280, 720)
    box.set_content("Alice", "Hello brave new world!", visible_chars=5)

    box.draw(backend)

    texts = [c for c in backend.ui_calls if c["kind"] == "text"]
    # Nameplate + dialogue line
    assert any(t["text"] == "Alice" for t in texts)
    assert any(t["text"] == "Hello" for t in texts)
    # Advance arrow should be hidden while typing
    assert not any(t["text"] == box.style.arrow_symbol for t in texts)

    # When reveal completes, arrow appears
    backend.ui_calls.clear()
    box.set_content("Alice", "Hello brave new world!", visible_chars=None)
    box.draw(backend)
    texts_after = [c for c in backend.ui_calls if c["kind"] == "text"]
    assert any(t["text"] == box.style.arrow_symbol for t in texts_after)


def test_choice_menu_selection_highlight_and_prefix() -> None:
    backend = NullRenderer()
    menu = ChoiceMenu(1280, 720, style=ChoiceMenuStyle(show_numbering=True))
    opts = [ChoiceOption(0, "Fight"), ChoiceOption(1, "Flee")]
    menu.set_options(opts)

    # By default, not selected
    menu.draw(backend)
    texts_unselected = [c["text"] for c in backend.ui_calls if c["kind"] == "text"]
    assert texts_unselected == ["[1]  Fight", "[2]  Flee"]

    # Select first option (cinematic mode draws selection accent bar)
    backend.ui_calls.clear()
    menu.selected_index = 0
    menu.draw(backend)
    texts_selected = [c["text"] for c in backend.ui_calls if c["kind"] == "text"]
    assert texts_selected == ["[1]  Fight", "[2]  Flee"]
    rects_selected = [c for c in backend.ui_calls if c["kind"] == "rect"]
    assert len(rects_selected) > 0


def test_ui_overlay_status_badge_rendering() -> None:
    backend = NullRenderer()
    overlay = UIOverlay(1280, 720)
    state = UIState(speaker="Narrator", text="Testing status badge.")

    overlay.draw(backend, state, status_badge="SKIP >>")
    texts = [c["text"] for c in backend.ui_calls if c["kind"] == "text"]
    assert "SKIP >>" in texts


def test_dialogue_box_text_tags_render_styles() -> None:
    backend = NullRenderer()
    box = DialogueBox(1280, 720)
    box.set_content(
        None,
        "Hello {b}brave{/b} {i}new{/i} {color=#ff0000}world{/color} {size=1.5}huge{/size}!",
    )
    box.draw(backend)

    text_calls = [
        c for c in backend.ui_calls if c["kind"] == "text" and c["text"] not in ("▼", "▾")
    ]
    # Raw markup tags should never be emitted as text
    for call in text_calls:
        assert "{" not in call["text"]
        assert "}" not in call["text"]

    # Check bold segment
    brave_call = next(c for c in text_calls if c["text"] == "brave")
    assert brave_call["bold"] is True
    assert brave_call["italic"] is False

    # Check italic segment
    new_call = next(c for c in text_calls if c["text"] == "new")
    assert new_call["italic"] is True
    assert new_call["bold"] is False

    # Check color segment
    world_call = next(c for c in text_calls if c["text"] == "world")
    assert world_call["color"].lower() in ("#ff0000", "#ff0000ff")

    # Check size segment
    huge_call = next(c for c in text_calls if c["text"] == "huge")
    assert huge_call["font_size"] == round(box.style.text_font_size * 1.5)


def test_dialogue_box_typewriter_reveal_aligns_with_tags() -> None:
    backend = NullRenderer()
    box = DialogueBox(1280, 720)
    # Plain text is "Hello world!" (12 chars). Slicing 8 chars yields "Hello " + "wo"
    box.set_content("Alice", "Hello {b}world{/b}!", visible_chars=8)
    box.draw(backend)

    dialogue_calls = [
        c for c in backend.ui_calls if c["kind"] == "text" and c["text"] not in ("Alice", "▼", "▾")
    ]
    # Verify no raw tag markup
    for c in dialogue_calls:
        assert "{" not in c["text"]
        assert "}" not in c["text"]

    combined_text = "".join(c["text"] for c in dialogue_calls)
    assert combined_text == "Hello wo"

    # Verify bold styling was maintained on the sliced segment
    bold_parts = [c for c in dialogue_calls if c["bold"]]
    assert len(bold_parts) == 1
    assert bold_parts[0]["text"] == "wo"

    # Advance arrow must NOT be visible because 8 < 12
    arrow_calls = [c for c in backend.ui_calls if c["kind"] == "text" and c["text"] in ("▼", "▾")]
    assert len(arrow_calls) == 0


def test_dialogue_box_advance_arrow_shows_when_plain_text_fully_revealed() -> None:
    backend = NullRenderer()
    box = DialogueBox(1280, 720)
    # Raw string is 19 chars, plain text is 12 chars.
    # At visible_chars=12, plain text is fully revealed even though 12 < len(raw)
    box.set_content(None, "Hello {b}world{/b}!", visible_chars=12)
    box.draw(backend)

    arrow_calls = [c for c in backend.ui_calls if c["kind"] == "text" and c["text"] in ("▼", "▾")]
    assert len(arrow_calls) == 1


def test_dialogue_box_typewriter_reveal_float_visible_chars() -> None:
    backend = NullRenderer()
    box = DialogueBox(1280, 720)
    # Pacing clock can produce float visible_chars (e.g. 5.5, 7.8)
    box.set_content("Alice", "Hello {b}brave new{/b} world!", visible_chars=8.7)
    box.draw(backend)

    dialogue_calls = [
        c for c in backend.ui_calls if c["kind"] == "text" and c["text"] not in ("Alice", "▼", "▾")
    ]
    combined_text = "".join(c["text"] for c in dialogue_calls)
    assert combined_text == "Hello br"


def test_hud_components_scale_font_sizes_with_viewport_height() -> None:
    backend_720 = NullRenderer()
    backend_1440 = NullRenderer()

    # 1. DialogueBox font scaling
    dbox_720 = DialogueBox(1280, 720)
    dbox_720.set_content("Alice", "Testing dialogue font scaling.")
    dbox_720.draw(backend_720)

    dbox_1440 = DialogueBox(2560, 1440)
    dbox_1440.set_content("Alice", "Testing dialogue font scaling.")
    dbox_1440.draw(backend_1440)

    texts_720 = [c for c in backend_720.ui_calls if c["kind"] == "text"]
    texts_1440 = [c for c in backend_1440.ui_calls if c["kind"] == "text"]

    # At 720p: speaker name 15, text 15, arrow 14
    assert texts_720[0]["font_size"] == 15
    assert texts_720[1]["font_size"] == 15
    assert texts_720[2]["font_size"] == 14

    # At 1440p (2x height): speaker name 30, text 30, arrow 28
    assert texts_1440[0]["font_size"] == 30
    assert texts_1440[1]["font_size"] == 30
    assert texts_1440[2]["font_size"] == 28

    # 2. ChoiceMenu font scaling
    cmenu_720 = ChoiceMenu(1280, 720)
    cmenu_720.set_options([ChoiceOption(0, "Option A")])
    backend_c720 = NullRenderer()
    cmenu_720.draw(backend_c720)
    ctext_720 = next(c for c in backend_c720.ui_calls if c["kind"] == "text")
    assert ctext_720["font_size"] == 14

    cmenu_1440 = ChoiceMenu(2560, 1440)
    cmenu_1440.set_options([ChoiceOption(0, "Option A")])
    backend_c1440 = NullRenderer()
    cmenu_1440.draw(backend_c1440)
    ctext_1440 = next(c for c in backend_c1440.ui_calls if c["kind"] == "text")
    assert ctext_1440["font_size"] == 28

    # 3. QuickMenu font scaling
    qmenu_720 = QuickMenu(1280, 720)
    backend_q720 = NullRenderer()
    qmenu_720.draw(backend_q720)
    qtexts_720 = [c for c in backend_q720.ui_calls if c["kind"] == "text"]
    assert all(c["font_size"] == 11 for c in qtexts_720)

    qmenu_1440 = QuickMenu(2560, 1440)
    backend_q1440 = NullRenderer()
    qmenu_1440.draw(backend_q1440)
    qtexts_1440 = [c for c in backend_q1440.ui_calls if c["kind"] == "text"]
    assert all(c["font_size"] == 22 for c in qtexts_1440)

    enotice_720 = EndNotice(1280, 720)
    backend_e720 = NullRenderer()
    enotice_720.draw(backend_e720)
    etext_720 = next(c for c in backend_e720.ui_calls if c["kind"] == "text")
    assert etext_720["font_size"] == 16

    enotice_1440 = EndNotice(2560, 1440)
    backend_e1440 = NullRenderer()
    enotice_1440.draw(backend_e1440)
    etext_1440 = next(c for c in backend_e1440.ui_calls if c["kind"] == "text")
    assert etext_1440["font_size"] == 32


def test_ui_overlay_hit_test_quick_action_syncs_with_visibility() -> None:
    from eager.core.events import ChoiceOption, ChoicePromptEvent

    overlay = UIOverlay(1280, 720)
    qx, qy = 640.0, 705.0  # Inside QuickMenu Log button

    # Normal dialogue -> quick action hit
    state = UIState(speaker="Alice", text="Hello")
    overlay.sync(state)
    assert overlay.hit_test_quick_action(qx, qy) == "log"

    # Active choice prompt -> quick menu hidden, hit_test returns None
    choice = ChoicePromptEvent(
        options=(ChoiceOption(index=0, text="Go", target="next"),), line_number=1
    )
    overlay.sync(state, choice_prompt=choice)
    assert overlay.hit_test_quick_action(qx, qy) is None

    # Story finished -> quick menu hidden, hit_test returns None
    finished_state = UIState(speaker="Alice", text="End", is_finished=True)
    overlay.sync(finished_state)
    assert overlay.hit_test_quick_action(qx, qy) is None


def test_choice_menu_preserves_selection_when_options_unchanged() -> None:
    from eager.core.events import ChoiceOption, ChoicePromptEvent

    overlay = UIOverlay(1280, 720)
    opts = (
        ChoiceOption(index=0, text="Alpha", target="a"),
        ChoiceOption(index=1, text="Beta", target="b"),
    )
    prompt = ChoicePromptEvent(options=opts, line_number=1)
    state = UIState(speaker="Alice", text="Choose:")

    overlay.sync(state, choice_prompt=prompt)
    overlay.choice_menu.selected_index = 1

    # Syncing again with identical options must preserve selected_index
    overlay.sync(state, choice_prompt=prompt)
    assert overlay.choice_menu.selected_index == 1

    # Syncing with different options must reset selected_index
    new_prompt = ChoicePromptEvent(
        options=(ChoiceOption(index=0, text="Gamma", target="c"),),
        line_number=2,
    )
    overlay.sync(state, choice_prompt=new_prompt)
    assert overlay.choice_menu.selected_index is None


def test_ui_components_use_normalized_byte_colors() -> None:
    """Timed-choice bar and text-input modal must use normalized byte colors, not clamp to solid white."""
    backend = NullRenderer()
    overlay = UIOverlay(1280, 720)
    ui_state = UIState(text="Pick", speaker="Alice")
    prompt = _FakePrompt((ChoiceOption(index=0, text="Yes"),))

    overlay.draw(
        backend,
        ui_state,
        choice_prompt=prompt,
        choice_timeout_ratio=0.5,
        text_input_prompt="Enter name:",
        text_input_value="Bob",
    )
    rect_colors = [Color.from_hex(c["color"]) for c in backend.ui_calls if c["kind"] == "rect"]
    assert any(c.r < 0.5 and c.g < 0.5 and c.b < 0.5 for c in rect_colors)


def test_ui_overlay_sync_skips_redundant_work_when_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """UIOverlay.sync avoids re-parsing text and re-applying identical dialogue/choice state."""
    from eager.core.events import ChoiceOption, ChoicePromptEvent

    overlay = UIOverlay(1280, 720)
    state = UIState(speaker="Alice", text="Hello {b}world{/b}!", visible_chars=5)
    prompt = ChoicePromptEvent(options=(ChoiceOption(index=0, text="Go", target="next"),), line_number=1)

    set_content_calls = 0
    orig_set_content = overlay.dialogue_box.set_content
    parse_calls = 0
    orig_get_parsed = overlay.dialogue_box._get_parsed_text

    def tracked_set_content(*args, **kwargs):
        nonlocal set_content_calls
        set_content_calls += 1
        return orig_set_content(*args, **kwargs)

    def tracked_get_parsed():
        nonlocal parse_calls
        parse_calls += 1
        return orig_get_parsed()

    monkeypatch.setattr(overlay.dialogue_box, "set_content", tracked_set_content)
    monkeypatch.setattr(overlay.dialogue_box, "_get_parsed_text", tracked_get_parsed)

    # First sync applies content and parses text once
    overlay.sync(state, prompt)
    assert set_content_calls == 1
    assert parse_calls == 1
    assert overlay.dialogue_box.show_advance_arrow is False

    # Repeated sync with identical state is a no-op
    overlay.sync(state, prompt)
    overlay.sync(state, prompt)
    assert set_content_calls == 1
    assert parse_calls == 1

    # Advancing visible_chars triggers sync update without re-parsing text tags
    state.visible_chars = None
    overlay.sync(state, None)
    assert set_content_calls == 2
    assert parse_calls == 1
    assert overlay.dialogue_box.show_advance_arrow is True
    assert overlay.choice_menu.options == ()


def test_ui_overlay_hit_test_quick_action_respects_last_draw_visibility() -> None:
    """C7: hit_test_quick_action is gated on the last draw's show_quick_menu."""
    backend = NullRenderer()
    overlay = UIOverlay(1280, 720)
    state = UIState(speaker="Alice", text="Hello")
    qx, qy = 640.0, 705.0  # Inside QuickMenu Log button (see sync test above)

    # Drawn without the quick menu -> invisible buttons must not hit.
    overlay.draw(backend, state, show_quick_menu=False)
    assert overlay.hit_test_quick_action(qx, qy) is None

    # Drawn with the quick menu -> hits as before.
    overlay.draw(backend, state, show_quick_menu=True)
    assert overlay.hit_test_quick_action(qx, qy) == "log"

    # Toggling back to hidden disables hits again.
    overlay.draw(backend, state, show_quick_menu=False)
    assert overlay.hit_test_quick_action(qx, qy) is None


def test_viewport_box_is_public_with_private_alias() -> None:
    """C4: ViewportBox is the public base; _ViewportBox alias still works."""
    from eager.ui import components
    from eager.ui.components import (
        ChoiceMenu,
        DialogueBox,
        EndNotice,
        QuickMenu,
        ViewportBox,
        _ViewportBox,
    )
    from eager.ui.screens import Screen

    assert _ViewportBox is ViewportBox
    assert "ViewportBox" in components.__all__
    for cls in (DialogueBox, ChoiceMenu, EndNotice, QuickMenu, Screen):
        assert issubclass(cls, ViewportBox)


def test_declarative_theme_high_contrast_and_font_scale(tmp_path: Path) -> None:
    from eager.script.ast import ProjectConfig
    from eager.ui.screens import TitleScreen
    from eager.ui.theme import DEFAULT_THEME, HIGH_CONTRAST_THEME, ThemeSpec

    toml_path = tmp_path / "game.toml"
    toml_path.write_text(
        '[game]\ntitle = "Themed"\n[theme]\naccent_color = "#ff00ff"\nfont_size = 20\n',
        encoding="utf-8",
    )
    cfg = ProjectConfig.load(toml_path)
    spec = ThemeSpec.from_dict(cfg.theme)
    assert spec.font_size == 20
    assert spec.accent_color.to_hex() == "#ff00ff"

    scaled = DEFAULT_THEME.scaled(720, font_scale=1.5)
    assert scaled.font_size > DEFAULT_THEME.scaled(720, font_scale=1.0).font_size
    assert HIGH_CONTRAST_THEME.border_width == 2.0

    class _Trans:
        def translate(self, text: str) -> str:
            return {"Start Game": "Commencer"}.get(text, text)

    class _StubSession:
        translations = _Trans()

    scr = TitleScreen()
    scr.session = _StubSession()
    scr.rebuild_layout()
    assert scr.buttons[0].text == "Commencer"
