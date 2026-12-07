"""Composable UINode-based screen manager and built-in visual novel menus."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, ClassVar

from eager.backends.types import UIDrawBackend
from eager.core.layout import scale_font_size
from eager.core.text import TextAnchor, parse_text_tags
from eager.core.types import Color, Rect
from eager.ui.components import _ViewportBox
from eager.ui.layout import (
    ButtonNode,
    EdgeInsets,
    GridBox,
    HBox,
    HistoryEntryNode,
    ImageNode,
    LabelNode,
    Padding,
    Panel,
    SaveSlotNode,
    ScrollContainer,
    SliderNode,
    Spacer,
    Stack,
    UINode,
    VBox,
    collect_nodes,
)
from eager.ui.theme import DEFAULT_THEME, ThemeSpec

logger = logging.getLogger(__name__)

__all__ = [
    "ConfirmModalScreen",
    "ExtrasScreen",
    "GameMenuScreen",
    "HistoryScreen",
    "PreferencesScreen",
    "SaveLoadScreen",
    "Screen",
    "ScreenManager",
    "TitleScreen",
]


# ── Screen Base & Manager ────────────────────────────────────────────────────


class Screen(_ViewportBox):
    """Base class for visual novel modal/full-screen UI menus."""

    def __init__(self, name: str, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__(viewport_width, viewport_height)
        self.name: str = name
        self.session: Any = None
        self.visible: bool = False
        self.dismissible: bool = True
        self.theme: ThemeSpec = DEFAULT_THEME
        self.root_node: UINode | None = None
        self._focused_index: int = -1
        self._dragging_node: UINode | None = None

    @property
    def buttons(self) -> list[ButtonNode]:
        """Return all :class:`ButtonNode` instances in ``self.root_node``."""
        return collect_nodes(self.root_node, ButtonNode)

    @property
    def sliders(self) -> list[SliderNode]:
        """Return all :class:`SliderNode` instances in ``self.root_node``."""
        return collect_nodes(self.root_node, SliderNode)

    def _ui_scale(self) -> tuple[float, float]:
        rect = self._content_rect()
        return (rect.width / 1280.0, rect.height / 720.0)

    def _focusables(self) -> list[UINode]:
        return self.root_node.iter_focusable() if self.root_node is not None else []

    def _sync_focus(self) -> None:
        focusables = self._focusables()
        if self._focused_index >= len(focusables):
            self._focused_index = -1
        for idx, node in enumerate(focusables):
            node.focused = idx == self._focused_index

    def _set_root(self, node: UINode) -> None:
        self.root_node = node
        node.layout(self._content_rect())
        self._sync_focus()

    def _centered_menu_root(
        self,
        title: str,
        items: list[tuple[str, Callable[[], None]]],
        *,
        fill_role: str,
        top_space: float,
        title_height: float,
        title_gap: float,
        btn_height: float,
        btn_gap: float,
    ) -> None:
        sx, sy = self._ui_scale()
        bw = self.theme.button_width * sx
        self._set_root(
            Panel(
                VBox(
                    [
                        Spacer(height=top_space * sy),
                        LabelNode(
                            title,
                            font_role="title",
                            color_role="accent",
                            align_x=TextAnchor.CENTER,
                            height=title_height * sy,
                        ),
                        Spacer(height=title_gap * sy),
                        VBox(
                            [ButtonNode(lbl, cb, width=bw, height=btn_height * sy) for lbl, cb in items],
                            gap=btn_gap * sy,
                            align="center",
                        ),
                        Spacer(),
                    ],
                    gap=0.0,
                    align="center",
                ),
                fill_role=fill_role,
                border_width=0.0,
            )
        )

    def _focus_node(self, target: UINode | None) -> None:
        focusables = self._focusables()
        if target is not None and target in focusables:
            self._focused_index = focusables.index(target)
        self._sync_focus()

    def set_viewport(self, width: int, height: int, *, bounds: Rect | None = None) -> None:
        if self.viewport_width != width or self.viewport_height != height or self._bounds != bounds:
            super().set_viewport(width, height, bounds=bounds)
            self.rebuild_layout()

    def rebuild_layout(self) -> None:
        """Recompute layout tree geometry based on current viewport dimensions."""

    def on_enter(self, session: Any) -> None:
        self.visible = True
        self.session = session
        ov = getattr(session, "overlay", None)
        if ov is not None and hasattr(ov, "width") and hasattr(ov, "height"):
            self.viewport_width, self.viewport_height = ov.width, ov.height
            self._bounds = getattr(ov, "_bounds", None)
        self.rebuild_layout()

    def on_exit(self, session: Any) -> None:
        self.visible = False
        self._dragging_node = None

    def on_cancel(self, session: Any = None) -> bool:
        return False

    def update(self, dt: float, session: Any = None) -> None:
        """Advance per-frame animations or timers while this screen is active."""

    def handle_mouse_move(self, x: float, y: float) -> bool:
        if self._dragging_node is not None:
            return self._dragging_node.handle_drag(x, y)
        if self.root_node is None:
            return False
        btns = self.buttons
        prev_hovered = [b.hovered for b in btns]
        self.root_node.handle_hover(x, y)
        new_hovered = [b.hovered for b in btns]
        changed = prev_hovered != new_hovered
        for idx, b in enumerate(btns):
            if b.hovered and not prev_hovered[idx]:
                self._focus_node(b)
                break
        return changed

    def handle_mouse_click(self, x: float, y: float) -> bool:
        if self.root_node is None:
            return False
        hit = self.root_node.hit_test(x, y)
        handled = self.root_node.handle_click(x, y)
        if handled:
            self._dragging_node = hit if (hit is not None and hit.draggable) else None
            if hit is not None and hit.focusable:
                self._focus_node(hit)
        else:
            self._dragging_node = None
        return handled

    def handle_mouse_release(self, x: float, y: float) -> bool:
        if self._dragging_node is not None:
            self._dragging_node.handle_release(x, y)
            self._dragging_node = None
            return True
        return False

    def handle_scroll(self, delta: float) -> bool:
        if self.root_node is None:
            return False
        return self.root_node.handle_scroll(delta)

    def handle_key(self, key_name: str, session: Any = None) -> bool:
        k = key_name.strip().lower()
        focusables = self._focusables()

        if 0 <= self._focused_index < len(focusables) and focusables[
            self._focused_index
        ].handle_key(k):
            return True

        if (
            k in ("left", "nav_left", "right", "nav_right")
            and self._focused_index < 0
            and focusables
            and not self.buttons
        ):
            self._focused_index = 0
            self._sync_focus()
            return focusables[0].handle_key(k)

        if k in (
            "up",
            "nav_up",
            "left",
            "nav_left",
            "shift+tab",
            "down",
            "nav_down",
            "right",
            "nav_right",
            "tab",
        ):
            if not focusables:
                return False
            step = -1 if k in ("up", "nav_up", "left", "nav_left", "shift+tab") else 1
            if 0 <= self._focused_index < len(focusables):
                self._focused_index = (self._focused_index + step) % len(focusables)
            else:
                self._focused_index = len(focusables) - 1 if step < 0 else 0
            self._sync_focus()
            return True

        if k in ("pageup", "scroll_up"):
            return self.handle_scroll(1.0)
        if k in ("pagedown", "scroll_down"):
            return self.handle_scroll(-1.0)
        return False

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        if self.viewport_width != width or self.viewport_height != height:
            self.set_viewport(width, height)
        if self.root_node is not None:
            vh = max(1.0, self._content_rect().height)
            self.root_node.draw(backend, self.theme.scaled(vh))


class ScreenManager:
    """Stack and registry of screens."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        self.screens: dict[str, Screen] = {}
        self.active_screen: Screen | None = None
        self._history_stack: list[str] = []
        self.viewport_width: int = viewport_width
        self.viewport_height: int = viewport_height
        self._bounds: Rect | None = None
        self.ui_sounds: dict[str, str] = {}
        self.transition_duration: float = 0.15
        self._transition_timer: float = 0.0

    def set_ui_sounds(
        self, *, hover: str | None = None, click: str | None = None, back: str | None = None
    ) -> None:
        for key, val in (("hover", hover), ("click", click), ("back", back)):
            if val is not None:
                self.ui_sounds[key] = val

    def _play_ui_sound(self, kind: str, session: Any = None) -> None:
        asset_id = self.ui_sounds.get(kind)
        if not asset_id:
            return
        sess = session or getattr(self.active_screen, "session", None)
        audio = getattr(sess, "audio", None) if sess is not None else None
        if audio is not None and hasattr(audio, "play"):
            audio.play("ui", asset_id, loop=False)

    def set_viewport(self, width: int, height: int, *, bounds: Rect | None = None) -> None:
        self.viewport_width, self.viewport_height, self._bounds = width, height, bounds
        for screen in self.screens.values():
            screen.set_viewport(width, height, bounds=bounds)

    def register(self, screen: Screen) -> None:
        self.screens[screen.name] = screen
        screen.set_viewport(self.viewport_width, self.viewport_height, bounds=self._bounds)

    @property
    def is_active(self) -> bool:
        return self.active_screen is not None and self.active_screen.visible

    @property
    def _active(self) -> Screen | None:
        return self.active_screen if self.is_active else None

    def _activate(self, screen: Screen, session: Any) -> None:
        self.active_screen = screen
        screen.set_viewport(self.viewport_width, self.viewport_height, bounds=self._bounds)
        screen.on_enter(session)

    def show(self, name: str, session: Any) -> bool:
        if name not in self.screens:
            logger.warning("Requested unknown screen %r", name)
            return False
        logger.debug("Showing screen %r", name)
        if self.active_screen is not None:
            if self.active_screen.name != name:
                self._history_stack.append(self.active_screen.name)
            self.active_screen.on_exit(session)
        self._activate(self.screens[name], session)
        self._transition_timer = self.transition_duration
        return True

    def hide(self, session: Any) -> None:
        if self.active_screen is None:
            return
        logger.debug("Hiding screen %r", self.active_screen.name)
        self._play_ui_sound("back", session)
        self.active_screen.on_exit(session)
        if (
            self._history_stack
            and (prev := self.screens.get(self._history_stack.pop())) is not None
        ):
            self._activate(prev, session)
            return
        self.active_screen = None

    def hide_all(self, session: Any) -> None:
        if self.active_screen is not None:
            logger.debug("Hiding screen %r", self.active_screen.name)
            self.active_screen.on_exit(session)
            self.active_screen = None
        self._history_stack.clear()

    def handle_mouse_move(self, x: float, y: float) -> bool:
        changed = bool(s.handle_mouse_move(x, y)) if (s := self._active) else False
        if changed:
            self._play_ui_sound("hover")
        return changed

    def handle_mouse_click(self, x: float, y: float) -> bool:
        clicked = s.handle_mouse_click(x, y) if (s := self._active) else False
        if clicked:
            self._play_ui_sound("click")
        return clicked

    def handle_mouse_release(self, x: float, y: float) -> bool:
        return (
            bool(s.handle_mouse_release(x, y))
            if (s := self._active) and hasattr(s, "handle_mouse_release")
            else False
        )

    def handle_scroll(self, delta: float) -> bool:
        return bool(s.handle_scroll(delta)) if (s := self._active) else False

    def cancel(self, session: Any = None) -> bool:
        if not (s := self._active):
            return False
        if callable(on_cancel := getattr(s, "on_cancel", None)) and on_cancel(session):
            return True
        if not getattr(s, "dismissible", True):
            return True
        self.hide(session)
        return True

    def handle_key(self, key_name: str, session: Any = None) -> bool:
        if not (s := self._active):
            return False
        return (
            self.cancel(session)
            if key_name.lower() in ("escape", "cancel")
            else s.handle_key(key_name, session)
        )

    def update(self, dt: float, session: Any = None) -> None:
        if self._transition_timer > 0.0:
            self._transition_timer = max(0.0, self._transition_timer - max(0.0, float(dt)))
        if (s := self._active) and callable(fn := getattr(s, "update", None)):
            fn(dt, session)

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        if self.viewport_width != width or self.viewport_height != height:
            self.set_viewport(width, height, bounds=self._bounds)
        if s := self._active:
            s.draw(backend, width, height)
            if (
                0.0 < self._transition_timer < self.transition_duration
                and self.transition_duration > 0.0
            ):
                alpha = min(1.0, self._transition_timer / self.transition_duration) * 0.45
                rect = s._content_rect()
                backend.draw_rect(
                    rect.x, rect.y, rect.width, rect.height, Color(0.0, 0.0, 0.0, alpha)
                )


