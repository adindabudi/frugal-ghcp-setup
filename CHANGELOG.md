# Changelog

The plugins in `plugins/` share one version (`VERSION`), released with `tools/release.py`. Each entry says what changed
for someone who installed them.

## Unreleased

- `frugal` and `frugal-gate`: `trace.py` and `change.py` read a `features/` folder as code when an app's source folder
  (`src`, `app` or `lib`) is in its path, as in a feature-sliced app's `src/features/<name>/`. A `features/` folder
  without one still holds BDD tests, and a Gherkin `.feature` file is a test wherever it is. In a workshop test run on
  30 Dec 2026 the app's screens sat there: `check` reported 4 texts they show as not in the build from its first
  report to the end of the run, 70 minutes later, and the milestone stopped as not done; `lock` guarded the app's code
  as acceptance tests, so the agent put back dead code it had removed; and `change.py` would take a fix there for a
  changed test. The list of out-of-date IDs in the code now reads that code too. `lock` reads a path's folders from
  the project's top, as `check` does, so a project in a folder named `app/` keeps its BDD tests guarded.

## 0.2.0 - 2026-12-30

- Releases come in channels, as Copilot CLI's own do. The install command now gives the **stable** channel: the latest
  release, which changes only when a new version is released, where it used to follow every change on `main`.
  `#prerelease` gives release candidates (`X.Y.Z-rc.N`), `#nightly` the night's `main` when its tests pass
  (`X.Y.Z-nightly.YYYYMMDDHHMM`), and `#vX.Y.Z` one version for good. The plugins keep their names in every channel.
  Each release has its notes on GitHub's releases page, and the guide follows the latest stable release. The guide's
  Install page has the commands, under Channels and updates.
- `frugal`: a fourth always-on rule for code comments. A comment says only what the code cannot: the requirement,
  user story or ADR it serves and why, in a few plain words, so a later chat finds the code by the ID. The agent writes
  nothing about the chat and nothing the code already says, keeps other comments, and fixes one its change makes
  wrong. The rules now add about 320 tokens to each request, up from about 250. Not measured.
- `frugal`: `/review-change` writes down a review instead of making one. Ask for the bugs in plain words in a new
  chat (`Review the changes since main before they merge. Find the bugs: for each one, give the file, the line and
  what goes wrong.`), then type `/review-change --base main`: it copies every bug the review named into
  `docs/review.md`, one finding each, and runs `review.py check`. On 66 pull requests with two planted bugs each,
  GPT-6 Luna named 0.927 of the bugs this way against 0.917 with the plain request alone, and `docs/review.md` kept
  all 367 bugs the reviews named, at a median of 0.75 credits a review against 0.35. The skill that reviewed and
  wrote the file in one pass named fewer (0.902 against 0.952 on 63 such pull requests) at 1.27 to 1.38 credits, as
  did every shorter text tried that kept the review inside the skill. The skill is the 75 words that were measured,
  plus the line on `py -3` for Windows.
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
- `frugal` and `frugal-gate`: `trace.py check` also lists, without failing, the IDs in the code that are out of
  date: a requirement ID the PRD does not have, and an ADR that `docs/adr/` does not have or marks superseded,
  rejected or deprecated. It reads a requirement ID only as the PRD writes it with a requirement prefix, such as
  `FR-4` or `FSD-LGN-1`: a backlog key such as `SHOP-101` also names tickets, and with Spec Kit or OpenSpec only the
  ADRs are checked. The trace gate adds the list when it holds a chat back for another problem.
- `frugal`: `change.py check` fails when the change leaves such an ID that was not there at the start. When a match
  is not an ID, such as a model number, `change.py note "not an ID <file>: <why>"` lets it through. A change started
  with an older `change.py` is not held to it.
- `frugal` and `frugal-gate`: `trace.py` reads more of what you add under a requirement. Fenced code
  (```` ```json ````, ```` ```bash ````) is text: a `# comment` or a line that starts with `|` in it no longer cuts the
  requirement short in `show` and in the checks, and a line in it no longer starts a requirement or an ID scheme. A
  table indented under a requirement's list item, such as its fields or error codes, belongs to that requirement. In
  `docs/plan.md`, a `# comment` in a code block no longer starts a milestone. A code block in a list item ends with
  the item. A code block that is not closed hides nothing: the file's code blocks are then read as Markdown, as
  before, and `lint` and `plan` name the block, `lint --strict` and `plan` failing until it is closed.
- `frugal`: `adr.py check` reads fenced code as text too, so a YAML list or a `## ` line in a code block is no longer
  an option or a section. A code block that is not closed is a problem it names.
- The guide's FAQ says what installing a plugin puts in a project (nothing: the rules come with the plugin, and your
  own `.github/copilot-instructions.md` stays as it is) and how to add your own details to the PRD, an ADR or the
  plan. Do's and don'ts has a section on the edits that break a check, such as `Contoh:` for `Example:` or a table
  whose rows start with an error code.
- The guide's FAQ says whether to add RTK, a tool that shortens command output: replayed over 1,256 stored GPT-6 Luna
  sessions, it would have removed about 0.5% of the credits and hidden 20% of the changed lines of diffs.
- The guide's FAQ says when to edit the PRD, an ADR or the plan by hand and when to go through `/change`, `/adr` or
  `/prd-author`.
- The guide's workflow page draws the ways to change a built project and the steps of a sprint as diagrams. User
  stories have a section of their own with the two ways to add them: `/prd-author` writes them with `FR-` numbers, or
  you write them into `docs/PRD.md` with your backlog's IDs.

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
