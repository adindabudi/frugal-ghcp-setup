---
name: tighten-tests
description: Add the tests a later change would need to fail. Reads the spec (a PRD or requirements) and the tests, lists what the spec fixes that no test checks (worked examples, limits, quoted texts, rejected input), adds those tests through the public entry point, keeps every existing test, fixes a bug a new test shows, and ends with the whole suite and trace.py check passing. Use in a new chat after a build, a milestone or a change is done.
disable-model-invocation: true
---

# Tighten tests

Goal: a later change that breaks behaviour the spec fixes makes at least one test fail. Input: the spec (`docs/PRD.md`, or the document the user names) and the tests. Output: new tests, and a fix for each bug they show. Done when the whole suite passes through the README's `Test command:`, and with a PRD from /prd-to-release, `python3 <folder of the prd-to-release skill>/trace.py check --run` too. On Windows, use `py -3` (or `python`) where a command here says `python3`.

The `skill` tool does not list this skill (it is hidden from the model on purpose), so after a compaction read this file again with `view` (`<folder of the tighten-tests skill>/SKILL.md`).

Why: tests written in the same session as the code check what was built, not all that the spec fixes. In one PRD a build's own tests caught a median 68% of seeded faults (one changed line each), and most of the faults they missed broke behaviour the PRD specifies; one request in a new chat to add such tests raised that to about 85%, for about the credits of the build.

1. **Read.** The requirements and their worked examples (with IDs, `trace.py show <ID>`, several IDs at once), then the test files by range, and the code only as far as its public entry point (the CLI, the API, the page).
2. **List what no test checks.** Per requirement: each worked example with every result it names, both sides of each limit (the limit passes, one step past it fails), each text, status and field the spec quotes, empty, malformed and rejected input, order and rounding rules, and what must stay as it was. Leave out what a test already asserts. If the project runs a mutation tool (mutmut, Stryker, PIT), its surviving mutants that break specified behaviour belong on the list: in that PRD such a list added a little on top of the request.
3. **Write the tests.** Through the public entry point, with the spec's exact values, in the project's test files or new ones beside them, with the requirement ID in the test name when there is one. Delete, skip or weaken no test.
4. **Run them.** A new test that fails either reads the spec wrong or has found a bug. Reread the requirement. If the spec does not settle it, ask the user one question with your recommended answer and end the turn. If the program is wrong, fix it where it starts with the smallest change and name it in the report. Change no other code.
5. **Gate.** Run the whole suite. With `docs/trace.lock`, commit the tests and run `trace.py lock`, so that a later change cannot weaken them, then `trace.py check --run`.
6. **Report.** In the user's language: the tests added per requirement, each bug found with its test and fix, and what is still unchecked and why. End with the next step: when `docs/plan.md` has a milestone not done, a new chat with `/prd-to-release Continue with the first milestone not done in docs/plan.md.`; otherwise, for a branch, a review in a new chat before it merges: the bugs asked for in plain words, then `/review-change` to write them down.