# ── Built-in Screens ─────────────────────────────────────────────────────────


def _prompt_confirm(session: Any, message: str, on_confirm: Callable[[], None]) -> None:
    screens = session.screens if session is not None else None
    confirm_scr = screens.screens.get("confirm") if screens is not None else None
    if confirm_scr is not None and screens is not None:
        confirm_scr.configure(message, on_confirm)
        screens.show("confirm", session)
    else:
        on_confirm()


def _quit_action(session: Any) -> None:
    def _do_quit() -> None:
        if session is not None:
            from eager.core.events import InputAction

            session.handle_input(InputAction.QUIT)

    _prompt_confirm(session, "Quit the game?", _do_quit)


def _show_screen_cb(screen: Screen, name: str) -> Callable[[], None]:
    return lambda: (
        screen.session.screens.show(name, screen.session)
        if screen.session is not None and screen.session.screens is not None
        else None
    )


def _hide_screen_cb(screen: Screen) -> Callable[[], None]:
    return lambda: (
        screen.session.screens.hide(screen.session)
        if screen.session is not None and screen.session.screens is not None
        else None
    )


def _empty_notice(message: str, top_space: float) -> VBox:
    return VBox(
        [
            Spacer(height=top_space),
            LabelNode(message, color_role="muted", align_x=TextAnchor.CENTER),
            Spacer(),
        ],
        flex=1.0,
    )


