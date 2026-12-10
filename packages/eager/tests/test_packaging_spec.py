"""Tests for PyInstaller spec integrity, export optimization, and platform packaging."""

from __future__ import annotations

import gzip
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
    build_main_mod.__dict__["Analysis"] = FakeAnalysis
    api_mod = types.ModuleType("PyInstaller.building.api")
    api_mod.__dict__["PYZ"] = FakePYZ
    api_mod.__dict__["EXE"] = FakeEXE
    api_mod.__dict__["COLLECT"] = FakeCOLLECT
    utils_pkg = types.ModuleType("PyInstaller.utils")
    hooks_mod = types.ModuleType("PyInstaller.utils.hooks")
    hooks_mod.__dict__["collect_submodules"] = fake_collect_submodules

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

    # PyInstaller defines SPECPATH (spec dir), not __file__; provide it like
    # a real PyInstaller run (the __file__ fallback is exercised by ruff only).
    ns: dict[str, Any] = {
        "__file__": str(SPEC_PATH),
        "SPECPATH": str(SPEC_PATH.parent),
        "__name__": "eager_spec",
    }
    exec(compile(SPEC_PATH.read_text(encoding="utf-8"), str(SPEC_PATH), "exec"), ns)  # noqa: S102
    ns["_recorded"] = recorded
    return ns


def test_eager_spec_hiddenimports_match_walk_packages(monkeypatch: pytest.MonkeyPatch) -> None:
    ns = _eval_eager_spec(monkeypatch)
    assert ns["REPO_ROOT"] == str(REPO_ROOT)
    spec_text = SPEC_PATH.read_text(encoding="utf-8")
    assert "uv run --with pyinstaller python -m PyInstaller" in spec_text
    assert "os.getcwd()" not in spec_text
    assert "SPECPATH" in spec_text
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
    for hook_pkg in (
        "eager",
        "pyglet.window",
        "pyglet.gl",
        "pyglet.font",
        "pyglet.image.codecs",
        "pyglet.media",
    ):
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
        "pyglet.extlibs",
    ):
        assert excluded in analysis_kw["excludes"]
    # Media codecs must not be excluded: pyglet loads them at runtime.
    for kept in ("pyglet.media.codecs.ffmpeg", "pyglet.media.codecs.gstreamer"):
        assert kept not in analysis_kw["excludes"]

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
        '@character alice "Alice"\n'
        "@default seen_intro = 0\n"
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
    # graph.defaults / graph.preamble must be serialized into the payload.
    assert len(data["defaults"]) == 1
    assert data["defaults"][0]["op"] == "ParsedDefault"
    assert data["defaults"][0]["name"] == "seen_intro"
    assert data["defaults"][0]["expr_src"] == "0"
    preamble_ops = [item["op"] for item in data["preamble"]]
    assert "ParsedCharacter" in preamble_ops
    assert "ParsedDefault" in preamble_ops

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
    # Shortcuts + [Run] launch the shipped demo from the install dir.
    assert iss_text.count("demo_story.es") >= 3
    assert 'Parameters: "run ""{app}\\examples\\demo_story.es"""' in iss_text
    assert 'WorkingDir: "{app}"' in iss_text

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
    assert f"Architecture: {stage_deb._detect_architecture()}" in staged_control
    assert f"Version: {eager.__version__}" in staged_control
    changelog_text = gzip.decompress(
        (staging / "usr" / "share" / "doc" / "eager" / "changelog.Debian.gz").read_bytes()
    ).decode("utf-8")
    # Deterministic date: fixed epoch when SOURCE_DATE_EPOCH is unset.
    assert "-0000" in changelog_text
    assert "1767225600" not in changelog_text  # epoch renders as RFC date, not raw
    assert f"({eager.__version__}-1)" in changelog_text
    # Desktop launcher opens %f, falling back to the demo when bare.
    launcher = staging / "usr" / "bin" / "eager-desktop"
    assert launcher.is_file()
    launcher_text = launcher.read_text(encoding="utf-8")
    assert "/opt/eager/examples/demo_story.es" in launcher_text
    assert 'exec /usr/bin/eager run "$@"' in launcher_text
    desktop_text = (
        DEBIAN_DIR / "usr" / "share" / "applications" / "eager.desktop"
    ).read_text(encoding="utf-8")
    assert "Exec=/usr/bin/eager-desktop %f" in desktop_text
    assert "MimeType=text/x-eager-script;" in desktop_text

    if shutil.which("dpkg-deb") is not None:
        deb_path = stage_deb.build_deb(fake_app, tmp_path / "deb_pkg")
        assert deb_path is not None and deb_path.is_file()
        # Verify app_dir == output_dir (as called by build_export.py) does not recurse
        deb_same = stage_deb.build_deb(fake_app, fake_app)
        assert deb_same is not None and deb_same.is_file()


