# Project Configuration & Distribution

## Installing Eager

The core `eager` package has no dependencies. For the graphical player
(Pyglet window; Pillow is pulled in as a Pyglet codec dependency — it is
required to decode JPEG/WebP/GIF and similar formats, while PNG works
without it), install the `gui` extra:

```bash
pip install "eager[gui]"
# or, from a local checkout:
uv sync   # workspace environment
```

`eager[gui]` pulls in `pyglet>=2.0` and `pillow>=10.0.0` (Pillow for the
codec reason above — verified: without it, Pyglet registers only
DDS/PNG decoders and shipped JPEG/WebP assets fail to load). Headless runs
(`--backend null`, `eager test-run`) need neither.

## `game.toml` Configuration

Place a `game.toml` file in your project root to configure your game's
metadata, window dimensions, and presentation defaults. Only the sections
below are parsed (`ProjectConfig.load` in `eager/script/ast.py`); unknown
keys and unknown sections are silently ignored.

```toml
[game]
title = "My First Visual Novel"
version = "0.1.0"
author = "Your Name"
entry_script = "main.es"

[window]
width = 1920
height = 1080
scale_mode = "letterbox"

[scenes]
prologue = "classroom_day"

[scenes.train_route]
background = "train_evening"
transition = "crossfade"
duration = 0.9

[extensions]
custom_hooks = { roll_check = "Roll a luck check", arcade_challenge = "Launch the arcade screen" }
computed_vars = ["club_points", "inventory"]
```

### Defaults

| Field | Default |
|---|---|
| `game.title` | `Untitled Project` |
| `game.version` | `0.1.0` |
| `game.author` | `Anonymous` |
| `game.entry_script` | `main.es` |
| `window.width` | `1920` |
| `window.height` | `1080` |
| `window.scale_mode` | `letterbox` |
| `scenes.<id>.transition` | `crossfade` |
| `scenes.<id>.duration` | `0.5` |

### `[game]`

- `title` — used as the window title by the graphical player.
- `version`, `author` — metadata only; they do not affect runtime behaviour.
- `entry_script` — entry `.es` file (see "Entry script resolution" below).

### `[window]` and `scale_mode`

`width`/`height` set the virtual stage size (1920x1080 by default).
`scale_mode` selects how the virtual stage maps to the window. The core
`ScaleMode` enum (`eager/core/types.py`) has exactly five values:
`letterbox`, `stretch`, `crop`, `fit_width`, `fit_height`.

`cover` is **not** a `ScaleMode` value. It is accepted as an alias in
CLI/game.toml values and mapped to `crop` by the CLI
(`eager run --scale-mode cover`, and a `cover` value coming from
`game.toml` through that code path). Prefer spelling `crop` in
`game.toml` if you construct `ScaleMode(...)` yourself.

As a fallback, `scale_mode` may also be set under `[presentation]` or
`[stage]`, and a `[window] scale_mode` always wins over both. The fallback
is **whole-dict shadowing**, not per-key: the loader takes the
`[presentation]` table if it is non-empty, otherwise `[stage]` — so a
`[presentation]` table that exists but does not set `scale_mode` shadows a
`[stage] scale_mode` entirely (the default `letterbox` then applies):

```toml
[presentation]
scale_mode = "stretch"
```

### `[scenes]`

Per-scene default backgrounds, keyed by scene id. The table form requires
`background`; `transition` defaults to `"crossfade"` and `duration` to
`0.5`. A bare string is shorthand for a table naming only that background,
with those same defaults:

```toml
[scenes]
prologue = "classroom_day"          # bare-string shorthand

[scenes.train_route]                 # table form
background = "train_evening"         # required in table form
transition = "crossfade"             # optional, default "crossfade"
duration = 0.9                       # optional, default 0.5 (seconds)
```

### `[extensions]`

`custom_hooks` and `computed_vars` only *declare* names (with optional
descriptions); they do not bind any behaviour. Each accepts either a list
of names or a table mapping names to descriptions, parsed by
`_parse_extension_map`:

```toml
[extensions]
custom_hooks = ["roll_check"]                          # list form
computed_vars = { club_points = "Points earned in club scenes" }  # table form
```

Runtime binding is still manual, in Python, via
`GameSession.register_hook(...)` and `GameSession.bind_computed(...)`
(see `examples/after_the_bell/run_demo.py`). Declaring a hook in
`game.toml` only makes it a known hook name for validation
(`eager check`); without a Python handler it does nothing.

### Entry script resolution

When the target is a project directory, the entry script is resolved as:

1. `[game] entry_script` if set, else `main.es`;
2. if that file does not exist, the alphabetically-first `*.es` file in
   the directory;
3. if there is no `*.es` file at all, an error is raised.

One ordering sharp edge: an `entry_script` that traverses outside the
project directory (e.g. `../elsewhere.es`) **raises** (`ValueError` from
the path-traversal guard) before the step-2 fallback is even considered —
it does not silently fall back to the alphabetically-first script.

If `game.toml` is missing entirely, all defaults above apply. If the
target is a single `.es` file, that file is used directly (a sibling
`game.toml`, if present, is still loaded for config).

