"""Comprehensive tests for Plan 02: Flexbox, Focus/Scroll, Kinsoku Text, and Pyglet HiDPI."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from eager.backends.renderers.null import NullRenderer
from eager.backends.types import Frame, compute_nine_slice_patches
from eager.core.events import ChoiceOption, ChoicePromptEvent
from eager.core.state import Backlog, UIState
from eager.core.text import (
    can_break_between,
    count_cjk_latin_boundaries,
    parse_text_tags,
    wrap_formatted_text,
    wrap_text,
)
from eager.core.types import Rect, ScaleMode
from eager.script import parse_graph
from eager.session import GameSession
from eager.ui.components import ChoiceMenuStyle, UIOverlay
from eager.ui.layout import (
    ButtonNode,
    EdgeInsets,
    GridBox,
    HBox,
    LabelNode,
    Panel,
    ScrollAdjustment,
    ScrollContainer,
    Spacer,
    VBox,
    reconcile_subtree,
)
from eager.ui.screens import HistoryScreen, PreferencesScreen, Screen, TitleScreen

# ── Phase 1: Flexbox Solver, Dirty Flags & Subtree Reuse ─────────────────────


def test_flexbox_min_zero_and_flex_shrink_clamping() -> None:
    """Explicit min_width=0 / min_height=0 lets nodes shrink without overflow; flex_shrink clamps."""
    a = Panel(width=200.0, height=40.0, min_width=150.0, flex_shrink=1.0)
    b = Panel(width=200.0, height=40.0, min_width=0.0, flex_shrink=1.0)
    c = Panel(width=100.0, height=40.0, flex_shrink=0.0)
    row = HBox([a, b, c], gap=0.0)
    row.layout(Rect(0.0, 0.0, 360.0, 40.0))

    # Total fixed = 500, avail = 360 -> deficit 140.
    # c has flex_shrink=0 -> stays 100.
    # a clamps at min_width=150 (absorbs 50), b absorbs remaining 90 -> 110.
    assert a.rect == Rect(0.0, 0.0, 150.0, 40.0)
    assert b.rect == Rect(150.0, 0.0, 110.0, 40.0)
    assert c.rect == Rect(260.0, 0.0, 100.0, 40.0)

    # Nested ScrollContainer with explicit min_height=0 shrinks to 0 when sibling fills space
    sc = ScrollContainer(
        VBox([LabelNode(f"Row {i}", height=50.0) for i in range(10)], gap=0.0),
        min_height=0.0,
        flex=1.0,
    )
    outer = VBox([LabelNode("Header", height=100.0), sc], gap=0.0)
    outer.layout(Rect(0.0, 0.0, 300.0, 100.0))
    assert sc.rect == Rect(0.0, 100.0, 300.0, 0.0)


def test_flexbox_wrap_hbox_and_vbox() -> None:
    """HBox/VBox with flex_wrap='wrap' wraps overflowing items into multiple lines."""
    items = [ButtonNode(f"B{i}", width=100.0, height=30.0) for i in range(5)]
    hbox = HBox(items, gap=10.0, flex_wrap="wrap", align="start")
    mw, mh = hbox.measure(250.0, 400.0)
    # 2 items per row: 100 + 10 + 100 = 210 <= 250; 3 rows of 30px + 2*10 gap = 110px
    assert mw == pytest.approx(210.0)
    assert mh == pytest.approx(110.0)

    hbox.layout(Rect(0.0, 0.0, 250.0, 200.0))
    assert items[0].rect == Rect(0.0, 0.0, 100.0, 30.0)
    assert items[1].rect == Rect(110.0, 0.0, 100.0, 30.0)
    assert items[2].rect == Rect(0.0, 40.0, 100.0, 30.0)
    assert items[4].rect == Rect(0.0, 80.0, 100.0, 30.0)

    v_items = [ButtonNode(f"V{i}", width=50.0, height=60.0) for i in range(3)]
    vbox = VBox(v_items, gap=10.0, flex_wrap=True, align="start")
    vbox.layout(Rect(0.0, 0.0, 200.0, 130.0))
    assert v_items[0].rect == Rect(0.0, 0.0, 50.0, 60.0)
    assert v_items[1].rect == Rect(0.0, 70.0, 50.0, 60.0)
    assert v_items[2].rect == Rect(60.0, 0.0, 50.0, 60.0)


def test_dirty_flag_measure_caching_and_subtree_reuse(monkeypatch: pytest.MonkeyPatch) -> None:
    """Measure caching, dirty flags, and value-equality subtree reuse skip clean subtrees."""
    lbl_a = LabelNode("Static", width=100.0, height=30.0)
    lbl_b = LabelNode("Dynamic", width=100.0, height=30.0)
    root = VBox([lbl_a, lbl_b], gap=10.0)

    measure_calls = 0
    orig_measure = lbl_a._measure_impl

    def spy_measure(aw: float, ah: float) -> tuple[float, float]:
        nonlocal measure_calls
        measure_calls += 1
        return orig_measure(aw, ah)

    monkeypatch.setattr(lbl_a, "_measure_impl", spy_measure)

    root.measure(200.0, 200.0)
    root.layout(Rect(0.0, 0.0, 200.0, 200.0))
    assert measure_calls == 1
    assert root.layout_dirty is False
    assert lbl_a.layout_dirty is False

    # Repeated measure & layout with identical bounds hits caches
    root.measure(200.0, 200.0)
    root.layout(Rect(0.0, 0.0, 200.0, 200.0))
    assert measure_calls == 1

    # Mutating sibling invalidates root, NOT lbl_a's measure cache
    lbl_b.text = "Changed"
    assert root.layout_dirty is True
    assert lbl_b.layout_dirty is True
    assert lbl_a.layout_dirty is False
    root.layout(Rect(0.0, 0.0, 200.0, 200.0))
    assert measure_calls == 1

    # Value-equality subtree reuse across rebuilds
    cb1 = lambda: "old"
    cb2 = lambda: "new"
    tree1 = VBox([ButtonNode("OK", cb1, focus_id="ok"), LabelNode("Keep")], gap=8.0)
    tree2 = VBox([ButtonNode("OK", cb2, focus_id="ok"), LabelNode("Keep")], gap=8.0)
    assert tree1 == tree2
    tree1.layout(Rect(0.0, 0.0, 300.0, 100.0))
    reused = reconcile_subtree(tree1, tree2)
    assert reused is tree1
    assert isinstance(reused.children[0], ButtonNode)
    assert reused.children[0].action is cb2
    assert reused.layout_dirty is False

    # Partial mismatch reuses unchanged sibling subtree
    tree3 = VBox([ButtonNode("OK", cb2, focus_id="ok"), LabelNode("Updated")], gap=8.0)
    partial = reconcile_subtree(tree1, tree3)
    assert partial is tree1
    assert partial.children[0] is tree1.children[0]
    assert isinstance(partial.children[1], LabelNode)
    assert partial.children[1].text == "Updated"


def test_null_renderer_layout_snapshots() -> None:
    """Headless NullRenderer records exact layout rect snapshots including 9-slice Panel."""
    backend = NullRenderer()
    btn1 = ButtonNode("A", width=80.0, height=30.0)
    btn2 = ButtonNode("B", width=80.0, height=30.0)
    panel = Panel(
        HBox([btn1, Spacer(flex=1.0), btn2], gap=0.0),
        frame="ui/frame",
        frame_insets=EdgeInsets.all(8.0),
        padding=EdgeInsets.all(10.0),
    )
    panel.layout(Rect(20.0, 10.0, 300.0, 50.0))
    assert btn1.rect == Rect(30.0, 20.0, 80.0, 30.0)
    assert btn2.rect == Rect(230.0, 20.0, 80.0, 30.0)

    panel.draw(backend)
    assert backend.ui_calls[0]["kind"] == "frame"
    assert (
        backend.ui_calls[0]["x"],
        backend.ui_calls[0]["y"],
        backend.ui_calls[0]["width"],
        backend.ui_calls[0]["height"],
    ) == (20.0, 10.0, 300.0, 50.0)


# ── Phase 2: Durable Focus, Spatial Nav, ScrollAdjustment & Locked Choices ───


def test_durable_focus_id_and_default_fallback() -> None:
    """Focus restores by semantic focus_id across rebuilds and falls back to default=True."""

    class DynamicScreen(Screen):
        def __init__(self, show_middle: bool = True) -> None:
            self.show_middle = show_middle
            super().__init__("dyn")
            self.rebuild_layout()

        def rebuild_layout(self) -> None:
            nodes = [
                ButtonNode("Home", focus_id="home", focus_group="nav", default=True, height=40.0),
            ]
            if self.show_middle:
                nodes.append(
                    ButtonNode("Middle", focus_id="mid", focus_group="nav", height=40.0)
                )
            nodes.append(ButtonNode("End", focus_id="end", focus_group="nav", height=40.0))
            self._set_root(VBox(nodes, gap=10.0))

    scr = DynamicScreen(show_middle=True)
    # default=True focuses 'home' initially
    assert scr.buttons[0].focused is True
    assert scr._focused_id == "home"

    # Move focus to 'end', then remove 'mid' -> 'end' moves index 2 -> 1 yet keeps focus!
    scr._focus_node(scr.buttons[2])
    assert scr._focused_id == "end"
    scr.show_middle = False
    scr.set_viewport(1920, 1080)
    assert len(scr.buttons) == 2
    assert scr.buttons[1].focus_id == "end"
    assert scr.buttons[1].focused is True

    # Focus 'mid', then remove 'mid' -> falls back to default=True ('home')
    scr.show_middle = True
    scr.rebuild_layout()
    scr._focus_node(scr.buttons[1])
    assert scr._focused_id == "mid"
    scr.show_middle = False
    scr.rebuild_layout()
    assert scr.buttons[0].focus_id == "home"
    assert scr.buttons[0].focused is True


def test_spatial_directional_nav_and_unified_hover() -> None:
    """Spatial nav uses crossrange penalty=1024; hover and keyboard focus stay unified."""
    scr = Screen("grid_nav")
    buttons = [
        ButtonNode(f"G{i}", focus_id=f"g{i}", width=100.0, height=40.0) for i in range(4)
    ]
    scr.root_node = GridBox(buttons, columns=2, gap_x=20.0, gap_y=20.0, row_height=40.0)
    scr.root_node.layout(Rect(0.0, 0.0, 220.0, 100.0))
    assert scr.focus_crossrange_penalty == 1024.0

    # Focus G0 (top-left)
    scr._focus_node(buttons[0])
    assert scr.focus_right() is True
    assert buttons[1].focused is True
    assert scr.focus_down() is True
    assert buttons[3].focused is True
    assert scr.focus_left() is True
    assert buttons[2].focused is True
    assert scr.focus_up() is True
    assert buttons[0].focused is True

    # Left at leftmost edge returns False cleanly
    assert scr.focus_left() is False

    # Hovering G1 focuses G1 and marks hovered; keyboard down clears G1.hovered
    scr.handle_mouse_move(buttons[1].rect.x + 10.0, buttons[1].rect.y + 10.0)
    assert buttons[1].hovered is True
    assert buttons[1].focused is True
    scr.handle_key("down")
    assert buttons[1].hovered is False
    assert buttons[1].focused is False
    assert buttons[3].focused is True


def test_scroll_adjustment_persists_across_history_rebuild() -> None:
    """ScrollAdjustment keeps scroll position across transient ScrollContainer rebuilds."""
    backlog = Backlog()
    for i in range(25):
        backlog.add("Alice", f"Line {i}")

    class DummySession:
        def __init__(self, bl: Backlog) -> None:
            self.backlog = bl
            self.overlay = None

    hist = HistoryScreen(viewport_width=1280, viewport_height=720)
    hist.on_enter(DummySession(backlog))
    assert hist.max_scroll > 0.0
    hist.scroll_up()
    hist.scroll_up()
    saved_val = hist.scroll_offset
    assert 0.0 < saved_val < hist.max_scroll

    # Rebuild at same viewport or slightly different width preserves scroll_adjustment
    hist.rebuild_layout()
    assert hist.scroll_offset == pytest.approx(saved_val)

    # Standalone ScrollAdjustment survives transient ScrollContainer replacement
    adj = ScrollAdjustment(value=30.0, step_increment=25.0)
    sc1 = ScrollContainer(VBox([LabelNode(f"Item {i}", height=40.0) for i in range(10)], gap=0.0), adjustment=adj)
    sc1.layout(Rect(0.0, 0.0, 200.0, 100.0))
    assert sc1.scroll_offset == 30.0
    sc2 = ScrollContainer(VBox([LabelNode(f"Item {i}", height=40.0) for i in range(10)], gap=0.0), adjustment=adj)
    sc2.layout(Rect(0.0, 0.0, 200.0, 100.0))
    assert sc2.scroll_offset == 30.0

    # Built-in screens restore focus by focus_id across set_viewport
    title = TitleScreen()
    title._focus_node(title.buttons[2])
    assert title.buttons[2].focus_id == "preferences"
    title.set_viewport(1920, 1080)
    assert title.buttons[2].focused is True

    prefs = PreferencesScreen()
    prefs._focus_node(prefs.buttons[-1])
    prefs.set_viewport(1600, 900)
    assert prefs.buttons[-1].focused is True


def test_locked_and_roll_forward_choice_prompt_rendering() -> None:
    """ChoiceMenu renders ChoicePromptEvent.locked and roll_forward_index states."""
    opts = (
        ChoiceOption(0, "Option A", "a", enabled=True),
        ChoiceOption(1, "Option B", "b", enabled=True),
        ChoiceOption(2, "Option C", "c", enabled=False),
    )
    prompt = ChoicePromptEvent(
        options=opts, line_number=10, locked=True, roll_forward_index=1
    )
    overlay = UIOverlay(1280, 720)
    backend = NullRenderer()
    overlay.draw(backend, UIState(speaker="Alice", text="Choose"), choice_prompt=prompt)

    # Locked menu rejects all hits
    rects = overlay.choice_menu.layout()
    for bx, by, bw, bh in rects:
        assert overlay.hit_test_choice(bx + bw / 2, by + bh / 2) is None

    # Option 1 (roll_forward_index) rendered with roll_forward style & accent bar;
    # Option 0 rendered with disabled/insensitive style.
    text_calls = [c for c in backend.ui_calls if c["kind"] == "text" and "Option" in c["text"]]
    style = ChoiceMenuStyle()
    assert text_calls[0]["color"] == style.disabled_text_color.to_hex()
    assert text_calls[1]["color"] == style.roll_forward_text_color.to_hex()
    assert "[Locked]" in text_calls[2]["text"]
    rect_calls = [c for c in backend.ui_calls if c["kind"] == "rect"]
    assert any(c["color"] == style.accent_bar_color.to_hex() for c in rect_calls)


# ── Phase 3: CJK / Kinsoku Shori Text Wrapping ───────────────────────────────


def _cjk_measure(text: str, font_size: int = 20, **_kw: Any) -> tuple[float, float]:
    width = sum(float(font_size) if ord(ch) > 127 else float(font_size) * 0.5 for ch in text)
    return (width, float(font_size) * 1.2)


def test_cjk_kinsoku_no_begin_no_end_no_split_and_hanging() -> None:
    """UAX #14 + JIS X 4051 enforces No-Begin, No-End, No-Split, push-out, and hanging."""
    # No-Begin push-out (Oidashi): 4 chars fit in 80px at font_size=20.
    # "あいうえお。" -> "お。" cannot split, so "お。" pushes out to line 2!
    lines = wrap_text("あいうえお。かき", 80.0, _cjk_measure, font_size=20)
    assert [l[0] for l in lines] == ["あいうえ", "お。かき"]
    assert all(_cjk_measure(l[0], font_size=20)[0] <= 80.0 for l in lines)

    # Hanging punctuation (Burasage): when enabled, "。" hangs past 80px on line 1
    lines_hang = wrap_text(
        "あいうえお。かき", 100.0, _cjk_measure, font_size=20, hanging_punctuation=True
    )
    assert [l[0] for l in lines_hang] == ["あいうえお。", "かき"]

    # Small kana (No-Begin) stays attached to preceding char
    lines_kana = wrap_text("あいうょえ", 60.0, _cjk_measure, font_size=20)
    assert not lines_kana[1][0].startswith("ょ")

    # No-End opening bracket ("「") moves with following char to next line
    lines_open = wrap_text("あいう「えお", 80.0, _cjk_measure, font_size=20)
    assert not lines_open[0][0].endswith("「")
    assert lines_open[1][0].startswith("「")

    # No-Split sequences ("……" and "──") never split across lines
    lines_ns = wrap_text("あいう……え──か", 80.0, _cjk_measure, font_size=20)
    assert all("……" in l[0] or "…" not in l[0] for l in lines_ns)
    assert all("──" in l[0] or "─" not in l[0] for l in lines_ns)
    assert can_break_between("…", "…") is False
    assert can_break_between("─", "─") is False

    # CJK–Latin boundary break & spacing
    assert count_cjk_latin_boundaries("日本語ABC混合") == 2
    lines_mix = wrap_text("日本語ABC混合", 80.0, _cjk_measure, font_size=20)
    assert len(lines_mix) >= 2
    lines_spaced = wrap_text(
        "日本語A", 70.0, _cjk_measure, font_size=20, cjk_latin_spacing=True
    )
    # "日本語A" = 70px raw + 5px boundary spacing = 75px > 70px -> wraps before A
    assert [l[0] for l in lines_spaced] == ["日本語", "A"]

    # wrap_formatted_text also respects Kinsoku
    fmt = parse_text_tags("あいうえ{b}お。{/b}かき")
    fmt_lines = wrap_formatted_text(fmt, 80.0, _cjk_measure, font_size=20)
    assert [l[0] for l in fmt_lines] == ["あいうえ", "お。かき"]


