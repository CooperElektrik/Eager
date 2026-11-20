# Getting Started

This guide walks you through creating, running, and validating your first visual novel with Eager.

## 1. Create a New Project

Scaffold a starter project:

```bash
uv run eager new my_story
```

A new project has the following layout:

```text
my_story/
├── game.toml            # Project title, window size, and entry script
├── main.es              # Main screenplay file
└── assets/
    ├── bg/              # Background images
    ├── characters/      # Character sprite expressions
    └── audio/           # Music, sound effects, ambient, and voice
```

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
