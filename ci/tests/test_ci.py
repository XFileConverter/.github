"""Tests of the release builder. The manifest rules are tested in xfc-core."""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_release  # noqa: E402

CONVERTER = """
[project]
name = "xfc-conv-demo"
version = "1.2.0"
description = "Demo converter"
requires-python = ">=3.13"
dependencies = []

[tool.xfc]
schema = 1
id = "conv.demo"
kind = "converter"
platforms = ["linux", "macos", "windows"]

[tool.xfc.requires]
"xfc.core" = ">=0.1,<1"
"fmt.raster" = ">=1,<2"

[tool.xfc.converter]
entry = "xfc_conv_demo.plugin:DemoConverter"

[[tool.xfc.formats]]
id = "image/png"
extensions = ["png"]
magic = [{ offset = 0, hex = "89504e470d0a1a0a" }]
label = "PNG image"

[[tool.xfc.formats]]
id = "image/webp"
extensions = ["webp"]
magic = [{ offset = 0, hex = "52494646 ???????? 57454250" }]
label = "WebP image"

[[tool.xfc.conversions]]
from = ["image/png"]
to = ["xfc/raster"]
cost = 1

[[tool.xfc.conversions]]
from = ["xfc/raster"]
to = ["image/webp"]
[tool.xfc.conversions.options]
quality = { type = "int", default = 80, min = 1, max = 100, label = "Quality" }

[tool.xfc.config]
schema-version = 1
[tool.xfc.config.fields]
quality = { type = "int", default = 90, label = "Quality" }
mode = { type = "enum", choices = ["fast", "best"], default = "best", label = "Mode" }
"""


def make_module(tmp_path: Path, pyproject: str, package: str = "xfc_conv_demo") -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "pyproject.toml").write_text(pyproject)
    pkg = tmp_path / "src" / package
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "plugin.py").write_text("class DemoConverter: ...\n")
    (pkg / "__pycache__").mkdir()
    (pkg / "__pycache__" / "x.pyc").write_bytes(b"junk")
    (tmp_path / "README.md").write_text("# demo\n")
    return tmp_path


def test_build_release(tmp_path: Path) -> None:
    root = make_module(tmp_path / "mod", CONVERTER)
    out = tmp_path / "dist"
    result = build_release.build(root, "v1.2.0", out)

    assert result["id"] == "conv.demo" and result["prerelease"] is False
    with zipfile.ZipFile(out / "module.zip") as zf:
        names = zf.namelist()
    assert "pyproject.toml" in names and "src/xfc_conv_demo/plugin.py" in names
    assert "README.md" in names
    assert not any("__pycache__" in n for n in names)

    data = json.loads((out / "xfc-manifest.json").read_text())
    assert data["xfc"]["converter"]["entry"] == "xfc_conv_demo.plugin:DemoConverter"
    sums = (out / "SHA256SUMS").read_text().splitlines()
    assert sums[0].endswith("  module.zip") and sums[1].endswith("  xfc-manifest.json")

    # deterministic: rebuilding gives the same zip
    first = (out / "module.zip").read_bytes()
    build_release.build(root, "v1.2.0", out)
    assert (out / "module.zip").read_bytes() == first


def test_build_release_tag_mismatch(tmp_path: Path) -> None:
    root = make_module(tmp_path, CONVERTER)
    with pytest.raises(SystemExit, match="does not match"):
        build_release.build(root, "v9.9.9", tmp_path / "dist")


def test_build_release_requires_lock_for_dependencies(tmp_path: Path) -> None:
    root = make_module(tmp_path, CONVERTER.replace("dependencies = []", 'dependencies = ["Pillow>=10"]'))
    with pytest.raises(SystemExit, match="pylock.toml"):
        build_release.build(root, "v1.2.0", tmp_path / "dist")
