"""Unit tests for the composable UI layout tree and data-driven ThemeSpec."""

from __future__ import annotations

from typing import Any, cast

from eager.core.types import Color, Rect
from eager.ui.layout import (
    ButtonNode,
    EdgeInsets,
    GridBox,
    HBox,
    HistoryEntryNode,
    ImageNode,
    LabelNode,
    Padding,
    Panel,
    SaveSlotNode,
    ScrollContainer,
    SliderNode,
    Spacer,
    Stack,
    VBox,
    reconcile_subtree,
)
from eager.ui.screens import GameMenuScreen, TitleScreen
from eager.ui.theme import ThemeSpec


class _MockBackend:
    def __init__(self) -> None:
        self.rects: list[tuple[float, float, float, float]] = []
        self.texts: list[str] = []

    def draw_rect(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        color: Color,
        *,
        border_color: Color | None = None,
        border_width: float = 1.0,
    ) -> None:
        self.rects.append((x, y, width, height))

    def draw_text(
        self,
        x: float,
        y: float,
        text: str,
        *,
        font_size: int = 16,
        color: Color | None = None,
        bold: bool = False,
        anchor_x: str = "left",
        anchor_y: str = "top",
    ) -> None:
        self.texts.append(text)

    def draw_image(self, *args: Any, **kwargs: Any) -> None:
        pass

    def measure_text(self, text: str, *, font_size: int = 14, **_kw: Any) -> tuple[float, float]:
        return (len(text) * float(font_size) * 0.5, float(font_size))


def test_theme_spec_from_dict() -> None:
    theme = ThemeSpec.from_dict(
        {
            "accent_color": "#ff8800",
            "title_font_size": 42,
            "gap": 16,
        }
    )
    assert theme.accent_color == Color.from_hex("#ff8800")
    assert theme.title_font_size == 42
    assert theme.gap == 16.0


def test_vbox_and_hbox_layout() -> None:
    a = ButtonNode("A", width=100.0, height=40.0)
    b = ButtonNode("B", width=100.0, flex=1.0)
    vbox = VBox([a, b], gap=10.0, align="center")
    vbox.layout(Rect(0.0, 0.0, 200.0, 150.0))

    assert a.rect == Rect(50.0, 0.0, 100.0, 40.0)
    assert b.rect == Rect(50.0, 50.0, 100.0, 100.0)

    c = LabelNode("L", width=60.0, height=20.0)
    d = ButtonNode("R", flex=1.0, height=20.0)
    hbox = HBox([c, d], gap=10.0, align="center")
    hbox.layout(Rect(0.0, 0.0, 200.0, 40.0))
    assert c.rect == Rect(0.0, 10.0, 60.0, 20.0)
    assert d.rect == Rect(70.0, 10.0, 130.0, 20.0)


def test_gridbox_padding_panel_and_scroll() -> None:
    grid = GridBox(
        [ButtonNode(f"B{i}", height=30.0) for i in range(4)],
        columns=2,
        gap_x=10.0,
        gap_y=10.0,
        row_height=30.0,
    )
    padded = Padding(grid, EdgeInsets.all(10.0))
    panel = Panel(padded)
    panel.layout(Rect(0.0, 0.0, 230.0, 100.0))
    assert grid.children[0].rect == Rect(10.0, 10.0, 100.0, 30.0)
    assert grid.children[3].rect == Rect(120.0, 50.0, 100.0, 30.0)

    clicked: list[str] = []
    btn = ButtonNode("Click", action=lambda: clicked.append("ok"), width=100.0, height=40.0)
    scroll = ScrollContainer(VBox([ButtonNode(f"X{i}", height=50.0) for i in range(5)] + [btn], gap=0.0))
    scroll.layout(Rect(0.0, 0.0, 200.0, 100.0))
    assert scroll.max_scroll == 190.0
    assert scroll.handle_scroll(-2.0) is True
    assert scroll.scroll_offset == 80.0

    backend = _MockBackend()
    panel.draw(cast("Any", backend))
    scroll.draw(cast("Any", backend))
    assert len(backend.rects) > 0
    assert len(scroll.iter_focusable()) == 6


