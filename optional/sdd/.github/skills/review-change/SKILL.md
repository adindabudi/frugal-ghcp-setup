---
name: review-change
description: Review a change before it merges, for a few requests. The scripts first (change.py facts and check, no model), then one pass over the diff, riskiest files first, that runs the program through its real entry point on inputs the tests do not use and writes docs/review.md with a severity, a location and a reproduction per finding, checked by review.py check. Use in a new chat for a branch, a pull request, the work of /change, or a build.
disable-model-invocation: true
---

# Review change

Goal: the bugs the tests let through, each one shown by a command, and an honest list of what was not checked. Input: a change, either the work since `change.py start` or a branch or commit (`--base main`). Output: `docs/review.md`. Done when `python3 .github/skills/review-change/review.py check` exits 0 and the user has the verdict. On Windows, use `py -3` (or `python`) where a command here says `python3`.

The `skill` tool does not list this skill (it is hidden from the model on purpose), so after a compaction read this file again with `view` (`.github/skills/review-change/SKILL.md`).

Why this shape: on six builds, a "review your work" turn in the chat that built them fixed neither failing build, repeated both wrong claims of done, and cost 0.45 times a build. A review in a session of its own (on Claude Haiku 5.5) that used each program the way its user would found 45 problems, every one of which reproduced, and one fix round on Luna then removed 6 of 11 hidden failures; but it cost more than twice a build, because it built large fixtures and ran the programs many times. So: a new chat, the scripts first, the diff instead of the whole repository, a few runs per claim, one pass. This skill stays on the chat's model and is not measured.

Start it in a new chat: the chat that made the change believes it is done.

1. **Facts first.** In one request run `python3 .github/skills/change/change.py facts` and `change.py check`, both with `--base <branch or commit>` when the change was not started with `/change`. `facts` lists the changed files riskiest first, the tests added and removed, the requirement IDs and the lines to look at; `check` runs the tests and the gate. Each problem `check` names is already a finding: write it down, do not derive it again. The scripts print all they need, so there is no need to read them.
2. **What the change claims.** Before reading code, list what the change must do: the request (`facts` prints it), each requirement ID in full (`python3 .github/skills/prd-to-release/trace.py show <ID>`; an ID the PRD does not have yet is a claim of the request), and what the user wrote. Each item gets a verdict by the end: checked and fine, a finding, or not checked.
3. **Read the diff, riskiest first.** `git diff <base> -- <file>`, one file at a time in the order `facts` prints, and the code around a hunk by range only. For a large change (more than about 1,500 changed lines) review the riskiest files and list the rest under Not checked.
4. **Use it where the tests do not go.** Read the code to decide where to look, but report only what you saw fail. For each claim, one or two runs through the real entry point (the command, the request, the page) with input the tests do not use: the boundary and one past it, empty, zero or negative, a wrong type or format, non-ASCII text, a second call or a restart, an error the code says it handles. Keep fixtures small and scratch files in a temporary folder; change no file of the repository except `docs/review.md`. Compare what comes out with the request or the PRD word for word. Then look past the diff: one consumer of each output the change touches (a format, a flag, a key, a column). Then, where `facts` tags a file with auth, secrets, input parsing or shell: input checked, no secret in the code, permissions enforced. Last, whether the README, the help text and the changelog now say what the code does.
5. **Write `docs/review.md`.** `python3 .github/skills/review-change/review.py new` (`--base` as in step 1) writes the template and prints what `check` requires. Fill it in the user's language, keeping its headings, field names, severities and verdict words, which `check` reads. One finding per bug, most severe first, at most ten:
   - Critical: data lost or exposed, a security hole, or the change cannot ship. High: a claim or requirement broken where a user meets it. Medium: a real bug off the main path. Low: a minor bug, or a doc or comment that says something wrong.
   - Critical and High need `Repro:` with the command, `Expected:` from the request or the PRD (with the ID), and `Actual:` pasted from the run. What you could not show by running it is not High: write it as Medium with the line it rests on, or under Not checked.
   - No style preferences and nothing whose worst case is cosmetic.
   - `Checked and fine`: the claims that held, and how you checked them. `Not checked`: what you did not check, and why; it is never empty.
   - The verdict follows from the severities: any Critical or High, request changes; only Medium or Low, approve with comments; none, approve.
6. **Gate.** Run `review.py check`. Fix only what it names and run it again, three runs at most.
7. **Report.** In the user's language: the verdict, one line per finding (`check` prints them), and what was not checked, under about 300 words; the details stay in `docs/review.md`. Then the next step: to fix, in this chat, where the code is already read, `/fix-bug R1 from docs/review.md`, one finding at a time from its Repro; or the user's decision to merge.
