"""Tests for PyInstaller spec integrity, export optimization, and platform packaging."""

from __future__ import annotations

import importlib.util
import json
import pkgutil
import re
import shutil
import sys
import types
from pathlib import Path
from typing import Any

import pytest

import eager

REPO_ROOT = Path(__file__).resolve().parents[3]
SPEC_PATH = REPO_ROOT / "packaging" / "eager.spec"
BUILD_EXPORT_PATH = REPO_ROOT / "packaging" / "build_export.py"
ISS_PATH = REPO_ROOT / "packaging" / "windows" / "eager.iss"
DEBIAN_DIR = REPO_ROOT / "packaging" / "debian"


def _load_module_from_path(name: str, path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _eval_eager_spec(
    monkeypatch: pytest.MonkeyPatch,
    *,
    build_mode: str | None = None,
    platform: str = "linux",
) -> dict[str, Any]:
    """Execute ``packaging/eager.spec`` with lightweight PyInstaller stub classes."""
    recorded: dict[str, Any] = {
        "collect_submodules_calls": [],
        "analysis_kwargs": None,
        "exe_kwargs": None,
        "collect_kwargs": None,
    }

    class FakeTOC(list[Any]):
        pass

    class FakeAnalysis:
        def __init__(self, scripts: list[str], **kwargs: Any) -> None:
            recorded["analysis_kwargs"] = {"scripts": scripts, **kwargs}
            self.scripts = scripts
            self.pure: list[Any] = []
            self.binaries = FakeTOC(
                [
                    ("libstdc++.so.6", "/usr/lib/libstdc++.so.6", "BINARY"),
                    ("libgcc_s.so.1", "/usr/lib/libgcc_s.so.1", "BINARY"),
                    ("libdrm.so.2", "/usr/lib/libdrm.so.2", "BINARY"),
                    ("libtiff.so.6", "/usr/lib/libtiff.so.6", "BINARY"),
                    ("liblcms2.so.2", "/usr/lib/liblcms2.so.2", "BINARY"),
                    ("libGL.so.1", "/usr/lib/libGL.so.1", "BINARY"),
                ]
            )
            self.zipfiles: list[Any] = []
            self.datas: list[Any] = kwargs.get("datas", [])

    class FakePYZ:
        def __init__(self, pure: Any) -> None:
            self.pure = pure

    class FakeEXE:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            recorded["exe_kwargs"] = {"args": args, **kwargs}

    class FakeCOLLECT:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            recorded["collect_kwargs"] = {"args": args, **kwargs}

    def fake_collect_submodules(package: str) -> list[str]:
        recorded["collect_submodules_calls"].append(package)
        return [package]

    pyinstaller_pkg = types.ModuleType("PyInstaller")
    building_pkg = types.ModuleType("PyInstaller.building")
    build_main_mod = types.ModuleType("PyInstaller.building.build_main")
    build_main_mod.Analysis = FakeAnalysis  # type: ignore[attr-defined]
    api_mod = types.ModuleType("PyInstaller.building.api")
    api_mod.PYZ = FakePYZ  # type: ignore[attr-defined]
    api_mod.EXE = FakeEXE  # type: ignore[attr-defined]
    api_mod.COLLECT = FakeCOLLECT  # type: ignore[attr-defined]
    utils_pkg = types.ModuleType("PyInstaller.utils")
    hooks_mod = types.ModuleType("PyInstaller.utils.hooks")
    hooks_mod.collect_submodules = fake_collect_submodules  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "PyInstaller", pyinstaller_pkg)
    monkeypatch.setitem(sys.modules, "PyInstaller.building", building_pkg)
    monkeypatch.setitem(sys.modules, "PyInstaller.building.build_main", build_main_mod)
    monkeypatch.setitem(sys.modules, "PyInstaller.building.api", api_mod)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils", utils_pkg)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", hooks_mod)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.chdir(REPO_ROOT)

    if build_mode is None:
        monkeypatch.delenv("EAGER_PYINSTALLER_MODE", raising=False)
    else:
        monkeypatch.setenv("EAGER_PYINSTALLER_MODE", build_mode)

    ns: dict[str, Any] = {"__file__": str(SPEC_PATH), "__name__": "eager_spec"}
    exec(compile(SPEC_PATH.read_text(encoding="utf-8"), str(SPEC_PATH), "exec"), ns)  # noqa: S102
    ns["_recorded"] = recorded
    return ns


