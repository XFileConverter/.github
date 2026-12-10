"""Validate an XFileConverter module's manifest (pyproject.toml).

Usage: python validate_manifest.py [MODULE_DIR] [--repo REPO_NAME]

The repo name defaults to the name part of $GITHUB_REPOSITORY. Exit code 1 on any error.
Inside GitHub Actions, problems are also emitted as annotations.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manifest  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", nargs="?", default=".", type=Path)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "").rpartition("/")[2] or None)
    args = parser.parse_args(argv)

    problems = manifest.validate(args.path, repo_name=args.repo)
    in_actions = os.environ.get("GITHUB_ACTIONS") == "true"
    for p in problems:
        print(p)
        if in_actions:
            print(f"::{p.level} file=pyproject.toml,title={p.where}::{p.message}")
    errors = sum(p.level == "error" for p in problems)
    print(f"{errors} error(s), {len(problems) - errors} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