def test_screens_use_vbox_root_node() -> None:
    title = TitleScreen("My Game")
    assert title.root_node is not None
    assert len(title.buttons) == 5
    assert title.buttons[0].rect.y < title.buttons[1].rect.y

    menu = GameMenuScreen()
    assert menu.root_node is not None
    assert len(menu.buttons) == 7


def test_slider_stack_image_spacer_and_scaled_theme() -> None:
    theme = ThemeSpec(font_size=16, title_font_size=36, header_font_size=28, small_font_size=14)
    scaled = theme.scaled(1080.0)
    assert scaled.font_size == 24
    assert scaled.title_font_size == 54
    assert scaled.header_font_size == 42
    assert scaled.small_font_size == 21

    vals: list[float] = []
    slider = SliderNode(0.25, on_change=vals.append, width=100.0, height=20.0)
    stack = Stack(
        [
            ImageNode("bg_test"),
            VBox([Spacer(), slider, Spacer()]),
            SaveSlotNode("Slot 1\n2026-01-01 00:00", width=100.0, height=40.0),
            HistoryEntryNode(speaker="Alice", emotion="happy", text="Hello!"),
        ],
        align="center",
    )
    stack.layout(Rect(0.0, 0.0, 400.0, 200.0))
    assert slider.handle_key("right") is True
    assert vals[-1] > 0.25
    backend = _MockBackend()
    stack.draw(cast("Any", backend), scaled)
    assert "Slot 1" in backend.texts
    assert "Alice (happy)" in backend.texts


def test_reconcile_equal_subtree_refreshes_deep_callbacks() -> None:
    """I1: equal-subtree reconcile must refresh callbacks >=2 levels deep."""
    old_calls: list[str] = []
    old_slider_vals: list[float] = []
    new_calls: list[str] = []
    new_slider_vals: list[float] = []

    def build(action: Any, on_change: Any) -> VBox:
        # Button/slider sit 3 levels below the root (VBox > VBox > Padding > leaf).
        return VBox(
            [
                VBox(
                    [
                        Padding(
                            ButtonNode("Deep", action=action, width=100.0, height=40.0),
                            EdgeInsets.all(4.0),
                        ),
                        SliderNode(0.5, on_change=on_change, width=100.0, height=20.0),
                    ]
                ),
                LabelNode("Static", width=100.0, height=20.0),
            ]
        )

    old_tree = build(lambda: old_calls.append("old"), old_slider_vals.append)
    new_tree = build(lambda: new_calls.append("new"), new_slider_vals.append)
    assert old_tree == new_tree  # callbacks are not part of equality attrs

    result = reconcile_subtree(old_tree, new_tree)
    assert result is old_tree

    deep_layout = result.children[0]
    assert isinstance(deep_layout, VBox)
    padding = deep_layout.children[0]
    assert isinstance(padding, Padding)
    deep_button = padding.child
    assert isinstance(deep_button, ButtonNode)
    deep_slider = deep_layout.children[1]
    assert isinstance(deep_slider, SliderNode)
    new_padding = new_tree.children[0].children[0]  # type: ignore[attr-defined]
    assert isinstance(new_padding, Padding)
    new_slider = new_tree.children[0].children[1]  # type: ignore[attr-defined]
    assert isinstance(new_slider, SliderNode)
    new_button = new_padding.child
    assert isinstance(new_button, ButtonNode)
    assert deep_button.action is new_button.action
    assert deep_slider.on_change is new_slider.on_change

    # Invoke through the refreshed callbacks directly (rects are unlaid-out here).
    assert deep_button.action is not None
    deep_button.action()
    assert new_calls == ["new"]
    assert old_calls == []
    deep_slider.handle_key("right")
    assert new_slider_vals and new_slider_vals[-1] > 0.5
    assert old_slider_vals == []
