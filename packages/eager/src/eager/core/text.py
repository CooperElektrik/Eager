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
    "FormattedText",
    "PausePoint",
    "SpeedPoint",
    "TextAnchor",
    "TextReveal",
    "TextSegment",
    "clear_wrap_cache",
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
                logger.debug("Invalid color tag {%s}, ignoring", tag)
        elif tag == "/color":
            if color_stack:
                color_stack.pop()
        elif tag.startswith("size="):
            try:
                size_stack.append(float(tag.split("=", 1)[1]))
            except ValueError:
                logger.debug("Invalid size tag {%s}, ignoring", tag)
        elif tag == "/size":
            if len(size_stack) > 1:
                size_stack.pop()
        elif tag.startswith("cps="):
            try:
                cps_val = max(0.0, float(tag.split("=", 1)[1]))
                cps_stack.append(cps_val)
                speed_points.append(SpeedPoint(offset, cps_val))
            except ValueError:
                logger.debug("Invalid cps tag {%s}, ignoring", tag)
        elif tag == "/cps":
            if len(cps_stack) > 1:
                cps_stack.pop()
                speed_points.append(SpeedPoint(offset, cps_stack[-1]))
        elif tag in ("w", "p") or tag.startswith(("w=", "p=")):
            dur = 0.5 if tag[0] == "w" else 1.0
            if "=" in tag:
                try:
                    dur = float(tag.split("=", 1)[1])
                except ValueError:
                    logger.debug("Invalid wait/paragraph tag {%s}, using default %ss", tag, dur)
            pauses.append(PausePoint(offset, dur))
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


def wrap_text(
    text: str,
    max_width: float,
    measure: Any,
    *,
    font_size: int = 14,
    font_family: str | None = None,
) -> list[tuple[str, int, int]]:
    """Wrap text to fit within max_width using greedy word-wrapping."""
    if not text or max_width <= 0:
        return []
    lines: list[tuple[str, int, int]] = []
    pos, paragraphs = 0, []
    for m in re.finditer(r"\r\n|\r|\n", text):
        paragraphs.append((text[pos : m.start()], pos, m.start()))
        pos = m.end()
    paragraphs.append((text[pos:], pos, len(text)))
    kw: dict[str, Any] = (
        {"font_size": font_size}
        if font_family is None
        else {"font_size": font_size, "font_family": font_family}
    )
    _mw = lambda s: float(measure(s, **kw)[0])
    for para_text, para_start, para_end in paragraphs:
        if not para_text or not (word_matches := list(re.finditer(r"\S+", para_text))):
            lines.append((para_text, para_start, para_end))
            continue
        cur: list[tuple[str, int, int]] = []
        for wm in word_matches:
            w_text, w_start, w_end = wm.group(), para_start + wm.start(), para_start + wm.end()
            if cur and _mw(text[cur[0][1] : w_end]) <= max_width:
                cur.append((w_text, w_start, w_end))
                continue
            if cur:
                lines.append((text[cur[0][1] : cur[-1][2]], cur[0][1], cur[-1][2]))
                cur = []
            if _mw(w_text) <= max_width:
                cur.append((w_text, w_start, w_end))
            else:
                sub_start, sub_str = w_start, ""
                for ch in w_text:
                    if _mw(sub_str + ch) <= max_width:
                        sub_str += ch
                    else:
                        if sub_str:
                            lines.append((sub_str, sub_start, sub_start + len(sub_str)))
                            sub_start += len(sub_str)
                        sub_str = ch
                if sub_str:
                    cur.append((sub_str, sub_start, sub_start + len(sub_str)))
        if cur:
            lines.append((text[cur[0][1] : cur[-1][2]], cur[0][1], cur[-1][2]))
    return lines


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
        if hasattr(b, "_ui_font_name") and callable(b._ui_font_name):
            try:
                return str(b._ui_font_name())
            except (AttributeError, TypeError, ValueError, RuntimeError):
                pass
        for attr in ("font_family", "font_name"):
            if hasattr(b, attr):
                return str(getattr(b, attr))
    return "default"


_WRAP_CACHE: OrderedDict[tuple[str, float, int, str, str], list[tuple[str, int, int]]] = (
    OrderedDict()
)
_FORMATTED_WRAP_CACHE: OrderedDict[
    tuple[FormattedText, float, int, str, str], list[tuple[str, int, int]]
] = OrderedDict()
_MAX_WRAP_CACHE_SIZE = 512


def clear_wrap_cache() -> None:
    _WRAP_CACHE.clear()
    _FORMATTED_WRAP_CACHE.clear()


def get_wrapped_lines(
    text: str, max_width: float, measure: Any, font_size: int = 14, font_family: str | None = None
) -> list[tuple[str, int, int]]:
    """Return cached wrapped lines for *text* fitting within *max_width*."""
    key = (
        text,
        max_width,
        font_size,
        _get_backend_key(measure),
        _get_font_family(measure, font_family),
    )
    if key in _WRAP_CACHE:
        _WRAP_CACHE.move_to_end(key)
        return _WRAP_CACHE[key]
    res = wrap_text(text, max_width, measure, font_size=font_size, font_family=font_family)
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

    lines: list[tuple[str, int, int]] = []
    para_pos, paragraphs = 0, []
    for m in _NEWLINE_RE.finditer(text):
        paragraphs.append((text[para_pos : m.start()], para_pos, m.start()))
        para_pos = m.end()
    paragraphs.append((text[para_pos:], para_pos, len(text)))

    for para_text, para_start, para_end in paragraphs:
        if not para_text or not (word_matches := list(_WORD_RE.finditer(para_text))):
            lines.append((para_text, para_start, para_end))
            continue
        cur: list[tuple[str, int, int]] = []
        for wm in word_matches:
            w_text, w_start, w_end = wm.group(), para_start + wm.start(), para_start + wm.end()
            if cur and _mw(cur[0][1], w_end) <= max_width:
                cur.append((w_text, w_start, w_end))
                continue
            if cur:
                lines.append((text[cur[0][1] : cur[-1][2]], cur[0][1], cur[-1][2]))
                cur = []
            if _mw(w_start, w_end) <= max_width:
                cur.append((w_text, w_start, w_end))
            else:
                sub_start = w_start
                sub_end = w_start
                for i in range(w_start, w_end):
                    if _mw(sub_start, i + 1) <= max_width:
                        sub_end = i + 1
                    else:
                        if sub_end > sub_start:
                            lines.append((text[sub_start:sub_end], sub_start, sub_end))
                            sub_start = sub_end
                        sub_end = i + 1
                if sub_end > sub_start:
                    cur.append((text[sub_start:sub_end], sub_start, sub_end))
        if cur:
            lines.append((text[cur[0][1] : cur[-1][2]], cur[0][1], cur[-1][2]))
    if len(_FORMATTED_WRAP_CACHE) >= _MAX_WRAP_CACHE_SIZE:
        _FORMATTED_WRAP_CACHE.popitem(last=False)
    _FORMATTED_WRAP_CACHE[key] = lines
    return lines
