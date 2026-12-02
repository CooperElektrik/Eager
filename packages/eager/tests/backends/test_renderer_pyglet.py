from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest

pytest.importorskip("pyglet")

from pyglet.window import Window

from eager.backends.renderers.pyglet import PygletAssetResolver, PygletRenderer
from eager.backends.types import RenderItem
from eager.core.layout import LayoutResolver
from eager.core.types import Anchor, Color, ScaleMode
from eager.stage import StageCompositor


@pytest.fixture
def invisible_window() -> Iterator[Window]:
    """Fixture providing an invisible Pyglet window for headless test execution."""
    win = Window(width=1280, height=720, visible=False)
    yield win
    try:
        win.close()
    except Exception:  # noqa: BLE001, S110
        pass


def test_pyglet_asset_resolver_placeholders() -> None:
    resolver = PygletAssetResolver(asset_dir=None)

    # 1. Background fallback
    bg_tex = resolver.get_texture("bg/castle_gate")
    assert bg_tex is not None
    assert bg_tex.width == 400
    assert bg_tex.height == 800

    # Cache should return exact same instance
    assert resolver.get_texture("bg/castle_gate") is bg_tex

    # 2. Character fallback
    char_tex = resolver.get_texture("alice/cheerful", default_width=400, default_height=800)
    assert char_tex is not None
    assert char_tex.width == 400
    assert char_tex.height == 800
    assert resolver.get_texture("alice/cheerful") is char_tex

    # Different asset_id should yield different texture
    guard_tex = resolver.get_texture("guard/stern")
    assert guard_tex is not char_tex


def test_pyglet_renderer_draw_items(invisible_window: Window) -> None:
    renderer = PygletRenderer(scale_mode=ScaleMode.LETTERBOX, window=invisible_window)

    compositor = StageCompositor(1920, 1080)
    compositor.set_background("bg/castle", duration=0.0)
    compositor.show_character("alice", "happy", position="left", duration=0.0)
    compositor.show_character("bob", "serious", position="right", duration=0.0, flip_h=True)

    # Render compositor frame to invisible window (1280x720)
    renderer.render_compositor(compositor, invisible_window.width, invisible_window.height)

    # Verify that sprites were created and rendered
    assert renderer._sprite_cursor == 3
    bg_sprite, alice_sprite, bob_sprite = renderer._pooled_stage_sprites[: renderer._sprite_cursor]

    # Background scales to 1280x720 window
    assert pytest.approx(bg_sprite.scale_x, 0.01) == 1280 / 1920
    assert pytest.approx(bg_sprite.scale_y, 0.01) == 720 / 1080
    assert bg_sprite.x == 0.0
    assert bg_sprite.y == 720.0

    # Alice (character on left: x=480 in 1920 space -> 320 in 1280 space)
    assert pytest.approx(alice_sprite.scale_x, 0.01) == 1280 / 1920
    assert pytest.approx(alice_sprite.scale_y, 0.01) == 720 / 1080
    assert pytest.approx(alice_sprite.x, 0.1) == 320.0
    assert pytest.approx(alice_sprite.y, 0.1) == 0.0

    # Bob (character on right: x=1440 in 1920 space -> 960 in 1280 space)
    assert pytest.approx(bob_sprite.scale_x, 0.01) == -(1280 / 1920)
    assert pytest.approx(bob_sprite.scale_y, 0.01) == 720 / 1080
    assert pytest.approx(bob_sprite.x, 0.1) == 960.0
    assert pytest.approx(bob_sprite.y, 0.1) == 0.0


