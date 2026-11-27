"""Tests for pure-delegation .es <-> Python escape hatch capabilities."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest

from eager.core.dispatcher import EventDispatcher, UnhandledHookError
from eager.core.events import DialogueEvent, HookEvent
from eager.core.input import InputAction
from eager.script import (
    BUILTIN_HOOK_NAMES,
    ProjectConfig,
    parse,
    parse_graph,
    parse_hook_args,
    validate,
)
from eager.session import GameSession
from eager.stage.compositor import StageCompositor
from eager.stage.director import StageDirector
from eager.ui.screens.screen import Screen, ScreenManager
from eager.vm.runtime import StoryRuntimeError, StoryVM


def test_dispatcher_unhandled_hook_warning_and_strict(caplog: pytest.LogCaptureFixture) -> None:
    d = EventDispatcher()
    with caplog.at_level(logging.WARNING, logger="eager.core.dispatcher"):
        d.dispatch(HookEvent(hook_name="missing_hook", args="", line_number=10))
    assert "Unhandled hook 'missing_hook' at line 10" in caplog.text

    seen: list[str] = []
    d.on_unhandled_hook(lambda ev: seen.append(ev.hook_name))
    d.dispatch(HookEvent(hook_name="other_missing", args="", line_number=12))
    assert seen == ["other_missing"]

    strict_d = EventDispatcher(strict_hooks=True)
    with pytest.raises(UnhandledHookError, match="missing_hook"):
        strict_d.dispatch(HookEvent(hook_name="missing_hook", args="", line_number=5))


def test_hook_args_parse_contextual_opt_out_and_typed_helpers() -> None:
    raw = 'talk to merchant 42 3.5 yes tags="rpg,shop, boss"'
    args = parse_hook_args(raw, parse_contextual=False)
    assert args.raw == raw
    assert args.to is None
    assert args.positional == ("talk", "to", "merchant", "42", "3.5", "yes")
    assert args.get_pos_str(0) == "talk"
    assert args.get_pos_str(10, "fallback") == "fallback"
    assert args.get_pos_int(3) == 42
    assert args.get_pos_float(4) == pytest.approx(3.5)
    assert args.get_pos_bool(5) is True
    assert args.get_list("tags") == ["rpg", "shop", "boss"]
    assert args.get_list("missing") == []


def test_builtin_hook_names_covers_stage_director_bind() -> None:
    bound: set[str] = set()

    class _Recorder:
        def on_hook(self, hook_name: str, /):
            bound.add(hook_name)
            return lambda fn: fn

        def on_event(self, event_type: Any, /):
            return lambda fn: fn

    director = StageDirector(StageCompositor(1920, 1080))
    director.bind(_Recorder())
    assert bound <= BUILTIN_HOOK_NAMES


def test_project_config_extensions_and_validator(tmp_path: Path) -> None:
    toml_path = tmp_path / "game.toml"
    toml_path.write_text(
        """
[game]
title = "RPG Demo"

[extensions]
custom_hooks = { start_battle = "Launch battle", roll_check = "Roll skill check" }
computed_vars = ["party_hp", "inventory"]
""",
        encoding="utf-8",
    )
    cfg = ProjectConfig.load(toml_path)
    assert cfg.custom_hooks == {
        "start_battle": "Launch battle",
        "roll_check": "Roll skill check",
    }
    assert cfg.computed_vars == {"party_hp": "", "inventory": ""}

    items = parse(
        """
## Start --- start
~ start_battle goblin
~ unknown_typo arg
~ [dynamic_hook]
"""
    )
    res_default = validate(items)
    assert len(res_default.warnings) == 0

    res_strict = validate(items, known_hooks=cfg.custom_hooks.keys(), warn_unknown_hooks=True)
    assert len(res_strict.warnings) == 1
    assert "unknown_typo" in res_strict.warnings[0].message


def test_vm_computed_vars_eval_interpolation_and_readonly() -> None:
    graph = parse_graph(
        """
## Start --- start
@if party_alive and "rusty_key" in inventory
    Narrator: [party.leader] has [party_hp] HP.
@end
"""
    )
    hp = 45
    vm = StoryVM(graph)
    vm.bind_computed("party_hp", lambda: hp)
    vm.bind_computed("party_alive", lambda: hp > 0)
    vm.bind_computed("inventory", lambda: ["rusty_key", "potion"])
    vm.bind_computed("party", lambda: {"leader": "Aria"})

    _ = vm.step()  # SceneEnterEvent
    ev = vm.step()
    assert isinstance(ev, DialogueEvent)
    assert ev.text == "Aria has 45 HP."

    with pytest.raises(StoryRuntimeError, match="read-only"):
        vm.set_variable("party_hp", 999)

    snap = vm.save()
    assert "party_hp" not in snap.variables
    assert "inventory" not in snap.variables

    with pytest.raises(ValueError, match="reserved"):
        vm.bind_computed("persistent", dict)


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
