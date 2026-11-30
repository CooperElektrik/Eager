"""Full-featured Language Server Protocol (LSP) package for Eager-Script screenplays."""

from __future__ import annotations

import importlib.metadata
import sys as _sys

try:
    __version__ = importlib.metadata.version("eager-script-lsp")
except (importlib.metadata.PackageNotFoundError, ImportError):
    __version__ = "0.9.0"

import eager_script_lsp.features as _features
import eager_script_lsp.workspace as _workspace
from eager_script_lsp.server import EagerLanguageServer, create_server
from eager_script_lsp.workspace import (
    AssetIndex,
    CharacterSymbol,
    SceneSymbol,
    ScriptDocument,
    SymbolOccurrence,
    SyntaxIssue,
    TokenSpan,
    VariableSymbol,
    WorkspaceIndex,
    path_to_uri,
    uri_to_path,
)

_sys.modules.setdefault("eager_script_lsp.document", _workspace)
for _f in ("completion", "diagnostics", "hover", "navigation", "tokens"):
    _sys.modules.setdefault(f"eager_script_lsp.features.{_f}", _features)

__all__ = [
    "AssetIndex",
    "CharacterSymbol",
    "EagerLanguageServer",
    "SceneSymbol",
    "ScriptDocument",
    "SymbolOccurrence",
    "SyntaxIssue",
    "TokenSpan",
    "VariableSymbol",
    "WorkspaceIndex",
    "__version__",
    "create_server",
    "path_to_uri",
    "uri_to_path",
]
