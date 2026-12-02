"""Built-in screens: TitleScreen, GameMenuScreen, SaveLoadScreen, PreferencesScreen, HistoryScreen."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar
from typing import Any as GameSessionProtocol

from eager.backends.types import UIDrawBackend
from eager.core.layout import scale_font_size
from eager.core.text import get_wrapped_lines, parse_text_tags
from eager.core.types import Color, Rect
from eager.ui.components import TextAnchor
from eager.ui.screens.screen import (
    Screen,
)
from eager.ui.screens.widgets import (
    Button,
    Grid,
    Label,
    SaveSlotButton,
    Slider,
)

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
    session: GameSessionProtocol | None, message: str, on_confirm: Callable[[], None]
) -> None:
    """Show ConfirmModalScreen if registered on ``session.screens``, else execute ``on_confirm``."""
    screens = session.screens if session is not None else None
    confirm_scr = screens.screens.get("confirm") if screens is not None else None
    if confirm_scr is not None and screens is not None:
        confirm_scr.configure(message, on_confirm)
        screens.show("confirm", session)
    else:
        on_confirm()


def _quit_action(session: GameSessionProtocol | None) -> None:
    def _do_quit() -> None:
        if session is None:
            return
        from eager.core.events import InputAction

        session.handle_input(InputAction.QUIT)

    _prompt_confirm(session, "Quit the game?", _do_quit)


def _show_screen_cb(screen: Screen, name: str) -> Callable[[], None]:
    def _show() -> None:
        if screen.session is not None and screen.session.screens is not None:
            screen.session.screens.show(name, screen.session)

    return _show


def _hide_screen_cb(screen: Screen) -> Callable[[], None]:
    def _hide() -> None:
        if screen.session is not None and screen.session.screens is not None:
            screen.session.screens.hide(screen.session)

    return _hide


def _draw_std_buttons(screen: Screen, backend: UIDrawBackend) -> None:
    screen.draw_buttons(
        backend,
        _BUTTON_FILL,
        _BUTTON_HOVER,
        _BUTTON_BORDER,
        _BUTTON_TEXT,
        font_size=screen.sfont(_FONT_SIZE),
    )


def _draw_screen_header(
    screen: Screen,
    backend: UIDrawBackend,
    width: int,
    height: int,
    title: str,
    *,
    bg: Color = _BG_COLOR,
    title_x: float | None = None,
    title_y: float = 40.0,
    title_size: int = 28,
    title_color: Color = _TEXT_COLOR,
    center: bool = False,
) -> Rect:
    Screen.draw(screen, backend, width, height)
    rect = screen._content_rect()
    backend.draw_rect(rect.x, rect.y, rect.width, rect.height, bg)
    backend.draw_text(
        rect.x + rect.width / 2.0 if center else screen.px(title_x or 100.0),
        screen.py(title_y),
        title,
        color=title_color,
        font_size=scale_font_size(title_size, max(1, round(rect.height))),
        anchor_x=TextAnchor.CENTER if center else TextAnchor.LEFT,
        anchor_y=TextAnchor.TOP,
    )
    return rect


def _make_column_buttons(
    screen: Screen,
    items: list[tuple[str, Callable[[], None]]],
    *,
    x: float,
    y0: float,
    step_y: float,
    w: float,
    h: float,
) -> list[Button]:
    return [
        Button(screen.srect(x, y0 + i * step_y, w, h), label, action=cb)
        for i, (label, cb) in enumerate(items)
    ]


def _make_tab_buttons(
    screen: Screen,
    tabs: tuple[tuple[str, str], ...],
    current_tab: str,
    on_select: Callable[[str], None],
    *,
    x0: float,
    y: float,
    step_x: float,
    w: float,
    h: float,
) -> list[Button]:
    return [
        Button(
            screen.srect(x0 + i * step_x, y, w, h),
            f"[{label}]" if current_tab == key else label,
            action=lambda k=key: on_select(k),
        )
        for i, (key, label) in enumerate(tabs)
    ]


def _make_pager_buttons(
    screen: Screen,
    on_page: Callable[[int], None],
    *,
    prev_x: float,
    next_x: float,
    y: float,
    w: float = 100.0,
    h: float = 40.0,
) -> list[Button]:
    return [
        Button(screen.srect(prev_x, y, w, h), "< Prev", action=lambda: on_page(-1)),
        Button(screen.srect(next_x, y, w, h), "Next >", action=lambda: on_page(1)),
    ]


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

        def start_game() -> None:
            s = self.session
            if s is None:
                return
            if s.screens is not None:
                s.screens.hide_all(s)
            s.mode = "game"
            if s.is_finished or s.has_started:
                s.restart_story()
            else:
                s.advance()

        items: list[tuple[str, Callable[[], None]]] = [
            ("Start Game", start_game),
            ("Load Game", _show_screen_cb(self, "load")),
            ("Preferences", _show_screen_cb(self, "preferences")),
            ("Extras", _show_screen_cb(self, "extras")),
            ("Quit", lambda: _quit_action(self.session)),
        ]
        self.buttons = _make_column_buttons(
            self, items, x=490.0, y0=280.0, step_y=60.0, w=300.0, h=48.0
        )

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render title screen background, title text, and menu buttons."""
        _draw_screen_header(
            self,
            backend,
            width,
            height,
            self.title,
            title_y=160.0,
            title_size=_TITLE_FONT_SIZE,
            title_color=_ACCENT_COLOR,
            center=True,
        )
        _draw_std_buttons(self, backend)


