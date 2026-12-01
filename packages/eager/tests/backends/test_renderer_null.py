"""Tests for the headless NullRenderer render backend."""

from __future__ import annotations

import pytest

from eager.backends.renderers.null import NullRenderer
from eager.backends.types import RenderItem
from eager.core.types import BLACK, RED, WHITE
from eager.stage import StageCompositor


def _build_compositor() -> StageCompositor:
    comp = StageCompositor(1920, 1080, ground_y=1000.0)
    comp.set_background("bg/courtyard", transition="cut")
    comp.show_character("alice", "happy", position="left", transition="cut")
    comp.show_character("bob", "thinking", position="right", transition="fade", duration=0.4)
    return comp


def test_nullrenderer_records_render_list() -> None:
    comp = _build_compositor()
    comp.update(0.1)

    backend = NullRenderer()
    backend.render_compositor(comp, 1280, 720)

    assert backend.frame_count == 1
    assert len(backend.last_frame) == len(comp.render_list())
    # The recorded items should match the compositor's render list exactly.
    assert all(isinstance(item, RenderItem) for item in backend.last_frame)
    assert backend.last_frame[0].asset_id == "bg/courtyard"
    assert backend.last_frame[0].layer == "background"


def test_nullrenderer_copies_not_aliases_items() -> None:
    """Recorded frames must not be mutated or aliased by subsequent renders or compositor clears."""
    comp = _build_compositor()
    backend = NullRenderer()
    backend.render_compositor(comp, 1280, 720)

    first_frame = backend.last_frame
    assert len(first_frame) == 2
    assert [item.asset_id for item in first_frame] == ["bg/courtyard", "alice/happy"]

    # Hide everything and render again — the previously captured frame must remain intact.
    comp.clear()
    backend.render_compositor(comp, 1280, 720)

    assert backend.frame_count == 2
    assert len(backend.last_frame) == 0
    assert first_frame is not backend.last_frame
    assert [item.asset_id for item in first_frame] == ["bg/courtyard", "alice/happy"]


def test_nullrenderer_frame_count_increments() -> None:
    comp = _build_compositor()
    backend = NullRenderer()

    assert backend.frame_count == 0

    for _ in range(5):
        backend.render_compositor(comp, 1280, 720)

    assert backend.frame_count == 5


def test_nullrenderer_begin_end_manual_cycle() -> None:
    comp = _build_compositor()
    backend = NullRenderer()

    backend.begin_frame()
    assert backend.clear_color == BLACK
    backend.clear(RED)
    assert backend.clear_color == RED

    items = comp.render_list()
    for item in items:
        backend.draw_item(item)
    assert len(backend._frame_buffer) == len(items)

    backend.end_frame()
    assert backend.frame_count == 1
    assert len(backend.last_frame) == len(items)
    assert backend.last_frame[0].asset_id == "bg/courtyard"


def test_nullrenderer_draw_item_outside_frame_raises() -> None:
    comp = _build_compositor()
    backend = NullRenderer()
    item = comp.render_list()[0]

    with pytest.raises(RuntimeError, match="outside of begin_frame"):
        backend.draw_item(item)


def test_nullrenderer_begin_without_end_raises() -> None:
    backend = NullRenderer()
    backend.begin_frame()
    with pytest.raises(RuntimeError, match="without matching end_frame"):
        backend.begin_frame()


def test_nullrenderer_end_without_begin_raises() -> None:
    backend = NullRenderer()
    with pytest.raises(RuntimeError, match="without matching begin_frame"):
        backend.end_frame()


def test_nullrenderer_does_not_advance_compositor() -> None:
    """Render_compositor must NOT call compositor.update()."""
    comp = _build_compositor()
    # bob is mid-fade at opacity 0.0 (no update yet), so it is invisible and
    # excluded from the render list. Alice (cut) and bg are opaque.
    rl = comp.render_list()
    assert all(item.asset_id != "bob/thinking" for item in rl)
    alice_opacity = next((item.opacity for item in rl if item.asset_id == "alice/happy"), 1.0)
    assert alice_opacity == pytest.approx(1.0)

    backend = NullRenderer()
    backend.render_compositor(comp, 1280, 720)

    # Still no update happened — alice opacity unchanged, bob still invisible.
    assert all(item.asset_id != "bob/thinking" for item in comp.render_list())


def test_null_renderer_records_rect_primitives() -> None:
    backend = NullRenderer()
    backend.draw_rect(10, 20, 30, 40, RED, border_color=WHITE, border_width=2)

    call = backend.ui_calls[0]
    assert call["kind"] == "rect"
    assert call["x"] == 10
    assert call["height"] == 40
    assert call["border_width"] == 2


def test_null_renderer_measure_text_grows_with_length() -> None:
    backend = NullRenderer()
    short = backend.measure_text("hi", font_size=14)
    long = backend.measure_text("hi there friend", font_size=14)

    assert long[0] > short[0]
    assert short[1] > 0
