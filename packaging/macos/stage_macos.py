"""Stage a macOS .app bundle and optional .dmg disk image from a PyInstaller export."""

from __future__ import annotations

import argparse
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

__all__ = ["build_macos_bundle", "main"]


def _detect_version(default: str = "0.10.0") -> str:
    try:
        from eager import __version__

        return __version__
    except Exception:  # noqa: BLE001
        return default


def build_macos_bundle(app_dir: Path, output: Path, *, create_dmg: bool = True) -> Path:
    """Create ``<output>.app`` (and optionally ``<output>.dmg``) from *app_dir*.

    Returns the path to the ``.dmg`` when *create_dmg* is True, otherwise the
    ``.app`` bundle directory.
    """
    src_dir = app_dir.resolve()
    if not src_dir.is_dir():
        raise FileNotFoundError(f"App directory not found: {src_dir}")

    out_base = output.resolve()
    app_bundle = out_base.with_suffix(".app")
    if app_bundle.exists():
        shutil.rmtree(app_bundle)

    contents_dir = app_bundle / "Contents"
    macos_dir = contents_dir / "MacOS"
    resources_dir = contents_dir / "Resources"
    contents_dir.mkdir(parents=True, exist_ok=True)
    resources_dir.mkdir(parents=True, exist_ok=True)

    shutil.copytree(src_dir, macos_dir, symlinks=True)

    version = _detect_version()
    plist_data = {
        "CFBundleName": "Eager",
        "CFBundleDisplayName": "Eager",
        "CFBundleIdentifier": "dev.eager.player",
        "CFBundleVersion": version,
        "CFBundleShortVersionString": version,
        "CFBundleExecutable": "eager",
        "CFBundlePackageType": "APPL",
        "NSHighResolutionCapable": True,
    }
    with (contents_dir / "Info.plist").open("wb") as fh:
        plistlib.dump(plist_data, fh)

    if not create_dmg:
        return app_bundle

    hdiutil = shutil.which("hdiutil")
    if hdiutil is None:
        print(
            "error: 'hdiutil' not found on PATH; cannot create macOS .dmg image",
            file=sys.stderr,
        )
        raise SystemExit(1)

    dmg_path = out_base.with_suffix(".dmg")
    if dmg_path.exists():
        dmg_path.unlink()

    rc = subprocess.run(
        [
            hdiutil,
            "create",
            "-volname",
            "Eager",
            "-srcfolder",
            str(app_bundle),
            "-ov",
            "-format",
            "UDZO",
            str(dmg_path),
        ],
        check=False,
    ).returncode
    if rc != 0:
        raise SystemExit(f"hdiutil failed with exit code {rc}")
    return dmg_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage a macOS .app bundle and .dmg image.")
    parser.add_argument("--app-dir", type=Path, required=True, help="PyInstaller output directory")
    parser.add_argument("--output", type=Path, required=True, help="Base output path (without suffix)")
    parser.add_argument("--no-dmg", action="store_true", help="Create .app bundle only, skip .dmg")
    args = parser.parse_args(argv)
    result = build_macos_bundle(args.app_dir, args.output, create_dmg=not args.no_dmg)
    print(f"macOS bundle at: {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
