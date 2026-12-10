# CI scripts

Shared, standard-library-only scripts used by the reusable workflows in `.github/workflows/`.

| Script | Used by | Purpose |
|---|---|---|
| `manifest.py` | both | Manifest (`[tool.xfc]`, schema 1) loading and validation rules |
| `validate_manifest.py` | `test-module.yml` | `python validate_manifest.py [DIR] [--repo NAME]` |
| `build_release.py` | `release-module.yml` | Builds `module.zip`, `xfc-manifest.json`, `SHA256SUMS` |

The workflows check out this repository at the `ci-ref` input (default `v1`).
`v1` is a moving tag: after changing anything here, move it with
`git tag -f v1 && git push -f origin v1`. Breaking changes get a new major tag (`v2`).

Run the tests: `uv run --no-project --with pytest pytest ci/tests`
