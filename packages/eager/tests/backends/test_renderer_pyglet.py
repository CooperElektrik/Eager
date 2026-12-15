from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest

pytest.importorskip("pyglet")
pytestmark = pytest.mark.gl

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
    invisible_window: Window,
    tmp_path: Path,
) -> None:
    from eager.backends.renderers.pyglet import PygletRenderer
    from eager.core.types import Color
    from eager.script import parse_graph
    from eager.session import GameSession

    renderer = PygletRenderer(width=320, height=180, window=invisible_window)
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


def test_pyglet_draw_item_and_draw_frame_none_texture_guard() -> None:
    """R2#13: draw_item/draw_frame no-op (not crash) when resolver returns None."""

    class NoneResolver:
        def get_texture(self, *args: Any, **kwargs: Any) -> None:
            return None

        def get_oversample(self, asset_id: str) -> float:
            return 1.0

        def ensure_mipmap(self, tex: Any, effective_scale: float) -> None:
            pass

    renderer = PygletRenderer(width=320, height=180)
    renderer.asset_resolver = cast(Any, NoneResolver())
    renderer.begin_frame()

    item = RenderItem(
        asset_id="alice/happy",
        x=960.0,
        y=1080.0,
        opacity=1.0,
        scale_x=1.0,
        scale_y=1.0,
        rotation=0.0,
        anchor=Anchor.BOTTOM_CENTER,
        tint=Color(1.0, 1.0, 1.0, 1.0),
        flip_h=False,
        flip_v=False,
        layer="characters",
        z_order=100,
    )
    renderer.draw_item(item)  # must not raise on None texture
    assert renderer._sprite_cursor == 0

    renderer.draw_frame("ui/frame", 0.0, 0.0, 100.0, 100.0)  # must not raise
    assert renderer._frame_cursor == 0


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


