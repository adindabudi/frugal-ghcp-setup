# FAQ

**What does it cost?**
The plugins are free and open source (MIT license). You pay Copilot credits as usual. The four rules add about 320 tokens to each request, and the skills cost nothing until you type one.

**Why GPT-6 Luna?**
Of the models tested, it cost the least for builds that passed. It passed all 227 acceptance tests of one PRD in 11 of 12 builds, at a median of 1.4 to 2.1 credits a build; Claude Sonnet 5.5 needed 25 to 46 credits for the same PRD. When a newer low-cost model arrives, `tools/frugal_models.py pick` picks it. The plugins work with any model; only the credits change.

**When should I use a stronger model?**
For one turn, when a test still fails after you gave Luna the failing tests twice. Then switch back.

**Which editors and plans?**
Any Copilot plan with agent mode works. VS Code and Copilot CLI load the plugins; JetBrains IDEs, Visual Studio and Xcode use the files route ([Install, step 5](install.md#5-without-plugins)). Linux, macOS and Windows all work.

**Does installing a plugin add `.github/copilot-instructions.md` to my project?**
No. The four rules come with the `frugal` plugin, like its skills and its guard, and installing a plugin writes nothing into your project. While the plugin is on, Copilot sends the rules with every request; turn the plugin off or uninstall it, and they go with it. Your own `.github/copilot-instructions.md` stays as it is, and Copilot sends both. Only the team setup ([Install, step 4](install.md#4-set-up-a-project-for-the-team)) adds a file, `.github/copilot/settings.json`, which you commit.

Without plugins ([Install, step 5](install.md#5-without-plugins)), `frugal_init.py` writes the rules into `.github/copilot-instructions.md`, between `<!-- frugal-ghcp-setup:start -->` and `<!-- frugal-ghcp-setup:end -->`, and keeps the rest of the file. Run it again to update them. With `--done`, in either route, it also adds the Frugal agent's four done lines there, between their own markers. Use one route per project, or the rules come twice.

**Which languages and frameworks?**
Any. Prompts, PRDs and answers can also be in any human language. Only the template's headings, `Example:` and `Test command:` stay in English, because the scripts read them.

**We use GitHub Spec Kit or OpenSpec. Do we switch?**
No. Keep one workflow per project. Add `frugal` for the rules and the guard, and add `frugal-gate` if the agent should not stop while a requirement has no passing test.

**We have code but no PRD.**
`/change`, `/fix-bug` and `/review-change` need none. A small change needs no PRD either: one line that says what changes and what stays.

**Is it only for waterfall projects?**
No. Spec the next increment, build it, and add the next sprint's stories to the same PRD; [Working in sprints](workflow.md#working-in-sprints) has the steps. Use over several sprints is not measured.

**We write user stories, not FR and NFR. Does that work?**
Yes. The checks only need each story to start with an ID, such as `US-12` or a key from your backlog like `SHOP-101`. Put the acceptance criteria under the story, and give a non-functional target its number. [User stories with your own IDs](workflow.md#user-stories-with-your-own-ids) has an example.

**Should the agent delete code comments?**
No. The fourth rule asks for few, useful ones: the requirement, user story or ADR a piece of code serves and why, in a few plain words, as in `# FR-4: skip empty rows, never reject them`. A later chat finds that code by searching for the ID. The agent writes nothing about the chat and nothing the code already says, keeps the other comments, and fixes one its change makes wrong. `trace.py check` lists an ID in the code that the PRD no longer has or an ADR that was replaced, and `change.py check` fails when a change leaves one behind. Not measured.

**How many chats does a project take?**
One per stage. A PRD of up to about 40 requirements builds in one chat; a bigger one gets a plan and one chat per milestone. Each later change or bug gets its own chat.

**Should I turn the MCP servers off to save credits?**
No need. Copilot CLI, and VS Code with **Copilot** selected under the chat box, put only a short entry for each MCP tool in a request and load the tool's full description when the model uses it. 11 servers with 70 tools added about 1,700 tokens to each request, an estimated 1 to 2% of a Luna session. Keep the servers your project uses.

**Should I add RTK, or another tool that shortens command output?**
Not to save credits. Replayed offline over 1,256 stored GPT-6 Luna sessions in Copilot CLI (8,942 credits), the output of the commands RTK 1.3.0 rewrites cost 3.3% of the credits, and its filters would have removed about 0.5%. Most of what a session reads comes from Copilot's own tools, which RTK does not see, such as viewing files and searching, and an output already in the chat is read back from the prompt cache at a tenth of the price. In the same sessions, RTK would have hidden 20% of the changed lines of `git diff` and `git show`, and every block of print and log output that pytest captured, which a review and a bug fix need. Its hook does not break the prompt cache, but `rtk init --copilot` adds about 255 tokens to `.github/copilot-instructions.md`; add anything like it between chats. Not tested in new runs: telling a saving this small from chance would take hundreds of paired runs.

**Can I trust "Done"?**
The status line at the start of the reply comes from a script (`trace.py check --run`, `change.py check`), so you can trust it more than the agent's own words. Still, run the tests yourself before you merge.

**Our spec is a PDF or Word file.**
Install `frugal-extras` and attach the file to `/prd-author`. `doc-to-md` turns it into Markdown on your machine first, with no model call.

**Can I add my own details after `/prd-author`, `/adr` or the plan?**
Yes. The scripts read only a few parts of each file. Keep those, and add what you like around them:

| File | Keep | Checked by |
| --- | --- | --- |
| `docs/PRD.md` | Each requirement on its own line that starts with its ID. A new one takes the next free number, and no ID is used twice | `trace.py lint --strict` |
| `docs/adr/NNNN-*.md` | The `# NNNN.` title, the `Status:`, `Date:` and `Requirements:` lines, the five `##` sections, and an `Undo cost:` for each option | `adr.py check` |
| `docs/plan.md` | The first line (`Resume with /prd-to-release ...`), one heading per milestone, and each ID written out (`FR-1, FR-2, FR-3`, not `FR-1..FR-3`) | `trace.py plan` |

In the PRD, put a requirement's details right under it: text, a list, a code block, or a table indented under its list item. A heading, or a table that starts at the left margin, ends the requirement's text, and `trace.py show` prints a requirement only up to there.

In the plan, every heading starts a milestone, and every ID under it belongs to that milestone:
- Write notes as text or a list under the milestone, not under a heading of their own.
- Name an ID only in the milestone that delivers it, in notes too. An ID of a later milestone in an earlier one makes the stop hook ask for its test too early; `trace.py plan` lists an ID named twice.
- Move an ID only into a milestone that has not started.
- Keep the mark the agent puts on a finished milestone, such as `(done)` in its heading.

To check a file after an edit, ask the skill that wrote it, for example: `/prd-to-release Check docs/plan.md with trace.py plan, fix only what it lists, then stop.` [Do's and don'ts](do-dont.md#editing-the-spec-adrs-and-plan-yourself) shows the edits that break a check, each next to the one to use instead.

**Do I edit the file myself, or go through `/change`?**
It depends on whether the detail changes what the software must do:

| The detail | How |
| --- | --- |
| Context, a reason, a note, or an example of what is already built, such as a request body in a code block | Edit the file, run its check, commit |
| New or changed behaviour of what is already built: a new requirement, a message, a limit or a field | `/change <what changes>`: it writes the requirement with the next free ID, a test that fails first, then the code |
| Requirements nobody has built yet, such as the next sprint's stories | Edit `docs/PRD.md`, or `/prd-author Add these stories to docs/PRD.md: ...`; then `/prd-to-release` builds them |
| A decision that replaces an accepted ADR | `/adr`: a new ADR, and the old one's status becomes `superseded by NNNN`. Then `/change` if the code must follow |
| The plan's order or notes | Edit `docs/plan.md`, moving IDs only between milestones that have not started, then `trace.py plan` |

Edited by hand, a rule of a requirement that is already built makes `trace.py check` fail: a quoted text in it that the code does not contain is `SPEC TEXT NOT IN THE BUILD`, and a new requirement is `NO TEST names`. Quoted values after `Example:` are test data and are not looked for in the code.

**Can the PRD or an ADR hold API details, such as a JSON body?**
Yes. Put a body, a response or a command in a fenced code block (```` ```json ````, ```` ```bash ````) under the requirement: the checks read it as that requirement's text. Three things to watch:
- JSON written in a sentence without backticks counts as text the app must show, so `check` looks for its sample values in the code. Use backticks or a code block.
- A table that starts each row with a code, such as `| ERR-001 | ... |` on three rows, turns each code into a requirement. Start the row with something else: `| 400 | ERR-001 | ... |`.
- In docs other than the PRD, such as an ADR or `docs/api.md`, `docs_check.py` runs every ```` ```console ```` block and compares its output. Use ```` ```bash ```` for a command the reader runs.

**Does it send my code anywhere?**
The plugins have no server; their scripts run on your machine. Only optional parts connect to other services, and only when used: `docs-lookup` sends questions and package names to Microsoft Learn, Context7, package registries and OSV (the Open Source Vulnerabilities database); `figma-export` calls Figma with your token; and a decision model you set up for the guard receives the text of each command it judges. See [what runs](reference.md#what-runs-and-what-it-can-reach).

**Can the agent run something dangerous?**
Copilot asks before it runs a command, unless you allow everything. The guard adds a second check: it stops catastrophic commands and makes risky ones ask. It is a safety net, not a security boundary.

**Why is `frugal-gate` a separate plugin?**
Its stop hook runs the project's tests and docs examples as you, without asking. As a separate plugin, you can turn it on only in projects you trust.
