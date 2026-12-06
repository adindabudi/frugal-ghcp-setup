#!/usr/bin/env python3
"""The findings file of a review (docs/review.md): write it from a template and check it, with no model call.

    review.py new [--base REF] [--force]   write docs/review.md from the template and print what check requires
    review.py check [FILE]                 exit 1 while the file breaks a rule below

A finding is a heading `### R1. High: <what is wrong>` (Critical, High, Medium or Low) followed by its fields:

    Where: app.py:120            path:line in the repository, several separated by commas
    Requirement: FR-3            the requirement ID, or none
    Repro: `<command>`           a command that shows it; required for Critical and High
    Expected: <what should be>   required for Critical and High
    Actual: <what it printed>    required for Critical and High
    Fix: <smallest fix>

check fails while a `<...>` of the template is left, the Verdict line is missing or not one of request changes,
approve with comments or approve, a finding has no valid severity, no Where, a path that does not exist or a line
past its end, a Critical or High finding lacks Repro, Expected or Actual, two findings share a number, the verdict
does not follow from the severities (any Critical or High: request changes; only Medium or Low: approve with
comments; none: approve; after hve-core's code-review skill, MIT), or the `Not checked` section is missing or empty.
Python 3.8 or newer, standard library only.
"""
import argparse
import datetime
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

REVIEW = "docs/review.md"
SEVERITY = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}
VERDICT = {"request changes": "request changes", "approve with comments": "approve with comments", "approve": "approve"}
FIELD_NAMES = {"where": "where", "requirement": "requirement", "repro": "repro", "expected": "expected", "actual": "actual",
               "fix": "fix"}
FIELD = re.compile(r"^\s*[-*]?\s*[*_]*(%s)[*_]*\s*:\s*(.*?)\s*$" % "|".join(FIELD_NAMES), re.I)
VERDICT_LINE = re.compile(r"^\s*[*_]*verdict[*_]*\s*:\s*[*_]*(.*?)[*_]*\s*$", re.I | re.M)
FINDING = re.compile(r"^###\s+(.*)$")
FINDING_TITLE = re.compile(r"^R(\d+)\.\s+([A-Za-z]+)\s*:\s*(\S.*)$")
NOT_CHECKED = re.compile(r"^##\s+not checked\s*$", re.I)
LOCATION = re.compile(r"`?([^\s`,:]+(?:[/\\][^\s`,:]+)*):(\d+)(?:-\d+)?`?")
NEEDS_PROOF = ("Critical", "High")
UNSET_BASE = "<the commit or branch the change is compared with>"

TEMPLATE = """# Review: <what was reviewed, in one line>

Base: {base} · Date: {date}
Verdict: <request changes | approve with comments | approve>

## Findings

### R1. <Critical | High | Medium | Low>: <what is wrong, in one line>

Where: <path>:<line>
Requirement: <the ID, or none>
Repro: `<a command that shows it>`
Expected: <what the PRD or the request says>
Actual: <what the command printed>
Fix: <the smallest change that fixes it>

## Checked and fine

- <what you checked, and how>

## Not checked

- <what you did not check, and why>
"""
# the template's own <...> texts; a check by exact text leaves real output such as <div> or List<String> alone
PLACEHOLDERS = sorted(set(re.findall(r"<[^<>\n]+>", TEMPLATE)) | {UNSET_BASE}, key=len, reverse=True)
RULES = ("A finding is `### R<n>. <severity>: <title>` with Where (path:line); Critical and High also need Repro (a "
         "command in backticks), Expected and Actual (paste what the command printed). The verdict follows from the "
         "severities: any Critical or High, request changes; only Medium or Low, approve with comments; none, approve "
         "(delete the R1 block). Keep `Not checked` with at least one line. Replace every <...>, then run "
         "`review.py check`.")


def find_program(name):
    """The full path of a program on PATH, or None. Windows also runs a program from the current folder before PATH,
    and the current folder can be an untrusted project, so there only absolute PATH folders count."""
    if os.name != "nt" or os.path.dirname(name):
        return shutil.which(name)
    exts = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
    names = [name] if os.path.splitext(name)[1].upper() in {e.upper() for e in exts} else [name + e for e in exts]
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        folder = folder.strip().strip('"')
        if folder and os.path.isabs(folder):
            for candidate in names:
                if os.path.isfile(os.path.join(folder, candidate)):
                    return os.path.join(folder, candidate)
    return None


