# The workflow

<p class="lede">Run one stage per chat and start each with its slash command. A stage asks its questions before it builds, ends with a script that says whether the work is done, and gives you the prompt for the next chat.</p>

<figure class="dg">
<p class="dg-title">A new project, one chat per stage</p>
<div class="dg-grid facts">
  <div class="dg-box do"><b>1. The spec</b><small><code>/prd-author</code>, then <code>/adr</code></small><small>Writes <code>docs/PRD.md</code> and <code>docs/adr/</code></small></div>
  <div class="dg-box do"><b>2. The build</b><small><code>/prd-to-release</code></small><small>Writes tests first, then the code</small></div>
  <div class="dg-box do"><b>3. Stronger tests</b><small><code>/tighten-tests</code></small><small>Writes the tests the build missed</small></div>
  <div class="dg-box do"><b>4. Review and fix</b><small><code>/review-change</code>, then <code>/fix-bug</code></small><small>Writes <code>docs/review.md</code>, then fixes</small></div>
</div>
<figcaption class="dg-note">Afterwards, every change and every bug gets its own chat: <code>/change</code>, <code>/fix-bug</code>.</figcaption>
</figure>

## Where to start

| You have | Start with |
| --- | --- |
| An idea or a brief | `/prd-author`, followed by the idea in a sentence or two |
| An FSD as a PDF or Word file | Install `frugal-extras`, attach the file, then type `/prd-author` |
| A PRD with requirement IDs | `/prd-to-release Build the app from docs/PRD.md.` |
| User stories for the next sprint | `/prd-author`, followed by the stories and their acceptance criteria ([Working in sprints](#working-in-sprints)) |
| Code that already exists | `/change`, `/fix-bug` or `/review-change` |

## Example: Splitbill, from an idea to a release

A small command-line tool that splits household bills. The replies are shortened.

### 1. The spec

In an empty folder where you ran `git init -b main`, open a chat, pick GPT-6 Luna and type:

```text
/prd-author A command-line tool that splits shared household bills and prints who owes whom.
```

`/prd-author` says the idea back in its own words, then asks every question that changes what gets built, each with a recommended answer, and waits:

```text
1. How are bills entered? Recommended: a CSV file with date, payer, amount, description.
2. How is a bill split? Recommended: equally among everyone in the household.
3. Currency and rounding? Recommended: one currency, two decimals.
4. A row with a bad amount? Recommended: stop and print "Line 4: amount is not a number".
5. What must not be built? Recommended: no accounts, no web page, no bank import.
```

Answer all of them in one message:

```text
1, 4 and 5 as recommended. 2: equally, unless a "shared by" column names the people. 3: euros.
```

`/prd-author` then writes `docs/PRD.md`, one requirement per line, each with an ID and an example that a test can copy:

```markdown
- **FR-1** `splitbill settle bills.csv` prints the payments that settle everyone, one per line.
  Example: Ana paid 90.00 shared by Ana, Ben and Cy -> "Ben pays Ana 30.00" and "Cy pays Ana 30.00".
- **FR-4** A row with an amount that is not a number stops the run.
  Example: line 4 holds "abc" -> prints "Line 4: amount is not a number" and exits with 1.
- **NFR-1** Settling 10,000 bills takes under 1 s on a laptop.
```

The reply starts with `PRD ready: 9 requirements, lint --strict clean`. If it suggests `/adr` for a choice that is expensive to undo, such as the language or the storage, type `/adr` in the same chat.

### 2. The build

Commit the spec (`git add docs && git commit -m "PRD"`), make a branch (`git switch -c build`), then in a **new** chat with GPT-6 Luna:

```text
/prd-to-release Build Splitbill from docs/PRD.md.
```

`/prd-to-release` asks its own questions first and waits, even when it only lists its assumptions. Then it writes one test per requirement with the ID in its name (`test_fr_4_bad_amount_stops_the_run`) and locks the tests. It writes the smallest code that passes them, proves every requirement with `trace.py check --run`, writes the README, and reports `Done: 9/9 requirements` or `NOT DONE: FR-7 (reason)`.

A PRD with more than about 40 requirements, or with several parts such as an API, a UI and a background job, gets a plan first and then one chat per milestone:

```text
/prd-to-release Build Splitbill from docs/PRD.md. Stop after docs/plan.md is written and committed: no tests or code in this chat.
```

```text
/prd-to-release Continue with the first milestone not done in docs/plan.md.
```

Between milestones, each reply suggests `/tighten-tests` in a new chat.

### 3. Stronger tests

A build's own tests caught about two thirds of the faults planted in it. One `/tighten-tests` request raised that to about 85%, for about 2 credits. In a new chat:

```text
/tighten-tests
```

### 4. Review, then fix

In a new chat:

```text
/review-change The branch build against main.
```

`/review-change` writes `docs/review.md`, with a severity, a place and a command that shows the problem for each finding. Fix the findings one at a time in the same chat, then merge:

```text
/fix-bug R1 from docs/review.md
```

### Every change after that

Each change and each bug gets its own chat:

```text
/change Add a --month 2026-11 option to settle; without it, settle uses every bill.
```

```text
/fix-bug settle crashes on a CSV file saved by Excel.
Steps: save bills.csv from Excel as "CSV (Comma delimited)", then run: splitbill settle bills.csv
Seen: UnicodeDecodeError: 'utf-8' codec can't decode byte 0xe9
Expected: it settles the file like any other CSV (FR-1).
```

Both end with `change.py check`, which fails if a test was lost or if the new test also passes on the old code. Before a release, `/release-docs` brings the docs up to date.

## Working in sprints

The spec can grow one sprint at a time. Spec the stories of the next sprint, build them, and add the stories of the sprint after that to the same `docs/PRD.md`. A user story with its acceptance criteria becomes a requirement with an ID and an example.

| In each sprint | Type, each in a new chat |
| --- | --- |
| Add the sprint's stories to the spec | `/prd-author Add these stories to docs/PRD.md: <each story with its acceptance criteria>` |
| Build them | `/prd-to-release Build the requirements in docs/PRD.md that have no test yet.` |
| A small story, or a change to what shipped | `/change <the story>` |
| A bug | `/fix-bug <the symptom, the steps, what you saw and what you expected>` |
| Before the sprint review | `/tighten-tests`, then `/review-change` |
| Before a release | `/release-docs` |

`/prd-author` and `/change` keep every ID and give each new requirement the next free number, so the tests and decisions that name an ID still point at the right requirement. The acceptance tests of earlier sprints stay locked. `trace.py check` fails when one of them loses lines, unless `trace.py lock --accept` recorded that you agreed to the change.

`frugal-gate` works in sprints too. Its hook lets a chat stop that changed only Markdown files, such as the chat that adds stories. A story added to the PRD after the tests were last locked waits, untested, until its build locks the tests again, so a bug fix before that build is not held to it. From then on, the build is held to every story it was given.

Use over several sprints is not measured.

### User stories with your own IDs

The checks only need each requirement to start with an ID, so stories can keep the IDs your backlog gave them. `US-12` works from the first story; another prefix, such as the Jira key `SHOP-101`, works once three stories use it. `/prd-author` writes `FR-` lines, so to keep your IDs, add the stories to `docs/PRD.md` yourself and build them with `/prd-to-release`, which first asks about anything the spec leaves open.

```markdown
- US-12: As a host, I want to create a room, so that players can join it.
  - Given the home page, when I press "Create room", then I see a 6-digit room code.
  - Given 20 players in the room, when a 21st joins, then they see "Room is full".
```

- Write the acceptance criteria under their story, without IDs of their own. A test covers the story when it names the ID, as in `test_us_12_room_is_full` or a `# US-12` comment. A criterion with its own ID, such as `AC-3`, is a requirement of its own and needs its own test.
- A non-functional target is checked only when the spec gives its number. Write it as a criterion of the story it affects (`Given 200 players, the scores appear within 2 seconds`) or as a line with its own ID.

## When the reply says NOT DONE

The agent can say "done" before the work is done, so go by the status line the checks write, and do what it says next.

| You see | Do this |
| --- | --- |
| `Done: 9/9 requirements` | New chat: `/tighten-tests` |
| A list of questions | Answer each with the exact value, in one message |
| Failing tests, or an error when you run the app | Paste each failing test's name and the first line of its error into the same chat |
| `NOT DONE` after two such turns | Switch to a stronger model in the same chat, send the message the `NOT DONE` reply gives, then switch back to Luna |
| Still failing after that | Ask a teammate for help, and show them the failing test and the `## Tried` lines in `docs/trace.md` |

The message for failing tests:

```text
These tests fail:
- test_fr_4_bad_amount_stops_the_run: expected exit 1, got 0
Fix the code, not the tests, then run the test command again.
```

If the agent cannot run the tests itself, for example when they fail only in CI, add each failing test's code and its full error message.