def test_pyglet_renderer_draw_item_properties(invisible_window: Window) -> None:
    renderer = PygletRenderer(scale_mode=ScaleMode.STRETCH, window=invisible_window)
    layout = LayoutResolver(1920, 1080)
    renderer._current_transform = layout.compute_viewport_transform(
        invisible_window.width,
        invisible_window.height,
        mode=ScaleMode.STRETCH,
    )

    renderer.begin_frame()

    item = RenderItem(
        asset_id="alice/happy",
        x=960.0,
        y=1080.0,
        opacity=0.75,
        scale_x=1.2,
        scale_y=1.2,
        rotation=15.0,
        anchor=Anchor.BOTTOM_CENTER,
        tint=Color(1.0, 0.5, 0.5, 1.0),
        flip_h=True,
        flip_v=False,
        layer="characters",
        z_order=100,
    )

    renderer.draw_item(item)
    assert renderer._sprite_cursor == 1
    sprite = renderer._pooled_stage_sprites[: renderer._sprite_cursor][0]

    # Verify opacity calculation (0.75 * 255 = ~191)
    assert sprite.opacity == round(0.75 * 255)
    # Verify color tint
    assert sprite.color[:3] == (255, 128, 128)
    # Verify horizontal flip results in negative scale_x
    assert sprite.scale_x < 0
    # Verify rotation applied
    assert sprite.rotation == 15.0
    # Verify accurate position and dimension
    assert pytest.approx(sprite.x, 0.1) == 640.0
    assert pytest.approx(sprite.y, 0.1) == 0.0
    assert pytest.approx(sprite.scale_x, 0.01) == -1.2 * (1280 / 1920)
    assert pytest.approx(sprite.scale_y, 0.01) == 1.2 * (720 / 1080)

    renderer.end_frame()


def test_pyglet_renderer_anchors_and_rotation(invisible_window: Window) -> None:
    """Verify that items with various anchors and rotation are correctly transformed."""
    renderer = PygletRenderer(scale_mode=ScaleMode.LETTERBOX, window=invisible_window)
    layout = LayoutResolver(1920, 1080)
    renderer._current_transform = layout.compute_viewport_transform(
        invisible_window.width,
        invisible_window.height,
        mode=ScaleMode.LETTERBOX,
    )

    renderer.begin_frame()

    # 1. Center-anchored element at screen center
    center_item = RenderItem(
        asset_id="alice/happy",
        x=960.0,
        y=540.0,
        opacity=1.0,
        scale_x=1.0,
        scale_y=1.0,
        rotation=45.0,
        anchor=Anchor.CENTER,
        tint=Color(1.0, 1.0, 1.0, 1.0),
        flip_h=False,
        flip_v=False,
        layer="characters",
        z_order=10,
    )
    renderer.draw_item(center_item)
    assert renderer._sprite_cursor == 1
    sp = renderer._pooled_stage_sprites[: renderer._sprite_cursor][0]
    # Anchor point in 1280x720 window: (640, 360)
    assert pytest.approx(sp.x, 0.1) == 640.0
    assert pytest.approx(sp.y, 0.1) == 360.0
    assert sp.rotation == 45.0

    # 2. Top-left anchored element
    tl_item = RenderItem(
        asset_id="alice/happy",
        x=100.0,
        y=100.0,
        opacity=1.0,
        scale_x=1.0,
        scale_y=1.0,
        rotation=0.0,
        anchor=Anchor.TOP_LEFT,
        tint=Color(1.0, 1.0, 1.0, 1.0),
        flip_h=False,
        flip_v=False,
        layer="characters",
        z_order=20,
    )
    renderer.draw_item(tl_item)
    assert renderer._sprite_cursor == 2
    sp_tl = renderer._pooled_stage_sprites[: renderer._sprite_cursor][1]
    # Screen coord: (100 * 2/3, 100 * 2/3) = (66.67, 66.67). Pyglet Y: 720 - 66.67 = 653.33
    assert pytest.approx(sp_tl.x, 0.1) == 100.0 * (1280 / 1920)
    assert pytest.approx(sp_tl.y, 0.1) == 720.0 - (100.0 * (720 / 1080))

    renderer.end_frame()


