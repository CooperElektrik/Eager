"""Unit tests for eager.core.events: events, EventDispatcher, Keymap, and keysym normalization."""

from __future__ import annotations

import logging

import pytest

from eager.core.events import (
    ChoiceOption,
    DialogueEvent,
    EventDispatcher,
    HookEvent,
    InputAction,
    Keymap,
    UnhandledHookError,
    normalize_keysym,
)
from eager.core.hooks import HookArgs


def test_choice_option_dict_roundtrip() -> None:
    opt = ChoiceOption(0, "Proceed", "start", 1, condition="visited('room')", enabled=True)
    d = opt.to_dict()
    assert d["index"] == 0
    assert d["text"] == "Proceed"
    assert d["condition"] == "visited('room')"

    reconstructed = ChoiceOption.from_dict(d)
    assert reconstructed.index == opt.index
    assert reconstructed.text == opt.text
    assert reconstructed.target == opt.target
    assert reconstructed.condition == opt.condition


def test_dispatcher_events_and_hooks() -> None:
    dispatcher = EventDispatcher()
    received: list[str] = []
    hook_calls: list[HookArgs] = []

    @dispatcher.on_event(DialogueEvent)
    def on_diag(evt: DialogueEvent) -> None:
        received.append(f"{evt.speaker}: {evt.text}")

    @dispatcher.on_hook("play_sfx")
    def on_sfx(args: HookArgs) -> None:
        hook_calls.append(args)

    dispatcher.dispatch(
        DialogueEvent(speaker="Alice", text="Hello world", voice=None, emotion=None, line_number=1)
    )
    dispatcher.dispatch(HookEvent(hook_name="play_sfx", args="bell.wav", line_number=1))
    assert received == ["Alice: Hello world"]
    assert len(hook_calls) == 1
    assert isinstance(hook_calls[0], HookArgs)
    assert hook_calls[0].positional == ("bell.wav",)
    assert hook_calls[0].raw == "bell.wav"


def test_dispatcher_reuses_pre_parsed_hook_args() -> None:
    dispatcher = EventDispatcher()
    seen: list[HookArgs] = []
    pre_parsed = HookArgs(positional=("custom",), raw="custom")

    @dispatcher.on_hook("custom")
    def on_custom(args: HookArgs) -> None:
        seen.append(args)

    dispatcher.dispatch(
        HookEvent(hook_name="custom", args="ignored_raw", line_number=1, parsed_args=pre_parsed)
    )
    assert len(seen) == 1
    assert seen[0] is pre_parsed


def test_dispatcher_unhandled_hook_warning_and_strict(caplog: pytest.LogCaptureFixture) -> None:
    d = EventDispatcher()
    with caplog.at_level(logging.WARNING, logger="eager.core.events"):
        d.dispatch(HookEvent(hook_name="missing_hook", args="", line_number=10))
    assert "Unhandled hook 'missing_hook' at line 10" in caplog.text

    seen: list[str] = []
    d.on_unhandled_hook(lambda ev: seen.append(ev.hook_name))
    d.dispatch(HookEvent(hook_name="other_missing", args="", line_number=12))
    assert seen == ["other_missing"]

    strict_d = EventDispatcher(strict_hooks=True)
    with pytest.raises(UnhandledHookError, match="missing_hook"):
        strict_d.dispatch(HookEvent(hook_name="missing_hook", args="", line_number=5))


def test_keymap_mapping_and_custom_bindings() -> None:
    keymap = Keymap()
    assert keymap.map_key("space") == InputAction.ADVANCE
    assert keymap.map_key("SPACE") == InputAction.ADVANCE
    assert keymap.map_key("pageup") == InputAction.ROLLBACK
    assert keymap.map_key("nonexistent") is None

    keymap.bind("x", InputAction.ADVANCE)
    assert keymap.map_key("x") == InputAction.ADVANCE
    keymap.unbind("x")
    assert keymap.map_key("x") is None

    keymap.bind("RETURN", InputAction.ADVANCE)
    assert keymap.map_key("enter") == InputAction.ADVANCE
    keymap.unbind("Enter")
    assert keymap.map_key("return") is None


def test_keysym_normalization() -> None:
    assert normalize_keysym("_1") == "1"
    assert normalize_keysym("_9") == "9"
    assert normalize_keysym("num_1") == "1"
    assert normalize_keysym("num_7") == "7"
    assert normalize_keysym("return") == "enter"
    assert normalize_keysym("num_enter") == "enter"
    assert normalize_keysym("enter") == "enter"
    assert normalize_keysym("prior") == "pageup"
    assert normalize_keysym("next") == "pagedown"
    assert normalize_keysym("control_l") == "ctrl"
    assert normalize_keysym("control_r") == "ctrl"
    assert normalize_keysym("lctrl") == "ctrl"
    assert normalize_keysym("rctrl") == "ctrl"
    assert normalize_keysym("ctrl") == "ctrl"
    assert normalize_keysym("SPACE") == "space"
    assert normalize_keysym("Escape") == "escape"


def test_run_until_pause_stops_on_text_input() -> None:
    # Regression: run_until_pause used to spin forever on @input because the
    # VM re-returns the pending TextInputPromptEvent on every step().
    from eager.core.events import TextInputPromptEvent

    prompt = TextInputPromptEvent(var_name="name", prompt="Name?", default="", max_length=32)

    class _FakeVM:
        is_ended = False

        def __init__(self) -> None:
            self.calls = 0

        def step(self) -> TextInputPromptEvent:
            self.calls += 1
            return prompt

    vm = _FakeVM()
    result = EventDispatcher().run_until_pause(vm)  # type: ignore[arg-type]
    assert result is prompt
    assert vm.calls == 1
