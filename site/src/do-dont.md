# Do's and don'ts

<p class="lede">Each habit that costs credits or breaks a check, next to the one to use instead.</p>

## The model and the chat

<div class="vs">
<div class="dont">

Don't: send the first message on the default model

On an organization default of GPT-6.1 Sol, one "OK" prompt cost **2.2 to 4.4 credits**.

</div>
<div class="do">

Do: GPT-6 Luna, Medium, picked before the first message

The same prompt: **0.22 credits**. Pick it again in every new chat.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: ask for subagents or panels

```text
Review this with three subagents on different premium models.
```

Subagents on premium models made the same work cost **74 to 112 times more**, with no gain in quality.

</div>
<div class="do">

Do: one model, one review

```text
Review the changes since main before they merge. Find the bugs: for each one, give the file, the line and what goes wrong.
```

One pass on the chat's model. Then `/review-change --base main` writes the bugs into `docs/review.md`.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: go on in the build's chat

Two changes, a review and its fixes, done in the build's long chat: **7.75, 6.82 and 17.92 credits** in three repeats.

</div>
<div class="do">

Do: a new chat per stage

The same work with one new chat per stage: **3.02, 4.37 and 3.54 credits**, with the same results.

</div>
</div>

## Before the build

<div class="vs">
<div class="dont">

Don't: build straight from a one-liner

```text
Build a CLI that splits household bills.
```

Every gap gets a guess, and you find the guesses in the code.

</div>
<div class="do">

Do: let the spec stage ask first

```text
/prd-author A command-line tool that splits shared household bills and prints who owes whom.
```

With one list of questions before the build, the builds handled **8.7 of 10** planted spec problems correctly on average, against 6.3 without it, for about 0.4 credits more.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: wave the questions through

```text
Whatever you think is best.
```

In 3 of 27 runs, one of the agent's suggestions added fields to an output format the PRD had fixed, which broke 5 other checks.

</div>
<div class="do">

Do: answer each one with exact values

```text
1 and 3 as recommended. 2: at most 20 people; the 21st sees "Household is full".
```

Exact values become examples in the PRD, and the tests copy them.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: take a recommended number without checking it

```text
NFR-2/NFR-3, where the load test runs. Recommended: staging,
10 games × 200 clients, every update under 250 ms.
```

The source asked for under 250 ms with 200 participants. The owner answered where the test runs and kept the 10 × 200, and one milestone spent ten tries and a 233-credit premium turn on 2,000 answers at once.

</div>
<div class="do">

Do: check each value against the source, then read what changed

```bash
git log -1 -p --word-diff=plain -- docs/PRD.md
```

`/prd-to-release` lists each requirement your answers changed, before and after. Compare every number with the FSD before the tests are locked.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: write requirements no test can check

```text
Import is fast, and errors are handled gracefully.
```

Two careful developers would build two different things.

</div>
<div class="do">

Do: an ID, an example, the exact text, a number

```text
FR-12 Import rejects an empty file. Example: import empty.csv
exits with 1 and prints "The file has no rows."
NFR-2 Importing 1,000 rows takes under 2 s on a laptop.
```

Without a time limit in the PRD, all 5 runs kept their naive first design.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: hand the agent a binary PDF

```text
Read the attached FSD.pdf and write the PRD.
```

With no converter, Luna spent **10 requests (0.80 credits)** on the binary file without reading one sentence.

</div>
<div class="do">

Do: let `doc-to-md` convert it first

```text
/prd-author Write the PRD from the attached FSD.
```

With `frugal-extras` installed, a 21-page FSD became Markdown on the machine in about 2 seconds, with **no model call**.

</div>
</div>

## Editing the spec, ADRs and plan yourself

You can add any detail after `/prd-author`, `/adr` or the plan. These edits break a check or the workflow.

<div class="vs">
<div class="dont">

Don't: give a requirement's ID to something else

```text
FR-3 Export to PDF.   (FR-3 used to be "Export to CSV")
```

The old tests still name FR-3, so `trace.py check` counts them for the new requirement, and the comments and ADRs that name FR-3 now point to the wrong one.

</div>
<div class="do">

Do: the next free number, and leave a dropped ID unused

```text
FR-14 Export to PDF.
```

`check` lists FR-14 until a test names it, and the code that still names an ID the PRD dropped.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: translate the words the scripts read

```text
- **FR-1** Simpan nama tamu. Contoh: input "Budi Santoso Wijaya" -> tersimpan.
Perintah test: `npm test`
```

`check` fails twice: the code must now contain the sample name (`SPEC TEXT NOT IN THE BUILD`), and there is no test command (`NO TEST COMMAND`).

</div>
<div class="do">

Do: keep `Example:` and `Test command:` in English

```text
- **FR-1** Simpan nama tamu. Example: input "Budi Santoso Wijaya" -> tersimpan.
Test command: `npm test`
```

The rest of the PRD can be in any language.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: put a requirement's details under a heading of their own

```markdown
- **FR-1** Create a payment.

### Request fields

| Field | Type |
```

A heading ends the requirement, and so does a table at the left margin: `trace.py show FR-1`, which the agent reads, stops before the fields.

</div>
<div class="do">

Do: details right under it, indented into its list item

```markdown
- **FR-1** Create a payment. Fields:

  | Field | Type |
  | --- | --- |
  | `amount` | number, more than 0 |
```

