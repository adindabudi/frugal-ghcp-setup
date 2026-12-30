# Frugal Setup for GitHub Copilot

[![Guide](https://img.shields.io/badge/guide-online-08D9D6)](https://adindabudi.github.io/frugal-ghcp-setup/)
[![License: MIT](https://img.shields.io/badge/license-MIT-252A34)](LICENSE)

Spec-driven development (SDD) for GitHub Copilot in VS Code and Copilot CLI, for new projects and for code that exists. With it, Copilot builds quality, complete software on a low-cost model. Every requirement in the spec gets a test, and a script says the work is done only when they all pass.

## Why Frugal Setup

- **Quality, complete software on a low-cost model.** On one product requirements document (PRD), GPT-6 Luna passed all 227 hidden acceptance tests in 11 of 12 builds, at 1.4 to 2.1 credits a build. Claude Sonnet 5.5 needed 25 to 46.
- **Greenfield and brownfield.** `/prd-author` and `/prd-to-release` take an idea, a brief or a functional specification (FSD) to a tested build. `/change`, `/fix-bug` and `/review-change` work on code that exists. Each change starts with a test that fails without it.
- **Simple and non-opinionated.** A meta harness that works inside Copilot's own agent loop: four short rules, eight skills you type, and checks with no model call. Your process, stack and tools stay as they are.
- **Waterfall or agile.** Spec the next increment, build it, and add the next sprint's stories to the same PRD. The tests of earlier sprints stay locked.

## Install

**VS Code:** [Install `frugal`](https://vscode.dev/redirect?url=vscode%3A%2F%2Fchat-plugin%2Finstall%3Fsource%3Dadindabudi%252Ffrugal-ghcp-setup%26plugin%3Dfrugal) and confirm the two prompts.

**Copilot CLI:**

```bash
copilot plugin marketplace add adindabudi/frugal-ghcp-setup
copilot plugin install frugal@frugal-ghcp-setup
```

You also need git and Python 3.8 or newer. To check the install, open a new chat and type `/`: the skills appear in the list.

This installs the **stable** channel, which changes only when a new version is released. To update, run `copilot plugin marketplace update frugal-ghcp-setup`, then `copilot plugin update --all`. Release candidates (`#prerelease`), nightly builds of `main` (`#nightly`) and fixed versions (`#v<version>`) are on the guide's [Install](https://adindabudi.github.io/frugal-ghcp-setup/install.html#channels-and-updates) page.

## Use

1. Pick **GPT-6 Luna** (Medium) before the first message of every chat.
2. Run one stage per chat and start it with its skill: `/prd-author`, then `/prd-to-release` and `/tighten-tests`; later `/change` and `/fix-bug`. For a review, ask for the bugs in plain words in a new chat, then type `/review-change` to write them down.
3. Answer the questions in one message. Go by the status line that the checks write: `Done: 9/9 requirements` or `NOT DONE: FR-7 (reason)`.

The [guide](https://adindabudi.github.io/frugal-ghcp-setup/) covers the install, the workflow with an example, do's and don'ts, troubleshooting and the FAQ.

## Plugins

| Plugin | What it adds |
| --- | --- |
| `frugal` | Four always-on rules (about 320 tokens a request), eight skills you type, and a guard that asks before risky shell commands |
| `frugal-extras` | `doc-to-md` (PDF or Office to Markdown), `docs-lookup` (current docs), `figma-export`, `/correct` |
| `frugal-gate` | A stop hook that sends the agent back while a requirement has no test or a test fails. It runs the project's tests as you, so turn it on per project |

## Repository

| Path | What it is |
| --- | --- |
| `optional/sdd/`, `optional/extras/`, `optional/hooks/` | The source of the skills and hooks; `tools/enable_hooks.py` installs a hook without plugins |
| `plugins/` | The plugins, built from `optional/` by `tools/build_plugins.py` |
| `VERSION`, `tools/release.py` | The latest release, and the tool that makes releases and the prerelease and nightly channels ([CONTRIBUTING.md](CONTRIBUTING.md)) |
| `tools/` | `frugal_init.py`, `frugal_models.py`, `copilot-frugal`, `ghcp_usage.py`, `prompt_lint.py`, and the build and checks |
| `site/` | The guide (mdBook) |

[Contributing](CONTRIBUTING.md) · [Third-party notices](THIRD_PARTY_NOTICES.md) · MIT [license](LICENSE)
