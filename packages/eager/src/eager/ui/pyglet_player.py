"""Interactive Pyglet window shell driving a :class:`GameSession`."""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    import pyglet

    pyglet.options.dpi_scaling = "platform"  # pyright: ignore[reportAttributeAccessIssue]
    pyglet.options.text_antialiasing = True

    from pyglet.graphics import Batch
    from pyglet.math import Mat4
    from pyglet.window import key, mouse
except ImportError as err:
    msg = (
        "Pyglet is not installed. Install with 'pip install eager[gui]' or 'pip install pyglet'."
    )
    raise ImportError(msg) from err

from eager.backends.renderers.pyglet import PygletRenderer
from eager.core.events import InputAction, normalize_keysym
from eager.core.layout import LayoutResolver
from eager.core.types import ScaleMode

logger = logging.getLogger(__name__)
__all__ = ["PygletPlayer", "compute_stage_projection", "get_platform_ui_scale"]


def _parse_xft_dpi() -> float | None:
    if not os.environ.get("DISPLAY"):
        return None
    try:
        out = subprocess.check_output(
            ["xrdb", "-query"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=0.25,
        )
        for line in out.splitlines():
            if line.lower().startswith("xft.dpi:"):
                val = float(line.split(":", 1)[1].strip())
                if val > 0.0:
                    return val / 96.0
    except Exception:  # noqa: BLE001, S110
        pass
    return None


def get_platform_ui_scale(window: Any = None) -> float:
    """Return the OS physical UI scale factor (e.g. ``1.5`` or ``2.0`` on HiDPI displays)."""
    if window is not None and hasattr(window, "get_pixel_ratio"):
        try:
            pr = float(window.get_pixel_ratio())
            if pr > 1.0:
                return pr
        except (AttributeError, TypeError, ValueError):
            pass

    if sys.platform == "win32":
        hwnd = getattr(window, "_hwnd", None) if window is not None else None
        if hwnd:
            try:
                user32 = getattr(ctypes, "windll", None)
                if user32 is not None and hasattr(user32.user32, "GetDpiForWindow"):
                    dpi = float(user32.user32.GetDpiForWindow(hwnd))
                    if dpi > 0.0:
                        return dpi / 96.0
            except Exception:  # noqa: BLE001, S110
                pass
    elif sys.platform.startswith("linux"):
        for var in ("GDK_SCALE", "QT_SCALE_FACTOR"):
            raw = os.environ.get(var)
            if raw:
                try:
                    val = float(raw)
                    if val > 0.0:
                        dpi_mult = 1.0
                        if var == "GDK_SCALE" and (gdk_dpi := os.environ.get("GDK_DPI_SCALE")):
                            try:
                                dpi_mult = max(0.25, float(gdk_dpi))
                            except ValueError:
                                pass
                        return val * dpi_mult
                except ValueError:
                    pass
        if (xft_scale := _parse_xft_dpi()) is not None:
            return xft_scale

    if window is not None and hasattr(window, "dpi"):
        try:
            wdpi = float(window.dpi)
            if wdpi > 0.0:
                return wdpi / 96.0
        except (AttributeError, TypeError, ValueError):
            pass
    return 1.0


def compute_stage_projection(
    virt_w: int,
    virt_h: int,
    fb_w: int,
    fb_h: int,
    scale_mode: ScaleMode,
) -> tuple[tuple[int, int, int, int], Mat4, tuple[float, float, float, float]]:
    """Compute ``(stage_viewport, stage_proj, proj_bounds)`` in physical framebuffer pixels."""
    vw = max(1.0, float(virt_w))
    vh = max(1.0, float(virt_h))
    fw = max(1, int(fb_w))
    fh = max(1, int(fb_h))

    if scale_mode == ScaleMode.STRETCH:
        bounds = (0.0, vw, 0.0, vh)
        viewport = (0, 0, fw, fh)
    elif scale_mode == ScaleMode.CROP:
        scale = max(float(fw) / vw, float(fh) / vh)
        crop_w = float(fw) / scale
        crop_h = float(fh) / scale
        left = (vw - crop_w) * 0.5
        bottom = (vh - crop_h) * 0.5
        bounds = (left, left + crop_w, bottom, bottom + crop_h)
        viewport = (0, 0, fw, fh)
    else:
        trans = LayoutResolver(int(vw), int(vh)).compute_viewport_transform(
            fw, fh, mode=scale_mode
        )
        vx = max(0, round(trans.offset_x))
        vy = max(0, round(float(fh) - trans.offset_y - trans.viewport_height))
        v_w = max(1, round(trans.viewport_width))
        v_h = max(1, round(trans.viewport_height))
        viewport = (vx, vy, v_w, v_h)
        bounds = (0.0, vw, 0.0, vh)

    proj = Mat4.orthogonal_projection(bounds[0], bounds[1], bounds[2], bounds[3], -1.0, 1.0)
    return viewport, proj, bounds


class PygletPlayer(pyglet.window.Window):
    """Thin Pyglet window shell driving a :class:`GameSession`."""

    def __init__(
        self,
        *,
        session: Any,
        width: int = 1280,
        height: int = 720,
        title: str = "Eager Visual Novel (Pyglet)",
        asset_dir: str | Path | None = None,
        scale_mode: ScaleMode = ScaleMode.LETTERBOX,
        vsync: bool = True,
        visible: bool = True,
        uncapped: bool = False,
        watch_paths: list[Path] | None = None,
    ) -> None:
        if uncapped:
            vsync = False
        pyglet.options.dpi_scaling = "platform"  # pyright: ignore[reportAttributeAccessIssue]
        pyglet.options.text_antialiasing = True
        super().__init__(
            width=width, height=height, caption=title, resizable=True, vsync=vsync, visible=False
        )
        self.session: Any = session
        self.watch_paths: list[Path] = [Path(p) for p in watch_paths] if watch_paths else []
        self._watch_mtimes: dict[Path, int | None] = {
            path: self._watch_path_mtime(path) for path in self.watch_paths
        }
        self.uncapped: bool = uncapped
        self._closing = self._quit_dispatched = False
        self._fullscreen_toggle_failed = False
        self._ui_batch = Batch()
        resolved_asset_dir = (
            asset_dir if asset_dir is not None else getattr(session, "asset_dir", None)
        )
        self.renderer = PygletRenderer(
            width=width,
            height=height,
            asset_dir=resolved_asset_dir,
            scale_mode=scale_mode,
            window=self,
            ui_batch=self._ui_batch,
        )
        self.logical_size: tuple[int, int] = (width, height)
        self.framebuffer_size: tuple[int, int] = (width, height)
        self.pixel_ratio: float = 1.0
        self.ui_scale: float = 1.0
        self.stage_viewport: tuple[int, int, int, int] = (0, 0, width, height)
        self.stage_proj: Mat4 = Mat4.orthogonal_projection(0.0, 1920.0, 0.0, 1080.0, -1.0, 1.0)
        self.stage_proj_bounds: tuple[float, float, float, float] = (0.0, 1920.0, 0.0, 1080.0)
        self.ui_proj: Mat4 = Mat4.orthogonal_projection(
            0.0, float(width), 0.0, float(height), -1.0, 1.0
        )
        self._update_projections(width, height)
        bounds = (
            self.renderer._current_transform.dest_rect
            if self.renderer._current_transform is not None
            else None
        )
        if getattr(session, "overlay", None) is not None:
            session.overlay.set_viewport(width, height, bounds=bounds)
        session.set_window_hooks(
            on_quit=self._on_session_quit, on_fullscreen=self.toggle_fullscreen
        )
        if visible:
            self.set_visible(True)
        screens = getattr(session, "screens", None)
        if not (screens.is_active if screens is not None else False):
            session.advance()
        if uncapped:
            pyglet.clock.schedule(self.tick)
        else:
            pyglet.clock.schedule_interval(self.tick, 1.0 / 60.0)
        if self.watch_paths:
            pyglet.clock.schedule_interval(self._check_watched_paths, 0.5)
        self._controller_manager: Any = None
        self._controllers: list[Any] = []
        self._init_controllers()
        logger.debug("PygletPlayer initialized (%dx%d, uncapped=%s)", width, height, uncapped)

    def _init_controllers(self) -> None:
        """Attach available gamepads/controllers via pyglet.input.ControllerManager."""
        btn_map = {
            "a": InputAction.CONFIRM,
            "b": InputAction.CANCEL,
            "start": InputAction.GAME_MENU,
            "dpup": InputAction.NAV_UP,
            "dpdown": InputAction.NAV_DOWN,
            "dpleft": InputAction.NAV_LEFT,
            "dpright": InputAction.NAV_RIGHT,
            "leftshoulder": InputAction.ROLLBACK,
            "rightshoulder": InputAction.ROLL_FORWARD,
        }
        try:
            import pyglet.input

            mgr = pyglet.input.ControllerManager()
            self._controller_manager = mgr
            for ctrl in mgr.get_controllers():
                ctrl.open()

                def _on_btn(_controller: Any, button: str, _mgr: Any = None) -> None:
                    if (act := btn_map.get(str(button).lower())) is not None:
                        self.session.handle_input(act)

                ctrl.push_handlers(on_button_press=_on_btn)
                self._controllers.append(ctrl)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Gamepad initialization skipped: %s", exc)

    def _virtual_stage_size(self) -> tuple[int, int]:
        comp = getattr(self.session, "compositor", None)
        if comp is not None and getattr(comp, "layout", None) is not None:
            return (int(comp.layout.virtual_width), int(comp.layout.virtual_height))
        if self.renderer._cached_virt_size is not None:
            return self.renderer._cached_virt_size
        return (1920, 1080)

    def _update_projections(self, width: int, height: int) -> None:
        win_w = max(1, int(width))
        win_h = max(1, int(height))
        pr = float(self.get_pixel_ratio()) if hasattr(self, "get_pixel_ratio") else 1.0
        if pr <= 0.0:
            pr = 1.0
        if hasattr(self, "get_size") and hasattr(self, "get_framebuffer_size") and self.get_size() == (win_w, win_h):
            fb_w, fb_h = self.get_framebuffer_size()
            fb_w, fb_h = max(1, int(fb_w)), max(1, int(fb_h))
        else:
            fb_w, fb_h = max(1, round(win_w * pr)), max(1, round(win_h * pr))
        self.logical_size = (win_w, win_h)
        self.framebuffer_size = (fb_w, fb_h)
        self.pixel_ratio = pr
        self.ui_scale = get_platform_ui_scale(self)

        virt_w, virt_h = self._virtual_stage_size()
        stage_vp, stage_proj, proj_bounds = compute_stage_projection(
            virt_w, virt_h, fb_w, fb_h, self.renderer.scale_mode
        )
        self.stage_viewport = stage_vp
        self.stage_proj = stage_proj
        self.stage_proj_bounds = proj_bounds
        self.ui_proj = Mat4.orthogonal_projection(0.0, float(win_w), 0.0, float(win_h), -1.0, 1.0)
        self.renderer.set_dual_pass_projections(
            stage_viewport=stage_vp,
            stage_proj=stage_proj,
            ui_viewport=(0, 0, fb_w, fb_h),
            ui_proj=self.ui_proj,
            framebuffer_size=(fb_w, fb_h),
            pixel_ratio=pr,
        )

    def _ui_coords(self, x: int, y: int) -> tuple[float, float]:
        return (float(x), float(self.logical_size[1] - y))

    def screen_to_stage(self, x: float, y: float, *, top_down: bool = False) -> tuple[float, float]:
        """Convert logical window mouse coordinates to virtual stage coordinates."""
        win_h = self.logical_size[1]
        py_gl = float(win_h - y) if top_down else float(y)
        px = float(x) * self.pixel_ratio
        py = py_gl * self.pixel_ratio
        vx, vy, vw, vh = self.stage_viewport
        nx = (px - float(vx)) / max(1.0, float(vw))
        ny = (py - float(vy)) / max(1.0, float(vh))
        left, right, bottom, top = self.stage_proj_bounds
        stage_x = left + nx * (right - left)
        stage_y_gl = bottom + ny * (top - bottom)
        _, virt_h = self._virtual_stage_size()
        return (stage_x, float(virt_h) - stage_y_gl)

    @property
    def current_speaker(self) -> str | None:
        return self.session.director.ui_state.speaker

    @property
    def current_text(self) -> str:
        return self.session.director.ui_state.text

    @property
    def active_choice_prompt(self) -> Any:
        return self.session.active_choice_prompt

    @property
    def is_finished(self) -> bool:
        return self.session.is_finished

    def make_choice(self, choice_index: int) -> None:
        self.session.choose(choice_index)

    def rollback(self) -> bool:
        return bool(self.session.rollback())

    @staticmethod
    def _watch_path_mtime(path: Path) -> int | None:
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return None

    def _check_watched_paths(self, dt: float = 0.0) -> None:
        """Poll watched paths for mtime changes and hot-reload the script on change."""
        del dt  # clock callback argument; polling is mtime-driven
        if not self.watch_paths:
            return
        changed = False
        for path in self.watch_paths:
            mtime = self._watch_path_mtime(path)
            if mtime != self._watch_mtimes.get(path):
                # Record before reloading so a failing edit is retried only
                # when the file changes again, not on every poll.
                self._watch_mtimes[path] = mtime
                changed = True
        if not changed:
            return
        reload_script = getattr(self.session, "reload_script", None)
        if not callable(reload_script):
            logger.warning("Script watch detected a change but session has no reload_script()")
            return
        try:
            reloaded = reload_script()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Script watch reload failed: %s", exc)
            return
        if reloaded is False:
            logger.warning(
                "Script watch reload failed for watched path(s): %s", self.watch_paths
            )

    def tick(self, dt: float) -> None:
        self.session.update(min(dt, 0.1))

    def advance_story(self) -> None:
        self.session.advance()
        self.session.overlay.sync(self.session.director.ui_state, self.session.active_choice_prompt)

    def toggle_fullscreen(self) -> bool:
        """Toggle fullscreen mode and return True on success."""
        self._fullscreen_toggle_failed = False
        try:
            self.set_fullscreen(not self.fullscreen)
            if self.session.preferences is not None:
                self.session.preferences.fullscreen = bool(self.fullscreen)
                self.session.save_preferences()
        except Exception:  # noqa: BLE001
            self._fullscreen_toggle_failed = True
        return not self._fullscreen_toggle_failed

    def on_resize(self, width: int, height: int) -> Any:
        bounds = None
        if getattr(self, "renderer", None) is not None:
            self._update_projections(width, height)
            self.renderer.on_resize(width, height)
            if self.renderer._current_transform is not None:
                bounds = self.renderer._current_transform.dest_rect
        if getattr(self.session, "overlay", None) is not None:
            self.session.overlay.set_viewport(width, height, bounds=bounds)
        screens = getattr(self.session, "screens", None)
        if screens is not None:
            screens.set_viewport(width, height, bounds=bounds)
        return pyglet.event.EVENT_HANDLED

    def _on_session_quit(self) -> None:
        self._quit_dispatched = True
        self.close()

    def close(self) -> None:
        if getattr(self, "_closing", False):
            return
        self._closing = True
        try:
            if not getattr(self, "_quit_dispatched", False):
                self._quit_dispatched = True
                if self.session is not None:
                    self.session.request_quit()
        finally:
            pyglet.clock.unschedule(self.tick)
            if getattr(self, "watch_paths", None):
                pyglet.clock.unschedule(self._check_watched_paths)
            for ctrl in getattr(self, "_controllers", ()):
                try:
                    ctrl.close()
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Controller close failed: %s", exc)
            if hasattr(self, "_controllers"):
                self._controllers.clear()
            if self.session is not None:
                self.session.set_window_hooks(on_quit=None, on_fullscreen=None)
            audio = getattr(self.session, "audio", None)
            if audio is not None:
                audio.shutdown()
            super().close()

    def run(self) -> None:
        pyglet.app.run(interval=0.0) if self.uncapped else pyglet.app.run()

    def on_draw(self) -> None:
        win_w, win_h = self.logical_size
        self.renderer.set_dual_pass_projections(
            stage_viewport=self.stage_viewport,
            stage_proj=self.stage_proj,
            ui_viewport=(0, 0, self.framebuffer_size[0], self.framebuffer_size[1]),
            ui_proj=self.ui_proj,
            framebuffer_size=self.framebuffer_size,
            pixel_ratio=self.pixel_ratio,
        )
        self.session.draw(self.renderer, win_w, win_h)

    def on_mouse_motion(self, x: int, y: int, dx: int, dy: int) -> None:
        ux, uy = self._ui_coords(x, y)
        self.session.handle_input(InputAction.POINTER_MOVE, x=ux, y=uy)

    def on_mouse_drag(self, x: int, y: int, dx: int, dy: int, buttons: int, modifiers: int) -> None:
        ux, uy = self._ui_coords(x, y)
        self.session.handle_input(InputAction.POINTER_MOVE, x=ux, y=uy)

    def on_mouse_press(self, x: int, y: int, button: int, modifiers: int) -> None:
        if button == mouse.RIGHT:
            self.session.handle_input(InputAction.GAME_MENU)
        elif button == mouse.LEFT:
            ux, uy = self._ui_coords(x, y)
            self.session.handle_input(InputAction.POINTER_CLICK, x=ux, y=uy)
        self.session.overlay.sync(self.session.director.ui_state, self.session.active_choice_prompt)

    def on_mouse_release(self, x: int, y: int, button: int, modifiers: int) -> None:
        if button == mouse.LEFT:
            ux, uy = self._ui_coords(x, y)
            self.session.handle_input(InputAction.POINTER_RELEASE, x=ux, y=uy)

    def on_key_press(self, symbol: int, modifiers: int) -> None:
        self.session.handle_key_press(
            key.symbol_string(symbol), is_shift=bool(modifiers & key.MOD_SHIFT)
        )

    def on_text(self, text: str) -> None:
        if getattr(self.session, "active_text_input", None) is None:
            return
        for ch in text:
            if ch.isprintable() and ch not in ("\r", "\n"):
                self.session.handle_input(InputAction.TEXT_CHAR, text=ch)

    def on_key_release(self, symbol: int, modifiers: int) -> None:
        keymap = getattr(self.session, "keymap", None)
        if keymap is not None:
            action = keymap.map_key(normalize_keysym(key.symbol_string(symbol)))
            if action in (InputAction.SKIP_RELEASE, InputAction.SKIP_HOLD):
                self.session.handle_input(InputAction.SKIP_RELEASE)

    def on_mouse_scroll(self, x: int, y: int, scroll_x: float, scroll_y: float) -> None:
        self.session.handle_input(InputAction.SCROLL, dy=scroll_y)
