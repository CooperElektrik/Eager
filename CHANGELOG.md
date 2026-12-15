# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `GameSession(..., rng_seed=...)` constructor parameter forwarding an explicit `PCG32` seed to `StoryVM` (including across `restart_story()`).
- `eager play --watch` now collects transitive `@include`d `.es` scripts and sibling `game.toml` in addition to the entry script.
- `ScaleMode.from_str()` (supporting the `"cover"` alias -> `CROP`) in `eager.core.types`.
- `W_INVALID_CHOICE_TIMEOUT` validator warning when a timed choice specifies `timeout <= 0`.
- `GameSession.suspend(..., allow_save=True)` opt-in and `GameSession.can_save` property for embedders managing custom re-entry state.
- Stability, Deprecation & Migration guide (`docs/guides/stability-and-migration.md`) plus golden schema/IR-cache and `__all__` public API contract tests.
- macOS `.app`/`.dmg` staging script (`packaging/macos/stage_macos.py`) and `--platform macos` support in `packaging/build_export.py`.
- Automated release workflow (`.github/workflows/release.yml`) for PyPI, standalone exports, GitHub Releases, and VS Code Marketplace, plus cross-OS CI matrix (`ubuntu-latest`, `windows-latest`, `macos-latest`), wheel/sdist audit, and coverage reporting in `.github/workflows/ci.yml`.
- Declarative `[theme]` support in `game.toml` (`ProjectConfig.theme`), `HIGH_CONTRAST_THEME`, `Preferences.font_scale`/`high_contrast` controls in `PreferencesScreen`, and `GameSession.set_tts_callback()`/`speak()` self-voicing hook.
- Built-in screen label localization (`_tr`), `QuickMenu` `"menu"` button, `locales/` script-dir fallback when `asset_dir` has no `locales/`, `--locale` on `eager run`/`play`, and `eager i18n extract|check`, `eager doctor`, and `eager export` CLI subcommands.
- Gamepad/controller support in `PygletPlayer` (`pyglet.input.ControllerManager`) and video decode-error recovery in `PygletRenderer.draw_video()`.
- LSP `textDocument/codeLens` ("▶ Play from here"), `textDocument/rename`, `textDocument/codeAction` (scene scaffolding for `E_UNDEFINED_LABEL`), and `textDocument/formatting` in `eager-script-lsp`.
- Deterministic fuzz, security-containment, and performance smoke tests (`test_fuzz_and_security.py`, `test_perf_smoke.py`), plus automated VS Code extension tests (`editors/vscode/test/extension.test.mjs`).

### Removed

- Removed the deprecated `--preset` no-op flag from `packages/eager/benchmarks/render_benchmark.py`.

### Changed

- `packaging/build_export.py` now bundles transitive `@include`d `.es` scripts in `--script` mode and honors `--output` for Windows installer, Debian `.deb`, and macOS `.app`/`.dmg` outputs.

- `get_default_save_dir()` now uses platform-native data directories (`%LOCALAPPDATA%\eager\<slug>` on Windows, `~/Library/Application Support/eager/<slug>` on macOS, `~/.local/share/eager/<slug>` on Linux/POSIX) when `XDG_DATA_HOME` is unset, while preserving `XDG_DATA_HOME` as an explicit override on all platforms.
- `TransitionKind.from_str()` now logs a warning when falling back to `cut`, and `StageCompositor.set_camera()` catches unknown easing names with a warning and falls back to `ease_in_out_quad` (matching `~ move`).

## [0.10.0] - 2026-12-15

### Added

- **Author-Facing Documentation (`docs/user-guide/`)**:
  - Added a 5-part User Guide to MkDocs (`getting-started.md`, `screenplay-syntax.md`, `staging-and-effects.md`, `project-and-distribution.md`, and `ide-and-debugging.md`) with quick-links in `docs/index.md` and `README.md`.