def test_pyglet_renderer_size_repr_and_primitives(invisible_window: Window) -> None:
    """Verify PygletRenderer constructor dimensions, len/repr, and drawing primitives."""
    # Custom dimensions without window
    r_custom = PygletRenderer(width=1280, height=720)
    assert r_custom.width == 1280
    assert r_custom.height == 720
    assert len(r_custom) == 0
    assert "PygletRenderer(width=1280, height=720" in repr(r_custom)

    # Attached to window
    r_win = PygletRenderer(window=invisible_window)
    assert r_win.width == invisible_window.width
    assert r_win.height == invisible_window.height

    # Test drawing primitives (draw_rect, draw_text, draw_image)
    r_win.begin_frame()
    r_win.draw_rect(
        10, 10, 100, 50, Color(1, 0, 0, 1), border_color=Color(0, 1, 0, 1), border_width=2.0
    )
    r_win.draw_text(30, 30, "Hello Pyglet", font_size=16, color=Color(1, 1, 1, 1))
    r_win.draw_image("bg/castle", 0, 0, 200, 100)
    r_win.end_frame()

    w, h = r_win.measure_text("Hello Pyglet", font_size=16)
    assert w > 0
    assert h > 0

    # Verify asset resolver get_image alias
    assert r_win.asset_resolver.get_image("bg/castle", 200, 100) is not None


def test_pyglet_stage_sprite_pooling(invisible_window: Window) -> None:
    """Verify stage sprites are pooled, reused across frames, and hidden when unused."""
    renderer = PygletRenderer(scale_mode=ScaleMode.LETTERBOX, window=invisible_window)
    compositor = StageCompositor(1920, 1080)
    compositor.set_background("bg/castle", duration=0.0)
    compositor.show_character("alice", "happy", position="left", duration=0.0)

    # Frame 1: 2 items
    renderer.render_compositor(compositor, invisible_window.width, invisible_window.height)
    assert renderer._sprite_cursor == 2
    assert len(renderer._pooled_stage_sprites) == 2
    bg_sp1, alice_sp1 = renderer._pooled_stage_sprites[: renderer._sprite_cursor]
    assert bg_sp1.visible is True
    assert alice_sp1.visible is True

    # Frame 2: Same 2 items should reuse the exact same Sprite instances
    renderer.render_compositor(compositor, invisible_window.width, invisible_window.height)
    assert renderer._sprite_cursor == 2
    assert renderer._pooled_stage_sprites[: renderer._sprite_cursor][0] is bg_sp1
    assert renderer._pooled_stage_sprites[: renderer._sprite_cursor][1] is alice_sp1

    # Frame 3: Add a 3rd character
    compositor.show_character("bob", "serious", position="right", duration=0.0)
    renderer.render_compositor(compositor, invisible_window.width, invisible_window.height)
    assert renderer._sprite_cursor == 3
    assert len(renderer._pooled_stage_sprites) == 3
    assert renderer._pooled_stage_sprites[: renderer._sprite_cursor][0] is bg_sp1
    assert renderer._pooled_stage_sprites[: renderer._sprite_cursor][1] is alice_sp1

    # Frame 4: Hide both characters -> only background remains
    compositor.hide_character("alice", duration=0.0)
    compositor.hide_character("bob", duration=0.0)
    renderer.render_compositor(compositor, invisible_window.width, invisible_window.height)
    assert renderer._sprite_cursor == 1
    assert renderer._pooled_stage_sprites[: renderer._sprite_cursor][0] is bg_sp1
    # Unused pooled sprites should be hidden (visible=False)
    assert len(renderer._pooled_stage_sprites) == 3
    assert renderer._pooled_stage_sprites[1].visible is False
    assert renderer._pooled_stage_sprites[2].visible is False


