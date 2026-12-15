#!/usr/bin/env python3
"""Build standalone Eager exports for Windows and Debian.

Usage::

    python packaging/build_export.py                    # build onedir for current platform
    python packaging/build_export.py --onefile          # build single-file executable
    python packaging/build_export.py --platform windows --output dist/windows
    python packaging/build_export.py --platform debian  --output dist/debian

This script:

1. Runs PyInstaller against ``packaging/eager.spec`` (default: ``onedir`` mode
   with ``_internal/``; pass ``--onefile`` for a single-file executable).
2. Post-processes the output into a platform-specific layout:
   - Copies the executable and ``_internal/`` bundle into the output folder.
   - Copies data files (assets, locales, scripts/project) alongside it.
   - Stages bundled fonts first (before any system font fallback).
   - Pre-compiles ``.es`` screenplays into serialized IR caches (``.es.ir.json``).
3. (Optional) Packages an Inno Setup installer on Windows.
4. (Optional) Packages an FHS-compliant ``.deb`` on Debian/Ubuntu.

PyInstaller must be installed in the active environment (it is intentionally
not a project dependency — see AGENTS.md).
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_FILE = REPO_ROOT / "packaging" / "eager.spec"
FONT_EXTENSIONS = (".ttf", ".otf", ".ttc", ".woff", ".woff2")
# Written into every successful export dir; its presence marks a directory as
# a previous build_export output that is safe to replace on rebuild.
EXPORT_MARKER = ".eager-export"
EXPORT_MARKER_TEXT = "Eager export directory created by packaging/build_export.py; safe to rebuild.\n"


def _check_output_removable(output: Path, *, force: bool = False) -> None:
    """Refuse to let a rebuild delete a non-empty, unmarked ``--output`` dir.

    Deletion is allowed only when the directory does not exist, is empty,
    contains the ``.eager-export`` marker written by a previous successful
    build, or ``force`` (``--force``) was given.
    """
    if force or not output.exists():
        return
    if output.is_file() or output.is_symlink():
        print(
            f"error: --output {output} exists and is not a directory; "
            "refusing to replace it (pass --force to override).",
            file=sys.stderr,
        )
        raise SystemExit(1)
    try:
        entries = list(output.iterdir())
    except OSError as exc:
        print(
            f"error: --output {output} cannot be inspected ({exc}); refusing to build.",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc
    if not entries or (output / EXPORT_MARKER).is_file():
        return
    print(
        f"error: --output {output} is a non-empty directory without the "
        f"{EXPORT_MARKER!r} marker of a previous Eager export; refusing to "
        "delete it. Point --output at an empty/new directory, or pass "
        "--force to replace its contents.",
        file=sys.stderr,
    )
    raise SystemExit(1)


def _ensure_eager_on_sys_path() -> None:
    src_dir = str(REPO_ROOT / "packages" / "eager" / "src")
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)


def _run(cmd: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None) -> int:
    print("$ " + " ".join(cmd))
    return subprocess.call(cmd, cwd=str(cwd) if cwd else None, env=env)


def _ensure_pyinstaller() -> None:
    """Verify PyInstaller is available; give a helpful error if not."""
    import importlib.util

    if importlib.util.find_spec("PyInstaller") is None:
        print(
            "error: PyInstaller is not installed in this environment.\n"
            "Install it first:\n"
            "  uv pip install pyinstaller\n"
            "or:\n"
            "  pip install pyinstaller",
            file=sys.stderr,
        )
        raise SystemExit(1)


def _system_font_dirs() -> list[Path]:
    """Return OS-specific system font fallback directories."""
    if sys.platform.startswith("win"):
        windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        return [windir / "Fonts"]
    if sys.platform == "darwin":
        return [
            Path.home() / "Library" / "Fonts",
            Path("/Library/Fonts"),
            Path("/System/Library/Fonts"),
        ]
    return [
        Path.home() / ".local" / "share" / "fonts",
        Path("/usr/local/share/fonts"),
        Path("/usr/share/fonts"),
    ]


def resolve_font_paths(
    bundled_dirs: Sequence[Path],
    *,
    font_names: Sequence[str] = (),
    include_system_fallback: bool = True,
) -> list[Path]:
    """Resolve font files with bundled directories strictly prioritized over system fonts.

    Any font file discovered in *bundled_dirs* shadows a font of the same
    filename (case-insensitive) in later bundled directories or system fallback
    directories.  When *font_names* is empty, all bundled fonts are returned;
    system fallback directories are searched only for explicit *font_names* not
    already satisfied by *bundled_dirs*.
    """
    seen_names: set[str] = set()
    resolved: list[Path] = []
    wanted = {name.lower() for name in font_names}

    for folder in bundled_dirs:
        if not folder.is_dir():
            continue
        for cand in sorted(folder.rglob("*")):
            if not cand.is_file() or cand.suffix.lower() not in FONT_EXTENSIONS:
                continue
            key = cand.name.lower()
            stem_key = cand.stem.lower()
            if wanted and key not in wanted and stem_key not in wanted:
                continue
            if key not in seen_names:
                seen_names.add(key)
                resolved.append(cand)

    if include_system_fallback and wanted:
        missing = {
            w for w in wanted if w not in seen_names and all(p.stem.lower() != w for p in resolved)
        }
        if missing:
            for sys_dir in _system_font_dirs():
                if not sys_dir.is_dir():
                    continue
                for cand in sorted(sys_dir.rglob("*")):
                    if not cand.is_file() or cand.suffix.lower() not in FONT_EXTENSIONS:
                        continue
                    key = cand.name.lower()
                    stem_key = cand.stem.lower()
                    if (key in missing or stem_key in missing) and key not in seen_names:
                        seen_names.add(key)
                        resolved.append(cand)

    return resolved


def stage_bundled_fonts(
    output: Path,
    *,
    project_dir: Path | None = None,
    script: Path | None = None,
    extra_font_dirs: Sequence[Path] = (),
) -> list[Path]:
    """Copy bundled-first fonts into ``output/assets/fonts`` and return staged paths."""
    template_dir = REPO_ROOT / "packages" / "eager" / "src" / "eager" / "template"
    bundled_dirs: list[Path] = []
    if project_dir is not None:
        proj = project_dir.resolve()
        bundled_dirs.extend([proj / "fonts", proj / "assets" / "fonts", proj / "assets"])
    elif script is not None:
        scr = script.resolve()
        bundled_dirs.extend(
            [scr.parent / "fonts", scr.parent / "assets" / "fonts", scr.parent / "assets"]
        )
    else:
        examples_dir = REPO_ROOT / "examples"
        bundled_dirs.extend([examples_dir / "fonts", examples_dir / "assets" / "fonts"])

    bundled_dirs.extend(Path(d).resolve() for d in extra_font_dirs)
    bundled_dirs.extend([template_dir / "fonts", template_dir / "assets" / "fonts"])

    discovered = resolve_font_paths(bundled_dirs, include_system_fallback=False)
    if not discovered:
        return []

    target_fonts_dir = output / "assets" / "fonts"
    target_fonts_dir.mkdir(parents=True, exist_ok=True)
    staged: list[Path] = []
    for src in discovered:
        dst = target_fonts_dir / src.name
        if not dst.exists():
            shutil.copy2(src, dst)
        staged.append(dst)
    return staged


def _json_default(obj: Any) -> Any:
    if hasattr(obj, "value"):
        return obj.value
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.asdict(obj)
    if isinstance(obj, Path):
        return obj.as_posix()
    return str(obj)


def compile_script_ir_cache(es_path: Path, *, out_path: Path | None = None) -> Path:
    """Parse, lower, and serialize a screenplay's VM IR to ``<script>.es.ir.json``."""
    _ensure_eager_on_sys_path()
    from eager.script.graph import to_graph
    from eager.script.includes import parse_file

    resolved = es_path.resolve()
    raw_bytes = resolved.read_bytes()
    source_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    items = parse_file(resolved)
    graph = to_graph(items)

    def _serialize_value(value: Any) -> Any:
        # Recursive type-tagged serialization: nested dataclasses (choice
        # bodies, @if branches/bodies) keep their op tags so the loader can
        # reconstruct them faithfully (dataclasses.asdict drops the tags).
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return {
                "op": type(value).__name__,
                **{
                    f.name: _serialize_value(getattr(value, f.name))
                    for f in dataclasses.fields(value)
                },
            }
        if isinstance(value, (list, tuple)):
            return [_serialize_value(v) for v in value]
        if isinstance(value, dict):
            return {str(k): _serialize_value(v) for k, v in value.items()}
        return value

    def _serialize_item(item: Any) -> dict[str, Any] | Any:
        if dataclasses.is_dataclass(item) and not isinstance(item, type):
            return _serialize_value(item)
        return {"op": type(item).__name__, "value": item}

    payload: dict[str, Any] = {
        "format_version": 1,
        "source": resolved.name,
        "source_sha256": source_sha256,
        "entry": graph.entry,
        "characters": graph.characters,
        "defaults": [_serialize_item(item) for item in graph.defaults],
        "preamble": [_serialize_item(item) for item in graph.preamble],
        "nodes": {
            nid: {
                "id": node.id,
                "display_name": node.display_name,
                "line_number": node.line_number,
                "is_anonymous": node.is_anonymous,
                "speakers": list(node.speakers),
                "hooks": list(node.hooks),
                "body": [_serialize_item(item) for item in node.body],
                "instructions": [
                    {"op": type(instr).__name__, **dataclasses.asdict(instr)}
                    for instr in node.instructions
                ],
            }
            for nid, node in graph.nodes.items()
        },
        "edges": [
            {
                "source": edge.source,
                "target": edge.target,
                "kind": getattr(edge.kind, "value", edge.kind),
                "label": edge.label,
                "line_number": edge.line_number,
                "condition": edge.condition,
            }
            for edge in graph.edges
        ],
    }

    target = out_path or resolved.with_name(f"{resolved.name}.ir.json")
    target.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=_json_default) + "\n",
        encoding="utf-8",
    )
    return target