- **Developer Guides (`docs/guides/`)**:
  - Added the Embedding & Runtime guide (`embedding-and-runtime.md`) covering `GameSession` construction/loop, keybindings and input routing, pacing, saves, rollback, localization, screens, RNG, and embedder customization hooks.
  - Added the Conventions & Sharp Edges page (`conventions.md`) covering save paths/slots, asset resolution (extensions, oversample `@2x` priority, case/dotfile rules, runtime placeholders), enum-spelling policies, reserved names, environment variables, the validator diagnostic-code table, `check_assets` extraction rules, and `scripts/` tooling.
  - Added API stub pages for `eager.script.ir`, `eager.script.lexer`, `eager.session.saves`, `eager.stage.controllers`, `eager.ui.layout`, `eager.ui.theme`, and `eager.vm.store`, with MkDocs nav entries.
- **Production visual-novel features**:
  - Minimal runtime localization: `TranslationTable`/`load_locale_table()`/`list_available_locales()` in `eager.core.storage`, `Preferences.locale` with a Language cycle in `PreferencesScreen`, and `GameSession.available_locales()`/`set_locale()` keeping `StoryVM.translate_fn` in sync.
  - Persistent unlocks: `UnlockRegistry` (`unlock_cg`/`unlock_track`/`unlock_scene`/`unlock_achievement`) backing the `~ unlock`/`~ achievement` hooks (scene entry auto-unlocks non-anonymous scenes), plus an `ExtrasScreen` (CG Gallery, Music Room, Scene Replay, Achievements) and a configurable `ConfirmModalScreen`, both registered by default.
  - 2D camera rig: `StageCompositor` camera position/zoom with per-layer parallax (`set_camera()`/`reset_camera()`, persisted in stage save state), driven by the `~ camera` hook; `WIPE_LEFT`/`WIPE_RIGHT`/`IRIS` background transitions.
  - Video cutscenes: the `~ video` hook (`skippable=`) backed by `PygletRenderer.play_video()`/`is_video_playing()` (Null stubs), drawn after the stage batch, with skippable-stop in the input router and pause while playing.
  - `@input` text input (`@input <var> "<prompt>"`, `PromptInput` IR, `TextInputPromptEvent`, `StoryVM.submit_text_input()`/`GameSession.submit_text_input()`) and timed choices (`timeout=`/`default=` choice suffix metadata on `PromptChoice`/`ChoicePromptEvent`, countdown in `PlaybackPacer.sync_choice_timeout()` to the default/first enabled choice, suppressed while a choice is locked).
  - Audio/Mixer extras: `~ crossfade_bgm` ping-ponging the `music`/`music_xfade` channels, voice ducking (`duck_enabled`, `duck_multiplier=0.35`), `{cps=…}`/`{/cps}` typewriter-speed tags (`SpeedPoint`), and per-character `voice_tag`/`text_sound` playback (`AudioController.play_text_sound()` ticking during text reveal, suppressed while skipping).
