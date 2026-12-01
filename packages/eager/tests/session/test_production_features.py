"""Integration and unit tests for commercial VN production features."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from eager.core.events import (
    ChoicePromptEvent,
    DialogueEvent,
    HookEvent,
    InputAction,
    TextInputPromptEvent,
)
from eager.core.storage import (
    PersistentData,
    TranslationTable,
    UnlockRegistry,
    list_available_locales,
    load_locale_table,
)
from eager.script.ast import ParsedInput
from eager.script.parser import parse
from eager.session import GameSession
from eager.ui.screens import Screen


def test_i18n_translation_table_and_session_locale(tmp_path: Path) -> None:
    locales_dir = tmp_path / "locales"
    locales_dir.mkdir()
    (locales_dir / "ja.json").write_text(
        json.dumps({"Hello!": "こんにちは！", "Go left": "左へ行く"}),
        encoding="utf-8",
    )
    (tmp_path / "assets").mkdir()
    script_path = tmp_path / "story.es"
    script_path.write_text(
        "## Start --- start\n"
        "Alice: Hello!\n"
        "? Go left (left_scene)\n"
        "\n"
        "## Left --- left_scene\n"
        "Alice: Done.\n",
        encoding="utf-8",
    )

    assert list_available_locales(locales_dir) == ["en", "ja"]
    table = load_locale_table(locales_dir, "ja")
    assert isinstance(table, TranslationTable)
    assert table.translate("Hello!") == "こんにちは！"
    assert table.translate("Missing") == "Missing"

    session = GameSession(
        script_path,
        asset_dir=tmp_path / "assets",
        save_dir=tmp_path / "saves",
        headless=True,
    )
    assert "ja" in session.available_locales()
    session.set_locale("ja")
    ev1 = session.advance()
    assert isinstance(ev1, DialogueEvent)
    assert ev1.text == "こんにちは！"

    ev2 = session.advance()
    assert isinstance(ev2, ChoicePromptEvent)
    assert ev2.options[0].text == "左へ行く"


def test_unlock_registry_and_hooks(tmp_path: Path) -> None:
    pfile = tmp_path / "persistent.json"
    pdata = PersistentData(pfile)
    reg = UnlockRegistry(pdata)
    assert reg.unlock_cg("cg_sunset") is True
    assert reg.unlock_cg("cg_sunset") is False
    assert reg.is_cg_unlocked("cg_sunset")
    assert reg.unlock_achievement("ach_first") is True
    assert reg.has_achievement("ach_first")

    # Reload from disk
    reg2 = UnlockRegistry(PersistentData(pfile))
    assert reg2.unlocked_cgs == ("cg_sunset",)
    assert reg2.achievements == ("ach_first",)

    script_path = tmp_path / "story.es"
    script_path.write_text(
        "## Intro --- intro\n"
        "~ unlock cg cg_roof\n"
        "~ achievement ach_roof\n"
        "~ play_bgm theme_main\n"
        "Narrator: Unlocked.\n",
        encoding="utf-8",
    )
    session = GameSession(script_path, save_dir=tmp_path / "saves", headless=True)
    session.advance()
    assert session.unlocks.is_cg_unlocked("cg_roof")
    assert session.unlocks.has_achievement("ach_roof")
    assert session.unlocks.is_track_unlocked("theme_main")
    assert session.unlocks.is_scene_unlocked("intro")


def test_timed_choice_auto_selects_default(tmp_path: Path) -> None:
    script_path = tmp_path / "timed.es"
    script_path.write_text(
        "## Start --- start\n"
        "? Option A (scene_a) [timeout=1.0 default=1]\n"
        "? Option B (scene_b)\n"
        "\n"
        "## Scene A --- scene_a\n"
        "Narrator: A.\n"
        "\n"
        "## Scene B --- scene_b\n"
        "Narrator: B.\n",
        encoding="utf-8",
    )
    session = GameSession(script_path, save_dir=tmp_path / "saves", headless=True)
    session.mode = "game"
    ev = session.advance()
    assert isinstance(ev, ChoicePromptEvent)
    assert ev.timeout == 1.0
    assert ev.default_index == 1

    session.update(0.5)
    assert session.active_choice_prompt is not None
    session.update(0.6)
    assert session.active_choice_prompt is None
    assert session.vm.current_scene_id == "scene_b"


def test_input_directive_and_submission(tmp_path: Path) -> None:
    script_text = (
        "## Start --- start\n"
        '@input hero_name "Who are you?" default="Alex" max_length=12\n'
        "Narrator: Welcome, [hero_name]!\n"
    )
    parsed = parse(script_text)
    assert any(isinstance(item, ParsedInput) for item in parsed)

    script_path = tmp_path / "input.es"
    script_path.write_text(script_text, encoding="utf-8")
    session = GameSession(script_path, save_dir=tmp_path / "saves", headless=True)
    ev = session.advance()
    assert isinstance(ev, TextInputPromptEvent)
    assert ev.var_name == "hero_name"
    assert session.text_input_buffer == "Alex"

    session.handle_input(InputAction.NAV_UP, key="backspace")
    session.handle_input(InputAction.NAV_UP, text="a")
    assert session.text_input_buffer == "Alea"

    next_ev = session.handle_input(InputAction.CONFIRM)
    assert isinstance(next_ev, DialogueEvent)
    assert next_ev.text == "Welcome, Alea!"


def test_rollback_and_skip_auto_with_input_and_timed_choice(tmp_path: Path) -> None:
    script_path = tmp_path / "flow.es"
    script_path.write_text(
        "## Start --- start\n"
        "Narrator: Before input.\n"
        '@input hero_name "Name?" default="Sam"\n'
        "? Go A (scene_a) [timeout=2.0 default=0]\n"
        "\n"
        "## A --- scene_a\n"
        "Narrator: Welcome, [hero_name]!\n",
        encoding="utf-8",
    )
    locales_dir = tmp_path / "locales"
    locales_dir.mkdir()
    (locales_dir / "ja.json").write_text(
        json.dumps({"Welcome, [hero_name]!": "ようこそ、[hero_name]！"}),
        encoding="utf-8",
    )
    (tmp_path / "assets").mkdir()

    session = GameSession(
        script_path,
        asset_dir=tmp_path / "assets",
        save_dir=tmp_path / "saves",
        headless=True,
    )
    session.set_locale("ja")
    session.advance()  # Before input
    ev_in = session.advance()  # @input
    assert isinstance(ev_in, TextInputPromptEvent)

    # Skip and auto mode must not advance past active_text_input
    session.pacer.skip_mode = True
    session.update(0.1)
    assert session.active_text_input is not None
    session.pacer.skip_mode = False
    session.pacer.auto_mode = True
    session.update(10.0)
    assert session.active_text_input is not None
    session.pacer.auto_mode = False

    # Rolling back from @input clears active_text_input
    assert session.rollback() is True
    assert session.active_text_input is None

    # Advancing back to @input, saving, submitting, then loading restores active_text_input
    session.advance()
    assert session.active_text_input is not None
    session.save_game("slot1")
    session.submit_text_input("Kai")
    assert session.active_choice_prompt is not None
    assert session.pacer._choice_timeout_remaining == 2.0

    # Rollback from timed choice back to @input restores @input and clears timeout
    assert session.rollback() is True
    assert session.active_text_input is not None
    assert session.active_choice_prompt is None
    assert session.pacer._choice_timeout_remaining is None

    # Load slot1 and verify translated interpolated dialogue
    assert session.load_game("slot1") is True
    assert session.active_text_input is not None
    session.submit_text_input("Kai")
    ev_final = session.choose(0)
    assert isinstance(ev_final, DialogueEvent)
    assert ev_final.text == "ようこそ、Kai！"


def test_single_pass_translation_no_double_translate(tmp_path: Path) -> None:
    """Chained locale keys {'A': 'B', 'B': 'C'} must translate 'A' -> 'B' once, not 'C'."""
    locales_dir = tmp_path / "locales"
    locales_dir.mkdir()
    (locales_dir / "ja.json").write_text('{"A": "B", "B": "C"}', encoding="utf-8")

    script = tmp_path / "main.es"
    script.write_text("## Start --- start\nA\n", encoding="utf-8")

    session = GameSession(
        script,
        save_dir=tmp_path / "saves",
        headless=True,
    )
    session.set_locale("ja")
    event = session.advance()
    assert event is not None
    assert getattr(event, "text", None) == "B"


def test_session_suspend_resume_into_and_computed_end_to_end(tmp_path: Path) -> None:
    script = tmp_path / "main.es"
    script.write_text(
        """
