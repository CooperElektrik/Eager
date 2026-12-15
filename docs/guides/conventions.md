# Conventions & Sharp Edges

This page collects the small, load-bearing conventions that cut across the
engine: where saves live, how assets resolve, which names are reserved, what
the validator codes mean, and how invalid enum spellings are treated. Each
rule below is implemented behaviour, not aspiration — several of them will
surprise you if you assume the opposite.

## Save paths and slots

- **Default save directory** is `$XDG_DATA_HOME/eager/<slug>/` when
  `XDG_DATA_HOME` is set (on all platforms); otherwise `%LOCALAPPDATA%/eager/<slug>/`
  (falling back to `~/AppData/Local/eager/<slug>/`) on Windows,
  `~/Library/Application Support/eager/<slug>/` on macOS, and
  `~/.local/share/eager/<slug>/` on Linux/other POSIX systems. Pass
  `save_dir=` to `GameSession` to override.
- **Slug derivation:** the slugified `[game] title` from `game.toml` when a
  config is available (a bare `GameSession(path)` auto-loads the sibling
  `game.toml`, so this now applies there too); otherwise the slugified
  project-directory name for a `main.es` entry script, else the slugified
  entry-script stem, else `default`. The same title therefore means shared
  saves between `eager run` and embedding hosts.
- The save directory is **created on every `GameSession` construction**
  (and slot writes are atomic via `<slot>.json.tmp` → fsync → replace).
- **Slot names are sanitised silently** (characters other than
  alphanumerics, `-`, `_` are deleted, not rejected; an all-invalid name
  becomes `slot`). The names `persistent` and `preferences` are reserved
  and raise `StorageError`. Rotating slots are `quick_1..5` and `auto_1..5`
  by default; the Save/Load UI exposes `slot_1..slot_30` (6 per page × 5
  pages) plus the Quick/Auto tabs.
- **Screenshots** go to `<save_dir>/screenshots/`; with the Null renderer
  (headless) there is no frame to capture, so a silent 1×1 transparent PNG
  is written instead.

## Assets

- **Extensions are tried extensionless-first**, in this order:
  images `""`, `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`;
  audio `""`, `.ogg`, `.wav`, `.mp3`, `.flac`, `.opus`, `.m4a`;
  video `""`, `.mp4`, `.webm`, `.mkv`, `.avi`, `.mov`. An extensionless
  file on disk therefore wins over the same stem with an extension.
- **Oversample (`@2x`/`@3x`/`@4x`):** a plain reference now resolves a
  shipped HiDPI file — writing `classroom` in the script finds
  `classroom@2x.png`; the explicit `@2x` suffix in the reference is no
  longer required. Plain candidates keep priority: `@2x`/`@3x`/`@4x`
  variants are appended after all plain candidates, so a plain file always
  wins over its oversampled siblings. The Pyglet renderer also reads the
  suffix as a scale multiplier when drawing.
- The asset index is **case-insensitive** (a lowercased relative path is
  indexed alongside the real one; on a case collision the first file
  walked wins — collision behaviour is unspecified, so avoid shipping
  `Foo.png` and `foo.png` side by side).
- **Dotfiles are excluded** from the inventory/index entirely.
- A missing asset at **runtime** is not an error: the Pyglet asset
  resolver draws a procedurally generated placeholder texture (MD5-hued,
  bordered) so the game keeps running. `eager check --assets` is where
  missing references are reported.
- **Character ids and emotions are lowercased** for lookup: speaker names
  resolve case-insensitively by id or display name, `@character` ids are
  stored lowercased, and emotion/expression names are matched lowercased
  (including expression aliases from `@character` declarations).

### `check_assets` extraction rules (brief)

`eager.script.assets.extract_asset_references` walks the graph (including
`@if` branches and inline-choice bodies) and collects: background/image/
video hooks via `HOOK_SCHEMA` (`~ video` → `AssetKind.VIDEO`,
`~ crossfade_bgm` included as an audio reference), character hooks and
dialogue emotions (skipping `narrator`/empty speakers), `@character`
`side_image` attributes, `{voice:…}` dialogue voices, and audio
hooks by channel/track. Any identifier containing interpolation
(`[var]`/`{expr}`) is **skipped**, as is the literal id `none`. With
`check_unused=True`, on-disk files with known extensions that no reference
resolves to are reported as unused.

## Enum spelling policies