- **Script & VM architecture**:
  - Two-phase lexer: `ScreenplayLexer`/`LexToken`/`TokenKind` (`INDENT`/`DEDENT`/`BLANK`/`COMMENT`/`LINE`/`ERROR`/`EOF`) in `eager.script.lexer`; the parser consumes the flat token stream.
  - Hierarchical AST + separate VM IR: `IfBlockNode`/`IfBranch` with `build_ast_tree()` folding the flat `ParsedIf`/`ParsedElif`/`ParsedElse`/`ParsedEnd` markers, and `compile_scene_ir()` lowering scenes to a flat `VmInstruction` stream (`EmitDialogue`/`EmitNarration`/`EmitAppend`/`EmitFreshBox`/`EmitHook`/`EvalSet`/`CondJump`/`LocalJump`/`PromptChoice`/`PromptInput`/`Jump`/`Call`/`Return`/`RollbackGuard`) that `StoryVM.step()` executes; `SceneNode.instructions` is auto-compiled, and the `.es.ir.json` cache loader (`try_load_cached_graph()`/`load_graph_with_cache()`, format v1, entry-script SHA-256 validated, never raises, reconstructs `defaults`/`preamble`) short-circuits recompilation.
  - Declarative hook schemas: `HookSpec`/`HookParamSpec`/`HookKwargSpec` and the `HOOK_SCHEMA` registry in `eager.core.hooks` (base hooks plus generated per-channel audio hooks), with `validate_hook_args()`; positional params, contextual keywords (`at`/`with`/`to`), typed kwargs, `asset_kind`, and `channel` are all declared per hook.
  - `@rollback block|fix` guards: the new directive (`ParsedRollback`, `ROLLBACK_PATTERN`) lowers to a `RollbackGuard` IR instruction; `StoryVM.consume_rollback_guard()`, `Checkpoint.rollback_guard`, `CheckpointHistory.can_rollback_steps()`/`has_fix_guard_in_redo()`, and locked-choice events (`ChoicePromptEvent.locked`/`roll_forward_index`) enforce them.
  - Python escape hatches for embedders: read-only computed variables (`StoryVM.bind_computed()`/`unbind_computed()`/`computed_variables`, `computed_vars=` constructor kwarg — consulted by expressions, `[var]` interpolation, and `get_variable`, rejected on assignment), embedder-declared custom hooks (`[extensions] custom_hooks`/`computed_vars` in `ProjectConfig`, validator `known_hooks=`/`warn_unknown_hooks=`), an unhandled-hook policy (`EventDispatcher(warn_unhandled_hooks, strict_hooks)`, `on_unhandled_hook()`, `UnhandledHookError`), typed `HookArgs` getters, and host suspend/resume (`GameSession.suspend()`/`resume()`/`is_suspended()`/`suspend_reason()`/`register_hook()`, non-dismissible `Screen.dismissible`/`on_cancel()` screens).
- **Session, stage & UI architecture**:
  - Domain controllers: `StageController`/`AudioController`/`DialogueController` in `eager.stage.controllers` (with `StageDirector` as a delegating facade and `DialogueController` owning text reveal), plus `SaveController`, `InputRouter`, and `PlaybackPacer` extracted from `GameSession`.
  - Clone-and-flush snapshots: `StageCompositor.save_state()` clones the stage and applies tween end-values/on-complete actions to the clone instead of mutating the live timeline; asset `scry()`/`predict()` preloading (`StageDirector.set_preloader()`) runs on advance/restore.
  - Roll-forward and backlog jump: `GameSession.roll_forward()`/`can_roll_forward`/`rollback_to_backlog_index()` (redo traversal, wheel-up/`InputAction.ROLL_FORWARD`), save thumbnails (`SaveController.capture_slot_thumbnail()` on save/quicksave, sibling PNG via `SaveManager.thumbnail_path()`, removed with the slot, `SaveSlotNode.thumbnail`), inactive-speaker dimming (`StageController.dim_inactive_speakers()`, `SPEAKER_DIM_TINT`), and the AUTO progress/rollback badge/debug-overlay HUD (`PlaybackPacer.auto_progress`, `GameSession.debug_overlay`).
  - Composable flexbox/box-model layout tree: `UINode` with `EdgeInsets`, `Padding`/`Panel`/`Stack`/`VBox`/`HBox`/`GridBox`/`ScrollContainer`, `LabelNode`/`ButtonNode`/`ImageNode`/`Spacer`, reconciliation via `reconcile_subtree()`, measure/layout caching (`invalidate_layout()`/`invalidate_paint()`), per-node focus groups with spatial arrow-key navigation, and all built-in screens rebuilt on `UINode` (`Screen.root_node`, `SaveSlotNode`/`SliderNode`/`HistoryEntryNode`).
  - Data-driven theming: `ThemeSpec.from_dict()`/`DEFAULT_THEME` with `scaled()`/`color_for_role()`/`font_size_for_role()` role lookups in `eager.ui.theme`.
  - Text & rendering: Kinsoku/UAX #14 line-breaking (`can_break_between()` in `eager.core.text`, consumed by the dialogue box and history entries), Pyglet 2.x HiDPI support (`get_platform_ui_scale()`/`compute_stage_projection()`, `PygletRenderer.pixel_ratio`/dual-pass projections, oversample/mipmap registration), nine-slice `Frame` helpers (`compute_nine_slice_patches()`), and bundled-font registration (`PygletRenderer.register_bundled_fonts()` scanning `<asset_dir>/fonts`).
