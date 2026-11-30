"""Parity and asset-indexing regression tests for eager-script-lsp."""

from __future__ import annotations

from pathlib import Path

from eager.script.expr import BUILTIN_EXPR_FUNCTION_NAMES
from eager.script.hooks import BUILTIN_HOOK_NAMES
from eager.script.tokens import _BUILTIN_FUNCS
from eager.vm.runtime import _RESERVED_COMPUTED_NAMES

from eager_script_lsp.features import BUILTIN_EXPR_FUNCS
from eager_script_lsp.features import FUNCTION_DOCS, HOOK_DOCS
from eager_script_lsp.workspace import AssetIndex


def test_asset_index_scans_flat_character_and_audio_voice(tmp_path: Path) -> None:
    """AssetIndex.scan_assets() must index characters/alice_smile.png and audio/voice/clip.ogg."""
    assets_dir = tmp_path / "assets"
    (assets_dir / "characters").mkdir(parents=True)
    (assets_dir / "characters" / "alice_smile.png").write_bytes(b"png")
    (assets_dir / "audio" / "voice").mkdir(parents=True)
    (assets_dir / "audio" / "voice" / "clip.ogg").write_bytes(b"ogg")

    idx = AssetIndex()
    idx.scan_assets(assets_dir)

    assert "alice" in idx.characters
    assert "smile" in idx.characters["alice"]
    assert "char:alice/smile" in idx.file_paths
    assert "clip" in idx.voice
    assert "audio/voice/clip.ogg" in idx.voice


def test_builtin_hook_and_expr_function_parity() -> None:
    """Hook docs and expression builtin registries must stay synchronized across layers."""
    assert set(HOOK_DOCS.keys()) == set(BUILTIN_HOOK_NAMES)

    completion_fn_names = {sig.split("(", 1)[0] for sig, _, _ in BUILTIN_EXPR_FUNCS}
    assert completion_fn_names == set(BUILTIN_EXPR_FUNCTION_NAMES)
    assert set(FUNCTION_DOCS.keys()) == set(BUILTIN_EXPR_FUNCTION_NAMES)
    assert set(_BUILTIN_FUNCS) == set(BUILTIN_EXPR_FUNCTION_NAMES)
    assert set(BUILTIN_EXPR_FUNCTION_NAMES).issubset(set(_RESERVED_COMPUTED_NAMES))
