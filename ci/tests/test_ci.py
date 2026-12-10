from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_release  # noqa: E402
import manifest  # noqa: E402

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


def errors(problems: list[manifest.Problem]) -> list[str]:
    return [f"{p.where}: {p.message}" for p in problems if p.level == "error"]


def test_valid_converter(tmp_path: Path) -> None:
    root = make_module(tmp_path, CONVERTER)
    assert errors(manifest.validate(root, repo_name="xfc-conv-demo")) == []


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ('id = "conv.demo"', 'id = "convert.demo"', "tool.xfc.id"),
        ('version = "1.2.0"', 'version = "1.2"', "project.version"),
        ('name = "xfc-conv-demo"', 'name = "demo"', "project.name"),
        ('"xfc.core" = ">=0.1,<1"', '"xfc.core" = "latest"', "tool.xfc.requires.xfc.core"),
        ('id = "image/png"', 'id = "PNG"', "tool.xfc.formats[0].id"),
        ('id = "image/png"', 'id = "xfc/png"', "tool.xfc.formats[0].id"),
        ('hex = "89504e470d0a1a0a"', 'hex = "89504"', "tool.xfc.formats[0].magic[0].hex"),
        ('to = ["xfc/raster"]', "to = []", "tool.xfc.conversions[0].to"),
        ('entry = "xfc_conv_demo.plugin:DemoConverter"', 'entry = "other.plugin:X"', "tool.xfc.converter.entry"),
        ('default = "best"', 'default = "medium"', "tool.xfc.config.fields.mode.default"),
        ("default = 90", 'default = "90"', "tool.xfc.config.fields.quality.default"),
        ("dependencies = []", 'dependencies = ["xfc-core"]', "project.dependencies[0]"),
        ('hex = "89504e470d0a1a0a"', 'hex = "????"', "tool.xfc.formats[0].magic[0].hex"),
        ("cost = 1\n", 'cost = 1\noptions = "xfc_conv_demo.options:SCHEMA"\n', "tool.xfc.conversions[0].options"),
        ("default = 80, min = 1", "default = 0, min = 1", "tool.xfc.conversions[1].options.quality.default"),
        ('"fmt.raster" = ">=1,<2"\n', "", "tool.xfc.conversions[0].to"),
        ('label = "PNG image"', 'label = "PNG image"\napi = "xfc_conv_demo:X"', "tool.xfc.formats[0].api"),
    ],
)
def test_invalid_converter(tmp_path: Path, old: str, new: str, expected: str) -> None:
    assert old in CONVERTER
    root = make_module(tmp_path, CONVERTER.replace(old, new))
    assert any(e.startswith(expected) for e in errors(manifest.validate(root))), errors(manifest.validate(root))


def test_repo_name_mismatch(tmp_path: Path) -> None:
    root = make_module(tmp_path, CONVERTER)
    assert any("belongs in repo" in e for e in errors(manifest.validate(root, repo_name="xfc-conv-other")))


def test_format_module_must_define_its_format(tmp_path: Path) -> None:
    text = """
[project]
name = "xfc-format-raster"
version = "1.0.0"
description = "Raster"
requires-python = ">=3.13"

[tool.xfc]
schema = 1
id = "fmt.raster"
kind = "format"
platforms = ["linux"]
requires = { "xfc.core" = ">=0.1" }

[[tool.xfc.formats]]
id = "xfc/raster"
internal = true
version = 1
api = "xfc_format_raster:Raster"
"""
    root = make_module(tmp_path, text, package="xfc_format_raster")
    assert errors(manifest.validate(root)) == []
    root2 = make_module(
        tmp_path / "b", text.replace('id = "xfc/raster"', 'id = "xfc/image"'), package="xfc_format_raster"
    )
    assert any("must define its internal format" in e for e in errors(manifest.validate(root2)))


def test_core_must_be_stdlib_only(tmp_path: Path) -> None:
    text = """
[project]
name = "xfc-core"
version = "0.1.0"
description = "Core"
requires-python = ">=3.13"
dependencies = ["requests"]

[tool.xfc]
schema = 1
id = "xfc.core"
kind = "core"
platforms = ["linux", "macos", "windows"]
"""
    root = make_module(tmp_path, text, package="xfc_core")
    assert any(e.startswith("project.dependencies") for e in errors(manifest.validate(root)))


def test_reserved_entrypoint_name(tmp_path: Path) -> None:
    text = """
[project]
name = "xfc-dev"
version = "0.1.0"
requires-python = ">=3.13"

[tool.xfc]
schema = 1
id = "entry.dev"
kind = "entrypoint"
platforms = ["linux"]
entrypoint = { launcher = "xfc-dev", target = "xfc_dev.main:run" }
"""
    root = make_module(tmp_path, text, package="xfc_dev")
    assert any("collides" in e for e in errors(manifest.validate(root)))


def test_prerelease() -> None:
    assert manifest.is_prerelease("1.0.0rc1")
    assert not manifest.is_prerelease("1.0.0")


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