- **Persistence hardening**:
  - Revertable variable store: `StoreDict` (`checkpoint()`/`rollback_to()`/`mark_defaults()`/`dirty_keys()`) with `RevertableList`/`RevertableDict`/`RevertableSet` in `eager.vm.store`, used as `StoryVM`'s variable store for checkpoint rollback.
  - Durable saves: `atomic_write_json()` fsyncs the file and its directory; versioned save migrations (`SaveMigrationRegistry`, `_migrate_v1_to_v2`/`_migrate_v2_to_v3`, `SaveData.CURRENT_VERSION = 3`, `SaveManager.register_after_load()`/`GameSession.register_after_load()`); rollback history is persisted with saves (`GameSession(saved_rollback_limit=20)`, `export_saved_history()` written on save/autosave and restored on load); a matching looping BGM survives load/rollback uninterrupted and the transient `ui` audio channel is excluded from checkpoints (`restorable=False`).
- **CLI & language server**:
  - Expanded `eager play` with `--warp SCENE_ID` (jump straight to a scene after load, unknown scene exits 1, title screen suppressed) and `--watch` (hot-reload via `reload_script()`; the Pyglet player polls `watch_paths`); `check --strict-hooks`/`--asset-dir`; root `--log-level`/`-v` logging flags. `eager-script-lsp` gained `--asset-dir` (relative paths resolve against the workspace root).
  - LSP server: pull diagnostics (`supports_pull_diagnostics()`, `textDocument/diagnostic` with inter-file dependencies, push fallback retained with debounced publishing), threaded handlers with cooperative cancellation (`@server.thread()`, `raise_if_cancelled()`), incremental workspace indexing (`update_document(..., rebuild_graphs=False)`, closed documents demoted to lean `DocumentSummary` entries, reverse-reference invalidation) and incremental asset invalidation (`AssetIndex.invalidate_asset_files()`/`AssetCatalog.invalidate_paths()`, no directory rescan for ordinary file events), schema-driven completions resolved from `HOOK_SCHEMA` (including `camera`/`video`/`unlock`/`crossfade_bgm` and the `@input` directive), pinned `pygls>=2.1,<3`/`lsprotocol==2025.0.0`, and a shipped `py.typed`.
- **Examples**: added the `examples/after_the_bell/` project (escape-hatch wiring via `bind_computed`/`register_hook`, a non-dismissible arcade screen using suspend/resume, ja locale, placeholder theme/video media) and slimmed `examples/run_demo.py` to a ~90-line launcher for `demo_story.es`.

### Changed

