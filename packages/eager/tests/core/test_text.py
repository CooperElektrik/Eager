import pytest

from eager.core.text import (
    TextReveal,
    parse_text_tags,
    wrap_text,
)
from eager.core.types import Color


def test_parse_text_tags():
    raw = "Hello {b}brave{/b} {i}new{/i} {color=#ff0000}world{/color}!{w=0.5}"
    fmt = parse_text_tags(raw)

    assert fmt.plain_text == "Hello brave new world!"
    assert len(fmt.pauses) == 1
    assert fmt.pauses[0].char_index == len(fmt.plain_text)
    assert fmt.pauses[0].duration == 0.5

    # Check segments
    assert fmt.segments[0].text == "Hello "
    assert not fmt.segments[0].bold
    assert fmt.segments[1].text == "brave"
    assert fmt.segments[1].bold
    assert fmt.segments[2].text == " "
    assert fmt.segments[3].text == "new"
    assert fmt.segments[3].italic
    assert fmt.segments[5].text == "world"
    assert fmt.segments[5].color == Color(1.0, 0.0, 0.0, 1.0)


def test_text_reveal_instant():
    fmt = parse_text_tags("Instant text")
    reveal = TextReveal(fmt, chars_per_second=0)
    assert reveal.is_complete
    assert reveal.current_visible_plain_text == "Instant text"


def test_text_reveal_typewriter():
    fmt = parse_text_tags("1234567890")
    reveal = TextReveal(fmt, chars_per_second=10.0)
    assert reveal.visible_chars == 0
    assert not reveal.is_complete

    reveal.update(0.5)
    assert reveal.current_visible_plain_text == "12345"

    reveal.complete_immediately()
    assert reveal.is_complete
    assert reveal.current_visible_plain_text == "1234567890"


def test_text_reveal_initial_visible_chars():
    fmt = parse_text_tags("Hello world!")
    reveal = TextReveal(fmt, chars_per_second=10.0, initial_visible_chars=5)
    assert reveal.visible_chars == 5.0
    assert not reveal.is_complete
    assert reveal.current_visible_plain_text == "Hello"

    reveal.update(0.3)
    assert reveal.visible_chars == 8.0
    assert reveal.current_visible_plain_text == "Hello wo"

    reveal.update(0.5)
    assert reveal.is_complete
    assert reveal.current_visible_plain_text == "Hello world!"


def test_text_reveal_with_pauses():
    fmt = parse_text_tags("Part 1.{w=0.5} Part 2.")
    assert len(fmt.pauses) == 1
    assert fmt.pauses[0].char_index == 7

    reveal = TextReveal(fmt, chars_per_second=10.0, initial_visible_chars=0)
    # 0.7s at 10 cps = 7 chars, hits pause at char_index 7
    reveal.update(0.8)
    assert reveal.visible_chars == 7.0
    assert reveal.current_visible_plain_text == "Part 1."

    # While pause timer is active, visible chars do not advance
    reveal.update(0.2)
    assert reveal.visible_chars == 7.0

    # Once pause timer elapses (total 0.5s pause), reveal continues
    reveal.update(0.4)  # 0.3s remaining pause + 0.1s reveal = 1 char
    assert reveal.visible_chars == 8.0
    assert reveal.current_visible_plain_text == "Part 1. "


def test_text_reveal_fast_tag_skips_prior_text():
    raw = "Old line.{fast}New line."
    fmt = parse_text_tags(raw)
    reveal = TextReveal(fmt, chars_per_second=10.0)

    # Visible text starts immediately at fast_index
    assert reveal.visible_chars == float(len("Old line."))
    assert reveal.current_visible_plain_text == "Old line."
    assert not reveal.is_complete

    # Advances from fast_index onwards
    reveal.update(0.3)
    assert reveal.current_visible_plain_text == "Old line.New"


def test_text_reveal_fast_tag_bypasses_prior_pauses():
    raw = "Wait here{w=1.0}.{fast} Immediate next."
    fmt = parse_text_tags(raw)
    reveal = TextReveal(fmt, chars_per_second=10.0)

    # Prior pause point is skipped because fast_index > pause.char_index
    assert reveal.visible_chars == float(len("Wait here."))
    assert reveal._pause_timer == 0.0

    reveal.update(0.5)
    assert reveal.current_visible_plain_text == "Wait here. Imme"


def test_fast_tag_boundary_positions():
    fmt_start = parse_text_tags("{fast}Starts immediately.")
    assert fmt_start.plain_text == "Starts immediately."
    assert fmt_start.fast_index == 0

    fmt_end = parse_text_tags("All text already shown.{fast}")
    assert fmt_end.plain_text == "All text already shown."
    assert fmt_end.fast_index == len("All text already shown.")
    reveal = TextReveal(fmt_end, chars_per_second=10.0)
    assert reveal.is_complete
    assert reveal.current_visible_plain_text == "All text already shown."