Text, a list, a code block and an indented table all belong to the requirement.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: start each row of a table with a code

```markdown
| ERR-001 | 400 | Amount must be positive |
| ERR-002 | 404 | Payment not found |
| ERR-003 | 409 | Duplicate key |
```

Three rows that start with the same prefix make a new kind of ID: `check` fails with `NO TEST names: ERR-1, ERR-2, ERR-3`.

</div>
<div class="do">

Do: start the row with something else

```markdown
| 400 | ERR-001 | Amount must be positive |
```

Only the first cell of a row can start a requirement.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: write a JSON body in a sentence

```text
FR-1 Create a payment. Body: {"amount": 50000, "description": "Lunch with the team"}
```

A quoted text of three words or more counts as text the app shows: `check` fails with `SPEC TEXT NOT IN THE BUILD: FR-1 "Lunch with the team"`.

</div>
<div class="do">

Do: a code block, or backticks

````markdown
```json
{"amount": 50000, "description": "Lunch with the team"}
```
````

The checks read a code block as text of the requirement above it, and do not look for its sample values in the code.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: name a later milestone's ID in an earlier one

```markdown
## Milestone 1: Sign in
- FR-1, FR-2. The session also feeds FR-9's audit log.

## Milestone 3: Audit
- FR-9
```

The stop hook then holds milestone 1 to a test of FR-9 as well.

</div>
<div class="do">

Do: each ID only in the milestone that delivers it, written out

```markdown
## Milestone 1: Sign in
- FR-1, FR-2. The session also feeds the audit log (milestone 3).
```

`trace.py plan` lists an ID named twice and one that no milestone names. It does not expand a range such as `FR-1..FR-9`.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: a `console` block for a command the reader runs

````markdown
```console
$ curl -s http://localhost:8080/health
ok
```
````

`docs_check.py` runs every `console` block in the README and `docs/`, ADRs too. With no server running it fails, and so do `/release-docs` and the stop hook.

</div>
<div class="do">

Do: `bash` for a command the reader runs

````markdown
```bash
curl -s http://localhost:8080/health
```
````

Keep `console` for a safe command whose output the doc shows, such as `--help`.

</div>
</div>

## During the build

<div class="vs">
<div class="dont">

Don't: send a generic check

```text
Check your work.
```

It fixed **1 of 24** builds that were failing a few tests. The agent said "done" on 12 of the 13 builds it had not fixed.

</div>
<div class="do">

Do: paste the failing tests, by name

```text
These tests fail:
- test_fr_12_import_rejects_empty_csv: expected 400, got 500
Fix the code, not the tests, then run the test command again.
```

It fixed **11 of 24**.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: move to a premium model for every failure

A premium "fixer" turn fixed as many stuck builds as Luna's own turns, at about **6 times the credits** per fix.

</div>
<div class="do">

Do: two Luna turns, then one stronger turn

If a test still fails after two Luna turns, use a stronger model for one turn in the same chat, then switch back to Luna. That turn fixed **11 of 16** stuck builds; a third Luna turn fixed 4.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: stop at the first green build

A build's own tests caught about **two thirds** of planted faults.

</div>
<div class="do">

Do: `/tighten-tests` in a new chat

One request raised that to about **85%**, for about 2 credits.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: send your guess about a bug's cause

```text
The settle output is wrong, probably the rounding in utils.py. Fix it.
```

A guess sends the agent to where you looked, which may not be where the bad value starts.

</div>
<div class="do">

Do: the symptom, the steps, what you saw and expected

```text
/fix-bug settle prints a wrong amount for a bill shared by three.
Steps: splitbill settle examples/three.csv
Seen: Ben pays Ana 30.01
Expected: Ben pays Ana 30.00 (FR-1)
```

When a report leaves out a fact, the agent asks one question before it edits. With that rule, **13 of 20** thin reports were fixed, against 6 of 20 without it.

</div>
</div>

## Tools and safety

<div class="vs">
<div class="dont">

Don't: let the agent write facts it does not know from memory

On Azure Bicep tasks that needed role IDs and model versions Luna did not know, **14 of 24** runs passed with only `web_fetch`. A wrong role ID still compiles, and it can grant the wrong access.

</div>
<div class="do">

Do: give it a docs tool

With `docs-lookup` from `frugal-extras`, **23 of 24** runs passed, at 0.45 times the credits. With the Microsoft Learn MCP server, 22 of 24, at 0.77 times.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: load long rules or a whole workflow on every request

Always-on workflows and long security texts cost **1.3 to 5 times the credits**, with no measured gain.

</div>
<div class="do">

Do: four short rules; the product's rules go in the PRD

About 320 tokens a request, and a rule in the PRD gets a test.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: allow every command outside a sandbox

Then every question from the guard was approved without a person seeing it: **4 of 4**.

</div>
<div class="do">

Do: manual permissions; allow repeats exactly

Select **Allow Exact Command in this Session** for the test command and `trace.py`, and read the other commands before you approve them.

</div>
</div>

<div class="vs">
<div class="dont">

Don't: copy the rules into `.github/copilot-instructions.md` while the plugin is on

The plugin already sends them, so each request carries them twice: about 320 tokens more.

</div>
<div class="do">

Do: one route per project

The plugin, or `frugal_init.py --via files` in tools that load no plugins. Keep your own instructions in `.github/copilot-instructions.md`; the plugin leaves that file alone.

</div>
</div>
