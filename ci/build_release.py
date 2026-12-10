"""Build the release assets of an XFileConverter module.

Usage: python build_release.py [MODULE_DIR] --tag vX.Y.Z [--out dist]

Produces in --out:
  module.zip          src/, pyproject.toml, pylock.toml, README*, LICENSE* (deterministic zip)
  xfc-manifest.json   normalized manifest; the manager and the registry read only this file
  SHA256SUMS          checksums of the two files above

Checks that the tag equals "v" + project.version and that the manifest is valid.
Needs xfc-core installed (it owns the manifest rules); CI pins its version in ci/core-ref.
Writes version= and prerelease= to $GITHUB_OUTPUT when set.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

from xfc_core import manifest  # run with xfc-core installed: see ci/core-ref

ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)
EXCLUDED_DIRS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo"}


def collect_files(root: Path) -> list[Path]:
    files = [root / "pyproject.toml"]
    for name in ("pylock.toml",):
        if (root / name).is_file():
            files.append(root / name)
    files += sorted(p for p in root.iterdir() if p.is_file() and p.name.upper().startswith(("README", "LICENSE")))
    for path in sorted((root / "src").rglob("*")):
        if (
            path.is_file()
            and not (EXCLUDED_DIRS & set(path.relative_to(root).parts))
            and path.suffix not in EXCLUDED_SUFFIXES
        ):
            files.append(path)
    return files


def write_zip(root: Path, files: list[Path], target: Path) -> None:
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in files:
            info = zipfile.ZipInfo(path.relative_to(root).as_posix(), date_time=ZIP_EPOCH)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, path.read_bytes())


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(root: Path, tag: str, out: Path) -> dict:
    problems = manifest.validate(root)
    errors = [p for p in problems if p.level == "error"]
    if errors:
        raise SystemExit("manifest is invalid:\n" + "\n".join(map(str, errors)))

    data = manifest.load_pyproject(root)
    project, xfc = data["project"], data["tool"]["xfc"]
    version = project["version"]
    if tag != f"v{version}":
        raise SystemExit(f"tag {tag!r} does not match project.version {version!r} (expected v{version})")
    if project.get("dependencies") and not (root / "pylock.toml").is_file():
        raise SystemExit("module has dependencies but no pylock.toml (run: uv export --format pylock.toml)")

    out.mkdir(parents=True, exist_ok=True)
    zip_path = out / "module.zip"
    write_zip(root, collect_files(root), zip_path)

    normalized = {
        "schema": manifest.SCHEMA,
        "id": xfc["id"],
        "kind": xfc["kind"],
        "name": project["name"],
        "version": version,
        "prerelease": manifest.is_prerelease(version),
        "description": project.get("description", ""),
        "license": project.get("license"),
        "requires_python": project["requires-python"],
        "dependencies": project.get("dependencies", []),
        "repository": os.environ.get("GITHUB_REPOSITORY"),
        "tag": tag,
        "commit": os.environ.get("GITHUB_SHA"),
        "xfc": xfc,
        "assets": {"module.zip": {"sha256": sha256(zip_path), "size": zip_path.stat().st_size}},
    }
    manifest_path = out / "xfc-manifest.json"
    manifest_path.write_text(json.dumps(normalized, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    sums = "".join(f"{sha256(p)}  {p.name}\n" for p in (zip_path, manifest_path))
    (out / "SHA256SUMS").write_text(sums, encoding="utf-8")
    return normalized


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", default=".", type=Path)
    ref = os.environ.get("GITHUB_REF_NAME")
    parser.add_argument("--tag", default=ref, required=ref is None, help="release tag, e.g. v1.2.0")
    parser.add_argument("--out", default=Path("dist"), type=Path)
    args = parser.parse_args(argv)

    result = build(args.path, args.tag, args.out)
    print(f"built {result['id']} {result['version']} -> {args.out}")
    if gh_out := os.environ.get("GITHUB_OUTPUT"):
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"version={result['version']}\nprerelease={str(result['prerelease']).lower()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