class GameMenuScreen(Screen):
    """In-game pause and navigation menu (Resume, Save, Load, History, Preferences, Title, Quit)."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__(
            "game_menu", viewport_width=viewport_width, viewport_height=viewport_height
        )
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        """Recompute button dimensions and positions based on current viewport size."""

        def return_to_title() -> None:
            def _do_return() -> None:
                if self.session is not None:
                    self.session.return_to_title()

            _prompt_confirm(
                self.session, "Return to Main Menu? Unsaved progress will be lost.", _do_return
            )

        items: list[tuple[str, Callable[[], None]]] = [
            ("Resume", _hide_screen_cb(self)),
            ("Save Game", _show_screen_cb(self, "save")),
            ("Load Game", _show_screen_cb(self, "load")),
            ("Dialogue History", _show_screen_cb(self, "history")),
            ("Preferences", _show_screen_cb(self, "preferences")),
            ("Main Menu", return_to_title),
            ("Quit Game", lambda: _quit_action(self.session)),
        ]
        self.buttons = _make_column_buttons(
            self, items, x=490.0, y0=175.0, step_y=52.0, w=300.0, h=44.0
        )

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render darkened modal scrim, menu header, and navigation buttons."""
        _draw_screen_header(
            self,
            backend,
            width,
            height,
            "Game Menu",
            bg=Color(0.04, 0.05, 0.08, 0.88),
            title_y=100.0,
            title_size=_TITLE_FONT_SIZE,
            title_color=_ACCENT_COLOR,
            center=True,
        )
        _draw_std_buttons(self, backend)


