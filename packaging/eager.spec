# -*- mode: python -*-
"""PyInstaller spec for building standalone Eager exports.

Defaults to ``onedir`` mode (``dist/eager/`` with ``_internal/``).  Set
``EAGER_PYINSTALLER_MODE=onefile`` (or pass ``--onefile`` to
``packaging/build_export.py``) to build a single-file executable instead.

Run from the repo root::

    uv run --with pyinstaller python -m PyInstaller packaging/eager.spec --noconfirm
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from PyInstaller.building.api import COLLECT, EXE, PYZ  # type: ignore[import]
from PyInstaller.building.build_main import Analysis  # type: ignore[import]
from PyInstaller.utils.hooks import collect_submodules  # type: ignore[import]

# ---------------------------------------------------------------------------
# Build mode & Paths
# ---------------------------------------------------------------------------

BUILD_MODE = os.environ.get("EAGER_PYINSTALLER_MODE", "onedir").strip().lower()
if BUILD_MODE not in ("onedir", "onefile"):
    raise ValueError(f"Unsupported EAGER_PYINSTALLER_MODE: {BUILD_MODE!r}")

# PyInstaller spec files define SPECPATH (the spec's directory), not __file__.
_spec_dir = globals().get("SPECPATH") or str(Path(__file__).resolve().parent)
REPO_ROOT = str(Path(_spec_dir).resolve().parent)

SRC_DIRS = [
    os.path.join(REPO_ROOT, "packages", "eager", "src"),
    os.path.join(REPO_ROOT, "packages", "eager-script-lsp", "src"),
]

EXAMPLES_DIR = os.path.join(REPO_ROOT, "examples")
ASSETS_DIR = os.path.join(EXAMPLES_DIR, "assets")
LOCALES_DIR = os.path.join(EXAMPLES_DIR, "locales")
DEMO_STORY = os.path.join(EXAMPLES_DIR, "demo_story.es")

TEMPLATE_DIR = os.path.join(
    REPO_ROOT, "packages", "eager", "src", "eager", "template"
)

# ---------------------------------------------------------------------------
# Hidden imports
#
# Several backends and players are resolved lazily via PEP 562 ``__getattr__``
# in ``eager.ui``, ``eager.backends.renderers``, and ``eager.backends.audio``.
# PyInstaller's static analyzer cannot see those, so we declare all Eager
# modules explicitly alongside targeted ``collect_submodules`` hooks.
# ---------------------------------------------------------------------------

EAGER_HIDDEN_IMPORTS: list[str] = [
    "eager",
    # Core
    "eager.core",
    "eager.core.assets",
    "eager.core.audio",
    "eager.core.events",
    "eager.core.hooks",
    "eager.core.layout",
    "eager.core.saves",
    "eager.core.state",
    "eager.core.storage",
    "eager.core.text",
    "eager.core.types",
    # Script
    "eager.script",
    "eager.script.assets",
    "eager.script.ast",
    "eager.script.expr",
    "eager.script.graph",
    "eager.script.includes",
    "eager.script.ir",
    "eager.script.lexer",
    "eager.script.parser",
    "eager.script.tokens",
    "eager.script.validator",
    # VM
    "eager.vm",
    "eager.vm.runtime",
    "eager.vm.store",
    # Stage
    "eager.stage",
    "eager.stage.compositor",
    "eager.stage.controllers",
    "eager.stage.director",
    # UI (pyglet_player is lazy-loaded via __getattr__)
    "eager.ui",
    "eager.ui.components",
    "eager.ui.layout",
    "eager.ui.pyglet_player",
    "eager.ui.screens",
    "eager.ui.theme",
    # Session & CLI
    "eager.session",
    "eager.session.input_router",
    "eager.session.pacing",
    "eager.session.saves",
    "eager.cli",
    "eager.cli.__main__",
    # Backends (lazy-loaded via __getattr__)
    "eager.backends",
    "eager.backends.types",
    "eager.backends.audio",
    "eager.backends.audio.pyglet",
    "eager.backends.renderers",
    "eager.backends.renderers.null",
    "eager.backends.renderers.pyglet",
]

BACKEND_HIDDEN_IMPORTS: list[str] = [
    "pyglet",
    *collect_submodules("pyglet.window"),
    *collect_submodules("pyglet.gl"),
    *collect_submodules("pyglet.font"),
    *collect_submodules("pyglet.image.codecs"),
    *collect_submodules("pyglet.media"),
    # Pillow is a pyglet image-codec dependency (no direct engine import):
    # without PIL pyglet only registers PNG/DDS decoders and JPEG/WebP/GIF/BMP
    # assets fail to load. Verified headlessly vs pyglet 2.1.16, PIL absent.
    "PIL",
    "PIL.Image",
    "PIL.PngImagePlugin",
    "PIL.JpegImagePlugin",
    "PIL.WebPImagePlugin",
]

hiddenimports: list[str] = list(
    dict.fromkeys(
        [
            *EAGER_HIDDEN_IMPORTS,
            *collect_submodules("eager"),
            *BACKEND_HIDDEN_IMPORTS,
        ]
    )
)

# ---------------------------------------------------------------------------
# Excludes & Binary Pruning
# ---------------------------------------------------------------------------

excludes: list[str] = [
    # GUI / packaging tools never used by Eager
    "tkinter",
    "_tkinter",
    "tcl",
    "tk",
    # Test / debug / build stdlib modules
    "unittest",
    "doctest",
    "pdb",
    "bdb",
    "pydoc",
    "test",
    "lib2to3",
    "ensurepip",
    "venv",
    "pip",
    "setuptools",
    "wheel",
    "pkg_resources",
    "distutils",
    "pytest",
    # Unused Pillow plugins & GUI bridges
    "PIL.ImageTk",
    "PIL.ImageQt",
    "PIL.TiffImagePlugin",
    "PIL.TiffTags",
    "PIL.EpsImagePlugin",
    "PIL.PdfImagePlugin",
    "PIL.PdfParser",
    "PIL.PsdImagePlugin",
    "PIL.GifImagePlugin",
    # Unused bundled extlibs (media codecs are kept: runtime may need them)
    "pyglet.extlibs",
]

DROP_BINARIES: tuple[str, ...] = (
    "libstdc++.so",
    "libgcc_s.so",
    "libdrm.so",
)

# ---------------------------------------------------------------------------
# Data files
# ---------------------------------------------------------------------------

datas: list[tuple[str, str]] = []

if os.path.isdir(ASSETS_DIR):
    datas.append((ASSETS_DIR, "examples/assets"))

if os.path.isdir(LOCALES_DIR):
    datas.append((LOCALES_DIR, "examples/locales"))

if os.path.isfile(DEMO_STORY):
    datas.append((DEMO_STORY, "examples"))

if os.path.isdir(TEMPLATE_DIR):
    datas.append((TEMPLATE_DIR, "eager/template"))

# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

a = Analysis(
    [os.path.join(REPO_ROOT, "packages", "eager", "src", "eager", "cli", "__main__.py")],
    pathex=SRC_DIRS,
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
    optimize=1,
)

if sys.platform.startswith("linux"):
    def _keep_binary(entry: tuple[Any, ...]) -> bool:
        return not any(os.path.basename(entry[0]).startswith(prefix) for prefix in DROP_BINARIES)

    a.binaries = type(a.binaries)([entry for entry in a.binaries if _keep_binary(entry)])
    if hasattr(a, "symlinks"):
        a.symlinks = type(a.symlinks)([entry for entry in a.symlinks if _keep_binary(entry)])

pyz = PYZ(a.pure)

if BUILD_MODE == "onefile":
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        name="eager",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=True,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="eager",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=True,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        contents_directory="_internal",
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="eager",
    )
