# eager-script-lsp

Full-featured Language Server Protocol (LSP 3.17+) server for Eager-Script (`.es`) screenplays. Provides real-time diagnostics, autocompletion, hover previews, and navigation. It runs as a stdio server only (`eager-script-lsp --stdio`); batch checking is done with the `eager` CLI (`eager check` / `eager test-run`).

## Architecture & Conventions

All primitives must be imported directly from their defining submodule. Root re-export shims are strictly forbidden:

```python
from eager_script_lsp.server import EagerLanguageServer
from eager_script_lsp.workspace import WorkspaceIndex, ScriptDocument
```

## Modules

| Module | Description |
|--------|-------------|
| [server](server.md) | Language server implementation (`EagerLanguageServer`) and pygls JSON-RPC protocol handling. |
| [workspace](workspace.md) | Workspace management (`WorkspaceIndex`, `ScriptDocument`) and multi-file cross-referencing index. |
| [features](features/index.md) | LSP feature providers (`compute_*` functions in `eager_script_lsp.features`): completion, diagnostics, hover, navigation, semantic tokens, folding ranges, and document links. |
| [cli](cli.md) | Command-line interface for the `eager-script-lsp` binary (`--stdio` / `--version` only). |

## Language Features

- [Language Features Overview](features/index.md): Real-time analysis and editor capabilities (completion, diagnostics, hover, navigation, workspace symbols, semantic tokens, folding ranges, and document links).
