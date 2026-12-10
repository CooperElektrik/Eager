"""Text tag parsing and typewriter reveal pacing for dialogue boxes."""

from __future__ import annotations

import functools
import logging
import re
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from eager.core.types import Color, ColorParseError

__all__ = [
    "KINSOKU_HANGING",
    "KINSOKU_NO_BEGIN",
    "KINSOKU_NO_END",
    "FormattedText",
    "PausePoint",
    "SpeedPoint",
    "TextAnchor",
    "TextReveal",
    "TextSegment",
    "can_break_between",
    "clear_wrap_cache",
    "count_cjk_latin_boundaries",
    "get_wrapped_lines",
    "measure_text_advance",
    "parse_text_tags",
    "wrap_formatted_text",
    "wrap_text",
]
logger = logging.getLogger(__name__)
_TAG_RE = re.compile(r"\{(/?[a-zA-Z0-9_#:=.]+)\}")
_NEWLINE_RE = re.compile(r"\r\n|\r|\n")
_WORD_RE = re.compile(r"\S+")

# JIS X 4051 Kinsoku Shori character classes
KINSOKU_NO_BEGIN: frozenset[str] = frozenset(
    "）〕］｝〉》」』】〙〗”’)]}>»›"
    "、。，．・：；？！‼⁇⁈⁉,.:;?!"
    "々ゝゞヽヾー〜～ｰ"
    "ぁぃぅぇぉっゃゅょゎゕゖ"
    "ァィゥェォヵヶッャュョヮ"
    "ｧｨｩｪｫｯｬｭｮ"
)
KINSOKU_NO_END: frozenset[str] = frozenset(
    "（〔［｛〈《「『【〘〖“‘([{<«‹"
)
KINSOKU_HANGING: frozenset[str] = frozenset("、。，．,.")
_NO_SPLIT_REPEAT: frozenset[str] = frozenset("…‥─—―")
_MULTI_PUNCT: frozenset[str] = frozenset("!?！？")


def _is_cjk_char(ch: str) -> bool:
    cp = ord(ch)
    return (
        (0x3000 <= cp <= 0x30FF)
        or (0x3130 <= cp <= 0x318F)
        or (0x31F0 <= cp <= 0x31FF)
        or (0x3400 <= cp <= 0x4DBF)
        or (0x4E00 <= cp <= 0x9FFF)
        or (0xAC00 <= cp <= 0xD7AF)
        or (0x1100 <= cp <= 0x11FF)
        or (0xF900 <= cp <= 0xFAFF)
        or (0xFE10 <= cp <= 0xFE1F)
        or (0xFE30 <= cp <= 0xFE4F)
        or (0xFF00 <= cp <= 0xFFEF)
        or (0x20000 <= cp <= 0x2CEAF)
    )


def _is_latin_alnum(ch: str) -> bool:
    return ch.isalnum() and not _is_cjk_char(ch)


def count_cjk_latin_boundaries(text: str) -> int:
    """Count transitions between CJK ideographs/kana and Latin/numeric runs."""
    count = 0
    for i in range(1, len(text)):
        a, b = text[i - 1], text[i]
        if a.isspace() or b.isspace():
            continue
        if (_is_cjk_char(a) and _is_latin_alnum(b)) or (_is_latin_alnum(a) and _is_cjk_char(b)):
            count += 1
    return count


def can_break_between(prev: str, curr: str) -> bool:
    """Return True if a UAX #14 / JIS X 4051 line break is permitted between *prev* and *curr*."""
    if curr.isspace():
        return False
    if prev.isspace():
        return True
    if prev in _NO_SPLIT_REPEAT and curr == prev:
        return False
    if prev in _MULTI_PUNCT and curr in _MULTI_PUNCT:
        return False
    if prev in KINSOKU_NO_END:
        return False
    if curr in KINSOKU_NO_BEGIN:
        return False
    if prev == "-":
        return not curr.isdigit() and _is_latin_alnum(curr)
    return bool(
        _is_cjk_char(prev)
        or _is_cjk_char(curr)
        or prev in _NO_SPLIT_REPEAT
        or curr in _NO_SPLIT_REPEAT
    )


