# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `textDocument/codeLens` (`compute_code_lenses`) emitting "▶ Play from here" lenses wired to `eager.warpAndPlay`.
- `textDocument/rename` (`compute_rename`) for cross-file symbol renaming.
- `textDocument/codeAction` (`compute_code_actions`) QuickFix scaffolding missing scenes for `E_UNDEFINED_LABEL` diagnostics.
- `textDocument/formatting` (`compute_formatting`) normalizing indentation, trailing whitespace, and line endings.

## [0.10.0] - 2026-12-15

### Added

- Pull diagnostics: `supports_pull_diagnostics()`/`textDocument/diagnostic` with inter-file dependencies and workspace-diagnostic refresh (`workspace_diagnostic_refresh` when the client supports it); the debounced push (`text_document_publish_diagnostics`) path is retained as fallback with URI-generation guards.
- Schema-driven completions: `compute_completions()` resolves engine-hook keyword arguments from `HOOK_SCHEMA` (`eager.core.hooks`), covering asset kinds (including `video`), positions, transitions, easings, scene ids, and variables for hooks such as `camera`, `video`, `unlock`, and `crossfade_bgm`, plus the `@input` directive.
- Incremental workspace indexing: `WorkspaceIndex.update_document(..., rebuild_graphs=False)` on didChange, closed documents demoted to lean `DocumentSummary` entries, reverse-reference maps (`dependent_uris_for_labels`/`variables`/`assets`) so invalidation returns only affected URIs, and incremental asset invalidation (`AssetIndex.invalidate_asset_files()` via `AssetCatalog.invalidate_paths()`, no directory rescan for ordinary file events).
- `--asset-dir` CLI flag (relative paths resolve against the workspace root), threaded through `create_server(asset_dir=...)` into `WorkspaceIndex` and preserved across re-initialization.

### Changed

- Request handlers now run on a thread pool (`@server.thread()`) with cooperative cancellation (`EagerLanguageServerProtocol`, `raise_if_cancelled()` → `JsonRpcRequestCancelled`) instead of blocking the server loop.
- Pinned `pygls>=2.1,<3` and `lsprotocol==2025.0.0`; the package ships `py.typed`.

### Removed

- Removed features dropped during consolidation and not present in the current server (the 0.4.0/0.5.0 entries describing them are historical): project-wide rename refactoring, code actions/quick fixes, inlay hints (`compute_inlay_hints()`), the color picker/decorator provider, call hierarchy (`prepare_call_hierarchy`), and "Warp & Play" code lenses. `features.py` currently exposes only `compute_hover`, `compute_definition`, `compute_references`, `compute_document_symbols`, `compute_workspace_symbols`, `compute_diagnostics`, `compute_completions`, `compute_semantic_tokens`, `compute_folding_ranges`, and `compute_document_links`. (The VS Code `eager.warpAndPlay` command and the `eager play --warp` CLI remain; only the LSP code-lens provider is gone.)
- Removed the `--tcp`/`--ws`/`--host`/`--port` transports and the `--check` batch mode: the server is stdio-only (`--stdio`/`--version`/`--asset-dir`, `start_io()`); use the `eager` CLI (`check`/`test-run`) for headless batch validation.

## [0.9.0] - 2026-11-09

### Changed

- Added explicit parameter typing for `EagerLanguageServer.__init__`.

## [0.8.0] - 2026-11-05

### Added

- Added `normalize_uri()` and exported it in `eager_script_lsp.workspace`.
- Added URI normalization fallback in `WorkspaceIndex.get_document()` to ensure robust document lookup regardless of Windows drive letter casing differences (`file:///c:/` vs `file:///C:/`).
- Integrated enriched AST spans:
  - Updated `ScriptDocument` to consume enriched AST 0-based `start_col` and `end_col` node spans for precision hover, definition, and range calculations.
- Integrated native `@include` directive:
  - Added native `@include` resolution into document symbol indexing, cross-document reference resolution, and document links.

### Fixed

- Standardized LSP navigation and refactoring tests (`test_navigation.py`, `test_refactor.py`) on Windows to resolve short 8.3 paths and match normalized document URIs.

## [0.7.0] - 2026-10-30

### Added

