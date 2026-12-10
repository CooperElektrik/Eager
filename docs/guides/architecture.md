# Architecture

Eager is organized as a monorepo with strict architectural boundaries enforced by `import-linter` contracts:

```text
eager.core ──▶ eager.script ──▶ eager.vm ──▶ eager.stage ──▶ eager.ui ──▶ eager.session ──▶ eager.cli
     │               │                                           ▲              ▲
     │               └───────────────────────────────────────────┴──────────────┘
     │
     ├──▶ eager.backends (independent of vm, stage, ui, session, cli)
     │
     └──▶ eager-script-lsp (depends only on eager.core and eager.script)
```

## Invariants & boundaries

### Leaf independence
`eager.core` and `eager.script` are 100% dependency-free and headless.

### Headless VM & session
`eager.vm` and `eager.session` run headlessly with `NullRenderer` / `NullAudioBackend`.

### Direct submodule imports
Primitives are imported directly from submodules (`from eager.core.<module> import ...`) by preference. A few package-level names also exist (e.g. `eager.script.compile_expr`, `eager.backends.Frame`, `eager.ui.UIOverlay`, `eager.stage.CharacterConfig`); only the top-level `eager` and `eager.core` packages are bare.

### Safe expressions
Expression compilation (`compile_expr`) uses whitelisted AST evaluation with zero calls to Python's `eval()` or `exec()`.

## Script lowering

`@if` blocks are flattened into local-jump nodes. Inline choices are lowered into anonymous scenes named with a per-scene counter — `<scene_id>__anon_1`, `<scene_id>__anon_2`, … (with an extra `_2`/`_3`/… suffix appended via `anon_scene_id` in `eager.script.graph` if that name already exists) — with `SceneNode.is_anonymous = True`. `StoryVM.choose` pushes an `inline` `CallFrame`; jumping out of an anonymous scene discards this frame instead of returning.

## State and persistence

Rollback must restore story and UI/choice states together. `PersistentData` tracks global unlock/read states across runs and is never rolled back with normal checkpoints. Checkpoint serialization is standardized across `Checkpoint.to_dict()` and `Checkpoint.from_dict()`.

## Direct layer wiring & lifecycle notifications

`GameSession` wires `StageDirector`, `UIOverlay`, `ScreenManager`, and `AudioMixer` directly (using `NullRenderer` / `NullAudioBackend` when `headless=True` or `backend="null"`).

## AST nodes

The parsed AST nodes (`Parsed*` dataclasses in `eager.script.ast`) implement the runtime-checkable `AstNode` protocol (`line_number` / `start_col` / `end_col`) and each carries a string `type` discriminator (e.g. `"dialogue"`, `"choice_set"`, `"if_block"`). The `Parsed*` nodes themselves expose no `to_dict()` / `from_dict()` / `to_json()` / `from_json()` methods. Dict serialization exists only where it is implemented, e.g. `Vec2` / `Color` in `eager.core.types`, `ChoiceOption` in `eager.core.events`, and `Checkpoint` / `StorySnapshot` / `UIState` / `BacklogEntry` in `eager.core.state`.

## Exception hierarchies

Eager maintains clean domain exception hierarchies:

- `EagerCoreError` (`eager.core.types`) — base for core errors, with subclasses `AudioError`, `ColorParseError`, `StorageError`, `BackendError`, and `EagerGraphicsError`; `RenderError` and `AssetSecurityError` subclass `EagerGraphicsError` (and `RuntimeError` / `ValueError` respectively).
- `EagerScriptError` (`eager.script`, defined in `eager.script.ast`) — base for script-layer errors, with subclasses `ParseError` (`eager.script.ast`), `IncludeError` (`eager.script.includes`), and `ExprError` (`eager.script.expr`).
- `EagerRuntimeError` (`eager.vm.runtime`) — base for VM runtime errors, with subclass `StoryRuntimeError`.

For embedding a session in your own frontend (construction, per-frame loop, keybindings, pacing, saves, rollback, localization, screens, and customization hooks), see [Embedding & Runtime](embedding-and-runtime.md).

## Graphics layers

Stage elements render in virtual coordinates; UI elements draw in window pixels. Backends (`pyglet`) are optional lazy imports; `NullRenderer` and `NullAudioBackend` are always available with zero external dependencies.
