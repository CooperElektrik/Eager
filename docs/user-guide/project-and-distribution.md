# Project Configuration & Distribution

## `game.toml` Configuration

Place a `game.toml` file in your project root to configure your game's metadata, window dimensions, and presentation defaults:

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
```

Additional supported fields in `ProjectConfig` include `scale_mode` (`letterbox`, `stretch`, `crop`, `fit_width`, `fit_height`, `cover`) and per-scene default backgrounds under `[scenes]`.

---

## Bundling & Distribution

### Standalone Executables & Installers

To build a standalone executable (no Python installation required for players), Windows Inno Setup installer, or Debian `.deb` package, use `packaging/build_export.py` from the repository root:

```bash
# Install PyInstaller in your active environment first
uv pip install pyinstaller

# Build standalone directory for the current platform
python packaging/build_export.py

# Target Windows or Debian/Ubuntu specifically
python packaging/build_export.py --platform windows --output dist/windows
python packaging/build_export.py --platform debian --output dist/debian
```

See `packaging/README.md` for platform prerequisites (`iscc` for Windows installers, `dpkg-dev` for `.deb` packages).