| Enum | Unknown value policy |
|---|---|
| `TransitionKind.from_str` | Normalises `-`→`_`, logs a warning, and returns `cut` for unknown values. (The validator is stricter than the runtime here.) |
| `Anchor.from_str` | Aliases `top`/`bottom`/`left`/`right`/`middle`, then **raises** `ValueError`. |
| `ScaleMode.from_str` | Normalises `-`→`_`, aliases `cover` → `crop`, then **raises** `ValueError`. |
| Easing names (`get_easing`) | `None` → `linear`; unknown raises `ValueError` — both `~ move` and `~ camera` catch it, log a warning, and fall back to `ease_in_out_quad`. See [Staging](../user-guide/staging-and-effects.md#easings). |

## Reserved / internal names (brief)

Avoid using these as your own ids: slot names `persistent`/`preferences`;
thumbnail asset ids `__thumb_<slot>`; stage internals `bg_main`,
`bg_incoming`, `__builtin_color_rect__`, `__screen_fade__`,
`__screen_flash__`; the internal audio pseudo-channel `music_xfade`;
anonymous-scene ids `<scene_id>__anon_<n>` (generated for inline choices).
Scene ids containing `__anon_` interact with save-recovery auto-unlock —
prefer plain ids for authored scenes.

## Environment variables

There are **no `EAGER_*` variables read in `src/`** — the only `EAGER_*`
name in the tree is packaging's `EAGER_PYINSTALLER_MODE` (read by
`packaging/eager.spec`, set by `build_export.py --onefile`). The real
environment surface is:

- `XDG_DATA_HOME` — save-directory root (see above).
- `DISPLAY` — gates the X11 `xrdb -query` DPI probe in the Pyglet player.
- `GDK_SCALE`, `QT_SCALE_FACTOR`, `GDK_DPI_SCALE` — Linux HiDPI UI scale
  inputs for the Pyglet player.
- `SOURCE_DATE_EPOCH` — Debian changelog date in packaging (else a fixed
  epoch; deterministic either way).

## Validator diagnostic codes

| Code | Severity | Meaning |
|---|---|---|
| `E_DUPLICATE_LABEL` | error | Two scenes (or labels) share an id. |
| `E_UNDEFINED_LABEL` | error | A jump/call/choice targets a scene that does not exist. |
| `E_INVALID_EXPR` | error | An expression fails to compile against the whitelist. |
| `E_UNMATCHED_BRANCH` | error | `@elif`/`@else` without a matching `@if`, `@elif` after `@else`, or a second `@else`. |
| `E_UNCLOSED_IF` | error | An `@if` block is never closed by `@end`. |
| `E_PREAMBLE_STMT` | error | An executable statement (dialogue, `-`/`/`, `$`, choice, jump, `@input`, `@rollback`, `@if`) appears before the first scene. |
| `E_MISPLACED_DIRECTIVE` | error | `@default`/`@character` appears after the first scene label. |
| `W_UNRETURNED_CALL` | warning | A `>>` call whose subroutine never returns with `<<`. |
| `W_UNUSED_LABEL` | warning | A scene is never referenced by any jump/call/choice. |
| `W_UNREACHABLE_LABEL` | warning | A scene cannot be reached from the entry scene. |
| `W_CYCLE` | warning | A cycle of jumps/calls among scenes. |
| `W_INVALID_HOOK_ARG` | warning | A hook argument fails its `HOOK_SCHEMA` type check. |
| `W_DUPLICATE_CHARACTER` | warning | Duplicate `@character` id; the later definition wins. |
| `W_INVALID_CHOICE_TIMEOUT` | warning | Choice `timeout` is `<= 0` and will be ignored at runtime. |

## Developer tooling in `scripts/` and friends

- `scripts/analyze_deps.py` — static (AST-based) per-module report of what
  each module defines and imports, for dependency audits.
- `scripts/concat_py.py` — concatenates the repo's `.py` files into a
  single labelled file (for eyeballing / LLM context).
- `scripts/install_pillow_simd.py` — builds and swaps in Pillow-SIMD in
  place of regular Pillow (the two are mutually exclusive; there is no
  `software-simd` extra).
- `packages/eager/benchmarks/render_benchmark.py` — render benchmark
  harness; its `--preset` flag is a deprecated no-op.
- `examples/run_demo.py` and `examples/after_the_bell/run_demo.py` —
  launchers for the bundled demos (the latter is the reference embedding
  host for [Embedding & Runtime](embedding-and-runtime.md)).