def precompile_scripts(export_dir: Path) -> list[Path]:
    """Pre-compile exported ``.es`` entry scripts into ``.es.ir.json`` caches."""
    _ensure_eager_on_sys_path()
    from eager.script.ast import resolve_project_entry

    compiled: list[Path] = []
    template_root = (export_dir / "eager" / "template").resolve()
    internal_root = (export_dir / "_internal").resolve()

    candidates: list[Path] = []
    if (export_dir / "game.toml").is_file():
        entry_path, _ = resolve_project_entry(export_dir)
        candidates.append(entry_path.resolve())

    for es_file in sorted(export_dir.rglob("*.es")):
        resolved = es_file.resolve()
        if resolved.is_relative_to(template_root) or resolved.is_relative_to(internal_root):
            continue
        if resolved not in candidates:
            candidates.append(resolved)

    for es_path in candidates:
        if es_path.is_file():
            compiled.append(compile_script_ir_cache(es_path))

    return compiled


def build_pyinstaller(
    platform: str,
    output: Path,
    *,
    project_dir: Path | None = None,
    script: Path | None = None,
    onefile: bool = False,
    precompile_ir: bool = True,
    font_dirs: Sequence[Path] = (),
    force: bool = False,
) -> Path:
    """Run PyInstaller and return the path to the built app directory."""
    dist_dir = REPO_ROOT / "dist"
    build_dir = REPO_ROOT / "build"
    bundle_dir = dist_dir / "eager"

    # Guard BEFORE any deletion: --output must not resolve to the PyInstaller
    # bundle dir (dist/eager), dist/, build/, or the repo root, otherwise the
    # scoped cleanup / output replacement below could delete the bundle (or
    # far more) before/without a successful build.
    resolved_output = output.resolve()
    resolved_bundle = bundle_dir.resolve()
    if (
        resolved_output in {dist_dir.resolve(), build_dir.resolve(), REPO_ROOT.resolve()}
        or resolved_output == resolved_bundle
        or resolved_output.is_relative_to(resolved_bundle)
    ):
        print(
            f"error: --output {output} resolves to {resolved_output}, which overlaps "
            f"the PyInstaller bundle/work directories under {REPO_ROOT}; refusing to build.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    # Guard BEFORE any deletion/build: a non-empty --output that is not a
    # previous export (no marker) must never be rmtree'd away.
    _check_output_removable(resolved_output, force=force)

    _ensure_pyinstaller()

    # Clean only the PyInstaller-owned bundle dir and the dedicated build/
    # workpath. PyInstaller's --clean (below) handles its own caches; never
    # wipe the whole dist/ tree (it may hold other exports/installers).
    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    if build_dir.exists():
        shutil.rmtree(build_dir)

    env = os.environ.copy()
    env["EAGER_PYINSTALLER_MODE"] = "onefile" if onefile else "onedir"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        str(SPEC_FILE),
        "--noconfirm",
        "--clean",
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(build_dir),
    ]

    rc = _run(cmd, env=env)
    if rc != 0:
        raise SystemExit(f"PyInstaller failed with exit code {rc}")

    exe_name = "eager.exe" if sys.platform.startswith("win") else "eager"

    # Create the platform-specific output folder.
    if output.exists():
        shutil.rmtree(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)

    if onefile:
        exe_path = dist_dir / exe_name
        if not exe_path.exists():
            raise SystemExit(f"expected PyInstaller output at {exe_path}, not found")
        shutil.copy2(exe_path, output / exe_name)
    else:
        bundle_dir = dist_dir / "eager"
        exe_path = bundle_dir / exe_name
        if not bundle_dir.is_dir() or not exe_path.exists():
            raise SystemExit(f"expected PyInstaller onedir output at {bundle_dir}, not found")
        shutil.copytree(bundle_dir, output, dirs_exist_ok=True, symlinks=True)

    if not sys.platform.startswith("win"):
        (output / exe_name).chmod(0o755)

    # Copy data files alongside the executable so the runtime can access them.
    template_src = REPO_ROOT / "packages" / "eager" / "src" / "eager" / "template"
    template_dst = (
        output / "_internal" / "eager" / "template"
        if not onefile
        else output / "template"
    )
    if template_src.exists() and not template_dst.exists():
        shutil.copytree(template_src, template_dst)

    if project_dir is not None:
        proj = project_dir.resolve()
        for item_name in ("game.toml", "assets", "locales", "scripts", "fonts"):
            src_item = proj / item_name
            if src_item.is_dir():
                shutil.copytree(src_item, output / item_name, dirs_exist_ok=True)
            elif src_item.is_file():
                shutil.copy2(src_item, output / item_name)
        for es_file in proj.glob("*.es"):
            shutil.copy2(es_file, output / es_file.name)
    elif script is not None:
        scr = script.resolve()
        if scr.exists():
            _ensure_eager_on_sys_path()
            from eager.script.includes import discover_includes

            included = discover_includes(scr, missing_ok=True) or [scr]
            for inc in included:
                try:
                    rel_path = inc.relative_to(scr.parent)
                except ValueError:
                    rel_path = Path(inc.name)
                dest = output / rel_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(inc, dest)
        for folder_name in ("assets", "locales", "fonts"):
            src_folder = scr.parent / folder_name
            if src_folder.is_dir():
                shutil.copytree(src_folder, output / folder_name, dirs_exist_ok=True)
    else:
        examples_dir = REPO_ROOT / "examples"
        assets_src = examples_dir / "assets"
        locales_src = examples_dir / "locales"
        demo_story_src = examples_dir / "demo_story.es"

        if assets_src.exists():
            shutil.copytree(assets_src, output / "examples" / "assets", dirs_exist_ok=True)
        if locales_src.exists():
            shutil.copytree(locales_src, output / "examples" / "locales", dirs_exist_ok=True)
        if demo_story_src.exists():
            (output / "examples").mkdir(parents=True, exist_ok=True)
            shutil.copy2(demo_story_src, output / "examples" / "demo_story.es")

    staged_fonts = stage_bundled_fonts(
        output,
        project_dir=project_dir,
        script=script,
        extra_font_dirs=font_dirs,
    )
    if staged_fonts:
        print(f"Staged {len(staged_fonts)} bundled font(s) into {output / 'assets' / 'fonts'}")

    if precompile_ir:
        compiled_ir = precompile_scripts(output)
        if compiled_ir:
            print(f"Pre-compiled {len(compiled_ir)} screenplay IR cache file(s)")

    # Mark the finished export so a later rebuild may safely replace it
    # (see _check_output_removable).
    (output / EXPORT_MARKER).write_text(EXPORT_MARKER_TEXT, encoding="utf-8")

    print(f"\nBuilt {platform} export at: {output}")
    return output


