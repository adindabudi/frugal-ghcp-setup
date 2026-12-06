---
name: correct
description: "Find the mistakes agents keep repeating in this repo and make each one impossible: architecture first, then types, then a lint whose error names the fix, then a test, docs last. Prove each check fails on a real past mistake. Use for /correct, right after correcting the same mistake twice."
disable-model-invocation: true
---

# Correct

Adapted from the `correct` skill of pstack by Lauren Tan (MIT, `LICENSE-pstack` in this folder); the sections below are its text. Type `/correct` right after you corrected the same mistake a second time, and say where the corrections are, for example `/correct I had to fix the same mistake twice in the last four commits.`

Measured: after a maintainer corrected the same missing changelog or docs entry twice, in 8 repositories, Luna made the entry in 2 of 16 new tasks; after one `/correct` session (about 2 credits; it wrote a check and a note in an instruction file) in 14 of 16, and in 13 of 16 without the pointer. A line stating the rule in `.github/copilot-instructions.md` made it in 16 of 16. Split on 7 of them (e54, e55): the note alone made it in 19 of 21 tasks (neither 1 of 21); the check alone, mostly run in pull-request CI, in 7 of 21 (e54) and 6 (e55), not shown to help; the same check run by a stop hook that sends its failure back in 21 of 21 (e55, an earlier one-check form of the hook below). Installed by `/correct` as below, the hook worked in 7 of 7 and the next tasks made the entry in 21 of 21 (e56).

So also run each check where the agent stops, with the stop-check hook that comes with this skill: `python3 <folder of the correct skill>/stop_check.py install` puts it into `.github/hooks/`, and each check is one line of `.github/hooks/stop-checks.txt`, run from the repository root by the shell, where `{base}` is the commit the work started from, `{head}` the work as one commit on top of it (uncommitted files included) and `{python}` the hook's Python. While a check fails, the hook sends its output back as the next prompt, at most twice in a row; `python3 .github/hooks/scripts/stop_check.py run` prints what it would say. Prove each line as written there, with `{base}` and `{head}` replaced by the commits before and after a past mistake and `{python}` by `python3`, not only the script it calls: in e58 a check proven by its script passed everything as its line ran it. Commit the hook with the check. A local session has no pull-request number yet: where the project's entries cite one, the rule says to write `#TBD` there until the pull request exists, and the check run at the stop accepts it (CI may still want the number); in e55 and e56, checks that wanted the number got made-up ones. The CLI loads a repository's hooks when it starts, in a folder it trusts. On Windows, use `py -3` (or `python`) where a command here says `python3`.

The operator keeps correcting agents in this repo for the same mistakes. Change the repo so the next agent can't make them.

Assume every contributor is an agent that sees only the files it opened, copies the nearest example, and takes the shortest path that compiles. Design the repo so a change that looks right from one file is right for the whole repo.

## Find the mistake classes

First, read recent commits, reverts, review comments, agent instruction files, and comments that explain workarounds. Group the mistakes into classes. A class counts once it has happened twice.

## Fix each class at the highest level that works

1. **Eliminate it with architecture.** Give each piece of state one owner and each task one supported way. Hide internals so the wrong import fails. Replace hand-synced lists with one source of truth. Delete old ways and dead code an agent would copy.
2. **Enforce it with types so the bad state can't be written.** If bad code still compiles, add a lint or CI check whose error names the file, type, or function to use instead. If the pattern is already common, fail only when a change adds more.
3. **Test the behavior.** Fix or delete any test that still passes when the behavior it checks breaks, or that fails when only the internals change.
4. **Write docs or agent rules last, only for judgment calls.** Nothing fails when an agent skips them.

## Fix and prove

Then fix the most frequent classes now, one commit each. Prove each new check fails on a real past mistake. Run the same command locally and in CI. Exceptions go on the offending line with a reason, an expiry date, and a human's approval.

## Keep the rule table

Last, keep a table in the agent instruction file that pairs each rule with what enforces it. When the operator corrects you, fix the mistake and add the rule. If the rule was already there and nothing enforces it, that's a repeat, so fix it at the highest level in the same change. Drop a rule once its mistake can't happen.

**Reply:** each class with its evidence, the level you picked, and why a higher level didn't work.
