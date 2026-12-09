#!/usr/bin/env python3
"""Stage and build an FHS-compliant Debian (.deb) package for Eager.

Stages a PyInstaller ``onedir`` (or ``onefile``) export under ``/opt/eager/``
with a ``/usr/bin/eager`` wrapper script, FreeDesktop desktop/MIME entries,
hicolor icons, DEP-5 copyright, deterministic ``changelog.Debian.gz``,
``DEBIAN/md5sums``, computed ``Installed-Size``, and strict permissions before
invoking ``dpkg-deb --build --root-owner-group``.
"""

from __future__ import annotations

import argparse
import email.utils
import gzip
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

DEBIAN_ROOT = Path(__file__).resolve().parent
REPO_ROOT = DEBIAN_ROOT.parents[1]


def _parse_control_fields(control_text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in control_text.splitlines():
        if not line or line.startswith((" ", "\t")):
            continue
        if ":" in line:
            key, val = line.split(":", 1)
            fields[key.strip()] = val.strip()
    return fields


def _compute_installed_size_kib(staging_dir: Path) -> int:
    """Return total size in KiB of all non-DEBIAN payload files."""
    total_bytes = 0
    for path in staging_dir.rglob("*"):
        if path.is_relative_to(staging_dir / "DEBIAN"):
            continue
        if path.is_file() and not path.is_symlink():
            total_bytes += path.stat().st_size
    return max(1, (total_bytes + 1023) // 1024)


def _normalize_permissions(staging_dir: Path) -> None:
    """Enforce Debian policy file/directory modes across the staged tree."""
    deb_dir = staging_dir / "DEBIAN"
    for root, dirs, files in os.walk(staging_dir):
        root_path = Path(root)
        root_path.chmod(0o755)
        for d in dirs:
            (root_path / d).chmod(0o755)
        for fname in files:
            fpath = root_path / fname
            if fpath.is_symlink():
                continue
            is_exec = (
                (root_path == deb_dir and fname in ("postinst", "postrm", "preinst", "prerm"))
                or fpath in (staging_dir / "usr" / "bin" / "eager", staging_dir / "opt" / "eager" / "eager")
                or (".so" in fname and fpath.is_relative_to(staging_dir / "opt" / "eager"))
            )
            fpath.chmod(0o755 if is_exec else 0o644)


def _write_md5sums(staging_dir: Path) -> Path:
    """Generate DEBIAN/md5sums for every payload file outside DEBIAN/."""
    entries: list[str] = []
    for path in sorted(staging_dir.rglob("*")):
        if path.is_relative_to(staging_dir / "DEBIAN"):
            continue
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(staging_dir).as_posix()
        digest = hashlib.md5(path.read_bytes()).hexdigest()
        entries.append(f"{digest}  {rel}")
    md5sums_path = staging_dir / "DEBIAN" / "md5sums"
    md5sums_path.write_text("\n".join(entries) + "\n", encoding="utf-8")
    md5sums_path.chmod(0o644)
    return md5sums_path


def _write_changelog_gz(staging_dir: Path, *, package: str, version: str, maintainer: str) -> Path:
    """Write a minimal Debian changelog compressed with deterministic gzip -9n."""
    doc_dir = staging_dir / "usr" / "share" / "doc" / package
    doc_dir.mkdir(parents=True, exist_ok=True)
    rfc_date = email.utils.formatdate(1767225600, usegmt=False)
    changelog_txt = (
        f"{package} ({version}-1) unstable; urgency=medium\n\n"
        f"  * Standalone PyInstaller onedir release.\n\n"
        f" -- {maintainer}  {rfc_date}\n"
    ).encode()
    gz_path = doc_dir / "changelog.Debian.gz"
    gz_path.write_bytes(gzip.compress(changelog_txt, compresslevel=9, mtime=0))
    gz_path.chmod(0o644)
    return gz_path


def stage_debian_tree(app_dir: Path, staging_dir: Path, *, debian_root: Path = DEBIAN_ROOT) -> Path:
    """Populate *staging_dir* with an FHS-compliant Debian package layout."""
    control_src = debian_root / "DEBIAN" / "control"
    if not control_src.is_file():
        raise FileNotFoundError(f"Debian control file not found: {control_src}")

    if staging_dir.exists():
        shutil.rmtree(staging_dir)

    # 1. Stage PyInstaller app output directly into /opt/eager/
    opt_eager = staging_dir / "opt" / "eager"
    opt_eager.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(app_dir, opt_eager, symlinks=True)

    # 2. Stage /usr/bin/eager wrapper (never place _internal in /usr/bin)
    usr_bin = staging_dir / "usr" / "bin"
    usr_bin.mkdir(parents=True, exist_ok=True)
    wrapper = usr_bin / "eager"
    wrapper.write_text('#!/bin/sh\nexec /opt/eager/eager "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)

    # 3. Copy static /usr assets (desktop, mime XML, icons, copyright, lintian overrides)
    usr_src = debian_root / "usr"
    if usr_src.is_dir():
        shutil.copytree(usr_src, staging_dir / "usr", dirs_exist_ok=True)

    # 4. Copy DEBIAN metadata and maintainer scripts
    deb_meta = staging_dir / "DEBIAN"
    deb_meta.mkdir(parents=True, exist_ok=True)

    raw_control = control_src.read_text(encoding="utf-8")
    fields = _parse_control_fields(raw_control)
    pkg_name = fields.get("Package", "eager")
    pkg_version = fields.get("Version", "0.9.0")
    maintainer = fields.get("Maintainer", "CooperElektrik <cooperelektrik@users.noreply.github.com>")

    _write_changelog_gz(
        staging_dir,
        package=pkg_name,
        version=pkg_version,
        maintainer=maintainer,
    )

    for script_name in ("postinst", "postrm", "preinst", "prerm"):
        src_script = debian_root / "DEBIAN" / script_name
        if src_script.is_file():
            dst_script = deb_meta / script_name
            shutil.copy2(src_script, dst_script)
            dst_script.chmod(0o755)

    # 5. Compute Installed-Size and normalize permissions + md5sums
    installed_kib = _compute_installed_size_kib(staging_dir)
    cleaned_control = re.sub(r"^Installed-Size:.*\n?", "", raw_control, flags=re.MULTILINE)
    if not cleaned_control.endswith("\n"):
        cleaned_control += "\n"
    if "Description:" in cleaned_control:
        cleaned_control = cleaned_control.replace(
            "Description:",
            f"Installed-Size: {installed_kib}\nDescription:",
            1,
        )
    else:
        cleaned_control += f"Installed-Size: {installed_kib}\n"
    (deb_meta / "control").write_text(cleaned_control, encoding="utf-8")

    _normalize_permissions(staging_dir)
    _write_md5sums(staging_dir)
    return staging_dir


def build_deb(
    app_dir: Path,
    output_dir: Path,
    *,
    run_lintian: bool = False,
) -> Path | None:
    """Stage the package tree and invoke ``dpkg-deb --build --root-owner-group``."""
    dpkg_deb = shutil.which("dpkg-deb")
    if dpkg_deb is None:
        print(
            "warning: 'dpkg-deb' not found on PATH; skipping .deb packaging",
            file=sys.stderr,
        )
        return None

    staging = output_dir.parent / f".{output_dir.name}-deb-staging"
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    deb_file = output_dir.with_suffix(".deb")
    if deb_file.exists():
        deb_file.unlink()

    try:
        stage_debian_tree(app_dir, staging)
        cmd = [dpkg_deb, "--build", "--root-owner-group", str(staging), str(deb_file)]
        print("$ " + " ".join(cmd))
        rc = subprocess.call(cmd)
        if rc != 0:
            raise SystemExit(f"dpkg-deb failed with exit code {rc}")
    finally:
        if staging.exists():
            shutil.rmtree(staging)

    if run_lintian:
        lintian = shutil.which("lintian")
        if lintian is not None:
            lcmd = [lintian, "--display-info", "--pedantic", str(deb_file)]
            print("$ " + " ".join(lcmd))
            subprocess.call(lcmd)
        else:
            print("warning: 'lintian' not found on PATH; skipping lintian check", file=sys.stderr)

    print(f"\nDebian package at: {deb_file}")
    return deb_file


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage and build Eager .deb package.")
    parser.add_argument("--app-dir", type=Path, required=True, help="PyInstaller export directory.")
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "dist" / "debian",
        help="Staging base directory; .deb is written to <output>.deb.",
    )
    parser.add_argument(
        "--lintian",
        action="store_true",
        help="Run lintian --display-info --pedantic after building if available.",
    )
    args = parser.parse_args(argv)
    build_deb(args.app_dir, args.output, run_lintian=args.lintian)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