def test_pyglet_ui_pooling_and_batching(invisible_window: Window) -> None:
    """Verify UI rectangles, boxes, gradient rects, labels, and sprites are pooled and batched."""
    renderer = PygletRenderer(scale_mode=ScaleMode.LETTERBOX, window=invisible_window)

    # Pass 1: Draw UI primitives
    renderer.begin_frame()
    renderer.draw_rect(
        10, 10, 200, 50, Color(0.1, 0.2, 0.3, 1.0), border_color=Color(1, 1, 1, 1), border_width=2.0
    )
    renderer.draw_gradient_rect(0, 0, 300, 80, Color(0.2, 0.2, 0.2, 1.0), Color(0.8, 0.8, 0.8, 1.0))
    renderer.draw_text(20, 20, "Test Line 1", font_size=16)
    renderer.draw_image("bg/castle", 0, 0, 100, 50)
    renderer.flush_ui()

    assert len(renderer._rect_pool) == 1
    assert len(renderer._box_pool) == 1  # 1 from border
    assert len(renderer._grad_pool) == 1
    assert len(renderer._label_pool) == 1
    assert len(renderer._ui_sprite_pool) == 1

    rect_inst = renderer._rect_pool[0]
    label_inst = renderer._label_pool[0]
    grad_inst = renderer._grad_pool[0][0]

    # Pass 2: Re-render UI primitives -> should reuse pooled instances
    renderer.begin_frame()
    renderer.draw_rect(
        10, 10, 200, 50, Color(0.1, 0.2, 0.3, 1.0), border_color=Color(1, 1, 1, 1), border_width=2.0
    )
    renderer.draw_gradient_rect(0, 0, 300, 80, Color(0.2, 0.2, 0.2, 1.0), Color(0.8, 0.8, 0.8, 1.0))
    renderer.draw_text(20, 20, "Test Line 1", font_size=16)
    renderer.draw_image("bg/castle", 0, 0, 100, 50)
    renderer.flush_ui()

    assert renderer._rect_pool[0] is rect_inst
    assert renderer._label_pool[0] is label_inst
    assert renderer._grad_pool[0][0] is grad_inst

    # Pass 3: Draw empty frame -> pooled UI elements should be hidden
    renderer.begin_frame()
    renderer.flush_ui()
    assert rect_inst.visible is False
    assert label_inst.visible is False
    assert grad_inst.visible is False


def test_pyglet_measure_text_caching(invisible_window: Window) -> None:
    """Verify that measure_text uses the LRU cache and avoids recalculations."""
    renderer = PygletRenderer(window=invisible_window)
    cached_func = cast(Any, renderer._cached_measure_text)
    cached_func.cache_clear()

    info_before = cached_func.cache_info()
    assert info_before.hits == 0

    w1, h1 = renderer.measure_text("Cached text string", font_size=16, bold=True)
    assert w1 > 0
    assert h1 > 0

    w2, h2 = renderer.measure_text("Cached text string", font_size=16, bold=True)
    assert w1 == w2
    assert h1 == h2

    info_after = cached_func.cache_info()
    assert info_after.hits >= 1


def test_pyglet_letterbox_caching(invisible_window: Window) -> None:
    """Verify letterbox bars are computed and cached, avoiding recreation every frame."""
    renderer = PygletRenderer(
        width=1600, height=720, scale_mode=ScaleMode.LETTERBOX, window=invisible_window
    )
    compositor = StageCompositor(1920, 1080)
    compositor.set_background("bg/castle", duration=0.0)

    # 1600x720 window with 16:9 (1280x720) stage -> pillarbox bars with offset_x = (1600-1280)/2 = 160
    renderer.render_compositor(compositor, 1600, 720)
    left_bar = renderer._bar_left
    right_bar = renderer._bar_right
    assert left_bar is not None and left_bar.visible is True
    assert right_bar is not None and right_bar.visible is True

    # Frame 2: Same size -> letterbox bars must be the exact same instances
    renderer.render_compositor(compositor, 1600, 720)
    assert renderer._bar_left is left_bar
    assert renderer._bar_right is right_bar


