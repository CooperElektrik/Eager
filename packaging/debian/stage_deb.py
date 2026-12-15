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
import gzip
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

DEBIAN_ROOT = Path(__file__).resolve().parent
REPO_ROOT = DEBIAN_ROOT.parents[1]

_MACHINE_ARCH_MAP = {
    "x86_64": "amd64",
    "amd64": "amd64",
    "aarch64": "arm64",
    "arm64": "arm64",
    "armv7l": "armhf",
    "armhf": "armhf",
    "armv6l": "armhf",
    "i386": "i386",
    "i486": "i386",
    "i586": "i386",
    "i686": "i386",
    "ppc64le": "ppc64el",
    "ppc64el": "ppc64el",
    "s390x": "s390x",
    "riscv64": "riscv64",
}


def _detect_architecture() -> str:
    """Return the Debian architecture for this host.

    Prefers ``dpkg --print-architecture``; falls back to mapping
    ``platform.machine()`` (e.g. ``x86_64`` -> ``amd64``).
    """
    try:
        proc = subprocess.run(
            ["dpkg", "--print-architecture"],
            capture_output=True,
            text=True,
            check=False,
        )
        arch = proc.stdout.strip()
        if proc.returncode == 0 and arch:
            return arch
    except OSError:
        pass
    machine = platform.machine().strip().lower()
    return _MACHINE_ARCH_MAP.get(machine, machine or "amd64")


def _detect_version(fallback: str) -> str:
    """Return ``eager.__version__`` if importable, else *fallback*."""
    try:
        import eager

        version = str(getattr(eager, "__version__", "")).strip()
        if version:
            return version
    except Exception:  # noqa: BLE001, S110
        pass
    return fallback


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


def _changelog_date() -> str:
    """Deterministic changelog date for reproducible builds.

    Uses ``SOURCE_DATE_EPOCH`` when set (reproducible-builds convention),
    else the fixed epoch 1767225600. ``formatdate(..., usegmt=False)``
    always renders UTC (``-0000``) regardless of local timezone.
    """
    from email.utils import formatdate

    raw = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    try:
        epoch = int(raw) if raw else 1767225600
    except ValueError:
        epoch = 1767225600
    return formatdate(epoch, usegmt=False)


def _write_changelog_gz(staging_dir: Path, *, package: str, version: str, maintainer: str) -> Path:
    """Write a minimal Debian changelog compressed with deterministic gzip -9n."""
    doc_dir = staging_dir / "usr" / "share" / "doc" / package
    doc_dir.mkdir(parents=True, exist_ok=True)
    rfc_date = _changelog_date()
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

    # 2b. Desktop launcher: opens %f when a .es file is clicked, and falls
    # back to the shipped demo when launched bare from a menu (no file).
    # Kept separate from /usr/bin/eager so terminal `eager run` semantics
    # (default target ".") are unchanged.
    launcher = usr_bin / "eager-desktop"
    launcher.write_text(
        "#!/bin/sh\n"
        'if [ "$#" -eq 0 ]; then\n'
        "  exec /usr/bin/eager run /opt/eager/examples/demo_story.es\n"
        "fi\n"
        'exec /usr/bin/eager run "$@"\n',
        encoding="utf-8",
    )
    launcher.chmod(0o755)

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
    pkg_version = _detect_version(fields.get("Version", "0.10.0"))
    pkg_arch = _detect_architecture()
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
    # Rewrite Version (from eager.__version__, falling back to the static
    # control value) and Architecture (host Debian arch) instead of keeping
    # whatever hardcoded values were in the source control file.
    cleaned_control, _n_version = re.subn(
        r"^Version:.*$",
        lambda _m: f"Version: {pkg_version}",
        cleaned_control,
        count=1,
        flags=re.MULTILINE,
    )
    if _n_version == 0:
        cleaned_control = f"Version: {pkg_version}\n" + cleaned_control
    cleaned_control, _n_arch = re.subn(
        r"^Architecture:.*$",
        lambda _m: f"Architecture: {pkg_arch}",
        cleaned_control,
        count=1,
        flags=re.MULTILINE,
    )
    if _n_arch == 0:
        cleaned_control += f"Architecture: {pkg_arch}\n"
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
        # Building a .deb was explicitly requested by calling build_deb();
        # silently skipping would report success without a package.
        print(
            "error: 'dpkg-deb' not found on PATH; cannot build .deb package",
            file=sys.stderr,
        )
        raise SystemExit(1)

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