- Context-aware autocompletion: identifier-aware filtering for scene targets (`> s`).
- Hover documentation for character tokens in engine hooks and parameter/return type docstrings for built-in functions.
- Recognized and masked `@include` directives in `ScriptDocument`, wiring definition navigation and document links.
- Dotted persistent variables: full support for `persistent.<var>` in expressions, hover tooltips, and completions.
- Choice inline spans scanning and recursive inline choice AST lookup.
- Anonymous scene resolution and prefix variants for append (`+`) and fresh-box (`=`) dialogue tags.
- Dynamic beat occurrence computation across document edits.
- CLI capabilities: `--version` flag and `.es` file extension check.
- Expanded test suite covering syntax recovery, diagnostics clearing on file close, and multi-file projects.
- Sealed all 14 submodules with explicit ASCII-sorted `__all__` lists.
- Complete Google-style docstring coverage across all 14 submodules for automated MkDocs API reference generation.

### Fixed

- Preserved leading whitespace during AST error recovery in nested choice blocks.
- Filtered out `persistent.*` variables from preamble `@default` declaration quick fixes.
- Fixed identifier completion shadowing bug in `completion.py`.
- Standardized test naming to 1:1 submodule mirroring (`test_cli.py`, `test_completion.py`, `test_document.py`, `test_edge_cases.py`, `test_hover.py`, `test_lenses.py`, `test_navigation.py`, `test_refactor.py`, `test_tokens.py`, `test_workspace.py`) and modernized to native pytest.

## [0.5.0] - 2026-10-24

### Added

- Inlay hints for character display names on speaker tokens in `compute_inlay_hints()` when a speaker identifier has a declared character display name (e.g. `a: Hello` -> `a ("Alice"): Hello`).

### Changed

- Dynamically resolve package version via `importlib.metadata.version` in `EagerLanguageServer` with fallback to `0.4.0`.
- Deterministically sort discovered screenplay files in `WorkspaceIndex` and prioritize the project's configured `entry_script` from `game.toml`, while excluding `dist` and `build` directories.

### Fixed

- Color literal normalization in `compute_document_colors()`: removed redundant second division by 255.0, restoring proper RGB color preview channels.

### Security

- Ignored external symlinks and paths resolving outside the workspace directory during script discovery in `WorkspaceIndex`.

## [0.4.0] - 2026-10-22

### Added

- Initial release of `eager-script-lsp`: full-featured Language Server Protocol (LSP 3.17+) server for Eager-Script (`.es`) screenplays.
- **Resilient Scanner & AST Indexing**: Fault-tolerant incremental document parsing with exact source token spans (`ScriptDocument`) and cross-document workspace indexing (`WorkspaceIndex`).
- **Real-Time Diagnostics**: Screenplay syntax checks, broken jump/call target detection, unreferenced scene warnings, asset availability validation, and i18n translation key consistency.
- **Context-Aware Completion**: Auto-completion for scene labels, character identifiers, emotion sprites discovered from assets, engine hook directives and keyword arguments, variables, and inline text tags.
- **Rich Hover Previews**: Markdown documentation and metadata previews for scenes, character sheets, asset paths, engine hooks, built-in functions, and localization catalogs.
- **Navigation**: Definition provider, reference search, document symbol outline, workspace-wide symbol search, and narrative call hierarchy (incoming/outgoing calls and jumps).
- **Refactoring & Code Actions**: Project-wide rename refactoring across screenplay files, quick fixes to scaffold missing scene targets, and quick fixes to assign explicit beat IDs.
- **Semantic Highlighting & Lenses**: Semantic tokens provider, color picker/decorator provider for `{color=...}` tags, inlay hints for character display names, and "Warp & Play" code lenses.
- **CLI & Transport**: Standalone `eager-script-lsp` binary and `eager lsp` CLI integration supporting stdio, TCP socket, WebSocket, and a headless `--check` batch validator.

[Unreleased]: https://github.com/CooperElektrik/Eager/compare/v0.10.0...HEAD
[0.10.0]: https://github.com/CooperElektrik/Eager/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/CooperElektrik/Eager/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/CooperElektrik/Eager/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/CooperElektrik/Eager/compare/v0.5.0...v0.7.0
[0.5.0]: https://github.com/CooperElektrik/Eager/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/CooperElektrik/Eager/releases/tag/v0.4.0
