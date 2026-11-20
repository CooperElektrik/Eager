# Eager

A modern, high-performance Python engine and tooling ecosystem for visual novels.


## Packages

| Package | Import Path | Role & Description |
|---|---|---|
| [`eager`](packages/eager/) | `eager` | Unified visual novel engine: `eager.core`, `eager.script`, `eager.vm`, `eager.stage`, `eager.ui`, `eager.session`, `eager.backends`, and `eager.cli`. |
| [`eager-script-lsp`](packages/eager-script-lsp/) | `eager_script_lsp` | Language Server Protocol (LSP 3.17+) server. |


## Quickstart

### Workspace Setup

```bash
git clone https://github.com/CooperElektrik/Eager.git
cd Eager

# Sync workspace dependencies using uv
uv sync
```

### Play the Demo

```bash
# Launch graphical player (defaults to Pyglet OpenGL renderer)
uv run eager run examples/demo_story.es

# Run headlessly with the null backend
uv run eager run examples/demo_story.es --backend null --max-steps 50
```

For full authoring documentation, see the **User Guide** in `docs/user-guide/` (or run `uv run mkdocs serve`).

### Screenplay Tooling

```bash
# Validate screenplay syntax, reachability, and assets
uv run eager check examples/demo_story.es --assets

# Simulate a headless playthrough across all choice paths
uv run eager test-run examples/demo_story.es --all-paths

# Headless batch diagnostic check via language server
uv run eager-script-lsp --check examples/demo_story.es
```

---

## Development & Verification

All commands are run using `uv run` from the monorepo root:

```bash
# Run full monorepo test suite
uv run pytest packages/ -q --tb=short -x

# Run code linter
uv run ruff check packages/

# Run type checker across all packages
(cd packages/eager && uvx basedpyright)
(cd packages/eager-script-lsp && uvx basedpyright)

# Verify architectural layer boundaries
uv run lint-imports

# Build documentation site
uv run mkdocs build
```

## License

MIT.