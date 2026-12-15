"""Pyglet rendering backend and interactive player for Eager."""

from __future__ import annotations

import colorsys
import functools
import hashlib
import logging
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any, Generic, Literal, TypeVar

try:
    import pyglet
    from pyglet.graphics import Batch, Group
    from pyglet.image.codecs import ImageDecodeException
    from pyglet.math import Mat4
    from pyglet.shapes import Box, Rectangle
    from pyglet.text import Label
    from pyglet.window import Window

    pyglet.options.text_antialiasing = True
except ImportError as err:
    msg = (
        "Pyglet is not installed. Install with 'pip install eager[gui]' or 'pip install pyglet'."
    )
    raise ImportError(msg) from err

from eager.backends.types import Frame, Renderer, RenderItem, compute_nine_slice_patches
from eager.core.assets import AssetCatalog
from eager.core.layout import LayoutResolver, ViewportTransform
from eager.core.storage import EMPTY_PNG_1X1
from eager.core.types import BLACK, WHITE, Anchor, AssetSecurityError, Color, RenderError, ScaleMode

logger = logging.getLogger(__name__)
__all__ = ["LayerGroup", "PygletAssetResolver", "PygletRenderer"]

T = TypeVar("T")
_IDENTITY_ATTRS = frozenset({"image", "group"})
_OVERSAMPLE_SUFFIXES: tuple[tuple[str, float], ...] = (
    ("@4x", 4.0),
    ("@3x", 3.0),
    ("@2x", 2.0),
)
_FONT_EXTENSIONS = frozenset({".ttf", ".otf", ".ttc", ".woff", ".woff2"})


class LayerGroup(Group):
    """Named rendering group supporting draw-call consolidation via ``__eq__`` and subtree toggling."""

    def __init__(self, order: int = 0, name: str = "", parent: Group | None = None) -> None:
        super().__init__(order=order, parent=parent)
        self.name = name

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, LayerGroup):
            return False
        return (
            other.__class__ is self.__class__
            and self._order == other._order
            and self.name == other.name
            and self.parent == other.parent
        )

    def __hash__(self) -> int:
        return hash((self._order, self.name, self.parent))


class _TexturedFrameGroup(Group):
    """Textured shader group for 9-slice frames with ``__eq__`` consolidation."""

    def __init__(
        self,
        order: int,
        texture: Any,
        program: Any,
        parent: Group | None = None,
    ) -> None:
        super().__init__(order=order, parent=parent)
        self.texture = texture
        self.program = program

    def set_state(self) -> None:
        self.program.use()
        pyglet.gl.glActiveTexture(pyglet.gl.GL_TEXTURE0)
        pyglet.gl.glBindTexture(self.texture.target, self.texture.id)
        pyglet.gl.glEnable(pyglet.gl.GL_BLEND)
        pyglet.gl.glBlendFunc(pyglet.gl.GL_SRC_ALPHA, pyglet.gl.GL_ONE_MINUS_SRC_ALPHA)

    def unset_state(self) -> None:
        pyglet.gl.glDisable(pyglet.gl.GL_BLEND)
        self.program.stop()

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _TexturedFrameGroup):
            return False
        return (
            other.__class__ is self.__class__
            and self._order == other._order
            and self.parent == other.parent
            and self.program is other.program
            and self.texture.target == other.texture.target
            and self.texture.id == other.texture.id
        )

    def __hash__(self) -> int:
        return hash((self._order, self.parent, self.program, self.texture.target, self.texture.id))


class _HiDPITextGroup(Group):
    """Group switching window projection to physical pixels for crisp oversampled glyphs."""

    def __init__(
        self,
        order: int,
        renderer: PygletRenderer,
        ratio: float,
        parent: Group | None = None,
    ) -> None:
        super().__init__(order=order, parent=parent)
        self.renderer = renderer
        self.ratio = ratio
        self._saved_proj: Any = None

    def set_state(self) -> None:
        win = self.renderer.window
        if win is not None and self.ratio != 1.0:
            self._saved_proj = win.projection
            win.projection = Mat4.orthogonal_projection(
                0.0,
                max(1.0, float(self.renderer.width) * self.ratio),
                0.0,
                max(1.0, float(self.renderer.height) * self.ratio),
                -8192.0,
                8192.0,
            )

    def unset_state(self) -> None:
        win = self.renderer.window
        if win is not None and self._saved_proj is not None:
            win.projection = self._saved_proj
            self._saved_proj = None

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _HiDPITextGroup):
            return False
        return (
            other.__class__ is self.__class__
            and self._order == other._order
            and self.ratio == other.ratio
            and self.renderer is other.renderer
            and self.parent == other.parent
        )

    def __hash__(self) -> int:
        return hash((self._order, self.ratio, id(self.renderer), self.parent))


def _sync_attrs(obj: Any, **attrs: Any) -> None:
    """Update *obj* attributes only when changed to avoid redundant VBO/layout work."""
    for key, val in attrs.items():
        cur = getattr(obj, key)
        if (cur is not val) if key in _IDENTITY_ATTRS else (cur != val):
            setattr(obj, key, val)


class _ObjectPool(Generic[T]):
    """Reusable per-frame pool of Pyglet drawables with cursor-based visibility."""

    def __init__(self) -> None:
        self.items: list[T] = []
        self.cursor: int = 0

    def reset(self) -> None:
        self.cursor = 0

    def acquire(self, factory: Callable[[], T]) -> T:
        if self.cursor < len(self.items):
            obj = self.items[self.cursor]
        else:
            obj = factory()
            self.items.append(obj)
        self.cursor += 1
        return obj

    def hide_unused(self) -> None:
        for i in range(self.cursor, len(self.items)):
            obj: Any = self.items[i]
            if obj.visible:
                obj.visible = False