def test_pyglet_asset_resolver_preindexing(tmp_path: Path) -> None:
    """Verify asset directory is pre-indexed once on startup."""
    asset_dir = tmp_path / "assets"
    bg_dir = asset_dir / "bg"
    bg_dir.mkdir(parents=True)
    sample_file = bg_dir / "forest.png"
    sample_file.write_bytes(b"dummy")

    resolver = PygletAssetResolver(asset_dir=asset_dir)
    assert resolver._find_asset_file("bg/forest.png") == sample_file
    assert resolver._find_asset_file("bg/forest") == sample_file
    assert resolver._find_asset_file("forest") == sample_file


def test_pyglet_asset_resolver_cache_put_pins_builtin_color_rect(tmp_path: Path) -> None:
    resolver = PygletAssetResolver(asset_dir=tmp_path, max_cache_size=2)
    builtin_tex = cast(Any, object())
    tex_a = cast(Any, object())
    tex_b = cast(Any, object())

    resolver._cache_put("__builtin_color_rect__", builtin_tex)
    resolver._cache_put("a", tex_a)
    resolver._cache_put("b", tex_b)

    assert resolver._cache["__builtin_color_rect__"] is builtin_tex
    assert "a" not in resolver._cache
    assert resolver._cache["b"] is tex_b


def test_pyglet_asset_resolver_path_traversal(tmp_path: Path) -> None:
    asset_dir = tmp_path / "assets"
    asset_dir.mkdir()
    resolver_empty = PygletAssetResolver(asset_dir=asset_dir)

    with pytest.raises(ValueError, match="Path traversal detected"):
        resolver_empty.get_texture("../../../secret")

    (asset_dir / "dummy.png").write_bytes(b"dummy")
    resolver_indexed = PygletAssetResolver(asset_dir=asset_dir)
    assert resolver_indexed._find_asset_file("dummy") is not None

    with pytest.raises(ValueError, match="Path traversal detected"):
        resolver_indexed.get_texture("../../../secret")


def test_pyglet_renderer_draw_text_updates_pooled_label_font_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import eager.backends.renderers.pyglet as pyglet_mod
    from eager.backends.renderers.pyglet import PygletRenderer

    class FakeLabel:
        def __init__(
            self, text: str, font_name: str = "", font_size: int = 12, **kwargs: Any
        ) -> None:
            self.text = text
            self.font_name = font_name
            self.font_size = font_size
            self.weight = kwargs.get("weight", "normal")
            self.italic = kwargs.get("italic", False)
            self.x = kwargs.get("x", 0)
            self.y = kwargs.get("y", 0)
            self.anchor_x = kwargs.get("anchor_x", "left")
            self.anchor_y = kwargs.get("anchor_y", "bottom")
            self.color = kwargs.get("color", (255, 255, 255, 255))
            self.group = kwargs.get("group")
            self.visible = True

    monkeypatch.setattr(pyglet_mod, "Label", FakeLabel)

    renderer = PygletRenderer(width=320, height=180)
    renderer.begin_frame()
    renderer.draw_text(10, 10, "A", font_family="FontA")
    renderer._label_cursor = 0
    renderer.draw_text(10, 10, "B", font_family="FontB")

    assert len(renderer._label_pool) == 1
    assert renderer._label_pool[0].font_name == "FontB"


