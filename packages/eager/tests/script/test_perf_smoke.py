"""Performance smoke benchmarks for script compilation, save/load, and UI layout caching."""

from __future__ import annotations

import time
from pathlib import Path

from eager.core.saves import SaveManager
from eager.core.state import Checkpoint
from eager.core.types import Rect
from eager.script.graph import to_graph
from eager.script.lexer import ScreenplayLexer
from eager.script.parser import parse
from eager.ui.layout import LabelNode, VBox


def test_perf_smoke_script_pipeline_saves_and_layout_cache(tmp_path: Path) -> None:
    lines = ["@default flag = true", "## Start --- start"]
    for i in range(120):
        lines.append(f"Alice: Line {i} with [flag] interpolation.")
        if i % 10 == 0:
            lines.extend(["@if flag", f"    Bob: Branch {i}.", "@end"])
    script = "\n".join(lines) + "\n"

    t0 = time.perf_counter()
    tokens = ScreenplayLexer().lex(script)
    assert len(tokens) > 100
    graph = to_graph(parse(script))
    assert all(node.instructions for node in graph.nodes.values())
    assert (time.perf_counter() - t0) < 3.0

    mgr = SaveManager(tmp_path)
    cp = Checkpoint(
        story={"current_scene": "start", "beat_index": 0, "variables": {"flag": True}},
        visual={},
        audio={},
        ui={"text": "Line 0"},
        backlog_len=1,
    )
    t1 = time.perf_counter()
    for i in range(20):
        mgr.save_slot(f"slot_{i}", cp)
        loaded = mgr.load_slot(f"slot_{i}")
        assert loaded is not None
    assert (time.perf_counter() - t1) < 3.0

    vbox = VBox([LabelNode(f"Item {i}", height=24.0) for i in range(20)], gap=4.0)
    w, h = vbox.measure(800.0, 600.0)
    vbox.layout(Rect(0.0, 0.0, w, h))
    # Second measure without invalidation hits the cached size
    assert vbox.measure(800.0, 600.0) == (w, h)
