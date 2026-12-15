"""Tests for packaging/macos/stage_macos.py and packaging/build_export.py."""

from __future__ import annotations

import importlib.util
import plistlib
import sys
from pathlib import Path
from typing import Any


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


REPO_ROOT = Path(__file__).resolve().parents[4]


def test_stage_macos_creates_app_bundle_and_info_plist(tmp_path: Path) -> None:
    stage_macos = _load_module(
        "eager_test_stage_macos", REPO_ROOT / "packaging" / "macos" / "stage_macos.py"
    )
    app_dir = tmp_path / "dist_app"
    app_dir.mkdir()
    (app_dir / "eager").write_text("#!/bin/sh\necho hi\n", encoding="utf-8")

    out_base = tmp_path / "out" / "Eager"
    bundle = stage_macos.build_macos_bundle(app_dir, out_base, create_dmg=False)
    assert bundle == out_base.with_suffix(".app").resolve()
    assert (bundle / "Contents" / "MacOS" / "eager").is_file()
    plist_path = bundle / "Contents" / "Info.plist"
    assert plist_path.is_file()
    with plist_path.open("rb") as fh:
        plist = plistlib.load(fh)
    assert plist["CFBundleName"] == "Eager"
    assert plist["CFBundleExecutable"] == "eager"
    assert plist["NSHighResolutionCapable"] is True


def test_build_export_resolve_package_output_and_script_includes(tmp_path: Path) -> None:
    build_export = _load_module(
        "eager_test_build_export", REPO_ROOT / "packaging" / "build_export.py"
    )
    custom = tmp_path / "custom" / "my_build"
    assert build_export._resolve_package_output("windows", custom) == (
        tmp_path / "custom" / "my_build-installer"
    )
    assert build_export._resolve_package_output("debian", custom) == custom
    assert build_export._resolve_package_output("macos", custom) == custom
    assert build_export._resolve_package_output("windows", None) == (
        REPO_ROOT / "dist" / "windows-installer"
    )
    assert build_export._resolve_package_output("macos", None) == (REPO_ROOT / "dist" / "macos")

    # Verify discover_includes finds @included sibling scripts for --script bundling
    sub = tmp_path / "chapters"
    sub.mkdir()
    inc = sub / "ch1.es"
    inc.write_text("## Ch1 --- ch1\nNarrator: Hello.\n", encoding="utf-8")
    main_es = tmp_path / "main.es"
    main_es.write_text('## Start --- start\n@include "chapters/ch1.es"\n', encoding="utf-8")

    from eager.script.includes import discover_includes

    found = discover_includes(main_es, missing_ok=True)
    assert [p.resolve() for p in found] == [main_es.resolve(), inc.resolve()]
