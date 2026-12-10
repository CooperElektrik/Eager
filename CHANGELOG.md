# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Author-Facing Documentation (`docs/user-guide/`)**:
  - Added a 5-part User Guide to MkDocs (`getting-started.md`, `screenplay-syntax.md`, `staging-and-effects.md`, `project-and-distribution.md`, and `ide-and-debugging.md`) with quick-links in `docs/index.md` and `README.md`.
- **Developer Guides (`docs/guides/`)**:
  - Added the Embedding & Runtime guide (`embedding-and-runtime.md`) covering `GameSession` construction/loop, keybindings and input routing, pacing, saves, rollback, localization, screens, RNG, and embedder customization hooks.
  - Added the Conventions & Sharp Edges page (`conventions.md`) covering save paths/slots, asset resolution (extensions, oversample `@2x` priority, case/dotfile rules, runtime placeholders), enum-spelling policies, reserved names, environment variables, the validator diagnostic-code table, `check_assets` extraction rules, and `scripts/` tooling.
  - Added API stub pages for `eager.script.ir`, `eager.script.lexer`, `eager.session.saves`, `eager.stage.controllers`, `eager.ui.layout`, `eager.ui.theme`, and `eager.vm.store`, with MkDocs nav entries.

### Changed

- **Monorepo Package Consolidation (`eager` + `eager-script-lsp`)**:
  - Consolidated `eager-core`, `eager-script`, `eager-runtime`, and `eager-graphics` into a single layered package `packages/eager` (`import eager`) with pure-stdlib core dependencies and lazy optional extras (`[gui]`, `[dev]`).
  - Organized `eager` into layered subpackages (`eager.core`, `eager.script`, `eager.vm`, `eager.stage`, `eager.ui`, `eager.session`, `eager.backends`, `eager.cli`) enforced by `import-linter` DAG contracts, keeping `eager-script-lsp` as a separate package depending only on `eager.core` and `eager.script` (and removing `eager lsp` / `[lsp]` from `eager`).
  - Wired `GameSession` directly to concrete `StageDirector`, `UIOverlay`, `ScreenManager`, and `AudioMixer` (using `NullRenderer` / `NullAudioBackend` in headless mode), and replaced cross-layer private attribute pokes with explicit public APIs.
  - Unified asset path resolution in `eager.core.assets` (shared across the Pyglet asset resolver and `eager-script-lsp`'s `AssetIndex`), and moved `ProjectConfig` to `eager.script.ast` (re-exported from `eager.script`).
  - Updated `packages/eager-script-lsp`, `examples/run_demo.py`, `packaging/` (`eager.spec`, `build_export.py`, `README.md`), `docs/`, `mkdocs.yml`, and `AGENTS.md` to use `eager.*` imports.
- **Cross-Package Wiring & Cleanup**:
  - Wired engine hooks, preferences lifecycle, and screen navigation across runtime and graphics subsystems.
  - Completed cross-package wirings and removed dead/superseded symbols.
- **CI & Tooling**:
  - Expanded GitHub Actions CI (`ci.yml`) to run `lint-imports`, `basedpyright` across the two packages, and `mkdocs build`.
- **Autosave timing narrowed**: `GameSession` autosaves on scene entry, at story end, and on quit (`request_quit()`) when enabled — the 0.6.0 claim of autosaving at every narrative interaction boundary (dialogue, narration, choice, input, story end) is superseded.
- **`parse_iter` correction**: corrects the 0.7.0 "streaming AST generator" claim — `ScreenplayParser.parse_iter()` is `iter(self.parse(text))`, so the whole script is parsed (and the AST tree folded) before the first item is yielded; it is an eager iterator over a completed parse, not an incremental/streaming generator.

### Fixed

- **`GameSession(path)` now loads the sibling `game.toml`** (config overrides still win), honouring `[window]` dimensions, `[scenes]` backgrounds, and the `[game].title` save-dir slug instead of silently discarding them.
- **`EventDispatcher.run_until_pause` stops on `TextInputPromptEvent`** as well as choice/story-end events, so the documented headless loop no longer spins forever on `@input`.
- **`~ input` hook is wired in the VM**: it is intercepted before dispatch and returns the same `TextInputPromptEvent` machinery as `@input` (no stage handler). `{expr}` segments in hooks are likewise evaluated at runtime by the VM (`compile_expr` + reparse), not merely validated.
- **Headless CLI**: `run --backend null` and `test-run` submit `""` for `@input` prompts; a single-path `test-run` whose story never ends now exits 1. `check --assets` with no resolvable `assets/` dir reports references missing (passing only when none are referenced) instead of silently passing.
- **`replay_scene` validates the scene id before clearing state** (unknown id raises `StoryRuntimeError`, live state preserved); save/load/choose/rollback are refused while suspended (interim guard — suspend persistence in the save schema remains a known open limitation). `reload_script` clamps `beat_index` to `len(instructions)`.
- **`GameSession(backend="pyglet")` selects Pyglet audio** (Null fallback with a warning if initialisation fails); the renderer is adopted from the player on first `draw()` rather than created eagerly.
- **`@include` inside `@if`/`@elif`/`@else` bodies resolves** (including `discover_includes`/`iter_ast_includes`); the include sandbox root is the entry-file directory when `root_dir` is unset. Preamble `@input`/`-`/`/` statements are validator errors and raise in the VM; duplicate `@character` ids warn (`W_DUPLICATE_CHARACTER`, later wins).
- **Assets**: `~ crossfade_bgm` and `~ video` references are extracted by `check_assets` (`AssetKind.VIDEO`); plain references resolve shipped `@2x`/`@3x`/`@4x` oversample files; emotion aliases match case-insensitively. `HOOK_SCHEMA` now includes the handler-accepted `show expression=/emotion=/pos=/position=`, `move pos=/position=`, `hide_element layer=`, `pause`/`resume`/`stop channel=`, and `play_* track=` / `volume_*`/`volume_master volume=` kwargs.
- **Packaging**: `build_export` rejects `--output` overlapping `dist/eager`/`dist`/`build`/repo-root, errors on `--platform` mismatch vs the host, exits 1 when `iscc`/`dpkg-deb` is missing for a requested step, and scopes cleanup to `dist/eager` + `build` (no whole-`dist/` wipe). IR caches include `defaults`+`preamble`; `eager.spec` derives the repo root from `SPECPATH` and uses `uv run --with pyinstaller`. The Debian `.desktop` entry uses the `/usr/bin/eager-desktop` launcher (`%f` opens the file, a bare launch opens the demo), architecture is detected, version comes from `eager.__version__`, and the changelog date comes from `SOURCE_DATE_EPOCH` else a fixed epoch (deterministic).
- **VS Code extension**: the `warpAndPlay` handler is restored (re-reads config, Command Palette fallback to the active editor/cursor scene — launching still requires the missing `eager play` CLI), `eager.player.backend` is enum `[pyglet, null]` (default `pyglet`), grammar patterns were added, `'` was removed from `autoClosingPairs`, and file watchers are now in `context.subscriptions`.
- **Screens**: `ScreenManager.hide()` (back) and `close()` (terminal) were split — History rollback and Game Menu Resume use `close()`, Confirm-modal confirm uses `hide()` so Save/Load stays open — and the Achievements tab gained its pager past 12 entries.
- **Package imports / `__all__`**: `eager.script.compile_expr`/`ExprError`, `eager.backends.Frame`, `eager.ui.UIOverlay`, and `eager.stage.CharacterConfig` are importable, and `__all__` was completed in `core.events`/`types`/`assets`/`state`, `vm.runtime.PCG32`, `script.ast.ParsedRollback`, `graph.anon_scene_id`, and the parser pattern names.
- **UI Elements & Cross-Layer Wiring**:
  - Fixed `BasePlayer.handle_key_press` leaking global keymap shortcuts while `InputBox` is active, fixed `Shift+Tab` backward focus navigation, prioritized active modal screens over underlying prompts, and propagated viewport resizes to `ScreenManager.set_viewport`.
  - Fixed `Slider.handle_click` drag clamping outside track bounds and zero-width division guard, added keyboard `left`/`right` slider adjustment in `Screen.handle_key`, and preserved keyboard focus highlights across `rebuild_layout()` and `set_viewport()`.
  - Fixed `PreferencesScreen` fullscreen double-flip, Text Speed slider mapping (`20..200 cps` with far-right `Instant`), and immediate preference saving on slider changes.
  - Fixed `HistoryScreen` missing-glyph Unicode labels (`^ Up`, `v Down`, `[>]`) and prevented wrapped entries from overlapping `Back`; fixed `TitleScreen.start_game()` mid-game restart behavior and `SaveLoadScreen` capturing the Save Menu in slot thumbnails.
  - Synced `UIOverlay.hit_test_quick_action` with `UIOverlay.draw` visibility and updated `GameSession.handle_input` so left-clicking while `ui_hidden=True` unhides the UI without advancing or selecting hidden choices.
- Wired backlog, character lookup, audio, LSP, and CLI subsystems.

### Removed

- Removed legacy `packages/eager-core`, `packages/eager-script`, `packages/eager-runtime`, and `packages/eager-graphics` workspace packages (merged into `packages/eager`).
- Removed `protocols.py` (`ProviderRegistry`, `entry_points("eager.providers")`, and session/UI/screen/compositor bridging protocols) and `headless.py` (`NullStage`, `NullUI`, `NullScreenManager`).
- Removed the `pil` rendering backend (only Pyglet and Null remain); the render benchmark's `--preset` flag is now an accepted deprecated no-op.
- Removed `[theme]` `ProjectConfig` parsing (superseded): current `ProjectConfig` has no theme fields and a `[theme]` section in `game.toml` is ignored — the user guide's "no `[theme]`" statement is the source of truth.
- Removed composite/layered sprite expression support from the current renderer path (0.8.0 claim superseded): expressions such as `base+uniform+smile` are not split or layered by the Pyglet renderer; `CharacterConfig.resolve_expression()` performs a single (normalized) alias lookup, so only a single expression/alias per character element is supported.

## [0.9.0] - 2026-11-09

### Added

- **Architecture & Protocols**:
  - Introduced `ProviderRegistry` in `eager_core.protocols` allowing decoupled, dependency-injected presentation factories (stage, UI, screen manager, player, audio, and renderer) without module-level mutable globals.
  - Defined strict structural protocol contracts: `GameSessionProtocol`, `ScreenProtocol`, `StoryVMProtocol`, and `PlayerProtocol`.
  - Added `HostLifecycleListener.on_state_restored()` callback enabling reactive visual state resynchronization upon game load, rollback, or roll-forward.
- **AST Modernization**:
  - Introduced runtime-checkable `AstNode` protocol with bidirectional polymorphic serialization (`to_dict()`, `from_dict()`, `to_json()`, `from_json()`) across all 22 AST nodes.
  - Added `EdgeKind` string enum (`JUMP`, `CALL`, `CHOICE`) for typed graph transitions.
- **Runtime & Graphics Modernization**:
  - Added `AssetKind` enum (`BACKGROUND`, `CHARACTER`, `AUDIO`, `VOICE`, `IMAGE`) for typed asset reference extraction.
  - Added `registry` argument to `GameSession` and provider initialization helpers.
  - Added domain exceptions: `EagerCoreError`, `EagerScriptError`, `EagerRuntimeError`, and `EagerGraphicsError` (`RenderError`, `ScreenError`, `AssetSecurityError`).
  - Refactored `StageCompositor.save_state()` to compute settled visual state non-destructively without mutating active timeline tweens or firing transient callbacks.
  - Publicized `eager_core.text.get_wrapped_lines` and `StoryVM.apply_graph_defaults`.

### Changed

- Decoupled `AudioError`, `ColorParseError`, `StorageError`, and `I18nError` to inherit cleanly from `EagerCoreError`.
- Replaced duck typing and `hasattr`/`getattr` probing across screens, players, and session controllers with protocol-backed contracts.

## [0.8.0] - 2026-11-05

### Added

- **Graphics & Expressive Effects**:
  - Composite / layered sprite rendering across PIL and Pyglet backends with recursive expression aliasing (`base+uniform+smile`).
  - Added `eager_graphics.particles` module featuring flat-array `ParticleEmitter`, `ParticleArray`, discrete particle stamp LUTs (`ParticleStampLUT` with pre-baked quantized rotation, scale, and alpha masks), and high-throughput batch primitive `draw_particles`.
  - Added screen-space low-resolution lightmap rendering (`render_lightmap`) with multi-mode compositing (multiply / screen) for expressive atmosphere and tinted lighting.
  - Multi-threaded horizontal strip resampling for large assets in `PILRenderer` via `eager_graphics.renderers.pil._parallel` (`_RenderPool`, `resize_strips`, `affine_strips`).
  - Added `RenderPreset` enum (`QUALITY`, `PERFORMANCE`, `DEBUG`) and preset configuration in `PILRenderer`, enabling zero-cache budgets and motion bypass for debug profiling.
- **UI Screens & Lifecycle Navigation**:
  - Added in-game pause `GameMenuScreen` in `screens/builtin.py` (Resume, Save, Load, History, Preferences, Title, Quit).
  - Horizontally centered UI button stacks across `TitleScreen`, `GameMenuScreen`, and `SaveLoadScreen`.
  - Specialized `SaveSlotButton` widget displaying slot indices, dynamic thumbnails, dates, and screenplay titles.
  - Added dynamic multi-line dialogue text wrapping in `HistoryScreen` backlog viewer.
  - Added `return_to_title()` and `restart_story()` lifecycle transitions in `GameSession`.
  - Save loading clears active screen stack and immediately resumes gameplay mode.
  - Paced fast-forward skipping (`skip_mode`) in `GameSession.update()` for visible frame feedback during fast skips.
- **Screenplay Syntax, AST & Language Server (LSP)**:
  - Enriched all 22 AST node types with exact 0-based `start_col` and `end_col` columns.
  - Updated `eager-script-lsp` (`ScriptDocument`) to consume enriched AST source spans for precision hover, definition, and range calculations.
  - Added native screenplay `@include "path/to/script.es"` directive with resilient error recovery and parser block flushing.
  - Integrated `@include` directive into language server document symbol indexing, cross-document reference resolution, and document links.
  - Added `normalize_uri()` and case-insensitive URI normalization fallback in `WorkspaceIndex.get_document()` across Windows drive letter casing differences.
- **Core Architecture & Subsystems Extraction**:
  - Extracted 12 core subsystems from `eager-runtime` and `eager-graphics` into `eager-core`: storage (`saves`, `persistent`, `preferences`), narrative state (`state`, `backlog`), presentation primitives (`layout`, `lighting`, `theme`, `timeline`, `types`, `ui_state`), headless simulation (`headless`), and event/file infrastructure (`dispatcher`, `watcher`).
  - Extracted `CharacterConfig` to `eager_core.characters`, supporting character declaration styling, voice tags, side image mapping, and recursive composite expression resolution.
  - Added `PlayerHostProtocol`, `StageDirectorProtocol`, and UI presentation protocols in `eager_core.protocols` for decoupled host lifecycle communication.
  - Added multi-line text measurement helpers in `eager_core.text` (`measure_text_lines`) supporting dynamic UI layouts.
- **Runtime**:
  - Added composite character sprite path resolution and constituent layer validation in `check_assets()` and `resolve_candidate_paths()`.
  - Wired custom character expression aliases from screenplay declarations (`@character ... expr="layer1+layer2"`) into `GameSession` director initialization and hot-reloading.
  - Supported `expressions` dictionary and arbitrary expression keyword attributes in `NullStage.register_character()`.

### Changed

- **Audio Backends Reorganization**:
  - Relocated Miniaudio (`eager_graphics.audio.miniaudio`) and Pyglet (`eager_graphics.audio.pyglet`) backends from `eager_graphics.renderers` to dedicated `eager_graphics.audio` package.
- **PIL Renderer 60+ FPS Performance Optimizations**:
  - Tier-2 base scene cache (`_base_cache`) snapshotting before weather, foreground effects, and particle passes.
  - Multi-rect disjoint dirty restoration (`_cluster_dirty_boxes`) with area threshold fast early bailouts.
  - Quantized sub-pixel motion geometry tracking in `render_compositor` to maintain BILINEAR filtering during idle breathing animations without thrashing caches.
  - Continuous rotation and morphing cache-thrashing bypass directly routing transformed rendering.
  - Accelerated compositing pipeline: concurrent actor preparation, opaque 3-channel RGB background fast path decoding, direct `im.paste` without alpha blending for opaque regions, scanline C rectangle alpha blending, and vectorized gradient computations.
  - Direct canvas text rasterization avoiding intermediate surface allocations.
- **Script & Architecture Modernization**:
  - Decomposed monolithic `eager-script` `__init__.py` (1,100+ lines) into modular `ast.py`, `parser.py`, and clean re-exports.
  - Consolidated canonical engine hook definitions in `eager_script.hooks`.
  - Decoupled `PersistentData` mutations from script execution; safe batch serialization during `warp()` and save operations.
  - Eliminated pervasive `hasattr`/`getattr` duck-typing glue and legacy aliases on `GameSession`.
  - Prevented dismissing `TitleScreen` into a black void via Escape/Cancel.
  - Wired screen quit buttons directly to `player.close()` for clean host shutdown.

### Removed

- **Legacy Shims & Dead Code**:
  - Removed 16 backwards-compatible re-export shims across `eager-runtime` and `eager-graphics`, repointing internal imports directly to `eager_core.<submodule>`.
  - Removed over-engineered migration framework and legacy migration hooks in `SaveManager` and `StorySnapshot`.
  - Removed `benchmarks/pil_benchmark.py` harness and unused parser/session attributes (`_choice_indent`, `skip_timer`).

### Fixed

- **CLI**: Fixed project name parsing in `eager new` on Windows when creating projects in nested directories, avoiding malformed TOML escape errors from filesystem paths.
- **Presentation**: Used canonical font family in `PygletPlayer` FPS debug overlay, resolving missing DirectWrite font assertion failures on Windows.
- **Audio Tests**: Fixed Windows file lock and thread contention issues during audio backend cleanup and test teardown.

## [0.7.0] - 2026-10-30

### Added

- **Track R1: Syntax & AST Lowering**:
  - Added `{fast}` typewriter text reveal tag support in `eager_core.text` (`FormattedText.fast_index`, `TextReveal`). Dialogue preceding `{fast}` is revealed instantly on the initial frame while subsequent text animates at normal typewriter speed.
  - Added streaming AST generator `parse_iter` and stateful `ScreenplayParser` in `eager-script`.
  - Added `ParsedSet`, `ParsedDefault`, `ParsedCharacter`, `ParsedIf`, `ParsedElif`, `ParsedElse`, `ParsedEnd`, `ParsedCondJump`, and `ParsedLocalJump` AST node definitions.
  - Expanded boundary tests for screenplay syntax covering empty scripts, consecutive blank lines, unclosed voice/formatting tags, bare jumps/calls/hooks, and unicode integrity across CJK and emoji.
  - Added automatic flushing of unclosed `@if` blocks on script EOF in screenplay parser.
- **Track R2: Core Primitives & Safety**:
  - Established custom domain exception hierarchy in `src/eager_core/exceptions.py` defining `EagerCoreError(Exception)`, `AudioError(EagerCoreError, ValueError)`, `ColorParseError(EagerCoreError, ValueError)`, `StorageError(EagerCoreError, OSError)`, and `I18nError(EagerCoreError, ValueError)` with arbitrary forensic keyword context attributes.
  - Added `Vec2` arithmetic safety: operations on incompatible types return `NotImplemented` and division by zero raises an informative `ZeroDivisionError`.
  - Added hex syntax validation in `Color.from_hex` raising `ColorParseError`.
  - Sealed 100% of public submodules across `eager-core` (10 submodules) and `eager-script` (5 submodules) with explicit ASCII-sorted `__all__` lists.
- **Track R3: Headless Runtime & Fault-Tolerant Persistence**:
  - Stream-aware input handling in `TerminalPlayer`: caught `(EOFError, KeyboardInterrupt, OSError, ValueError)` on choice and text prompt inputs, providing graceful fallback when streams are closed or redirected.
  - Automatic forensic save backup: `SaveManager.load_slot()` detects non-dict roots, missing checkpoints, or malformed JSON payloads and automatically creates `<slot>.json.corrupt.bak` while returning `None`.
  - Resilient slot metadata handling: `SaveMetadata.from_dict()` and `SaveManager.list_slots()` gracefully skip corrupted save slots without aborting directory listing.
  - Aligned `SaveData.CURRENT_VERSION` with `SaveMetadata` v2 and added automatic fallback migration for unversioned/legacy saves.
  - Enhanced asset integrity checker (`check_assets()`): extracted character attributes and recursively descended into inline choice bodies.
  - Robust project graph loading: re-raised parse errors in `load_project_graph()` during `hot_reload`, and synchronized declared characters and default variables.
  - Live localization hot-reloading: dynamically reloaded locale catalogs and preserved translation and character styling during presentation refresh.
  - Translation fallback: added raw speaker identifier fallback when display name has no matching translation key in catalog.
  - Session navigation safety: ensured clean dialogue clearing and `is_finished` flag reset on `GameSession.warp()`.
  - Configured project directory resolution for localization catalogs and viewport dimensions.
  - Sealed all 15 submodules in `eager-runtime` with explicit ASCII-sorted `__all__` lists.
- **Track R4: Presentation & Backends Resilience**:
  - Structured audio error logging: added `logger.warning(...)` diagnostics to `PygletAudioBackend` and `MiniaudioAudioBackend` when encountering uninitialized audio devices, missing media assets, or streaming decode failures.
  - Bound `InputPromptEvent` in `StageDirector.bind()` and wired `active_input_prompt` into `UIState` and `clear_dialogue()`.
  - Preserved live timeline during `StageCompositor.save_state()`: settled stage values are snapshotted without terminating active timeline animations or screen fade overlays mid-beat.
  - Custom fade-in color: added optional `color` parameter to `StageCompositor.fade_in()` and wired parameter parsing in `StageDirector.handle_fade_in()`.
  - Pyglet screenshot export: implemented `PygletRenderer.save_frame()` screenshot capture.
  - Unified fullscreen handling: wired `InputAction.FULLSCREEN` toggling across both `PygletPlayer` and `PILPlayer`.
  - NVL mode enhancements in `UIOverlay.draw_nvl`: added inline text tag parsing, font size scaling, and tail-fit overflowing dialogue entries.
  - Renderer introspection and parity: implemented `PygletRenderer.debug_info()` / `__repr__` and PygletPlayer F3 debug overlay cycling parity with `PILPlayer`.
  - Dynamic element mapping: resolved character element IDs via character display names, and translated speakers after character name resolution.
  - State snapshotting: included `ui_state` inside `save_visual_state` snapshots.
  - Added stage composition boundary tests (`test_composition_edge_cases.py`) verifying offscreen coordinates, negative scale, rotation beyond 360°, zero opacity culling, and layer z-order sorting.
  - Sealed all 17 submodules in `eager-graphics` with explicit ASCII-sorted `__all__` lists.
- **Track R5: Language Server Protocol Intelligence**:
  - Recognized and masked `@include` directives in `ScriptDocument`, wiring definition navigation and document links.
  - Partial filter autocompletion: regex-based filtering for scene targets (e.g., `> s` or `visited('s')`), directives, and built-in functions.
  - Character documentation on hover: hovering character tokens inside engine hooks (e.g., `~ show <char>`) displays character sheets with display names, colors, and asset references.
  - Function documentation tooltips: added full parameter and return type hover docstrings for all 11 DSL expression functions.
  - Definition lookup fallback: variable definition navigation falls back to the first mutation site when an explicit `@default` declaration is absent.
  - Dotted persistent variables: full support for `persistent.<var>` in expressions, hover tooltips, and completions.
  - Choice inline spans scanning and recursive inline choice AST lookup.
  - Anonymous scene resolution and prefix variants for append (`+`) and fresh-box (`=`) dialogue tags.
  - Dynamic beat occurrence computation across document edits.
  - Preserved indentation during AST error recovery: `_recover_ast` retains leading whitespace to prevent indentation truncation inside nested choice blocks.
  - Buffer synchronization diagnostics clearing: publishing empty diagnostics when untracked or deleted files are closed.
  - CLI capabilities: added `--version` flag and validated that target files end in `.es`.
  - Sealed all 14 submodules in `eager-script-lsp` with explicit ASCII-sorted `__all__` lists.
- **Track R6: Monorepo Modernization & Testing**:
  - Authored comprehensive 58-test opaque-box E2E test suite in `packages/eager-runtime/tests/test_scenarios.py` across 4 systematic tiers (Feature Coverage, Boundary & Corner Cases, Cross-Feature Combinations, Real-World Application Scenarios) and published `TEST_READY.md`.
  - Standardized test file naming to mirror source submodules 1:1 across all packages (`test_graph.py`, `test_parser.py`, `test_runtime.py`, `test_saves.py`, `test_renderer_pyglet.py`, etc.).
  - Modernized the entire monorepo test suite to native pytest assertions, eliminating legacy `unittest.TestCase` inheritance and slow allocations.
  - Consolidated redundant and slow test suites, slashing test suite execution time to ~4.5 seconds across 833 passing tests with zero flakiness.
  - Migrated deprecated `tool.uv.dev-dependencies` to `dependency-groups.dev` in root `pyproject.toml`.
  - Synchronized `>= 0.7.0` intra-monorepo minimum version dependencies across packaging manifests (`debian/DEBIAN/control`, `windows/eager.iss`, `editors/vscode/package.json`, `editors/vscode/package-lock.json`).
- **Track R7: Documentation & Ecosystem**:
  - Complete documentation overhaul using Material for MkDocs (`mkdocs.yml`), building in ~4.7s with zero warnings.
  - 100% Google-style docstring coverage across all submodules in all 5 packages, validated by `mkdocstrings[python]` autodoc.
  - Restructured API reference documentation into dedicated per-module documentation pages under `docs/api/`.
  - Authored developer guides under `docs/guides/` covering monorepo architecture, import conventions, expression evaluation, and engine hook parsing.

### Changed

- **Track R1**: Removed dead code in `eager-script` (`VOICE_PATTERN`, `_strip_line_comment`, `_slugify`).
- **Track R2**: Removed obsolete `"Programming Language :: Python :: 3.10"` classifier across all `pyproject.toml` files, aligning with Python `>=3.11` runtime requirements.
- **Track R4**: Corrected `pyglet.py` error message to recommend `pip install 'eager-graphics[hardware]'`.
- **Track R4**: Disambiguated `ChoiceOption`: removed re-export from `ui_state.py` and consolidated canonical imports directly to `from eager_core.events import ChoiceOption`.

### Fixed

- **Track R1**: Safe expression evaluator catches and wraps all runtime arithmetic, type, and value errors (`ZeroDivisionError`, `ArithmeticError`, `TypeError`, `ValueError`) into `ExprError`.
- **Track R1**: Refactored `test_parser.py` with explicit type narrowing, resolving 922 basedpyright errors and enabling permanent removal of `ignore = ["tests/test_parser.py"]`.
- **Track R1**: Fixed `@if/@elif/@else` unreachable code and cycle false positive warnings in `SceneGraph` analysis and validator.
- **Track R3**: Fixed infinite loop bug on `InputPromptEvent` in `EventDispatcher.run_until_pause()` by adding `InputPromptEvent` to the pause boundary condition.
- **Track R3**: Fixed non-canonical direct submodule import in `cli.py:405` (`from eager_core.audio import NullAudioBackend`).
- **Track R4**: Resolved 124 basedpyright diagnostics across `packages/eager-graphics/tests/` (MockUIDrawBackend method signatures, PIL getpixel narrowing, Pyglet window fixtures).
- **Track R4**: Fixed non-canonical import in `test_director.py:5` (`from eager_core.audio import AudioMixer, NullAudioBackend`).
- **Track R5**: Suppressed single-file false positive diagnostics for subroutine returns, external scene labels, and entry point reachability in multi-file projects.
- **Track R5**: Filtered out `persistent.*` variables from preamble `@default` declaration quick fixes.

## [0.6.0] - 2026-10-24

### Added

- **Save Slot Thumbnails:** `SaveMetadata` carries a `thumbnail_path` field (schema v1→v2 with automatic migration). `GameSession.save_game()` captures a thumbnail screenshot to `save_dir/screenshots/thumbs/` and stores the path in slot metadata. Save schema migrations are supported for existing v1 saves.
- **Autosave:** New `Preferences.autosave_enabled` flag (default `true`). `GameSession.advance()` automatically saves to circular autosave slots at each narrative interaction boundary (dialogue, narration, choice, input, story end), respecting `skip_mode` and `max_autosaves`.
- **Quicksave/Quickload Toast:** `UIOverlay` shows a transient toast confirmation ("Saved to quickslot" / "Loaded quickslot") when using F5/F9 or the quick menu, driven by `update_toast(dt)` each frame.

### Changed

- `SaveMetadata` schema bumped from v1 to v2; v1 saves are automatically migrated on load (adds `thumbnail_path: null`).

### Fixed

- `SaveManager.save_slot()` now accepts `thumbnail_path` via `metadata_extra`.

## [0.5.0] - 2026-10-24

### Added

- **Graphics Parity:** Added `eager_graphics.fonts` and automated cross-backend rendering parity tests (`test_backend_parity.py`) asserting typographic metrics, UI primitive rasterization, stage composition, and crossfade blending equivalence between PIL and Pyglet.
- **Playtime Tracking & Screenshots:** Added session playtime accumulation (`_playtime`, `playtime_formatted`) to `GameSession` and `SaveMetadata`, and wired `InputAction.SCREENSHOT` to capture timestamped frame screenshots to `save_dir / "screenshots"`.
- **Project Configuration & Themes:** Added theme name and custom `[theme]` color overrides parsing in `ProjectConfig.load()`, propagating configured theme styling into `GameSession` via `eager run`.
- **Decoupled Theme Provider:** Added `ThemeFactory` protocol type and `register_theme_factory` / `get_theme_factory` in `eager_core.protocols`, allowing runtime theme resolution without importing `eager-graphics` in headless environments.
- **Language Server:** Added inlay hints for character display names on speaker tokens when using short character identifiers.
- **Language Server:** Added the `eager-script-lsp` package providing full LSP 3.17+ server support for Eager-Script screenplays, featuring resilient document scanning, workspace symbol indexing, real-time diagnostics (syntax, dead targets, asset checks, i18n keys), context-aware completions, hover previews, go-to-definition, reference search, call hierarchies, multi-file rename, semantic tokens, inlay hints, color decorators, and "Warp & Play" code lenses.
- **CLI & Integration:** Added the `eager-script-lsp` standalone executable and the `eager lsp` runtime CLI subcommand supporting stdio, TCP, WebSocket, and headless batch diagnostics (`--check`). Added optional `lsp` extra to `eager-runtime`.
- **VS Code Extension:** Added VS Code extension in `editors/vscode` with full TextMate grammar and language server integration.

### Changed

- **Script Discovery:** `resolve_project_scripts` and `WorkspaceIndex` now sort screenplay files deterministically and prioritize the entry script specified in `game.toml` as index 0, while excluding `dist` and `build` directories.
- **Dependencies:** Relaxed `eager-runtime` dependency on `eager-script` from exact `== 0.4.0` to `>= 0.4.0`.

### Fixed

- **Graphics Parity:** Resolved cross-backend divergences between `PILRenderer` and `PygletRenderer`:
  - Maintained outgoing background opacity at `1.0` during crossfades to achieve mathematically linear blending ($OVER$) without midpoint luminance dips to black.
  - Aligned Pyglet font point sizing to 1:1 window pixels (`dpi=72`) and unified `measure_text` typographic metrics and anchor definitions with PIL.
  - Snapped Pyglet UI rectangle and gradient boundaries to integer pixels to eliminate subpixel hairline seams.
  - Clamped texture sampling (`GL_CLAMP_TO_EDGE`) in `PygletAssetResolver` to prevent edge texel bleeding on transparent sprites.
  - Rounded gradient color interpolation in PIL to match GPU hardware vertex color interpolation.
- **Persistent Variables:** In-script assignments to `$ persistent.<var>`, compound assignments, `StoryVM.set_variable` / `get_variable`, and dialogue text interpolation `[persistent.<var>]` now interact directly with `PersistentData`, and persistent variables are excluded from `StorySnapshot` and save states to prevent rollback on undo/rewind. Initialized `PersistentData` before `StoryVM` creation so top-level `@default` expressions can resolve persistent variables.
- **Audio Concurrency & Deadlocks:** In `MiniaudioAudioBackend`, released the backend lock during audio stream generator chunk reads (`track.stream.send`) to prevent worker thread deadlocks with audio control methods (`stop`, `set_volume`, `shutdown`). Fixed stream EOF handling on non-looping channels to cleanly update `is_playing = False`.
- **Character Attribute Parsing:** Used `shlex.split` in `ScreenplayParser` for `@character` declarations so quoted attribute values containing spaces are parsed without truncation.
- **Graph Branch Condition Accumulation:** Fixed branch condition accumulation in `_process_scene_body` (`eager_script.graph`) so `@elif` branches negate prior sibling conditions and `@else` branches negate all preceding conditions.
- **Language Server:** Fixed color normalization in `compute_document_colors` where normalized float color channels were erroneously divided by 255.0 a second time.
- **Headless Runtime:** `NullStage._on_append` now appends dialogue text with space separation and clears active choices; `StorySnapshot.from_dict` migration loop enforces strictly monotonic version progression.

### Security

- **Path Traversal Guards:** Added path traversal validation preventing directory traversal attacks across:
  - `AudioMixer._resolve_asset` for audio files.
  - `PILAssetResolver` and `PygletAssetResolver` for image and sprite textures.
  - `resolve_project_scripts` for screenplay includes (`@include`) and script discovery.
  - `WorkspaceIndex` for external symlink screening.
  - `_cmd_build` excluding target archives and build directories from recursive bundling.

## [0.4.0] - 2026-10-21

### Added

- **Plugins:** Provider registry and `eager.providers` entry-point discovery in `eager-core`, letting `eager-graphics` register stage, UI, screen-manager, player, audio, and renderer factories without `eager-runtime` importing it.
- **Script:** Unified input-hook parsing (`InputHookArgs`, `is_input_hook`, `parse_input_args`, `parse_input_hook`) shared by `StoryVM` and localization extraction.
- **UI:** Unified `Theme` styling for overlays, menus, and built-in screens, with viewport-relative font scaling for all HUD and screen text.

### Changed

- **Rollback:** Fully unified state rollback around atomic `Checkpoint` and `CheckpointHistory`, capturing snapshots at narrative interaction boundaries (`DialogueEvent`, `NarrationEvent`, `AppendEvent`, `FreshBoxEvent`, `ChoicePromptEvent`, `InputPromptEvent`, and `StoryEndEvent`).
- **Save & Checkpoint schema:** Eliminated redundant duplicate `ui_state` serialization inside stage visual states (`save_visual_state`), cleanly isolating compositor stage state in `visual` and dialogue/UI state in `ui`.
- **Runtime:** `TerminalPlayer` now uses `CheckpointHistory` to capture interaction points and rewind state on `:undo` / `:rollback`.
- **Graphics:** Added `roll_forward()` to `BasePlayer` for redo traversal across rolled-back checkpoints.
- **Graphics:** Split the monolithic Pillow backend (`renderers/pil.py`) into the `renderers/pil` subpackage (`_compat`, `_constants`, `_imaging`, `_cache`, `assets`, `renderer`, `player`) while preserving the public re-exports.
- **Graphics:** Moved `Theme` from `eager_graphics.screens.theme` to `eager_graphics.theme` and applied it consistently to `UIOverlay`, dialogue/choice/quick-menu components, and built-in screens.
- **Runtime & graphics:** `GameSession` now mutates UI overlays through `UIProtocol` mutation methods, with matching implementations in the headless `NullUI`.
- **Graphics:** Stage timelines now expose `finish_animations()` / `finish_all()` and flush active tweens before snapshots and narrative advances.
- **Maintenance:** Removed redundant defensive `hasattr` checks across the workspace in favor of declared protocol contracts.
- **Tooling:** Added `import-linter` contracts enforcing package boundaries (headless runtime, dependency-free core/script, renderer independence, and screen/director separation).

### Fixed

- **Graphics & runtime:** Prevented saves and rollbacks from capturing mid-transition or 0-opacity stage states by completing active tweens before serialization and advancement.
- **Localization:** Input-hook beats with explicit `{id=...}` markers now reuse that ID when computing translation keys.

### Removed

- **Legacy rollback:** Removed `HistoryManager` and beat-level history recording (`_history`, `history_enabled`, `enable_history()`, `disable_history()`, `can_rollback`, `rollback()`) from `StoryVM`.
- **Visual history:** Removed `VisualHistoryManager` (`eager_graphics/history.py`) and legacy director rollback methods (`enable_visual_history()`, `snapshot_visual_state()`, `rollback_visual_state()`, `on_beat_step()`).
- **Graphics:** Removed the `eager_graphics.screens.theme` module; import `Theme` from `eager_graphics.theme` (or the package root) instead.

## [0.3.0] - 2026-10-21

### Added

- **Architecture:** `StageProtocol`, `UIProtocol`, `UIStateProtocol`, and `ScreenManagerProtocol` defined in `eager-core` and injected into `GameSession`, completely decoupling `eager-runtime` from `eager-graphics`.
- **Runtime:** Headless protocol stubs (`NullStage`, `NullUI`, `NullScreenManager`, `HeadlessUIState`) in `eager_runtime.headless`.
- **Audio:** Audio streaming in `MiniaudioAudioBackend` for long-running tracks (BGM/ambient) using `miniaudio.stream_file` to eliminate main thread loading hitches.
- **Graphics:** `BasePlayer` class deduplicating common session handling, screen management, and input loops between `PILPlayer` and `PygletPlayer`.

### Changed

- **Screens:** Dynamic viewport scaling for built-in screens (`SaveScreen`, `LoadScreen`, `PreferencesScreen`, `HistoryScreen`) adapting layout geometries, fonts, and card dimensions proportionally.
- **Rollback:** Unified rollback systems in `GameSession`, disabling redundant beat-level history snapshots in `StoryVM` by default.
- **Text:** `wrap_text` returns `(line, start, end)` character spans for reliable formatting/reveal offset calculation, and caches results by backend type and font family.
- **Input:** `GameSession.handle_input` and `ScreenManager.handle_mouse_move` return whether hover states changed to gate UI redraws.

### Fixed

- **PIL backend:** Fixed translucent rendering for rectangles, borders, and text glyphs.
- **Saves:** Serialized `active_input_prompt` in `SaveData` to persist active text input dialogs across saves and loads.
- **Script runtime:** Parse `~ input` hook arguments with quote awareness to support multi-word prompts and defaults.
- **Dialogue:** Forward `@character` definitions into `StageDirector` and `UIState` so character colors and display names render correctly.
- **Screens:** Guarded against uninitialized session references in `HistoryScreen.draw`.
- **Type safety:** Resolved all basedpyright type errors and strict type warnings across `eager-core`, `eager-runtime`, and `eager-graphics`.

### Performance

- **PIL backend & GameSession:** Hit-test gating on pointer motion to avoid spurious UI invalidation and stay in Tier 0 (Idle Skip) at 60+ Hz.
- **PIL backend:** Guaranteed clean stage buffer snapshots into `_stage_cache` for settled frames to accelerate UI-only repaints (Tier 3).
- **Audio:** Streaming audio playback avoids blocking the main thread when loading large music files.

## [0.2.0] - 2026-10-19

Consolidates all changes after the v0.1.0 release (initial commit `97609c1`, 2026-10-09). Eager is a `uv` workspace of four packages: `eager-script` (DSL parser), `eager-core` (shared dependency-free leaf), `eager-runtime` (headless VM, `GameSession`, saves, CLI), and `eager-graphics` (compositor and Null/Pyglet/PIL backends). See individual package changelogs for package-specific details:

- `packages/eager-core/CHANGELOG.md` (historical; superseded by the consolidation into `packages/eager`)
- `packages/eager-graphics/CHANGELOG.md` (historical; superseded by the consolidation into `packages/eager`)
- `packages/eager-runtime/CHANGELOG.md` (historical; superseded by the consolidation into `packages/eager`)
- `packages/eager-script/CHANGELOG.md` (historical; superseded by the consolidation into `packages/eager`)

### Added

- **Tooling/examples:** `scripts/analyze_deps.py` module-dependency reporter, `scripts/concat_py.py`, render and PIL benchmarks, and a reworked Hoshiko-asset demo with credits.
- **Project:** Root `README.md`, MIT `LICENSE` mirrored into all four packages, and a CI workflow (ruff + pytest matrix on Python 3.11/3.14).

### Changed

- **Build:** Graphics dependencies became lazy/optional imports; Pillow-SIMD and regular Pillow remain mutually exclusive. The root project now depends on workspace members and `requires-python` was bumped to `>=3.11`.
- **Docs:** `AGENTS.md` was rewritten as operational guidelines, and package READMEs and graphics/script docs were brought in line with the code.

### Fixed

- Corrected artist credits and asset naming in the demo.

## [0.1.0] - 2026-10-09

- Initial release.

[Unreleased]: https://github.com/CooperElektrik/Eager/compare/v0.9.0...HEAD
[0.9.0]: https://github.com/CooperElektrik/Eager/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/CooperElektrik/Eager/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/CooperElektrik/Eager/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/CooperElektrik/Eager/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/CooperElektrik/Eager/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/CooperElektrik/Eager/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/CooperElektrik/Eager/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/CooperElektrik/Eager/compare/97609c1...v0.2.0
[0.1.0]: https://github.com/CooperElektrik/Eager/commit/97609c1