def package_windows(app_dir: Path, output: Path) -> None:
    """Wrap the Windows app dir into an Inno Setup installer (.exe)."""
    iss = REPO_ROOT / "packaging" / "windows" / "eager.iss"
    if not iss.exists():
        print(
            f"warning: Inno Setup script not found at {iss}; skipping installer",
            file=sys.stderr,
        )
        return

    iscc = shutil.which("iscc")
    if iscc is None:
        # This step was explicitly requested (called for a windows build);
        # silently skipping would report success without an installer.
        print(
            "error: 'iscc' (Inno Setup compiler) not found on PATH; "
            "cannot build the Windows installer",
            file=sys.stderr,
        )
        raise SystemExit(1)

    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        iscc,
        f"/DAppSourceDir={app_dir}",
        f"/DOutputDir={output}",
        str(iss),
    ]
    rc = _run(cmd)
    if rc != 0:
        raise SystemExit(f"Inno Setup failed with exit code {rc}")
    print(f"\nWindows installer at: {output}")


def package_debian(app_dir: Path, output: Path) -> None:
    """Wrap the Linux app dir into an FHS-compliant .deb package."""
    debian_dir = REPO_ROOT / "packaging" / "debian"
    if str(debian_dir) not in sys.path:
        sys.path.insert(0, str(debian_dir))
    from stage_deb import build_deb

    build_deb(app_dir, output)