def base_text(root, ref):
    if ref:
        return ref
    try:
        git = find_program("git")
        if not git:
            raise OSError("git is not on PATH")
        top = subprocess.run([git, "-C", str(root), "rev-parse", "--git-path", "frugal-change.json"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        path = pathlib.Path(top.stdout.strip())
        path = path if path.is_absolute() else root / path
        state = json.loads(path.read_text(encoding="utf-8"))
        return "%s (%s)" % (state["base"][:12], state["request"])
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return UNSET_BASE


def placeholder(text):
    return next((p for p in PLACEHOLDERS if p in text), None)


def cmd_new(a, root):
    path = root / REVIEW
    if path.exists() and not a.force:
        print("%s exists (the last review). Run `review.py new --force` to replace it, or check it with "
              "`review.py check`." % REVIEW)
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    text = TEMPLATE.format(base=base_text(root, a.base), date=datetime.date.today().isoformat())
    path.write_text(text, encoding="utf-8")
    print("wrote %s. %s" % (REVIEW, RULES))
    return 0


def sections(lines):
    """[(title, [(line number, text)])] of the ### findings, up to the next ## or ### heading."""
    out, current = [], None
    for number, line in enumerate(lines, 1):
        m = FINDING.match(line)
        if m:
            current = (m.group(1).strip(), number, [])
            out.append(current)
        elif line.startswith("#"):
            current = None
        elif current is not None:
            current[2].append((number, line))
    return out


def location_problems(root, value):
    problems, found = [], False
    for m in LOCATION.finditer(value):
        found = True
        path, line = root / m.group(1).replace("\\", "/"), int(m.group(2))
        if not path.is_file():
            problems.append("Where names %s, which is not a file in the repository" % m.group(1))
            continue
        with open(path, encoding="utf-8", errors="replace") as handle:
            count = sum(1 for _ in handle)
        if line < 1 or line > count:
            problems.append("Where names line %d of %s, which has %d lines" % (line, m.group(1), count))
    if not found:
        problems.append("Where needs path:line, as in `app.py:120`")
    return problems


def cmd_check(a, root):
    path = pathlib.Path(a.file) if a.file else root / REVIEW
    path = path if path.is_absolute() else root / path
    if not path.exists():
        print("No %s: run `review.py new`, fill it in, then check it." % path.relative_to(root).as_posix())
        return 1
    text = path.read_text(encoding="utf-8", errors="replace")
    lines, problems = text.splitlines(), []
    for number, line in enumerate(lines, 1):
        if placeholder(line):
            problems.append("line %d still holds template text: %s" % (number, placeholder(line)))
    verdicts = VERDICT_LINE.findall(text)
    verdict = VERDICT.get(verdicts[0].strip().lower()) if verdicts else None
    if not verdicts:
        problems.append("no Verdict line (`Verdict: request changes`, `approve with comments` or `approve`)")
    elif verdict is None and not placeholder(verdicts[0]):
        problems.append("Verdict %r is not request changes, approve with comments or approve" % verdicts[0].strip())
    findings, seen = [], set()
    for title, number, body in sections(lines):
        m = FINDING_TITLE.match(title)
        if not m:
            if re.match(r"R\d", title) or placeholder(title):
                problems.append("line %d: a finding heading is `### R1. High: <what is wrong>`" % number)
            continue
        rid, severity = "R" + m.group(1), SEVERITY.get(m.group(2).lower())
        if rid in seen:
            problems.append("%s is used twice" % rid)
        seen.add(rid)
        if severity is None:
            problems.append("%s: severity %r is not Critical, High, Medium or Low" % (rid, m.group(2)))
            continue
        fields = {}
        for _, line in body:
            f = FIELD.match(line)
            if f:
                fields.setdefault(FIELD_NAMES[f.group(1).lower()], f.group(2))
        if not fields.get("where"):
            problems.append("%s: no Where (path:line)" % rid)
        elif not placeholder(fields["where"]):
            problems += ["%s: %s" % (rid, p) for p in location_problems(root, fields["where"])]
        if severity in NEEDS_PROOF:
            for name in ("repro", "expected", "actual"):
                if not fields.get(name):
                    problems.append("%s is %s, so it needs %s" % (rid, severity, name.capitalize()))
            if fields.get("repro") and "`" not in fields["repro"]:
                problems.append("%s: put the Repro command in backticks" % rid)
        findings.append((rid, severity, m.group(3).strip(), fields.get("where", "")))
    expected = ("request changes" if any(s in NEEDS_PROOF for _, s, _, _ in findings) else
                "approve with comments" if findings else "approve")
    if verdict and verdict != expected:
        problems.append("Verdict is %s, but the findings make it %s" % (verdict, expected))
    starts = [i for i, line in enumerate(lines) if NOT_CHECKED.match(line)]
    if not starts:
        problems.append("no `## Not checked` section: list what the review did not check, and why")
    else:
        rest = lines[starts[0] + 1:]
        end = next((i for i, line in enumerate(rest) if line.startswith("#")), len(rest))
        if not any(line.strip() for line in rest[:end]):
            problems.append("`## Not checked` is empty: name at least one thing, or `- nothing: <why>`")
    if problems:
        for p in problems:
            print(p)
        print("review check: %d problem%s. Fix only these and run it again, three runs at most."
              % (len(problems), "" if len(problems) == 1 else "s"))
        return 1
    counts = ", ".join("%d %s" % (sum(1 for f in findings if f[1] == s), s) for s in ("Critical", "High", "Medium", "Low")
                       if any(f[1] == s for f in findings))
    print("review check: clean (verdict: %s%s)" % (verdict, "; " + counts if counts else ""))
    for rid, severity, title, where in findings:
        print("%s %s: %s (%s)" % (rid, severity, title, where))
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:  # a finding title in any language must not crash a cp1252 console or pipe
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["new", "check"])
    ap.add_argument("file", nargs="?", help="check: the review file (default docs/review.md)")
    ap.add_argument("--base", help="new: the branch or commit the change is compared with")
    ap.add_argument("--force", action="store_true", help="new: replace an existing docs/review.md")
    ap.add_argument("--root", default=".")
    a = ap.parse_intermixed_args(argv)  # an option before the file works on Python 3.8 to 3.11 too
    root = pathlib.Path(a.root).resolve()
    return {"new": cmd_new, "check": cmd_check}[a.command](a, root)


if __name__ == "__main__":
    sys.exit(main())
