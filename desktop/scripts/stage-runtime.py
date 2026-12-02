"""Assemble the distributable Windows Python runtime and its notices."""

import importlib.metadata
import json
import os
import shutil
import struct
import subprocess
import sys
import tomllib
from pathlib import Path


def _locked_requirements(source: Path) -> str:
    exported = subprocess.check_output(
        ["uv", "export", "--locked", "--no-emit-project", "--extra", "desktop", "--no-annotate"],
        cwd=source,
        encoding="utf-8",
    )
    requirements = []
    omitted = False
    for line in exported.splitlines():
        if not line or line.startswith("#"):
            continue
        if not line[0].isspace():
            package = line.split("==", 1)[0].lower()
            omitted = package in {"pymupdf", "pymupdfb"}
        if not omitted:
            requirements.append(line)
    return "\n".join(requirements) + "\n"


def main() -> None:
    if os.name != "nt" or struct.calcsize("P") != 8:
        raise SystemExit("Stage the installer on Windows x64")
    desktop = Path(__file__).resolve().parents[1]
    source = desktop.parent / "backend"
    stage = desktop / ".bundle"
    if stage.resolve() != stage or stage.is_symlink():
        raise SystemExit("Refusing an invalid installer staging directory")
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir()
    python = stage / "python"
    python.mkdir()
    prefix = Path(sys.base_prefix)
    for name in ("python.exe", "LICENSE.txt"):
        shutil.copy2(prefix / name, python / name)
    for binary in sorted(prefix.glob("*.dll")):
        shutil.copy2(binary, python / binary.name)
    shutil.copytree(prefix / "DLLs", python / "DLLs")
    shutil.copytree(
        prefix / "Lib", python / "Lib",
        ignore=shutil.ignore_patterns("site-packages", "__pycache__", "test", "tests", "idlelib"),
    )
    site = python / "Lib" / "site-packages"
    project = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    requirements = stage / "requirements.lock.txt"
    requirements.write_text(_locked_requirements(source), encoding="utf-8")
    subprocess.run(
        [
            sys.executable, "-m", "pip", "install", "--only-binary=:all:", "--require-hashes",
            "--no-deps", "--target", str(site), "-r", str(requirements),
        ],
        check=True,
    )
    distributions = [
        {"name": entry.metadata["Name"], "version": entry.version, "license": (
            entry.metadata.get("License-Expression") or entry.metadata.get("License") or ""
        )}
        for entry in importlib.metadata.distributions(path=[str(site)])
    ]
    if any(item["name"].lower() in {"pymupdf", "pymupdfb"} for item in distributions):
        raise SystemExit("Bundled PDF engine must be pypdf")
    backend = stage / "backend"
    backend.mkdir()
    for name in ("app", "migrations"):
        shutil.copytree(source / name, backend / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("alembic.ini", "pyproject.toml"):
        shutil.copy2(source / name, backend / name)
    shutil.copytree(desktop.parent / "contracts", stage / "contracts")
    shutil.copy2(desktop.parent / "LICENSE", stage / "LifeLens-LICENSE.txt")
    manifest = {
        "backend": project["version"],
        "python": sys.version.split()[0],
        "packages": sorted(distributions, key=lambda item: item["name"].lower()),
    }
    (stage / "THIRD-PARTY.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    subprocess.run(
        [str(python / "python.exe"), "-c", "import app.main, pypdf, sqlite3"],
        cwd=backend, check=True,
    )


if __name__ == "__main__":
    main()
