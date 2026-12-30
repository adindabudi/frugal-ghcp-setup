# Troubleshooting

<p class="lede">Find the symptom, then do what the last column says.</p>

## Install

| Symptom | Why | Fix |
| --- | --- | --- |
| The skills are not in the `/` menu | The plugin is off or not installed, or the chat was open before the install | Run **Chat: Open Customizations**, select **Plugins**, turn `frugal` on, and open a new chat |
| Each skill is listed twice | The plugin is on, and the same skills were also copied into `.github/skills/` | Keep one route: remove the copies, or turn the plugin off for that workspace |
| The VS Code install link opens nothing | VS Code is not the browser's handler for `vscode:` links | Follow the steps by hand on [Install](install.md) |
| On Windows, `python3` says Python was not found | Windows maps `python3` to a Microsoft Store shortcut | If Python is installed, nothing: the skills use `py -3`. If not, run `winget install Python.Python.3.12` |
| A check prints `is a network or WSL folder` | The project was opened from Windows through `\\wsl.localhost` | Open the project with VS Code's WSL extension |
| `copilot plugin list` shows the old version after an update | The marketplace's catalog is kept until it is fetched again | Run `copilot plugin marketplace update frugal-ghcp-setup`, then `copilot plugin update --all` |
| `Marketplace "frugal-ghcp-setup" already registered` when you add a channel | Copilot CLI holds one channel at a time | Remove the one you have with `copilot plugin marketplace remove frugal-ghcp-setup --force`, then add the other ([Channels and updates](install.md#channels-and-updates)) |
| A skill or step in this guide is not in your install | The guide follows the latest stable release, and your install is older | Update, or check your channel: [Channels and updates](install.md#channels-and-updates) |

## Chats and cost

| Symptom | Why | Fix |
| --- | --- | --- |
| The chat runs on a model you did not pick | Every new chat starts on the organization's default, and a promotion card's button switches the model | Pick GPT-6 Luna before the first message, and close promotion cards with their **X** |
| Copilot CLI runs on the default model | A `model` in a settings file does not override the organization's default | Pass `--model gpt-6-luna`, or use `copilot-frugal` |
| A chat gets slow and expensive | A long chat re-sends its whole history, and near the limit it is compacted | Finish the step, commit, and start a new chat |
| Files of an old run come back | You edited and resent the first prompt, and VS Code restored that run's files | Start over in a new chat instead |
| A paid turn arrives after the chat seemed finished | A dev server that the agent left running has stopped, and the agent answers that | Before you leave a chat, stop what the agent started in **Background Shells** |
| `/review` or `/troubleshoot` ran something else | Those are Copilot's built-in commands | For a review, ask for the bugs in plain words, then type `/review-change`; for a bug, `/fix-bug` |
| The agent says "No questions" and stops | `/prd-to-release` always stops after its question step, so you see its assumptions first | Reply: `Assumptions accepted, no further answers. Continue.` |
| The agent spends requests on a PDF and reads nothing | The model got the binary file, not its text | Install `frugal-extras` and attach the file to `/prd-author` |
| Many commands wait for approval | Manual permissions, as recommended | Select **Allow Exact Command in this Session** for the test command and `trace.py` |

## Checks and hooks

| Symptom | Why | Fix |
| --- | --- | --- |
| "Blocked by the shell guard (deny: …)" | The command matched a catastrophic pattern, such as a downloaded script piped into a shell | If you meant it, run it yourself in a terminal |
| "Blocked by the shell guard (ask: …)" | The guard asks about risky commands (`git push`, recursive deletes, `sudo`) | Read the command, and approve it if you agree |
| The agent is sent back when it tries to stop | `frugal-gate` found a requirement with no test, no `Test command:` in the README, failing tests, a quoted text missing from the code, or a docs link or `console` example that fails | Let it work. After two returns, it reports `NOT DONE` with the next step |
| A check prints `SPEC TEXT NOT IN THE BUILD` | The spec quotes a text for a tested requirement, and no file of the code contains it | Change the code so the app shows that exact text. When the text in the spec is only an example, run `trace.py accept FR-3 "the text is an example only"` |
| A check prints "The docs do not match the software" | A relative link or a `console` example in the README or `docs/` fails | `docs_check.py` names each one that fails; fix the doc or the example |
| A check prints `TESTS CHANGED FILES` | The test run wrote files that git does not ignore | Make the tests write their files to a folder listed in `.gitignore` |
| "the test command did not finish within 240 s" | The suite runs longer than the check allows | Add a line such as `Test timeout: 600` under `Test command:` in the README. The stop hook waits at most 270 s, so run a slower suite in CI |
| A locked test is wrong, and the agent asks you | The agent may not change an agreed acceptance test on its own | If you agree, the agent records the change, for example `trace.py lock --accept "FR-3: exit code 2, agreed with the team"` |
| `change.py check` prints `NEW TESTS PASS ON THE STARTING COMMIT` | The new test also passes without the change, so it does not test the change | Ask for a test that fails without the change |
| `change.py check` prints `IDS OUT OF DATE` | The change left code that names a requirement the PRD does not have, or an ADR that is gone or replaced | Ask the agent to point it to the requirement or ADR the code serves now. When the match is not an ID, such as a model number, the agent records why: `change.py note "not an ID src/printer.py: FR-450 is a model number"` |
