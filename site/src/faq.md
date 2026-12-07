# FAQ

**What does it cost?**
The plugins are free and open source (MIT license). You pay Copilot credits as usual. The four rules add about 320 tokens to each request, and the skills cost nothing until you type one.

**Why GPT-6 Luna?**
Of the models tested, it cost the least for builds that passed. It passed all 227 acceptance tests of one PRD in 11 of 12 builds, at a median of 1.4 to 2.1 credits a build; Claude Sonnet 5.5 needed 25 to 46 credits for the same PRD. When a newer low-cost model arrives, `tools/frugal_models.py pick` picks it. The plugins work with any model; only the credits change.

**When should I use a stronger model?**
For one turn, when a test still fails after you gave Luna the failing tests twice. Then switch back.

**Which editors and plans?**
Any Copilot plan with agent mode works. VS Code and Copilot CLI load the plugins; JetBrains IDEs, Visual Studio and Xcode use the files route ([Install, step 5](install.md#5-without-plugins)). Linux, macOS and Windows all work.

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

**Can I trust "Done"?**
The status line at the start of the reply comes from a script (`trace.py check --run`, `change.py check`), so you can trust it more than the agent's own words. Still, run the tests yourself before you merge.

**Our spec is a PDF or Word file.**
Install `frugal-extras` and attach the file to `/prd-author`. `doc-to-md` turns it into Markdown on your machine first, with no model call.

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
