"""Built-in screens: TitleScreen, GameMenuScreen, SaveLoadScreen, PreferencesScreen, HistoryScreen."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from typing import Any as GameSessionProtocol

from eager.backends.types import UIDrawBackend
from eager.core.layout import scale_font_size
from eager.core.text import get_wrapped_lines, parse_text_tags
from eager.core.types import Color, Rect
from eager.ui.components import TextAnchor
from eager.ui.screens.screen import Screen
from eager.ui.screens.widgets import Button, Grid, Label, SaveSlotButton, Slider

_BG_COLOR = Color(0.05, 0.06, 0.09, 0.94)
_PRIMARY_COLOR = Color(0.24, 0.48, 0.88, 1.0)
_ACCENT_COLOR = Color(0.95, 0.86, 0.62, 1.0)
_TEXT_COLOR = Color(0.94, 0.95, 0.97, 1.0)
_MUTED_TEXT_COLOR = Color(0.65, 0.68, 0.72, 0.60)
_BUTTON_FILL = Color(0.08, 0.10, 0.14, 0.90)
_BUTTON_HOVER = Color(0.16, 0.20, 0.28, 0.96)
_BUTTON_BORDER = Color(1.0, 1.0, 1.0, 0.14)
_BUTTON_TEXT = Color(0.94, 0.95, 0.97, 1.0)
_TITLE_FONT_SIZE = 36
_FONT_SIZE = 16


def _prompt_confirm(
    session: GameSessionProtocol | None,
    message: str,
    on_confirm: Callable[[], None],
) -> None:
    """Show ConfirmModalScreen if registered on ``session.screens``, else execute ``on_confirm``."""
    screens = getattr(session, "screens", None) if session is not None else None
    registered = getattr(screens, "screens", None) if screens is not None else None
    confirm_scr = registered.get("confirm") if isinstance(registered, dict) else None
    if confirm_scr is not None and hasattr(confirm_scr, "configure") and screens is not None:
        confirm_scr.configure(message, on_confirm)
        screens.show("confirm", session)
    else:
        on_confirm()


class TitleScreen(Screen):
    """Main menu screen (Start Game, Load Game, Preferences, Quit)."""

    def __init__(
        self,
        title: str = "Eager Visual Novel",
        viewport_width: int = 1280,
        viewport_height: int = 720,
    ) -> None:
        super().__init__("title", viewport_width=viewport_width, viewport_height=viewport_height)
        self.dismissible = False
        self.title: str = title
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        """Recompute button dimensions and positions based on current viewport size."""
        vw = float(self.viewport_width)
        vh = float(self.viewport_height)

        btn_w = vw * (300.0 / 1280.0)
        btn_h = vh * (48.0 / 720.0)
        btn_x = (vw - btn_w) / 2.0
        start_y = vh * (280.0 / 720.0)
        spacing_y = vh * (60.0 / 720.0)

        def start_game() -> None:
            if self.session is not None:
                screens = getattr(self.session, "screens", None)
                if screens is not None:
                    screens.hide_all(self.session)
                if hasattr(self.session, "mode"):
                    self.session.mode = "game"
                has_started = bool(getattr(self.session, "has_started", False))
                if getattr(self.session, "is_finished", False) or has_started:
                    if hasattr(self.session, "restart_story"):
                        self.session.restart_story()
                    elif hasattr(self.session, "advance"):
                        self.session.advance()
                elif hasattr(self.session, "advance"):
                    self.session.advance()

        def quit_game() -> None:
            def _do_quit() -> None:
                if self.session is not None:
                    if hasattr(self.session, "handle_input"):
                        from eager.core.input import InputAction

                        self.session.handle_input(InputAction.QUIT)
                    elif hasattr(self.session, "request_quit"):
                        self.session.request_quit()

            _prompt_confirm(self.session, "Quit the game?", _do_quit)

        self.buttons = [
            Button(
                Rect(btn_x, start_y, btn_w, btn_h),
                "Start Game",
                action=start_game,
            ),
            Button(
                Rect(btn_x, start_y + spacing_y, btn_w, btn_h),
                "Load Game",
                action=lambda: self.session.screens.show("load", self.session) if self.session is not None and self.session.screens is not None else None,
            ),
            Button(
                Rect(btn_x, start_y + spacing_y * 2, btn_w, btn_h),
                "Preferences",
                action=lambda: self.session.screens.show("preferences", self.session) if self.session is not None and self.session.screens is not None else None,
            ),
            Button(
                Rect(btn_x, start_y + spacing_y * 3, btn_w, btn_h),
                "Extras",
                action=lambda: self.session.screens.show("extras", self.session) if self.session is not None and self.session.screens is not None else None,
            ),
            Button(
                Rect(btn_x, start_y + spacing_y * 4, btn_w, btn_h),
                "Quit",
                action=quit_game,
            ),
        ]

    def on_enter(self, session: GameSessionProtocol) -> None:
        """Handle screen presentation entry and initialize viewport.

        Args:
            session: Active GameSession instance.
        """
        super().on_enter(session)
        self.session = session
        ov = getattr(session, "overlay", None)
        if ov is not None and hasattr(ov, "width") and hasattr(ov, "height"):
            self.viewport_width = ov.width
            self.viewport_height = ov.height
        self.rebuild_layout()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render title screen background, title text, and menu buttons.

        Args:
            backend: UIDrawBackend primitive rendering interface.
            width: Target render surface width in pixels.
            height: Target render surface height in pixels.
        """
        super().draw(backend, width, height)

        vw = float(self.viewport_width)
        vh = float(self.viewport_height)

        # Background
        backend.draw_rect(0, 0, width, height, _BG_COLOR)

        # Title
        backend.draw_text(
            vw / 2.0,
            vh * (160.0 / 720.0),
            self.title,
            color=_ACCENT_COLOR,
            font_size=scale_font_size(_TITLE_FONT_SIZE, self.viewport_height),
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.TOP,
        )

        # Buttons
        for b in self.buttons:
            b.draw(
                backend,
                fill_color=_BUTTON_FILL,
                hover_color=_BUTTON_HOVER,
                border_color=_BUTTON_BORDER,
                text_color=_BUTTON_TEXT,
                font_size=scale_font_size(_FONT_SIZE, self.viewport_height),
            )


