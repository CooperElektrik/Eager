# Getting Started

This guide walks you through creating, running, and validating your first visual novel with Eager.

## 1. Create a New Project

Scaffold a starter project:

```bash
uv run eager new my_story
```

A new project has the following layout (the packaged template copied by `eager new`):

```text
my_story/
├── game.toml            # Project title, window size, and entry script
├── main.es              # Main screenplay file
└── assets/
    ├── CREDITS.md       # Asset credits file
    ├── audio/           # Music / sound effects (empty placeholder in the template)
    ├── bg/              # Background images (e.g. classroom.jpg)
    └── characters/
        └── guide/       # Character sprite expressions (default.png, smile.png, surprised.png)
```

(If the packaged template is unavailable, `eager new` falls back to creating `assets/characters/`, `assets/bg/`, and `assets/audio/` plus minimal `game.toml` / `main.es` files.)

---

## 2. Run Your Visual Novel

Launch the project directory directly (defaults to the Pyglet OpenGL renderer):

```bash
uv run eager run my_story
```

You can also run a standalone `.es` file directly, or use the headless `null` backend:

```bash
# Graphical window (Pyglet)
uv run eager run my_story/main.es

# Headless simulation (no window required)
uv run eager run my_story/main.es --backend null --max-steps 50
```

---

## 3. Validate Before Sharing

Check your screenplay syntax, scene links, and referenced assets:

```bash
uv run eager check my_story --assets
```

Run an automated playthrough across all choice branches without opening a window:

```bash
uv run eager test-run my_story/main.es --all-paths
```

---

## 4. CLI Flag Reference

### Global options (before the subcommand)

| Flag | Values / default | Description |
|------|------------------|-------------|
| `--version` | — | Print `eager <version>` and exit |
| `--log-level` | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` (default `WARNING`) | Logging verbosity |
| `-v`, `--verbose` | flag | Enable debug logging (equivalent to `--log-level DEBUG`) |

### `eager run [target]`

| Flag | Values / default | Description |
|------|------------------|-------------|
| `target` (positional) | default `.` | Path to a `.es` file or a project directory |
| `--backend` | `pyglet` \| `null` (default `pyglet`) | Render backend; `null` runs headlessly with no window |
| `--asset-dir` | path (default: `assets/` next to the script, if it exists) | Override the asset directory |
| `--no-audio` | flag | Disable audio (use the null audio backend; also automatic for `--backend null`) |
| `--scale-mode` | `letterbox` \| `stretch` \| `crop` \| `fit_width` \| `fit_height` \| `cover` (default: project's `scale_mode` from `game.toml`) | Window scaling mode for the Pyglet player |
| `--skip-title` | flag | Skip showing the title screen before play |
| `--uncapped` | flag | Run the Pyglet player without a frame-rate cap |
| `--max-steps` | integer (default `2000`) | Maximum steps for the headless (`--backend null`) loop |
| `--choice` | integer (default `0`) | Choice index preferred by the headless loop; only used with `--backend null`. If that index is not among the enabled options, the first enabled option is chosen instead |

### `eager check <script>`

| Flag | Values / default | Description |
|------|------------------|-------------|
| `script` (positional) | required | Path to a `.es` file or a project directory |
| `--assets` | flag | Also verify that referenced assets exist on disk |
| `--asset-dir` | path (default: `assets/` next to the script, if it exists) | Override the asset directory used with `--assets` |
| `--strict-hooks` | flag | Warn about unknown hooks (custom hooks must be declared in `game.toml`) |

Without `--assets`, `eager check` validates screenplay syntax, scene reachability, and links. With `--assets`, missing files are reported as `MISSING ASSET:` lines.

### `eager test-run <script>`

| Flag | Values / default | Description |
|------|------------------|-------------|
| `script` (positional) | required | Path to a `.es` file or a project directory |
| `--all-paths` | flag | Explore all choice branches instead of a single first-choice playthrough |
| `--max-steps` | integer (default `5000`) | Maximum steps per simulated path |
| `--max-paths` | integer (default `1000`) | Maximum number of paths explored with `--all-paths` (ignored without it) |

### `eager new <name>`

Creates a new project directory named `<name>` from the packaged template (see the layout in section 1).