def _tokenize_clusters(para_text: str) -> list[tuple[int, int]]:
    """Split *para_text* into indivisible UAX #14 / Kinsoku clusters ``(start, end)``."""
    n = len(para_text)
    clusters: list[tuple[int, int]] = []
    i = 0
    while i < n:
        if para_text[i].isspace():
            i += 1
            continue
        start = i
        i += 1
        while i < n and not para_text[i].isspace() and not can_break_between(para_text[i - 1], para_text[i]):
            i += 1
        clusters.append((start, i))
    return clusters


def _resolve_cjk_spacing_px(cjk_latin_spacing: float | bool, font_size: int) -> float:
    if cjk_latin_spacing is True:
        return float(font_size) * 0.25
    if cjk_latin_spacing is False or cjk_latin_spacing <= 0.0:
        return 0.0
    return float(cjk_latin_spacing)


@dataclass(frozen=True, slots=True)
class TextSegment:
    text: str
    color: Color | None = None
    bold: bool = False
    italic: bool = False
    size_mult: float = 1.0


@dataclass(frozen=True, slots=True)
class PausePoint:
    char_index: int
    duration: float


@dataclass(frozen=True, slots=True)
class SpeedPoint:
    char_index: int
    cps: float | None


@dataclass(frozen=True, slots=True)
class FormattedText:
    plain_text: str
    segments: tuple[TextSegment, ...]
    pauses: tuple[PausePoint, ...]
    fast_index: int = 0
    speed_points: tuple[SpeedPoint, ...] = ()


@functools.lru_cache(maxsize=512)
def parse_text_tags(raw: str) -> FormattedText:
    """Parse inline markup tags from raw dialogue text."""
    plain_parts: list[str] = []
    segments: list[TextSegment] = []
    pauses: list[PausePoint] = []
    speed_points: list[SpeedPoint] = []
    fast_index = bold_depth = italic_depth = last_idx = offset = 0
    color_stack: list[Color] = []
    size_stack: list[float] = [1.0]
    cps_stack: list[float | None] = [None]

    def _emit(txt: str) -> None:
        nonlocal offset
        plain_parts.append(txt)
        segments.append(
            TextSegment(
                txt,
                color_stack[-1] if color_stack else None,
                bold_depth > 0,
                italic_depth > 0,
                size_stack[-1],
            )
        )
        offset += len(txt)

    for match in _TAG_RE.finditer(raw):
        if match.start() > last_idx:
            _emit(raw[last_idx : match.start()])
        tag, last_idx = match.group(1).strip(), match.end()
        if tag == "b":
            bold_depth += 1
        elif tag == "/b":
            bold_depth = max(0, bold_depth - 1)
        elif tag == "i":
            italic_depth += 1
        elif tag == "/i":
            italic_depth = max(0, italic_depth - 1)
        elif tag == "fast":
            fast_index = offset
        elif tag.startswith("id="):
            pass
        elif tag.startswith("color="):
            try:
                color_stack.append(Color.from_hex(tag.split("=", 1)[1]))
            except (ColorParseError, ValueError):
                logger.debug("Invalid color tag {%s}, keeping literal", tag)
                _emit(match.group(0))
        elif tag == "/color":
            if color_stack:
                color_stack.pop()
        elif tag.startswith("size="):
            try:
                size_stack.append(float(tag.split("=", 1)[1]))
            except ValueError:
                logger.debug("Invalid size tag {%s}, keeping literal", tag)
                _emit(match.group(0))
        elif tag == "/size":
            if len(size_stack) > 1:
                size_stack.pop()
        elif tag.startswith("cps="):
            try:
                cps_val = max(0.0, float(tag.split("=", 1)[1]))
                cps_stack.append(cps_val)
                speed_points.append(SpeedPoint(offset, cps_val))
            except ValueError:
                logger.debug("Invalid cps tag {%s}, keeping literal", tag)
                _emit(match.group(0))
        elif tag == "/cps":
            if len(cps_stack) > 1:
                cps_stack.pop()
                speed_points.append(SpeedPoint(offset, cps_stack[-1]))
        elif tag in ("w", "p") or tag.startswith(("w=", "p=")):
            dur = 0.5 if tag[0] == "w" else 1.0
            valid = True
            if "=" in tag:
                try:
                    dur = float(tag.split("=", 1)[1])
                except ValueError:
                    logger.debug("Invalid wait/paragraph tag {%s}, keeping literal", tag)
                    valid = False
            if valid:
                pauses.append(PausePoint(offset, dur))
            else:
                _emit(match.group(0))
        else:
            _emit(match.group(0))

    if last_idx < len(raw):
        _emit(raw[last_idx:])
    return FormattedText(
        "".join(plain_parts), tuple(segments), tuple(pauses), fast_index, tuple(speed_points)
    )