def test_size_tag_multipliers_and_nesting():
    raw = "Base {size=1.5}Larger {size=2.0}Huge{/size} Back to Large{/size} Normal"
    fmt = parse_text_tags(raw)
    assert fmt.plain_text == "Base Larger Huge Back to Large Normal"

    seg_map = {s.text: s.size_mult for s in fmt.segments}
    assert seg_map["Base "] == 1.0
    assert seg_map["Larger "] == 1.5
    assert seg_map["Huge"] == 2.0
    assert seg_map[" Back to Large"] == 1.5
    assert seg_map[" Normal"] == 1.0


def test_size_tag_malformed_keeps_literal():
    raw = "Normal {size=invalid}Still Normal{/size} Done"
    fmt = parse_text_tags(raw)
    assert fmt.plain_text == "Normal {size=invalid}Still Normal Done"
    for s in fmt.segments:
        assert s.size_mult == 1.0


def test_paragraph_pause_tags():
    raw = "Para 1.{p} Para 2.{p=2.5} Para 3."
    fmt = parse_text_tags(raw)

    assert fmt.plain_text == "Para 1. Para 2. Para 3."
    assert len(fmt.pauses) == 2

    assert fmt.pauses[0].char_index == 7
    assert fmt.pauses[0].duration == 1.0

    assert fmt.pauses[1].char_index == 15
    assert fmt.pauses[1].duration == 2.5


def test_unrecognized_tags_preserved_in_text():
    raw = "Hello {unknown_tag} world and {slot:1} item."
    fmt = parse_text_tags(raw)
    assert "{unknown_tag}" in fmt.plain_text
    assert "{slot:1}" in fmt.plain_text
    assert fmt.plain_text == "Hello {unknown_tag} world and {slot:1} item."


def test_rapid_delta_time_ticks() -> None:
    """10,000 rapid micro-ticks must cleanly reveal text without drift beyond total_chars."""
    plain = "Rapid tick stress test: verifying typewriter accumulator stability."
    fmt = parse_text_tags(plain)
    tr = TextReveal(fmt, chars_per_second=100.0)

    # 10,000 ticks of dt = 0.0001 (total elapsed = 1.0s, revealing 100 characters max)
    for _ in range(10_000):
        tr.update(0.0001)

    assert tr.is_complete
    assert tr.visible_chars == float(len(plain))
    assert tr.current_visible_plain_text == plain


def test_negative_dt_edge_case_observation() -> None:
    """Negative dt in TextReveal.update(dt) is clamped so visible_chars never goes negative."""
    fmt = parse_text_tags("Hello world, this is a test string.")
    tr = TextReveal(fmt, chars_per_second=50.0)
    assert tr.visible_chars == 0.0
    assert tr.current_visible_plain_text == ""

    tr.update(-0.1)
    assert tr.visible_chars == 0.0
    assert tr.current_visible_plain_text == ""


def test_parse_text_tags_invalid_color_keeps_literal() -> None:
    fmt = parse_text_tags("Hello {color=notacolor}world{/color}!")
    assert fmt.plain_text == "Hello {color=notacolor}world!"


def test_text_tags_reveal_and_wrap_font_family() -> None:
    fmt = parse_text_tags("{id=line_001}Hello{w=0.5}")
    assert fmt.plain_text == "Hello"
    assert len(fmt.pauses) == 1
    assert fmt.pauses[0].char_index == 5

    reveal = TextReveal(fmt, chars_per_second=100.0)
    reveal.update(1.0)
    assert reveal._pause_timer == pytest.approx(0.5)
    assert reveal.is_complete is False
    reveal.update(0.6)
    assert reveal.is_complete is True

    seen_families: list[str | None] = []

    def mock_measure(text: str, font_size: int = 14, font_family: str | None = None):
        seen_families.append(font_family)
        return (len(text) * 8.0, float(font_size))

    wrap_text("Hello world", 50.0, mock_measure, font_family="CustomFont")
    assert seen_families and all(f == "CustomFont" for f in seen_families)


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


def test_get_font_family_prefers_public_attr_over_private_probe() -> None:
    from eager.core.text import _get_font_family

    class PublicAndPrivate:
        font_family = "PublicFont"

        def _ui_font_name(self) -> str:
            return "PrivateFont"

        def measure(self, text: str, font_size: int = 14):
            return (len(text) * 8.0, float(font_size))

    class PrivateOnly:
        def _ui_font_name(self) -> str:
            return "PrivateFont"

        def measure(self, text: str, font_size: int = 14):
            return (len(text) * 8.0, float(font_size))

    class Plain:
        def measure(self, text: str, font_size: int = 14):
            return (len(text) * 8.0, float(font_size))

    assert _get_font_family(PublicAndPrivate().measure) == "PublicFont"
    assert _get_font_family(PrivateOnly().measure) == "PrivateFont"
    assert _get_font_family(PublicAndPrivate().measure, "ExplicitFont") == "ExplicitFont"
    assert _get_font_family(Plain().measure) == "default"
