"""Version-consistency and wheel-contents tests (audit/04 B1, audit/05 T1/T2)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tomllib
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
EAGER_SRC = REPO_ROOT / "packages" / "eager" / "src" / "eager"
LSP_SRC = REPO_ROOT / "packages" / "eager-script-lsp" / "src" / "eager_script_lsp"


def _pyproject_version(path: Path) -> str:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    version = data["project"]["version"]
    assert isinstance(version, str) and version
    return version


def _quoted_assignment(path: Path, name: str) -> str:
    match = re.search(rf'^\s*{re.escape(name)}\s*=\s*"([^"]+)"', path.read_text(encoding="utf-8"), re.MULTILINE)
    assert match is not None, f"{name} = \"...\" not found in {path}"
    return match.group(1)


def test_version_consistent_across_manifests_and_constants() -> None:
    expected = _pyproject_version(REPO_ROOT / "pyproject.toml")

    versions: dict[str, str] = {
        "root pyproject.toml": expected,
        "packages/eager/pyproject.toml": _pyproject_version(
            REPO_ROOT / "packages" / "eager" / "pyproject.toml"
        ),
        "packages/eager-script-lsp/pyproject.toml": _pyproject_version(
            REPO_ROOT / "packages" / "eager-script-lsp" / "pyproject.toml"
        ),
        "eager.__version__": _quoted_assignment(EAGER_SRC / "__init__.py", "__version__"),
        "eager.core.__version__": _quoted_assignment(EAGER_SRC / "core" / "__init__.py", "__version__"),
        "eager.script.__version__": _quoted_assignment(
            EAGER_SRC / "script" / "__init__.py", "__version__"
        ),
        "eager_script_lsp.__version__ fallback": _quoted_assignment(
            LSP_SRC / "__init__.py", "__version__"
        ),
        "eager_script_lsp.server._SERVER_VERSION fallback": _quoted_assignment(
            LSP_SRC / "server.py", "_FALLBACK_SERVER_VERSION"
        ),
    }

    vscode_dir = REPO_ROOT / "editors" / "vscode"
    package_json = json.loads((vscode_dir / "package.json").read_text(encoding="utf-8"))
    versions["editors/vscode/package.json"] = str(package_json["version"])
    package_lock = json.loads((vscode_dir / "package-lock.json").read_text(encoding="utf-8"))
    versions["editors/vscode/package-lock.json (top)"] = str(package_lock["version"])
    versions["editors/vscode/package-lock.json (packages[''])"] = str(
        package_lock["packages"][""]["version"]
    )

    control = (REPO_ROOT / "packaging" / "debian" / "DEBIAN" / "control").read_text(
        encoding="utf-8"
    )
    control_match = re.search(r"^Version:\s*(\S+)", control, re.MULTILINE)
    assert control_match is not None, "Version: not found in DEBIAN/control"
    versions["packaging/debian/DEBIAN/control"] = control_match.group(1)

    iss = (REPO_ROOT / "packaging" / "windows" / "eager.iss").read_text(encoding="utf-8")
    iss_match = re.search(r'^#define\s+AppVersion\s+"([^"]+)"', iss, re.MULTILINE)
    assert iss_match is not None, "#define AppVersion not found in eager.iss"
    versions["packaging/windows/eager.iss AppVersion"] = iss_match.group(1)

    mismatches = {label: v for label, v in versions.items() if v != expected}
    assert not mismatches, f"Version drift from {expected}: {mismatches}"


def _wheel_names(tmp_path: Path, package: str) -> set[str]:
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not available to build wheels")
    out_dir = tmp_path / package
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [uv, "build", "--package", package, "--wheel", "--out-dir", str(out_dir)],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=600,
    )
    wheels = sorted(out_dir.glob("*.whl"))
    assert len(wheels) == 1, f"expected exactly one {package} wheel, got {wheels}"
    with zipfile.ZipFile(wheels[0]) as zf:
        return set(zf.namelist())


def test_wheel_contents_eager(tmp_path: Path) -> None:
    names = _wheel_names(tmp_path, "eager")
    for required in (
        "eager/py.typed",
        "eager/core/py.typed",
        "eager/script/py.typed",
        "eager/template/game.toml",
        "eager/template/main.es",
    ):
        assert required in names, f"{required} missing from eager wheel"
    assert any(name.startswith("eager/template/assets/") for name in names)
    assert not any("tests/" in name for name in names), "test files shipped in eager wheel"


def test_wheel_contents_lsp(tmp_path: Path) -> None:
    names = _wheel_names(tmp_path, "eager-script-lsp")
    assert "eager_script_lsp/py.typed" in names, "eager_script_lsp/py.typed missing from LSP wheel"
    assert not any("tests/" in name for name in names), "test files shipped in LSP wheel"