def test_build_export_guards_and_missing_tools(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    build_export = _load_module_from_path("eager_build_export_test", BUILD_EXPORT_PATH)

    # --output resolving to the PyInstaller bundle dir must fail BEFORE deleting.
    bundle_sentinel = REPO_ROOT / "dist" / "eager" / "sentinel.txt"
    created_bundle = not (REPO_ROOT / "dist" / "eager").exists()
    if created_bundle:
        bundle_sentinel.parent.mkdir(parents=True, exist_ok=True)
    bundle_sentinel.write_text("keep-me", encoding="utf-8")
    try:
        with pytest.raises(SystemExit) as excinfo:
            build_export.build_pyinstaller("debian", REPO_ROOT / "dist" / "eager")
        assert excinfo.value.code == 1
        assert bundle_sentinel.read_text(encoding="utf-8") == "keep-me"
    finally:
        if created_bundle:
            shutil.rmtree(REPO_ROOT / "dist" / "eager", ignore_errors=True)
            bundle_sentinel.unlink(missing_ok=True)

    # Missing iscc / dpkg-deb are hard errors when packaging was requested.
    monkeypatch.setattr(build_export.shutil, "which", lambda _name: None)
    with pytest.raises(SystemExit) as excinfo:
        build_export.package_windows(tmp_path, tmp_path / "installer")
    assert excinfo.value.code == 1

    stage_deb = _load_module_from_path(
        "eager_stage_deb_missing_test", DEBIAN_DIR / "stage_deb.py"
    )
    with pytest.raises(SystemExit) as excinfo:
        stage_deb.build_deb(tmp_path, tmp_path / "pkg")
    assert excinfo.value.code == 1

    # A non-empty --output without a previous export's marker must be refused
    # before anything is deleted; --force (or the marker) lets the guard pass.
    scratch = tmp_path / "scratch_project"
    scratch.mkdir()
    sentinel = scratch / "keep-me.txt"
    sentinel.write_text("do-not-delete", encoding="utf-8")

    def _fail_after_guard() -> None:
        # Sentinel exit code proving execution got past the output guard.
        raise SystemExit(2)

    monkeypatch.setattr(build_export, "_ensure_pyinstaller", _fail_after_guard)
    with pytest.raises(SystemExit) as excinfo:
        build_export.build_pyinstaller("debian", scratch)
    assert excinfo.value.code == 1
    assert sentinel.read_text(encoding="utf-8") == "do-not-delete"

    # --force bypasses the marker guard (reaches the PyInstaller check).
    with pytest.raises(SystemExit) as excinfo:
        build_export.build_pyinstaller("debian", scratch, force=True)
    assert excinfo.value.code == 2
    assert sentinel.read_text(encoding="utf-8") == "do-not-delete"

    # A directory carrying the export marker (previous build) also passes.
    (scratch / build_export.EXPORT_MARKER).write_text("previous export\n", encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo:
        build_export.build_pyinstaller("debian", scratch)
    assert excinfo.value.code == 2
    assert sentinel.read_text(encoding="utf-8") == "do-not-delete"

    # An empty output directory passes without --force.
    empty_out = tmp_path / "empty_out"
    empty_out.mkdir()
    with pytest.raises(SystemExit) as excinfo:
        build_export.build_pyinstaller("debian", empty_out)
    assert excinfo.value.code == 2

    # --platform mismatch vs the host is an error before packaging.
    mismatch = "windows" if sys.platform.startswith("linux") else "debian"
    if sys.platform.startswith(("linux", "win")):
        with pytest.raises(SystemExit) as excinfo:
            build_export.main(["--platform", mismatch])
        assert excinfo.value.code == 1
