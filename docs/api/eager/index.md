# eager

Unified visual novel engine package (`import eager`).

## Layers

- `eager.core` — dependency-free primitives, events, saves, state, assets
- `eager.script` — dependency-free screenplay parser, AST, expressions, scene graph, validator, project config
- `eager.vm` — headless `StoryVM` and PRNG
- `eager.stage` — `Stage`, `StageCompositor`, `StageDirector`
- `eager.ui` — `UIOverlay`, `ScreenManager`, `BasePlayer`, `PygletPlayer`
- `eager.session` — `GameSession` orchestrator
- `eager.backends` — `NullRenderer`, `PygletRenderer`, `NullAudioBackend`, `PygletAudioBackend`
- `eager.cli` — unified `eager` CLI
