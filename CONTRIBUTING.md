# Contributing to XFileConverter

XFileConverter is split into many repositories, one per module. Start with
[xfc-docs](https://github.com/XFileConverter/xfc-docs) for the architecture and conventions.

- **Development setup:** clone [xfc-dev](https://github.com/XFileConverter/xfc-dev) and run
  `./xfcdev.py clone-all` to get every repository side by side.
- **New converter or format:** `./xfcdev.py new-module converter <name>` scaffolds it from
  [xfc-module-template](https://github.com/XFileConverter/xfc-module-template). To make it
  installable, add an entry to [xfc-registry](https://github.com/XFileConverter/xfc-registry).
- **Pull requests:** keep them focused on one change; CI (manifest check, lint, tests on
  Linux/macOS/Windows) must pass.
- **Releases:** each module releases independently by pushing a `vX.Y.Z` tag that matches
  `project.version` (`./xfcdev.py release <repo> <version>` does both).