def _make_tabs_row(
    tabs: tuple[tuple[str, str], ...],
    current_tab: str,
    on_select: Callable[[str], None],
    *,
    width: float,
    height: float,
    gap: float,
    justify: str = "start",
) -> HBox:
    return HBox(
        [
            ButtonNode(
                f"[{label}]" if current_tab == key else label,
                action=lambda k=key: on_select(k),
                width=width,
                height=height,
            )
            for key, label in tabs
        ],
        gap=gap,
        justify=justify,
        height=height,
    )


def _make_pager_nodes(
    on_page: Callable[[int], None],
    *,
    btn_w: float,
    btn_h: float,
    page_text: str | None = None,
    label_w: float = 0.0,
) -> list[UINode]:
    nodes: list[UINode] = [
        ButtonNode("< Prev", action=lambda: on_page(-1), width=btn_w, height=btn_h),
    ]
    if page_text is not None:
        nodes.append(
            LabelNode(
                page_text,
                font_role="small",
                color_role="muted",
                align_x=TextAnchor.CENTER,
                width=label_w,
                height=btn_h,
            )
        )
    nodes.append(ButtonNode("Next >", action=lambda: on_page(1), width=btn_w, height=btn_h))
    return nodes


class TitleScreen(Screen):
    """Main menu screen (Start Game, Load Game, Preferences, Extras, Quit)."""

    def __init__(
        self, title: str = "Eager Visual Novel", viewport_width: int = 1280, viewport_height: int = 720
    ) -> None:
        self.title = title
        super().__init__("title", viewport_width=viewport_width, viewport_height=viewport_height)
        self.dismissible = False
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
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

        items = [
            ("Start Game", start_game),
            ("Load Game", _show_screen_cb(self, "load")),
            ("Preferences", _show_screen_cb(self, "preferences")),
            ("Extras", _show_screen_cb(self, "extras")),
            ("Quit", lambda: _quit_action(self.session)),
        ]
        self._centered_menu_root(
            self.title,
            items,
            fill_role="bg",
            top_space=160.0,
            title_height=56.0,
            title_gap=64.0,
            btn_height=self.theme.button_height,
            btn_gap=self.theme.gap,
        )