# ── Phase 4: Pyglet 2.x HiDPI Dual-Projection, Retained Batching, 9-Slice ────


def test_nine_slice_patch_math_and_oversample() -> None:
    """compute_nine_slice_patches scales corners by oversample and clamps when undersized."""
    patches = compute_nine_slice_patches(
        10.0, 20.0, 100.0, 60.0, 64.0, 64.0, 16.0, 16.0, 16.0, 16.0, oversample=2.0
    )
    assert len(patches) == 9
    # Top-left corner: src 16x16 at (0,0) -> dst 8x8 at (10, 20)
    assert patches[0] == (0.0, 0.0, 16.0, 16.0, 10.0, 20.0, 8.0, 8.0)
    # Center patch: dst width = 100 - 16 = 84, height = 60 - 16 = 44
    assert patches[4] == (16.0, 16.0, 32.0, 32.0, 18.0, 28.0, 84.0, 44.0)


@pytest.mark.gl
def test_pyglet_hidpi_dual_projection_retained_batch_and_9slice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify dpi_scaling, dual projections, screen_to_stage, 9-slice, and HiDPI text."""
    pyglet = pytest.importorskip("pyglet")
    from eager.backends.renderers.pyglet import LayerGroup, PygletRenderer
    from eager.ui.pyglet_player import (
        PygletPlayer,
        compute_stage_projection,
        get_platform_ui_scale,
    )

    assert pyglet.options.dpi_scaling == "platform"
    assert pyglet.options.text_antialiasing is True

    # Platform UI scale helper under Linux GDK_SCALE
    if sys.platform.startswith("linux"):
        monkeypatch.setenv("GDK_SCALE", "2")
        assert get_platform_ui_scale(None) == 2.0
        monkeypatch.delenv("GDK_SCALE", raising=False)

    # Projection computation for LETTERBOX / STRETCH / CROP
    sv_lb, _, b_lb = compute_stage_projection(1920, 1080, 1600, 720, ScaleMode.LETTERBOX)
    assert sv_lb == (160, 0, 1280, 720)
    assert b_lb == (0.0, 1920.0, 0.0, 1080.0)

    sv_st, _, _ = compute_stage_projection(1920, 1080, 1600, 720, ScaleMode.STRETCH)
    assert sv_st == (0, 0, 1600, 720)

    sv_cr, _, b_cr = compute_stage_projection(1920, 1080, 1280, 1080, ScaleMode.CROP)
    assert sv_cr == (0, 0, 1280, 1080)
    assert b_cr[0] > 0.0 and b_cr[1] < 1920.0

    # PygletPlayer on_resize returns EVENT_HANDLED and dual-pass on_draw works
    graph = parse_graph("## Start --- start\n~ bg tavern with cut\nAlice: Hello!\n")
    session = GameSession(graph, save_dir=tmp_path)
    player = PygletPlayer(session=session, width=1280, height=720, visible=False)
    try:
        res = player.on_resize(1600, 720)
        assert res is pyglet.event.EVENT_HANDLED
        assert player.stage_viewport == (160, 0, 1280, 720)
        assert player.logical_size == (1600, 720)
        player.on_draw()

        # Logical mouse coords -> virtual stage coords (with simulated 2x Retina pixel ratio)
        monkeypatch.setattr(player, "get_pixel_ratio", lambda: 2.0)
        player.on_resize(800, 450)
        assert player.framebuffer_size == (1600, 900)
        sx_mid, sy_mid = player.screen_to_stage(400.0, 225.0)
        assert sx_mid == pytest.approx(960.0)
        assert sy_mid == pytest.approx(540.0)
    finally:
        player.close()

    # Retained LayerGroup equality & visibility, Label DPI guard, 9-slice, and oversample
    g1 = LayerGroup(order=5, name="ui")
    g2 = LayerGroup(order=5, name="ui")
    g3 = LayerGroup(order=6, name="ui")
    assert g1 == g2 and hash(g1) == hash(g2)
    assert g1 != g3

    win = pyglet.window.Window(width=640, height=360, visible=False)
    try:
        renderer = PygletRenderer(width=640, height=360, window=win)
        renderer.asset_resolver.register_asset_metadata("ui/panel@2x", oversample=2.0)
        assert renderer.asset_resolver.get_oversample("ui/panel@2x") == 2.0
        assert renderer.asset_resolver.get_oversample("chars/hero@3x") == 3.0

        renderer.pixel_ratio = 2.0
        renderer.begin_frame()
        renderer.draw_text(10.2, 20.3, "Crisp HiDPI", font_size=16)
        renderer.draw_frame(Frame("ui/panel@2x", 10.0, 10.0, 120.0, 60.0, left=8, right=8, top=8, bottom=8))
        renderer.flush_ui()

        assert len(renderer._label_pool) == 1
        lbl = renderer._label_pool[0]
        assert lbl.dpi == 192
        # Snapped physical coord = round(10.2 * 2) / 2 * 2 = 20.0
        assert lbl.x == pytest.approx(20.0)
        assert len(renderer._frame_pool) == 1

        # Next frame with same ratio does NOT reassign label.dpi and reuses retained frame vertex list
        vlist_first = renderer._frame_pool[0][0]
        renderer.begin_frame()
        renderer.draw_text(10.2, 20.3, "Crisp HiDPI", font_size=16)
        renderer.draw_frame(Frame("ui/panel@2x", 20.0, 20.0, 140.0, 80.0, left=8, right=8, top=8, bottom=8))
        renderer.flush_ui()
        assert renderer._frame_pool[0][0] is vlist_first

        # Group.visible subtree toggling
        renderer.set_ui_visible(False)
        assert renderer._ui_root_group.visible is False
        renderer.set_stage_visible(False)
        assert renderer._stage_root_group.visible is False
    finally:
        win.close()
