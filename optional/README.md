# Add-ons

These folders are the source of the plugins: `tools/build_plugins.py` builds `plugins/` from them. Without plugins,
`python3 tools/frugal_init.py --via files` copies them into a project.

| Folder | Plugin | Holds |
| --- | --- | --- |
| `sdd/` | `frugal` | The eight flow skills and their scripts: `trace.py`, `change.py`, `review.py`, `adr.py`, `docs_check.py` |
| `extras/` | `frugal-extras` | `doc-to-md`, `docs-lookup`, `figma-export` and `correct` |
| `hooks/` | `frugal`, `frugal-gate` | The `guard-bash` and `trace-gate` hooks, and `stop-check`, which `/correct` installs |

For what each part does and runs, see the [Reference](https://adindabudi.github.io/frugal-ghcp-setup/reference.html).