class SaveLoadScreen(Screen):
    """Save / Load slot picker screen."""

    _TAB_SPECS: ClassVar[dict[str, tuple[str, int]]] = {
        "slots": ("Slot", 6),
        "quick": ("Quick", 5),
        "auto": ("Auto", 5),
    }
    _TABS: tuple[tuple[str, str], ...] = (("slots", "Slots"), ("quick", "Quick"), ("auto", "Auto"))

    def __init__(
        self, mode: str = "save", viewport_width: int = 1280, viewport_height: int = 720
    ) -> None:
        super().__init__(mode, viewport_width=viewport_width, viewport_height=viewport_height)
        self.mode: str = mode
        self.current_tab: str = "slots"
        self.current_page: int = 0
        self.total_pages: int = 5
        self.delete_mode: bool = False
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def _format_slot_label(self, prefix: str, num: int, meta: Any) -> str:
        if meta is None:
            return f"{prefix} {num}\n[Empty Slot]"
        scene_name = meta.scene_name or meta.scene_id or f"Scene {num}"
        ts = meta.timestamp or ""
        ts_clean = f"{ts.split('T', 1)[0]} {ts.split('T', 1)[1][:5]}" if "T" in ts else ts[:16]
        snip = meta.dialogue_snippet or ""
        if len(snip) > 36:
            snip = snip[:33] + "..."
        pt = f" | {meta.playtime_formatted}" if getattr(meta, "playtime_formatted", None) else ""
        head = f"{prefix} {num}: {scene_name}{pt}\n{ts_clean}"
        return f'{head}\n"{snip}"' if snip else head

    def _make_slot_action(self, sname: str, has_data: bool) -> Callable[[], None]:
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
            elif self.session is not None and self.session.load_game(sname):
                screens = getattr(self.session, "screens", None)
                if screens is not None:
                    screens.hide_all(self.session)

        return slot_action

    def rebuild_layout(self) -> None:
        """Reconstruct slot grid buttons and metadata previews for current viewport."""
        self.buttons.clear()
        grid = Grid(
            self.srect(220.0, 110.0, 840.0, 380.0),
            rows=3,
            cols=2,
            spacing_x=self.sx(28.0),
            spacing_y=self.sy(22.0),
            padding=0.0,
        )
        save_mgr = getattr(self.session, "save_manager", None)
        prefix, count = self._TAB_SPECS.get(self.current_tab, ("Slot", 6))
        tag = self.current_tab if self.current_tab != "slots" else "slot"
        page_offset = self.current_page * count if self.current_tab == "slots" else 0

        for i in range(count):
            slot_num = page_offset + i + 1
            sname = f"{tag}_{slot_num}"
            meta = save_mgr.get_slot_metadata(sname) if save_mgr else None
            thumb_id: str | None = None
            thumb_path: Any | None = None
            if meta is not None and save_mgr is not None and hasattr(save_mgr, "thumbnail_path"):
                tp = save_mgr.thumbnail_path(sname)
                if tp.is_file():
                    thumb_id = f"__thumb_{sname}"
                    thumb_path = tp
            self.buttons.append(
                SaveSlotButton(
                    grid.cell_rect_by_index(i),
                    self._format_slot_label(prefix, slot_num, meta),
                    action=self._make_slot_action(sname, meta is not None),
                    thumbnail=thumb_id,
                    thumbnail_path=thumb_path,
                )
            )

        def _select_tab(k: str) -> None:
            self.current_tab, self.current_page, self.delete_mode = k, 0, False
            self.rebuild_layout()

        self.buttons.extend(
            _make_tab_buttons(
                self, self._TABS, self.current_tab, _select_tab,
                x0=220.0, y=65.0, step_x=142.0, w=130.0, h=32.0,
            )
        )

        if self.current_tab == "slots":

            def _page(delta: int) -> None:
                self.current_page = (self.current_page + delta) % self.total_pages
                self.rebuild_layout()

            self.buttons.extend(_make_pager_buttons(self, _page, prev_x=780.0, next_x=960.0, y=520.0))

        def toggle_delete() -> None:
            self.delete_mode = not self.delete_mode
            self.rebuild_layout()

        self.buttons.append(
            Button(
                self.srect(380.0, 520.0, 140.0, 40.0),
                "Delete: ON" if self.delete_mode else "Delete Slot",
                action=toggle_delete,
            )
        )
        self.buttons.append(
            Button(self.srect(220.0, 520.0, 140.0, 40.0), "Back", action=_hide_screen_cb(self))
        )
        self._restore_focus_highlight()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render save/load screen slot buttons and navigation chrome."""
        rect = _draw_screen_header(
            self,
            backend,
            width,
            height,
            "Save Game" if self.mode == "save" else "Load Game",
            title_x=220.0,
        )
        if self.current_tab == "slots":
            backend.draw_text(
                self.px(920.0),
                self.py(540.0),
                f"{self.current_page + 1}/{self.total_pages}",
                color=_MUTED_TEXT_COLOR,
                font_size=scale_font_size(14, max(1, round(rect.height))),
                anchor_x=TextAnchor.CENTER,
                anchor_y=TextAnchor.MIDDLE,
            )
        _draw_std_buttons(self, backend)


class PreferencesScreen(Screen):
    """User preferences configuration screen (Audio Volumes, Text Speed, Auto-Forward)."""

    _VOL_FIELDS: tuple[tuple[str, str, float], ...] = (
        ("Master Volume", "master_volume", 1.0),
        ("Music Volume", "music_volume", 0.8),
        ("Ambient Volume", "ambient_volume", 0.8),
        ("SFX Volume", "sfx_volume", 1.0),
        ("Voice Volume", "voice_volume", 1.0),
    )

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__(
            "preferences", viewport_width=viewport_width, viewport_height=viewport_height
        )
        self.session: GameSessionProtocol | None = None
        self.rebuild_layout()

    def _apply_and_save(self, apply: bool = False) -> None:
        if self.session is None:
            return
        if apply:
            self.session.apply_preferences()
        self.session.save_preferences()

    def rebuild_layout(self) -> None:
        """Reconstruct volume sliders, text speed controls, and language buttons."""
        self.buttons.clear()
        self.sliders.clear()
        self.labels.clear()
        prefs = getattr(self.session, "preferences", None)
        vh = max(1, round(self._content_rect().height))
        fs16 = scale_font_size(16, vh)

        def _add_slider(idx: int, title: str, norm_val: float, cb: Callable[[float], None]) -> None:
            y = 110.0 + idx * 46.0
            self.labels.append(
                Label(title, self.px(100.0), self.py(y + 2.0), color=_TEXT_COLOR, font_size=fs16)
            )
            self.sliders.append(
                Slider(
                    self.srect(280.0, y, 300.0, 22.0),
                    value=max(0.0, min(1.0, norm_val)),
                    on_change=cb,
                )
            )

        for idx, (label_text, field, default) in enumerate(self._VOL_FIELDS):
            val = getattr(prefs, field, default) if prefs else default

            def _vol_cb(v: float, f: str = field) -> None:
                if prefs is not None:
                    setattr(prefs, f, v)
                    self._apply_and_save(apply=True)

            _add_slider(idx, label_text, val, _vol_cb)

        raw_speed = getattr(prefs, "text_speed", 50.0) if prefs else 50.0
        speed_norm = (
            1.0 if raw_speed <= 0.0 else ((max(20.0, min(200.0, raw_speed)) - 20.0) / 180.0) * 0.99
        )

        def _speed_cb(val: float) -> None:
            if prefs is not None:
                prefs.text_speed = 0.0 if val >= 0.99 else 20.0 + (max(0.0, val) / 0.99) * 180.0
                self._apply_and_save(apply=True)

        _add_slider(5, "Text Speed", speed_norm, _speed_cb)

        raw_auto = getattr(prefs, "auto_forward_time", 3.0) if prefs else 3.0

        def _auto_cb(val: float) -> None:
            if prefs is not None:
                prefs.auto_forward_time = 1.0 + val * 9.0
                self._apply_and_save()

        _add_slider(6, "Auto Forward", (raw_auto - 1.0) / 9.0, _auto_cb)

        self.buttons.append(
            Button(self.srect(100.0, 520.0, 140.0, 40.0), "Back", action=_hide_screen_cb(self))
        )
        self.labels.append(
            Label(
                "Options",
                self.px(680.0),
                self.py(112.0),
                color=_TEXT_COLOR,
                font_size=scale_font_size(18, vh),
            )
        )

        def _toggle_fs() -> None:
            if self.session is not None:
                self.session.request_fullscreen()
            elif prefs is not None:
                prefs.fullscreen = not bool(getattr(prefs, "fullscreen", False))
                self._apply_and_save()
            self.rebuild_layout()

        def _toggle_bool(attr: str, default: bool) -> Callable[[], None]:
            def _cb() -> None:
                if prefs is not None:
                    setattr(prefs, attr, not bool(getattr(prefs, attr, default)))
                    self._apply_and_save()
                self.rebuild_layout()

            return _cb

        cur_locale = str(getattr(prefs, "locale", "en")) if prefs else "en"
        avail = list(self.session.available_locales()) if self.session is not None else []
        avail_locales = avail or ["en"]

        def _cycle_locale() -> None:
            if prefs is None:
                return
            next_loc = (
                avail_locales[(avail_locales.index(cur_locale) + 1) % len(avail_locales)]
                if cur_locale in avail_locales
                else avail_locales[0]
            )
            if self.session is not None:
                self.session.set_locale(next_loc)
            else:
                prefs.locale = next_loc
                self._apply_and_save()
            self.rebuild_layout()

        toggles: list[tuple[str, Callable[[], None]]] = [
            (
                f"Fullscreen: {'[ ON ]' if (prefs and getattr(prefs, 'fullscreen', False)) else '[ OFF ]'}",
                _toggle_fs,
            ),
            (
                f"Skip Unseen: {'[ ON ]' if (prefs and getattr(prefs, 'skip_unseen', False)) else '[ OFF ]'}",
                _toggle_bool("skip_unseen", False),
            ),
            (
                f"Autosave: {'[ ON ]' if (getattr(prefs, 'autosave_enabled', True) if prefs else True) else '[ OFF ]'}",
                _toggle_bool("autosave_enabled", True),
            ),
            (f"Language: {cur_locale.upper()}", _cycle_locale),
        ]
        self.buttons.extend(
            _make_column_buttons(self, toggles, x=680.0, y0=146.0, step_y=46.0, w=220.0, h=36.0)
        )
        self._restore_focus_highlight()

    def on_exit(self, session: GameSessionProtocol) -> None:
        """Handle preferences screen exit and persist changes to disk."""
        super().on_exit(session)
        session.save_preferences()

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render preferences screen controls, labels, and sliders."""
        rect = _draw_screen_header(self, backend, width, height, "Preferences", title_x=100.0)
        for lbl in self.labels:
            lbl.draw(backend)
        vh = max(1, round(rect.height))
        val_fs = scale_font_size(14, vh)
        for idx, s in enumerate(self.sliders):
            s.draw(
                backend,
                bar_color=_BUTTON_FILL,
                fill_color=_PRIMARY_COLOR,
                focused=(idx == self._focused_slider_index),
                focus_color=_ACCENT_COLOR,
            )
            if idx < 5:
                val_text = f"{round(s.value * 100)}%"
            elif idx == 5:
                val_text = "Instant" if s.value >= 0.99 else f"{round(20.0 + (s.value / 0.99) * 180.0)} cps"
            else:
                val_text = f"{1.0 + s.value * 9.0:.1f}s"
            backend.draw_text(
                s.rect.x + s.rect.width + self.sx(14.0),
                s.rect.y + s.rect.height / 2.0,
                val_text,
                color=_MUTED_TEXT_COLOR,
                font_size=val_fs,
                anchor_x=TextAnchor.LEFT,
                anchor_y=TextAnchor.MIDDLE,
            )
        _draw_std_buttons(self, backend)


