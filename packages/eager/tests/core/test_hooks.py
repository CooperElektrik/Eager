"""Tests for the screenplay hook argument parser."""

from __future__ import annotations

import pytest

from eager.core.hooks import HookArgs, parse_hook_args


def test_parse_empty_hooks() -> None:
    assert parse_hook_args("") == HookArgs()
    assert parse_hook_args("   ") == HookArgs()


def test_parse_positional_and_keywords() -> None:
    args = parse_hook_args("alice happy at left with dissolve duration=0.8 flip_h=true z=5")
    assert args.positional == ("alice", "happy")
    assert args.at == "left"
    assert args.with_ == "dissolve"
    assert args.to is None
    assert args.get_float("duration") == 0.8
    assert args.get_bool("flip_h") is True
    assert args.get_int("z") == 5


def test_parse_destination_and_easing() -> None:
    args = parse_hook_args("bob to right duration=1.5 easing=ease_out_back")
    assert args.positional == ("bob",)
    assert args.to == "right"
    assert args.get_float("duration") == 1.5
    assert args.get_str("easing") == "ease_out_back"


def test_parse_color_kwarg_raw_string() -> None:
    args = parse_hook_args("duration=0.5 color=#ff0000")
    assert args.get_str("color") == "#ff0000"
    assert args.get_str("nonexistent") is None


def test_parse_quoted_strings() -> None:
    args = parse_hook_args('"grand castle gate" with "smooth crossfade" duration=2.0')
    assert args.positional == ("grand castle gate",)
    assert args.with_ == "smooth crossfade"
    assert args.get_float("duration") == 2.0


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
