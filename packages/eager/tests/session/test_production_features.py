"""Integration and unit tests for commercial VN production features."""

from __future__ import annotations

import json
from pathlib import Path

from eager.core.audio import AudioMixer, NullAudioBackend
from eager.core.events import ChoicePromptEvent, DialogueEvent, TextInputPromptEvent
from eager.core.i18n import TranslationTable, list_available_locales, load_locale_table
from eager.core.input import InputAction
from eager.core.persistent import PersistentData
from eager.core.text import TextReveal, parse_text_tags
from eager.core.unlocks import UnlockRegistry
from eager.script.ast import ParsedInput
from eager.script.parser import parse
from eager.session import GameSession
from eager.stage.compositor import StageCompositor
from eager.ui.screens.builtin import ConfirmModalScreen, ExtrasScreen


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


def test_cps_inline_tag_pacing() -> None:
    parsed = parse_text_tags("Fast {cps=10}Slow{/cps} Normal")
    assert parsed.plain_text == "Fast Slow Normal"
    assert len(parsed.speed_points) == 2
    assert parsed.speed_points[0].cps == 10.0
    assert parsed.speed_points[1].cps is None

    reveal = TextReveal(parsed, chars_per_second=100.0)
    reveal.update(0.05)  # 5 chars at 100 cps -> enters Slow region
    assert 5.0 <= reveal.visible_chars < 6.0
    reveal.update(0.1)  # 1 char at 10 cps
    assert reveal.visible_chars < 7.0


def test_audio_crossfade_and_voice_ducking() -> None:
    backend = NullAudioBackend()
    mixer = AudioMixer(backend=backend)
    mixer.play("music", "track_a", loop=True)
    assert mixer.is_playing("music")

    mixer.crossfade_bgm("track_b", duration=1.0)
    assert mixer.is_playing("music_xfade")
    mixer.update(1.1)
    assert not mixer.is_playing("music")
    assert mixer.is_playing("music_xfade")

    mixer.play("voice", "line_01", loop=False)
    mixer.update(0.5)
    assert mixer._duck_level < 0.8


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


def test_camera_rig_and_transitions() -> None:
    comp = StageCompositor(1920, 1080)
    comp.set_background("bg_room", transition="wipe_left", duration=0.5)
    comp.step(0.6)
    comp.set_background("bg_yard", transition="iris", duration=0.5)
    comp.step(0.6)

    comp.set_camera(x=100.0, y=50.0, zoom=1.5, duration=0.4)
    comp.step(0.5)
    assert comp.camera_x == 100.0
    assert comp.camera_zoom == 1.5

    items = comp.render_list()
    assert len(items) == 1
    assert items[0].scale_x == 1.5

    saved = comp.save_state()
    comp2 = StageCompositor(1920, 1080)
    comp2.load_state(saved)
    assert comp2.camera_x == 100.0
    assert comp2.camera_zoom == 1.5


def test_confirm_modal_and_extras_screens(tmp_path: Path) -> None:
    script_path = tmp_path / "extras.es"
    script_path.write_text(
        "## Intro --- intro\n"
        "~ unlock cg cg_01\n"
        "~ unlock track bgm_01\n"
        "Narrator: Hi.\n",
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


def test_crossfade_bgm_ping_pongs_consecutively() -> None:
    backend = NullAudioBackend()
    mixer = AudioMixer(backend=backend)
    mixer.play("music", "track_a", loop=True)
    mixer.crossfade_bgm("track_b", duration=1.0)
    mixer.update(1.1)
    assert not mixer.is_playing("music")
    assert mixer.is_playing("music_xfade")

    # Second crossfade must fade out music_xfade and fade in music
    mixer.crossfade_bgm("track_c", duration=1.0)
    assert mixer.is_playing("music")
    assert mixer.is_playing("music_xfade")
    assert mixer.channels["music_xfade"].stop_on_fade_complete is True
    mixer.update(1.1)
    assert mixer.is_playing("music")
    assert not mixer.is_playing("music_xfade")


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
    session.skip_mode = True
    session.update(0.1)
    assert session.active_text_input is not None
    session.skip_mode = False
    session.auto_mode = True
    session.update(10.0)
    assert session.active_text_input is not None
    session.auto_mode = False

    # Rolling back from @input clears active_text_input
    assert session.rollback() is True
    assert session.active_text_input is None

    # Advancing back to @input, saving, submitting, then loading restores active_text_input
    session.advance()
    assert session.active_text_input is not None
    session.save_game("slot1")
    session.submit_text_input("Kai")
    assert session.active_choice_prompt is not None
    assert session._choice_timeout_remaining == 2.0

    # Rollback from timed choice back to @input restores @input and clears timeout
    assert session.rollback() is True
    assert session.active_text_input is not None
    assert session.active_choice_prompt is None
    assert session._choice_timeout_remaining is None

    # Load slot1 and verify translated interpolated dialogue
    assert session.load_game("slot1") is True
    assert session.active_text_input is not None
    session.submit_text_input("Kai")
    ev_final = session.choose(0)
    assert isinstance(ev_final, DialogueEvent)
    assert ev_final.text == "ようこそ、Kai！"


def test_camera_partial_tween_preserves_inflight_pan() -> None:
    comp = StageCompositor(1920, 1080)
    comp.set_camera(x=200.0, duration=1.0)
    comp.step(0.5)
    # Starting a zoom-only tween mid-pan should not cancel the active camera_x tween
    comp.set_camera(zoom=1.5, duration=0.5)
    comp.step(0.6)
    assert comp.camera_x == 200.0
    assert comp.camera_zoom == 1.5

