# Set up each chat

<p class="lede">Three habits decide most of what a chat costs.</p>

<ol class="dg-steps">
<li><span><b>Pick GPT-6 Luna</b>, Medium effort, 272K context, before the first message.</span></li>
<li><span><b>One stage per chat</b>, started with its slash command.</span></li>
<li><span><b>Answer the questions in one message</b>, with exact values.</span></li>
</ol>

## 1. Pick the model before the first message

<div class="shot-pair">
<figure class="shot">
<img src="assets/shots/x-org-default.png" alt="The model picker in VS Code with GPT-6.1 Sol marked Org default" width="464" height="239" loading="lazy">
<figcaption>Every new chat starts on the organization's default model. Here that was GPT-6.1 Sol, which cost 10 to 20 times more than Luna for the same short reply.</figcaption>
</figure>
<figure class="shot">
<img src="assets/shots/x-model-label.png" alt="The chat input in VS Code with GPT-6 Luna, Medium and 272K next to the model name" width="460" height="111" loading="lazy">
<figcaption>Pick <b>GPT-6 Luna</b>, <b>Medium</b>, <b>272K</b> in the chat box. A higher effort gave the same result for 1.3 times the credits.</figcaption>
</figure>
</div>

- Pick again in **every new chat**, also in the same workspace.
- Pick **before you send**: a model picked while a turn runs does not change that turn.
- Close the promotion cards in the Chat panel with their **X**, because their button switches the model.

## 2. One stage per chat

Every request re-sends the whole chat. The state lives in files (`docs/PRD.md`, `docs/plan.md`, the tests, the commits), so a new chat reads those and starts small. In three repeats, the work after a build (two changes, a review and its fixes) cost 3.0 to 4.4 credits in new chats and 6.8 to 17.9 credits in the build's own chat, with the same results.

| Start a new chat for | Stay in the same chat for |
| --- | --- |
| The build, after the PRD is written | `/adr` right after `/prd-author` |
| Each milestone of a big PRD | Fixing what a review found |
| A review | Still fixing the same failing test |
| After a compaction or a pause of 30 minutes or more | |

## 3. Answer in one message

Each skill asks its questions once, as a numbered list with a recommended answer for each, then waits. Answer all of them in one reply, with exact values: a number with its unit, or the exact text a user should see. For the questions you don't care about, end the reply with:

```text
Use your recommendations for the rest.
```

## Mode and permissions

Under the chat box, keep **Copilot**, **Interactive** and **Manual permissions**, so you see each command before it runs. For commands that repeat, such as the test command and `trace.py`, select **Allow Exact Command in this Session**. Outside a sandbox, don't allow all commands: the guard's questions would then be approved without anyone reading them.

## See what a chat cost

In VS Code, the last line of each response shows its credits, and the context window control in the chat box shows the session's total. In Copilot CLI, type `/usage`. To compare many chats, run `python3 tools/ghcp_usage.py sessions` from a clone.

## In Copilot CLI

```bash
copilot --model gpt-6-luna --reasoning-effort medium --context default
```

Without `--model`, a session starts on the organization's default model. From a clone, `tools/copilot-frugal` picks the model for you. `--max-ai-credits 30` stops a run that goes over 30 credits.

`copilot --agent frugal:Frugal` starts the CLI with the plugin's agent: the low-cost model, medium effort, built-in tools only, and four lines on when work counts as done. VS Code does not apply this agent, even when you pick it; there, `frugal_init.py --use core --done` adds the same four lines to the project's instructions.