### `[theme]`

Optional `[theme]` table (or `theme = "theme.toml"` / `"theme.json"` relative to `game.toml`) configures `ThemeSpec.from_dict(...)` overrides (colors such as `accent_color`, `panel_fill`, `text_color`, and font/layout sizes) for built-in UI screens.

### What `game.toml` does not configure

There are **no** `[characters]`, `[assets]`, `[audio]`, or `[locale]` sections — they would be silently ignored. Characters are declared in the screenplay itself with `@character` directives, and the active locale is chosen via `--locale`, preferences, or `GameSession.set_locale(...)` (see "Localization" below).

---

## Localization (i18n)

Locale tables live at `locales/<locale>.json`. Discovery in `GameSession` checks `locales/` next to or inside `asset_dir` first, falling back to `<script_dir>/locales/` if neither exists (or when `asset_dir` is unset). Extract or validate tables with `eager i18n extract <script> -o locales/ja.json` and `eager i18n check <script>`, and launch with `eager run <script> --locale ja`. The format is a **flat** JSON object mapping the English source string to its translation:

```json
{
  "Catch the coastal train before sunset": "日没前の海沿いの電車に乗る"
}
```

Nested metadata wrappers (e.g. a top-level `"strings"` object) are not
supported: the loader (`load_locale_table` in `eager/core/storage.py`)
keeps only top-level string→string entries, and a missing or malformed
file falls back to the source text.

At runtime, `GameSession` loads the table for the locale stored in
preferences and installs it as the VM's translate function, so dialogue
and choices are translated by their source text. Use
`session.available_locales()` to list discovered locales (always includes
`en`, plus one entry per `locales/*.json` file) and
`session.set_locale("ja")` to switch and persist the choice.

The canonical example is
`examples/after_the_bell/locales/ja.json` (in the repository root).
The demo story's Vietnamese table is flat in the same way:
`examples/locales/vi.json`. Note: no CLI flag or bundled launcher currently
selects `vi` (the example launchers expose no locale switch for it); it is
reachable only from code via `session.set_locale("vi")` or a hand-edited
`preferences.json`.

---

## Bundling & Distribution

### Standalone Executables & Installers

To build a standalone executable (no Python installation required for players), Windows Inno Setup installer, or Debian `.deb` package, use `packaging/build_export.py` from the repository root:

```bash
# Install PyInstaller in your active environment first
uv pip install pyinstaller

# Build standalone directory for the current platform (auto-detected
# from sys.platform: windows on Windows, debian on Linux)
python packaging/build_export.py

# Naming this host's own platform explicitly is fine; naming the other
# platform is an error (PyInstaller only builds for the host)
python packaging/build_export.py --platform windows --output dist/windows  # on Windows
python packaging/build_export.py --platform debian --output dist/debian    # on Linux
```

Builds are **host-only**: PyInstaller produces binaries for the host
platform, so an explicit `--platform` that does not match the host
(`sys.platform`) errors out (exit 1) before any build work — the flag
selects post-processing (installer vs `.deb`), it does not cross-build.
Likewise, a missing `iscc` (Windows) or `dpkg-deb` (Debian) when that
packaging step is requested exits 1 rather than warning and succeeding.
The pre-build cleanup is scoped to the PyInstaller-owned `dist/eager/`
bundle dir and the `build/` workpath (PyInstaller's `--clean` handles its
own caches); it does **not** wipe the whole `dist/` tree. `--output`
values that overlap `dist/eager`, `dist/`, `build/`, or the repo root are
rejected before anything is deleted. The IR cache written for each
`.es` file now includes `graph.defaults` and `graph.preamble` alongside
the lowered instructions.

Additional `build_export.py` options:

- `--project-dir <dir>` — bundle a project directory instead of the
  bundled examples: copies its `game.toml`, `assets/`, `locales/`,
  `scripts/`, `fonts/` (whichever exist) and top-level `*.es` files.
- `--script <file.es>` — bundle a single `.es` file, its transitively
  `@include`d `.es` files, plus any sibling `assets/`, `locales/`, and
  `fonts/` directories.
- `--no-precompile-ir` — skip pre-compiling `.es` screenplays to
  `.es.ir.json` IR caches.
- `--font-dir <dir>` — additional bundled font directory, prioritised
  ahead of system fonts; repeatable.
- `--onefile` — single-file executable instead of the default `onedir`
  bundle with `_internal/`.

> **Limitation:** `--output` controls only the *application directory*.
> The Windows installer and the Debian `.deb` always go to their
> hardcoded locations — `dist/windows-installer/` and `dist/debian.deb`
> (via `dist/debian`) respectively — regardless of `--output`
> (`packaging/build_export.py`, `main()`).

See `packaging/README.md` for platform prerequisites (`iscc` for Windows installers, `dpkg-dev` for `.deb` packages) and for building a `.deb` standalone with `packaging/debian/stage_deb.py`, including the Debian `.desktop` launcher (`/usr/bin/eager-desktop`: `%f` opens the clicked `.es` file, a bare launch opens the shipped demo) and the spec's `SPECPATH`-based repo-root derivation via `uv run --with pyinstaller`.
