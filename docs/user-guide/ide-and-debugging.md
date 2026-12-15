# IDE & Debugging Workflow

Eager ships with a Language Server Protocol (LSP 3.17+) server (`eager-script-lsp`) and a VS Code extension (`editors/vscode/`) for a fast authoring and debugging loop.

The LSP server runs over standard I/O only (`eager-script-lsp --stdio`, the default). There is no TCP/WebSocket transport and no batch-check mode on the LSP binary; batch validation is done with the `eager` CLI (`eager check` / `eager test-run`, see below).

---

## VS Code Extension

The extension in `editors/vscode/` provides:

- **Syntax highlighting** for `.es` files.
- **Real-time diagnostics** powered by `eager-script-lsp` (broken jumps, duplicate labels, unreachable scenes).
- **Show Scene References** (`eager.showReferences`) to find all jumps/choices targeting a scene.
- **Restart Language Server** (`eager.restartServer`) to stop and restart the LSP client.

### Warp & Play

The `eager.warpAndPlay` command ("Play from Here (Warp & Play)") is declared in the extension manifest and launches the player at the target scene in an "Eager Player" terminal (`uv run eager play "<file>" --backend <backend> --warp "<scene>" [--watch]`). It re-reads extension configuration on each invocation (so `eager.player.backend` and `eager.player.watch` changes apply without reloading), and when invoked from the Command Palette (no arguments) it falls back to the active editor and the scene at the cursor.

- An inline **▶ Play from here** CodeLens (`textDocument/codeLens`) appears above each scene header and invokes `eager.warpAndPlay`.

### Extension settings

- `eager.server.path` (string, default `""`): Custom path/command used to launch `eager-script-lsp`; the extension appends `--stdio` to a custom command. When left empty, the default launch is `uv run --directory <workspace> eager-script-lsp --stdio`.
- `eager.player.backend` (enum `pyglet` | `null`, default `pyglet`): Render player backend passed as `--backend` to `eager play` (re-read on each `eager.warpAndPlay` invocation).
- `eager.player.watch` (boolean, default `true`): Appends `--watch` to `eager play` when enabled so edits hot-reload in the running player.

The extension also registers file-system watchers for `**/*.es`, `**/game.toml`, `**/assets/**`, and `**/locales/*.json`, synchronises them to the language server, and disposes them with the extension (`context.subscriptions`).

### Additional LSP features

Beyond diagnostics, completion, hover, and go-to-definition/references, the server also provides:

- **Workspace symbols** (`workspace/symbol`): Search scene labels, defined characters, and variables by name across the workspace.
- **Document symbols** (`textDocument/documentSymbol`): The editor's outline/Breadcrumbs view lists scenes (with their nested declarations) for the current file.
- **Folding ranges** (`textDocument/foldingRange`): Fold scenes, `@if`/`@elif`/`@else` blocks, and choice-option bodies.
- **Document links** (`textDocument/documentLink`): Clickable links for `@include` paths and asset references (backgrounds, sprites, audio, voice) that resolve to files on disk.
- **CodeLens** (`textDocument/codeLens`): Inline "▶ Play from here" action above scene headers wired to `eager.warpAndPlay`.
- **Rename** (`textDocument/rename`): Cross-file symbol renaming for scenes and variables.
- **Quick fixes** (`textDocument/codeAction`): Scaffold missing scenes for `E_UNDEFINED_LABEL` diagnostics.
- **Formatting** (`textDocument/formatting`): Normalize indentation, trailing whitespace, and trailing newlines.
- **Pull diagnostics** (`textDocument/diagnostic`): Clients that advertise pull diagnostics receive diagnostics on request (with unchanged-result reporting) instead of, or in addition to, pushed `publishDiagnostics` updates.

---

## CLI Debugging & Verification Tools

### Validate Syntax, Reachability & Assets

Check your screenplay syntax, broken scene jumps, and referenced assets:

```bash
uv run eager check my_story --assets
```

With `--assets`, every referenced asset must resolve: if no `assets/` directory resolves, the check runs against the would-be `assets/` path anyway, so referenced assets are reported **missing** (exit 1) instead of the check being silently skipped — it passes cleanly only when the script references no assets. Headless `eager run --backend null` and `eager test-run` submit `""` for `@input` prompts rather than spinning on the pending prompt; a single-path `test-run` whose story never ends exits 1.

### Headless Verification

Run all choice paths or simulate a headless playthrough in CI:

```bash
uv run eager test-run my_story/main.es --all-paths
uv run eager run my_story/main.es --backend null --max-steps 50 --choice 0
```
