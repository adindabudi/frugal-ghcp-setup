# Contributing

## Where things live

- Skills, hooks and their scripts live in `optional/`. `python3 tools/build_plugins.py` builds `plugins/` and
  `.github/plugin/marketplace.json` from them; never edit those by hand.
- The guide lives in `site/src/`. `bash site/build.sh serve` previews it (needs mdBook 0.5).

## Before a commit

```bash
python3 -m unittest discover -s tools/tests
python3 tools/build_plugins.py --check
python3 tools/check_skills.py
```

`check_skills.py` keeps each skill within its byte budget, lints the prompts, and checks the links and paths in the docs.

To try a change before it is released, load the plugin from your clone for one session: `copilot --plugin-dir ./plugins/frugal` (in VS Code, the `chat.pluginLocations` setting).

## Releases

The plugins share one version, in `VERSION`, and follow Semantic Versioning. While the major version is 0, a release that adds or changes what a skill, rule or hook does raises the minor version; one that only fixes a bug or a doc raises the patch version. A change users will notice gets a line under `## Unreleased` in `CHANGELOG.md` when it lands.

| Channel | Made by | Version |
| --- | --- | --- |
| Stable | `python3 tools/release.py stable` on `main`, then `git push origin main vX.Y.Z` | `X.Y.Z` |
| Prerelease | `python3 tools/release.py prerelease`, then `git push --force origin prerelease` and `git push origin vX.Y.Z-rc.N` | `X.Y.Z-rc.N` |
| Nightly | `.github/workflows/nightly.yml`, each night that `main` changed and its checks pass | `X.Y.Z-nightly.YYYYMMDDHHMM` |

`release.py stable` runs the checks above, writes `VERSION`, moves the Unreleased entries under the new version, rebuilds the plugins with the catalog pointed at the new tag, then commits and tags; `--dry-run` shows the release without making it, and `--bump patch` makes a patch release. `main`'s catalog serves each plugin from the latest release's tag, so a change on `main` reaches users only through a release. A pushed tag becomes a GitHub release with its notes (`.github/workflows/release.yml`), and a stable tag also publishes the guide. `python3 tools/release.py status` shows the latest release and each channel. Never set a version or edit the catalog by hand; a fork that publishes its own channels sets `REPO` in `tools/build_plugins.py` to itself.

## Rules

- **Code**: Python 3.8 or newer, standard library only, the same on Linux, macOS and Windows. Tests go in
  `tools/tests/` and use no network and no model call.
- **A skill is one stage with a contract**: its input files, its output files, and a script with no model call that
  says whether the work is done. It fixes only what that script names, in three tries at most, and records what it
  tried under `## Tried` so the next chat does not repeat it. It ends with the next step for the user. No subagents,
  model switches or review panels.
- **A flow skill runs only when typed** (`disable-model-invocation: true`), so it costs nothing until then. A skill
  the model may call sends its description with every request, so keep that description under 400 characters.
- **A mistake seen twice becomes a check** (a test, a lint rule, a `trace.py` check) that runs where the agent stops.
  Only what no script can see becomes a sentence, in the skill of the stage where it happens.
- **Plain text**: say each rule once, with its reason, and without capitals or "MUST". Keep examples generic, with
  no names from a project the skill was tuned on.
- **Claims**: give the number, or write "not measured".
- **Docs** are for the developer who installs the plugins: short, practical, in English.
- **Borrowed ideas**: write the text yourself, and credit the source in `THIRD_PARTY_NOTICES.md`.

Contributions are under the MIT license in `LICENSE`.
