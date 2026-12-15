# Eager-Script VS Code Extension

Official VS Code extension for authoring **Eager-Script (`.es`)** visual novel screenplays.

## Features

- **Real-Time Language Server (LSP)**: Backed by `eager-script-lsp` via standard I/O.
- **Diagnostics**: Syntax errors, validator errors and warnings (undefined or duplicate scene labels, unreachable scenes, unknown hooks), and missing-asset warnings for referenced files.
- **Auto-Completions**: Context-aware completions for scenes, characters, asset emotion sprites, engine hooks, and variables.
- **Go to Definition & References**: Cross-file jumps, calls, choice targets, speaker definitions, and media files.
- **Outline**: Document symbols (`textDocument/documentSymbol`) feed the editor outline/Breadcrumbs with the file's scenes and nested declarations.
- **Warp & Play**: The `Play from Here (Warp & Play)` command is wired to run the player at a scene in the editor terminal (`eager play "<file>" --backend <backend> --warp "<scene>" [--watch]`); it re-reads `eager.player.backend`/`eager.player.watch` on each invocation and falls back to the active editor/cursor scene when invoked from the Command Palette. Known limitation: the `eager play` CLI form is not yet implemented upstream, so this command currently fails in the terminal until `eager play` lands (see the IDE guide).
- **Syntax Highlighting**: Built-in TextMate grammar plus LSP semantic tokens (full-document `textDocument/semanticTokens/full`).

## Installation

### From VSIX
```bash
code --install-extension eager-script-vscode-0.10.0.vsix
```

### Development / Local Testing
1. Open this folder in VS Code (`code editors/vscode`).
2. Press `F5` to open an Extension Development Host window.
3. Open any workspace containing `.es` scripts.
