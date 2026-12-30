# The workflow

<p class="lede">Run one stage per chat and start each with its slash command. A stage asks its questions before it builds, ends with a script that says whether the work is done, and gives you the prompt for the next chat.</p>

<figure class="dg">
<p class="dg-title">A new project, one chat per stage</p>
<div class="dg-grid facts">
  <div class="dg-box do"><b>1. The spec</b><small><code>/prd-author</code>, then <code>/adr</code></small><small>Writes <code>docs/PRD.md</code> and <code>docs/adr/</code></small></div>
  <div class="dg-box do"><b>2. The build</b><small><code>/prd-to-release</code></small><small>Writes tests first, then the code</small></div>
  <div class="dg-box do"><b>3. Stronger tests</b><small><code>/tighten-tests</code></small><small>Writes the tests the build missed</small></div>
  <div class="dg-box do"><b>4. Review and fix</b><small>A review in plain words, <code>/review-change</code>, then <code>/fix-bug</code></small><small>Writes <code>docs/review.md</code>, then fixes</small></div>
</div>
<figcaption class="dg-note">Afterwards, every change and every bug gets its own chat: <code>/change</code>, <code>/fix-bug</code>.</figcaption>
</figure>

## Where to start

| You have | Start with |
| --- | --- |
| An idea or a brief | `/prd-author`, followed by the idea in a sentence or two |
| An FSD as a PDF or Word file | Install `frugal-extras`, attach the file, then type `/prd-author` |
| A PRD with requirement IDs | `/prd-to-release Build the app from docs/PRD.md.` |
| User stories | `/prd-author`, followed by the stories and their acceptance criteria, or your backlog's IDs in `docs/PRD.md` ([User stories](#user-stories)) |
| Code that already exists | `/change`, `/fix-bug`, or a review in plain words that `/review-change` writes down |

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

In a new chat, ask for the bugs in plain words, and say what the change claims:

```text
Review the changes since main before they merge. Find the bugs: for each one, give the file, the line and what goes wrong.

The change: the Splitbill build, from docs/PRD.md.
```

Then, in the same chat, write the review down:

```text
/review-change --base main
```

`/review-change` copies every bug the review named into `docs/review.md`, one finding each with its place and a severity, and runs `review.py check` on it. On 66 pull requests with two planted bugs each, GPT-6 Luna named 0.93 of the bugs this way, as many as with the plain request alone (0.92), and `docs/review.md` kept all 367 bugs the reviews named, for about 0.75 credits a review. A skill that reviewed and wrote the file in one pass named fewer (0.90 against 0.95 on 63 such pull requests) at about 1.3 credits. Fix the findings one at a time in the same chat, then merge:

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

## Changes after the build

<figure class="dg">
<p class="dg-title">Which way, for a change after the build</p>
<ol class="dg-routes">
  <li><p class="when"><b>It explains what is built</b><small>A reason, a note, an example such as a request body</small></p><ol class="dg-chain"><li><span>Edit the file</span></li><li class="check"><span>The file's check</span></li><li><span>Commit</span></li></ol></li>
  <li><p class="when"><b>It changes what the software does</b><small>A new requirement, a message, a limit, a field</small></p><ol class="dg-chain"><li><span><code>/change</code></span></li><li><span>The requirement: a new ID, or the one it changes</span></li><li><span>A test that fails first</span></li><li><span>The code</span></li><li class="check"><span><code>change.py check</code></span></li></ol></li>
  <li><p class="when"><b>The software does not do what the PRD says</b><small>A bug</small></p><ol class="dg-chain"><li><span><code>/fix-bug</code></span></li><li><span>A test that fails with the bug</span></li><li><span>The fix</span></li><li class="check"><span><code>change.py check</code></span></li></ol></li>
  <li><p class="when"><b>Nobody has built it yet</b><small>The next sprint's <a href="#user-stories">stories</a></small></p><ol class="dg-chain"><li><span><code>docs/PRD.md</code> or <code>/prd-author</code></span></li><li><span><code>/prd-to-release</code></span></li><li class="check"><span><code>trace.py check --run</code></span></li></ol></li>
  <li><p class="when"><b>It replaces an accepted decision</b><small>Another database, host or framework</small></p><ol class="dg-chain"><li><span><code>/adr</code>: a new ADR</span></li><li><span>The old one: <code>superseded by NNNN</code></span></li><li class="check"><span><code>adr.py check</code></span></li><li><span><code>/change</code>, if the code must follow</span></li></ol></li>
  <li><p class="when"><b>The plan's order or notes</b><small>Move an ID only between milestones that have not started</small></p><ol class="dg-chain"><li><span>Edit <code>docs/plan.md</code></span></li><li class="check"><span><code>trace.py plan</code></span></li><li><span>Commit</span></li></ol></li>