class PygletAssetResolver:
    """Loads and caches textures from disk, generating procedural placeholders when missing."""

    def __init__(self, asset_dir: str | Path | None = None, max_cache_size: int = 128) -> None:
        self.asset_dir = Path(asset_dir) if asset_dir is not None else None
        self.max_cache_size = max(1, max_cache_size)
        self._cache: OrderedDict[str, pyglet.image.AbstractImage] = OrderedDict()
        self._external_paths: dict[str, Path] = {}
        self._oversample_meta: dict[str, float] = {}
        self._mipmapped_tex_ids: set[int] = set()
        self._catalog = AssetCatalog(self.asset_dir)
        self._cache_generation: int = 0

    def register_external_asset(self, asset_id: str, path: Path) -> None:
        """Register an explicit filesystem path (e.g. save slot thumbnail) for *asset_id*."""
        self._external_paths[asset_id] = path

    def register_asset_metadata(self, asset_id: str, *, oversample: float = 1.0) -> None:
        """Register asset metadata such as HiDPI ``oversample`` scale (e.g. ``2.0`` for @2x)."""
        self._oversample_meta[asset_id] = max(1e-6, float(oversample))

    def get_oversample(self, asset_id: str) -> float:
        """Return the oversample multiplier for *asset_id* (explicit metadata or ``@2x`` suffix)."""
        if asset_id in self._oversample_meta:
            return self._oversample_meta[asset_id]
        stem = Path(asset_id).stem.lower()
        for suffix, mult in _OVERSAMPLE_SUFFIXES:
            if stem.endswith(suffix):
                return mult
        if (fp := self._find_asset_file(asset_id)) is not None:
            fp_stem = fp.stem.lower()
            for suffix, mult in _OVERSAMPLE_SUFFIXES:
                if fp_stem.endswith(suffix):
                    return mult
        return 1.0

    def ensure_mipmap(self, tex: pyglet.image.AbstractImage, effective_scale: float) -> None:
        """Generate GL mipmaps when a texture is downscaled below ~75%."""
        if effective_scale >= 0.75:
            return
        try:
            t = tex.get_texture()
            if t.id is None or t.id in self._mipmapped_tex_ids:
                return
            from pyglet import gl

            gl.glBindTexture(t.target, t.id)
            gl.glGenerateMipmap(t.target)
            gl.glTexParameteri(t.target, gl.GL_TEXTURE_MIN_FILTER, gl.GL_LINEAR_MIPMAP_LINEAR)
            self._mipmapped_tex_ids.add(t.id)
        except Exception:  # noqa: BLE001, S110
            pass

    def evict(self, asset_id: str) -> None:
        """Remove *asset_id* from the texture cache so it is reloaded on next access."""
        if self._cache.pop(asset_id, None) is not None:
            self._cache_generation += 1

    def _cache_put(self, key: str, tex: pyglet.image.AbstractImage) -> None:
        self._cache[key] = tex
        self._cache.move_to_end(key)
        while len(self._cache) > self.max_cache_size:
            evict_key, evict_val = self._cache.popitem(last=False)
            if evict_key == "__builtin_color_rect__":
                # Re-insert pinned builtin rect and evict the next oldest entry instead
                if self._cache:
                    self._cache["__builtin_color_rect__"] = evict_val
                    self._cache.popitem(last=False)
                else:
                    self._cache["__builtin_color_rect__"] = evict_val
                    break

    def clear_cache(self) -> None:
        self._cache.clear()
        self._mipmapped_tex_ids.clear()
        self._catalog.invalidate()
        self._cache_generation += 1

    @staticmethod
    def _clamp_texture(tex: pyglet.image.AbstractImage) -> pyglet.image.AbstractImage:
        try:
            from pyglet import gl

            t = tex.get_texture()
            gl.glBindTexture(t.target, t.id)
            gl.glTexParameteri(t.target, gl.GL_TEXTURE_WRAP_S, gl.GL_CLAMP_TO_EDGE)
            gl.glTexParameteri(t.target, gl.GL_TEXTURE_WRAP_T, gl.GL_CLAMP_TO_EDGE)
        except Exception:  # noqa: BLE001, S110
            pass
        return tex

    def _find_asset_file(self, asset_id: str) -> Path | None:
        if (ext_path := self._external_paths.get(asset_id)) is not None and ext_path.is_file():
            return ext_path
        return self._catalog.resolve_visual(asset_id, error_cls=AssetSecurityError)

    def resolve_video(self, asset_id: str) -> Path | None:
        return self._catalog.resolve_video(asset_id, error_cls=AssetSecurityError)

    def get_texture(
        self, asset_id: str, default_width: int = 400, default_height: int = 800
    ) -> pyglet.image.AbstractImage:
        """Retrieve texture from cache, load from disk, or generate a solid fallback."""
        if asset_id in self._cache:
            self._cache.move_to_end(asset_id)
            return self._cache[asset_id]
        if asset_id == "__builtin_color_rect__":
            tex = pyglet.image.ImageData(1, 1, "RGBA", bytes([255, 255, 255, 255]))
            self._cache_put(asset_id, tex)
            return tex
        if (
            (file_path := self._find_asset_file(asset_id)) is not None
            and (self.asset_dir is not None or asset_id in self._external_paths)
        ):
            try:
                tex = self._clamp_texture(pyglet.image.load(str(file_path)).get_texture())
                self._cache_put(asset_id, tex)
                return tex
            except (OSError, ImageDecodeException):
                pass
        w, h = max(1, int(default_width)), max(1, int(default_height))
        logger.warning(
            "Missing visual asset %r; using %dx%d procedural fallback texture", asset_id, w, h
        )
        digest = hashlib.md5(asset_id.encode("utf-8"), usedforsecurity=False).digest()
        hue = digest[0] / 255.0
        r_f, g_f, b_f = colorsys.hsv_to_rgb(hue, 0.38, 0.36)
        fill_px = bytes((round(r_f * 255), round(g_f * 255), round(b_f * 255), 255))
        br_f, bg_f, bb_f = colorsys.hsv_to_rgb(hue, 0.45, 0.62)
        border_px = bytes((round(br_f * 255), round(bg_f * 255), round(bb_f * 255), 255))
        bw = min(4, w // 2, h // 2)
        if bw > 0:
            full_border_row = border_px * w
            mid_row = (border_px * bw) + (fill_px * (w - 2 * bw)) + (border_px * bw)
            buf = (full_border_row * bw) + (mid_row * (h - 2 * bw)) + (full_border_row * bw)
        else:
            buf = fill_px * (w * h)
        tex = self._clamp_texture(pyglet.image.ImageData(w, h, "RGBA", buf).get_texture())
        self._cache_put(asset_id, tex)
        return tex

    get_image = get_texture


@functools.lru_cache(maxsize=4096)
def _cached_measure_text(
    font_name: str, font_size: int, bold: bool, italic: bool, text: str
) -> tuple[float, float]:
    """Fast cached text extents calculation querying font metrics without instantiating Labels."""
    try:
        font = pyglet.font.load(
            font_name, size=font_size, weight="bold" if bold else "normal", italic=italic, dpi=96
        )
        lines = text.split("\n")
        line_height = float(font.ascent - font.descent) or float(font_size) * 1.2
        if line_height <= 0:
            line_height = float(font_size) * 1.2
        width = max((float(font.get_text_size(line)[0]) for line in lines), default=0.0)
        return (width, line_height * max(1, len(lines)))
    except (AttributeError, TypeError, ValueError, RuntimeError, OSError):
        return (float(font_size) * 0.5 * len(text), float(font_size) * 1.2)


class PygletRenderer(Renderer):
    """Pyglet 2D stage renderer implementing Renderer and UIDrawBackend protocols."""

    def __init__(
        self,
        width: int = 1920,
        height: int = 1080,
        *,
        asset_dir: str | Path | None = None,
        scale_mode: ScaleMode = ScaleMode.LETTERBOX,
        window: Window | None = None,
        ui_batch: Batch | None = None,
    ) -> None:
        self.asset_resolver = PygletAssetResolver(asset_dir)
        self._bundled_font_paths: list[Path] = []
        self._registered_font_paths: set[Path] = set()
        self._bundled_font_family: str | None = None
        if asset_dir is not None:
            self.register_bundled_fonts(asset_dir)
        self.scale_mode, self.window = scale_mode, window
        self.width: int = window.width if window is not None else width
        self.height: int = window.height if window is not None else height
        self.pixel_ratio: float = self._query_pixel_ratio()
        self._stage_scale: float = 1.0
        self._current_transform: ViewportTransform | None = None
        self._cached_win_w = self._cached_win_h = -1
        self._cached_scale_mode: ScaleMode | None = None
        self._cached_virt_size: tuple[int, int] | None = None
        self._dual_pass_cfg: dict[str, Any] | None = None

        self._stage_batch, self._ui_batch = Batch(), ui_batch if ui_batch is not None else Batch()
        self._ui_flushed = False
        self._stage_root_group = LayerGroup(order=0, name="stage_root")
        self._ui_root_group = LayerGroup(order=0, name="ui_root")
        self._hidden_frame_group = LayerGroup(order=-1, name="hidden_frames", parent=self._ui_root_group)
        self._hidden_frame_group.visible = False
        self._stage_groups: dict[int, Group] = {}
        self._ui_groups: dict[int, Group] = {}
        self._hidpi_text_groups: dict[tuple[int, float], _HiDPITextGroup] = {}
        self._region_cache: OrderedDict[tuple[str, Anchor], pyglet.image.TextureRegion] = (
            OrderedDict()
        )
        self._max_region_cache: int = 256
        self._region_cache_generation: int = 0

        self._stage_pool: _ObjectPool[pyglet.sprite.Sprite] = _ObjectPool()
        self._pooled_stage_sprites = self._stage_pool.items
        self._rect_pool_obj: _ObjectPool[Rectangle] = _ObjectPool()
        self._rect_pool = self._rect_pool_obj.items
        self._box_pool_obj: _ObjectPool[Box] = _ObjectPool()
        self._box_pool = self._box_pool_obj.items
        self._label_pool_obj: _ObjectPool[Label] = _ObjectPool()
        self._label_pool = self._label_pool_obj.items
        self._label_groups: list[Group | None] = []
        self._ui_sprite_pool_obj: _ObjectPool[pyglet.sprite.Sprite] = _ObjectPool()
        self._ui_sprite_pool = self._ui_sprite_pool_obj.items
        self._frame_pool: list[tuple[Any, Group, int]] = []
        self._frame_cursor: int = 0
        self._grad_pool: list[
            tuple[Rectangle, tuple[tuple[int, int, int, int], tuple[int, int, int, int]] | None]
        ] = []
        self._grad_cursor = self._ui_order = 0

        self._bars: list[Rectangle | None] = [None, None, None, None]
        self._last_clear_color: Color | None = None
        self.frame_count = 0
        self.last_frame: list[RenderItem] = []
        self._video_player: Any = None
        self._video_skippable = True
        self._update_viewport_and_letterbox()

    def _query_pixel_ratio(self) -> float:
        if self.window is not None and hasattr(self.window, "get_pixel_ratio"):
            try:
                pr = float(self.window.get_pixel_ratio())
                return pr if pr > 0.0 else 1.0
            except (AttributeError, TypeError, ValueError):
                return 1.0
        return 1.0

    @property
    def _sprite_cursor(self) -> int:
        return self._stage_pool.cursor

    @_sprite_cursor.setter
    def _sprite_cursor(self, value: int) -> None:
        self._stage_pool.cursor = value

    @property
    def _label_cursor(self) -> int:
        return self._label_pool_obj.cursor

    @_label_cursor.setter
    def _label_cursor(self, value: int) -> None:
        self._label_pool_obj.cursor = value

    @property
    def _bar_left(self) -> Rectangle | None:
        return self._bars[0]

    @property
    def _bar_right(self) -> Rectangle | None:
        return self._bars[1]

    def set_window(self, window: Window) -> None:
        self.window = window
        self.width, self.height = window.width, window.height
        self.pixel_ratio = self._query_pixel_ratio()
        self._update_viewport_and_letterbox()

    def toggle_fullscreen(self) -> None:
        if self.window is not None:
            try:
                self.window.set_fullscreen(not self.window.fullscreen)
            except (RuntimeError, OSError, AttributeError) as exc:
                logger.debug("Ignoring fullscreen toggle failure: %s", exc)

    def on_resize(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self.pixel_ratio = self._query_pixel_ratio()
        self._update_viewport_and_letterbox()

    def set_dual_pass_projections(
        self,
        *,
        stage_viewport: tuple[int, int, int, int],
        stage_proj: Any,
        ui_viewport: tuple[int, int, int, int],
        ui_proj: Any,
        framebuffer_size: tuple[int, int],
        pixel_ratio: float | None = None,
    ) -> None:
        """Configure Pass 1 (stage) and Pass 2 (UI) viewports and projection matrices."""
        if pixel_ratio is not None and pixel_ratio > 0.0:
            self.pixel_ratio = float(pixel_ratio)
        self._dual_pass_cfg = {
            "stage_viewport": stage_viewport,
            "stage_proj": stage_proj,
            "ui_viewport": ui_viewport,
            "ui_proj": ui_proj,
            "framebuffer_size": framebuffer_size,
        }

    def set_stage_visible(self, visible: bool) -> None:
        """Toggle visibility of all stage drawables in O(1) via root Group.visible."""
        self._stage_root_group.visible = bool(visible)

    def set_ui_visible(self, visible: bool) -> None:
        """Toggle visibility of all UI drawables in O(1) via root Group.visible."""
        self._ui_root_group.visible = bool(visible)

    def migrate_group(
        self, vertex_list: Any, mode: int, new_group: Group, batch: Batch | None = None
    ) -> None:
        """Migrate a retained vertex list to a new ``Group`` / ``Batch``."""
        target_batch = batch if batch is not None else self._ui_batch
        target_batch.migrate(vertex_list, mode, new_group, target_batch)

    def clear_cache(self) -> None:
        self.asset_resolver.clear_cache()
        self._region_cache.clear()
        self._stage_groups.clear()
        self._ui_groups.clear()
        self._hidpi_text_groups.clear()
        _cached_measure_text.cache_clear()

    def _get_group(
        self, cache: dict[int, Group], order: int, *, parent: Group | None = None, prefix: str = ""
    ) -> Group:
        if (group := cache.get(order)) is None:
            group = LayerGroup(order=order, name=f"{prefix}{order}", parent=parent)
            cache[order] = group
        return group

    def _get_stage_group(self, z_order: int) -> Group:
        return self._get_group(
            self._stage_groups, z_order, parent=self._stage_root_group, prefix="stage_"
        )

    def _get_ui_group(self, order: int) -> Group:
        return self._get_group(
            self._ui_groups, order, parent=self._ui_root_group, prefix="ui_"
        )

    def _get_hidpi_text_group(self, order: int, ratio: float) -> _HiDPITextGroup:
        key = (order, ratio)
        if (group := self._hidpi_text_groups.get(key)) is None:
            group = _HiDPITextGroup(order=order, renderer=self, ratio=ratio, parent=self._ui_root_group)
            self._hidpi_text_groups[key] = group
        return group

    def _update_viewport_and_letterbox(self, layout: LayoutResolver | None = None) -> None:
        if layout is None:
            layout = LayoutResolver(1920, 1080)
        self._current_transform = layout.compute_viewport_transform(
            self.width, self.height, mode=self.scale_mode
        )
        self._cached_win_w, self._cached_win_h = self.width, self.height
        self._cached_scale_mode = self.scale_mode
        self._cached_virt_size = (layout.virtual_width, layout.virtual_height)
        self._stage_scale = max(
            1e-3, min(self._current_transform.scale_x, self._current_transform.scale_y) * self.pixel_ratio
        )

        trans = self._current_transform
        lb_group = self._get_stage_group(10_000_000)
        ox, oy, fw, fh = (
            float(trans.offset_x),
            float(trans.offset_y),
            float(self.width),
            float(self.height),
        )
        hide_bars = self._dual_pass_cfg is not None
        for i, (active, bx, by, bw, bh) in enumerate(
            (
                (not hide_bars and ox > 0, 0.0, 0.0, ox, fh),
                (not hide_bars and ox > 0, float(self.width - trans.offset_x), 0.0, ox, fh),
                (not hide_bars and oy > 0, 0.0, 0.0, fw, oy),
                (not hide_bars and oy > 0, 0.0, float(self.height - trans.offset_y), fw, oy),
            )
        ):
            bar = self._bars[i]
            if active:
                if bar is None:
                    self._bars[i] = Rectangle(
                        bx,
                        by,
                        bw,
                        bh,
                        color=(0, 0, 0, 255),
                        batch=self._stage_batch,
                        group=lb_group,
                    )
                else:
                    _sync_attrs(bar, x=bx, y=by, width=bw, height=bh, visible=True)
            elif bar is not None and bar.visible:
                bar.visible = False

    def begin_frame(self) -> None:
        for pool in (
            self._stage_pool,
            self._rect_pool_obj,
            self._box_pool_obj,
            self._label_pool_obj,
            self._ui_sprite_pool_obj,
        ):
            pool.reset()
        self._grad_cursor = self._frame_cursor = self._ui_order = 0
        self._ui_flushed = False

    def clear(self, color: Color = BLACK) -> None:
        if self._last_clear_color != color:
            pyglet.gl.glClearColor(color.r, color.g, color.b, color.a)
            self._last_clear_color = color
        if self.window is not None:
            self.window.clear()

    def draw_item(self, item: RenderItem, *, stage_space: bool | None = None) -> None:
        """Render a single compositor item using pooled, batched sprites."""
        use_stage_space = (
            (self._dual_pass_cfg is not None) if stage_space is None else stage_space
        )
        if not use_stage_space and self._current_transform is None:
            raise RenderError(
                "draw_item called before render_compositor set the viewport transform"
            )
        if item.opacity <= 0.0 or not (item.scale_x and item.scale_y):
            return

        is_bg = item.layer == "background" or item.asset_id.startswith("bg/")
        texture = self.asset_resolver.get_texture(
            item.asset_id, 1920 if is_bg else 400, 1080 if is_bg else 800
        )
        if texture is None:
            return
        oversample = self.asset_resolver.get_oversample(item.asset_id)
        fx, fy = item.anchor.get_offset_factor()

        if use_stage_space:
            virt_h = (
                float(self._cached_virt_size[1])
                if self._cached_virt_size is not None
                else 1080.0
            )
            scale_x_mag = abs(item.scale_x) / oversample
            scale_y_mag = abs(item.scale_y) / oversample
            px, py = float(item.x), virt_h - float(item.y)
            eff_scale = min(scale_x_mag, scale_y_mag) * self._stage_scale
        else:
            assert self._current_transform is not None
            win_h = self.window.height if self.window is not None else self.height
            transform = self._current_transform
            draw_w = (texture.width / oversample) * abs(item.scale_x) * transform.scale_x
            draw_h = (texture.height / oversample) * abs(item.scale_y) * transform.scale_y
            anchor_s_x, anchor_s_y = transform.to_screen(item.x, item.y)
            px, py = anchor_s_x, win_h - anchor_s_y
            scale_x_mag = draw_w / max(1, texture.width)
            scale_y_mag = draw_h / max(1, texture.height)
            eff_scale = min(scale_x_mag, scale_y_mag) * self.pixel_ratio

        self.asset_resolver.ensure_mipmap(texture, eff_scale)

        gen = getattr(self.asset_resolver, "_cache_generation", 0)
        if gen != self._region_cache_generation:
            self._region_cache.clear()
            self._region_cache_generation = gen

        region_key = (item.asset_id, item.anchor)
        if (region := self._region_cache.get(region_key)) is None:
            tex = texture.get_texture()
            region = tex.get_region(0, 0, tex.width, tex.height)
            region.anchor_x, region.anchor_y = (
                round(texture.width * fx),
                round(texture.height * (1.0 - fy)),
            )
            self._region_cache[region_key] = region
            while len(self._region_cache) > self._max_region_cache:
                self._region_cache.popitem(last=False)
        else:
            self._region_cache.move_to_end(region_key)

        sx_dir = (-1.0 if item.flip_h else 1.0) * (-1.0 if item.scale_x < 0 else 1.0)
        sy_dir = (-1.0 if item.flip_v else 1.0) * (-1.0 if item.scale_y < 0 else 1.0)
        final_alpha = max(0.0, min(1.0, item.opacity * item.tint.a))
        target_color = (
            round(item.tint.r * 255),
            round(item.tint.g * 255),
            round(item.tint.b * 255),
            round(final_alpha * 255),
        )
        target_group = self._get_stage_group(item.z_order)

        sprite = self._stage_pool.acquire(
            lambda: pyglet.sprite.Sprite(
                region, x=px, y=py, group=target_group, batch=self._stage_batch, subpixel=True
            )
        )
        _sync_attrs(
            sprite,
            image=region,
            x=px,
            y=py,
            scale_x=sx_dir * scale_x_mag,
            scale_y=sy_dir * scale_y_mag,
            rotation=item.rotation,
            color=target_color,
            group=target_group,
            visible=True,
        )

    def end_frame(self) -> None:
        self._stage_pool.hide_unused()
        self.frame_count += 1
        if self._dual_pass_cfg is not None and self.window is not None:
            cfg = self._dual_pass_cfg
            sv = cfg["stage_viewport"]
            uv = cfg["ui_viewport"]
            pyglet.gl.glViewport(*sv)
            self.window.projection = cfg["stage_proj"]
            self._stage_batch.draw()
            pyglet.gl.glViewport(*uv)
            self.window.projection = cfg["ui_proj"]
        else:
            self._stage_batch.draw()
        # Video blits immediately, so it must paint after the queued stage
        # batch above and before the UI batch flush below. In dual-pass mode
        # the viewport/projection have already switched to the UI pass here.
        self.draw_video()
        if not self._ui_flushed and (
            self._rect_pool_obj.cursor
            or self._box_pool_obj.cursor
            or self._grad_cursor
            or self._label_pool_obj.cursor
            or self._ui_sprite_pool_obj.cursor
            or self._frame_cursor
        ):
            self.flush_ui()

    def flush_ui(self) -> None:
        if self._ui_flushed:
            return
        for pool in (
            self._rect_pool_obj,
            self._box_pool_obj,
            self._label_pool_obj,
            self._ui_sprite_pool_obj,
        ):
            pool.hide_unused()
        for i in range(self._grad_cursor, len(self._grad_pool)):
            g, _ = self._grad_pool[i]
            if g.visible:
                g.visible = False
            self._grad_pool[i] = (g, None)
        for i in range(self._frame_cursor, len(self._frame_pool)):
            vlist, grp, mode = self._frame_pool[i]
            if grp is not self._hidden_frame_group:
                self._ui_batch.migrate(vlist, mode, self._hidden_frame_group, self._ui_batch)
                self._frame_pool[i] = (vlist, self._hidden_frame_group, mode)
        if self._dual_pass_cfg is not None and self.window is not None:
            cfg = self._dual_pass_cfg
            pyglet.gl.glViewport(*cfg["ui_viewport"])
            self.window.projection = cfg["ui_proj"]
        self._ui_batch.draw()
        self._ui_flushed = True

    def render_compositor(self, compositor: Any, window_width: int, window_height: int) -> None:
        self.width, self.height = window_width, window_height
        self.pixel_ratio = self._query_pixel_ratio()
        layout = compositor.layout
        if (
            self._current_transform is None
            or self._cached_win_w != window_width
            or self._cached_win_h != window_height
            or self._cached_scale_mode != self.scale_mode
            or self._cached_virt_size != (layout.virtual_width, layout.virtual_height)
        ):
            self._update_viewport_and_letterbox(layout)
        self.begin_frame()
        if self._dual_pass_cfg is not None and self.window is not None:
            fb_w, fb_h = self._dual_pass_cfg["framebuffer_size"]
            pyglet.gl.glViewport(0, 0, max(1, fb_w), max(1, fb_h))
        self.clear(BLACK)
        items = compositor.render_list()
        self.last_frame = items
        for item in items:
            self.draw_item(item)
        # end_frame draws the stage batch, then the video, then flushes UI.
        self.end_frame()

    def _resolve_video_path(self, asset_id: str) -> Path | None:
        if self.asset_resolver is None or not hasattr(self.asset_resolver, "asset_dir"):
            return Path(asset_id) if Path(asset_id).is_file() else None
        if (base := getattr(self.asset_resolver, "asset_dir", None)) is None:
            return None
        try:
            if hasattr(self.asset_resolver, "resolve_video"):
                return self.asset_resolver.resolve_video(asset_id)
            return AssetCatalog(base).resolve_video(asset_id, error_cls=AssetSecurityError)
        except AssetSecurityError:
            return None

    def play_video(self, asset_id: str, *, skippable: bool = True) -> bool:
        self.stop_video()
        if (path := self._resolve_video_path(asset_id)) is None:
            logger.warning("Video asset not found: %r", asset_id)
            return False
        try:
            import pyglet.media

            player = pyglet.media.Player()
            player.queue(pyglet.media.load(str(path), streaming=True))
            player.play()
            self._video_player, self._video_skippable = player, skippable
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to play video %r: %s", asset_id, exc)
            self._video_player = None
            return False

    def stop_video(self) -> None:
        if self._video_player is not None:
            try:
                self._video_player.pause()
                self._video_player.delete()
            except (RuntimeError, OSError, AttributeError) as exc:
                logger.debug("Ignoring error stopping video player: %s", exc)
            self._video_player = None

    def is_video_playing(self) -> bool:
        if self._video_player is None:
            return False
        if (
            not getattr(self._video_player, "playing", False)
            or getattr(self._video_player, "source", None) is None
        ):
            self.stop_video()
            return False
        return True

    @property
    def is_video_skippable(self) -> bool:
        return self._video_skippable

    def _compute_video_rect(
        self, tex_w: float, tex_h: float, win_w: float, win_h: float
    ) -> tuple[float, float, float, float]:
        if tex_w <= 0.0 or tex_h <= 0.0 or win_w <= 0.0 or win_h <= 0.0:
            return (0.0, 0.0, win_w, win_h)
        if self.scale_mode == ScaleMode.STRETCH:
            return (0.0, 0.0, win_w, win_h)
        scale = (
            max(win_w / tex_w, win_h / tex_h)
            if self.scale_mode == ScaleMode.CROP
            else min(win_w / tex_w, win_h / tex_h)
        )
        dw, dh = tex_w * scale, tex_h * scale
        return ((win_w - dw) * 0.5, (win_h - dh) * 0.5, dw, dh)

    def draw_video(self) -> bool:
        if not self.is_video_playing():
            return False
        try:
            if (tex := getattr(self._video_player, "texture", None)) is None:
                return True
            win_w = float(self.window.width if self.window is not None else self.width)
            win_h = float(self.window.height if self.window is not None else self.height)
            dx, dy, dw, dh = self._compute_video_rect(
                float(getattr(tex, "width", win_w)),
                float(getattr(tex, "height", win_h)),
                win_w,
                win_h,
            )
            tex.blit(dx, dy, width=dw, height=dh)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Video playback error; stopping video: %s", exc)
            self.stop_video()
            return False

    def __len__(self) -> int:
        return len(self.last_frame)

    def __repr__(self) -> str:
        return f"PygletRenderer(width={self.width}, height={self.height}, frame_count={self.frame_count}, last_frame_items={len(self.last_frame)})"

    def _flip_y(self, y: float, extent: float = 0.0) -> float:
        return float(self.window.height if self.window is not None else self.height) - y - extent

    def _snap_coord(self, coord: float) -> float:
        ratio = self.pixel_ratio if self.pixel_ratio > 0.0 else 1.0
        return round(coord * ratio) / ratio

    def _snap_rect(
        self, x: float, y: float, width: float, height: float, min_size: float = 0.0
    ) -> tuple[float, float, float, float]:
        r_left = self._snap_coord(x)
        r_top = self._snap_coord(y)
        r_right = self._snap_coord(x + width)
        r_bottom = self._snap_coord(y + height)
        w, h = max(min_size, float(r_right - r_left)), max(min_size, float(r_bottom - r_top))
        return float(r_left), self._flip_y(float(r_top), h), w, h

    def _next_ui_group(self) -> Group:
        group = self._get_ui_group(self._ui_order)
        self._ui_order += 1
        return group

    def _draw_box(
        self,
        fx: float,
        fy: float,
        w: float,
        h: float,
        bw: float,
        col_rgba: tuple[int, int, int, int],
    ) -> None:
        group = self._next_ui_group()
        box = self._box_pool_obj.acquire(
            lambda: Box(
                fx, fy, w, h, thickness=bw, color=col_rgba, batch=self._ui_batch, group=group
            )
        )
        _sync_attrs(
            box,
            x=fx,
            y=fy,
            width=w,
            height=h,
            thickness=bw,
            color=col_rgba,
            group=group,
            visible=True,
        )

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
    ) -> None:
        fx, fy, w, h = self._snap_rect(x, y, width, height)
        col_rgba, group = color.to_rgba_bytes(), self._next_ui_group()
        rect = self._rect_pool_obj.acquire(
            lambda: Rectangle(fx, fy, w, h, color=col_rgba, batch=self._ui_batch, group=group)
        )
        _sync_attrs(rect, x=fx, y=fy, width=w, height=h, color=col_rgba, group=group, visible=True)
        if border_color is not None and border_width > 0.0:
            self._draw_box(fx, fy, w, h, float(border_width), border_color.to_rgba_bytes())

    def draw_gradient_rect(
        self, x: float, y: float, width: float, height: float, top_color: Color, bottom_color: Color
    ) -> None:
        fx, fy, w, h = self._snap_rect(x, y, width, height, min_size=1.0)
        group = self._next_ui_group()
        bot_rgba, top_rgba = bottom_color.to_rgba_bytes(), top_color.to_rgba_bytes()
        grad_colors = (top_rgba, bot_rgba)
        if self._grad_cursor < len(self._grad_pool):
            rect, last_colors = self._grad_pool[self._grad_cursor]
        else:
            rect = Rectangle(fx, fy, w, h, color=bot_rgba, batch=self._ui_batch, group=group)
            last_colors = None
            self._grad_pool.append((rect, last_colors))
        idx = self._grad_cursor
        self._grad_cursor += 1
        group_changed, was_hidden = rect.group is not group, not rect.visible
        _sync_attrs(rect, x=fx, y=fy, width=w, height=h, group=group, visible=True)
        if last_colors != grad_colors or group_changed or was_hidden:
            bot, top = list(bot_rgba), list(top_rgba)
            vlist: Any = rect._vertex_list
            vlist.colors[:] = (
                (bot + bot + top + top)
                if len(vlist.colors) // 4 == 4
                else (bot + bot + top + bot + top + top)
            )
            self._grad_pool[idx] = (rect, grad_colors)

    def draw_text(
        self,
        x: float,
        y: float,
        text: str,
        *,
        font_size: int = 14,
        color: Color = WHITE,
        bold: bool = False,
        italic: bool = False,
        anchor_x: str = "left",
        anchor_y: str = "top",
        cache: bool = True,
        font_family: str | None = None,
        dpi_scale: float | None = None,
    ) -> None:
        ax: Literal["left", "center", "right"] = (
            "center" if anchor_x == "center" else ("right" if anchor_x == "right" else "left")
        )
        ay: Literal["top", "bottom", "center", "baseline"] = (
            "center" if anchor_y == "middle" else ("bottom" if anchor_y == "bottom" else "top")
        )
        ratio = dpi_scale if (dpi_scale is not None and dpi_scale > 0.0) else self.pixel_ratio
        target_dpi = max(1, round(96.0 * ratio))
        snapped_x = round(float(x) * ratio) / ratio
        snapped_y = round(self._flip_y(y) * ratio) / ratio
        fx = snapped_x * ratio if ratio != 1.0 else snapped_x
        fy = snapped_y * ratio if ratio != 1.0 else snapped_y
        weight_str = "bold" if bold else "normal"
        col_rgba = color.to_rgba_bytes()
        order = self._ui_order
        self._ui_order += 1
        group: Group = (
            self._get_hidpi_text_group(order, ratio)
            if ratio != 1.0
            else self._get_ui_group(order)
        )
        target_font = (
            font_family
            if (font_family and font_family not in ("sans-serif", "default"))
            else self._ui_font_name()
        )
        idx = self._label_pool_obj.cursor
        if idx < len(self._label_pool):
            label, last_group = self._label_pool[idx], self._label_groups[idx]
            self._label_pool_obj.cursor += 1
        else:
            label = self._label_pool_obj.acquire(
                lambda: Label(
                    text,
                    font_name=target_font,
                    font_size=font_size,
                    dpi=target_dpi,
                    weight=weight_str,
                    italic=italic,
                    x=fx,
                    y=fy,
                    anchor_x=ax,
                    anchor_y=ay,
                    color=col_rgba,
                    batch=self._ui_batch,
                    group=group,
                )
            )
            last_group = group
            self._label_groups.append(last_group)
        if hasattr(label, "dpi") and label.dpi != target_dpi:
            label.dpi = target_dpi
        _sync_attrs(
            label,
            text=text,
            font_name=target_font,
            font_size=font_size,
            weight=weight_str,
            italic=italic,
            x=fx,
            y=fy,
            anchor_x=ax,
            anchor_y=ay,
            color=col_rgba,
            visible=True,
        )
        if last_group is not group:
            label.group = group
            self._label_groups[idx] = group

    def draw_image(
        self,
        asset_id: str,
        x: float,
        y: float,
        width: float,
        height: float,
        *,
        tint: Color = WHITE,
        anchor_x: str = "left",
        anchor_y: str = "top",
    ) -> None:
        target_w, target_h = max(1, round(width)), max(1, round(height))
        if (texture := self.asset_resolver.get_texture(asset_id, target_w, target_h)) is None:
            return
        oversample = self.asset_resolver.get_oversample(asset_id)
        sx = target_w / max(1, texture.width)
        sy = target_h / max(1, texture.height)
        self.asset_resolver.ensure_mipmap(texture, min(sx, sy) * self.pixel_ratio)
        dest_x, dest_y = float(x), float(y)
        if anchor_x == "center":
            dest_x -= target_w / 2.0
        elif anchor_x == "right":
            dest_x -= target_w
        if anchor_y == "middle":
            dest_y -= target_h / 2.0
        elif anchor_y == "bottom":
            dest_y -= target_h
        fy = self._flip_y(dest_y, target_h)
        target_color = tint.to_rgba_bytes() if tint != WHITE else (255, 255, 255, 255)
        group = self._next_ui_group()
        sprite = self._ui_sprite_pool_obj.acquire(
            lambda: pyglet.sprite.Sprite(texture, x=dest_x, y=fy, batch=self._ui_batch, group=group)
        )
        _sync_attrs(
            sprite,
            image=texture,
            x=dest_x,
            y=fy,
            scale_x=sx,
            scale_y=sy,
            color=target_color,
            group=group,
            visible=True,
        )
        _ = oversample

    def draw_frame(
        self,
        frame: Frame | str,
        x: float = 0.0,
        y: float = 0.0,
        width: float = 0.0,
        height: float = 0.0,
        *,
        left: float = 0.0,
        right: float = 0.0,
        top: float = 0.0,
        bottom: float = 0.0,
        tint: Color = WHITE,
        oversample: float = 1.0,
    ) -> None:
        """Render a 9-slice ``Frame`` primitive into the retained UI batch."""
        f = (
            frame
            if isinstance(frame, Frame)
            else Frame(
                asset_id=frame,
                x=x,
                y=y,
                width=width,
                height=height,
                left=left,
                right=right,
                top=top,
                bottom=bottom,
                tint=tint,
                oversample=oversample,
            )
        )
        if f.width <= 0.0 or f.height <= 0.0:
            return
        os_val = f.oversample if f.oversample != 1.0 else self.asset_resolver.get_oversample(f.asset_id)
        texture = self.asset_resolver.get_texture(
            f.asset_id, max(1, round(f.width * os_val)), max(1, round(f.height * os_val))
        )
        if texture is None:
            return
        tex = texture.get_texture()
        patches = compute_nine_slice_patches(
            f.x,
            f.y,
            f.width,
            f.height,
            float(tex.width),
            float(tex.height),
            f.left,
            f.right,
            f.top,
            f.bottom,
            oversample=os_val,
        )
        if not patches:
            return

        order = self._ui_order
        self._ui_order += 1
        program = pyglet.sprite.get_default_shader()
        target_group = _TexturedFrameGroup(order, tex, program, parent=self._ui_root_group)

        tc = tex.tex_coords
        u0, v_bot_gl, r_tc = float(tc[0]), float(tc[1]), float(tc[2])
        u1, v_top_gl = float(tc[6]), float(tc[7])
        du = u1 - u0
        dv = v_top_gl - v_bot_gl
        tw, th = float(tex.width), float(tex.height)
        rgba = f.tint.to_rgba_bytes()

        # Build up to 9 quads (padded to fixed 9-quad / 36-vert / 54-index mesh for in-place reuse)
        pos_data: list[float] = []
        tc_data: list[float] = []
        col_data: list[int] = []
        idx_data: list[int] = []
        for q_idx in range(9):
            base_v = q_idx * 4
            idx_data.extend((base_v, base_v + 1, base_v + 2, base_v, base_v + 2, base_v + 3))
            if q_idx < len(patches):
                sx, sy, sw, sh, dx, dy, dw, dh = patches[q_idx]
                gl_y0 = self._flip_y(dy, dh)
                gl_y1 = gl_y0 + dh
                pu0 = u0 + (sx / tw) * du
                pu1 = u0 + ((sx + sw) / tw) * du
                pv_top = v_top_gl - (sy / th) * dv
                pv_bot = v_top_gl - ((sy + sh) / th) * dv
                pos_data.extend(
                    (
                        dx, gl_y0, 0.0,
                        dx + dw, gl_y0, 0.0,
                        dx + dw, gl_y1, 0.0,
                        dx, gl_y1, 0.0,
                    )
                )
                tc_data.extend(
                    (
                        pu0, pv_bot, r_tc,
                        pu1, pv_bot, r_tc,
                        pu1, pv_top, r_tc,
                        pu0, pv_top, r_tc,
                    )
                )
                col_data.extend(rgba * 4)
            else:
                pos_data.extend((0.0,) * 12)
                tc_data.extend((0.0,) * 12)
                col_data.extend((0, 0, 0, 0) * 4)

        mode = pyglet.gl.GL_TRIANGLES
        if self._frame_cursor < len(self._frame_pool):
            vlist, cur_group, cur_mode = self._frame_pool[self._frame_cursor]
            if cur_group != target_group:
                self._ui_batch.migrate(vlist, cur_mode, target_group, self._ui_batch)
                self._frame_pool[self._frame_cursor] = (vlist, target_group, cur_mode)
            vlist.position[:] = pos_data
            vlist.tex_coords[:] = tc_data
            vlist.colors[:] = col_data
        else:
            vlist = program.vertex_list_indexed(
                36,
                mode,
                idx_data,
                self._ui_batch,
                target_group,
                position=("f", pos_data),
                colors=("Bn", col_data),
                tex_coords=("f", tc_data),
                translate=("f", (0.0, 0.0, 0.0) * 36),
                scale=("f", (1.0, 1.0) * 36),
                rotation=("f", (0.0,) * 36),
            )
            self._frame_pool.append((vlist, target_group, mode))
        self._frame_cursor += 1

    def register_bundled_fonts(self, asset_dir: str | Path | None) -> list[Path]:
        """Register bundled font files under *asset_dir* with Pyglet.

        Scans ``<asset_dir>/fonts`` first, then ``<asset_dir>/assets/fonts``
        (packaging stages fonts to the latter under an export root, while a
        loose ``assets`` directory carries them under the former). Each font
        file is passed to ``pyglet.font.add_file``; files Pyglet cannot load
        are logged and skipped. Returns the paths newly registered by this
        call (already-registered files are not registered twice).
        """
        if asset_dir is None:
            return []
        if not hasattr(self, "_registered_font_paths"):
            self._registered_font_paths = set()
        if not hasattr(self, "_bundled_font_paths"):
            self._bundled_font_paths = []
        if not hasattr(self, "_bundled_font_family"):
            self._bundled_font_family = None
        base = Path(asset_dir)
        search_dirs = [base / "fonts", base / "assets" / "fonts"]
        if base.name.lower() == "fonts":
            search_dirs.append(base)
        candidates: list[Path] = []
        seen_paths: set[Path] = set()
        for font_dir in search_dirs:
            if not font_dir.is_dir():
                continue
            for font_path in sorted(font_dir.rglob("*")):
                if not font_path.is_file() or font_path.suffix.lower() not in _FONT_EXTENSIONS:
                    continue
                try:
                    key = font_path.resolve()
                except OSError:
                    key = font_path
                if key in seen_paths:
                    continue
                seen_paths.add(key)
                candidates.append(font_path)
        registered: list[Path] = []
        for font_path in candidates:
            try:
                key = font_path.resolve()
            except OSError:
                key = font_path
            if key in self._registered_font_paths:
                continue
            try:
                pyglet.font.add_file(str(font_path))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to register bundled font %s: %s", font_path, exc)
                continue
            self._registered_font_paths.add(key)
            self._bundled_font_paths.append(font_path)
            registered.append(font_path)
            if self._bundled_font_family is None:
                self._bundled_font_family = self._discover_bundled_font_family(font_path)
        return registered

    @staticmethod
    def _discover_bundled_font_family(font_path: Path) -> str:
        """Best-effort face-family lookup for *font_path*, falling back to its stem."""
        try:
            from pyglet.font.freetype import FreeTypeFace

            face = FreeTypeFace.from_file(str(font_path))
            family = str(getattr(face, "family_name", "") or "").strip()
            if family:
                return family
        except Exception:  # noqa: BLE001, S110
            pass
        return font_path.stem

    @property
    def font_family(self) -> str:
        """UI font family (first bundled font's family, else ``"sans-serif"``)."""
        return self._ui_font_name()

    def _ui_font_name(self) -> str:
        family: str | None = getattr(self, "_bundled_font_family", None)
        return family or "sans-serif"

    def measure_text(
        self,
        text: str,
        *,
        font_size: int = 14,
        bold: bool = False,
        italic: bool = False,
        cache: bool = True,
        font_family: str | None = None,
    ) -> tuple[float, float]:
        target_font = (
            font_family
            if (font_family and font_family not in ("sans-serif", "default"))
            else self._ui_font_name()
        )
        return _cached_measure_text(target_font, font_size, bold, italic, text)

    _cached_measure_text = staticmethod(_cached_measure_text)

    def save_frame(self, path: str | Path, **kwargs: Any) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            if self.window is not None:
                self.window.switch_to()
            pyglet.image.get_buffer_manager().get_color_buffer().save(str(target))
        except Exception:  # noqa: BLE001
            target.write_bytes(EMPTY_PNG_1X1)
