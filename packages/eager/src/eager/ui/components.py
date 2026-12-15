"""Renderer-agnostic UI components for visual-novel front-ends."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from eager.core.layout import scale_font_size
from eager.core.text import (
    TextAnchor,
    get_wrapped_lines,
    measure_text_advance,
    parse_text_tags,
    wrap_formatted_text,
    wrap_text,
)
from eager.core.types import Color, Rect

if TYPE_CHECKING:
    from eager.backends.types import UIDrawBackend
    from eager.core.events import ChoiceOption
    from eager.core.state import UIState

__all__ = [
    "ChoiceMenu",
    "ChoiceMenuStyle",
    "DialogueBox",
    "DialogueBoxLayout",
    "EndNotice",
    "QuickMenu",
    "TextAnchor",
    "TextboxStyle",
    "UIOverlay",
    "ViewportBox",
    "get_wrapped_lines",
    "wrap_text",
]

_CINEMATIC_BOX_FILL = Color(0.03, 0.04, 0.06, 0.90)
_CINEMATIC_TOP_BORDER = Color(1.0, 1.0, 1.0, 0.0)
_CINEMATIC_GRADIENT_TOP = Color(0.03, 0.04, 0.06, 0.0)
_CINEMATIC_GRADIENT_MID = Color(0.03, 0.04, 0.06, 0.88)
_CINEMATIC_GRADIENT_BOT = Color(0.03, 0.04, 0.06, 0.94)
_CINEMATIC_SPEAKER_COLOR = Color(0.95, 0.86, 0.62, 1.0)
_CINEMATIC_DIALOGUE_TEXT = Color(0.94, 0.95, 0.97, 1.0)
_CINEMATIC_ARROW_COLOR = Color(0.72, 0.76, 0.82, 0.70)

_CINEMATIC_CHOICE_FILL = Color(0.07, 0.09, 0.12, 0.86)
_CINEMATIC_CHOICE_BORDER = Color(1.0, 1.0, 1.0, 0.12)
_CINEMATIC_CHOICE_TEXT = Color(0.94, 0.95, 0.97, 1.0)
_CINEMATIC_CHOICE_HOVER_FILL = Color(0.15, 0.18, 0.25, 0.94)
_CINEMATIC_CHOICE_HOVER_BORDER = Color(0.95, 0.86, 0.62, 0.50)
_CINEMATIC_CHOICE_ACCENT = Color(0.95, 0.86, 0.62, 0.95)
_CINEMATIC_MUTED_TEXT_COLOR = Color(0.65, 0.68, 0.72, 0.60)
_CINEMATIC_CHOICE_DISABLED_FILL = Color(0.04, 0.05, 0.07, 0.60)
_CINEMATIC_CHOICE_DISABLED_BORDER = Color(1.0, 1.0, 1.0, 0.05)

_END_BANNER_FILL = Color(0.04, 0.05, 0.07, 0.78)
_END_TEXT = Color(0.85, 0.88, 0.92, 0.85)
_TRANSPARENT = Color(0.0, 0.0, 0.0, 0.0)
_UNSET = object()


def _draw_panel(
    backend: UIDrawBackend,
    x: float,
    y: float,
    w: float,
    h: float,
    fill: Color,
    border: Color | None,
    bw: float,
    text: str,
    fs: int,
    text_col: Color,
    *,
    anchor_x: str = TextAnchor.CENTER,
    anchor_y: str = TextAnchor.MIDDLE,
    tx: float | None = None,
    ty: float | None = None,
) -> None:
    backend.draw_rect(x, y, w, h, fill, border_color=border, border_width=bw)
    backend.draw_text(
        x + w / 2.0 if tx is None else tx,
        y + h / 2.0 if ty is None else ty,
        text,
        font_size=fs,
        color=text_col,
        anchor_x=anchor_x,
        anchor_y=anchor_y,
    )


@dataclass(frozen=True, slots=True)
class TextboxStyle:
    """Visual styling for :class:`DialogueBox` (cinematic bottom scrim)."""

    box_fill: Color = _CINEMATIC_BOX_FILL
    box_border: Color = _CINEMATIC_TOP_BORDER
    box_border_width: float = 0.0
    gradient_top: Color | None = _CINEMATIC_GRADIENT_TOP
    gradient_mid: Color | None = _CINEMATIC_GRADIENT_MID
    gradient_bottom: Color | None = _CINEMATIC_GRADIENT_BOT
    fade_height: float = 55.0

    nameplate_fill: Color = _TRANSPARENT
    nameplate_border: Color = _TRANSPARENT
    nameplate_text: Color = _CINEMATIC_SPEAKER_COLOR
    nameplate_font_size: int = 15
    show_nameplate_box: bool = False

    text_color: Color = _CINEMATIC_DIALOGUE_TEXT
    text_font_size: int = 15
    text_padding: float = 56.0

    arrow_color: Color = _CINEMATIC_ARROW_COLOR
    arrow_font_size: int = 14
    arrow_symbol: str = "▾"

    min_height: float = 160.0
    height_ratio: float = 0.28
    margin_ratio: float = 0.0
    min_margin: float = 0.0
    bottom_gap: float = 0.0
    nameplate_overlap: float = 0.0

    def box_height(self, viewport_height: float) -> float:
        """Return the textbox height for a viewport of *viewport_height* pixels."""
        return float(max(self.min_height, int(viewport_height * self.height_ratio)))


@dataclass(frozen=True, slots=True)
class DialogueBoxLayout:
    """Computed geometry for one frame of :class:`DialogueBox`."""

    box: tuple[float, float, float, float]
    nameplate: tuple[float, float, float, float] | None
    show_arrow: bool

    def contains(self, x: float, y: float) -> bool:
        """Return *True* if the point falls inside the textbox rectangle."""
        bx, by, bw, bh = self.box
        return bx <= x <= bx + bw and by <= y <= by + bh


class ViewportBox:
    """Mixin providing viewport dimensions, optional bounds, and content_rect."""

    def __init__(self, width: int = 1280, height: int = 720) -> None:
        self.viewport_width = width
        self.viewport_height = height
        self._bounds: Rect | None = None

    def set_viewport(self, width: int, height: int, *, bounds: Rect | None = None) -> None:
        """Update the viewport the component lays itself out against."""
        self.viewport_width = width
        self.viewport_height = height
        self._bounds = bounds

    def _content_rect(self) -> Rect:
        return (
            self._bounds
            if self._bounds is not None
            else Rect(0.0, 0.0, float(self.viewport_width), float(self.viewport_height))
        )


# Backwards-compatible private alias for existing importers.
_ViewportBox = ViewportBox


class DialogueBox(ViewportBox):
    """Bottom-docked dialogue textbox with a speaker nameplate and advance cue."""

    def __init__(
        self, width: int = 1280, height: int = 720, *, style: TextboxStyle | None = None
    ) -> None:
        super().__init__(width, height)
        self.style = style if style is not None else TextboxStyle()
        self.speaker: str | None = None
        self.text: str = ""
        self.emotion: str | None = None
        self.side_image: str | None = None
        self.show_advance_arrow: bool = True
        self.is_read: bool = False
        self.visible_chars: int | float | None = None
        self.speaker_color: Color | None = None
        self.anim_time: float = 0.0
        self._cached_text: str | None = None
        self._cached_formatted: Any = None
        self._cached_seg_spans: list[tuple[int, int, Any]] = []
        self._cached_has_rich_metrics: bool = False

    def _get_parsed_text(self) -> tuple[Any, list[tuple[int, int, Any]], bool]:
        if self.text != self._cached_text:
            formatted = parse_text_tags(self.text)
            seg_spans: list[tuple[int, int, Any]] = []
            cur_pos = 0
            has_rich_metrics = False
            for seg in formatted.segments:
                seg_spans.append((cur_pos, cur_pos + len(seg.text), seg))
                cur_pos += len(seg.text)
                if not has_rich_metrics and (seg.bold or seg.italic or seg.size_mult != 1.0):
                    has_rich_metrics = True
            self._cached_text = self.text
            self._cached_formatted = formatted
            self._cached_seg_spans = seg_spans
            self._cached_has_rich_metrics = has_rich_metrics
        return self._cached_formatted, self._cached_seg_spans, self._cached_has_rich_metrics

    def set_content(
        self,
        speaker: str | None,
        text: str,
        emotion: str | None = None,
        side_image: str | None = None,
        *,
        visible_chars: float | None = None,
        speaker_color: Color | None = None,
    ) -> None:
        """Set the speaker name, dialogue text, emotion tag, optional side image and speaker color."""
        self.speaker = speaker
        self.text = text
        self.emotion = emotion
        self.side_image = side_image
        self.visible_chars = visible_chars
        self.speaker_color = speaker_color

    def clear(self) -> None:
        """Reset to an empty, undrawn state."""
        self.speaker = self.emotion = self.side_image = self.visible_chars = self.speaker_color = (
            None
        )
        self.text = ""
        self.show_advance_arrow = True

    def layout(self) -> DialogueBoxLayout:
        """Compute the textbox and nameplate rectangles for the current state."""
        rect = self._content_rect()
        s = rect.height / 720.0
        box_h = self.style.box_height(rect.height)
        box_y = rect.y + rect.height - box_h - self.style.bottom_gap * s
        return DialogueBoxLayout(
            box=(rect.x, box_y, rect.width, box_h),
            nameplate=None,
            show_arrow=self.show_advance_arrow and bool(self.text),
        )

    def draw(self, backend: UIDrawBackend) -> None:
        """Render the textbox through *backend*."""
        if not self.text:
            return
        style = self.style
        rect = self._content_rect()
        s = rect.height / 720.0
        vh = max(1, round(rect.height))
        layout = self.layout()
        box_x, box_y, box_w, box_h = layout.box

        if style.gradient_top is not None and style.gradient_mid is not None:
            mid_col = style.gradient_mid
            fade_h = min(getattr(style, "fade_height", 55.0) * s, box_h * 0.45)
            backend.draw_gradient_rect(box_x, box_y, box_w, fade_h, style.gradient_top, mid_col)
            backend.draw_gradient_rect(
                box_x,
                box_y + fade_h,
                box_w,
                box_h - fade_h,
                mid_col,
                style.gradient_bottom or mid_col,
            )
        else:
            backend.draw_rect(
                box_x,
                box_y,
                box_w,
                box_h,
                style.box_fill,
                border_color=style.box_border if style.box_border_width > 0 else None,
                border_width=style.box_border_width,
            )

        if style.box_border_width > 0 and style.box_border.a > 0:
            backend.draw_rect(box_x, box_y, box_w, style.box_border_width, style.box_border)

        pad = style.text_padding * s
        text_start_x = box_x + pad
        text_max_w = box_w - pad * 2 - (40.0 * s if layout.show_arrow else 0.0)
        if self.side_image:
            img_pad = 10.0 * s
            img_gap = 15.0 * s
            img_size = box_h - img_pad * 2
            backend.draw_image(
                self.side_image, box_x + img_pad, box_y + img_pad, img_size, img_size
            )
            text_start_x += img_size + img_gap
            text_max_w -= img_size + img_gap

        content_y = box_y + getattr(style, "fade_height", 55.0) * s + 6.0 * s
        speaker_offset_y = 0.0
        if self.speaker:
            nameplate_fs = scale_font_size(style.nameplate_font_size, vh)
            backend.draw_text(
                text_start_x,
                content_y,
                self.speaker,
                font_size=nameplate_fs,
                color=self.speaker_color or style.nameplate_text,
            )
            speaker_offset_y = float(nameplate_fs) + 12.0 * s
        dialogue_start_y = content_y + speaker_offset_y

        formatted, seg_spans, has_rich_metrics = self._get_parsed_text()
        if not formatted.plain_text:
            return

        text_fs = scale_font_size(style.text_font_size, vh)
        line_height = text_fs * 1.35
        lines = (
            wrap_formatted_text(formatted, text_max_w, backend.measure_text, font_size=text_fs)
            if has_rich_metrics
            else get_wrapped_lines(
                formatted.plain_text, text_max_w, backend.measure_text, font_size=text_fs
            )
        )
        visible_limit = (
            max(0, int(self.visible_chars))
            if self.visible_chars is not None
            else len(formatted.plain_text)
        )
        is_fully_revealed = self.visible_chars is None or int(self.visible_chars) >= len(
            formatted.plain_text
        )

        for i, (_, line_start, line_end) in enumerate(lines):
            if line_start >= visible_limit:
                break
            visible_line_end = min(line_end, visible_limit)
            x_cursor = text_start_x
            line_y = dialogue_start_y + i * line_height
            cache_text = is_fully_revealed or (visible_line_end == line_end)
            for seg_start, seg_end, seg in seg_spans:
                o_start, o_end = max(line_start, seg_start), min(visible_line_end, seg_end)
                if o_start < o_end:
                    piece = seg.text[o_start - seg_start : o_end - seg_start]
                    seg_fs = max(1, round(text_fs * seg.size_mult))
                    backend.draw_text(
                        x_cursor,
                        line_y,
                        piece,
                        font_size=seg_fs,
                        color=seg.color if seg.color is not None else style.text_color,
                        bold=seg.bold,
                        italic=seg.italic,
                        cache=cache_text,
                    )
                    x_cursor += measure_text_advance(
                        piece,
                        backend.measure_text,
                        font_size=seg_fs,
                        bold=seg.bold,
                        italic=seg.italic,
                        cache=True,
                    )

        if layout.show_arrow and is_fully_revealed:
            bob = math.sin(self.anim_time * 5.0) * 3.0 * s if self.anim_time > 0.0 else 0.0
            backend.draw_text(
                box_x + box_w - pad,
                box_y + box_h - 25.0 * s + bob,
                getattr(style, "arrow_symbol", "▼"),
                font_size=scale_font_size(style.arrow_font_size, vh),
                color=_CINEMATIC_SPEAKER_COLOR if self.is_read else style.arrow_color,
                anchor_x=TextAnchor.RIGHT,
            )


@dataclass(frozen=True, slots=True)
class ChoiceMenuStyle:
    """Visual styling for :class:`ChoiceMenu`."""

    button_fill: Color = _CINEMATIC_CHOICE_FILL
    button_border: Color = _CINEMATIC_CHOICE_BORDER
    button_border_width: float = 1.0
    button_hover_fill: Color = _CINEMATIC_CHOICE_HOVER_FILL
    button_hover_border: Color = _CINEMATIC_CHOICE_HOVER_BORDER
    accent_bar_color: Color = _CINEMATIC_CHOICE_ACCENT

    button_width: int = 640
    button_width_ratio: float = 0.65
    button_height: float = 44.0
    spacing: float = 12.0
    text_color: Color = _CINEMATIC_CHOICE_TEXT
    disabled_text_color: Color = _CINEMATIC_MUTED_TEXT_COLOR
    disabled_button_fill: Color = _CINEMATIC_CHOICE_DISABLED_FILL
    disabled_button_border: Color = _CINEMATIC_CHOICE_DISABLED_BORDER
    roll_forward_fill: Color = _CINEMATIC_CHOICE_HOVER_FILL
    roll_forward_border: Color = _CINEMATIC_CHOICE_ACCENT
    roll_forward_text_color: Color = _CINEMATIC_SPEAKER_COLOR
    lock_symbol: str = "[Locked] "
    text_font_size: int = 14
    text_padding: float = 24.0
    show_numbering: bool = False

    def button_width_for(self, viewport_width: float) -> float:
        """Return the button width for a viewport of *viewport_width* pixels."""
        return float(min(self.button_width, int(viewport_width * self.button_width_ratio)))


class ChoiceMenu(ViewportBox):
    """Vertically stacked, centre-aligned branch-selection buttons."""

    def __init__(
        self, width: int = 1280, height: int = 720, *, style: ChoiceMenuStyle | None = None
    ) -> None:
        super().__init__(width, height)
        self.style = style if style is not None else ChoiceMenuStyle()
        self.options: tuple[ChoiceOption, ...] = ()
        self.selected_index: int | None = None
        self.locked: bool = False
        self.roll_forward_index: int | None = None

    def set_options(
        self,
        options: Sequence[ChoiceOption] | None,
        *,
        locked: bool = False,
        roll_forward_index: int | None = None,
    ) -> None:
        """Set the active options; *None* or an empty sequence clears the menu."""
        new_options = tuple(options) if options else ()
        if new_options != self.options:
            self.options = new_options
            self.selected_index = None
        elif self.selected_index is not None and not (0 <= self.selected_index < len(self.options)):
            self.selected_index = None
        self.locked = bool(locked)
        self.roll_forward_index = roll_forward_index

    def clear(self) -> None:
        """Remove all options."""
        self.options = ()
        self.selected_index = None
        self.locked = False
        self.roll_forward_index = None

    def layout(self) -> tuple[tuple[float, float, float, float], ...]:
        """Compute one ``(x, y, w, h)`` rectangle per option, top to bottom."""
        if not self.options:
            return ()
        s = self.style
        rect = self._content_rect()
        scale = rect.height / 720.0
        btn_w = float(min(int(s.button_width * scale), int(rect.width * s.button_width_ratio)))
        btn_h, spacing = s.button_height * scale, s.spacing * scale
        total_h = len(self.options) * btn_h + (len(self.options) - 1) * spacing
        start_x = rect.x + (rect.width - btn_w) / 2.0
        start_y = rect.y + (rect.height - total_h) / 2.0
        return tuple(
            (start_x, start_y + i * (btn_h + spacing), btn_w, btn_h)
            for i in range(len(self.options))
        )

    def hit_test(self, x: float, y: float) -> int | None:
        """Return the index of the enabled, unlocked option under the point, or *None*."""
        if self.locked:
            return None
        for index, (bx, by, bw, bh) in enumerate(self.layout()):
            if bx <= x <= bx + bw and by <= y <= by + bh:
                return index if self.options[index].enabled else None
        return None

    def draw(self, backend: UIDrawBackend) -> None:
        """Render every option button through *backend*."""
        if not self.options:
            return
        style = self.style
        rect = self._content_rect()
        scale = rect.height / 720.0
        fs = scale_font_size(style.text_font_size, max(1, round(rect.height)))
        pad = style.text_padding * scale
        accent_w = max(2.0, 3.0 * scale)
        for index, (bx, by, bw, bh) in enumerate(self.layout()):
            opt = self.options[index]
            is_enabled = opt.enabled and not self.locked
            is_roll_forward = self.roll_forward_index == index
            is_selected = (self.selected_index == index) and is_enabled
            show_accent = is_selected or is_roll_forward

            if self.locked:
                if is_roll_forward:
                    fill_col = style.roll_forward_fill
                    border_col = style.roll_forward_border
                    text_col = style.roll_forward_text_color
                else:
                    fill_col = style.disabled_button_fill
                    border_col = style.disabled_button_border
                    text_col = style.disabled_text_color
            elif not opt.enabled:
                fill_col = style.disabled_button_fill
                border_col = style.disabled_button_border
                text_col = style.disabled_text_color
            elif is_selected or is_roll_forward:
                fill_col = style.button_hover_fill
                border_col = style.roll_forward_border if is_roll_forward else style.button_hover_border
                text_col = style.text_color
            else:
                fill_col = style.button_fill
                border_col = style.button_border
                text_col = style.text_color

            backend.draw_rect(
                bx,
                by,
                bw,
                bh,
                fill_col,
                border_color=border_col,
                border_width=style.button_border_width,
            )
            if show_accent:
                backend.draw_rect(bx, by, accent_w, bh, style.accent_bar_color)

            prefix = f"[{index + 1}]  " if style.show_numbering else ""
            lock_prefix = style.lock_symbol if not opt.enabled else ""
            backend.draw_text(
                bx + pad,
                by + bh / 2.0,
                f"{prefix}{lock_prefix}{opt.text}",
                font_size=fs,
                color=text_col,
                anchor_y=TextAnchor.MIDDLE,
            )


class EndNotice(ViewportBox):
    """Bottom banner announcing that the story has concluded."""

    DEFAULT_MESSAGE = "Story Concluded — Click or Press Enter to Return to Title"

    def __init__(
        self,
        width: int = 1280,
        height: int = 720,
        *,
        message: str | None = None,
        banner_height: float = 40.0,
        bottom_gap: float = 30.0,
        banner_fill: Color | None = None,
        text_color: Color | None = None,
        font_size: int = 16,
    ) -> None:
        super().__init__(width, height)
        self.message = message or self.DEFAULT_MESSAGE
        self.banner_height = banner_height
        self.bottom_gap = bottom_gap
        self.banner_fill = banner_fill if banner_fill is not None else _END_BANNER_FILL
        self.text_color = text_color if text_color is not None else _END_TEXT
        self.font_size = font_size

    def layout(self) -> tuple[float, float, float, float]:
        """Return the banner ``(x, y, w, h)`` rectangle."""
        rect = self._content_rect()
        s = rect.height / 720.0
        bh = self.banner_height * s
        return (
            rect.x,
            rect.y + rect.height - bh - self.bottom_gap * s,
            rect.width,
            bh,
        )

    def draw(self, backend: UIDrawBackend) -> None:
        """Render the end-of-story banner through *backend*."""
        bx, by, bw, bh = self.layout()
        vh = max(1, round(self._content_rect().height))
        _draw_panel(
            backend,
            bx,
            by,
            bw,
            bh,
            self.banner_fill,
            None,
            0.0,
            self.message,
            scale_font_size(self.font_size, vh),
            self.text_color,
        )


class QuickMenu(ViewportBox):
    """Bottom quick-access toolbar (Log, Skip, Auto, Save, Load, Q.Save, Q.Load, Prefs, Menu)."""

    ACTIONS = (
        ("log", "Log"),
        ("skip", "Skip"),
        ("auto", "Auto"),
        ("save", "Save"),
        ("load", "Load"),
        ("quicksave", "Q.Save"),
        ("quickload", "Q.Load"),
        ("prefs", "Prefs"),
        ("menu", "Menu"),
    )

    def __init__(self, viewport_width: int = 1280, viewport_height: int = 720) -> None:
        super().__init__(viewport_width, viewport_height)
        self.hovered_action: str | None = None
        self.is_read: bool = False

    def layout(self) -> list[tuple[str, str, float, float, float, float]]:
        """Return list of (action_id, label, x, y, width, height) items."""
        rect = self._content_rect()
        s = rect.height / 720.0
        item_w, item_h, gap = 60.0 * s, 22.0 * s, 8.0 * s
        total_w = len(self.ACTIONS) * item_w + (len(self.ACTIONS) - 1) * gap
        start_x = rect.x + rect.width - max(20.0 * s, rect.width * 0.05) - total_w
        y = rect.y + rect.height - item_h - 6.0 * s
        return [
            (act_id, label, start_x + i * (item_w + gap), y, item_w, item_h)
            for i, (act_id, label) in enumerate(self.ACTIONS)
        ]

    def hit_test(self, x: float, y: float) -> str | None:
        """Return action_id under (x, y) coordinates or None."""
        for act_id, _, bx, by, bw, bh in self.layout():
            if bx <= x <= bx + bw and by <= y <= by + bh:
                return act_id
        return None

    def draw(self, backend: UIDrawBackend) -> None:
        """Render quick action buttons cleanly without harsh boxes."""
        text_col = Color(0.68, 0.72, 0.78, 0.65)
        hover_col = Color(0.95, 0.96, 0.98, 1.0)
        hover_pill = Color(1.0, 1.0, 1.0, 0.08)
        read_skip_col = Color(0.95, 0.86, 0.62, 0.85)
        fs = scale_font_size(11, max(1, round(self._content_rect().height)))

        for act_id, label, bx, by, bw, bh in self.layout():
            if self.hovered_action == act_id:
                backend.draw_rect(bx, by, bw, bh, hover_pill)
                col = hover_col
            else:
                col = read_skip_col if (act_id == "skip" and self.is_read) else text_col
            backend.draw_text(
                bx + bw / 2.0,
                by + bh / 2.0,
                label,
                font_size=fs,
                color=col,
                anchor_x=TextAnchor.CENTER,
                anchor_y=TextAnchor.MIDDLE,
            )


@dataclass
class UIOverlay:
    """Container that owns the front-end UI components and draws them in order."""

    width: int = 1280
    height: int = 720
    dialogue_style: TextboxStyle | None = None
    choice_style: ChoiceMenuStyle | None = None
    toast_text: str | None = None
    toast_timer: float = 0.0
    dialogue_box: DialogueBox = field(init=False)
    choice_menu: ChoiceMenu = field(init=False)
    end_notice: EndNotice = field(init=False)
    quick_menu: QuickMenu = field(init=False)
    _is_finished: bool = field(init=False, default=False)
    # Last draw's show_quick_menu; defaults to visible so sync-only callers
    # (which never draw) keep the pre-C7 hit-test behaviour.
    _quick_menu_visible: bool = field(init=False, default=True)
    _bounds: Rect | None = field(init=False, default=None)
    _anim_time: float = field(init=False, default=0.0)
    _last_dialogue_sync: tuple[Any, ...] | None = field(init=False, default=None, repr=False)
    _last_choice_prompt: Any = field(init=False, default=_UNSET, repr=False)

    def __post_init__(self) -> None:
        """Initialize child UI components using current dimensions."""
        self.dialogue_box = DialogueBox(self.width, self.height, style=self.dialogue_style)
        self.choice_menu = ChoiceMenu(self.width, self.height, style=self.choice_style)
        self.end_notice = EndNotice(self.width, self.height)
        self.quick_menu = QuickMenu(self.width, self.height)

    def set_viewport(self, width: int, height: int, *, bounds: Rect | None = None) -> None:
        """Resize every child component."""
        self.width, self.height = width, height
        self._bounds = bounds
        for comp in (self.dialogue_box, self.choice_menu, self.end_notice, self.quick_menu):
            comp.set_viewport(width, height, bounds=bounds)

    def _content_rect(self) -> Rect:
        return (
            self._bounds
            if self._bounds is not None
            else Rect(0.0, 0.0, float(self.width), float(self.height))
        )

    def show_toast(self, text: str, duration: float = 2.0) -> None:
        """Display a transient toast message (e.g. quicksave/quickload confirmation)."""
        self.toast_text, self.toast_timer = text, float(duration)

    def update_toast(self, dt: float) -> None:
        """Decrement the toast timer and clear the message when it expires."""
        self._anim_time += max(0.0, float(dt))
        self.dialogue_box.anim_time = self._anim_time
        if self.toast_text is not None and self.toast_timer > 0.0:
            self.toast_timer -= float(dt)
            if self.toast_timer <= 0.0:
                self.toast_text, self.toast_timer = None, 0.0

    def sync(
        self, ui_state: UIState, choice_prompt: Any | None = None, *, is_read: bool = False
    ) -> None:
        """Mirror narrative state onto the child components."""
        speaker_color = getattr(ui_state, "speaker_color", None)
        is_finished = bool(getattr(ui_state, "is_finished", False))
        has_choice = choice_prompt is not None
        sync_sig = (
            ui_state.speaker,
            ui_state.text,
            ui_state.emotion,
            ui_state.side_image,
            ui_state.visible_chars,
            speaker_color,
            is_finished,
            has_choice,
            is_read,
        )
        if sync_sig != self._last_dialogue_sync:
            self._is_finished = is_finished
            box = self.dialogue_box
            box.is_read = self.quick_menu.is_read = is_read
            if (
                ui_state.text != box.text
                or ui_state.speaker != box.speaker
                or ui_state.emotion != box.emotion
                or ui_state.side_image != box.side_image
                or ui_state.visible_chars != box.visible_chars
                or speaker_color != box.speaker_color
            ):
                box.set_content(
                    ui_state.speaker,
                    ui_state.text,
                    ui_state.emotion,
                    side_image=ui_state.side_image,
                    visible_chars=ui_state.visible_chars,
                    speaker_color=speaker_color,
                )
            if ui_state.visible_chars is None or not ui_state.text:
                is_revealed = True
            else:
                plain_len = len(box._get_parsed_text()[0].plain_text)
                is_revealed = int(ui_state.visible_chars) >= plain_len
            box.show_advance_arrow = (not has_choice) and is_revealed
            self._last_dialogue_sync = sync_sig

        if choice_prompt is None:
            if self.choice_menu.options or self.choice_menu.locked or self.choice_menu.roll_forward_index is not None:
                self.choice_menu.clear()
            self._last_choice_prompt = None
        elif choice_prompt is not self._last_choice_prompt:
            opts = choice_prompt.options
            opts_tuple = opts if isinstance(opts, tuple) else tuple(opts)
            locked = bool(getattr(choice_prompt, "locked", False))
            rf_index = getattr(choice_prompt, "roll_forward_index", None)
            if (
                opts_tuple != self.choice_menu.options
                or locked != self.choice_menu.locked
                or rf_index != self.choice_menu.roll_forward_index
            ):
                self.choice_menu.set_options(
                    opts_tuple, locked=locked, roll_forward_index=rf_index
                )
            self._last_choice_prompt = choice_prompt

    def draw(
        self,
        backend: UIDrawBackend,
        ui_state: UIState,
        choice_prompt: Any | None = None,
        *,
        is_finished: bool | None = None,
        show_quick_menu: bool = False,
        status_badge: str | None = None,
        is_read: bool = False,
        choice_timeout_ratio: float | None = None,
        text_input_prompt: str | None = None,
        text_input_value: str = "",
        debug_lines: Sequence[str] | None = None,
        auto_progress: float | None = None,
    ) -> None:
        """Draw the dialogue box, choice menu, quick menu, status badge, and end notice."""
        self.sync(ui_state, choice_prompt, is_read=is_read)
        finished = ui_state.is_finished if is_finished is None else is_finished
        self._is_finished = bool(finished)
        # Gate quick-menu hit-testing on what the last draw actually showed.
        self._quick_menu_visible = bool(show_quick_menu)

        if not finished and self.dialogue_box.text:
            self.dialogue_box.draw(backend)
            if show_quick_menu and not self.choice_menu.options:
                self.quick_menu.draw(backend)

        rect = self._content_rect()
        s = rect.height / 720.0
        vh = max(1, round(rect.height))

        if self.choice_menu.options:
            self.choice_menu.draw(backend)
            if choice_timeout_ratio is not None:
                bar_w = min(rect.width * 0.45, 520.0 * s)
                bx, by = rect.x + (rect.width - bar_w) / 2.0, rect.y + rect.height * 0.22
                ratio = max(0.0, min(1.0, choice_timeout_ratio))
                backend.draw_rect(bx, by, bar_w, 8.0 * s, Color.from_bytes(20, 24, 34, 210))
                backend.draw_rect(bx, by, bar_w * ratio, 8.0 * s, Color.from_bytes(235, 175, 70, 240))

        if text_input_prompt is not None:
            box_w, box_h = min(rect.width * 0.6, 560.0 * s), 150.0 * s
            bx, by = rect.x + (rect.width - box_w) / 2.0, rect.y + (rect.height - box_h) / 2.0
            fs18 = scale_font_size(18, vh)
            _draw_panel(
                backend,
                bx,
                by,
                box_w,
                box_h,
                Color.from_bytes(20, 24, 34, 242),
                Color.from_bytes(110, 168, 255, 255),
                2.0,
                text_input_prompt,
                fs18,
                Color.from_bytes(235, 240, 248, 255),
                anchor_y=TextAnchor.TOP,
                ty=by + 24.0 * s,
            )
            _draw_panel(
                backend,
                bx + 24.0 * s,
                by + 76.0 * s,
                box_w - 48.0 * s,
                40.0 * s,
                Color.from_bytes(12, 15, 22, 255),
                Color.from_bytes(80, 120, 190, 255),
                1.5,
                f"{text_input_value}_",
                fs18,
                Color.from_bytes(255, 255, 255, 255),
                anchor_x=TextAnchor.LEFT,
                tx=bx + 36.0 * s,
            )

        if status_badge and not finished:
            badge_w, badge_h = 84.0 * s, 26.0 * s
            bx, by = rect.x + rect.width - badge_w - 20.0 * s, rect.y + 20.0 * s
            _draw_panel(
                backend,
                bx,
                by,
                badge_w,
                badge_h,
                Color(0.06, 0.08, 0.11, 0.80),
                Color(1.0, 1.0, 1.0, 0.12),
                1.0,
                status_badge,
                scale_font_size(12, vh),
                Color(0.92, 0.93, 0.95, 0.95),
            )
            if status_badge == "AUTO >" and auto_progress is not None:
                prog = max(0.0, min(1.0, float(auto_progress)))
                bar_h = max(2.0, 2.5 * s)
                backend.draw_rect(
                    bx, by + badge_h - bar_h, badge_w * prog, bar_h, _CINEMATIC_SPEAKER_COLOR
                )

        if self.toast_text:
            tw = min(rect.width - 40.0 * s, 520.0 * s)
            th = 34.0 * s
            _draw_panel(
                backend,
                rect.x + (rect.width - tw) / 2.0,
                rect.y + rect.height - 74.0 * s,
                tw,
                th,
                Color(0.05, 0.07, 0.10, 0.85),
                Color(1.0, 1.0, 1.0, 0.15),
                1.0,
                self.toast_text,
                scale_font_size(14, vh),
                Color(0.95, 0.96, 0.98, 1.0),
            )

        if finished:
            self.end_notice.draw(backend)

        if debug_lines:
            dfs = scale_font_size(12, vh)
            line_h = float(dfs) * 1.35
            hud_w = min(rect.width - 24.0 * s, 380.0 * s)
            hud_h = len(debug_lines) * line_h + 14.0 * s
            hx, hy = rect.x + 12.0 * s, rect.y + 12.0 * s
            backend.draw_rect(
                hx,
                hy,
                hud_w,
                hud_h,
                Color(0.03, 0.04, 0.06, 0.82),
                border_color=Color(0.95, 0.86, 0.62, 0.45),
                border_width=1.0,
            )
            for idx, line in enumerate(debug_lines):
                backend.draw_text(
                    hx + 10.0 * s,
                    hy + 7.0 * s + idx * line_h,
                    line,
                    font_size=dfs,
                    color=Color(0.92, 0.95, 0.98, 1.0),
                )

    def hit_test_choice(self, x: float, y: float) -> int | None:
        return self.choice_menu.hit_test(x, y)

    def hit_test_quick_action(self, x: float, y: float) -> str | None:
        return (
            None
            if (
                self._is_finished
                or self.choice_menu.options
                or not self.dialogue_box.text
                or not self._quick_menu_visible
            )
            else self.quick_menu.hit_test(x, y)
        )

    def get_selected_choice(self) -> int | None:
        return self.choice_menu.selected_index

    def set_selected_choice(self, index: int | None) -> None:
        self.choice_menu.selected_index = index

    def set_choice_options(self, options: Any) -> None:
        self._last_choice_prompt = _UNSET
        self.choice_menu.set_options(options)

    def set_dialogue_visible_chars(
        self, visible_chars: int | None = None, *, show_arrow: bool = True
    ) -> None:
        self._last_dialogue_sync = None
        self.dialogue_box.visible_chars, self.dialogue_box.show_advance_arrow = (
            visible_chars,
            show_arrow,
        )

    def complete_dialogue_reveal(self, *, show_arrow: bool = True) -> None:
        self.set_dialogue_visible_chars(None, show_arrow=show_arrow)

    def get_hovered_quick_action(self) -> str | None:
        return self.quick_menu.hovered_action

    def set_hovered_quick_action(self, action: str | None) -> None:
        self.quick_menu.hovered_action = action
