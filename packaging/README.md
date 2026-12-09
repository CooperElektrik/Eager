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
Install it in the active environment before building:

```bash
uv pip install pyinstaller
# or
pip install pyinstaller
```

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

Build for a specific platform:

```bash
python packaging/build_export.py --platform windows --output dist/windows
python packaging/build_export.py --platform debian --output dist/debian
```

### Output

- **`dist/<platform>/`** — standalone application directory containing the
  `eager` executable, `_internal/` runtime directory (in `onedir` mode),
  bundled fonts, pre-compiled `.es.ir.json` IR caches, and project/example assets.
- **`dist/windows-installer/`** — Inno Setup `.exe` installer (Windows only).
- **`dist/debian.deb`** — FHS-compliant Debian package (Debian/Ubuntu only).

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
