# Reference

## Skills

Each skill reads files, asks its questions once, writes files, and ends with a script that decides, without a model call, whether the work is done. The `frugal` skills run only when you type them.

| Skill | Use it for | Writes | Done when |
| --- | --- | --- | --- |
| `/prd-author` | An idea, a brief, a draft or an FSD, to a PRD | `docs/PRD.md` | `trace.py lint --strict` passes |
| `/adr` | Architecture decision records (ADRs) for choices that are expensive to undo | `docs/adr/NNNN-*.md` | `adr.py check` passes |
| `/prd-to-release` | A PRD to a tested release, in milestones when it is big | Tests, code, `docs/trace.md`, `docs/plan.md` | `trace.py check --run` passes |
| `/tighten-tests` | The tests a later change would need to fail | Tests, and fixes for what they find | The suite and `trace.py check` pass |
| `/review-change` | Writing down the review the chat just made, before the branch merges | `docs/review.md` | `review.py check` passes |
| `/fix-bug` | A bug, a failing test, a review finding | A failing test, then the fix | `change.py check` passes |
| `/change` | A new feature or a change to code that exists | A failing test, then the change | `change.py check` passes |
| `/release-docs` | README, guides and changelog from the working code | The docs the release needs | `docs_check.py` passes |

`frugal-extras` adds four skills:

- `doc-to-md` turns a PDF, Word, PowerPoint or Excel file into Markdown, on your machine.
- `docs-lookup` finds docs at the version the project pins, the latest versions, and known vulnerabilities.
- `figma-export` saves Figma frames as a PNG and a spec. It needs `FIGMA_TOKEN`.
- `/correct` is for when you have corrected the same mistake twice: it turns the mistake into a check that runs when the agent stops.

The model may call the first three by itself; you type `/correct`.

## What runs, and what it can reach

| Part | When it runs | What it can reach |
| --- | --- | --- |
| Rules (`frugal`) | Sent with every request, about 320 tokens | Nothing; they are text |
| Skills (`frugal`) | When you type them; their scripts go through Copilot's approval | Your project, as you |
| Guard (`frugal`) | Before each shell command the agent runs | The command text, and your decision model too, if you set one |
| Stop hook (`frugal-gate`) | When the agent stops after changing files other than Markdown, in a project with requirement IDs | Runs the project's `Test command:` and its docs' `console` examples, as you, without asking |
| `docs-lookup`, `figma-export` (`frugal-extras`) | When the model or you call them | Microsoft Learn, Context7, package registries and OSV; Figma with your token |
| `doc-to-md` (`frugal-extras`) | When the model or you call it | Your files; may download MarkItDown through `uvx` |

## The guard

Before each shell command, the guard lets plainly safe commands pass, denies catastrophic ones (`rm -rf /`, a downloaded script piped into a shell), and makes risky ones ask (`git push`, recursive deletes, `sudo`). It never approves a command: what it lets through still goes through Copilot's own approval. It is a safety net, not a security boundary. `GUARD_MODE=off` turns it off.

Optionally, a decision model judges every command that is neither plainly safe nor catastrophic. Set `DECISION_ENDPOINT` and `DECISION_DEPLOYMENT` to a Microsoft-Decision-1.1 deployment on Microsoft Foundry; the guard signs in with your `az login`. Without a decision model, the keyword filter decides alone.

## The stop hook

The `frugal-gate` plugin adds this hook. When the agent tries to stop after changing files other than Markdown, the hook sends it back, at most twice, while any of these is true:

- A requirement has no test, or no `Test command:` is written down.
- The tests fail, or they change files that git does not ignore.
- A locked test lost lines.
- A text the spec quotes is missing from the code.
- A docs link or `console` example fails.

After two returns, the agent must report `NOT DONE` with the next step. With a milestone plan (`docs/plan.md`), the hook checks only the milestones that have started. A requirement added to the PRD after the tests were last locked (`trace.py lock`) waits, untested, until its build locks them again ([Working in sprints](workflow.md#working-in-sprints)).

## The PRD

`/prd-author` writes the product requirements document (PRD) from a template, and `trace.py lint --strict` checks it. So that a test can check every requirement, a PRD needs:

- An ID at the start of each requirement, such as `FR-12` or `NFR-3`. Tests use it in their names.
- One worked example per requirement, with every result it sets: the output, the message, and what is saved.
- Exact texts in quotes, such as `"Household is full"`. If a tested requirement quotes a text and the code does not contain it, the check fails.
- Numbers instead of adjectives, such as "under 200 ms for 1,000 rows", and both sides of each limit.
- A list of what must not be built.
- The template's headings, `Example:` and `Test command:` in English, because the scripts read them. The rest can be in any language.

## Tools in a clone

Each tool needs only Python 3.8 or newer and its standard library, and each has `--help`.

| Tool | What it does |
| --- | --- |
| `tools/frugal_init.py` | Sets up a project: writes `.github/copilot/settings.json`, or with `--via files` copies the files into `.github/` |
| `tools/frugal_models.py pick` | Picks the low-cost model to build with from your account's live model list, ranked by measured credits per task |
| `tools/copilot-frugal` | Runs Copilot CLI with that model; your own `--model` wins |
| `tools/ghcp_usage.py sessions` | Lists your chats by credits, from the logs that VS Code and Copilot CLI keep |
| `tools/prompt_lint.py` | Finds dated prompting habits in your own instruction files and skills |
| `tools/enable_hooks.py` | Installs a hook into a project without plugins |
