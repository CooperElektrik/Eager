"""Tests for the ``.es.ir.json`` cache loader wired in ``eager.script.ir``."""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path
from typing import Any

from eager.script.graph import SceneGraph, to_graph
from eager.script.includes import load_graph_with_cache, parse_file
from eager.script.ir import CondJump, EmitHook, PromptChoice, try_load_cached_graph

REPO_ROOT = Path(__file__).resolve().parents[4]
BUILD_EXPORT_PATH = REPO_ROOT / "packaging" / "build_export.py"

_SCRIPT = """\
@character alice "Alice" color=#ff0000
@default seen_intro = 0
## Start --- start
~ bg castle with cut
Alice: Hello world.
$ seen_intro = 1
@if seen_intro == 1
    Narrator: Seen it.
@else
    Narrator: Not seen.
@end
? Go to end (end)
? Look around
    Narrator: Inline look.
## End --- end
Narrator: Bye.
"""


def _load_module_from_path(name: str, path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _write_script(tmp_path: Path) -> Path:
    script = tmp_path / "main.es"
    script.write_text(_SCRIPT, encoding="utf-8")
    return script


def _compile_cache(script: Path) -> Path:
    build_export = _load_module_from_path("eager_build_export_ir_cache_test", BUILD_EXPORT_PATH)
    return build_export.compile_script_ir_cache(script)


def _assert_graphs_match(loaded: SceneGraph, expected: SceneGraph) -> None:
    assert loaded.entry == expected.entry
    assert set(loaded.nodes) == set(expected.nodes)
    for node_id, expected_node in expected.nodes.items():
        loaded_node = loaded.nodes[node_id]
        assert loaded_node.id == expected_node.id
        assert loaded_node.display_name == expected_node.display_name
        assert loaded_node.line_number == expected_node.line_number
        assert loaded_node.speakers == expected_node.speakers
        assert loaded_node.hooks == expected_node.hooks
        assert loaded_node.is_anonymous == expected_node.is_anonymous
        assert loaded_node.instructions == expected_node.instructions
    assert loaded.edges == expected.edges
    assert loaded.characters == expected.characters
    assert loaded.defaults == expected.defaults
    assert loaded.preamble == expected.preamble


def test_try_load_cached_graph_round_trip(tmp_path: Path) -> None:
    script = _write_script(tmp_path)
    cache_path = _compile_cache(script)
    assert cache_path == script.resolve().with_name("main.es.ir.json")
    assert cache_path.is_file()

    expected = to_graph(parse_file(script))
    # Guard against a vacuous script: the round-trip must exercise hooks,
    # conditionals, choices (targeted + inline/anonymous) and edges.
    all_instructions = [ins for node in expected.nodes.values() for ins in node.instructions]
    assert any(isinstance(ins, EmitHook) for ins in all_instructions)
    assert any(isinstance(ins, CondJump) for ins in all_instructions)
    assert any(
        isinstance(ins, PromptChoice)
        and any(option.target == "end" for option in ins.options)
        for ins in all_instructions
    )
    assert any(node.is_anonymous for node in expected.nodes.values())
    assert expected.edges

    loaded = try_load_cached_graph(script)
    assert loaded is not None
    _assert_graphs_match(loaded, expected)


def test_load_graph_with_cache_prefers_valid_cache(tmp_path: Path) -> None:
    script = _write_script(tmp_path)
    _compile_cache(script)

    loaded = load_graph_with_cache(script)
    _assert_graphs_match(loaded, to_graph(parse_file(script)))


def test_corrupt_script_after_caching_returns_none(tmp_path: Path) -> None:
    script = _write_script(tmp_path)
    _compile_cache(script)

    script.write_text(_SCRIPT + "Narrator: Changed after caching.\n", encoding="utf-8")

    assert try_load_cached_graph(script) is None
    # The fallback helper still loads the (changed) script by parsing.
    fallback = load_graph_with_cache(script)
    texts = [
        getattr(ins, "text", None)
        for node in fallback.nodes.values()
        for ins in node.instructions
    ]
    assert "Changed after caching." in texts


def test_tampered_format_version_returns_none(tmp_path: Path) -> None:
    script = _write_script(tmp_path)
    cache_path = _compile_cache(script)

    payload = json.loads(cache_path.read_text(encoding="utf-8"))
    payload["format_version"] = 2
    cache_path.write_text(json.dumps(payload), encoding="utf-8")

    assert try_load_cached_graph(script) is None


def test_unknown_instruction_op_returns_none(tmp_path: Path) -> None:
    script = _write_script(tmp_path)
    cache_path = _compile_cache(script)

    payload: dict[str, Any] = json.loads(cache_path.read_text(encoding="utf-8"))
    payload["nodes"]["start"]["instructions"][0]["op"] = "NoSuchInstruction"
    cache_path.write_text(json.dumps(payload), encoding="utf-8")

    assert try_load_cached_graph(script) is None


def test_missing_cache_returns_none_and_fallback_parses(tmp_path: Path) -> None:
    script = _write_script(tmp_path)

    assert try_load_cached_graph(script) is None
    _assert_graphs_match(load_graph_with_cache(script), to_graph(parse_file(script)))


def test_missing_script_file_returns_none_without_raising(tmp_path: Path) -> None:
    missing = tmp_path / "nope.es"

    assert try_load_cached_graph(missing) is None

    # Even with a cache file beside it, a missing script must not raise.
    (tmp_path / "nope.es.ir.json").write_text("{}", encoding="utf-8")
    assert try_load_cached_graph(missing) is None