- **Monorepo Package Consolidation (`eager` + `eager-script-lsp`)**:
  - Consolidated `eager-core`, `eager-script`, `eager-runtime`, and `eager-graphics` into a single layered package `packages/eager` (`import eager`) with pure-stdlib core dependencies and lazy optional extras (`[gui]`, `[dev]`).
  - Organized `eager` into layered subpackages (`eager.core`, `eager.script`, `eager.vm`, `eager.stage`, `eager.ui`, `eager.session`, `eager.backends`, `eager.cli`) enforced by exhaustive `import-linter` DAG contracts (`exhaustive=true`, `eager.backends`/`template` excepted), keeping `eager-script-lsp` as a separate package depending only on `eager.core` and `eager.script` (and removing `eager lsp` / `[lsp]` from `eager`).
  - Wired `GameSession` directly to concrete `StageDirector`, `UIOverlay`, `ScreenManager`, and `AudioMixer` (using `NullRenderer` / `NullAudioBackend` in headless mode), and replaced cross-layer private attribute pokes with explicit public APIs.
  - Unified asset path resolution in `eager.core.assets` (`AssetCatalog` with `scan()`/`resolve_candidates()` and incremental `invalidate_paths()`, shared across the Pyglet asset resolver and `eager-script-lsp`'s `AssetIndex`; reference extraction/`check_assets()` live in `eager.script.assets`), and moved `ProjectConfig` to `eager.script.ast` (re-exported from `eager.script`).
  - Collapsed the ~27 `eager_core` submodules into the 11 modules under `eager.core` (`dispatcher`/`input` → `events`; `persistent`/`preferences`/`unlocks`/`i18n` → `storage`; `backlog`/`ui_state` → `state`; `characters`/`exceptions` → `types`; `easing`/`timeline` → `layout`) and trimmed the `eager.core` barrel re-exports to just `__version__` — direct submodule imports are now the only supported form. `script/hooks.py` likewise became `eager.core.hooks` and `ProjectConfig` moved from `eager.script.project` into `eager.script.ast`.
  - Updated `packages/eager-script-lsp`, `examples/run_demo.py`, `packaging/` (`eager.spec`, `build_export.py`, `README.md`), `docs/`, `mkdocs.yml`, and `AGENTS.md` to use `eager.*` imports.
- **VM PRNG**: replaced Mersenne Twister (`random.Random`) with the compact serializable `PCG32` (PCG-XSH-RR) in `eager.vm.runtime` (`StoryVM._rng`, exported as `eager.vm.PCG32`); saved `rng_state` format changed accordingly (old MT states fail `setstate` and are warned-and-skipped on load).
- **Hook tokenisation & scene ids**: replaced `shlex` with the quote/`{expr}`-aware `_split_hook_tokens()` splitter (interpolated values are skipped by static validation/extraction, `[[`/`]]` are literals), and inline-choice anonymous scene ids are now sequential per parent scene (`anon_scene_id()` → `<scene_id>__anon_<index>` with collision suffixes) instead of line-number-based.
- **Validator diagnostics**: coded `ValidationError`s throughout (`E_INVALID_EXPR`, `E_DUPLICATE_LABEL`, `E_UNMATCHED_BRANCH`, `E_PREAMBLE_STMT`, `E_UNCLOSED_IF`, `E_MISPLACED_DIRECTIVE`, `E_UNDEFINED_LABEL`, `W_INVALID_HOOK_ARG`, `W_DUPLICATE_CHARACTER`, `W_UNRETURNED_CALL`, `W_UNUSED_LABEL`, `W_UNREACHABLE_LABEL`, `W_CYCLE`), plus the lexer `E_UNALIGNED_DEDENT`.
- **Performance**: precomputed `SceneGraph` outgoing/incoming/line indexes (`scene_for_line()`), `fast_clone()` replacing `copy.deepcopy` in snapshot (de)serialization, a `(mtime_ns, size)`-keyed save-metadata cache, LRU/wrap caching in `eager.core.text`, and UI sync caching that avoids re-parsing unchanged dialogue/choices.
- **CI & Tooling**:
  - Expanded GitHub Actions CI (`ci.yml`) to run `lint-imports`, `basedpyright` (pinned `==1.40.2`, run in both packages and at the repo root), `mkdocs build --strict`, and a VS Code extension compile job (`npm ci && npm run compile`); all jobs use `uv sync --locked --all-packages` with a `uv.lock` diff guard, and a headless job asserts `pyglet`/Pillow are absent while running the full test suite (via `importorskip`).
- **Packaging**: the PyInstaller spec now defaults to onedir mode (`EAGER_PYINSTALLER_MODE=onedir`, `dist/eager/` + `_internal/`, onefile available opt-in), preserves Pillow's `libtiff`/`liblcms2` via the spec's drop-binary filter (applied to both binaries and symlinks), copies symlinks as symlinks, places the bundled template under `_internal/` in onedir builds, and stages Debian packages in a sibling `.{name}-deb-staging` directory (cleaned up afterwards); the Inno Setup script lives at `packaging/windows/eager.iss`.
- **Logging**: structured `logging` across the script, stage, session, UI, backend, and CLI layers (`--log-level`/`-v` on the `eager` parser).
- **Autosave timing narrowed**: `GameSession` autosaves on scene entry, at story end, and on quit (`request_quit()`) when enabled — the 0.6.0 claim of autosaving at every narrative interaction boundary (dialogue, narration, choice, input, story end) is superseded. Autosaves also carry the saved rollback-history slice, and quitting after a restore autosaves (`_restored_last_event()` re-derives the last event on restore).
- **`parse_iter` correction**: corrects the 0.7.0 "streaming AST generator" claim — `ScreenplayParser.parse_iter()` is `iter(self.parse(text))`, so the whole script is parsed (and the AST tree folded) before the first item is yielded; it is an eager iterator over a completed parse, not an incremental/streaming generator.

### Fixed

- **`GameSession(path)` now loads the sibling `game.toml`** (config overrides still win), honouring `[window]` dimensions, `[scenes]` backgrounds, and the `[game].title` save-dir slug instead of silently discarding them.
- **`EventDispatcher.run_until_pause` stops on `TextInputPromptEvent`** as well as choice/story-end events, so the documented headless loop no longer spins forever on `@input`.
- **`~ input` hook is wired in the VM**: it is intercepted before dispatch and returns the same `TextInputPromptEvent` machinery as `@input` (no stage handler). `{expr}` segments in hooks are likewise evaluated at runtime by the VM (`compile_expr` + reparse), not merely validated; a failed evaluation is left literal with a warning (matching missing-`[var]` behaviour).
- **Headless CLI**: `run --backend null` and `test-run` submit `""` for `@input` prompts; a single-path `test-run` whose story never ends now exits 1. `check --assets` with no resolvable `assets/` dir reports references missing (passing only when none are referenced) instead of silently passing.
- **`replay_scene` validates the scene id before clearing state** (unknown id raises `StoryRuntimeError`, live state preserved); save/load/choose/rollback are refused while suspended (interim guard — suspend persistence in the save schema remains a known open limitation). `reload_script` clamps `beat_index` to `len(instructions)`. Locked choices return the live prompt from `choose()` instead of advancing, and restore re-derives `_last_event`/overlay state (`SaveController._restored_last_event()`).
- **`GameSession(backend="pyglet")` selects Pyglet audio** (Null fallback with a warning if initialisation fails); the renderer is adopted from the player on first `draw()` rather than created eagerly.
- **`@include` inside `@if`/`@elif`/`@else` bodies resolves** (including `discover_includes`/`iter_ast_includes`); the include sandbox root is the entry-file directory when `root_dir` is unset. Preamble `@input`/`-`/`/` statements are validator errors and raise in the VM; duplicate preamble `@character` ids warn (`W_DUPLICATE_CHARACTER`, later wins), while `@character`/`@default` after a scene label are `E_MISPLACED_DIRECTIVE` errors and never reach the graph.
- **Assets**: `~ crossfade_bgm` and `~ video` references are extracted by `check_assets` (`AssetKind.VIDEO`); plain references resolve shipped `@2x`/`@3x`/`@4x` oversample files; emotion aliases match case-insensitively. `HOOK_SCHEMA` now includes the handler-accepted `show expression=/emotion=/pos=/position=`, `move pos=/position=`, `hide_element layer=`, `pause`/`resume`/`stop channel=`, and `play_* track=` / `volume_*`/`volume_master volume=` kwargs. Interpolated asset identifiers are skipped by static extraction/checking instead of being reported missing.
- **Strict dedent & parser recovery**: unaligned dedents now emit `E_UNALIGNED_DEDENT` and raise `ParseError` unless `recovery=True`; recovery mode synchronises to structural anchors, emits `ParsedError` nodes instead of aborting, and builds guarded partial nodes — the path LSP/document scanning relies on.
- **Graph/VM/validator correctness**: duplicate scene labels raise `ParseError` in `to_graph()`; `@character`/`@default` are captured as preamble/defaults only before the first label; `StoryVM.choose()` validates an unknown target before mutating state; VM builtins (`visited`/`seen`/`random`/`chance`) shadow user variables only in call position (bare names still read user variables); `_exec_set` rejects bare `persistent`, computed-variable assignment, and unknown operators; unsupported preamble statements raise instead of vanishing; `submit_text_input` strips `{}`/control characters; `PersistentData.__getattr__` no longer leaks `_data`/recurses on missing keys; invalid `{color=}`/`{size}`/`{cps}`/`{w=}` text tags are kept literal instead of dropped. The `~ camera pan` positional token is accepted as a warned no-op (use `x=`/`y=`/`zoom=`).
- **Packaging**: `build_export` rejects `--output` overlapping `dist/eager`/`dist`/`build`/repo-root, errors on `--platform` mismatch vs the host, exits 1 when `iscc`/`dpkg-deb` is missing for a requested step, and scopes cleanup to `dist/eager` + `build` (no whole-`dist/` wipe). IR caches include `defaults`+`preamble`; `eager.spec` derives the repo root from `SPECPATH` and uses `uv run --with pyinstaller`. The Debian `.desktop` entry uses the `/usr/bin/eager-desktop` launcher (`%f` opens the file, a bare launch opens the demo), architecture is detected, version comes from `eager.__version__`, and the changelog date comes from `SOURCE_DATE_EPOCH` else a fixed epoch (deterministic).
- **VS Code extension**: the `warpAndPlay` handler is restored and launches through the real `eager play --warp` CLI (re-reads config fresh, Command Palette fallback to the active editor/cursor scene), `eager.player.backend` is enum `[pyglet, null]` (default `pyglet`), grammar patterns were added, `'` was removed from `autoClosingPairs`, file watchers are now in `context.subscriptions`, `eager.showReferences` issues a direct `textDocument/references` request (falling back when unavailable), and the extension now bundles via local `esbuild` with `vsce` packaging (`engines.vscode ^1.82.0`).
- **Screens**: `ScreenManager.hide()` (back) and `close()` (terminal) were split — History rollback and Game Menu Resume use `close()`, Confirm-modal confirm uses `hide()` so Save/Load stays open — and the Achievements tab gained its pager past 12 entries.
- **Package imports / `__all__`**: `eager.script.compile_expr`/`ExprError`, `eager.backends.Frame`, `eager.ui.UIOverlay`, and `eager.stage.CharacterConfig` are importable, and `__all__` was completed in `core.events`/`types`/`assets`/`state`, `vm.runtime.PCG32`, `script.ast.ParsedRollback`, `graph.anon_scene_id`, and the `INPUT_PATTERN`/`ROLLBACK_PATTERN` parser/token names.
- **UI Elements & Cross-Layer Wiring**:
  - Fixed `PygletPlayer`/`InputRouter.handle_key_press` leaking global keymap shortcuts while a text-input prompt is active (`active_text_input`), fixed `Shift+Tab` backward focus navigation, prioritized active modal screens over underlying prompts, and propagated viewport resizes to `ScreenManager.set_viewport`.
  - Fixed `SliderNode` drag clamping outside track bounds and the zero-width division guard, added keyboard `left`/`right` slider adjustment via `Screen.handle_key`, and preserved keyboard focus highlights (by recorded focus identity) across `rebuild_layout()` and `set_viewport()`.
  - Fixed `PreferencesScreen` fullscreen double-flip (toggle now goes through `GameSession.request_fullscreen()` only), Text Speed slider mapping (`20..200 cps` with far-right `Instant`), and immediate preference saving on slider changes.
  - Fixed `HistoryScreen` missing-glyph Unicode labels (`^ Up`, `v Down`, `[>]`), prevented wrapped entries from overlapping `Back`, made History rollback use the absolute backlog index (`_backlog_start_index()`), and fixed `TitleScreen` restart-on-start behavior while a game is in progress.
  - Synced `UIOverlay.hit_test_quick_action` with `UIOverlay.draw` visibility and updated `InputRouter` (via `GameSession.handle_input`) so left-clicking while `ui_hidden=True` unhides the UI without advancing or selecting hidden choices.

### Removed

- Removed legacy `packages/eager-core`, `packages/eager-script`, `packages/eager-runtime`, and `packages/eager-graphics` workspace packages (merged into `packages/eager`).
- Removed `protocols.py` (`ProviderRegistry`, `entry_points("eager.providers")`, and session/UI/screen/compositor bridging protocols) and `headless.py` (`NullStage`, `NullUI`, `NullScreenManager`).
- Removed the `pil` rendering backend with `PILPlayer`/`BasePlayer` (only the Pyglet player and Null renderer remain) and the Miniaudio audio backend and `TerminalPlayer` (the Pyglet audio backend plus Null are the only audio paths); the render benchmark's `--preset` flag is now an accepted deprecated no-op.
- Removed `[theme]` `ProjectConfig` parsing (superseded): current `ProjectConfig` has no theme fields and a `[theme]` section in `game.toml` is ignored — the user guide's "no `[theme]`" statement is the source of truth.
- Removed composite/layered sprite expression support from the current renderer path (0.8.0 claim superseded): expressions such as `base+uniform+smile` are not split or layered by the Pyglet renderer; `CharacterConfig.resolve_expression()` performs a single (normalized) alias lookup, so only a single expression/alias per character element is supported.
- Removed AST/graph serialization helpers: per-node `to_dict()`/`from_dict()`/`to_json()`/`from_json()` (and `graph.to_dict`/`to_json`/`from_dict`/`from_json`) from the 0.9.0 era are gone — AST nodes carry no serialization helpers.
- Removed the collapsed `eager.core` submodule files (`dispatcher`, `input`, `persistent`, `preferences`, `unlocks`, `i18n`, `backlog`, `ui_state`, `characters`, `exceptions`, `easing`, `timeline` — symbols survive at their consolidated homes) and deleted `lighting.py`, `theme.py`, `timing.py`, and `watcher.py` outright, along with the particle system (`eager_graphics.particles`, `ParticleEmitter`/`ParticleStampLUT`, `draw_particles`) and the screen-space lightmap (`render_lightmap`), NVL mode (`~ nvl` hook, `UIState.nvl_entries`), and the full i18n catalog API (`TranslationCatalog`/`TranslationManager`, `extract_catalog`/`merge_catalog`/`validate_catalog`, `compute_beat_id` — only the minimal `TranslationTable` remains). The flat `ParsedCondJump`/`ParsedLocalJump` AST nodes were likewise replaced by hierarchical `IfBlockNode` + IR `CondJump`/`LocalJump`.
- Removed trimmed `eager` CLI subcommands (`build`, `i18n extract`/`check`, `inspect`, `render`, and the `eager-script` `parse`/`graph` commands); the remaining subcommands are `run`, `play`, `check`, `test-run`, and `new`.
- Removed LSP transports and editor features: `eager-script-lsp` is now stdio-only (`--tcp`/`--ws`/`--host`/`--port` and the `--check` batch mode are gone — use `eager check`/`eager test-run` for headless validation), and project-wide rename, code actions/quick fixes, inlay hints, the color picker/decorator provider, call hierarchy, and "Warp & Play" code lenses were dropped (`features.py` exposes only `compute_hover`, `compute_definition`, `compute_references`, `compute_document_symbols`, `compute_workspace_symbols`, `compute_diagnostics`, `compute_completions`, `compute_semantic_tokens`, `compute_folding_ranges`, and `compute_document_links` — the VS Code `eager.warpAndPlay` command and `eager play --warp` remain).
- Removed immediate-mode UI widgets (`Button`/`Label`/`Slider`/`Grid`/`SaveSlotButton`/`WidgetAdapter` and the `eager.ui.screens` package), replaced by the `UINode` layout tree in the single `eager.ui.screens` module.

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

[Unreleased]: https://github.com/CooperElektrik/Eager/compare/v0.10.0...HEAD
[0.10.0]: https://github.com/CooperElektrik/Eager/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/CooperElektrik/Eager/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/CooperElektrik/Eager/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/CooperElektrik/Eager/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/CooperElektrik/Eager/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/CooperElektrik/Eager/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/CooperElektrik/Eager/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/CooperElektrik/Eager/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/CooperElektrik/Eager/compare/97609c1...v0.2.0
[0.1.0]: https://github.com/CooperElektrik/Eager/commit/97609c1