class GameMenuScreen(Screen):
    """In-game pause and navigation menu (Resume, Save, Load, History, Preferences, Title, Quit)."""

    def __init__(
        self,
        viewport_width: int = 1280,
        viewport_height: int = 720,
    ) -> None:
        super().__init__("game_menu", viewport_width=viewport_width, viewport_height=viewport_height)
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        """Recompute button dimensions and positions based on current viewport size."""
        vw = float(self.viewport_width)
        vh = float(self.viewport_height)

        btn_w = vw * (300.0 / 1280.0)
        btn_h = vh * (44.0 / 720.0)
        btn_x = (vw - btn_w) / 2.0
        start_y = vh * (175.0 / 720.0)
        spacing_y = vh * (52.0 / 720.0)

        def resume_game() -> None:
            if self.session is not None and self.session.screens is not None:
                self.session.screens.hide(self.session)

        def show_screen(name: str) -> Callable[[], None]:
            def _show() -> None:
                if self.session is not None and self.session.screens is not None:
                    self.session.screens.show(name, self.session)
            return _show

        def return_to_title() -> None:
            def _do_return() -> None:
                if self.session is not None:
                    if hasattr(self.session, "return_to_title"):
                        self.session.return_to_title()
                    elif self.session.screens is not None:
                        self.session.screens.show("title", self.session)

            _prompt_confirm(self.session, "Return to Main Menu? Unsaved progress will be lost.", _do_return)

        def quit_game() -> None:
            def _do_quit() -> None:
                if self.session is not None:
                    if hasattr(self.session, "handle_input"):
                        from eager.core.input import InputAction

                        self.session.handle_input(InputAction.QUIT)
                    elif hasattr(self.session, "request_quit"):
                        self.session.request_quit()

            _prompt_confirm(self.session, "Quit the game?", _do_quit)

        self.buttons = [
            Button(Rect(btn_x, start_y + spacing_y * 0, btn_w, btn_h), "Resume", action=resume_game),
            Button(Rect(btn_x, start_y + spacing_y * 1, btn_w, btn_h), "Save Game", action=show_screen("save")),
            Button(Rect(btn_x, start_y + spacing_y * 2, btn_w, btn_h), "Load Game", action=show_screen("load")),
            Button(Rect(btn_x, start_y + spacing_y * 3, btn_w, btn_h), "Dialogue History", action=show_screen("history")),
            Button(Rect(btn_x, start_y + spacing_y * 4, btn_w, btn_h), "Preferences", action=show_screen("preferences")),
            Button(Rect(btn_x, start_y + spacing_y * 5, btn_w, btn_h), "Main Menu", action=return_to_title),
            Button(Rect(btn_x, start_y + spacing_y * 6, btn_w, btn_h), "Quit Game", action=quit_game),
        ]

    def on_enter(self, session: GameSessionProtocol) -> None:
        """Handle screen presentation entry and initialize viewport.

        Args:
            session: Active GameSession instance.
        """
        super().on_enter(session)
        self.session = session
        ov = getattr(session, "overlay", None)
        if ov is not None and hasattr(ov, "width") and hasattr(ov, "height"):
            self.viewport_width = ov.width
            self.viewport_height = ov.height
        self.rebuild_layout()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render darkened modal scrim, menu header, and navigation buttons.

        Args:
            backend: UIDrawBackend primitive rendering interface.
            width: Target render surface width in pixels.
            height: Target render surface height in pixels.
        """
        super().draw(backend, width, height)

        vw = float(self.viewport_width)
        vh = float(self.viewport_height)

        # Semi-transparent dark overlay scrim over gameplay stage
        backend.draw_rect(0, 0, width, height, Color(0.04, 0.05, 0.08, 0.88))

        backend.draw_text(
            vw / 2.0,
            vh * (100.0 / 720.0),
            "Game Menu",
            color=_ACCENT_COLOR,
            font_size=scale_font_size(_TITLE_FONT_SIZE, self.viewport_height),
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.TOP,
        )

        for b in self.buttons:
            b.draw(
                backend,
                fill_color=_BUTTON_FILL,
                hover_color=_BUTTON_HOVER,
                border_color=_BUTTON_BORDER,
                text_color=_BUTTON_TEXT,
                font_size=scale_font_size(_FONT_SIZE, self.viewport_height),
            )


class SaveLoadScreen(Screen):
    """Save / Load slot picker screen."""

    def __init__(
        self,
        mode: str = "save",
        viewport_width: int = 1280,
        viewport_height: int = 720,
    ) -> None:
        super().__init__(mode, viewport_width=viewport_width, viewport_height=viewport_height)
        self.mode: str = mode  # "save" or "load"
        self.current_tab: str = "slots"  # "slots", "quick", "auto"
        self.delete_mode: bool = False
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        """Reconstruct slot grid buttons and metadata previews for current viewport."""
        self.buttons.clear()

        vw = float(self.viewport_width)
        vh = float(self.viewport_height)

        grid_w = vw * (840.0 / 1280.0)
        grid_x = (vw - grid_w) / 2.0
        grid_y = vh * (110.0 / 720.0)
        grid_h = vh * (380.0 / 720.0)
        spacing_x = vw * (28.0 / 1280.0)
        spacing_y = vh * (22.0 / 720.0)

        grid = Grid(
            Rect(grid_x, grid_y, grid_w, grid_h),
            rows=3,
            cols=2,
            spacing_x=spacing_x,
            spacing_y=spacing_y,
            padding=0.0,
        )
        save_mgr = getattr(self.session, "save_manager", None)

        if self.current_tab == "quick":
            slot_names = [f"quick_{i+1}" for i in range(5)]
            slot_prefix = "Quick"
        elif self.current_tab == "auto":
            slot_names = [f"auto_{i+1}" for i in range(5)]
            slot_prefix = "Auto"
        else:
            slot_names = [f"slot_{i+1}" for i in range(6)]
            slot_prefix = "Slot"

        for i, slot_name in enumerate(slot_names):
            cell = grid.cell_rect_by_index(i)
            meta = save_mgr.get_slot_metadata(slot_name) if save_mgr else None
            slot_num = i + 1
            if meta is not None:
                scene_name = meta.scene_name or meta.scene_id or f"Scene {slot_num}"
                ts = meta.timestamp
                if "T" in ts:
                    d_part, t_part = ts.split("T", 1)
                    ts_clean = f"{d_part} {t_part[:5]}"
                else:
                    ts_clean = ts[:16] if ts else ""
                snip = meta.dialogue_snippet or ""
                if len(snip) > 36:
                    snip = snip[:33] + "..."
                pt_clean = f" | {meta.playtime_formatted}" if getattr(meta, "playtime_formatted", None) else ""
                if snip:
                    label = f"{slot_prefix} {slot_num}: {scene_name}{pt_clean}\n{ts_clean}\n\"{snip}\""
                else:
                    label = f"{slot_prefix} {slot_num}: {scene_name}{pt_clean}\n{ts_clean}"
            else:
                label = f"{slot_prefix} {slot_num}\n[Empty Slot]"

            def make_action(sname: str, has_data: bool):
                def slot_action() -> None:
                    if self.delete_mode:
                        def _do_delete() -> None:
                            del_fn = getattr(self.session, "delete_save_slot", None)
                            if callable(del_fn):
                                del_fn(sname)
                            self.delete_mode = False
                            self.rebuild_layout()

                        _prompt_confirm(self.session, f"Delete save '{sname}'?", _do_delete)
                        return
                    if self.mode == "save":
                        def _do_save() -> None:
                            if self.session is not None:
                                self.session.save_game(sname)
                            self.rebuild_layout()

                        if has_data:
                            _prompt_confirm(self.session, f"Overwrite save '{sname}'?", _do_save)
                        else:
                            _do_save()
                    else:
                        if self.session is not None and self.session.load_game(sname):
                            screens = getattr(self.session, "screens", None)
                            if screens is not None:
                                screens.hide_all(self.session)
                return slot_action

            self.buttons.append(
                SaveSlotButton(
                    cell,
                    label,
                    action=make_action(slot_name, meta is not None),
                )
            )

        # Tab navigation buttons
        tab_y = vh * (65.0 / 720.0)
        tab_w = vw * (130.0 / 1280.0)
        tab_h = vh * (32.0 / 720.0)
        tab_spacing = vw * (12.0 / 1280.0)

        tabs = [
            ("slots", "Slots"),
            ("quick", "Quick"),
            ("auto", "Auto"),
        ]
        for t_idx, (t_key, t_label) in enumerate(tabs):
            tx = grid_x + t_idx * (tab_w + tab_spacing)
            is_active = (self.current_tab == t_key)
            lbl = f"[{t_label}]" if is_active else t_label

            def make_tab_action(target_tab: str) -> Callable[[], None]:
                def action() -> None:
                    self.current_tab = target_tab
                    self.delete_mode = False
                    self.rebuild_layout()
                return action

            self.buttons.append(
                Button(
                    Rect(tx, tab_y, tab_w, tab_h),
                    lbl,
                    action=make_tab_action(t_key),
                )
            )

        # Bottom buttons: Delete and Back (keep Back as buttons[-1])
        back_x = grid_x
        back_y = vh * (520.0 / 720.0)
        back_w = vw * (140.0 / 1280.0)
        back_h = vh * (40.0 / 720.0)

        del_label = "Delete: ON" if self.delete_mode else "Delete Slot"
        def toggle_delete() -> None:
            self.delete_mode = not self.delete_mode
            self.rebuild_layout()

        self.buttons.append(
            Button(
                Rect(back_x + back_w + vw * (20.0 / 1280.0), back_y, back_w, back_h),
                del_label,
                action=toggle_delete,
            )
        )

        self.buttons.append(
            Button(
                Rect(back_x, back_y, back_w, back_h),
                "Back",
                action=lambda: self.session.screens.hide(self.session) if self.session is not None and self.session.screens is not None else None,
            )
        )
        self._restore_focus_highlight()

    def on_enter(self, session: GameSessionProtocol) -> None:
        """Handle screen presentation entry and initialize viewport.

        Args:
            session: Active GameSession instance.
        """
        super().on_enter(session)
        self.session = session
        ov = getattr(session, "overlay", None)
        if ov is not None and hasattr(ov, "width") and hasattr(ov, "height"):
            self.viewport_width = ov.width
            self.viewport_height = ov.height
        self.rebuild_layout()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render save/load screen slot buttons and navigation chrome.

        Args:
            backend: UIDrawBackend primitive rendering interface.
            width: Target render surface width in pixels.
            height: Target render surface height in pixels.
        """
        super().draw(backend, width, height)

        vw = float(self.viewport_width)
        vh = float(self.viewport_height)
        grid_w = vw * (840.0 / 1280.0)
        grid_x = (vw - grid_w) / 2.0

        backend.draw_rect(0, 0, width, height, _BG_COLOR)
        backend.draw_text(
            grid_x,
            vh * (40.0 / 720.0),
            "Save Game" if self.mode == "save" else "Load Game",
            color=_TEXT_COLOR,
            font_size=scale_font_size(28, self.viewport_height),
            anchor_x=TextAnchor.LEFT,
            anchor_y=TextAnchor.TOP,
        )
        for b in self.buttons:
            b.draw(
                backend,
                fill_color=_BUTTON_FILL,
                hover_color=_BUTTON_HOVER,
                border_color=_BUTTON_BORDER,
                text_color=_BUTTON_TEXT,
                font_size=scale_font_size(_FONT_SIZE, self.viewport_height),
            )