class GameMenuScreen(Screen):
    """In-game pause and navigation menu."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__("game_menu", viewport_width=viewport_width, viewport_height=viewport_height)
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        def return_to_title() -> None:
            _prompt_confirm(
                self.session,
                "Return to Main Menu? Unsaved progress will be lost.",
                lambda: self.session.return_to_title() if self.session is not None else None,
            )

        items = [
            ("Resume", _hide_screen_cb(self)),
            ("Save Game", _show_screen_cb(self, "save")),
            ("Load Game", _show_screen_cb(self, "load")),
            ("Dialogue History", _show_screen_cb(self, "history")),
            ("Preferences", _show_screen_cb(self, "preferences")),
            ("Main Menu", return_to_title),
            ("Quit Game", lambda: _quit_action(self.session)),
        ]
        self._centered_menu_root(
            "Game Menu",
            items,
            fill_role="menu_bg",
            top_space=100.0,
            title_height=50.0,
            title_gap=25.0,
            btn_height=44.0,
            btn_gap=8.0,
        )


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
        self.mode, self.current_tab, self.current_page, self.total_pages, self.delete_mode = (
            mode,
            "slots",
            0,
            5,
            False,
        )
        super().__init__(mode, viewport_width=viewport_width, viewport_height=viewport_height)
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
                    if callable(del_fn := getattr(self.session, "delete_save_slot", None)):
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
                if (screens := getattr(self.session, "screens", None)) is not None:
                    screens.hide_all(self.session)

        return slot_action

    def rebuild_layout(self) -> None:
        sx, sy = self._ui_scale()
        save_mgr = getattr(self.session, "save_manager", None)
        prefix, count = self._TAB_SPECS.get(self.current_tab, ("Slot", 6))
        tag = self.current_tab if self.current_tab != "slots" else "slot"
        page_offset = self.current_page * count if self.current_tab == "slots" else 0

        slot_nodes: list[UINode] = []
        for i in range(count):
            slot_num = page_offset + i + 1
            sname = f"{tag}_{slot_num}"
            meta = save_mgr.get_slot_metadata(sname) if save_mgr else None
            thumb_id: str | None = None
            thumb_path: Any | None = None
            if meta is not None and save_mgr is not None and hasattr(save_mgr, "thumbnail_path"):
                tp = save_mgr.thumbnail_path(sname)
                if tp.is_file():
                    thumb_id, thumb_path = f"__thumb_{sname}", tp
            slot_nodes.append(
                SaveSlotNode(
                    self._format_slot_label(prefix, slot_num, meta),
                    action=self._make_slot_action(sname, meta is not None),
                    thumbnail=thumb_id,
                    thumbnail_path=thumb_path,
                )
            )

        def _select_tab(k: str) -> None:
            self.current_tab, self.current_page, self.delete_mode = k, 0, False
            self.rebuild_layout()

        def toggle_delete() -> None:
            self.delete_mode = not self.delete_mode
            self.rebuild_layout()

        footer_nodes: list[UINode] = [
            ButtonNode("Back", action=_hide_screen_cb(self), width=140.0 * sx, height=40.0 * sy),
            ButtonNode(
                "Delete: ON" if self.delete_mode else "Delete Slot",
                action=toggle_delete,
                width=140.0 * sx,
                height=40.0 * sy,
            ),
            Spacer(),
        ]
        if self.current_tab == "slots":

            def _page(delta: int) -> None:
                self.current_page = (self.current_page + delta) % self.total_pages
                self.rebuild_layout()

            footer_nodes.extend(
                _make_pager_nodes(
                    _page,
                    btn_w=100.0 * sx,
                    btn_h=40.0 * sy,
                    page_text=f"{self.current_page + 1}/{self.total_pages}",
                    label_w=60.0 * sx,
                )
            )

        self._set_root(
            Panel(
                Padding(
                    VBox(
                        [
                            LabelNode(
                                "Save Game" if self.mode == "save" else "Load Game",
                                font_role="header",
                                height=36.0 * sy,
                            ),
                            _make_tabs_row(
                                self._TABS,
                                self.current_tab,
                                _select_tab,
                                width=130.0 * sx,
                                height=32.0 * sy,
                                gap=12.0 * sx,
                            ),
                            GridBox(
                                slot_nodes,
                                columns=2,
                                rows=3,
                                gap_x=28.0 * sx,
                                gap_y=22.0 * sy,
                                flex=1.0,
                            ),
                            HBox(footer_nodes, gap=16.0 * sx, align="center", height=40.0 * sy),
                        ],
                        gap=14.0 * sy,
                    ),
                    insets=EdgeInsets(
                        top=36.0 * sy, right=220.0 * sx, bottom=40.0 * sy, left=220.0 * sx
                    ),
                ),
                fill_role="bg",
                border_width=0.0,
            )
        )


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
        super().__init__("preferences", viewport_width=viewport_width, viewport_height=viewport_height)
        self.rebuild_layout()

    def _apply_and_save(self, apply: bool = False) -> None:
        if self.session is None:
            return
        if apply:
            self.session.apply_preferences()
        self.session.save_preferences()

    def rebuild_layout(self) -> None:
        rect = self._content_rect()
        sx, sy = self._ui_scale()
        vh = max(1, round(rect.height))
        prefs = getattr(self.session, "preferences", None)

        slider_rows: list[UINode] = []

        def _add_slider_row(
            title: str,
            norm_val: float,
            cb: Callable[[float], None],
            fmt: Callable[[float], str],
        ) -> None:
            clamped = max(0.0, min(1.0, norm_val))
            val_lbl = LabelNode(
                fmt(clamped),
                font_role="small",
                color_role="muted",
                width=80.0 * sx,
                height=24.0 * sy,
            )

            def _on_change(v: float) -> None:
                cb(v)
                val_lbl.text = fmt(v)

            slider_rows.append(
                HBox(
                    [
                        LabelNode(title, width=170.0 * sx, height=24.0 * sy),
                        SliderNode(clamped, on_change=_on_change, width=300.0 * sx, height=22.0 * sy),
                        val_lbl,
                    ],
                    gap=12.0 * sx,
                    align="center",
                    height=28.0 * sy,
                )
            )

        for label_text, field_name, default in self._VOL_FIELDS:

            def _vol_cb(v: float, f: str = field_name) -> None:
                if prefs is not None:
                    setattr(prefs, f, v)
                    self._apply_and_save(apply=True)

            _add_slider_row(
                label_text,
                getattr(prefs, field_name, default) if prefs else default,
                _vol_cb,
                lambda v: f"{round(v * 100)}%",
            )

        raw_speed = getattr(prefs, "text_speed", 50.0) if prefs else 50.0
        speed_norm = (
            1.0
            if raw_speed <= 0.0
            else ((max(20.0, min(200.0, raw_speed)) - 20.0) / 180.0) * 0.99
        )

        def _speed_cb(val: float) -> None:
            if prefs is not None:
                prefs.text_speed = 0.0 if val >= 0.99 else 20.0 + (max(0.0, val) / 0.99) * 180.0
                self._apply_and_save(apply=True)

        _add_slider_row(
            "Text Speed",
            speed_norm,
            _speed_cb,
            lambda v: "Instant" if v >= 0.99 else f"{round(20.0 + (v / 0.99) * 180.0)} cps",
        )

        raw_auto = getattr(prefs, "auto_forward_time", 3.0) if prefs else 3.0

        def _auto_cb(val: float) -> None:
            if prefs is not None:
                prefs.auto_forward_time = 1.0 + val * 9.0
                self._apply_and_save()

        _add_slider_row(
            "Auto Forward",
            (raw_auto - 1.0) / 9.0,
            _auto_cb,
            lambda v: f"{1.0 + v * 9.0:.1f}s",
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
        avail_locales = (
            list(self.session.available_locales()) if self.session is not None else []
        ) or ["en"]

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

        def _on_off(attr: str, default: bool) -> str:
            return "[ ON ]" if (getattr(prefs, attr, default) if prefs else default) else "[ OFF ]"

        option_items = [
            (f"Fullscreen: {_on_off('fullscreen', False)}", _toggle_fs),
            (f"Skip Unseen: {_on_off('skip_unseen', False)}", _toggle_bool("skip_unseen", False)),
            (
                f"Autosave: {_on_off('autosave_enabled', True)}",
                _toggle_bool("autosave_enabled", True),
            ),
            (f"Language: {cur_locale.upper()}", _cycle_locale),
        ]
        options_col = VBox(
            [
                LabelNode(
                    "Options", font_size=scale_font_size(18, vh), height=30.0 * sy
                ),
                *[
                    ButtonNode(label, cb, width=220.0 * sx, height=36.0 * sy)
                    for label, cb in option_items
                ],
            ],
            gap=10.0 * sy,
            flex=0.9,
        )

        self._set_root(
            Panel(
                Padding(
                    VBox(
                        [
                            LabelNode("Preferences", font_role="header", height=38.0 * sy),
                            HBox(
                                [VBox(slider_rows, gap=18.0 * sy, flex=1.3), options_col],
                                gap=60.0 * sx,
                                flex=1.0,
                            ),
                            HBox(
                                [
                                    ButtonNode(
                                        "Back",
                                        action=_hide_screen_cb(self),
                                        width=140.0 * sx,
                                        height=40.0 * sy,
                                    )
                                ],
                                height=40.0 * sy,
                            ),
                        ],
                        gap=24.0 * sy,
                    ),
                    insets=EdgeInsets(
                        top=36.0 * sy, right=100.0 * sx, bottom=40.0 * sy, left=100.0 * sx
                    ),
                ),
                fill_role="bg",
                border_width=0.0,
            )
        )

    def on_exit(self, session: Any) -> None:
        super().on_exit(session)
        session.save_preferences()


class HistoryScreen(Screen):
    """Backlog / History screen displaying past dialogue and narration."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        self._scroll_container: ScrollContainer | None = None
        self._built_state: tuple[int, int, int] | None = None
        super().__init__("history", viewport_width=viewport_width, viewport_height=viewport_height)
        self.rebuild_layout()

    @property
    def scroll_offset(self) -> float:
        return self._scroll_container.scroll_offset if self._scroll_container is not None else 0.0

    @property
    def max_scroll(self) -> float:
        return self._scroll_container.max_scroll if self._scroll_container is not None else 0.0

    def on_enter(self, session: Any) -> None:
        super().on_enter(session)
        if self._scroll_container is not None:
            self._scroll_container.scroll_to_bottom()

    def replay_voice(self, voice: str) -> None:
        if voice and self.session is not None:
            self.session.play_voice(voice)

    def scroll_up(self) -> None:
        if self._scroll_container is not None:
            self._scroll_container.handle_scroll(1.0)

    def scroll_down(self) -> None:
        if self._scroll_container is not None:
            self._scroll_container.handle_scroll(-1.0)

    def _backlog_entries(self) -> list[Any]:
        backlog = getattr(self.session, "backlog", None) if self.session is not None else None
        return list(backlog.entries) if backlog else []

    def _make_rollback_cb(self, abs_idx: int) -> Callable[[], bool]:
        def _jump() -> bool:
            if callable(jump_fn := getattr(self.session, "rollback_to_backlog_index", None)) and jump_fn(
                abs_idx
            ):
                if (screens := getattr(self.session, "screens", None)) is not None:
                    screens.hide(self.session)
                return True
            return False

        return _jump

    def rebuild_layout(self) -> None:
        rect = self._content_rect()
        sx, sy = self._ui_scale()
        vh = max(1, round(rect.height))
        entry_fs = scale_font_size(14, vh)
        prev_offset = self._scroll_container.scroll_offset if self._scroll_container is not None else None
        was_at_bottom = (
            self._scroll_container is not None
            and abs(self._scroll_container.scroll_offset - self._scroll_container.max_scroll) < 1.0
        )

        entries = self._backlog_entries()
        self._built_state = (len(entries), self.viewport_width, self.viewport_height)

        entry_nodes: list[UINode] = []
        for idx, entry in enumerate(entries):
            voice = getattr(entry, "voice", None)
            vbtn = (
                ButtonNode(
                    "[>]",
                    action=lambda v=str(voice): self.replay_voice(v),
                    voice=str(voice),
                    font_role="small",
                    width=32.0 * sx,
                    height=28.0 * sy,
                )
                if voice
                else None
            )
            entry_nodes.append(
                HistoryEntryNode(
                    speaker=entry.speaker,
                    emotion=getattr(entry, "emotion", None),
                    text=parse_text_tags(entry.text).plain_text,
                    voice_button=vbtn,
                    on_activate=self._make_rollback_cb(idx),
                    min_row_height=65.0 * sy,
                    line_pad_y=15.0 * sy,
                    voice_col_width=40.0 * sx,
                    font_size=entry_fs,
                )
            )

        body: UINode
        if entry_nodes:
            self._scroll_container = ScrollContainer(
                VBox(entry_nodes, gap=0.0),
                scroll_step=65.0 * sy,
                flex=1.0,
            )
            body = self._scroll_container
        else:
            self._scroll_container = None
            body = Padding(
                VBox(
                    [
                        LabelNode("No dialogue recorded yet.", color_role="muted", height=32.0 * sy),
                        Spacer(),
                    ],
                ),
                insets=EdgeInsets(left=40.0 * sx),
                flex=1.0,
            )

        side_controls = VBox(
            [
                ButtonNode("^ Up", action=self.scroll_up, width=100.0 * sx, height=40.0 * sy),
                ButtonNode("v Down", action=self.scroll_down, width=100.0 * sx, height=40.0 * sy),
                Spacer(),
            ],
            gap=20.0 * sy,
            width=100.0 * sx,
        )
        self._set_root(
            Panel(
                Padding(
                    VBox(
                        [
                            Padding(
                                LabelNode("Dialogue History", font_role="header", height=38.0 * sy),
                                insets=EdgeInsets(left=40.0 * sx),
                            ),
                            HBox([body, side_controls], gap=16.0 * sx, flex=1.0),
                            Padding(
                                HBox(
                                    [
                                        ButtonNode(
                                            "Back",
                                            action=_hide_screen_cb(self),
                                            width=140.0 * sx,
                                            height=40.0 * sy,
                                        )
                                    ],
                                    height=40.0 * sy,
                                ),
                                insets=EdgeInsets(left=40.0 * sx),
                            ),
                        ],
                        gap=18.0 * sy,
                    ),
                    insets=EdgeInsets(
                        top=36.0 * sy, right=80.0 * sx, bottom=36.0 * sy, left=60.0 * sx
                    ),
                ),
                fill_role="bg",
                border_width=0.0,
            )
        )
        if self._scroll_container is not None:
            if was_at_bottom or prev_offset is None:
                self._scroll_container.scroll_to_bottom()
            else:
                self._scroll_container.scroll_offset = min(
                    self._scroll_container.max_scroll, prev_offset
                )
                self._scroll_container.layout(self._scroll_container.rect)

    def draw(self, backend: UIDrawBackend, width: int, height: int) -> None:
        if self.viewport_width != width or self.viewport_height != height:
            self.set_viewport(width, height)
        entries = self._backlog_entries()
        if self._built_state != (len(entries), self.viewport_width, self.viewport_height):
            self.rebuild_layout()
        if self._scroll_container is not None:
            vh = max(1.0, self._content_rect().height)
            entry_fs = scale_font_size(14, max(1, round(vh)))
            at_bottom = (
                abs(self._scroll_container.scroll_offset - self._scroll_container.max_scroll) < 1.0
            )
            changed = False
            for node in self._scroll_container.child.children:
                if isinstance(node, HistoryEntryNode) and node.sync_measure(
                    backend.measure_text, entry_fs
                ):
                    changed = True
            if changed:
                self._scroll_container.layout(self._scroll_container.rect)
                if at_bottom:
                    self._scroll_container.scroll_to_bottom()
        super().draw(backend, width, height)