class TextReveal:
    """Typewriter text reveal controller for dialogue boxes."""

    def __init__(
        self,
        formatted: FormattedText,
        chars_per_second: float = 50.0,
        initial_visible_chars: int = 0,
    ) -> None:
        self.formatted, self.chars_per_second = formatted, chars_per_second
        self.total_chars: int = len(formatted.plain_text)
        start_chars = max(0, initial_visible_chars, getattr(formatted, "fast_index", 0))
        self.visible_chars: float = float(
            self.total_chars if chars_per_second <= 0 else min(self.total_chars, start_chars)
        )
        self.is_complete: bool = self.visible_chars >= self.total_chars
        self._elapsed_time = self._pause_timer = 0.0
        self._current_pause_idx = 0
        while (
            self._current_pause_idx < len(formatted.pauses)
            and formatted.pauses[self._current_pause_idx].char_index < self.visible_chars
        ):
            self._current_pause_idx += 1

    def update(self, dt: float) -> None:
        if self.is_complete:
            return
        dt = max(0.0, dt)
        if self._pause_timer > 0.0:
            self._pause_timer -= dt
            if self._pause_timer > 0.0:
                return
            dt, self._pause_timer = -self._pause_timer, 0.0
        if self.chars_per_second <= 0:
            self.visible_chars, self.is_complete = float(self.total_chars), True
            return
        effective_cps, cur_pos = self.chars_per_second, int(self.visible_chars)
        for sp in self.formatted.speed_points:
            if sp.char_index <= cur_pos:
                effective_cps = self.chars_per_second if sp.cps is None else sp.cps
            else:
                break
        if effective_cps <= 0:
            next_visible = next(
                (
                    float(sp.char_index)
                    for sp in self.formatted.speed_points
                    if sp.char_index > cur_pos
                ),
                float(self.total_chars),
            )
        else:
            next_visible = min(float(self.total_chars), self.visible_chars + dt * effective_cps)
        start_idx, target_idx = int(self.visible_chars), int(next_visible)
        while self._current_pause_idx < len(self.formatted.pauses):
            p = self.formatted.pauses[self._current_pause_idx]
            if start_idx <= p.char_index <= target_idx:
                self.visible_chars, self._pause_timer = float(p.char_index), p.duration
                self._current_pause_idx += 1
                return
            if p.char_index > target_idx:
                break
            self._current_pause_idx += 1
        self.visible_chars = next_visible
        if int(self.visible_chars) >= self.total_chars:
            self.visible_chars, self.is_complete = float(self.total_chars), True

    def complete_immediately(self) -> None:
        self.visible_chars, self.is_complete, self._pause_timer = float(self.total_chars), True, 0.0
        self._current_pause_idx = len(self.formatted.pauses)

    @property
    def current_visible_plain_text(self) -> str:
        return self.formatted.plain_text[: int(self.visible_chars)]


class TextAnchor:
    """Namespace of the anchor strings accepted by :class:`UIDrawBackend`."""

    LEFT, CENTER, RIGHT, TOP, MIDDLE, BOTTOM = "left", "center", "right", "top", "middle", "bottom"