def test_pyglet_video_blits_after_stage_batch_and_before_ui_flush(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """U6/T7: video must paint after the stage batch and before the UI flush."""
    renderer = PygletRenderer(width=320, height=180)
    order: list[str] = []

    class FakeStageBatch:
        def draw(self) -> None:
            order.append("stage")

    class FakeCompositor:
        layout = LayoutResolver(1920, 1080)

        def render_list(self) -> list[RenderItem]:
            # Queue a UI primitive so end_frame flushes UI in this frame.
            renderer.draw_rect(0, 0, 10, 10, Color(1.0, 1.0, 1.0, 1.0))
            return []

    monkeypatch.setattr(renderer, "_stage_batch", FakeStageBatch())
    monkeypatch.setattr(renderer, "draw_video", lambda: order.append("video"))
    monkeypatch.setattr(renderer, "flush_ui", lambda: order.append("ui"))
    monkeypatch.setattr(renderer, "clear", lambda *args: None)

    renderer.render_compositor(FakeCompositor(), 320, 180)

    assert order == ["stage", "video", "ui"]


def test_pyglet_register_bundled_fonts_mocked_and_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """U2/T5: bundled fonts register bundled-first; failures warn, never raise."""
    import pyglet.font

    asset_dir = tmp_path / "assets"
    fonts_dir = asset_dir / "fonts"
    staged_dir = asset_dir / "assets" / "fonts"
    fonts_dir.mkdir(parents=True)
    staged_dir.mkdir(parents=True)
    game_font = fonts_dir / "GameSans.ttf"
    game_font.write_bytes(b"dummy")
    (fonts_dir / "ignored.txt").write_bytes(b"not a font")
    bad_font = staged_dir / "Bad.woff"
    bad_font.write_bytes(b"bad")
    fallback_font = staged_dir / "Fallback.otf"
    fallback_font.write_bytes(b"dummy")

    calls: list[str] = []

    def fake_add_file(path: Any) -> None:
        calls.append(str(path))
        if "Bad" in str(path):
            raise RuntimeError("boom")

    monkeypatch.setattr(pyglet.font, "add_file", fake_add_file)

    renderer = PygletRenderer(width=320, height=180)
    assert renderer.font_family == "sans-serif"
    assert renderer._ui_font_name() == "sans-serif"

    with caplog.at_level("WARNING", logger="eager.backends.renderers.pyglet"):
        registered = renderer.register_bundled_fonts(asset_dir)

    # fonts/ is scanned before assets/fonts/; non-font files are ignored.
    assert calls == [str(game_font), str(bad_font), str(fallback_font)]
    assert registered == [game_font, fallback_font]
    assert "Failed to register bundled font" in caplog.text
    assert renderer.font_family == renderer._ui_font_name() == "GameSans"
    assert renderer._bundled_font_paths == [game_font, fallback_font]

    # Re-registering skips successes; the failed file is retried once per call.
    assert renderer.register_bundled_fonts(asset_dir) == []
    assert calls[3:] == [str(bad_font)]


def test_pyglet_renderer_auto_registers_bundled_fonts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Constructor auto-registers fonts staged under ``<export>/assets/fonts``."""
    import pyglet.font

    staged = tmp_path / "export" / "assets" / "fonts" / "Staged.otf"
    staged.parent.mkdir(parents=True)
    staged.write_bytes(b"dummy")

    calls: list[str] = []
    monkeypatch.setattr(pyglet.font, "add_file", lambda path: calls.append(str(path)))

    renderer = PygletRenderer(width=320, height=180, asset_dir=tmp_path / "export")

    assert calls == [str(staged)]
    assert renderer.font_family == "Staged"


def test_pyglet_register_bundled_fonts_real_ttf(tmp_path: Path) -> None:
    """A real TTF registers under its true face family, not its filename."""
    import shutil

    import pyglet.font

    fonts_root = Path("/usr/share/fonts")
    source = next(fonts_root.rglob("DejaVuSerif.ttf"), None) if fonts_root.is_dir() else None
    if source is None:
        pytest.skip("DejaVuSerif.ttf not available on this system")

    dest_dir = tmp_path / "assets" / "fonts"
    dest_dir.mkdir(parents=True)
    dest = dest_dir / "RenamedBundled.ttf"
    shutil.copyfile(source, dest)

    renderer = PygletRenderer(width=320, height=180, asset_dir=tmp_path / "assets")

    assert renderer._bundled_font_paths == [dest]
    assert renderer.font_family == "DejaVu Serif"
    assert pyglet.font.load(renderer.font_family, size=12).name == "DejaVu Serif"


def test_pyglet_player_watch_paths_reloads_on_mtime_change(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """watch_paths polls mtimes and calls session.reload_script() once per change."""
    import inspect
    import logging
    import os

    from eager.script import parse_graph
    from eager.session import GameSession
    from eager.ui.pyglet_player import PygletPlayer

    assert inspect.signature(PygletPlayer.__init__).parameters["watch_paths"].default is None

    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nNarrator: Hi.\n", encoding="utf-8")
    session = GameSession(parse_graph(script.read_text(encoding="utf-8")), save_dir=tmp_path)
    player = PygletPlayer(
        session=session, width=320, height=180, visible=False, watch_paths=[script]
    )

    def bump_mtime() -> None:
        st = script.stat()
        os.utime(script, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

    try:
        assert player.watch_paths == [script]
        reloads: list[int] = []

        def fake_reload() -> bool:
            reloads.append(1)
            return True

        cast(Any, session).reload_script = fake_reload
        player._check_watched_paths()
        assert reloads == []

        script.write_text("## Start --- start\nNarrator: Changed.\n", encoding="utf-8")
        bump_mtime()
        player._check_watched_paths()
        assert reloads == [1]
        player._check_watched_paths()
        assert reloads == [1]

        def failing_reload() -> bool:
            reloads.append(2)
            raise RuntimeError("boom")

        cast(Any, session).reload_script = failing_reload
        script.write_text("## Start --- start\nNarrator: Again.\n", encoding="utf-8")
        bump_mtime()
        with caplog.at_level(logging.WARNING, logger="eager.ui.pyglet_player"):
            player._check_watched_paths()
        assert "Script watch reload failed" in caplog.text
        assert reloads == [1, 2]
        # The failed edit's mtime was recorded, so it is not retried every poll.
        player._check_watched_paths()
        assert reloads == [1, 2]
    finally:
        player.close()


def test_pyglet_renderer_draw_video_recovers_from_decode_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    from eager.backends.renderers.pyglet import PygletRenderer

    class _BrokenTexturePlayer:
        playing = True
        source = object()

        @property
        def texture(self) -> Any:
            raise RuntimeError("codec error")

        def pause(self) -> None:
            pass

        def delete(self) -> None:
            pass

    renderer = PygletRenderer(width=640, height=360)
    renderer._video_player = _BrokenTexturePlayer()  # type: ignore[assignment]
    with caplog.at_level(logging.WARNING, logger="eager.backends.renderers.pyglet"):
        assert renderer.draw_video() is False
    assert "Video playback error" in caplog.text
    assert renderer._video_player is None
