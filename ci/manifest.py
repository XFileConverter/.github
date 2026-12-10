"""XFileConverter module manifest (schema 1): loading and validation.

A module's manifest is its ``pyproject.toml``: standard ``[project]`` metadata plus the
``[tool.xfc]`` table. This file is the CI copy of the rules; once xfc-core exists it owns the
runtime copy and both must stay in sync (see xfc-docs/conventions.md).

Standard library only, so CI can run it on a bare Python.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA = 1

KINDS = ("core", "manager", "entrypoint", "converter", "format", "library")
PLATFORMS = ("linux", "macos", "windows")

# kind -> (id prefix, repo prefix). core and manager have fixed ids.
_NAMING = {
    "entrypoint": ("entry.", "xfc-"),
    "converter": ("conv.", "xfc-conv-"),
    "format": ("fmt.", "xfc-format-"),
    "library": ("lib.", "xfc-lib-"),
}
_FIXED = {"core": ("xfc.core", "xfc-core"), "manager": ("xfc.manager", "xfc-manager")}

# Entry point names that would collide with infrastructure repos (xfc-<name>).
RESERVED_ENTRY_NAMES = frozenset(
    {
        "core",
        "manager",
        "dev",
        "docs",
        "registry",
        "module-template",
        "launcher-stub",
        "distribution",
        "conv",
        "format",
        "lib",
    }
)

NAME_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
VERSION_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:(a|b|rc)(0|[1-9]\d*))?$")
SPEC_CLAUSE_RE = re.compile(r"^\s*(==|!=|<=|>=|<|>|~=)\s*\d+(?:\.\d+)*(?:(?:a|b|rc)\d+)?(?:\.\*)?\s*$")
MIME_RE = re.compile(r"^[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*$")
INTERNAL_RE = re.compile(r"^xfc/[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
EXT_RE = re.compile(r"^[a-z0-9][a-z0-9._+-]*$")
MAGIC_RE = re.compile(r"^(?:[0-9a-fA-F]{2}|\?\?)+$")  # "??" = any byte
OBJREF_RE = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*$")
CONFIG_TYPES = {"str": str, "path": str, "int": int, "float": (int, float), "bool": bool, "enum": str}


@dataclass(frozen=True)
class Problem:
    level: str  # "error" | "warning"
    where: str  # dotted location in pyproject.toml
    message: str

    def __str__(self) -> str:
        return f"{self.level}: {self.where}: {self.message}"


def is_prerelease(version: str) -> bool:
    m = VERSION_RE.match(version)
    return bool(m and m.group(4))


def expected_names(kind: str, module_id: str) -> tuple[str, str] | None:
    """Return (repo name, python package) implied by kind + id, or None if the id is invalid."""
    if kind in _FIXED:
        fixed_id, repo = _FIXED[kind]
        return (repo, repo.replace("-", "_")) if module_id == fixed_id else None
    if kind not in _NAMING:
        return None
    id_prefix, repo_prefix = _NAMING[kind]
    if not module_id.startswith(id_prefix):
        return None
    name = module_id[len(id_prefix) :]
    if not NAME_RE.match(name):
        return None
    repo = repo_prefix + name
    return repo, repo.replace("-", "_")


def load(root: Path) -> dict[str, Any]:
    with (root / "pyproject.toml").open("rb") as f:
        return tomllib.load(f)


class _Checker:
    def __init__(self) -> None:
        self.problems: list[Problem] = []

    def error(self, where: str, message: str) -> None:
        self.problems.append(Problem("error", where, message))

    def warn(self, where: str, message: str) -> None:
        self.problems.append(Problem("warning", where, message))

    def typed(self, value: Any, typ: type | tuple[type, ...], where: str) -> bool:
        # bool is a subclass of int; never accept it where a number is expected
        ok = isinstance(value, typ) and not (isinstance(value, bool) and typ is not bool)
        if not ok:
            name = typ.__name__ if isinstance(typ, type) else "/".join(t.__name__ for t in typ)
            self.error(where, f"expected {name}, got {type(value).__name__}")
        return ok

    def str_list(self, value: Any, where: str, pattern: re.Pattern[str] | None = None) -> list[str]:
        if not self.typed(value, list, where):
            return []
        out = []
        for i, item in enumerate(value):
            if not self.typed(item, str, f"{where}[{i}]"):
                continue
            if pattern and not pattern.match(item):
                self.error(f"{where}[{i}]", f"invalid value {item!r}")
            out.append(item)
        return out

    def unknown_keys(self, table: dict[str, Any], allowed: set[str], where: str) -> None:
        for key in table.keys() - allowed:
            self.warn(f"{where}.{key}", "unknown key (typo?)")


def validate(root: Path, repo_name: str | None = None) -> list[Problem]:
    """Validate the module at ``root``. ``repo_name`` (e.g. "xfc-conv-pillow") enables the
    repo-name consistency check."""
    c = _Checker()
    try:
        data = load(root)
    except FileNotFoundError:
        c.error("pyproject.toml", "file not found")
        return c.problems
    except tomllib.TOMLDecodeError as e:
        c.error("pyproject.toml", f"invalid TOML: {e}")
        return c.problems

    project = data.get("project")
    xfc = data.get("tool", {}).get("xfc")
    if not isinstance(project, dict):
        c.error("project", "missing [project] table")
        return c.problems
    if not isinstance(xfc, dict):
        c.error("tool.xfc", "missing [tool.xfc] table")
        return c.problems

    _check_project(c, project)
    kind, package = _check_identity(c, xfc, project, root, repo_name)
    c.unknown_keys(
        xfc,
        {
            "schema",
            "id",
            "kind",
            "platforms",
            "requires",
            "converter",
            "entrypoint",
            "formats",
            "conversions",
            "config",
        },
        "tool.xfc",
    )

    if "platforms" in xfc:
        for p in c.str_list(xfc["platforms"], "tool.xfc.platforms"):
            if p not in PLATFORMS:
                c.error("tool.xfc.platforms", f"unknown platform {p!r} (use {', '.join(PLATFORMS)})")
    else:
        c.error("tool.xfc.platforms", "missing (list of linux/macos/windows)")

    _check_requires(c, xfc.get("requires", {}), kind)

    if kind in ("core", "manager") and project.get("dependencies"):
        c.error("project.dependencies", f"must be empty: {kind} runs on the bare runtime (stdlib only)")

    _check_kind_tables(c, xfc, kind, package)
    format_ids = _check_formats(c, xfc.get("formats", []), kind, xfc.get("id", ""), package)
    requires = xfc.get("requires", {})
    _check_conversions(c, xfc.get("conversions", []), kind, format_ids, requires if isinstance(requires, dict) else {})
    _check_config(c, xfc.get("config"))
    return c.problems


def _check_project(c: _Checker, project: dict[str, Any]) -> None:
    version = project.get("version")
    if "version" in project.get("dynamic", []):
        c.error("project.version", "must be static (the release tag is checked against it)")
    elif not isinstance(version, str) or not VERSION_RE.match(version):
        c.error("project.version", f"{version!r} is not MAJOR.MINOR.PATCH[a|b|rcN]")
    rp = project.get("requires-python")
    if not isinstance(rp, str):
        c.error("project.requires-python", "missing")
    if not project.get("description"):
        c.warn("project.description", "empty; it is shown in the registry")
    deps = project.get("dependencies", [])
    if c.typed(deps, list, "project.dependencies"):
        for i, d in enumerate(deps):
            if isinstance(d, str) and re.match(r"^\s*xfc[-_]", d, re.I):
                c.error(f"project.dependencies[{i}]", "XFC modules are not pip dependencies; use [tool.xfc.requires]")


def _check_identity(
    c: _Checker, xfc: dict[str, Any], project: dict[str, Any], root: Path, repo_name: str | None
) -> tuple[str, str]:
    if xfc.get("schema") != SCHEMA:
        c.error("tool.xfc.schema", f"must be {SCHEMA}")
    kind = xfc.get("kind")
    if kind not in KINDS:
        c.error("tool.xfc.kind", f"must be one of {', '.join(KINDS)}")
        kind = ""
    module_id = xfc.get("id")
    if not isinstance(module_id, str):
        c.error("tool.xfc.id", "missing")
        return kind, ""
    names = expected_names(kind, module_id) if kind else None
    if names is None:
        if kind:
            hint = _FIXED[kind][0] if kind in _FIXED else _NAMING[kind][0] + "<name>"
            c.error("tool.xfc.id", f"{module_id!r} is not a valid id for kind {kind!r} (expected {hint})")
        return kind, ""
    repo, package = names
    if kind == "entrypoint" and module_id.removeprefix("entry.") in RESERVED_ENTRY_NAMES:
        c.error("tool.xfc.id", f"{module_id!r} collides with an infrastructure repo name")
    if project.get("name") != repo:
        c.error("project.name", f"must be {repo!r} for id {module_id!r}")
    if repo_name and repo_name != repo:
        c.error("tool.xfc.id", f"id {module_id!r} belongs in repo {repo!r}, not {repo_name!r}")
    if not (root / "src" / package / "__init__.py").is_file():
        c.error("src", f"src/{package}/__init__.py not found")
    return kind, package


def _check_requires(c: _Checker, requires: Any, kind: str) -> None:
    if not c.typed(requires, dict, "tool.xfc.requires"):
        return
    for mod_id, spec in requires.items():
        where = f"tool.xfc.requires.{mod_id}"
        if not any(expected_names(k, mod_id) for k in KINDS):
            c.error(where, "not a valid module id")
        if c.typed(spec, str, where):
            if not all(SPEC_CLAUSE_RE.match(part) for part in spec.split(",")):
                c.error(where, f'invalid version specifier {spec!r} (e.g. ">=1.2,<2")')
    if kind not in ("core", "") and "xfc.core" not in requires:
        c.warn("tool.xfc.requires", "no constraint on xfc.core")


def _check_kind_tables(c: _Checker, xfc: dict[str, Any], kind: str, package: str) -> None:
    conv = xfc.get("converter")
    if kind == "converter":
        if not isinstance(conv, dict):
            c.error("tool.xfc.converter", "missing [tool.xfc.converter] table")
        else:
            c.unknown_keys(conv, {"entry"}, "tool.xfc.converter")
            _check_objref(c, conv.get("entry"), "tool.xfc.converter.entry", package, required=True)
    elif conv is not None:
        c.error("tool.xfc.converter", "only allowed for kind 'converter'")

    ep = xfc.get("entrypoint")
    if kind == "entrypoint":
        if not isinstance(ep, dict):
            c.error("tool.xfc.entrypoint", "missing [tool.xfc.entrypoint] table")
            return
        c.unknown_keys(ep, {"launcher", "target", "windowed"}, "tool.xfc.entrypoint")
        launcher = ep.get("launcher")
        if not isinstance(launcher, str) or not NAME_RE.match(launcher):
            c.error("tool.xfc.entrypoint.launcher", "must be a lowercase file name like 'xfc-cli'")
        _check_objref(c, ep.get("target"), "tool.xfc.entrypoint.target", package, required=True)
        if "windowed" in ep:
            c.typed(ep["windowed"], bool, "tool.xfc.entrypoint.windowed")
    elif ep is not None:
        c.error("tool.xfc.entrypoint", "only allowed for kind 'entrypoint'")


def _check_objref(c: _Checker, ref: Any, where: str, package: str, required: bool) -> None:
    if ref is None:
        if required:
            c.error(where, 'missing ("package.module:Attribute")')
        return
    if not isinstance(ref, str) or not OBJREF_RE.match(ref):
        c.error(where, f'{ref!r} is not "package.module:Attribute"')
    elif package and ref.split(".", 1)[0].split(":", 1)[0] != package:
        c.error(where, f"must point inside this module's package {package!r}")


def _check_formats(c: _Checker, formats: Any, kind: str, module_id: str, package: str) -> set[str]:
    ids: set[str] = set()
    if not c.typed(formats, list, "tool.xfc.formats"):
        return ids
    for i, fmt in enumerate(formats):
        where = f"tool.xfc.formats[{i}]"
        if not c.typed(fmt, dict, where):
            continue
        c.unknown_keys(
            fmt,
            {
                "id",
                "internal",
                "version",
                "label",
                "category",
                "extensions",
                "magic",
                "aliases",
                "parent",
                "streaming",
                "features",
                "api",
            },
            where,
        )
        fid = fmt.get("id")
        internal = fmt.get("internal", False)
        c.typed(internal, bool, f"{where}.internal")
        if not isinstance(fid, str):
            c.error(f"{where}.id", "missing")
            continue
        if fid in ids:
            c.error(f"{where}.id", f"{fid!r} declared twice")
        ids.add(fid)
        if internal:
            if not INTERNAL_RE.match(fid):
                c.error(f"{where}.id", "internal formats must be named 'xfc/<name>'")
            if kind != "format":
                c.error(where, "internal formats can only be defined by a 'format' module")
            if not isinstance(fmt.get("version"), int) or isinstance(fmt.get("version"), bool) or fmt["version"] < 1:
                c.error(f"{where}.version", "internal formats need an integer version >= 1")
            for key in ("extensions", "magic", "parent", "aliases"):
                if key in fmt:
                    c.error(f"{where}.{key}", "not allowed on internal formats")
            if "api" in fmt:
                _check_objref(c, fmt["api"], f"{where}.api", package, required=False)
            elif kind == "format":
                c.warn(f"{where}.api", "missing; the format can't cross module boundaries")
        else:
            if fid.startswith("xfc/"):
                c.error(f"{where}.id", "the 'xfc/' namespace is reserved for internal formats")
            elif not MIME_RE.match(fid):
                c.error(f"{where}.id", f"{fid!r} is not a lowercase MIME type")
            if "version" in fmt:
                c.error(f"{where}.version", "only internal formats are versioned")
            if "api" in fmt:
                c.error(f"{where}.api", "only internal formats have an api class")
        if "label" in fmt:
            c.typed(fmt["label"], str, f"{where}.label")
        if "category" in fmt:
            c.typed(fmt["category"], str, f"{where}.category")
        if "extensions" in fmt:
            c.str_list(fmt["extensions"], f"{where}.extensions", EXT_RE)
        if "aliases" in fmt:
            c.str_list(fmt["aliases"], f"{where}.aliases", MIME_RE)
        if "features" in fmt:
            c.str_list(fmt["features"], f"{where}.features", NAME_RE)
        if "parent" in fmt:
            if not isinstance(fmt["parent"], str) or not MIME_RE.match(fmt["parent"]):
                c.error(f"{where}.parent", "must be a MIME type")
            elif fmt["parent"] == fid:
                c.error(f"{where}.parent", "a format can't be its own parent")
        if "streaming" in fmt:
            c.typed(fmt["streaming"], bool, f"{where}.streaming")
        for j, sig in enumerate(fmt.get("magic", []) if isinstance(fmt.get("magic"), list) else []):
            sw = f"{where}.magic[{j}]"
            if not c.typed(sig, dict, sw):
                continue
            off = sig.get("offset", 0)
            if not isinstance(off, int) or isinstance(off, bool) or off < 0:
                c.error(f"{sw}.offset", "must be a non-negative integer")
            hex_text = sig.get("hex")
            compact = "".join(hex_text.split()) if isinstance(hex_text, str) else ""
            if not MAGIC_RE.match(compact):
                c.error(f"{sw}.hex", "must be hex byte pairs, '??' for any byte (spaces are ignored)")
            elif compact.replace("??", "") == "":
                c.error(f"{sw}.hex", "needs at least one fixed byte")
    if kind == "format":
        own = module_id.removeprefix("fmt.")
        if f"xfc/{own}" not in ids:
            c.error("tool.xfc.formats", f"a format module must define its internal format 'xfc/{own}'")
    return ids


def _check_conversions(c: _Checker, conversions: Any, kind: str, local: set[str], requires: dict[str, Any]) -> None:
    if not c.typed(conversions, list, "tool.xfc.conversions"):
        return
    if conversions and kind != "converter":
        c.error("tool.xfc.conversions", "only converter modules declare conversions")
    if kind == "converter" and not conversions:
        c.warn("tool.xfc.conversions", "converter declares no conversions yet")
    for i, conv in enumerate(conversions):
        where = f"tool.xfc.conversions[{i}]"
        if not c.typed(conv, dict, where):
            continue
        c.unknown_keys(conv, {"from", "to", "cost", "options", "streaming", "preserves"}, where)
        for side in ("from", "to"):
            vals = conv.get(side)
            if not isinstance(vals, list) or not vals:
                c.error(f"{where}.{side}", "must be a non-empty list of format ids")
                continue
            for v in c.str_list(vals, f"{where}.{side}"):
                if INTERNAL_RE.match(v):
                    owner = "fmt." + v.removeprefix("xfc/")
                    if owner not in requires:
                        c.error(f"{where}.{side}", f"{v!r} is an internal format: add {owner!r} to [tool.xfc.requires]")
                elif not MIME_RE.match(v):
                    c.error(f"{where}.{side}", f"{v!r} is not a format id")
        cost = conv.get("cost", 1)
        if not isinstance(cost, (int, float)) or isinstance(cost, bool) or cost <= 0:
            c.error(f"{where}.cost", "must be a positive number")
        if "options" in conv:
            if isinstance(conv["options"], str):
                c.error(
                    f"{where}.options",
                    "must be an inline table of option fields, e.g. "
                    '[tool.xfc.conversions.options] quality = {type = "int", default = 90}',
                )
            else:
                _check_fields(c, conv["options"], f"{where}.options")
        if "streaming" in conv:
            c.typed(conv["streaming"], bool, f"{where}.streaming")
        if "preserves" in conv:
            c.str_list(conv["preserves"], f"{where}.preserves", NAME_RE)


def _check_config(c: _Checker, config: Any) -> None:
    if config is None:
        return
    if not c.typed(config, dict, "tool.xfc.config"):
        return
    c.unknown_keys(config, {"schema-version", "fields"}, "tool.xfc.config")
    sv = config.get("schema-version")
    if not isinstance(sv, int) or isinstance(sv, bool) or sv < 1:
        c.error("tool.xfc.config.schema-version", "must be an integer >= 1")
    _check_fields(c, config.get("fields", {}), "tool.xfc.config.fields")


def _check_fields(c: _Checker, fields: Any, base: str) -> None:
    """Field specs, shared by config fields and conversion options."""
    if not c.typed(fields, dict, base):
        return
    for key, spec in fields.items():
        where = f"{base}.{key}"
        if not re.match(r"^[a-z][a-z0-9_]*$", key):
            c.error(where, "field names must be snake_case")
        if not c.typed(spec, dict, where):
            continue
        c.unknown_keys(spec, {"type", "default", "label", "help", "min", "max", "choices", "secret"}, where)
        typ = spec.get("type")
        if typ not in CONFIG_TYPES:
            c.error(f"{where}.type", f"must be one of {', '.join(CONFIG_TYPES)}")
            continue
        if "label" not in spec:
            c.warn(f"{where}.label", "missing; shown to users")
        if typ == "enum":
            choices = c.str_list(spec.get("choices"), f"{where}.choices")
            if not choices:
                c.error(f"{where}.choices", "enum fields need a non-empty list of choices")
        bounds = {}
        for bound in ("min", "max"):
            if bound in spec:
                if typ not in ("int", "float"):
                    c.error(f"{where}.{bound}", "only for int and float fields")
                elif c.typed(spec[bound], (int, float), f"{where}.{bound}"):
                    bounds[bound] = spec[bound]
        if "default" not in spec:
            c.error(f"{where}.default", "missing")
        elif c.typed(spec["default"], CONFIG_TYPES[typ], f"{where}.default"):
            default = spec["default"]
            if typ == "enum" and default not in spec.get("choices", []):
                c.error(f"{where}.default", "not one of the choices")
            if "min" in bounds and default < bounds["min"]:
                c.error(f"{where}.default", f"must be >= {bounds['min']}")
            if "max" in bounds and default > bounds["max"]:
                c.error(f"{where}.default", f"must be <= {bounds['max']}")
