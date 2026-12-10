# Eager Export / Build Tooling

This directory contains the build configuration for producing standalone Eager
exports for **Windows** and **Debian/Ubuntu**.

## Layout

```
packaging/
├── README.md                                  # this file
├── eager.spec                                 # PyInstaller spec (onedir default, optional onefile)
├── build_export.py                            # build orchestrator
├── windows/
│   └── eager.iss                              # Inno Setup installer script
└── debian/
    ├── stage_deb.py                           # FHS /opt/eager + /usr/bin/eager staging script
    ├── DEBIAN/
    │   ├── control                            # .deb package control metadata
    │   ├── postinst                           # updates MIME, desktop & icon caches
    │   └── postrm                             # cleans up MIME, desktop & icon caches
    └── usr/
        └── share/
            ├── applications/eager.desktop
            ├── doc/eager/copyright
            ├── icons/hicolor/
            │   ├── 256x256/apps/eager.png
            │   └── scalable/apps/eager.svg
            ├── lintian/overrides/eager
            └── mime/packages/eager.xml        # text/x-eager-script (*.es, weight=60)
```

## Prerequisites

PyInstaller is intentionally **not** a project dependency (see `AGENTS.md`).
The spec header documents the ephemeral invocation
`uv run --with pyinstaller python -m PyInstaller packaging/eager.spec --noconfirm`;
alternatively install it in the active environment before building:

```bash
uv pip install pyinstaller
# or
pip install pyinstaller
```

The spec derives the repository root from `SPECPATH` (the directory
PyInstaller sets for spec files), not from the current working directory,
so it can be invoked from anywhere. Builds are **host-only**: an explicit
`--platform` that does not match `sys.platform` exits 1 before any build
work (the flag selects installer vs `.deb` post-processing, it does not
cross-build). If the requested packaging tool is missing (`iscc` for
Windows, `dpkg-deb` for Debian), the build exits 1 rather than warning
and reporting success. `--output` values overlapping `dist/eager`,
`dist/`, `build/`, or the repo root are rejected before anything is
deleted; cleanup is scoped to the PyInstaller-owned `dist/eager/` bundle
dir and the `build/` workpath — the whole `dist/` tree is not wiped.

For Debian `.deb` packaging, `dpkg-deb` must be on `PATH` (installed by the
`dpkg-dev` package on Debian/Ubuntu).

For Windows Inno Setup packaging, `iscc` (Inno Setup compiler) must be on
`PATH`.

## Usage

Build for the current platform (default `onedir` bundle with `_internal/`):

```bash
python packaging/build_export.py
```

Build a single-file executable instead:

```bash
python packaging/build_export.py --onefile
```

Explicitly naming the host's own platform is fine:

```bash
python packaging/build_export.py --platform windows --output dist/windows  # on Windows
python packaging/build_export.py --platform debian --output dist/debian    # on Linux
```

`--platform` defaults to `auto`, detected from `sys.platform` (`windows`
on Windows, `debian` on Linux; anything else builds a generic export with
a warning). Naming the *other* platform is an error (host-only builds, see
Prerequisites). Additional `build_export.py` options:

- `--project-dir <dir>` — bundle a project directory (its `game.toml`,
  `assets/`, `locales/`, `scripts/`, `fonts/` and top-level `*.es` files)
  instead of the bundled examples.
- `--script <file.es>` — bundle one `.es` file plus sibling `assets/`,
  `locales/`, and `fonts/` directories. Sibling `.es` files are **not**
  copied, so `@include` of a sibling file breaks in `--script` exports —
  use `--project-dir` for multi-file projects.
- `--no-precompile-ir` — skip pre-compiling `.es` files to `.es.ir.json`
  IR caches.
- `--font-dir <dir>` — extra bundled font directory, prioritised ahead of
  system fonts; repeatable.

Build a `.deb` standalone from an existing PyInstaller app directory
(`--app-dir` is required; `--output` is the staging base and the package
is written to `<output>.deb`; `--lintian` runs
`lintian --display-info --pedantic` afterwards if available):

```bash
python packaging/debian/stage_deb.py --app-dir dist/debian --output dist/debian --lintian
```

The PyInstaller spec selects its mode from the `EAGER_PYINSTALLER_MODE`
environment variable (`onedir` by default, `onefile` for a single-file
executable; `build_export.py --onefile` sets it for you). Because several
backends/players are loaded lazily, the spec declares explicit hidden
imports (all `eager.*` submodules via `collect_submodules("eager")`, plus
`pyglet.window`/`gl`/`font`/`codecs` and core Pillow plugins) and excludes
unused GUI/test/build modules (e.g. `tkinter`, `unittest`, `pip`,
`setuptools`, `pytest`, and unused Pillow plugins such as
`PIL.ImageTk`).

### Output

- **`dist/<platform>/`** — standalone application directory containing the
  `eager` executable, `_internal/` runtime directory (in `onedir` mode),
  bundled fonts, pre-compiled `.es.ir.json` IR caches, and project/example assets.
- **`dist/windows-installer/`** — Inno Setup `.exe` installer (Windows only).
- **`dist/debian.deb`** — FHS-compliant Debian package (Debian/Ubuntu only).

Note the limitation: `--output` controls only the application directory.
The installer and `.deb` destinations are hardcoded in `build_export.py`
to `dist/windows-installer/` and `dist/debian.deb` (via `dist/debian`)
respectively, whatever `--output` says.

## How it works

1. `build_export.py` invokes PyInstaller against `packaging/eager.spec`
   (defaulting to `onedir` with `optimize=1`, `upx=False`, and targeted
   exclusions).
2. Data files, bundled-first fonts (`assets/fonts/`), and pre-compiled `.es.ir.json`
   IR caches are staged alongside the executable.
3. On Windows, Inno Setup wraps the directory into a `.exe` installer with
   `HKA` `.es` file associations and `_internal` upgrade cleanup.
4. On Debian, `packaging/debian/stage_deb.py` stages the bundle under `/opt/eager/`
   with a `/usr/bin/eager` wrapper, desktop/MIME/icon assets, DEP-5 `copyright`,
   `changelog.Debian.gz`, `Installed-Size`, `DEBIAN/md5sums`, and builds via
   `dpkg-deb --build --root-owner-group`.
   The architecture is detected from the host (not hardcoded), the package
   version comes from `eager.__version__` (falling back to the static
   `DEBIAN/control` value), and the changelog date comes from
   `SOURCE_DATE_EPOCH` when set, else a fixed epoch — deterministic either
   way. The desktop entry launches `/usr/bin/eager-desktop`: with a file
   (`%f`) it runs that `.es` file, and a bare launch from a menu (no file)
   opens the shipped demo story instead of failing.

The pre-compiled `.es.ir.json` caches include `graph.defaults` and
`graph.preamble` alongside the lowered instructions. The render
benchmark's `--preset` flag is accepted as a deprecated no-op (the `pil`
backend it once configured has been removed; only the Pyglet and Null
backends remain).
