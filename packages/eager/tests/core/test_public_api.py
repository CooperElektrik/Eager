"""Contract tests verifying __all__ exports across public eager and LSP modules."""

from __future__ import annotations

import importlib
import importlib.util

import pytest

_PUBLIC_MODULES: tuple[str, ...] = (
    "eager",
    "eager.core.assets",
    "eager.core.audio",
    "eager.core.events",
    "eager.core.hooks",
    "eager.core.layout",
    "eager.core.saves",
    "eager.core.state",
    "eager.core.storage",
    "eager.core.text",
    "eager.core.types",
    "eager.script",
    "eager.script.assets",
    "eager.script.ast",
    "eager.script.expr",
    "eager.script.graph",
    "eager.script.includes",
    "eager.script.ir",
    "eager.script.lexer",
    "eager.script.parser",
    "eager.script.tokens",
    "eager.script.validator",
    "eager.vm",
    "eager.vm.runtime",
    "eager.vm.store",
    "eager.stage",
    "eager.stage.compositor",
    "eager.stage.controllers",
    "eager.stage.director",
    "eager.ui",
    "eager.ui.components",
    "eager.ui.layout",
    "eager.ui.screens",
    "eager.ui.theme",
    "eager.session",
    "eager.session.input_router",
    "eager.session.pacing",
    "eager.session.saves",
    "eager.backends",
    "eager.backends.audio",
    "eager.backends.renderers",
    "eager.backends.renderers.null",
    "eager.backends.types",
    "eager.cli",
    "eager_script_lsp",
    "eager_script_lsp.cli",
    "eager_script_lsp.features",
    "eager_script_lsp.server",
    "eager_script_lsp.workspace",
)

_OPTIONAL_GUI_EXPORTS: dict[str, set[str]] = {
    "eager.ui": {"PygletPlayer"},
    "eager.backends": {"PygletAssetResolver", "PygletAudioBackend", "PygletRenderer"},
    "eager.backends.audio": {"PygletAudioBackend"},
    "eager.backends.renderers": {"PygletAssetResolver", "PygletRenderer"},
}

_GUI_MODULES: tuple[str, ...] = (
    "eager.backends.audio.pyglet",
    "eager.backends.renderers.pyglet",
    "eager.ui.pyglet_player",
)


@pytest.mark.parametrize("mod_name", _PUBLIC_MODULES)
def test_public_module_all_exports_are_importable(mod_name: str) -> None:
    mod = importlib.import_module(mod_name)
    exported = getattr(mod, "__all__", None)
    assert isinstance(exported, (list, tuple)), f"{mod_name} must define __all__"
    assert len(exported) == len(set(exported)), f"{mod_name}.__all__ contains duplicates"
    has_pyglet = importlib.util.find_spec("pyglet") is not None
    optional_gui = _OPTIONAL_GUI_EXPORTS.get(mod_name, set())
    for symbol in exported:
        if not has_pyglet and symbol in optional_gui:
            with pytest.raises(ImportError, match="Pyglet is not installed"):
                getattr(mod, symbol)
            continue
        assert hasattr(mod, symbol), f"{mod_name}.__all__ exports missing symbol {symbol!r}"


@pytest.mark.parametrize("mod_name", _GUI_MODULES)
def test_optional_gui_module_all_exports_are_importable(mod_name: str) -> None:
    if importlib.util.find_spec("pyglet") is None:
        pytest.skip("pyglet not installed")
    mod = importlib.import_module(mod_name)
    exported = getattr(mod, "__all__", None)
    assert isinstance(exported, (list, tuple)), f"{mod_name} must define __all__"
    for symbol in exported:
        assert hasattr(mod, symbol), f"{mod_name}.__all__ exports missing symbol {symbol!r}"
