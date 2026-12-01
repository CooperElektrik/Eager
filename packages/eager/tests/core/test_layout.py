"""Unit tests for eager.core.layout: easing, Timeline, LayoutResolver, and viewports."""

from __future__ import annotations

import pytest

from eager.core.layout import (
    EASING_MAP,
    LayoutResolver,
    Timeline,
    ease_in_cubic,
    ease_in_out_quad,
    ease_in_quad,
    ease_out_cubic,
    ease_out_quad,
    get_easing,
    linear,
)
from eager.core.types import ScaleMode, Vec2


def test_easing_boundaries_and_values() -> None:
    for name, func in EASING_MAP.items():
        val_0 = func(0.0)
        val_1 = func(1.0)
        assert val_0 == pytest.approx(0.0, abs=1e-5), f"{name}(0.0) should be 0.0, got {val_0}"
        assert val_1 == pytest.approx(1.0, abs=1e-5), f"{name}(1.0) should be 1.0, got {val_1}"

    assert linear(0.5) == 0.5
    assert ease_in_quad(0.5) == 0.25
    assert ease_out_quad(0.5) == 0.75
    assert ease_in_cubic(0.5) == 0.125


def test_get_easing() -> None:
    assert get_easing(None) == linear
    assert get_easing("linear") == linear
    assert get_easing("ease-in-quad") == ease_in_quad
    assert get_easing(linear) == linear

    with pytest.raises(ValueError):
        get_easing("unknown_easing")


def test_easing_monotonic_progress() -> None:
    for func in [ease_in_quad, ease_out_quad, ease_in_out_quad, ease_in_cubic, ease_out_cubic]:
        prev = -1.0
        for step in range(11):
            t = step / 10.0
            val = func(t)
            assert val >= prev - 1e-6
            prev = val


def test_timeline_add_and_update() -> None:
    tl = Timeline()
    target = {"x": 0.0}
    tl.add_tween(target, "x", 100.0, 1.0, easing=ease_out_quad)
    assert tl.active_count == 1

    tl.update(0.5)
    assert target["x"] > 50.0  # Ease out should be past halfway
    assert tl.active_count == 1

    tl.update(0.6)
    assert target["x"] == 100.0
    assert tl.active_count == 0


def test_timeline_vec2_lerp() -> None:
    tl = Timeline()
    target = {"pos": Vec2(0.0, 0.0)}
    tl.add_tween(target, "pos", Vec2(10.0, 20.0), 1.0)
    tl.update(0.5)
    assert target["pos"] == Vec2(5.0, 10.0)
    tl.finish_all()
    assert target["pos"] == Vec2(10.0, 20.0)


def test_layout_resolve_named_positions() -> None:
    layout = LayoutResolver(virtual_width=1920, virtual_height=1080, ground_y=1000.0)

    assert layout.resolve_position("center") == Vec2(960.0, 1000.0)
    assert layout.resolve_position("left") == Vec2(480.0, 1000.0)
    assert layout.resolve_position("right") == Vec2(1440.0, 1000.0)
    assert layout.resolve_position("top_left") == Vec2(0.0, 0.0)
    assert layout.resolve_position("bottom_right") == Vec2(1920.0, 1080.0)


def test_layout_custom_positions() -> None:
    layout = LayoutResolver(virtual_width=1000, virtual_height=500)
    layout.register_position("podium", Vec2(350.0, 400.0))
    assert layout.resolve_position("podium") == Vec2(350.0, 400.0)

    layout.register_position("one_third", lambda w, h: Vec2(w / 3.0, h / 2.0))
    assert layout.resolve_position("one_third") == Vec2(1000.0 / 3.0, 250.0)


def test_layout_explicit_and_tuple_positions() -> None:
    layout = LayoutResolver()
    assert layout.resolve_position(Vec2(123.0, 456.0)) == Vec2(123.0, 456.0)
    assert layout.resolve_position((789.0, 101.0)) == Vec2(789.0, 101.0)
    assert layout.resolve_position("500, 600") == Vec2(500.0, 600.0)


def test_viewport_letterbox_transform() -> None:
    layout = LayoutResolver(virtual_width=1920, virtual_height=1080)
    vp = layout.compute_viewport(2560, 1080, ScaleMode.LETTERBOX)
    assert vp.scale_x == pytest.approx(1.0)
    assert vp.scale_y == pytest.approx(1.0)
    assert vp.offset_x == pytest.approx((2560 - 1920) / 2.0)
    assert vp.offset_y == pytest.approx(0.0)

    virtual_pt = Vec2(0.0, 0.0)
    screen_pt = vp.virtual_to_screen(virtual_pt)
    assert screen_pt.x == pytest.approx(320.0)
    assert screen_pt.y == pytest.approx(0.0)

    restored = vp.screen_to_virtual(screen_pt)
    assert restored.x == pytest.approx(0.0)
    assert restored.y == pytest.approx(0.0)


def test_viewport_stretch_transform() -> None:
    layout = LayoutResolver(virtual_width=1920, virtual_height=1080)
    vp = layout.compute_viewport(960, 540, ScaleMode.STRETCH)
    assert vp.scale_x == pytest.approx(0.5)
    assert vp.scale_y == pytest.approx(0.5)
    assert vp.offset_x == 0.0
    assert vp.offset_y == 0.0
