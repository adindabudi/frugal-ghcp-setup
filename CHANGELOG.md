# Changelog

The plugins in `plugins/` share one version (`VERSION` in `tools/build_plugins.py`). Each entry says what changed for
someone who installed them.

## Unreleased

- `frugal`: on Windows the shell guard no longer fails on a command that holds a character outside the system code
  page, such as `❯` copied from test output. Python read the hook's input in that code page and the guard failed, so
  Copilot denied the safe command ("hook errored"): 3 times for one participant of a workshop on 8 Dec 2026. The
  guard now reads its input as UTF-8, as Copilot writes it.
- `frugal`, `frugal-gate` and `frugal-extras`: the trace gate and the stop-check hook of `/correct` read their input
  as UTF-8 too. On Windows a project folder with a letter such as `é` became a folder that does not exist, and the
  chat could stop without a check. Not seen at the workshop; found while fixing the guard.
- `frugal` and `frugal-gate`: `trace.py lock` and its check of the locked tests leave out the test files in the
  project's dependency folders, which `trace.py check` never reads: `node_modules`, `.venv`, `venv` and `.tox`. A workshop
  project that committed `node_modules` and ignored it later was told its acceptance tests had lost lines, and the
  agent moved the lock with `--accept`.
- `frugal-extras`: `doc-to-md` asks uvx for Python 3.11 to 3.13 unless `UV_PYTHON` names another. uv took the first
  Python it found, and MarkItDown does not install on 3.15, or on 3.14 on an Intel Mac or a Mac before macOS 14
  (`onnxruntime` has no wheel for them): the conversion failed 5 times for 4 participants of the workshop.

## 0.1.2 - 2026-12-06

- `frugal`: when the tests fail at the start of `/change` or `/fix-bug`, `change.py` names the first line that
  reports a failure. It used to take the first line with "error" or "fail" in it, which could be a test that had
  passed, such as `test_join_pin_errors`. Its start and its check also show the lines that report a failure, then
  the last lines, as `trace.py` does since 0.1.1.

## 0.1.1 - 2026-12-06

- `frugal-extras`: `/correct` and its stop-check hook give their measurements by date and no longer name the
  research log's experiment numbers.
- `frugal` and `frugal-gate`: `trace.py` no longer reads acceptance criteria that start with Given, When, Then, And
  or But and a number as requirement IDs, so they stay the examples of the user story above them.
- `frugal`: `/prd-to-release` asks one thing per question, recommends answers that keep the numbers, limits and loads
  the PRD and its source fix, and lists in its reply each requirement the answers changed, before and after. A
  requirement that still fails after two fixes is read next to its source before a stronger model is suggested.
- `frugal` and `frugal-gate`: `trace.py show` also prints the items of the source document that
  `docs/source-map.md` links to the requirement. When the test command fails, `check --run` and the trace gate show
  the lines that name a failure and then the last lines, not only the last 25 lines, which a cleanup step after the
  tests could fill.

## 0.1.0 - 2026-12-06

First public release.

- `frugal`: three always-on rules (stay on the chat's model, reply in the user's language, ask before guessing at a
  bug), the Frugal agent for Copilot CLI, eight skills you type (`/prd-author`, `/adr`, `/prd-to-release`,
  `/tighten-tests`, `/review-change`, `/fix-bug`, `/change`, `/release-docs`) with their checks (`trace.py`,
  `change.py`, `review.py`, `adr.py`, `docs_check.py`), and the `guard-bash` hook. No part of it runs a command from
  the repository by itself.
- `frugal-extras`: `doc-to-md`, `docs-lookup`, `figma-export` and `/correct`. `/correct` is measured on a changelog or
  docs entry left out twice (e53 to e57) and, in aggregate, on six other kinds of convention left out twice
  (translations, a second registry, a JSON schema, two async twins, type tests): after e58's test was inconclusive,
  e59 repeated it and it held, 18 of 18 tasks against 3 of 18. Nothing is claimed for one of those kinds on its own.
- `frugal-gate`: the `trace-gate` stop hook, turned on per project. With `docs/plan.md`, it checks only the milestones
  that have started. It lets a chat stop that changed only Markdown files, and a requirement added after the tests
  were last locked waits for its build, so the hook also works in sprints.
- The guide: install, the workflow with an example, do's and don'ts, troubleshooting, the FAQ and a reference.
