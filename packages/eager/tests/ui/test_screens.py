"""Tests for UI screens, menus, widgets, and navigation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast
from typing import Any as GameSessionProtocol

import pytest

from eager.backends.renderers.null import NullRenderer
from eager.core.types import Color, Rect
from eager.session import GameSession
from eager.ui.screens import (
    Button,
    ConfirmModalScreen,
    ExtrasScreen,
    Screen,
    ScreenManager,
    Slider,
    TitleScreen,
)


def _as_session(session: Any) -> GameSessionProtocol:
    return cast("GameSessionProtocol", session)


class FakeSession:
    """Protocol-compliant fake GameSession for UI screen unit tests."""

    def __init__(self, *, screens: ScreenManager | None = None, preferences: Any = None) -> None:
        self.screens = screens if screens is not None else ScreenManager()
        self.preferences = preferences
        self.backlog: Any = None
        self.save_manager: Any = None
        self.audio: Any = None
        self.overlay: Any = None
        self.mode: str = "game"
        self.is_finished: bool = False
        self.has_started: bool = False
        self.applied: bool = False
        self.play_voice_calls: list[str] = []

    def advance(self) -> Any:
        return None

    def restart_story(self) -> Any:
        return None

    def return_to_title(self) -> bool:
        self.screens.hide_all(self)
        return bool(self.screens.show("title", self))

    def apply_preferences(self) -> None:
        self.applied = True

    def save_preferences(self) -> None:
        pass

    def request_fullscreen(self) -> None:
        if self.preferences is not None:
            self.preferences.fullscreen = not bool(getattr(self.preferences, "fullscreen", False))

    def available_locales(self) -> list[str]:
        return ["en"]

    def set_locale(self, locale: str) -> None:
        if self.preferences is not None:
            self.preferences.locale = locale

    def play_voice(self, voice_path: str) -> None:
        self.play_voice_calls.append(voice_path)
        if self.audio is not None:
            self.audio.play("voice", str(voice_path), loop=False)

    def handle_input(self, action: Any, **payload: Any) -> Any:
        return None

    def request_quit(self) -> bool:
        return False

    def replay_scene(self, scene_id: str) -> Any:
        return None


class TestScreensAndProject:
    def test_button_and_screen_interaction(self):
        btn = Button(Rect(10, 10, 100, 40), "Click Me")
        assert btn.hit_test(50, 20)
        assert not (btn.hit_test(200, 200))

        screen = TitleScreen("My Novel")
        mgr = ScreenManager()
        mgr.register(screen)

        mgr.show("title", _as_session(FakeSession(screens=mgr)))
        assert mgr.active_screen is not None
        assert mgr.active_screen.name == "title"

        # Click first button (Start Game)
        btn0 = mgr.active_screen.buttons[0]
        click_x = btn0.rect.x + btn0.rect.width / 2.0
        click_y = btn0.rect.y + btn0.rect.height / 2.0
        mgr.active_screen.handle_mouse_move(click_x, click_y)
        assert mgr.active_screen.handle_mouse_click(click_x, click_y)

    def test_screen_draw(self):
        screen = TitleScreen("Awesome Game")
        backend = NullRenderer()

        class DummySession:
            def advance(self):
                pass

        screen.on_enter(_as_session(DummySession()))
        screen.draw(backend, 1280, 720)

        assert any(c["kind"] == "rect" for c in backend.ui_calls)
        assert any(c["kind"] == "text" and "Awesome Game" in c["text"] for c in backend.ui_calls)

    def test_widgets_grid(self):
        from eager.core.types import Rect
        from eager.ui.screens import Grid

        grid = Grid(Rect(0, 0, 300, 200), rows=2, cols=3, padding=0.0, spacing_x=0.0, spacing_y=0.0)
        c0 = grid.cell_rect(0, 0)
        assert (c0.x, c0.y, c0.width, c0.height) == (0, 0, 100, 100)
        c4 = grid.cell_rect_by_index(4)
        assert (c4.x, c4.y, c4.width, c4.height) == (100, 100, 100, 100)

    def test_preferences_screen(self):
        from eager.ui.screens import PreferencesScreen

        class DummyPreferences:
            master_volume = 1.0
            music_volume = 0.8
            sfx_volume = 1.0
            voice_volume = 1.0
            text_speed = 50.0
            auto_forward_time = 3.0

        session = FakeSession(preferences=DummyPreferences())
        pref_screen = PreferencesScreen()
        session.screens.register(pref_screen)
        session.screens.show("preferences", _as_session(session))

        # Hit test slider
        slider = pref_screen.sliders[0]
        pref_screen.handle_mouse_click(slider.rect.x + slider.rect.width * 0.5, slider.rect.y + 5)
        assert session.applied

        # Back button
        back_btn = pref_screen.buttons[0]
        assert pref_screen.handle_mouse_click(back_btn.rect.x + 5, back_btn.rect.y + 5)
        assert not session.screens.is_active

    def test_preferences_screen_toggles(self):
        from eager.ui.screens import PreferencesScreen

        class DummyPreferences:
            master_volume = 1.0
            music_volume = 1.0
            sfx_volume = 1.0
            voice_volume = 1.0
            text_speed = 50.0
            auto_forward_time = 3.0
            fullscreen = False
            skip_unseen = False
            autosave_enabled = False

        session = FakeSession(preferences=DummyPreferences())
        pref_screen = PreferencesScreen()
        session.screens.register(pref_screen)
        session.screens.show("preferences", _as_session(session))

        # Button 0 is Back, Buttons 1..4 are Fullscreen, Skip Unseen, Autosave, Language
        assert len(pref_screen.buttons) == 5
        assert "Fullscreen" in pref_screen.buttons[1].text
        assert "Skip Unseen" in pref_screen.buttons[2].text
        assert "Autosave" in pref_screen.buttons[3].text
        assert "Language:" in pref_screen.buttons[4].text

        # Test options buttons (Fullscreen & Skip Unseen toggles)
        fs_btn = pref_screen.buttons[1]
        assert "[ OFF ]" in fs_btn.text
        assert pref_screen.handle_mouse_click(fs_btn.rect.x + 5, fs_btn.rect.y + 5)
        assert "[ ON ]" in pref_screen.buttons[1].text

        skip_btn = pref_screen.buttons[2]
        assert "[ OFF ]" in skip_btn.text
        assert pref_screen.handle_mouse_click(skip_btn.rect.x + 5, skip_btn.rect.y + 5)
        assert "[ ON ]" in pref_screen.buttons[2].text
        assert session.preferences.skip_unseen is True

        # Test on_exit auto-save
        saved_prefs = {"value": False}
        cast(Any, session).save_preferences = lambda: saved_prefs.__setitem__("value", True)
        session.screens.hide(_as_session(session))
        assert saved_prefs["value"] is True

    def test_history_screen(self):
        from eager.ui.screens import HistoryScreen

        class DummyEntry:
            speaker = "Alice"
            text = "Hello world"

        class DummyBacklog:
            def __init__(self):
                self.entries = [DummyEntry() for _ in range(10)]

        class DummySession:
            def __init__(self):
                self.backlog = DummyBacklog()
                self.screens = ScreenManager()

        session = DummySession()
        history_screen = HistoryScreen()
        session.screens.register(history_screen)
        session.screens.show("history", _as_session(session))

        history_screen.scroll_up()
        assert history_screen.scroll_offset > 0
        history_screen.scroll_down()
        assert history_screen.scroll_offset == 0

        backend = NullRenderer()
        history_screen.draw(backend, 1280, 720)
        assert any(
            c["kind"] == "text" and "Dialogue History" in c["text"] for c in backend.ui_calls
        )

    def test_history_screen_draw_before_on_enter(self):
        from eager.ui.screens import HistoryScreen

        history_screen = HistoryScreen()
        backend = NullRenderer()
        # Draw without session / before on_enter
        history_screen.draw(backend, 1280, 720)
        assert any(
            c["kind"] == "text" and "Dialogue History" in c["text"] for c in backend.ui_calls
        )
        assert any(
            c["kind"] == "text" and "No dialogue recorded yet." in c["text"]
            for c in backend.ui_calls
        )
        # Back button action should be safe to call even without session
        for btn in history_screen.buttons:
            if btn.text == "Back" and btn.action:
                btn.action()

    def test_screen_manager_navigation_and_input(self):
        from eager.ui.screens import Screen

        s1 = Screen("s1")
        s2 = Screen("s2")
        mgr = ScreenManager()
        mgr.register(s1)
        mgr.register(s2)

        mgr.show("s1", _as_session(None))
        assert mgr.is_active
        assert mgr.active_screen is not None
        assert mgr.active_screen.name == "s1"

        mgr.show("s2", _as_session(None))
        assert mgr.active_screen is not None
        assert mgr.active_screen.name == "s2"

        # Esc dismisses to previous
        assert mgr.handle_key("escape", None)
        assert mgr.active_screen is not None
        assert mgr.active_screen.name == "s1"

        # Esc dismisses final
        assert mgr.handle_key("escape", None)
        assert not mgr.is_active

    def test_saveload_screen_renders_slot_metadata(self):
        from eager.ui.screens import SaveLoadScreen

        class DummyMeta:
            slot_name = "slot_1"
            timestamp = "2026-10-13T15:30:00Z"
            scene_id = "throne_room"
            scene_name = "The Throne Room"
            dialogue_snippet = "Welcome traveler to the kingdom."

        class DummySaveManager:
            def get_slot_metadata(self, slot_name: str):
                if slot_name == "slot_1":
                    return DummyMeta()
                return None

        class DummySession:
            def __init__(self):
                self.save_manager = DummySaveManager()
                self.screens = ScreenManager()

        session = DummySession()
        screen = SaveLoadScreen("save")
        screen.on_enter(_as_session(session))

        # Slot 1 button should contain title, timestamp, and snippet
        slot1_btn = screen.buttons[0]
        assert "Slot 1: The Throne Room" in slot1_btn.text
        assert "2026-10-13 15:30" in slot1_btn.text
        assert "Welcome traveler to the kingdom." in slot1_btn.text

        # Slot 2 should show empty
        slot2_btn = screen.buttons[1]
        assert "[Empty Slot]" in slot2_btn.text

        # Draw screen
        backend = NullRenderer()
        screen.draw(backend, 1280, 720)
        assert any(
            c["kind"] == "text" and "Slot 1: The Throne Room" in c["text"] for c in backend.ui_calls
        )

    def test_button_multiline_card_draw(self):
        btn = Button(Rect(10, 10, 200, 100), "Title Line\nSubtitle Line\nSnippet Line")
        backend = NullRenderer()
        btn.draw(
            backend, Color(0, 0, 0, 1), Color(1, 1, 1, 1), Color(1, 1, 1, 1), Color(1, 1, 1, 1)
        )

        drawn_texts = [c["text"] for c in backend.ui_calls if c["kind"] == "text"]
        assert "Title Line" in drawn_texts
        assert "Subtitle Line" in drawn_texts
        assert "Snippet Line" in drawn_texts

    def test_save_slot_button_multiline_draw(self):
        from eager.ui.screens import SaveSlotButton

        btn = SaveSlotButton(Rect(10, 10, 200, 100), "Slot 1\n2026-11-05 12:00\nLast words")
        backend = NullRenderer()
        btn.draw(
            backend, Color(0, 0, 0, 1), Color(1, 1, 1, 1), Color(1, 1, 1, 1), Color(1, 1, 1, 1)
        )
        drawn_texts = [c["text"] for c in backend.ui_calls if c["kind"] == "text"]
        assert "Slot 1" in drawn_texts
        assert "2026-11-05 12:00" in drawn_texts
        assert "Last words" in drawn_texts

    def test_history_screen_voice_replay_speaker_buttons(self):
        from eager.ui.screens import HistoryScreen

        class DummyEntry:
            def __init__(self, speaker, text, voice=None):
                self.speaker = speaker
                self.text = text
                self.voice = voice

        class DummyBacklog:
            def __init__(self, entries):
                self.entries = entries

        class MockAudio:
            def __init__(self):
                self.played = []

            def play(self, channel, asset_path, *, loop=False, **kwargs):
                self.played.append((channel, str(asset_path), loop))

        class DummySession(FakeSession):
            def __init__(self, entries):
                super().__init__()
                self.backlog = DummyBacklog(entries)
                self.audio = MockAudio()

        entries = [
            DummyEntry("Alice", "Hello without voice", voice=None),
            DummyEntry("Bob", "Voice clip 1", voice="bob_01.ogg"),
            DummyEntry("Alice", "Voice clip 2", voice="alice_02.ogg"),
            DummyEntry(None, "Narration voice", voice="narrator_01.ogg"),
        ]
        session = DummySession(entries)
        history_screen = HistoryScreen()
        session.screens.register(history_screen)
        session.screens.show("history", _as_session(session))

        # Check buttons: Up, Down, Back + 3 speaker buttons for the 3 entries with voice
        speaker_buttons = [b for b in history_screen.buttons if b.text == "[>]"]
        assert len(speaker_buttons) == 3
        assert speaker_buttons[0].voice == "bob_01.ogg"
        assert speaker_buttons[1].voice == "alice_02.ogg"
        assert speaker_buttons[2].voice == "narrator_01.ogg"

        # Test hover state
        history_screen.handle_mouse_move(
            speaker_buttons[0].rect.x + 2, speaker_buttons[0].rect.y + 2
        )
        assert speaker_buttons[0].hovered

        # Click the first speaker button to replay voice
        clicked = history_screen.handle_mouse_click(
            speaker_buttons[0].rect.x + 2, speaker_buttons[0].rect.y + 2
        )
        assert clicked
        assert session.audio.played == [("voice", "bob_01.ogg", False)]

        # Click the second speaker button
        clicked2 = history_screen.handle_mouse_click(
            speaker_buttons[1].rect.x + 2, speaker_buttons[1].rect.y + 2
        )
        assert clicked2
        assert session.audio.played[-1] == ("voice", "alice_02.ogg", False)

        # Test draw with NullRenderer
        backend = NullRenderer()
        history_screen.draw(backend, 1280, 720)
        speaker_draws = [
            c for c in backend.ui_calls if c["kind"] == "text" and c["text"] == "[>]"
        ]
        assert len(speaker_draws) == 3

        # Test session.play_voice delegation if play_voice is provided on session
        session.play_voice_calls = []
        session.play_voice = lambda voice_path: session.play_voice_calls.append(voice_path)
        history_screen.replay_voice("custom_voice.ogg")
        assert session.play_voice_calls == ["custom_voice.ogg"]

        # Scrolling test with voice buttons
        many_entries = [
            DummyEntry("Char", f"Line {i}", voice=f"voice_{i}.ogg" if i % 2 == 0 else None)
            for i in range(15)
        ]
        scroll_session = DummySession(many_entries)
        history_screen2 = HistoryScreen()
        scroll_session.screens.register(history_screen2)
        scroll_session.screens.show("history", _as_session(scroll_session))

        # Offset 0: displays slice 8..15 (7 entries: indices 8, 9, 10, 11, 12, 13, 14)
        # Even indices in 8..14 are 8, 10, 12, 14 -> 4 speaker buttons
        btn_voices = [b.voice for b in history_screen2.buttons if b.voice]
        assert btn_voices == ["voice_8.ogg", "voice_10.ogg", "voice_12.ogg", "voice_14.ogg"]

        history_screen2.scroll_up()
        # After scroll_up (offset 1): displays slice 7..14 (indices 7, 8, 9, 10, 11, 12, 13)
        # Even indices: 8, 10, 12 -> 3 speaker buttons
        btn_voices2 = [b.voice for b in history_screen2.buttons if b.voice]
        assert btn_voices2 == ["voice_8.ogg", "voice_10.ogg", "voice_12.ogg"]

    def test_proportional_layout_800x600_no_clipping(self):
        """Screens rendered at 800x600 must keep all widgets within bounds without clipping."""
        from eager.ui.screens import (
            HistoryScreen,
            PreferencesScreen,
            SaveLoadScreen,
            TitleScreen,
        )

        # 1. HistoryScreen at 800x600: Up/Down buttons must not be at x=1100, Back button not at y=620
        history = HistoryScreen(viewport_width=800, viewport_height=600)
        up_btn = history.buttons[0]
        down_btn = history.buttons[1]
        back_btn = history.buttons[2]

        # In 800x600, all buttons must fit completely inside [0, 800] x [0, 600]
        assert up_btn.rect.x + up_btn.rect.width < 800.0
        assert down_btn.rect.x + down_btn.rect.width < 800.0
        assert back_btn.rect.y + back_btn.rect.height < 600.0
        assert up_btn.rect.x > 0.0
        assert back_btn.rect.y > 0.0

        # 2. SaveLoadScreen at 800x600: Grid and Back button must be within bounds
        save_screen = SaveLoadScreen("save", viewport_width=800, viewport_height=600)
        save_back = save_screen.buttons[-1]
        assert save_back.rect.y + save_back.rect.height < 600.0
        for b in save_screen.buttons:
            assert b.rect.x + b.rect.width < 800.0
            assert b.rect.y + b.rect.height < 600.0

        # 3. PreferencesScreen at 800x600: Sliders, labels, and buttons within bounds
        pref_screen = PreferencesScreen(viewport_width=800, viewport_height=600)
        pref_back = pref_screen.buttons[0]
        assert pref_back.rect.y + pref_back.rect.height < 600.0
        for s in pref_screen.sliders:
            assert s.rect.x + s.rect.width < 800.0
            assert s.rect.y + s.rect.height < 600.0

        # 4. TitleScreen at 800x600: Buttons within bounds
        title_screen = TitleScreen("Test Game", viewport_width=800, viewport_height=600)
        for b in title_screen.buttons:
            assert b.rect.x + b.rect.width < 800.0
            assert b.rect.y + b.rect.height < 600.0

    def test_proportional_layout_1920x1080_scales_beyond_1280x720(self):
        """Screens rendered at 1920x1080 must expand beyond the 1280x720 bounding area."""
        from eager.ui.screens import (
            HistoryScreen,
            PreferencesScreen,
            SaveLoadScreen,
            TitleScreen,
        )

        # HistoryScreen: Up/Down buttons should be placed proportionally near right margin (x > 1280)
        history = HistoryScreen(viewport_width=1920, viewport_height=1080)
        up_btn = history.buttons[0]
        back_btn = history.buttons[2]
        assert up_btn.rect.x > 1280.0
        assert back_btn.rect.y > 720.0

        # SaveLoadScreen: Grid slot buttons and back button should scale into 1080p space
        save_screen = SaveLoadScreen("save", viewport_width=1920, viewport_height=1080)
        save_back = save_screen.buttons[-1]
        assert save_back.rect.y > 720.0

        # PreferencesScreen: language buttons should extend past 1280 or sliders scale
        pref_screen = PreferencesScreen(viewport_width=1920, viewport_height=1080)
        assert pref_screen.sliders[0].rect.width > 300.0

        # TitleScreen: Buttons are wider and positioned lower than in 720p
        title_screen = TitleScreen("Test Game", viewport_width=1920, viewport_height=1080)
        assert title_screen.buttons[0].rect.y > 300.0
        assert title_screen.buttons[0].rect.width > 240.0

    def test_dynamic_viewport_resize(self):
        """ScreenManager and Screens should recompute layouts dynamically on resize."""
        screen = TitleScreen("Dynamic Game", viewport_width=1280, viewport_height=720)
        orig_btn_rect = screen.buttons[0].rect

        # Resize to 800x600 via set_viewport
        screen.set_viewport(800, 600)
        resized_rect = screen.buttons[0].rect
        assert orig_btn_rect != resized_rect
        assert resized_rect.width < orig_btn_rect.width
        assert resized_rect.y < orig_btn_rect.y

        # Resize to 1920x1080 via draw
        backend = NullRenderer()
        screen.draw(backend, 1920, 1080)
        fhd_rect = screen.buttons[0].rect
        assert fhd_rect.width > orig_btn_rect.width
        assert fhd_rect.y > orig_btn_rect.y

    def test_font_size_scaling_with_viewport_height(self):
        """Screen font_size values must scale proportionally with viewport height relative to 720p."""
        from eager.ui.screens import (
            HistoryScreen,
            PreferencesScreen,
            SaveLoadScreen,
            TitleScreen,
        )

        backend_720 = NullRenderer()
        backend_1080 = NullRenderer()

        # 1. TitleScreen: title (36) and button (16)
        title_720 = TitleScreen("Title Test", viewport_width=1280, viewport_height=720)
        title_720.draw(backend_720, 1280, 720)
        texts_720 = {c["text"]: c["font_size"] for c in backend_720.ui_calls if c["kind"] == "text"}
        assert texts_720["Title Test"] == 36
        assert texts_720["Start Game"] == 16

        title_1080 = TitleScreen("Title Test", viewport_width=1920, viewport_height=1080)
        title_1080.draw(backend_1080, 1920, 1080)
        texts_1080 = {
            c["text"]: c["font_size"] for c in backend_1080.ui_calls if c["kind"] == "text"
        }
        assert texts_1080["Title Test"] == 54  # 36 * 1.5
        assert texts_1080["Start Game"] == 24  # 16 * 1.5

        # 2. SaveLoadScreen: header (28) and back button (16)
        backend_720.clear_ui_calls()
        backend_1080.clear_ui_calls()
        save_720 = SaveLoadScreen("save", viewport_width=1280, viewport_height=720)
        save_720.draw(backend_720, 1280, 720)
        texts_720 = {c["text"]: c["font_size"] for c in backend_720.ui_calls if c["kind"] == "text"}
        assert texts_720["Save Game"] == 28
        assert texts_720["Back"] == 16

        save_1080 = SaveLoadScreen("save", viewport_width=1920, viewport_height=1080)
        save_1080.draw(backend_1080, 1920, 1080)
        texts_1080 = {
            c["text"]: c["font_size"] for c in backend_1080.ui_calls if c["kind"] == "text"
        }
        assert texts_1080["Save Game"] == 42  # 28 * 1.5
        assert texts_1080["Back"] == 24  # 16 * 1.5

        # 3. PreferencesScreen: header (28), labels (16), back button (16)
        backend_720.clear_ui_calls()
        backend_1080.clear_ui_calls()
        pref_720 = PreferencesScreen(viewport_width=1280, viewport_height=720)
        pref_720.draw(backend_720, 1280, 720)
        texts_720 = {c["text"]: c["font_size"] for c in backend_720.ui_calls if c["kind"] == "text"}
        assert texts_720["Preferences"] == 28
        assert texts_720["Master Volume"] == 16
        assert texts_720["Back"] == 16

        pref_1080 = PreferencesScreen(viewport_width=1920, viewport_height=1080)
        pref_1080.draw(backend_1080, 1920, 1080)
        texts_1080 = {
            c["text"]: c["font_size"] for c in backend_1080.ui_calls if c["kind"] == "text"
        }
        assert texts_1080["Preferences"] == 42  # 28 * 1.5
        assert texts_1080["Master Volume"] == 24  # 16 * 1.5
        assert texts_1080["Back"] == 24  # 16 * 1.5

        # 4. HistoryScreen: header (28), empty (16), entry (14)
        backend_720.clear_ui_calls()
        backend_1080.clear_ui_calls()
        hist_720 = HistoryScreen(viewport_width=1280, viewport_height=720)
        hist_720.draw(backend_720, 1280, 720)
        texts_720 = {c["text"]: c["font_size"] for c in backend_720.ui_calls if c["kind"] == "text"}
        assert texts_720["Dialogue History"] == 28
        assert texts_720["No dialogue recorded yet."] == 16

        hist_1080 = HistoryScreen(viewport_width=1920, viewport_height=1080)
        hist_1080.draw(backend_1080, 1920, 1080)
        texts_1080 = {
            c["text"]: c["font_size"] for c in backend_1080.ui_calls if c["kind"] == "text"
        }
        assert texts_1080["Dialogue History"] == 42  # 28 * 1.5
        assert texts_1080["No dialogue recorded yet."] == 24  # 16 * 1.5

    def test_game_menu_screen_layout_and_actions(self):
        """GameMenuScreen must provide Resume, Save, Load, History, Preferences, Title, and Quit buttons."""
        from eager.ui.screens import GameMenuScreen, ScreenManager

        class DummySession:
            def __init__(self):
                self.screens = ScreenManager()
                self.title_returned = False
                self.closed = False
                self.handled_inputs = []

            def return_to_title(self):
                self.title_returned = True

            def handle_input(self, action):
                self.handled_inputs.append(action)

            def close(self):
                self.closed = True

        session = DummySession()
        menu = GameMenuScreen(viewport_width=1280, viewport_height=720)
        session.screens.register(menu)
        session.screens.show("game_menu", _as_session(session))

        btn_labels = [b.text for b in menu.buttons]
        assert btn_labels == [
            "Resume",
            "Save Game",
            "Load Game",
            "Dialogue History",
            "Preferences",
            "Main Menu",
            "Quit Game",
        ]

        # Draw call records scrim rect and title text
        backend = NullRenderer()
        menu.draw(backend, 1280, 720)
        assert any(c["kind"] == "text" and c["text"] == "Game Menu" for c in backend.ui_calls)

        # Test Resume button action hides the menu
        resume_btn = menu.buttons[0]
        assert resume_btn.action is not None
        resume_btn.action()
        assert not session.screens.is_active

        # Test Main Menu action calls session.return_to_title
        title_btn = next(b for b in menu.buttons if b.text == "Main Menu")
        assert title_btn.action is not None
        title_btn.action()
        assert session.title_returned is True

        # Test Quit Game action calls session.handle_input(QUIT)
        from eager.core.events import InputAction

        quit_btn = next(b for b in menu.buttons if b.text == "Quit Game")
        assert quit_btn.action is not None
        quit_btn.action()
        assert InputAction.QUIT in session.handled_inputs

    def test_title_screen_escape_cannot_dismiss(self):
        """TitleScreen must not be dismissed by pressing Escape into a blank void."""
        from eager.ui.screens import ScreenManager, TitleScreen

        mgr = ScreenManager()
        title = TitleScreen()
        mgr.register(title)
        mgr.show("title", _as_session(None))

        assert mgr.is_active
        assert mgr.active_screen is not None
        assert mgr.active_screen.name == "title"

        # Pressing escape while title is active must consume the key and retain title screen
        assert mgr.handle_key("escape", None) is True
        assert mgr.is_active
        assert mgr.active_screen is not None
        assert mgr.active_screen.name == "title"

    def test_centered_layout_title_and_game_menu(self):
        """Buttons on TitleScreen and GameMenuScreen must be centered horizontally."""
        from eager.ui.screens import GameMenuScreen, TitleScreen

        class DummySession:
            def __init__(self):
                self.screens = ScreenManager()

        session = DummySession()
        vw = 1280

        # Title screen
        title = TitleScreen()
        session.screens.register(title)
        session.screens.show("title", _as_session(session))
        for btn in title.buttons:
            btn_center_x = btn.rect.x + (btn.rect.width / 2.0)
            assert abs(btn_center_x - (vw / 2.0)) < 1.0

        # Game menu screen
        menu = GameMenuScreen()
        session.screens.register(menu)
        session.screens.show("game_menu", _as_session(session))
        for btn in menu.buttons:
            btn_center_x = btn.rect.x + (btn.rect.width / 2.0)
            assert abs(btn_center_x - (vw / 2.0)) < 1.0

    def test_saveload_screen_load_action_clears_stack_and_resumes(self, tmp_path: Path):
        """SaveLoadScreen load action must clear the screen stack, switch to game mode, and restore state."""
        from eager.ui.screens import SaveLoadScreen

        script_path = tmp_path / "main.es"
        script_path.write_text(
            "## Start --- start\nAlice: First line.\nAlice: Second line.\n",
            encoding="utf-8",
        )
        session = GameSession(script_path, save_dir=tmp_path / "saves", headless=True)
        ev1 = session.advance()
        assert ev1 is not None and getattr(ev1, "text", None) == "First line."
        assert session.save_game("slot_1") is not None

        ev2 = session.advance()
        assert ev2 is not None and getattr(ev2, "text", None) == "Second line."

        session.screens.show("game_menu", session)
        session.screens.show("load", session)
        assert session.screens.is_active
        assert len(session.screens._history_stack) == 1

        saveload = cast(SaveLoadScreen, session.screens.active_screen)
        # Slot 1 is button index 0
        slot_btn = saveload.buttons[0]
        assert slot_btn.action is not None
        slot_btn.action()

        assert not session.screens.is_active
        assert session.screens._history_stack == []
        assert session.mode == "game"
        assert session.director.ui_state.text == "First line."

    def test_history_screen_multiline_text_wrapping(self):
        """HistoryScreen must wrap long dialogue lines into multiple lines."""
        from eager.ui.screens import HistoryScreen, ScreenManager

        class DummyEntry:
            def __init__(self, speaker, text):
                self.speaker = speaker
                self.text = text
                self.voice = None

        class DummyBacklog:
            def __init__(self, entries):
                self.entries = entries

        class DummySession:
            def __init__(self, entries):
                self.backlog = DummyBacklog(entries)
                self.screens = ScreenManager()

        long_speech = (
            "This is an exceptionally long paragraph of dialogue meant to simulate an "
            "extended exposition beat in a visual novel scene where a character explains "
            "the intricate backstory of their world across several wrapped lines."
        )
        entries = [
            DummyEntry("Narrator", long_speech),
            DummyEntry(None, "A short narration sentence."),
        ]
        session = DummySession(entries)
        screen = HistoryScreen(viewport_width=1280, viewport_height=720)
        session.screens.register(screen)
        session.screens.show("history", _as_session(session))

        backend = NullRenderer()
        screen.draw(backend, 1280, 720)

        drawn_texts = [c["text"] for c in backend.ui_calls if c["kind"] == "text"]
        # Ensure speaker label was drawn
        assert "Narrator" in drawn_texts
        # Ensure multiple text lines were drawn for the wrapped long speech
        # (plain text was split into pieces, each shorter than full length)
        narrator_pieces = [t for t in drawn_texts if len(t) > 10 and t in long_speech]
        assert len(narrator_pieces) >= 2

    def test_screen_keyboard_navigation(self):
        """Screen.handle_key allows navigating and activating buttons via keyboard."""
        from eager.core.types import Rect
        from eager.ui.screens import Button, Screen

        screen = Screen("test_screen")
        clicked = []
        screen.buttons = [
            Button(Rect(0, 0, 100, 40), "Btn 0", action=lambda: clicked.append(0)),
            Button(Rect(0, 50, 100, 40), "Btn 1", action=lambda: clicked.append(1)),
        ]

        # Down arrow moves focus to Btn 0
        assert screen.handle_key("down") is True
        assert screen._focused_button_index == 0
        assert screen.buttons[0].hovered is True
        assert screen.buttons[1].hovered is False

        # Down arrow moves focus to Btn 1
        assert screen.handle_key("down") is True
        assert screen._focused_button_index == 1
        assert screen.buttons[0].hovered is False
        assert screen.buttons[1].hovered is True

        # Enter activates focused button
        assert screen.handle_key("enter") is True
        assert clicked == [1]

        # Up arrow moves focus back to Btn 0
        assert screen.handle_key("up") is True
        assert screen._focused_button_index == 0

        # Space activates focused button
        assert screen.handle_key("space") is True
        assert clicked == [1, 0]


def test_history_screen_scroll_bounds_and_voice_button_alignment() -> None:
    from eager.core.state import Backlog
    from eager.ui.screens import HistoryScreen

    backlog = Backlog()
    for i in range(10):
        backlog.add(
            speaker="Hero",
            text="This is a very long line of dialogue that will definitely wrap across multiple lines in the history view! "
            * 3,
            voice=f"voice_{i}.ogg",
        )

    class DummySession:
        def __init__(self, bl: Backlog) -> None:
            self.backlog = bl
            self.overlay = None

    class FixedWidthNullRenderer(NullRenderer):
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
            return (len(text) * 10.0, float(font_size))

    screen = HistoryScreen(viewport_width=1280, viewport_height=720)
    screen.on_enter(_as_session(DummySession(backlog)))

    # Max scroll_offset with 10 entries and visible_count=7 is 3 (7 + 3 = 10)
    for _ in range(10):
        screen.scroll_up()
    assert screen.scroll_offset == 3

    # Draw should align voice buttons with wrapped entry heights (non-uniform y steps)
    screen.draw(FixedWidthNullRenderer(), 1280, 720)
    voice_buttons = [b for b in screen.buttons if getattr(b, "voice", None)]
    assert len(voice_buttons) == 7
    ys = [b.rect.y for b in voice_buttons]
    # Because entries wrap to 3 lines, step > 65.0
    assert ys[1] - ys[0] > 65.0


def test_slider_drag_clamps_outside_bounds_and_width_zero_guard() -> None:
    from eager.core.types import Rect
    from eager.ui.screens import Slider

    values: list[float] = []
    s = Slider(Rect(100.0, 100.0, 200.0, 22.0), value=0.5, on_change=values.append)

    # Dragging above and left of track still clamps to 0.0
    s.handle_click(50.0, 80.0)
    assert s.value == 0.0
    assert values[-1] == 0.0

    # Dragging below and right of track still clamps to 1.0
    s.handle_click(400.0, 160.0)
    assert s.value == 1.0
    assert values[-1] == 1.0

    # Zero-width slider does not raise ZeroDivisionError
    s_zero = Slider(Rect(0.0, 0.0, 0.0, 22.0), value=0.5)
    s_zero.handle_click(10.0, 10.0)
    assert s_zero.value == 0.5


def test_screen_handle_key_slider_and_resize_focus_preservation() -> None:
    from unittest.mock import MagicMock

    import pytest

    from eager.ui.screens import PreferencesScreen, TitleScreen

    session = MagicMock()
    session.overlay = None
    session.preferences.master_volume = 0.5
    session.preferences.music_volume = 0.8
    session.preferences.ambient_volume = 0.8
    session.preferences.sfx_volume = 1.0
    session.preferences.voice_volume = 1.0
    session.preferences.text_speed = 0.0  # Instant
    session.preferences.auto_forward_time = 3.0
    session.preferences.language = "default"
    session.preferences.fullscreen = False
    session.preferences.skip_unseen = False
    session.preferences.autosave_enabled = True
    session.preferences.resolution_scale = 1.0
    session.translation_manager = None

    pref = PreferencesScreen()
    pref.on_enter(session)

    # Text speed slider: 0.0 (Instant) maps to 1.0 on the slider
    text_speed_slider = pref.sliders[5]
    assert text_speed_slider.value == 1.0

    # Moving slider to 0.0 sets slowest speed (20.0) and saves immediately
    pref.handle_mouse_click(text_speed_slider.rect.x, text_speed_slider.rect.y + 5)
    assert session.preferences.text_speed == pytest.approx(20.0)
    session.save_preferences.assert_called()

    # Keyboard left/right adjusts focused slider
    assert pref.handle_key("right") is True
    assert text_speed_slider.value == pytest.approx(0.05)

    # Focus highlight survives rebuild_layout and set_viewport
    pref.handle_key("down")
    while pref._focused_button_index < 0:
        pref.handle_key("down")
    focused_idx = pref._focused_button_index
    assert focused_idx >= 0
    pref.set_viewport(1920, 1080)
    assert pref.buttons[focused_idx].hovered is True

    # TitleScreen.start_game restarts if story already started
    title = TitleScreen()
    session._last_event = object()
    session.is_finished = False
    title.on_enter(session)
    assert title.buttons[0].action is not None
    title.buttons[0].action()
    session.restart_story.assert_called_once()


def test_screen_cancel_policy_and_update() -> None:
    class BattleScreen(Screen):
        def __init__(self) -> None:
            super().__init__("battle")
            self.dismissible = False
            self.in_submenu = True
            self.ticks = 0

        def on_cancel(self, session: Any = None) -> bool:
            if self.in_submenu:
                self.in_submenu = False
                return True
            return False

        def update(self, dt: float, session: Any = None) -> None:
            self.ticks += 1

    mgr = ScreenManager()
    scr = BattleScreen()
    mgr.register(scr)
    mgr.show("battle", None)

    assert mgr.handle_key("escape", None) is True
    assert scr.in_submenu is False
    assert mgr.is_active is True

    # Now on_cancel returns False, but dismissible=False blocks hiding
    assert mgr.handle_key("escape", None) is True
    assert mgr.is_active is True

    mgr.update(0.016, None)
    assert scr.ticks == 1


def test_confirm_modal_and_extras_screens(tmp_path: Path) -> None:
    script_path = tmp_path / "extras.es"
    script_path.write_text(
        "## Intro --- intro\n~ unlock cg cg_01\n~ unlock track bgm_01\nNarrator: Hi.\n",
        encoding="utf-8",
    )
    session = GameSession(script_path, save_dir=tmp_path / "saves", headless=True)
    session.advance()

    extras = ExtrasScreen()
    extras.on_enter(session)
    assert len(extras.buttons) >= 2

    called = {"ok": False}
    confirm = ConfirmModalScreen()
    confirm.configure("Proceed?", lambda: called.__setitem__("ok", True))
    confirm.on_enter(session)
    assert confirm.buttons[0].text == "Confirm"
    assert confirm.buttons[0].action is not None
    confirm.buttons[0].action()
    assert called["ok"] is True

    modal_backend = NullRenderer()
    confirm.draw(modal_backend, 1280, 720)
    rect_colors = [
        Color.from_hex(c["color"]) for c in modal_backend.ui_calls if c["kind"] == "rect"
    ]
    assert any(c.r < 0.5 and c.g < 0.5 and c.b < 0.5 for c in rect_colors)


def test_history_screen_removes_offscreen_voice_buttons() -> None:
    from unittest.mock import MagicMock

    from eager.core.state import Backlog
    from eager.ui.screens import HistoryScreen

    backlog = Backlog()
    for i in range(7):
        backlog.add("Alice", "Line " * 500, voice=f"v{i}.ogg")

    session = MagicMock()
    session.backlog = backlog
    session.overlay = None
    scr = HistoryScreen(viewport_width=640, viewport_height=40)
    scr.on_enter(session)
    assert len([b for b in scr.buttons if getattr(b, "voice", None)]) == 7
    scr.draw(NullRenderer(), 640, 40)
    remaining_voice = [b for b in scr.buttons if getattr(b, "voice", None) and b.enabled]
    assert len(remaining_voice) < 7


def test_screen_slider_keyboard_reachability() -> None:
    scr = Screen("prefs_test")
    scr.buttons.append(Button(Rect(0, 0, 100, 30), "Back"))
    scr.sliders.append(Slider(Rect(0, 50, 200, 20), value=0.5))

    # Up from initial state wraps to the last focus item (the slider)
    assert scr.handle_key("up") is True
    assert scr._focused_slider_index == 0
    assert scr.handle_key("right") is True
    assert scr.sliders[0].value == pytest.approx(0.55)