def _wrap_paragraphs(
    text: str,
    max_width: float,
    measure_span: Any,
    *,
    font_size: int = 14,
    hanging_punctuation: bool = False,
    cjk_latin_spacing: float | bool = False,
) -> list[tuple[str, int, int]]:
    if not text or max_width <= 0:
        return []
    spacing_px = _resolve_cjk_spacing_px(cjk_latin_spacing, font_size)

    def _span_w(s: int, e: int) -> float:
        w = float(measure_span(s, e))
        if spacing_px > 0.0:
            w += count_cjk_latin_boundaries(text[s:e]) * spacing_px
        return w

    lines: list[tuple[str, int, int]] = []
    pos = 0
    paragraphs: list[tuple[str, int, int]] = []
    for m in _NEWLINE_RE.finditer(text):
        paragraphs.append((text[pos : m.start()], pos, m.start()))
        pos = m.end()
    paragraphs.append((text[pos:], pos, len(text)))

    for para_text, para_start, para_end in paragraphs:
        if not para_text or not (clusters := _tokenize_clusters(para_text)):
            lines.append((para_text, para_start, para_end))
            continue
        cur_start: int | None = None
        cur_end: int = 0
        for rel_s, rel_e in clusters:
            w_start, w_end = para_start + rel_s, para_start + rel_e
            if cur_start is not None:
                if _span_w(cur_start, w_end) <= max_width:
                    cur_end = w_end
                    continue
                if hanging_punctuation and w_end - w_start >= 1:
                    # Allow trailing hanging punctuation (e.g. 、。，．) to hang past max_width
                    hang_end = w_end
                    while hang_end > w_start and text[hang_end - 1] in KINSOKU_HANGING:
                        hang_end -= 1
                    if hang_end < w_end and _span_w(cur_start, hang_end) <= max_width:
                        lines.append((text[cur_start:w_end], cur_start, w_end))
                        cur_start = None
                        continue
                lines.append((text[cur_start:cur_end], cur_start, cur_end))
                cur_start = None

            if _span_w(w_start, w_end) <= max_width:
                cur_start, cur_end = w_start, w_end
            else:
                # Indivisible cluster wider than max_width: split by glyph/char
                sub_start = w_start
                sub_end = w_start
                for i in range(w_start, w_end):
                    if _span_w(sub_start, i + 1) <= max_width:
                        sub_end = i + 1
                    else:
                        if sub_end > sub_start:
                            lines.append((text[sub_start:sub_end], sub_start, sub_end))
                            sub_start = sub_end
                        sub_end = i + 1
                if sub_end > sub_start:
                    cur_start, cur_end = sub_start, sub_end
        if cur_start is not None:
            lines.append((text[cur_start:cur_end], cur_start, cur_end))
    return lines


def wrap_text(
    text: str,
    max_width: float,
    measure: Any,
    *,
    font_size: int = 14,
    font_family: str | None = None,
    hanging_punctuation: bool = False,
    cjk_latin_spacing: float | bool = False,
) -> list[tuple[str, int, int]]:
    """Wrap text to fit within max_width using UAX #14 and JIS X 4051 Kinsoku Shori rules."""
    if not text or max_width <= 0:
        return []
    kw: dict[str, Any] = (
        {"font_size": font_size}
        if font_family is None
        else {"font_size": font_size, "font_family": font_family}
    )
    return _wrap_paragraphs(
        text,
        max_width,
        lambda s, e: float(measure(text[s:e], **kw)[0]),
        font_size=font_size,
        hanging_punctuation=hanging_punctuation,
        cjk_latin_spacing=cjk_latin_spacing,
    )


def _get_backend_key(measure: Any) -> str:
    b = getattr(measure, "__self__", None)
    return (
        f"{b.__class__.__module__}.{b.__class__.__qualname__}"
        if b is not None
        else f"{getattr(measure, '__module__', '')}.{getattr(measure, '__qualname__', type(measure).__name__)}"
    )


def _get_font_family(measure: Any, font_family: str | None = None) -> str:
    if font_family is not None:
        return font_family
    if (b := getattr(measure, "__self__", None)) is not None:
        for attr in ("font_family", "font_name"):
            if hasattr(b, attr):
                return str(getattr(b, attr))
        if hasattr(b, "_ui_font_name") and callable(b._ui_font_name):
            try:
                return str(b._ui_font_name())
            except (AttributeError, TypeError, ValueError, RuntimeError):
                pass
    return "default"


_WRAP_CACHE: OrderedDict[
    tuple[str, float, int, str, str, bool, float | bool], list[tuple[str, int, int]]
] = OrderedDict()
_FORMATTED_WRAP_CACHE: OrderedDict[
    tuple[FormattedText, float, int, str, str, bool, float | bool], list[tuple[str, int, int]]
] = OrderedDict()
_MAX_WRAP_CACHE_SIZE = 512


def clear_wrap_cache() -> None:
    _WRAP_CACHE.clear()
    _FORMATTED_WRAP_CACHE.clear()