class PreferencesScreen(Screen):
    """User preferences configuration screen (Audio Volumes, Text Speed, Auto-Forward)."""

    def __init__(
        self,
        viewport_width: int = 1280,
        viewport_height: int = 720,
    ) -> None:
        super().__init__("preferences", viewport_width=viewport_width, viewport_height=viewport_height)
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        """Reconstruct volume sliders, text speed controls, and language buttons."""
        self.buttons.clear()
        self.sliders.clear()
        self.labels.clear()

        vw = float(self.viewport_width)
        vh = float(self.viewport_height)

        prefs = getattr(self.session, "preferences", None)

        def make_vol_cb(field_name: str):
            def cb(val: float) -> None:
                if prefs is not None:
                    setattr(prefs, field_name, val)
                    if self.session is not None:
                        self.session.apply_preferences()
                        if hasattr(self.session, "save_preferences"):
                            self.session.save_preferences()
            return cb

        # Audio sliders
        vol_settings = [
            ("Master Volume", "master_volume", getattr(prefs, "master_volume", 1.0) if prefs else 1.0),
            ("Music Volume", "music_volume", getattr(prefs, "music_volume", 0.8) if prefs else 0.8),
            ("Ambient Volume", "ambient_volume", getattr(prefs, "ambient_volume", 0.8) if prefs else 0.8),
            ("SFX Volume", "sfx_volume", getattr(prefs, "sfx_volume", 1.0) if prefs else 1.0),
            ("Voice Volume", "voice_volume", getattr(prefs, "voice_volume", 1.0) if prefs else 1.0),
        ]

        label_x = vw * (100.0 / 1280.0)
        base_y = vh * (110.0 / 720.0)
        step_y = vh * (46.0 / 720.0)
        slider_x = vw * (280.0 / 1280.0)
        slider_w = vw * (300.0 / 1280.0)
        slider_h = vh * (22.0 / 720.0)
        label_offset_y = vh * (2.0 / 720.0)

        for idx, (label_text, field, current_val) in enumerate(vol_settings):
            sy = base_y + idx * step_y
            self.labels.append(
                Label(
                    label_text,
                    label_x,
                    sy + label_offset_y,
                    color=_TEXT_COLOR,
                    font_size=scale_font_size(16, self.viewport_height),
                )
            )
            self.sliders.append(
                Slider(
                    Rect(slider_x, sy, slider_w, slider_h),
                    value=max(0.0, min(1.0, current_val)),
                    on_change=make_vol_cb(field),
                )
            )

        # Text Speed (20..200 cps mapped to 0.0..0.99; <= 0.0 is Instant at 1.0)
        raw_speed = getattr(prefs, "text_speed", 50.0) if prefs else 50.0
        if raw_speed <= 0.0:
            speed_norm = 1.0
        else:
            clamped = max(20.0, min(200.0, raw_speed))
            speed_norm = ((clamped - 20.0) / 180.0) * 0.99

        def speed_cb(val: float) -> None:
            if prefs is not None:
                if val >= 0.99:
                    prefs.text_speed = 0.0
                else:
                    prefs.text_speed = 20.0 + (max(0.0, val) / 0.99) * 180.0
                if self.session is not None:
                    self.session.apply_preferences()
                    if hasattr(self.session, "save_preferences"):
                        self.session.save_preferences()

        speed_y = base_y + 5 * step_y
        self.labels.append(
            Label(
                "Text Speed",
                label_x,
                speed_y + label_offset_y,
                color=_TEXT_COLOR,
                font_size=scale_font_size(16, self.viewport_height),
            )
        )
        self.sliders.append(
            Slider(
                Rect(slider_x, speed_y, slider_w, slider_h),
                value=speed_norm,
                on_change=speed_cb,
            )
        )

        # Auto-Forward Time (1..10s mapped to 0..1)
        raw_auto = getattr(prefs, "auto_forward_time", 3.0) if prefs else 3.0
        auto_norm = max(0.0, min(1.0, (raw_auto - 1.0) / 9.0))

        def auto_cb(val: float) -> None:
            if prefs is not None:
                prefs.auto_forward_time = 1.0 + val * 9.0
                if self.session is not None and hasattr(self.session, "save_preferences"):
                    self.session.save_preferences()

        auto_y = base_y + 6 * step_y
        self.labels.append(
            Label(
                "Auto Forward",
                label_x,
                auto_y + label_offset_y,
                color=_TEXT_COLOR,
                font_size=scale_font_size(16, self.viewport_height),
            )
        )
        self.sliders.append(
            Slider(
                Rect(slider_x, auto_y, slider_w, slider_h),
                value=auto_norm,
                on_change=auto_cb,
            )
        )

        # Back button
        back_x = vw * (100.0 / 1280.0)
        back_y = vh * (520.0 / 720.0)
        back_w = vw * (140.0 / 1280.0)
        back_h = vh * (40.0 / 720.0)
        self.buttons.append(
            Button(
                Rect(back_x, back_y, back_w, back_h),
                "Back",
                action=lambda: self.session.screens.hide(self.session) if self.session is not None and self.session.screens is not None else None,
            )
        )
        self._restore_focus_highlight()

        # Options toggles (Fullscreen, Skip Unseen, Autosave)
        opts_x = vw * (680.0 / 1280.0)
        opts_y = base_y
        lang_offset_y = vh * (36.0 / 720.0)
        lang_step_y = vh * (46.0 / 720.0)
        self.labels.append(
            Label(
                "Options",
                opts_x,
                opts_y + label_offset_y,
                color=_TEXT_COLOR,
                font_size=scale_font_size(18, self.viewport_height),
            )
        )

        opt_btn_w = vw * (220.0 / 1280.0)
        opt_btn_h = vh * (36.0 / 720.0)

        is_fs = bool(getattr(prefs, "fullscreen", False)) if prefs else False
        fs_label = f"Fullscreen: {'[ ON ]' if is_fs else '[ OFF ]'}"

        def toggle_fs_cb() -> None:
            if self.session is not None and hasattr(self.session, "request_fullscreen"):
                self.session.request_fullscreen()
            elif prefs is not None:
                prefs.fullscreen = not is_fs
                if self.session is not None and hasattr(self.session, "save_preferences"):
                    self.session.save_preferences()
            self.rebuild_layout()

        self.buttons.append(
            Button(
                Rect(opts_x, opts_y + lang_offset_y, opt_btn_w, opt_btn_h),
                fs_label,
                action=toggle_fs_cb,
            )
        )

        is_skip = bool(getattr(prefs, "skip_unseen", False)) if prefs else False
        skip_label = f"Skip Unseen: {'[ ON ]' if is_skip else '[ OFF ]'}"

        def toggle_skip_cb() -> None:
            if prefs is not None:
                prefs.skip_unseen = not is_skip
                if self.session is not None and hasattr(self.session, "save_preferences"):
                    self.session.save_preferences()
            self.rebuild_layout()

        self.buttons.append(
            Button(
                Rect(opts_x, opts_y + lang_offset_y + lang_step_y, opt_btn_w, opt_btn_h),
                skip_label,
                action=toggle_skip_cb,
            )
        )

        is_autosave = bool(getattr(prefs, "autosave_enabled", True)) if prefs else True
        autosave_label = f"Autosave: {'[ ON ]' if is_autosave else '[ OFF ]'}"

        def toggle_autosave_cb() -> None:
            if prefs is not None:
                prefs.autosave_enabled = not is_autosave
                if self.session is not None and hasattr(self.session, "save_preferences"):
                    self.session.save_preferences()
            self.rebuild_layout()

        self.buttons.append(
            Button(
                Rect(opts_x, opts_y + lang_offset_y + 2 * lang_step_y, opt_btn_w, opt_btn_h),
                autosave_label,
                action=toggle_autosave_cb,
            )
        )

        cur_locale = str(getattr(prefs, "locale", "en")) if prefs else "en"
        avail_locales: list[str] = ["en"]
        if self.session is not None and hasattr(self.session, "available_locales"):
            avail = self.session.available_locales()
            if avail:
                avail_locales = list(avail)

        def cycle_locale_cb() -> None:
            if prefs is None:
                return
            try:
                idx = avail_locales.index(cur_locale)
                next_loc = avail_locales[(idx + 1) % len(avail_locales)]
            except ValueError:
                next_loc = avail_locales[0]
            if self.session is not None and hasattr(self.session, "set_locale"):
                self.session.set_locale(next_loc)
            else:
                prefs.locale = next_loc
                if self.session is not None and hasattr(self.session, "save_preferences"):
                    self.session.save_preferences()
            self.rebuild_layout()

        self.buttons.append(
            Button(
                Rect(opts_x, opts_y + lang_offset_y + 3 * lang_step_y, opt_btn_w, opt_btn_h),
                f"Language: {cur_locale.upper()}",
                action=cycle_locale_cb,
            )
        )
        self._restore_focus_highlight()

    def on_enter(self, session: GameSessionProtocol) -> None:
        """Handle preferences screen entry and sync controls.

        Args:
            session: Active GameSession instance.
        """
        super().on_enter(session)
        self.session = session
        ov = getattr(session, "overlay", None)
        if ov is not None and hasattr(ov, "width") and hasattr(ov, "height"):
            self.viewport_width = ov.width
            self.viewport_height = ov.height
        self.rebuild_layout()

    def on_exit(self, session: GameSessionProtocol) -> None:
        """Handle preferences screen exit and persist changes to disk."""
        super().on_exit(session)
        if hasattr(session, "save_preferences") and callable(session.save_preferences):
            session.save_preferences()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render preferences screen controls, labels, and sliders.

        Args:
            backend: UIDrawBackend primitive rendering interface.
            width: Target render surface width in pixels.
            height: Target render surface height in pixels.
        """
        super().draw(backend, width, height)

        vw = float(self.viewport_width)
        vh = float(self.viewport_height)

        backend.draw_rect(0, 0, width, height, _BG_COLOR)
        backend.draw_text(
            vw * (100.0 / 1280.0),
            vh * (40.0 / 720.0),
            "Preferences",
            color=_TEXT_COLOR,
            font_size=scale_font_size(28, self.viewport_height),
            anchor_x=TextAnchor.LEFT,
            anchor_y=TextAnchor.TOP,
        )

        for lbl in self.labels:
            lbl.draw(backend)

        for s in self.sliders:
            s.draw(backend, bar_color=_BUTTON_FILL, fill_color=_PRIMARY_COLOR)

        for b in self.buttons:
            b.draw(
                backend,
                fill_color=_BUTTON_FILL,
                hover_color=_BUTTON_HOVER,
                border_color=_BUTTON_BORDER,
                text_color=_BUTTON_TEXT,
                font_size=scale_font_size(_FONT_SIZE, self.viewport_height),
            )


class HistoryScreen(Screen):
    """Backlog / History screen displaying past dialogue and narration."""

    def __init__(
        self,
        viewport_width: int = 1280,
        viewport_height: int = 720,
    ) -> None:
        super().__init__("history", viewport_width=viewport_width, viewport_height=viewport_height)
        self.session: GameSessionProtocol | None = None
        self.scroll_offset: int = 0
        self._last_built_scroll_offset: int | None = None
        self._last_built_entry_count: int | None = None
        self._last_built_viewport: tuple[int, int] | None = None
        self._rebuild_buttons()

    def on_enter(self, session: GameSessionProtocol) -> None:
        """Handle history screen entry, resetting scroll offset.

        Args:
            session: Active GameSession instance.
        """
        super().on_enter(session)
        self.session = session
        ov = getattr(session, "overlay", None)
        if ov is not None and hasattr(ov, "width") and hasattr(ov, "height"):
            self.viewport_width = ov.width
            self.viewport_height = ov.height
        self.scroll_offset = 0
        self._rebuild_buttons()

    def rebuild_layout(self) -> None:
        """Rebuild history scroll buttons and voice replay triggers."""
        self._rebuild_buttons()

    def _make_voice_action(self, voice_path: str) -> Callable[[], None]:
        return lambda: self.replay_voice(voice_path)

    def replay_voice(self, voice: str) -> None:
        """Replay recorded voice audio for a backlog entry."""
        if not voice or self.session is None:
            return
        if hasattr(self.session, "play_voice") and callable(self.session.play_voice):
            self.session.play_voice(voice)
            return
        if hasattr(self.session, "play_audio"):
            self.session.play_audio("voice", voice)
            return

        audio = getattr(self.session, "audio", None) or getattr(getattr(self.session, "director", None), "audio", None)
        if audio is not None and hasattr(audio, "play") and callable(audio.play):
            audio.play("voice", str(voice), loop=False)

    def _rebuild_buttons(self) -> None:
        self.buttons.clear()

        vw = float(self.viewport_width)
        vh = float(self.viewport_height)

        up_x = vw * (1100.0 / 1280.0)
        up_y = vh * (110.0 / 720.0)
        down_y = vh * (170.0 / 720.0)
        btn_w = vw * (100.0 / 1280.0)
        btn_h = vh * (40.0 / 720.0)

        back_x = vw * (100.0 / 1280.0)
        back_y = vh * (620.0 / 720.0)
        back_w = vw * (140.0 / 1280.0)
        back_h = vh * (40.0 / 720.0)

        # Up, Down, Back buttons
        self.buttons.append(
            Button(
                Rect(up_x, up_y, btn_w, btn_h),
                "^ Up",
                action=self.scroll_up,
            )
        )
        self.buttons.append(
            Button(
                Rect(up_x, down_y, btn_w, btn_h),
                "v Down",
                action=self.scroll_down,
            )
        )
        self.buttons.append(
            Button(
                Rect(back_x, back_y, back_w, back_h),
                "Back",
                action=lambda: self.session.screens.hide(self.session) if self.session is not None and self.session.screens is not None else None,
            )
        )
        self._restore_focus_highlight()

        backlog = getattr(self.session, "backlog", None) if self.session is not None else None
        entries = backlog.entries if backlog else []
        self._last_built_scroll_offset = self.scroll_offset
        self._last_built_entry_count = len(entries)
        self._last_built_viewport = (self.viewport_width, self.viewport_height)

        if not entries:
            return

        # Display up to 7 most recent entries with scroll offset
        visible_count = 7
        end_idx = len(entries) - self.scroll_offset
        start_idx = max(0, end_idx - visible_count)
        displayed_slice = entries[start_idx:end_idx]

        curr_y = vh * (110.0 / 720.0)
        step_y = vh * (65.0 / 720.0)
        spk_x = vw * (60.0 / 1280.0)
        spk_w = vw * (32.0 / 1280.0)
        spk_h = vh * (28.0 / 720.0)
        spk_offset_y = vh * (4.0 / 720.0)

        for entry in displayed_slice:
            voice = getattr(entry, "voice", None)
            if voice:
                voice_str = str(voice)
                self.buttons.append(
                    Button(
                        Rect(spk_x, curr_y - spk_offset_y, spk_w, spk_h),
                        "[>]",
                        action=self._make_voice_action(voice_str),
                        voice=voice_str,
                    )
                )
            curr_y += step_y
        self._restore_focus_highlight()

    def scroll_up(self) -> None:
        """Scroll backward toward older dialogue entries."""
        if self.session is None:
            return
        backlog = getattr(self.session, "backlog", None)
        max_entries = len(backlog.entries) if backlog else 0
        if self.scroll_offset + 7 < max_entries:
            self.scroll_offset += 1
            self._rebuild_buttons()

    def scroll_down(self) -> None:
        """Scroll forward toward newer dialogue entries."""
        if self.session is None:
            return
        if self.scroll_offset > 0:
            self.scroll_offset -= 1
            self._rebuild_buttons()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render dialogue history lines, speaker labels, and navigation buttons.

        Args:
            backend: UIDrawBackend primitive rendering interface.
            width: Target render surface width in pixels.
            height: Target render surface height in pixels.
        """
        super().draw(backend, width, height)

        vw = float(self.viewport_width)
        vh = float(self.viewport_height)

        if self.session is not None:
            backlog = getattr(self.session, "backlog", None)
            entries = backlog.entries if backlog else []
            if (
                not self.buttons
                or self._last_built_scroll_offset != self.scroll_offset
                or self._last_built_entry_count != len(entries)
                or self._last_built_viewport != (self.viewport_width, self.viewport_height)
            ):
                self._rebuild_buttons()
        else:
            entries = []

        backend.draw_rect(0, 0, width, height, _BG_COLOR)
        title_x = vw * (100.0 / 1280.0)
        title_y = vh * (40.0 / 720.0)
        title_font_size = scale_font_size(28, self.viewport_height)
        empty_font_size = scale_font_size(16, self.viewport_height)
        entry_font_size = scale_font_size(14, self.viewport_height)
        btn_font_size = scale_font_size(_FONT_SIZE, self.viewport_height)

        backend.draw_text(
            title_x,
            title_y,
            "Dialogue History",
            color=_TEXT_COLOR,
            font_size=title_font_size,
            anchor_x=TextAnchor.LEFT,
            anchor_y=TextAnchor.TOP,
        )

        if not entries:
            backend.draw_text(
                title_x,
                vh * (120.0 / 720.0),
                "No dialogue recorded yet.",
                color=_MUTED_TEXT_COLOR,
                font_size=empty_font_size,
            )
        else:
            # Display up to 7 most recent entries with scroll offset
            visible_count = 7
            end_idx = len(entries) - self.scroll_offset
            start_idx = max(0, end_idx - visible_count)
            displayed_slice = entries[start_idx:end_idx]

            curr_y = vh * (110.0 / 720.0)
            step_y = vh * (65.0 / 720.0)
            max_content_y = vh * (600.0 / 720.0)
            entry_x = vw * (100.0 / 1280.0)
            max_text_w = vw * (960.0 / 1280.0)
            line_h = float(entry_font_size) * 1.35
            spk_x = vw * (60.0 / 1280.0)
            spk_w = vw * (32.0 / 1280.0)
            spk_h = vh * (28.0 / 720.0)
            spk_offset_y = vh * (4.0 / 720.0)
            voice_buttons = [b for b in self.buttons if getattr(b, "voice", None)]
            voice_btn_idx = 0

            for entry in displayed_slice:
                if curr_y + line_h > max_content_y:
                    break
                if getattr(entry, "voice", None) and voice_btn_idx < len(voice_buttons):
                    voice_buttons[voice_btn_idx].rect = Rect(spk_x, curr_y - spk_offset_y, spk_w, spk_h)
                    voice_btn_idx += 1
                plain_text = parse_text_tags(entry.text).plain_text
                if entry.speaker:
                    entry_emotion = getattr(entry, "emotion", None)
                    spk_text = f"{entry.speaker} ({entry_emotion})" if entry_emotion else entry.speaker
                    speaker_name_w, _ = backend.measure_text(
                        spk_text, font_size=entry_font_size, bold=True
                    )
                    if speaker_name_w <= 0.0:
                        speaker_name_w = len(spk_text) * 9.0 * (vw / 1280.0)

                    colon_w, _ = backend.measure_text(": ", font_size=entry_font_size)
                    if colon_w <= 0.0:
                        colon_w = 12.0 * (vw / 1280.0)

                    speaker_total_w = speaker_name_w + colon_w
                    avail_w = max(100.0, max_text_w - speaker_total_w)

                    backend.draw_text(
                        entry_x,
                        curr_y,
                        spk_text,
                        color=_ACCENT_COLOR,
                        font_size=entry_font_size,
                        bold=True,
                    )
                    backend.draw_text(
                        entry_x + speaker_name_w,
                        curr_y,
                        ": ",
                        color=_ACCENT_COLOR,
                        font_size=entry_font_size,
                    )

                    wrapped = get_wrapped_lines(
                        plain_text,
                        avail_w,
                        backend.measure_text,
                        font_size=entry_font_size,
                    )
                    lines = [w[0] if isinstance(w, tuple) else w for w in wrapped]
                    if not lines:
                        lines = [plain_text]

                    for line_idx, line_str in enumerate(lines):
                        if line_idx >= 3:
                            break
                        ly = curr_y + (line_idx * line_h)
                        backend.draw_text(
                            entry_x + speaker_total_w,
                            ly,
                            line_str,
                            color=_TEXT_COLOR,
                            font_size=entry_font_size,
                        )
                else:
                    wrapped = get_wrapped_lines(
                        plain_text,
                        max_text_w,
                        backend.measure_text,
                        font_size=entry_font_size,
                    )
                    lines = [w[0] if isinstance(w, tuple) else w for w in wrapped]
                    if not lines:
                        lines = [plain_text]

                    for line_idx, line_str in enumerate(lines):
                        if line_idx >= 3:
                            break
                        ly = curr_y + (line_idx * line_h)
                        backend.draw_text(
                            entry_x,
                            ly,
                            line_str,
                            color=_MUTED_TEXT_COLOR,
                            font_size=entry_font_size,
                        )
                rendered_lines = min(len(lines), 3)
                entry_height = max(step_y, (rendered_lines * line_h) + vh * (15.0 / 720.0))
                curr_y += entry_height

            for unused_btn in voice_buttons[voice_btn_idx:]:
                if unused_btn in self.buttons:
                    self.buttons.remove(unused_btn)

        for b in self.buttons:
            b.draw(
                backend,
                fill_color=_BUTTON_FILL,
                hover_color=_BUTTON_HOVER,
                border_color=_BUTTON_BORDER,
                text_color=_BUTTON_TEXT,
                font_size=btn_font_size,
            )