def test_pyglet_renderer_gradient_reapplied_after_hide_and_session_draw_flushes(
    tmp_path: Path,
) -> None:
    from eager.backends.renderers.pyglet import PygletRenderer
    from eager.core.types import Color
    from eager.script import parse_graph
    from eager.session import GameSession

    renderer = PygletRenderer(width=320, height=180)
    top = Color(0.0, 0.0, 0.0, 0.0)
    bot = Color(0.0, 0.0, 0.0, 1.0)

    renderer.begin_frame()
    renderer.draw_gradient_rect(0, 0, 100, 50, top, bot)
    renderer.flush_ui()

    # Frame with no gradient hides pooled rect and clears cached color state
    renderer.begin_frame()
    renderer.flush_ui()
    rect, cached = renderer._grad_pool[0]
    assert rect.visible is False
    assert cached is None

    # Reusing pooled rect with same colors re-applies vertex gradient
    renderer.begin_frame()
    renderer.draw_gradient_rect(0, 0, 100, 50, top, bot)
    _, cached_after = renderer._grad_pool[0]
    assert cached_after == (top.to_rgba_bytes(), bot.to_rgba_bytes())
    renderer.flush_ui()

    # GameSession.draw() flushes UI even when compositor is None
    graph = parse_graph("## Start --- start\nNarrator: Hello.\n")
    session = GameSession(graph, save_dir=tmp_path)
    session.compositor = None  # type: ignore[assignment]
    session.advance()
    session.draw(renderer, 320, 180)
    assert renderer._ui_flushed is True


def test_pyglet_asset_resolver_relative_and_symlink_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Relative and symlinked asset_dir paths must resolve indexed visual assets without doubling paths."""
    real_assets = tmp_path / "shared_assets"
    (real_assets / "bg").mkdir(parents=True)
    (real_assets / "hoshiko").mkdir(parents=True)
    bg_file = real_assets / "bg" / "classroom_day.png"
    char_file = real_assets / "hoshiko" / "smile.png"
    bg_file.write_bytes(b"png")
    char_file.write_bytes(b"png")

    link_assets = tmp_path / "proj" / "assets"
    link_assets.parent.mkdir(parents=True)
    link_assets.symlink_to(real_assets)

    monkeypatch.chdir(tmp_path)
    resolver = PygletAssetResolver(asset_dir=Path("proj/assets"))
    assert resolver._find_asset_file("bg/classroom_day") == bg_file.resolve()
    assert resolver._find_asset_file("hoshiko/smile") == char_file.resolve()
    assert resolver._find_asset_file("BG/Classroom_Day") == bg_file.resolve()


def test_pyglet_asset_resolver_lru_eviction_and_video_letterbox() -> None:
    from eager.backends.renderers.pyglet import PygletAssetResolver, PygletRenderer
    from eager.core.types import ScaleMode

    resolver = PygletAssetResolver(max_cache_size=3)
    resolver.get_texture("__builtin_color_rect__")
    resolver.get_texture("missing_1")
    resolver.get_texture("missing_2")
    resolver.get_texture("missing_3")
    assert len(resolver._cache) == 3
    assert "__builtin_color_rect__" in resolver._cache

    renderer = PygletRenderer(width=1280, height=720, scale_mode=ScaleMode.LETTERBOX)
    dx, dy, dw, dh = renderer._compute_video_rect(1920.0, 1080.0, 1280.0, 800.0)
    assert dx == 0.0
    assert dw == 1280.0
    assert dh == 720.0
    assert dy == 40.0


def test_pyglet_builtin_color_rect_is_1x1_white() -> None:
    """PygletAssetResolver should return a 1x1 RGBA ImageData with white bytes."""
    resolver = PygletAssetResolver(asset_dir=None)
    tex = resolver.get_texture("__builtin_color_rect__")

    assert tex.width == 1
    assert tex.height == 1
    image_data: Any = tex
    assert image_data.format == "RGBA"

    data = image_data.get_data("RGBA", 4)
    assert bytes(data) == bytes([255, 255, 255, 255])

    # Cache check
    assert resolver.get_texture("__builtin_color_rect__") is tex


def test_pyglet_flip_y_converts_top_left_to_bottom_left() -> None:
    renderer = PygletRenderer()
    renderer.width, renderer.height = 1280, 720

    # A point on the bottom edge in our space sits at y=0 in Pyglet space.
    assert renderer._flip_y(720) == pytest.approx(0)
    # A point on the top edge sits at y=720.
    assert renderer._flip_y(0) == pytest.approx(720)
    # An extent is subtracted so the far edge maps correctly.
    assert renderer._flip_y(600, 120) == pytest.approx(0)
