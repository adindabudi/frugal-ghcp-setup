# Working on frugal-ghcp-setup

This repository holds Copilot plugins (rules, skills, hooks) and the tools around them. Read `README.md` first; the
guide's source is in `site/src/`.

- Add-ons live in `optional/<addon>/.github/`. `plugins/` and `.github/plugin/marketplace.json` are built from them,
  so after an edit run `python3 tools/build_plugins.py`, and never edit the built files by hand. Versions, tags and
  the prerelease and nightly branches come from `tools/release.py` (CONTRIBUTING.md); never set a version by hand.
- Before a commit, run `python3 -m unittest discover -s tools/tests`, `python3 tools/build_plugins.py --check` and
  `python3 tools/check_skills.py`, which checks skill and doc budgets, prompt debt, links and paths. Keep personal
  paths and secrets out of tracked files.
- Write docs for the developer who installs the plugins: how to install, when to use what, the workflow, and what to
  do when something fails. Keep them short and in English.
- Say how far a claim is measured: give the number, or write "not measured". A new skill or rule stays "not measured"
  until an evaluation shows otherwise.
- Keep skills generic: no project they were tuned on, and no value from a hidden test suite.
- Use LF line endings and plain words. A change that users will notice gets an entry under Unreleased in
  `CHANGELOG.md`.