</ol>
<figcaption class="dg-note">Start each skill in a new chat. The step in bold is the script that says whether the work is done, with no model call. The file's check is <code>trace.py lint --strict</code> for the PRD, <code>adr.py check</code> for an ADR and <code>trace.py plan</code> for the plan.</figcaption>
</figure>

A detail typed into a built requirement's rule is a change of what the software does: a quoted message there makes `trace.py check` fail until the code holds it. Quoted values after `Example:` are test data and are not looked for in the code.

## User stories

A story is a requirement once its line starts with an ID. Its acceptance criteria are its examples, and a test covers the story when the test names the ID.

<figure class="dg">
<p class="dg-title">Two ways to add stories to the spec</p>
<ol class="dg-routes">
  <li><p class="when"><b>Let <code>/prd-author</code> write them</b><small>When you do not need to keep your backlog's IDs</small></p><ol class="dg-chain"><li><span><code>/prd-author</code> with the stories</span></li><li><span>One requirement per story, with the next free <code>FR-</code> number</span></li><li class="check"><span><code>trace.py lint --strict</code></span></li></ol></li>
  <li><p class="when"><b>Keep your backlog's IDs</b><small><code>US-12</code> from the first story, a key such as <code>SHOP-101</code> once three stories use it</small></p><ol class="dg-chain"><li><span>Write them into <code>docs/PRD.md</code> yourself</span></li><li><span>Commit</span></li></ol></li>
</ol>
<figcaption class="dg-note">Either way, a new chat builds them with <code>/prd-to-release</code>. It first runs <code>trace.py init</code> and <code>lint</code> on the stories, then asks what they leave open.</figcaption>
</figure>

A story with its acceptance criteria:

```markdown
- US-12: As a host, I want to create a room, so that players can join it.
  - Given the home page, when I press "Create room", then I see a 6-digit room code.
  - Given 20 players in the room, when a 21st joins, then they see "Room is full".
```

- Write the criteria under their story, without IDs of their own. A test covers the story when it names the ID, as in `test_us_12_room_is_full` or a `# US-12` comment. A criterion with its own ID, such as `AC-3`, is a requirement of its own and needs its own test.
- A text in quotes is what the app shows, word for word: `trace.py check` fails until the code holds `"Room is full"`.
- A non-functional target is checked only when the spec gives its number. Write it as a criterion of the story it affects (`Given 200 players, the scores appear within 2 seconds`) or as a line with its own ID.

## Working in sprints

The spec can grow one sprint at a time: each sprint adds its stories to the same `docs/PRD.md`, and its build takes the requirements that have no test yet.

<figure class="dg">
<p class="dg-title">One sprint, each stage in a new chat</p>
<ol class="dg-steps">
<li><span><b>The stories.</b> <code>/prd-author Add these stories to docs/PRD.md: &lt;each story with its acceptance criteria&gt;</code>, or write them in with your backlog's IDs (<a href="#user-stories">User stories</a>).</span></li>
<li><span><b>The build.</b> <code>/prd-to-release Build the requirements in docs/PRD.md that have no test yet.</code></span></li>
<li><span><b>During the sprint.</b> <code>/change &lt;the story&gt;</code> for a small story or a change to what shipped, and <code>/fix-bug &lt;the symptom, the steps, what you saw and what you expected&gt;</code> for a bug.</span></li>
<li><span><b>Before the sprint review.</b> <code>/tighten-tests</code>, then a review in plain words that <code>/review-change</code> writes down.</span></li>
<li><span><b>Before a release.</b> <code>/release-docs</code>.</span></li>
</ol>
<figcaption class="dg-note">The next sprint starts again at step 1, in the same <code>docs/PRD.md</code>.</figcaption>
</figure>

`/prd-author` and `/change` keep every ID and give each new requirement the next free number, so the tests and decisions that name an ID still point at the right requirement. The acceptance tests of earlier sprints stay locked. `trace.py check` fails when one of them loses lines, unless `trace.py lock --accept` recorded that you agreed to the change.

`frugal-gate` works in sprints too. Its hook lets a chat stop that changed only Markdown files, such as the chat that adds stories. A story added to the PRD after the tests were last locked waits, untested, until its build locks the tests again, so a bug fix before that build is not held to it. From then on, the build is held to every story it was given.

Use over several sprints is not measured.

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