def get_wrapped_lines(
    text: str,
    max_width: float,
    measure: Any,
    font_size: int = 14,
    font_family: str | None = None,
    *,
    hanging_punctuation: bool = False,
    cjk_latin_spacing: float | bool = False,
) -> list[tuple[str, int, int]]:
    """Return cached wrapped lines for *text* fitting within *max_width*."""
    key = (
        text,
        max_width,
        font_size,
        _get_backend_key(measure),
        _get_font_family(measure, font_family),
        hanging_punctuation,
        cjk_latin_spacing,
    )
    if key in _WRAP_CACHE:
        _WRAP_CACHE.move_to_end(key)
        return _WRAP_CACHE[key]
    res = wrap_text(
        text,
        max_width,
        measure,
        font_size=font_size,
        font_family=font_family,
        hanging_punctuation=hanging_punctuation,
        cjk_latin_spacing=cjk_latin_spacing,
    )
    if len(_WRAP_CACHE) >= _MAX_WRAP_CACHE_SIZE:
        _WRAP_CACHE.popitem(last=False)
    _WRAP_CACHE[key] = res
    return res


def _call_measure(
    measure: Any,
    text: str,
    *,
    font_size: int = 14,
    bold: bool = False,
    italic: bool = False,
    cache: bool = True,
) -> float:
    try:
        return float(
            measure(text, font_size=font_size, bold=bold, italic=italic, cache=cache)[0]
        )
    except TypeError:
        return float(measure(text, font_size=font_size)[0])


def measure_text_advance(
    text: str,
    measure: Any,
    *,
    font_size: int = 14,
    bold: bool = False,
    italic: bool = False,
    cache: bool = True,
) -> float:
    """Measure horizontal advance of *text*, preserving leading/trailing space widths."""
    if not text:
        return 0.0
    stripped = text.strip(" ")
    if len(stripped) == len(text):
        return _call_measure(
            measure, text, font_size=font_size, bold=bold, italic=italic, cache=cache
        )
    space_w = max(
        0.0,
        _call_measure(
            measure, "a a", font_size=font_size, bold=bold, italic=italic, cache=cache
        )
        - _call_measure(
            measure, "aa", font_size=font_size, bold=bold, italic=italic, cache=cache
        ),
    )
    if space_w <= 0.0:
        space_w = _call_measure(
            measure, " ", font_size=font_size, bold=bold, italic=italic, cache=cache
        )
    if not stripped:
        return len(text) * space_w
    leading = len(text) - len(text.lstrip(" "))
    trailing = len(text) - len(text.rstrip(" "))
    core_w = _call_measure(
        measure, stripped, font_size=font_size, bold=bold, italic=italic, cache=cache
    )
    return (leading + trailing) * space_w + core_w


def wrap_formatted_text(
    formatted: FormattedText,
    max_width: float,
    measure: Any,
    *,
    font_size: int = 14,
    hanging_punctuation: bool = False,
    cjk_latin_spacing: float | bool = False,
) -> list[tuple[str, int, int]]:
    """Wrap *formatted.plain_text* accounting for per-segment bold/italic/size_mult."""
    text = formatted.plain_text
    if not text or max_width <= 0:
        return []
    key = (
        formatted,
        max_width,
        font_size,
        _get_backend_key(measure),
        _get_font_family(measure),
        hanging_punctuation,
        cjk_latin_spacing,
    )
    if key in _FORMATTED_WRAP_CACHE:
        _FORMATTED_WRAP_CACHE.move_to_end(key)
        return _FORMATTED_WRAP_CACHE[key]

    seg_spans: list[tuple[int, int, TextSegment]] = []
    pos = 0
    for seg in formatted.segments:
        seg_spans.append((pos, pos + len(seg.text), seg))
        pos += len(seg.text)

    def _mw(start: int, end: int) -> float:
        total = 0.0
        for s_start, s_end, seg in seg_spans:
            if s_end <= start:
                continue
            if s_start >= end:
                break
            o_start, o_end = max(start, s_start), min(end, s_end)
            if o_start < o_end:
                piece = seg.text[o_start - s_start : o_end - s_start]
                seg_fs = max(1, round(font_size * seg.size_mult))
                total += measure_text_advance(
                    piece, measure, font_size=seg_fs, bold=seg.bold, italic=seg.italic, cache=True
                )
        return total

    lines = _wrap_paragraphs(
        text,
        max_width,
        _mw,
        font_size=font_size,
        hanging_punctuation=hanging_punctuation,
        cjk_latin_spacing=cjk_latin_spacing,
    )
    if len(_FORMATTED_WRAP_CACHE) >= _MAX_WRAP_CACHE_SIZE:
        _FORMATTED_WRAP_CACHE.popitem(last=False)
    _FORMATTED_WRAP_CACHE[key] = lines
    return lines