## Start --- start
~ roll_check stealth dc=12 into=sneak_ok
@if sneak_ok
    Narrator: You sneak past!
@else
    ~ start_battle goblin level=3 into=outcome
    @if outcome == "victory" and "rusty_key" in inventory
        Narrator: Victory with [party_hp] HP!
    @else
        Narrator: Defeat.
    @end
@end
""",
        encoding="utf-8",
    )

    session = GameSession(script, headless=True, save_dir=tmp_path / "saves")
    rpg_hp = 80
    rpg_items = ["rusty_key"]

    session.bind_computed("party_hp", lambda: rpg_hp)
    session.bind_computed("inventory", lambda: list(rpg_items))

    class BattleScreen(Screen):
        def __init__(self) -> None:
            super().__init__("battle")
            self.dismissible = False

    battle_screen = BattleScreen()
    session.screens.register(battle_screen)

    session.register_hook("roll_check", lambda args: False, parse_args=True)

    def handle_battle(args: Any) -> None:
        assert args.get_pos_str(0) == "goblin"
        assert args.get_int("level") == 3
        session.suspend("battle")
        session.screens.show("battle", session)

    session.register_hook("start_battle", handle_battle, parse_args=True)

    ev = session.advance()
    assert isinstance(ev, HookEvent)
    assert ev.hook_name == "start_battle"
    assert session.is_suspended is True
    assert session.suspend_reason == "battle"
    assert session.screens.is_active is True

    # Input and advance() cannot step while suspended
    assert session.advance() is None
    session.handle_input(InputAction.ADVANCE)
    assert session.is_suspended is True

    # Escape cannot dismiss non-dismissible battle screen
    session.handle_input(InputAction.CANCEL)
    assert session.screens.is_active is True

    # Resolve battle and resume
    rpg_hp = 62
    session.screens.hide(session)
    resumed_ev = session.resume(result="victory")
    assert session.is_suspended is False
    assert isinstance(resumed_ev, DialogueEvent)
    assert resumed_ev.text == "Victory with 62 HP!"

    # Computed bindings survive restart_story() (which re-enters start_battle)
    session.restart_story()
    assert session.is_suspended is True
    assert session.vm.get_variable("party_hp") == 62
