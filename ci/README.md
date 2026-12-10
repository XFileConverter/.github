# CI scripts

Shared scripts used by the reusable workflows in `.github/workflows/`.

| File | Used by | Purpose |
|---|---|---|
| `core-ref` | all | The xfc-core release whose manifest rules CI uses |
| `build_release.py` | `release-module.yml` | Builds `module.zip`, `xfc-manifest.json`, `SHA256SUMS` |

The manifest rules live in xfc-core (`xfc_core.manifest`). The workflows install xfc-core from
git at the tag in `core-ref` (a workflow's `core-ref` input overrides it) and run
`python -m xfc_core.manifest validate`. After a core release that changes the rules, bump
`core-ref`.

The workflows check out this repository at the `ci-ref` input (default `v1`).
`v1` is a moving tag: after changing anything here, move it with
`git tag -f -a v1 -m "Reusable workflows v1" && git push -f origin v1`.
Breaking changes get a new major tag (`v2`).

Run the tests: `uv run --no-project --with pytest --with ../xfc-core pytest ci/tests`