class ConfirmModalScreen(Screen):
    """Reusable confirmation modal for destructive actions."""

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        self.message: str = "Are you sure?"
        self._on_confirm: Callable[[], None] | None = None
        super().__init__("confirm", viewport_width=viewport_width, viewport_height=viewport_height)
        self.rebuild_layout()

    def configure(self, message: str, on_confirm: Callable[[], None]) -> None:
        self.message, self._on_confirm = message, on_confirm
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        def _confirm() -> None:
            cb = self._on_confirm
            if self.session is not None and self.session.screens is not None:
                self.session.screens.hide(self.session)
            if cb is not None:
                cb()

        sx, sy = self._ui_scale()
        modal_box = Panel(
            Padding(
                VBox(
                    [
                        LabelNode(
                            self.message,
                            align_x=TextAnchor.CENTER,
                            anchor_y=TextAnchor.TOP,
                            flex=1.0,
                        ),
                        HBox(
                            [
                                ButtonNode(
                                    "Confirm", action=_confirm, width=160.0 * sx, height=44.0 * sy
                                ),
                                ButtonNode(
                                    "Cancel",
                                    action=_hide_screen_cb(self),
                                    width=160.0 * sx,
                                    height=44.0 * sy,
                                ),
                            ],
                            gap=28.0 * sx,
                            justify="center",
                            height=44.0 * sy,
                        ),
                    ],
                    gap=20.0 * sy,
                ),
                insets=EdgeInsets.symmetric(vertical=32.0 * sy, horizontal=28.0 * sx),
            ),
            fill_role="modal",
            border_role="accent",
            border_width=2.0,
            width=520.0 * sx,
            height=220.0 * sy,
        )
        self._set_root(
            Stack([Panel(fill_role="scrim", border_width=0.0), modal_box], align="center")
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
        self.current_tab, self.current_page, self.preview_cg = "gallery", 0, None
        super().__init__("extras", viewport_width=viewport_width, viewport_height=viewport_height)
        self.rebuild_layout()

    def _get_unlocks(self) -> Any:
        return getattr(self.session, "unlocks", None) if self.session is not None else None

    def _build_grid_content(
        self,
        items: list[str],
        cols: int,
        label_fn: Callable[[str], str],
        action_fn: Callable[[str], Callable[[], None]],
        empty_msg: str,
        sx: float,
        sy: float,
        footer_nodes: list[UINode],
    ) -> UINode:
        page_items = items[self.current_page * 12 : (self.current_page + 1) * 12]
        if len(items) > 12:
            total_pages = (len(items) + 11) // 12

            def _page(delta: int) -> None:
                self.current_page = (self.current_page + delta) % total_pages
                self.rebuild_layout()

            footer_nodes.extend(_make_pager_nodes(_page, btn_w=100.0 * sx, btn_h=44.0 * sy))
        if not page_items:
            return _empty_notice(empty_msg, 40.0 * sy)
        return GridBox(
            [ButtonNode(label_fn(item_id), action=action_fn(item_id)) for item_id in page_items],
            columns=cols,
            rows=3 if cols == 4 else 4,
            gap_x=24.0 * sx,
            gap_y=16.0 * sy,
            row_height=52.0 * sy,
            flex=1.0,
        )

    def rebuild_layout(self) -> None:
        sx, sy = self._ui_scale()
        if self.preview_cg is not None:
            self._set_root(
                Stack(
                    [
                        Panel(fill_role="bg", border_width=0.0),
                        ImageNode(self.preview_cg),
                        Padding(
                            VBox(
                                [
                                    Spacer(),
                                    HBox(
                                        [
                                            Spacer(),
                                            ButtonNode(
                                                "Close",
                                                action=lambda: (
                                                    setattr(self, "preview_cg", None),
                                                    self.rebuild_layout(),
                                                )[1],
                                                width=130.0 * sx,
                                                height=44.0 * sy,
                                            ),
                                        ],
                                        height=44.0 * sy,
                                    ),
                                ]
                            ),
                            insets=EdgeInsets.symmetric(vertical=26.0 * sy, horizontal=30.0 * sx),
                        ),
                    ]
                )
            )
            return

        def _select_tab(k: str) -> None:
            self.current_tab, self.current_page = k, 0
            self.rebuild_layout()

        footer_left: list[UINode] = [
            ButtonNode("Back", action=_hide_screen_cb(self), width=140.0 * sx, height=44.0 * sy),
        ]
        footer_right: list[UINode] = []
        unlocks = self._get_unlocks()
        body: UINode

        if self.current_tab == "achievements":
            achs = list(unlocks.achievements) if unlocks is not None else []
            page_achs = achs[self.current_page * 12 : (self.current_page + 1) * 12]
            if not page_achs:
                body = _empty_notice("No achievements unlocked yet.", 40.0 * sy)
            else:
                body = VBox(
                    [LabelNode(f"[Unlocked] {ach_id}", height=32.0 * sy) for ach_id in page_achs]
                    + [Spacer()],
                    gap=4.0 * sy,
                    flex=1.0,
                )
        elif self.current_tab == "gallery":
            items = list(unlocks.unlocked_cgs) if unlocks is not None else []
            body = self._build_grid_content(
                items,
                4,
                lambda c: c,
                lambda cid: lambda: (setattr(self, "preview_cg", cid), self.rebuild_layout())[1],
                "No CGs unlocked yet.",
                sx,
                sy,
                footer_right,
            )
        elif self.current_tab == "music":

            def _play_track(tid: str) -> Callable[[], None]:
                return lambda: (
                    self.session.audio.play("music", tid, loop=True)
                    if self.session and getattr(self.session, "audio", None)
                    else None
                )

            footer_left.append(
                ButtonNode(
                    "Stop Music",
                    action=lambda: (
                        self.session.audio.stop("music")
                        if self.session and getattr(self.session, "audio", None)
                        else None
                    ),
                    width=160.0 * sx,
                    height=44.0 * sy,
                )
            )
            items = list(unlocks.unlocked_tracks) if unlocks is not None else []
            body = self._build_grid_content(
                items,
                3,
                lambda t: f"Play: {t}",
                _play_track,
                "No music tracks unlocked yet.",
                sx,
                sy,
                footer_right,
            )
        else:
            items = list(unlocks.unlocked_scenes) if unlocks is not None else []
            body = self._build_grid_content(
                items,
                3,
                lambda s: s,
                lambda sid: lambda: self.session.replay_scene(sid)
                if self.session is not None
                else None,
                "No scenes unlocked yet.",
                sx,
                sy,
                footer_right,
            )

        footer = HBox(
            [*footer_left, Spacer(), *footer_right],
            gap=20.0 * sx,
            height=44.0 * sy,
        )
        self._set_root(
            Panel(
                Padding(
                    VBox(
                        [
                            LabelNode(
                                "Extras",
                                font_role="title",
                                color_role="accent",
                                align_x=TextAnchor.CENTER,
                                height=44.0 * sy,
                            ),
                            _make_tabs_row(
                                self.TABS,
                                self.current_tab,
                                _select_tab,
                                width=200.0 * sx,
                                height=40.0 * sy,
                                gap=16.0 * sx,
                                justify="center",
                            ),
                            body,
                            footer,
                        ],
                        gap=18.0 * sy,
                    ),
                    insets=EdgeInsets(
                        top=36.0 * sy, right=80.0 * sx, bottom=32.0 * sy, left=80.0 * sx
                    ),
                ),
                fill_role="bg",
                border_width=0.0,
            )
        )

    def on_enter(self, session: Any) -> None:
        self.preview_cg = None
        self.current_page = 0
        super().on_enter(session)