def test_eager_spec_hiddenimports_match_walk_packages(monkeypatch: pytest.MonkeyPatch) -> None:
    ns = _eval_eager_spec(monkeypatch)
    eager_hidden = set(ns["EAGER_HIDDEN_IMPORTS"])
    all_hidden = set(ns["hiddenimports"])

    discovered = {"eager"} | {
        mod.name for mod in pkgutil.walk_packages(eager.__path__, prefix="eager.")
    }

    missing = discovered - eager_hidden
    stale = {m for m in eager_hidden if m.startswith("eager") and m not in discovered}
    assert not missing, f"Modules missing from eager.spec EAGER_HIDDEN_IMPORTS: {sorted(missing)}"
    assert not stale, f"Stale eager.* modules in eager.spec EAGER_HIDDEN_IMPORTS: {sorted(stale)}"
    assert discovered <= all_hidden

    for removed in (
        "eager.ui.screens.builtin",
        "eager.ui.screens.screen",
        "eager.ui.screens.widgets",
    ):
        assert removed not in all_hidden

    for plugin in ("PIL.PngImagePlugin", "PIL.JpegImagePlugin", "PIL.WebPImagePlugin"):
        assert plugin in all_hidden

    recorded = ns["_recorded"]
    for hook_pkg in ("eager", "pyglet.window", "pyglet.gl", "pyglet.font", "pyglet.image.codecs"):
        assert hook_pkg in recorded["collect_submodules_calls"]


def test_eager_spec_onedir_default_optimization_and_pruning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ns = _eval_eager_spec(monkeypatch, platform="linux")
    recorded = ns["_recorded"]

    analysis_kw = recorded["analysis_kwargs"]
    assert analysis_kw["optimize"] == 1
    for excluded in (
        "tkinter",
        "unittest",
        "PIL.ImageTk",
        "pyglet.media.codecs.ffmpeg",
        "pyglet.media.codecs.gstreamer",
        "pyglet.extlibs",
    ):
        assert excluded in analysis_kw["excludes"]

    # Default onedir mode: EXE uses exclude_binaries=True + _internal, COLLECT is invoked
    exe_kw = recorded["exe_kwargs"]
    assert exe_kw["exclude_binaries"] is True
    assert exe_kw["contents_directory"] == "_internal"
    assert exe_kw["upx"] is False
    assert recorded["collect_kwargs"] is not None
    assert recorded["collect_kwargs"]["upx"] is False

    # Linux DROP_BINARIES strips libstdc++/libgcc_s/libdrm while keeping libGL and Pillow DT_NEEDED libs
    remaining_bins = {entry[0] for entry in ns["a"].binaries}
    assert remaining_bins == {"libGL.so.1", "libtiff.so.6", "liblcms2.so.2"}


def test_eager_spec_onefile_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    ns = _eval_eager_spec(monkeypatch, build_mode="onefile")
    recorded = ns["_recorded"]
    assert recorded["collect_kwargs"] is None
    assert recorded["exe_kwargs"].get("exclude_binaries") is None
    assert recorded["exe_kwargs"]["upx"] is False


def test_build_export_ir_cache_and_bundled_fonts(tmp_path: Path) -> None:
    build_export = _load_module_from_path("eager_build_export_test", BUILD_EXPORT_PATH)

    # 1. Precompiled IR cache generation
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "game.toml").write_text(
        '[game]\ntitle = "IR Test"\nentry_script = "main.es"\n',
        encoding="utf-8",
    )
    (proj / "main.es").write_text(
        '## Start --- start\nNarrator: Hello world.\n? Next (end)\n## End --- end\nNarrator: Bye.\n',
        encoding="utf-8",
    )
    compiled = build_export.precompile_scripts(proj)
    assert len(compiled) == 1
    ir_file = compiled[0]
    assert ir_file.name == "main.es.ir.json"
    data = json.loads(ir_file.read_text(encoding="utf-8"))
    assert data["format_version"] == 1
    assert data["entry"] == "start"
    assert "start" in data["nodes"]
    assert len(data["nodes"]["start"]["instructions"]) >= 2

    # 2. Bundled-first font lookup
    bundled = tmp_path / "bundled_fonts"
    fallback = tmp_path / "system_fonts"
    bundled.mkdir()
    fallback.mkdir()
    (bundled / "GameSans.ttf").write_bytes(b"bundled-font")
    (fallback / "GameSans.ttf").write_bytes(b"system-font")
    (fallback / "FallbackOnly.otf").write_bytes(b"system-only")

    resolved = build_export.resolve_font_paths(
        [bundled, fallback],
        font_names=["GameSans.ttf", "FallbackOnly.otf"],
        include_system_fallback=False,
    )
    assert resolved == [bundled / "GameSans.ttf", fallback / "FallbackOnly.otf"]

    export_out = tmp_path / "export"
    export_out.mkdir()
    staged = build_export.stage_bundled_fonts(export_out, extra_font_dirs=[bundled])
    assert staged == [export_out / "assets" / "fonts" / "GameSans.ttf"]
    assert staged[0].read_bytes() == b"bundled-font"


