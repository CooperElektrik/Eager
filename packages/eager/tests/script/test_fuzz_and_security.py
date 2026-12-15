"""Deterministic fuzz, property, and security containment tests."""

from __future__ import annotations

import os
import random
from pathlib import Path

import pytest

from eager.core.assets import AssetCatalog
from eager.core.saves import SaveManager
from eager.core.storage import safe_resolve
from eager.core.types import AssetSecurityError
from eager.script.expr import ExprError, compile_expr
from eager.script.graph import to_graph
from eager.script.includes import IncludeError, discover_includes, parse_file
from eager.script.ir import CondJump, LocalJump
from eager.script.lexer import ScreenplayLexer
from eager.script.parser import parse


def test_fuzz_lexer_and_recovery_parser_never_crash() -> None:
    rng = random.Random(2026)
    alphabet = "abcXYZ0123 \t\n\r#:~>-?/()[]{}\"'=@$\\日本語é\x00\x07"
    lexer = ScreenplayLexer()

    for _ in range(200):
        length = rng.randint(0, 120)
        text = "".join(rng.choice(alphabet) for _ in range(length))
        tokens = lexer.lex(text)
        assert isinstance(tokens, list)
        items = parse(text, recovery=True)
        assert isinstance(items, list)


def test_fuzz_and_security_compile_expr_rejects_unsafe_payloads() -> None:
    rng = random.Random(2026)
    chars = "a1 +*-/()[]{}:.=<>!_'\""
    for _ in range(100):
        expr_src = "".join(rng.choice(chars) for _ in range(rng.randint(1, 30)))
        try:
            compiled = compile_expr(expr_src)
            # If it happens to be valid syntax, evaluating with empty context must not crash
            try:
                compiled.evaluate({})
            except ExprError:
                pass
        except ExprError:
            pass

    unsafe_payloads = (
        "__import__('os').system('echo hi')",
        "().__class__.__bases__[0].__subclasses__()",
        "(lambda: 1)()",
        "[x for x in range(10)]",
        "(a := 1)",
        "eval('1')",
        "exec('x=1')",
        "open('/etc/passwd')",
        "globals()",
    )
    for payload in unsafe_payloads:
        with pytest.raises(ExprError):
            compile_expr(payload)


def test_fuzz_compile_scene_ir_jump_targets_in_bounds() -> None:
    script = """\
@default x = 1
## Start --- start
@if x == 1
    Alice: Branch one.
    ? Choice A (next)
    ? Choice B
        Bob: Inline choice.
@elif x == 2
    Alice: Branch two.
@else
    Alice: Fallback.
@end
> next

## Next --- next
Narrator: End.
"""
    graph = to_graph(parse(script))
    for node in graph.nodes.values():
        instrs = node.instructions
        for instr in instrs:
            if isinstance(instr, (LocalJump, CondJump)):
                assert 0 <= instr.target_index <= len(instrs)


def test_security_include_traversal_and_asset_symlink_containment(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    outside = tmp_path / "secret.es"
    outside.write_text("## Secret --- secret\nNarrator: Leak.\n", encoding="utf-8")

    # Relative traversal in @include is rejected
    entry = proj / "main.es"
    entry.write_text('## Start --- start\n@include "../secret.es"\n', encoding="utf-8")
    with pytest.raises(IncludeError, match="Path traversal detected"):
        parse_file(entry)

    # Symlink escaping root_dir is also rejected/ignored
    sym_es = proj / "link.es"
    try:
        os.symlink(outside, sym_es)
    except OSError:
        pytest.skip("symlinks not supported in this environment")
    entry.write_text('## Start --- start\n@include "link.es"\n', encoding="utf-8")
    with pytest.raises(IncludeError, match="Path traversal detected"):
        parse_file(entry)
    with pytest.raises(IncludeError, match="Path traversal detected"):
        discover_includes(entry, missing_ok=True)

    # Asset symlink escaping assets root is not indexed, and safe_resolve blocks traversal
    assets = proj / "assets"
    assets.mkdir()
    outside_img = tmp_path / "outside.png"
    outside_img.write_bytes(b"PNG")
    sym_img = assets / "escape.png"
    os.symlink(outside_img, sym_img)
    catalog = AssetCatalog(assets)
    catalog.scan()
    with pytest.raises(ValueError, match="Path traversal detected"):
        catalog.resolve_candidates(["escape.png"])
    with pytest.raises(AssetSecurityError):
        safe_resolve(assets, "../outside.png", AssetSecurityError, "asset")


def test_security_corrupt_save_recovery_creates_backup_and_returns_none(tmp_path: Path) -> None:
    mgr = SaveManager(tmp_path)
    slot = tmp_path / "slot_1.json"
    slot.write_text('{"version": 3, "truncated": ', encoding="utf-8")
    assert mgr.load_slot("slot_1") is None
    assert (tmp_path / "slot_1.json.corrupt.bak").is_file()

    slot.write_text("[1, 2, 3]", encoding="utf-8")
    assert mgr.load_slot("slot_1") is None