class ConfirmModalScreen(Screen):
    """Reusable confirmation modal for destructive actions (quit, main menu, overwrite, delete)."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__("confirm", viewport_width=viewport_width, viewport_height=viewport_height)
        self.message: str = "Are you sure?"
        self._on_confirm: Callable[[], None] | None = None
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def configure(self, message: str, on_confirm: Callable[[], None]) -> None:
        """Set modal prompt message and confirmation callback."""
        self.message = message
        self._on_confirm = on_confirm
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        vw = float(self.viewport_width)
        vh = float(self.viewport_height)
        box_w = vw * (520.0 / 1280.0)
        box_h = vh * (220.0 / 720.0)
        box_x = (vw - box_w) / 2.0
        box_y = (vh - box_h) / 2.0
        btn_w = vw * (160.0 / 1280.0)
        btn_h = vh * (44.0 / 720.0)
        btn_y = box_y + box_h - btn_h - vh * (24.0 / 720.0)
        gap = vw * (28.0 / 1280.0)

        def _confirm() -> None:
            cb = self._on_confirm
            if self.session is not None and self.session.screens is not None:
                self.session.screens.hide(self.session)
            if cb is not None:
                cb()

        def _cancel() -> None:
            if self.session is not None and self.session.screens is not None:
                self.session.screens.hide(self.session)

        self.buttons = [
            Button(Rect(box_x + box_w / 2.0 - btn_w - gap / 2.0, btn_y, btn_w, btn_h), "Confirm", action=_confirm),
            Button(Rect(box_x + box_w / 2.0 + gap / 2.0, btn_y, btn_w, btn_h), "Cancel", action=_cancel),
        ]

    def on_enter(self, session: GameSessionProtocol) -> None:
        super().on_enter(session)
        self.session = session
        ov = getattr(session, "overlay", None)
        if ov is not None and hasattr(ov, "width") and hasattr(ov, "height"):
            self.viewport_width = ov.width
            self.viewport_height = ov.height
        self.rebuild_layout()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        super().draw(backend, width, height)
        vw = float(self.viewport_width)
        vh = float(self.viewport_height)
        backend.draw_rect(0, 0, width, height, Color(0, 0, 0, 175))
        box_w = vw * (520.0 / 1280.0)
        box_h = vh * (220.0 / 720.0)
        box_x = (vw - box_w) / 2.0
        box_y = (vh - box_h) / 2.0
        backend.draw_rect(
            box_x,
            box_y,
            box_w,
            box_h,
            Color(24, 28, 38, 248),
            border_color=_ACCENT_COLOR,
            border_width=2.0,
        )
        backend.draw_text(
            vw / 2.0,
            box_y + vh * (54.0 / 720.0),
            self.message,
            color=_TEXT_COLOR,
            font_size=scale_font_size(_FONT_SIZE, self.viewport_height),
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.TOP,
        )
        btn_font = scale_font_size(_FONT_SIZE, self.viewport_height)
        for b in self.buttons:
            b.draw(
                backend,
                fill_color=_BUTTON_FILL,
                hover_color=_BUTTON_HOVER,
                border_color=_BUTTON_BORDER,
                text_color=_BUTTON_TEXT,
                font_size=btn_font,
            )


class ExtrasScreen(Screen):
    """Extras hub screen: CG Gallery, Music Room, Scene Replay, and Achievements."""

    TABS: tuple[tuple[str, str], ...] = (
        ("gallery", "CG Gallery"),
        ("music", "Music Room"),
        ("scenes", "Scene Replay"),
        ("achievements", "Achievements"),
    )

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__("extras", viewport_width=viewport_width, viewport_height=viewport_height)
        self.session: GameSessionProtocol | None = None
        self.current_tab: str = "gallery"
        self.preview_cg: str | None = None
        self.rebuild_layout()

    def _get_unlocks(self) -> Any:
        if self.session is None:
            return None
        return getattr(self.session, "unlocks", None)

    def rebuild_layout(self) -> None:
        vw = float(self.viewport_width)
        vh = float(self.viewport_height)
        self.buttons = []
        self.sliders = []

        if self.preview_cg is not None:
            def _close_preview() -> None:
                self.preview_cg = None
                self.rebuild_layout()

            self.buttons.append(
                Button(
                    Rect(vw - vw * (160.0 / 1280.0), vh - vh * (70.0 / 720.0), vw * (130.0 / 1280.0), vh * (44.0 / 720.0)),
                    "Close",
                    action=_close_preview,
                )
            )
            return

        # Tab buttons
        tab_w = vw * (200.0 / 1280.0)
        tab_h = vh * (40.0 / 720.0)
        tab_gap = vw * (16.0 / 1280.0)
        total_tabs_w = len(self.TABS) * tab_w + (len(self.TABS) - 1) * tab_gap
        start_x = (vw - total_tabs_w) / 2.0
        tab_y = vh * (110.0 / 720.0)

        for idx, (t_key, t_label) in enumerate(self.TABS):
            tx = start_x + idx * (tab_w + tab_gap)
            lbl = f"[{t_label}]" if self.current_tab == t_key else t_label

            def _make_tab(k: str) -> Callable[[], None]:
                def _sel() -> None:
                    self.current_tab = k
                    self.rebuild_layout()
                return _sel

            self.buttons.append(Button(Rect(tx, tab_y, tab_w, tab_h), lbl, action=_make_tab(t_key)))

        unlocks = self._get_unlocks()
        content_x = vw * (120.0 / 1280.0)
        content_y = vh * (180.0 / 720.0)
        item_w = vw * (240.0 / 1280.0)
        item_h = vh * (52.0 / 720.0)
        col_gap = vw * (24.0 / 1280.0)
        row_gap = vh * (16.0 / 720.0)

        if self.current_tab == "gallery" and unlocks is not None:
            for i, cg_id in enumerate(unlocks.unlocked_cgs[:12]):
                col = i % 4
                row = i // 4
                bx = content_x + col * (item_w + col_gap)
                by = content_y + row * (item_h + row_gap)

                def _make_cg(cid: str) -> Callable[[], None]:
                    def _view() -> None:
                        self.preview_cg = cid
                        self.rebuild_layout()
                    return _view

                self.buttons.append(Button(Rect(bx, by, item_w, item_h), cg_id, action=_make_cg(cg_id)))

        elif self.current_tab == "music" and unlocks is not None:
            for i, track_id in enumerate(unlocks.unlocked_tracks[:12]):
                col = i % 3
                row = i // 3
                bx = content_x + col * (item_w + col_gap)
                by = content_y + row * (item_h + row_gap)

                def _make_track(tid: str) -> Callable[[], None]:
                    def _play() -> None:
                        audio = getattr(self.session, "audio", None) if self.session else None
                        if audio is not None:
                            audio.play("music", tid, loop=True)
                    return _play

                self.buttons.append(Button(Rect(bx, by, item_w, item_h), f"Play: {track_id}", action=_make_track(track_id)))

            def _stop_music() -> None:
                audio = getattr(self.session, "audio", None) if self.session else None
                if audio is not None:
                    audio.stop("music")

            self.buttons.append(
                Button(
                    Rect(vw * (80.0 / 1280.0) + vw * (160.0 / 1280.0), vh - vh * (76.0 / 720.0), vw * (160.0 / 1280.0), vh * (44.0 / 720.0)),
                    "Stop Music",
                    action=_stop_music,
                )
            )

        elif self.current_tab == "scenes" and unlocks is not None:
            for i, scene_id in enumerate(unlocks.unlocked_scenes[:12]):
                col = i % 3
                row = i // 3
                bx = content_x + col * (item_w + col_gap)
                by = content_y + row * (item_h + row_gap)

                def _make_scene(sid: str) -> Callable[[], None]:
                    def _replay() -> None:
                        if self.session is not None and hasattr(self.session, "replay_scene"):
                            self.session.replay_scene(sid)
                    return _replay

                self.buttons.append(Button(Rect(bx, by, item_w, item_h), scene_id, action=_make_scene(scene_id)))

        def _back() -> None:
            if self.session is not None and self.session.screens is not None:
                self.session.screens.hide(self.session)

        self.buttons.append(
            Button(
                Rect(vw * (80.0 / 1280.0), vh - vh * (76.0 / 720.0), vw * (140.0 / 1280.0), vh * (44.0 / 720.0)),
                "Back",
                action=_back,
            )
        )
        self._restore_focus_highlight()

    def on_enter(self, session: GameSessionProtocol) -> None:
        super().on_enter(session)
        self.session = session
        self.preview_cg = None
        ov = getattr(session, "overlay", None)
        if ov is not None and hasattr(ov, "width") and hasattr(ov, "height"):
            self.viewport_width = ov.width
            self.viewport_height = ov.height
        self.rebuild_layout()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        super().draw(backend, width, height)
        vw = float(self.viewport_width)
        vh = float(self.viewport_height)
        backend.draw_rect(0, 0, width, height, _BG_COLOR)

        if self.preview_cg is not None:
            backend.draw_image(self.preview_cg, 0, 0, width, height)
            btn_font = scale_font_size(_FONT_SIZE, self.viewport_height)
            for b in self.buttons:
                b.draw(
                    backend,
                    fill_color=_BUTTON_FILL,
                    hover_color=_BUTTON_HOVER,
                    border_color=_BUTTON_BORDER,
                    text_color=_BUTTON_TEXT,
                    font_size=btn_font,
                )
            return

        backend.draw_text(
            vw / 2.0,
            vh * (40.0 / 720.0),
            "Extras",
            color=_ACCENT_COLOR,
            font_size=scale_font_size(_TITLE_FONT_SIZE, self.viewport_height),
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.TOP,
        )

        unlocks = self._get_unlocks()
        if self.current_tab == "achievements":
            achs = unlocks.achievements if unlocks is not None else ()
            if not achs:
                backend.draw_text(
                    vw / 2.0,
                    vh * (240.0 / 720.0),
                    "No achievements unlocked yet.",
                    color=_MUTED_TEXT_COLOR,
                    font_size=scale_font_size(_FONT_SIZE, self.viewport_height),
                    anchor_x=TextAnchor.CENTER,
                    anchor_y=TextAnchor.TOP,
                )
            else:
                for i, ach_id in enumerate(achs[:12]):
                    backend.draw_text(
                        vw * (140.0 / 1280.0),
                        vh * (190.0 / 720.0) + i * vh * (36.0 / 720.0),
                        f"[Unlocked] {ach_id}",
                        color=_TEXT_COLOR,
                        font_size=scale_font_size(_FONT_SIZE, self.viewport_height),
                    )
        elif unlocks is not None:
            empty_msg = None
            if self.current_tab == "gallery" and not unlocks.unlocked_cgs:
                empty_msg = "No CGs unlocked yet."
            elif self.current_tab == "music" and not unlocks.unlocked_tracks:
                empty_msg = "No music tracks unlocked yet."
            elif self.current_tab == "scenes" and not unlocks.unlocked_scenes:
                empty_msg = "No scenes unlocked yet."
            if empty_msg is not None:
                backend.draw_text(
                    vw / 2.0,
                    vh * (240.0 / 720.0),
                    empty_msg,
                    color=_MUTED_TEXT_COLOR,
                    font_size=scale_font_size(_FONT_SIZE, self.viewport_height),
                    anchor_x=TextAnchor.CENTER,
                    anchor_y=TextAnchor.TOP,
                )

        btn_font = scale_font_size(_FONT_SIZE, self.viewport_height)
        for b in self.buttons:
            b.draw(
                backend,
                fill_color=_BUTTON_FILL,
                hover_color=_BUTTON_HOVER,
                border_color=_BUTTON_BORDER,
                text_color=_BUTTON_TEXT,
                font_size=btn_font,
            )


__all__ = [
    "ConfirmModalScreen",
    "ExtrasScreen",
    "GameMenuScreen",
    "HistoryScreen",
    "PreferencesScreen",
    "SaveLoadScreen",
    "TitleScreen",
]