def package_macos(app_dir: Path, output: Path) -> None:
    """Wrap the macOS app dir into a .app bundle and .dmg disk image."""
    macos_dir = REPO_ROOT / "packaging" / "macos"
    if str(macos_dir) not in sys.path:
        sys.path.insert(0, str(macos_dir))
    from stage_macos import build_macos_bundle

    dmg_path = build_macos_bundle(app_dir, output, create_dmg=True)
    print(f"\nmacOS disk image at: {dmg_path}")


def _resolve_package_output(platform: str, explicit_output: Path | None) -> Path:
    """Resolve installer / .deb / .dmg output path, honoring explicit --output."""
    if explicit_output is not None:
        if platform == "windows":
            return explicit_output.parent / f"{explicit_output.name}-installer"
        return explicit_output
    if platform == "windows":
        return REPO_ROOT / "dist" / "windows-installer"
    return REPO_ROOT / "dist" / platform


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build standalone Eager exports for Windows, Debian, and macOS."
    )
    parser.add_argument(
        "--platform",
        choices=["auto", "windows", "debian", "macos"],
        default="auto",
        help="Target platform (default: auto-detect from sys.platform).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output directory (default: dist/<platform>).",
    )
    parser.add_argument(
        "--project-dir",
        type=Path,
        default=None,
        help="Path to an Eager project directory (with game.toml/assets/locales) to bundle.",
    )
    parser.add_argument(
        "--script",
        type=Path,
        default=None,
        help="Path to a standalone .es script file to bundle.",
    )
    parser.add_argument(
        "--onefile",
        action="store_true",
        help="Build a single-file executable instead of the default onedir (_internal) bundle.",
    )
    parser.add_argument(
        "--no-precompile-ir",
        action="store_true",
        help="Skip pre-compiling .es screenplays to .es.ir.json IR caches.",
    )
    parser.add_argument(
        "--font-dir",
        type=Path,
        action="append",
        default=[],
        help="Additional bundled font directory to prioritize ahead of system fonts.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace a non-empty --output directory even if it has no "
        ".eager-export marker from a previous build.",
    )
    args = parser.parse_args(argv)

    # Detect platform. Builds are host-only: PyInstaller produces binaries
    # for the host platform, so an explicit --platform that does not match
    # sys.platform is an error (before any build/packaging work).
    if sys.platform.startswith("win"):
        host_platform = "windows"
    elif sys.platform.startswith("linux"):
        host_platform = "debian"
    elif sys.platform == "darwin":
        host_platform = "macos"
    else:
        host_platform = sys.platform

    if args.platform == "auto":
        platform = host_platform
        if platform not in ("windows", "debian", "macos"):
            print(f"warning: auto-detected platform '{platform}'; building generic export")
    else:
        platform = args.platform
        if platform != host_platform:
            print(
                f"error: --platform {platform} does not match host platform "
                f"{host_platform} (sys.platform={sys.platform!r}); "
                "Eager exports are host-only builds, refusing to continue.",
                file=sys.stderr,
            )
            raise SystemExit(1)

    output = args.output or (REPO_ROOT / "dist" / platform)

    app_dir = build_pyinstaller(
        platform,
        output,
        project_dir=args.project_dir,
        script=args.script,
        onefile=args.onefile,
        precompile_ir=not args.no_precompile_ir,
        font_dirs=args.font_dir,
        force=args.force,
    )

    pkg_out = _resolve_package_output(platform, args.output)
    if platform == "windows":
        package_windows(app_dir, pkg_out)
    elif platform == "debian":
        package_debian(app_dir, pkg_out)
    elif platform == "macos":
        package_macos(app_dir, pkg_out)

    print("\nDone.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
