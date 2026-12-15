# Stability, Deprecation & Migration Guide

## Public API Contract

Eager adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

- **Public surface:** Symbols listed in each public module's `__all__` under `eager.<layer>.<module>` and `eager_script_lsp.*` constitute the supported public API.
- **Direct submodule imports:** Import primitives directly from their canonical submodule (for example `from eager.core.events import DialogueEvent`, `from eager.session import GameSession`). Underscore-prefixed names (`_...`) are internal and may change without notice.
- **Architectural boundaries:** Leaf packages `eager.core` and `eager.script` remain dependency-free, and `eager.vm` / `eager.session` remain runnable headlessly via `NullRenderer` and `NullAudioBackend`.
- **Deprecation policy:** Deprecated symbols, CLI flags, or schema fields emit a `DeprecationWarning` (or CLI/validator warning) for at least one minor release before removal.

---

## Migrating from `0.9.0` to `0.10.0+`

### 1. Package & Import Consolidation

`eager-core`, `eager-script`, `eager-runtime`, and `eager-graphics` were consolidated into the single `eager` package (`packages/eager`):

| Legacy import (`0.9.0` and earlier) | Current import (`0.10.0+`) |
|---|---|
| `eager_core.*` | `eager.core.*` |
| `eager_script.*` | `eager.script.*` |
| `eager_runtime.session` | `eager.session` |
| `eager_runtime.vm` | `eager.vm.runtime` |
| `eager_graphics.stage` | `eager.stage` |
| `eager_graphics.ui` | `eager.ui` |

Several `eager.core` submodules were also consolidated:

- `dispatcher` / `input` → `eager.core.events`
- `persistent` / `preferences` / `unlocks` / `i18n` → `eager.core.storage`
- `backlog` / `ui_state` → `eager.core.state`
- `characters` / `exceptions` → `eager.core.types`
- `easing` / `timeline` → `eager.core.layout`

### 2. Removed Legacy Subsystems

- **Render/audio backends:** The `pil` renderer (`PILPlayer`) and `miniaudio` / `TerminalPlayer` backends were removed; use `pyglet` (windowed) or `null` (headless).
- **UI screens:** Immediate-mode widgets (`Button`, `Label`, `Slider`, `WidgetAdapter`) were replaced by the composable `UINode` flexbox layout tree and `ThemeSpec` in `eager.ui.screens`, `eager.ui.layout`, and `eager.ui.theme`.
- **LSP transport:** `eager-script-lsp` runs over `--stdio` only (`--tcp`, `--ws`, `--check`, and `eager lsp` were removed; use `eager check` and `eager test-run` for batch validation).

### 3. Saves, PRNG & IR Cache

- **Save schema:** `SaveData.CURRENT_VERSION` is `3`. Existing `v1` and `v2` save files migrate automatically on load via `SaveMigrationRegistry`.
- **VM PRNG:** `StoryVM` now uses `PCG32` instead of `random.Random`. Legacy Mersenne Twister `rng_state` lists in old saves are warned and skipped cleanly on load.
- **Native save paths:** `get_default_save_dir()` uses `%LOCALAPPDATA%\eager\<slug>` on Windows, `~/Library/Application Support/eager/<slug>` on macOS, and `~/.local/share/eager/<slug>` on Linux/POSIX (overridable via `XDG_DATA_HOME` on all platforms).

---

## Documentation Toolchain Maintenance

The documentation site is built with `mkdocs` + `mkdocs-material`. Because `mkdocs-material` reaches end-of-life in May 2027, migrating `mkdocs.yml` to its maintained successor ([Zensical](https://zensical.org/docs/compatibility/mkdocs/migration/)) is tracked as a pre-EOL maintenance task.
