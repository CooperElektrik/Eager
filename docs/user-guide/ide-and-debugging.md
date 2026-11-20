# IDE & Debugging Workflow

Eager ships with a Language Server Protocol (LSP 3.17+) server (`eager-script-lsp`) and a VS Code extension (`editors/vscode/`) for a fast authoring and debugging loop.

---

## VS Code Extension

The extension in `editors/vscode/` provides:

- **Syntax highlighting** for `.es` files.
- **Real-time diagnostics** powered by `eager-script-lsp` (broken jumps, duplicate labels, unreachable scenes).
- **Play from Here (Warp & Play)** CodeLens (`eager.warpAndPlay`) to launch the player directly at any scene.
- **Show Scene References** (`eager.showReferences`) to find all jumps/choices targeting a scene.

Configurable extension settings:

- `eager.server.path`: Custom path/command for `eager-script-lsp` (defaults to `uv run eager-script-lsp`).
- `eager.player.backend`: `pyglet` (default) or `null`.

---

## CLI Debugging & Verification Tools

### Validate Syntax, Reachability & Assets

Check your screenplay syntax, broken scene jumps, and referenced assets:

```bash
uv run eager check my_story --assets
```

### Headless Verification

Run all choice paths or simulate a headless playthrough in CI:

```bash
uv run eager test-run my_story/main.es --all-paths
uv run eager run my_story/main.es --backend null --max-steps 50 --choice 0
```