class HistoryScreen(Screen):
    """Backlog / History screen displaying past dialogue and narration."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__("history", viewport_width=viewport_width, viewport_height=viewport_height)
        self.session: GameSessionProtocol | None = None
        self.scroll_offset: int = 0
        self._last_built_scroll_offset: int | None = None
        self._last_built_entry_count: int | None = None
        self._last_built_viewport: tuple[int, int] | None = None
        self._dragging_scrollbar: bool = False
        self._entry_rects: list[tuple[Rect, int]] = []
        self._rebuild_buttons()

    def on_enter(self, session: GameSessionProtocol) -> None:
        """Handle history screen entry, resetting scroll offset."""
        self.scroll_offset = 0
        super().on_enter(session)

    def rebuild_layout(self) -> None:
        """Rebuild history scroll buttons and voice replay triggers."""
        self._rebuild_buttons()

    def replay_voice(self, voice: str) -> None:
        """Replay recorded voice audio for a backlog entry."""
        if not voice or self.session is None:
            return
        self.session.play_voice(voice)

    def _visible_entries(self) -> tuple[list[Any], list[Any]]:
        backlog = getattr(self.session, "backlog", None) if self.session is not None else None
        entries = backlog.entries if backlog else []
        end_idx = len(entries) - self.scroll_offset
        return entries, entries[max(0, end_idx - 7) : end_idx]

    def _rebuild_buttons(self) -> None:
        self.buttons = [
            Button(self.srect(1100.0, 110.0, 100.0, 40.0), "^ Up", action=self.scroll_up),
            Button(self.srect(1100.0, 170.0, 100.0, 40.0), "v Down", action=self.scroll_down),
            Button(self.srect(100.0, 620.0, 140.0, 40.0), "Back", action=_hide_screen_cb(self)),
        ]
        entries, displayed = self._visible_entries()
        self._last_built_scroll_offset = self.scroll_offset
        self._last_built_entry_count = len(entries)
        self._last_built_viewport = (self.viewport_width, self.viewport_height)

        for idx, entry in enumerate(displayed):
            voice = getattr(entry, "voice", None)
            if voice:
                vstr = str(voice)
                self.buttons.append(
                    Button(
                        self.srect(60.0, 106.0 + idx * 65.0, 32.0, 28.0),
                        "[>]",
                        action=lambda v=vstr: self.replay_voice(v),
                        voice=vstr,
                    )
                )
        self._restore_focus_highlight()

    def scroll_up(self) -> None:
        """Scroll backward toward older dialogue entries."""
        if self.session is None:
            return
        backlog = getattr(self.session, "backlog", None)
        if self.scroll_offset + 7 < (len(backlog.entries) if backlog else 0):
            self.scroll_offset += 1
            self._rebuild_buttons()

    def scroll_down(self) -> None:
        """Scroll forward toward newer dialogue entries."""
        if self.session is not None and self.scroll_offset > 0:
            self.scroll_offset -= 1
            self._rebuild_buttons()

    def _scrollbar_rect(self) -> Rect:
        return self.srect(1072.0, 110.0, 12.0, 490.0)

    def _set_scroll_from_y(self, y: float) -> None:
        backlog = getattr(self.session, "backlog", None) if self.session is not None else None
        total = len(backlog.entries) if backlog else 0
        max_offset = max(0, total - 7)
        if max_offset <= 0:
            return
        track = self._scrollbar_rect()
        ratio = max(0.0, min(1.0, (y - track.y) / max(1.0, track.height)))
        new_offset = round((1.0 - ratio) * max_offset)
        if new_offset != self.scroll_offset:
            self.scroll_offset = new_offset
            self._rebuild_buttons()

    def handle_mouse_click(self, x: float, y: float) -> bool:
        if super().handle_mouse_click(x, y):
            return True
        track = self._scrollbar_rect()
        if (
            track.x <= x <= track.x + track.width
            and track.y <= y <= track.y + track.height
        ):
            self._dragging_scrollbar = True
            self._set_scroll_from_y(y)
            return True
        for er, abs_idx in self._entry_rects:
            if er.x <= x <= er.x + er.width and er.y <= y <= er.y + er.height:
                jump_fn = getattr(self.session, "rollback_to_backlog_index", None)
                if callable(jump_fn) and jump_fn(abs_idx):
                    screens = getattr(self.session, "screens", None)
                    if screens is not None:
                        screens.hide(self.session)
                    return True
        return False

    def handle_mouse_move(self, x: float, y: float) -> bool:
        changed = super().handle_mouse_move(x, y)
        if self._dragging_scrollbar:
            self._set_scroll_from_y(y)
            return True
        return changed

    def handle_mouse_release(self, x: float, y: float) -> bool:
        if self._dragging_scrollbar:
            self._dragging_scrollbar = False
            return True
        return super().handle_mouse_release(x, y)

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        """Render dialogue history lines, speaker labels, and navigation buttons."""
        super().draw(backend, width, height)
        entries, displayed = self._visible_entries()
        if self.session is not None and (
            not self.buttons
            or self._last_built_scroll_offset != self.scroll_offset
            or self._last_built_entry_count != len(entries)
            or self._last_built_viewport != (self.viewport_width, self.viewport_height)
        ):
            self._rebuild_buttons()

        rect = self._content_rect()
        vh = max(1, round(rect.height))
        backend.draw_rect(rect.x, rect.y, rect.width, rect.height, _BG_COLOR)
        title_x = self.px(100.0)
        entry_fs = scale_font_size(14, vh)
        backend.draw_text(
            title_x,
            self.py(40.0),
            "Dialogue History",
            color=_TEXT_COLOR,
            font_size=scale_font_size(28, vh),
            anchor_x=TextAnchor.LEFT,
            anchor_y=TextAnchor.TOP,
        )

        if not entries:
            backend.draw_text(
                title_x,
                self.py(120.0),
                "No dialogue recorded yet.",
                color=_MUTED_TEXT_COLOR,
                font_size=scale_font_size(16, vh),
            )
            _draw_std_buttons(self, backend)
            return

        curr_y, step_y, max_y = self.py(110.0), self.sy(65.0), self.py(600.0)
        max_w, line_h = self.sx(960.0), float(entry_fs) * 1.35
        voice_btns = [b for b in self.buttons if getattr(b, "voice", None)]
        v_idx = 0
        self._entry_rects.clear()
        start_abs_idx = max(0, len(entries) - self.scroll_offset - len(displayed))

        for disp_idx, entry in enumerate(displayed):
            if curr_y + line_h > max_y:
                break
            entry_top = curr_y
            if getattr(entry, "voice", None) and v_idx < len(voice_btns):
                voice_btns[v_idx].rect = Rect(
                    self.px(60.0), curr_y - self.sy(4.0), self.sx(32.0), self.sy(28.0)
                )
                v_idx += 1
            plain_text = parse_text_tags(entry.text).plain_text
            text_x, text_col, avail_w = title_x, _MUTED_TEXT_COLOR, max_w
            if entry.speaker:
                emo = getattr(entry, "emotion", None)
                spk_text = f"{entry.speaker} ({emo})" if emo else entry.speaker
                spk_w = backend.measure_text(spk_text, font_size=entry_fs, bold=True)[0] or len(
                    spk_text
                ) * 9.0 * (self._content_rect().width / 1280.0)
                col_w = backend.measure_text(": ", font_size=entry_fs)[0] or 12.0 * (
                    self._content_rect().width / 1280.0
                )
                backend.draw_text(
                    title_x, curr_y, spk_text, color=_ACCENT_COLOR, font_size=entry_fs, bold=True
                )
                backend.draw_text(
                    title_x + spk_w, curr_y, ": ", color=_ACCENT_COLOR, font_size=entry_fs
                )
                text_x, text_col, avail_w = (
                    title_x + spk_w + col_w,
                    _TEXT_COLOR,
                    max(100.0, max_w - spk_w - col_w),
                )

            wrapped = get_wrapped_lines(
                plain_text, avail_w, backend.measure_text, font_size=entry_fs
            )
            lines = [w[0] if isinstance(w, tuple) else w for w in wrapped] or [plain_text]
            for line_idx, line_str in enumerate(lines[:3]):
                backend.draw_text(
                    text_x, curr_y + line_idx * line_h, line_str, color=text_col, font_size=entry_fs
                )
            row_advance = max(step_y, min(len(lines), 3) * line_h + self.sy(15.0))
            self._entry_rects.append(
                (Rect(title_x, entry_top, max_w, row_advance), start_abs_idx + disp_idx)
            )
            curr_y += row_advance

        if len(entries) > 7:
            track = self._scrollbar_rect()
            backend.draw_rect(
                track.x, track.y, track.width, track.height, Color(1.0, 1.0, 1.0, 0.08)
            )
            max_offset = max(1, len(entries) - 7)
            thumb_h = max(self.sy(28.0), track.height * (7.0 / len(entries)))
            ratio = 1.0 - (self.scroll_offset / max_offset)
            thumb_y = track.y + (track.height - thumb_h) * ratio
            backend.draw_rect(track.x, thumb_y, track.width, thumb_h, _ACCENT_COLOR)

        for unused_btn in voice_btns[v_idx:]:
            unused_btn.enabled = False
            unused_btn.hovered = False
        _draw_std_buttons(self, backend)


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
        def _confirm() -> None:
            cb = self._on_confirm
            if self.session is not None and self.session.screens is not None:
                self.session.screens.hide(self.session)
            if cb is not None:
                cb()

        self.buttons = [
            Button(self.srect(466.0, 402.0, 160.0, 44.0), "Confirm", action=_confirm),
            Button(self.srect(654.0, 402.0, 160.0, 44.0), "Cancel", action=_hide_screen_cb(self)),
        ]

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        super().draw(backend, width, height)
        rect = self._content_rect()
        backend.draw_rect(rect.x, rect.y, rect.width, rect.height, Color.from_bytes(0, 0, 0, 175))
        box = self.srect(380.0, 250.0, 520.0, 220.0)
        backend.draw_rect(
            box.x,
            box.y,
            box.width,
            box.height,
            Color.from_bytes(24, 28, 38, 248),
            border_color=_ACCENT_COLOR,
            border_width=2.0,
        )
        backend.draw_text(
            rect.x + rect.width / 2.0,
            box.y + self.sy(54.0),
            self.message,
            color=_TEXT_COLOR,
            font_size=scale_font_size(_FONT_SIZE, max(1, round(rect.height))),
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.TOP,
        )
        _draw_std_buttons(self, backend)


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
        self.current_page: int = 0
        self.preview_cg: str | None = None
        self.rebuild_layout()

    def _get_unlocks(self) -> Any:
        return getattr(self.session, "unlocks", None) if self.session is not None else None

    def _build_grid_buttons(
        self,
        items: list[str],
        cols: int,
        label_fn: Callable[[str], str],
        action_fn: Callable[[str], Callable[[], None]],
    ) -> None:
        page_items = items[self.current_page * 12 : (self.current_page + 1) * 12]
        for i, item_id in enumerate(page_items):
            rect = self.srect(120.0 + (i % cols) * 264.0, 180.0 + (i // cols) * 68.0, 240.0, 52.0)
            self.buttons.append(Button(rect, label_fn(item_id), action=action_fn(item_id)))
        if len(items) > 12:
            total_pages = (len(items) + 11) // 12

            def _page(delta: int) -> None:
                self.current_page = (self.current_page + delta) % total_pages
                self.rebuild_layout()

            self.buttons.extend(
                _make_pager_buttons(self, _page, prev_x=920.0, next_x=1080.0, y=644.0, h=44.0)
            )

    def rebuild_layout(self) -> None:
        self.buttons = []
        self.sliders = []
        if self.preview_cg is not None:

            def _close_preview() -> None:
                self.preview_cg = None
                self.rebuild_layout()

            self.buttons.append(
                Button(self.srect(1120.0, 650.0, 130.0, 44.0), "Close", action=_close_preview)
            )
            return

        def _select_tab(k: str) -> None:
            self.current_tab, self.current_page = k, 0
            self.rebuild_layout()

        self.buttons.extend(
            _make_tab_buttons(
                self, self.TABS, self.current_tab, _select_tab,
                x0=216.0, y=110.0, step_x=216.0, w=200.0, h=40.0,
            )
        )

        unlocks = self._get_unlocks()
        if unlocks is not None:
            if self.current_tab == "gallery":

                def _view_cg(cid: str) -> Callable[[], None]:
                    def _view() -> None:
                        self.preview_cg = cid
                        self.rebuild_layout()

                    return _view

                self._build_grid_buttons(list(unlocks.unlocked_cgs), 4, lambda c: c, _view_cg)
            elif self.current_tab == "music":

                def _play_track(tid: str) -> Callable[[], None]:
                    def _play() -> None:
                        audio = getattr(self.session, "audio", None) if self.session else None
                        if audio is not None:
                            audio.play("music", tid, loop=True)

                    return _play

                self._build_grid_buttons(
                    list(unlocks.unlocked_tracks), 3, lambda t: f"Play: {t}", _play_track
                )

                def _stop_music() -> None:
                    audio = getattr(self.session, "audio", None) if self.session else None
                    if audio is not None:
                        audio.stop("music")

                self.buttons.append(
                    Button(self.srect(240.0, 644.0, 160.0, 44.0), "Stop Music", action=_stop_music)
                )
            elif self.current_tab == "scenes":

                def _replay_scene(sid: str) -> Callable[[], None]:
                    def _replay() -> None:
                        if self.session is not None:
                            self.session.replay_scene(sid)

                    return _replay

                self._build_grid_buttons(
                    list(unlocks.unlocked_scenes), 3, lambda s: s, _replay_scene
                )

        self.buttons.append(
            Button(self.srect(80.0, 644.0, 140.0, 44.0), "Back", action=_hide_screen_cb(self))
        )
        self._restore_focus_highlight()

    def on_enter(self, session: GameSessionProtocol) -> None:
        self.preview_cg = None
        self.current_page = 0
        super().on_enter(session)

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        super().draw(backend, width, height)
        rect = self._content_rect()
        vh = max(1, round(rect.height))
        backend.draw_rect(rect.x, rect.y, rect.width, rect.height, _BG_COLOR)
        if self.preview_cg is not None:
            backend.draw_image(self.preview_cg, rect.x, rect.y, rect.width, rect.height)
            _draw_std_buttons(self, backend)
            return

        backend.draw_text(
            rect.x + rect.width / 2.0,
            self.py(40.0),
            "Extras",
            color=_ACCENT_COLOR,
            font_size=scale_font_size(_TITLE_FONT_SIZE, vh),
            anchor_x=TextAnchor.CENTER,
            anchor_y=TextAnchor.TOP,
        )
        unlocks = self._get_unlocks()
        fs16 = scale_font_size(_FONT_SIZE, vh)
        empty_msg: str | None = None
        if self.current_tab == "achievements":
            achs = unlocks.achievements if unlocks is not None else ()
            if not achs:
                empty_msg = "No achievements unlocked yet."
            else:
                for i, ach_id in enumerate(achs[self.current_page * 12 : (self.current_page + 1) * 12]):
                    backend.draw_text(
                        self.px(140.0),
                        self.py(190.0 + i * 36.0),
                        f"[Unlocked] {ach_id}",
                        color=_TEXT_COLOR,
                        font_size=fs16,
                    )
        elif unlocks is not None:
            tab_empty = {
                "gallery": (unlocks.unlocked_cgs, "No CGs unlocked yet."),
                "music": (unlocks.unlocked_tracks, "No music tracks unlocked yet."),
                "scenes": (unlocks.unlocked_scenes, "No scenes unlocked yet."),
            }
            pair = tab_empty.get(self.current_tab)
            if pair is not None and not pair[0]:
                empty_msg = pair[1]

        if empty_msg is not None:
            backend.draw_text(
                rect.x + rect.width / 2.0,
                self.py(240.0),
                empty_msg,
                color=_MUTED_TEXT_COLOR,
                font_size=fs16,
                anchor_x=TextAnchor.CENTER,
                anchor_y=TextAnchor.TOP,
            )
        _draw_std_buttons(self, backend)