def test_windows_inno_setup_and_debian_packaging(tmp_path: Path) -> None:
    # Inno Setup checks
    iss_text = ISS_PATH.read_text(encoding="utf-8")
    uuid_match = re.search(
        r"^AppId=\{\{([0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-4[0-9A-Fa-f]{3}-[89ABab][0-9A-Fa-f]{3}-[0-9A-Fa-f]{12})\}$",
        iss_text,
        flags=re.MULTILINE,
    )
    assert uuid_match is not None, "eager.iss must declare a valid v4 UUID as AppId={{<uuid>}"
    for required in (
        "PrivilegesRequired=lowest",
        "PrivilegesRequiredOverridesAllowed=dialog commandline",
        "ArchitecturesAllowed=x64compatible",
        "ArchitecturesInstallIn64BitMode=x64compatible",
        "Compression=lzma2/ultra64",
        "CloseApplications=yes",
        "ChangesAssociations=yes",
        "[InstallDelete]",
        'Name: "{app}\\_internal"',
        'Name: "{app}\\_internal\\__pycache__"',
        "Root: HKA; Subkey: \"Software\\Classes\\.es\"",
    ):
        assert required in iss_text

    # Debian static metadata checks
    control_text = (DEBIAN_DIR / "DEBIAN" / "control").read_text(encoding="utf-8")
    assert "example.com" not in control_text
    for script_name in ("postinst", "postrm"):
        script_text = (DEBIAN_DIR / "DEBIAN" / script_name).read_text(encoding="utf-8")
        assert "update-mime-database" in script_text
        assert "update-desktop-database" in script_text

    mime_xml = (DEBIAN_DIR / "usr" / "share" / "mime" / "packages" / "eager.xml").read_text(
        encoding="utf-8"
    )
    assert 'type="text/x-eager-script"' in mime_xml
    assert '<glob pattern="*.es" weight="60"/>' in mime_xml

    copyright_txt = (DEBIAN_DIR / "usr" / "share" / "doc" / "eager" / "copyright").read_text(
        encoding="utf-8"
    )
    assert "copyright-format/1.0/" in copyright_txt
    assert (DEBIAN_DIR / "usr" / "share" / "lintian" / "overrides" / "eager").is_file()
    assert (DEBIAN_DIR / "usr" / "share" / "applications" / "eager.desktop").is_file()
    assert (
        DEBIAN_DIR / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "eager.png"
    ).is_file()
    assert (
        DEBIAN_DIR / "usr" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "eager.svg"
    ).is_file()

    # Debian FHS staging + optional dpkg-deb build
    stage_deb = _load_module_from_path("eager_stage_deb_test", DEBIAN_DIR / "stage_deb.py")
    fake_app = tmp_path / "app"
    (fake_app / "_internal").mkdir(parents=True)
    (fake_app / "eager").write_bytes(b"#!/bin/sh\necho eager\n")
    (fake_app / "_internal" / "libpython3.11.so").write_bytes(b"elf")

    staging = tmp_path / "deb_out" / "staging"
    stage_deb.stage_debian_tree(fake_app, staging)
    assert (staging / "opt" / "eager" / "eager").is_file()
    assert (staging / "opt" / "eager" / "_internal" / "libpython3.11.so").is_file()
    assert (staging / "usr" / "bin" / "eager").is_file()
    assert not (staging / "usr" / "bin" / "_internal").exists()
    assert (staging / "DEBIAN" / "md5sums").is_file()
    assert (staging / "usr" / "share" / "doc" / "eager" / "changelog.Debian.gz").is_file()
    staged_control = (staging / "DEBIAN" / "control").read_text(encoding="utf-8")
    assert "Installed-Size:" in staged_control

    if shutil.which("dpkg-deb") is not None:
        deb_path = stage_deb.build_deb(fake_app, tmp_path / "deb_pkg")
        assert deb_path is not None and deb_path.is_file()
        # Verify app_dir == output_dir (as called by build_export.py) does not recurse
        deb_same = stage_deb.build_deb(fake_app, fake_app)
        assert deb_same is not None and deb_same.is_file()
