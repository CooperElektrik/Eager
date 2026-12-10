# Eager-Script-LSP

Full-featured Language Server Protocol (LSP 3.17+) server for Eager-Script (`.es`) screenplays.

`eager-script-lsp` provides deep language intelligence, resilient real-time error recovery, and interactive editing capabilities for Eager visual novel authors. It runs as a background language server over standard I/O (stdio) only. Batch checking of scripts (e.g. in CI/CD pipelines) is done with the `eager` CLI — `eager check` and `eager test-run` — not with the LSP binary.

---

## Language Server Features

### 1. Real-Time Diagnostics
- **Resilient Syntax Recovery**: Recovers from incomplete lines while strictly preserving block indentation inside nested choice structures.
- **Cross-File Link Checking**: Validates scene jump (`>`) and subroutine call (`>>`) targets across the entire workspace project graph without single-file false positives.
- **Asset Validation**: Verifies referenced images, audio tracks, and voice clips exist on disk.
- **Clean Editor Buffers**: Stale diagnostic squiggles are immediately cleared when untracked or deleted files are closed.
- **Pull Diagnostics**: Clients that advertise pull diagnostics receive them via `textDocument/diagnostic` requests (with unchanged-result reporting); other clients receive pushed `publishDiagnostics` updates.

### 2. Context-Aware Auto-Completion
- **Partial Filter Autocompletion**: Incremental typing like `> s` or `visited('s` filters matching scene symbols dynamically.
- **Character Identifiers & Emotions**: Autocompletes declared `@character` IDs and asset-discovered character emotion sprites.
- **Directives & Built-ins**: Autocompletes screenplay directives (`@if`, `@default`, etc.) and built-in DSL expression functions (`visited`, `seen`, `random`, `chance`, `min`, `max`, `abs`, `len`, `int`, `str`, `round`).

### 3. Hover Previews
- **Scene Topology**: Hover over jump/call targets to inspect incoming edges, outgoing choices, and scene line previews.
- **Character Sheets**: Hover over speaker tags or character references in engine hooks (`~ show <char>`) to view display names, colors, and asset references.
- **Expression Functions**: Hover over built-in expression functions for argument documentation and return types.

### 4. Navigation & Definition
- **Go-to-Definition**: Jump directly to scene label declarations, subroutine entry points, and character definitions.
- **Variable Mutation Navigation**: When an explicit `@default` is absent, definition lookup intelligently falls back to the first variable mutation site.
- **Find References**: Find all jump sites, call sites, and variable accesses throughout the multi-file screenplay workspace.
- **Workspace Symbols**: Search scene labels, defined characters, and variables by name across the workspace (`workspace/symbol`).
- **Document Symbols**: Per-file outline (`textDocument/documentSymbol`) listing scenes and their nested declarations for the current document.

### 5. Semantic Tokens, Folding & Document Links
- Rich semantic classification for speakers, character aliases, emotion tags, built-in functions, directives, hook commands, and dialogue formatting tags (full-document `textDocument/semanticTokens/full`).
- **Folding Ranges**: Fold scenes, `@if`/`@elif`/`@else` blocks, and choice-option bodies (`textDocument/foldingRange`).
- **Document Links**: Clickable links to `@include` targets and to asset files (backgrounds, sprites, audio, voice) referenced from hooks and spans (`textDocument/documentLink`).

---

## Installation

```bash
pip install eager-script-lsp
```

---

## Command-Line Usage

The `eager-script-lsp` binary can be run directly:

```bash
# Display version information
eager-script-lsp --version

# Run language server over Standard I/O (default, used by VS Code)
eager-script-lsp --stdio
```

`python -m eager_script_lsp` is an equivalent entry point (it accepts the same `--stdio` / `--version` flags).

Pass `--asset-dir <path>` when your assets do not live under `<workspace>/assets/` so missing-asset diagnostics resolve against the right directory (relative paths resolve against the workspace root): `eager-script-lsp --stdio --asset-dir static`. In VS Code, include it in a custom `eager.server.path` command.

The LSP binary speaks stdio only — there are no TCP/WebSocket transport options and no batch-check mode. For headless batch validation in CI/CD, use the `eager` CLI instead:

```bash
eager check story.es --assets
eager test-run story.es --all-paths
```

---

## Editor Configuration

### VS Code
Use the bundled VS Code extension in `editors/vscode`:
```bash
cd editors/vscode
npm install
npm run package
code --install-extension eager-script-*.vsix
```

### Neovim (`nvim-lspconfig`)
```lua
local lspconfig = require('lspconfig')
local configs = require('lspconfig.configs')

if not configs.eager_lsp then
  configs.eager_lsp = {
    default_config = {
      cmd = { 'eager-script-lsp', '--stdio' },
      filetypes = { 'eager', 'es' },
      root_dir = lspconfig.util.root_pattern('game.toml', '.git'),
      settings = {},
    },
  }
end
lspconfig.eager_lsp.setup({})
```

### Helix (`languages.toml`)
```toml
[[language]]
name = "eager"
scope = "source.es"
file-types = ["es"]
roots = ["game.toml"]
language-servers = [ "eager-script-lsp" ]

[language-server.eager-script-lsp]
command = "eager-script-lsp"
args = ["--stdio"]
```

---

## License

MIT
