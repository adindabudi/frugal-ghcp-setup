#!/usr/bin/env python3
"""Where a change or a bug fix in an existing repository starts, and the gate it must pass, with no model call.

    change.py start "<the request in one line>"   record the starting point: the commit, the test command and its
                                                   result, the test names, and trace.py check when the PRD has IDs; a
                                                   change started at an older commit counts as committed and is closed
    change.py check [--base REF]                   the gate: exit 1 with one line per kind of problem (below)
    change.py note "<text>"                        record a reason the user reads in the report (forms below)
    change.py status                               the request, the starting point, the notes and the fixes tried
    change.py facts [--base REF]                   what a review starts from: the changed files riskiest first,
                                                   tests added and removed, requirement IDs, lines to look at

check fails while                                                      unless a note says why
  - the test command fails;
  - a test that was there at the start is gone;                        removed <name>: <why>
  - an added line skips a test or runs only some (skip, xit, .only);   skipped <file or name>: <why>
  - code changed and no test file did;                                 no test: <why>
  - the new and changed tests pass on the starting commit too, so      no failing test: <why>
    they do not check the change (they run there in a temporary git worktree);
  - an added line holds what looks like a private key or a token;      not a secret <file>: <why>
  - trace.py check names a problem it did not name at the start (a requirement without a test);
  - the code names a requirement ID the PRD does not have, or an ADR    not an ID <file>: <why>
    that is gone or replaced, that it did not name at the start;
  - the test command changes or creates a file git does not ignore, other than those it changed at the start.

With --base REF (a branch or a commit; its merge base with HEAD is used) check and facts need no start, as when
reviewing a branch; notes and the trace.py comparison then do not apply. The state lives in the git directory
(frugal-change.json), so there is nothing to commit. The test command is the `Test command: <command>` line of
README.md or docs/trace.md, or TRACE_TEST_CMD; it may run for `Test timeout: <seconds>` (a line in the same files), or
TRACE_TEST_TIMEOUT, or 240 seconds. Exit codes: 0 clean,
1 a problem, 2 cannot run (no git, no commit, no test command, no start). Python 3.8 or newer, standard library only.
"""
import argparse
import collections
import datetime
import hashlib
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
TRACE = HERE.parent / "prd-to-release" / "trace.py"
STATE = "frugal-change.json"
TRACE_FILE = "docs/trace.md"
TRIED = "## Tried"
# the file rules of trace.py, so both scripts count the same tests
SKIP_DIRS = {".git", "node_modules", "target", "__pycache__", ".venv", "venv", "dist", "build", ".github", "docs",
             ".pytest_cache"}
TEST_DIRS = {"test", "tests", "spec", "specs", "__tests__", "e2e", "acceptance"}
BDD_DIR, APP_DIRS = "features", {"src", "app", "lib"}  # src/features/<name>/ of an app is code, features/ alone is BDD
TEST_NAME = re.compile(r"(^test_.*|.*_test\.\w+|.*\.test\.\w+|.*\.spec\.\w+|.*Tests?\.(java|cs|kt)|.*_spec\.rb)$")
SOURCE_EXT = {".py", ".rs", ".go", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".java", ".kt", ".cs", ".rb", ".php", ".sh",
              ".bats", ".feature", ".c", ".cpp", ".swift", ".scala"}
CODE_EXT = SOURCE_EXT | {".html", ".vue", ".svelte", ".sql", ".css", ".scss", ".cjs"}
TEST_CMD = re.compile(r"^\s*(?:[-*]\s+)?[*_]*test command[*_]*\s*:\s*`*(.+?)`*\s*$", re.I)
TEST_TIMEOUT = re.compile(r"^\s*(?:[-*]\s+)?[*_]*test timeout[*_]*\s*:\s*`*(\d+)\s*(?:s|sec|seconds)?`*\s*$", re.I)
DEFAULT_TEST_TIMEOUT = 240
DEPENDENCY_DIRS = ("node_modules", ".venv", "venv", "env", "vendor")
# what a test run leaves behind when the project has no .gitignore for it: not part of a change
JUNK_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", "node_modules", ".venv", "venv",
             ".gradle", ".next", "coverage", "htmlcov"}
JUNK_FILES = re.compile(r"\.(pyc|pyo|class|o|obj)$|(^|/)(\.coverage|\.DS_Store)$")
JS = {".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"}
LIST = 8

# one test per match, named by the group "n"
LINE_TESTS = {
    ".py": [r"^\s*(?:async\s+)?def\s+(?P<n>test\w*)\s*\("],
    ".go": [r"^func\s+(?P<n>(?:Test|Fuzz|Example)\w*)\s*\("],
    ".rb": [r"^\s*(?:it|test|specify|scenario)\s*\(?\s*(?P<q>['\"])(?P<n>.+?)(?P=q)", r"^\s*def\s+(?P<n>test_\w+)"],
    ".php": [r"\bfunction\s+(?P<n>test\w+)\s*\("],
    ".swift": [r"\bfunc\s+(?P<n>test\w+)\s*\("],
    ".bats": [r"^\s*@test\s+(?P<q>['\"])(?P<n>.+?)(?P=q)"],
    ".sh": [r"^\s*@test\s+(?P<q>['\"])(?P<n>.+?)(?P=q)"],
    ".feature": [r"^\s*Scenario(?: Outline)?:\s*(?P<n>.+?)\s*$"],
}
for _ext in JS:
    LINE_TESTS[_ext] = [r"(?<![\w.$])(?:it|test)(?:\.(?:only|skip|todo|concurrent|failing))?\s*\(\s*"
                        r"(?P<q>['\"`])(?P<n>(?:(?!(?P=q)).)+)(?P=q)"]
# languages where an attribute marks the function that follows as a test
ATTRIBUTE = re.compile(r"#\[(?:\w+::)*test\]|@(?:Test|ParameterizedTest|RepeatedTest)\b|"
                       r"\[(?:Fact|Theory|Test|TestMethod|TestCase)\b")
ATTRIBUTE_NAME = {
    ".rs": [r"\bfn\s+(?P<n>\w+)"],
    ".java": [r"\bvoid\s+(?P<n>\w+)\s*\(",
              r"^\s*(?:(?:public|protected|private|static|final)\s+)*[\w<>\[\]]+\s+(?P<n>\w+)\s*\("],
    ".kt": [r"\bfun\s+`(?P<n>[^`]+)`", r"\bfun\s+(?P<n>\w+)"],
    ".cs": [r"\b(?:void|Task)\s+(?P<n>\w+)\s*\("],
}
SKIP_MARK = {
    ".py": r"@pytest\.mark\.(?:skip|skipif|xfail)\b|@unittest\.(?:skip\w*|expectedFailure)\b|\bpytest\.(?:skip|xfail)\(|"
           r"\.skipTest\(",
    ".go": r"\bt\.Skip(?:Now|f)?\(",
    ".rs": r"#\[ignore\b",
    ".java": r"@(?:Disabled|Ignore)\b",
    ".kt": r"@(?:Disabled|Ignore)\b",
    ".cs": r"\[(?:Ignore|Skip)\b|\bSkip\s*=\s*\"",
    ".rb": r"^\s*(?:skip|pending|xit|xdescribe|xcontext|fit|fdescribe|fcontext)\b(?!\s*[=:])|\bfocus:\s*true",
    ".php": r"markTest(?:Skipped|Incomplete)\(",
    ".swift": r"\bXCTSkip",
    ".bats": r"^\s*skip\b",
    ".sh": r"^\s*skip\b",
}
for _ext in JS:
    SKIP_MARK[_ext] = (r"(?<![\w.$])(?:it|test|describe|context|suite)\.(?:skip|todo|only)\b|"
                       r"(?<![\w.$])(?:[xf](?:it|describe|context)|xtest)\s*\(")
# shapes of keys and tokens that are rarely anything else; a generic `password = "..."` is only listed by facts
SECRET = re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b|"
                    r"\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{50,}\b|\bxox[abprs]-[A-Za-z0-9-]{10,}|"
                    r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}|AccountKey\=[A-Za-z0-9+/]{20,}|\bAIza[0-9A-Za-z_-]{35}\b|"
                    r"\bglpat-[A-Za-z0-9_-]{20,}")
SECRETISH = re.compile(r"(?i)\b(?:password|passwd|secret|api_?key|token)\b\s*[:=]\s*['\"][^'\"\s]{6,}['\"]")
LEFTOVER = re.compile(r"\bprint\(|console\.(?:log|debug)\(|\bdebugger\b|pdb\.set_trace\(|\bbreakpoint\(\)|"
                      r"binding\.pry|var_dump\(|\bdbg!\(|fmt\.Print(?:ln|f)?\(|\b(?:TODO|FIXME|XXX|HACK)\b")
REQUIREMENT_ID = re.compile(r"(?<![A-Za-z])(FR|NFR|REQ|US|AC|BR|SEC|PERF)[-_](\d{1,4})(?!\d)", re.I)
# path and added-line cues for the riskiest files first (after the risk classes of hve-core's code-review skill, MIT)
RISK = [(tag, re.compile(rx, re.I)) for tag, rx in [
    ("auth", r"auth|login|logout|session|passw|permission|\brole|\bacl\b|oauth|jwt|csrf"),
    ("secrets", r"secret|credential|api[_-]?key|private[_-]?key|crypt|cipher|hmac|\bcert|\btls\b|\bssl\b"),
    ("stored data", r"migrat|schema|\.sql\b|\bdb\b|database|insert\s+into|update\s+\w+\s+set|delete\s+from|"
                    r"alter\s+table|drop\s+table"),
    ("money", r"price|amount|money|balance|invoice|payment|billing|currency|credit|budget|decimal"),
    ("input parsing", r"pars|decode|deserial|json\.loads|yaml\.load|pickle|argv|argparse|request\.(?:args|form|json)|"
                      r"req\.(?:body|query|params)|upload"),
    ("shell", r"subprocess|os\.system|shell=true|child_process|\bspawn\(|runtime\.getruntime"),
    ("network", r"https?://|requests\.|fetch\(|urllib|socket|axios|http\.client"),
]]
NOTE_FORMS = ("removed <name>: <why>", "skipped <file or name>: <why>", "no test: <why>", "no failing test: <why>",
              "not a secret <file>: <why>", "not an ID <file>: <why>")
# the message of trace.py check --run, which fails on the same thing
TESTS_CHANGED = ("TESTS CHANGED FILES: the test command changed or created files that git does not ignore: %s. A test "
                 "run must leave the worktree as it found it, or every later chat starts from changes nobody made: "
                 "write what the tests produce (databases, reports, screenshots) under a folder in .gitignore, and make "
                 "the files the docs need with a command of their own.")


class Stop(Exception):
    """The script cannot run here: print the message and exit 2."""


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


def git(root, *args):
    binary = find_program("git")
    if not binary:
        return None
    try:
        p = subprocess.run([binary, "-C", str(root), "-c", "core.quotePath=false"] + list(args), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


def toplevel(path):
    top = git(path, "rev-parse", "--show-toplevel")
    if top is None:
        raise Stop("change.py needs a git repository: run `git init`, commit the current code, then start again.")
    return pathlib.Path(top.strip()).resolve()


def state_path(root):
    path = pathlib.Path((git(root, "rev-parse", "--git-path", STATE) or ".git/" + STATE).strip())
    return path if path.is_absolute() else root / path


def load_state(root):
    path = state_path(root)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except (OSError, ValueError):
        return None


def save_state(root, state):
    path = state_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def test_command(root):
    if os.environ.get("TRACE_TEST_CMD"):
        return os.environ["TRACE_TEST_CMD"]
    for name in ("README.md", TRACE_FILE):
        path = root / name
        if path.exists():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                m = TEST_CMD.match(line)
                if m and m.group(1).strip():
                    return m.group(1).strip()
    return None


def run_tests(root, command, env=None, timeout=None):
    """(passed, the whole output); the time limit is the project's (test_timeout), also for a worktree of it. A run
    that runs out of time is ended with every process it started: a test runner the shell started kept the output
    pipes open, so this waited for it to finish (Windows) or left it running."""
    timeout = timeout or test_timeout(root)
    if os.name == "nt" and str(root).startswith(("\\\\", "//")):
        return False, ("not run: %s is a network or WSL folder, and cmd.exe would run the command in the Windows "
                       "folder instead. Open the project in VS Code through its WSL extension (Remote - WSL), or from "
                       "a local drive" % root)
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    p = subprocess.Popen(command, shell=True, cwd=str(root), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env, **group)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(p)
        try:
            p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        return False, timeout_message(timeout)
    return p.returncode == 0, (out + "\n" + err).strip()


def kill_tree(p):
    try:
        if os.name == "nt":
            taskkill = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "taskkill.exe")
            subprocess.run([taskkill, "/F", "/T", "/PID", str(p.pid)], capture_output=True, timeout=30)
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    p.kill()


def test_timeout(root):
    """Seconds the test command may run: TRACE_TEST_TIMEOUT, else the line `Test timeout: <seconds>` in README.md or
    docs/trace.md, else 240."""
    if os.environ.get("TRACE_TEST_TIMEOUT"):
        return int(os.environ["TRACE_TEST_TIMEOUT"])
    for name in ("README.md", TRACE_FILE):
        path = root / name
        if path.exists():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                m = TEST_TIMEOUT.match(line)
                if m:
                    return int(m.group(1))
    return DEFAULT_TEST_TIMEOUT


def timeout_message(timeout):
    # without the way out in the message, agents spent requests looking for a hang in a suite that was only slow
    return ("the test command did not finish within %d s. A slow suite is not a failing test: if it only needs more "
            "time (benchmarks, browser tests), write `Test timeout: <seconds>` under `Test command:` in README.md, about "
            "twice the time one run takes, and run again" % timeout)


def indent_of(line):
    return len(line) - len(line.lstrip())


def tail(text, lines=25):
    """What a reader needs of a failing test run: a short output whole; of a long one, the lines that report a failure
    (with up to two more-indented lines under each, where a runner prints the error), then its last lines. A test
    script that cleaned up after its tests (docker compose down) printed 25 lines after them, and only those showed."""
    rows = [line[:300] for line in text.strip().splitlines()]
    if len(rows) <= lines:
        return "\n".join(rows)
    end, room, keep = len(rows) - lines // 2, lines - lines // 2, set()
    for i in reversed(range(end)):
        if len(keep) >= room:
            break
        if FAILED_LINE.match(rows[i]):
            keep.add(i)
            for j in range(i + 1, min(i + 3, end)):
                if not rows[j].strip() or indent_of(rows[j]) <= indent_of(rows[i]):
                    break
                keep.add(j)
    if not keep:
        return "\n".join(rows[-lines:])
    out, last = [], -1
    for i in sorted(keep)[-room:] + list(range(end, len(rows))):
        if i > last + 1:
            out.append("[...]")
        out.append(rows[i])
        last = i
    return "\n".join(out)


FAILED_LINE = re.compile(r"(?i)^\s*(?:not ok\b|fail(?:ed|ure|ures|ing)?\b|-{3} fail\b|\S*error\b|assert|traceback\b|"
                         r"panicked\b|# fail [1-9]|\u2139 fail [1-9]|[\u2716\u2717\u00d7\u25cf]\s)")
PASSED_LINE = re.compile(r"(?i)^\s*(?:[\u2714\u2713]|ok\b|pass(?:ed)?\b|\[pass\])")


def first_error(text):
    """The first line that reports a failure; a passing test is never it. Matching any line with "error" in it once
    named `\u2714 test_join_pin_errors...`, a test that had passed, as the failure at the start."""
    lines = text.splitlines()
    for line in lines:
        if FAILED_LINE.match(line):
            return line.strip()[:200]
    loose = re.compile(r"error|fail|exception|traceback|not found|cannot|no module", re.I)
    for line in lines:
        if loose.search(line) and not PASSED_LINE.match(line):
            return line.strip()[:200]
    return (text.strip().splitlines() or [""])[-1][:200]


def in_skipped_dir(rel):
    return any(p in SKIP_DIRS or p.startswith(".") for p in pathlib.PurePosixPath(rel).parts[:-1])


def in_test_dir(folders, name):
    """As trace.py: under a test folder, or under features/ when a Gherkin .feature file or no app source folder is
    in the path."""
    return bool(TEST_DIRS.intersection(folders)) or BDD_DIR in folders and (
        name.endswith(".feature") or not APP_DIRS.intersection(folders))


def test_side(rel):
    """A file of the tests: under a test folder or named like a test, any extension (fixtures count)."""
    parts = pathlib.PurePosixPath(rel).parts
    return not in_skipped_dir(rel) and (in_test_dir(parts[:-1], parts[-1]) or bool(TEST_NAME.match(parts[-1])))


def test_code(rel):
    return test_side(rel) and pathlib.PurePosixPath(rel).suffix in SOURCE_EXT


def code_file(rel):
    return pathlib.PurePosixPath(rel).suffix in CODE_EXT and not test_side(rel) and not in_skipped_dir(rel)


def test_names(rel, text):
    suffix = pathlib.PurePosixPath(rel).suffix
    line_rx = [re.compile(rx) for rx in LINE_TESTS.get(suffix, [])]
    attr_rx = [re.compile(rx) for rx in ATTRIBUTE_NAME.get(suffix, [])]
    names, waiting = [], 0
    for line in text.splitlines():
        if attr_rx:
            marker = ATTRIBUTE.search(line)
            if marker:
                line, waiting = line[marker.end():], 4
            if waiting:
                found = next((m for m in (rx.search(line) for rx in attr_rx) if m), None)
                if found:
                    names.append(found.group("n").strip())
                    waiting = 0
                elif not marker:
                    waiting -= 1
            continue
        for rx in line_rx:
            names.extend(m.group("n").strip() for m in rx.finditer(line))
    return names


def inventory_now(root):
    """{test name: count} over the test files of the working tree."""
    names = collections.Counter()
    for dirpath, dirnames, filenames in os.walk(str(root)):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in filenames:
            path = pathlib.Path(dirpath) / name
            rel = path.relative_to(root).as_posix()
            try:
                if test_code(rel) and path.stat().st_size <= 1_000_000:
                    names.update(test_names(rel, path.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                continue
    return names


def inventory_at(root, commit):
    names = collections.Counter()
    for rel in (git(root, "ls-tree", "-r", "--name-only", commit) or "").splitlines():
        if test_code(rel):
            names.update(test_names(rel, git(root, "show", "%s:%s" % (commit, rel)) or ""))
    return names


def junk(rel):
    return bool(JUNK_FILES.search(rel)) or any(p in JUNK_DIRS for p in pathlib.PurePosixPath(rel).parts[:-1])


def untracked(root):
    return [rel for rel in (git(root, "ls-files", "--others", "--exclude-standard") or "").splitlines()
            if rel and not junk(rel)]


def changed_files(root, base):
    """[(status A/M/D, path, lines added, lines deleted)] from `base` to the working tree, untracked files included."""
    status = {}
    for row in (git(root, "diff", "--name-status", "--no-renames", base) or "").splitlines():
        parts = row.split("\t")
        if len(parts) >= 2:
            status[parts[-1]] = parts[0][:1]
    out = []
    for row in (git(root, "diff", "--numstat", "--no-renames", base) or "").splitlines():
        parts = row.split("\t")
        if len(parts) == 3:
            added, deleted, rel = parts
            out.append((status.get(rel, "M"), rel, int(added) if added.isdigit() else 0,
                        int(deleted) if deleted.isdigit() else 0))
    for rel in untracked(root):
        try:
            count = len((root / rel).read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            count = 0
        out.append(("A", rel, count, 0))
    return out


def added_lines(root, base):
    """[(path, line number, text)] of every line added since `base`, untracked files included."""
    out, rel, number, header = [], None, 0, False
    for line in (git(root, "diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames", base) or "").splitlines():
        if line.startswith("diff --git "):
            rel, header = None, True
        elif header and line.startswith("+++ "):
            # git ends the line with a tab when the path has a space
            rel = line[6:].rstrip("\t") if line.startswith("+++ b/") else None
        elif line.startswith("@@"):
            header = False
            m = re.match(r"@@ -\S+ \+(\d+)", line)
            number = int(m.group(1)) if m else 0
        elif not header and line.startswith("+") and rel:
            out.append((rel, number, line[1:]))
            number += 1
    for rel in untracked(root):
        path = root / rel
        try:
            if path.stat().st_size > 1_000_000:
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        out.extend((rel, i, line) for i, line in enumerate(text.splitlines(), 1))
    return out


def skip_marks(lines):
    out = []
    for rel, number, text in lines:
        rx = SKIP_MARK.get(pathlib.PurePosixPath(rel).suffix)
        if rx and test_code(rel) and re.search(rx, text):
            out.append((rel, number, text.strip()))
    return out


def trace_command(root):
    """How to call trace.py from the project root: a relative path when it sits in the project, else absolute."""
    try:
        return "python3 " + TRACE.relative_to(root).as_posix()
    except ValueError:
        return "python3 " + TRACE.as_posix()


def trace_check(root):
    """trace.py check --all when the PRD has requirement IDs: {exit, missing, kinds, items, dated, text}, where items
    maps each kind of problem to the items it lists, and dated each out-of-date ID in the code ("file<TAB>ID") to the
    item trace.py printed for it; None without trace.py or IDs."""
    if not TRACE.exists():
        return None
    try:
        p = subprocess.run([sys.executable, str(TRACE), "check", "--all", "--root", str(root)], cwd=str(root),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode not in (0, 1):
        return None
    text, missing, items, dated = (p.stdout + p.stderr).strip(), set(), {}, {}
    for line in text.splitlines():
        m = re.match(r"^NO TEST names: (.*)$", line)
        if m:
            missing.update(x.strip() for x in m.group(1).split(",") if x.strip())
            continue
        m = re.match(r"^review, IDs in the code that are out of date: (.*)$", line)
        if m:
            for item in m.group(1).split("; "):
                # keyed without the line numbers: a line added above the ID does not make it new
                key = re.match(r"^(.+?):[\d,.]+ (ADR \d{4}|\S+) \(", item)
                if key:
                    dated["%s\t%s" % key.groups()] = item
            continue
        k = re.match(r"^([A-Z]{2,}(?: [A-Z]{2,})+)", line)
        if k:
            listed = line.split(": ", 1)[1] if ": " in line else line
            # an item that changes (a test file that lost more lines) reads as a new item
            items.setdefault(k.group(1), set()).update(x.strip() for x in re.split(r"; |, ", listed) if x.strip())
    return {"exit": p.returncode, "missing": sorted(missing), "kinds": sorted(items),
            "items": {kind: sorted(values) for kind, values in items.items()}, "dated": dated, "text": text}


def tried_lines(root):
    path = root / TRACE_FILE
    out, inside = [], False
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("#"):
                inside = line.strip() == TRIED
            elif inside and line.strip():
                out.append(line)
    return out


def dirty(root):
    return [row[3:] for row in (git(root, "status", "--porcelain", "--untracked-files=all") or "").splitlines()
            if row[3:] and not (row.startswith("??") and junk(row[3:]))]


def file_digest(path):
    try:
        size = path.stat().st_size
        if size > 20_000_000:  # a big database: its size and time say enough, without reading it
            return "%d:%d" % (size, path.stat().st_mtime_ns)
        return hashlib.sha1(path.read_bytes()).hexdigest()
    except OSError:
        return "missing"


def worktree_state(root):
    """{path: digest} of each file git lists as changed or untracked (not ignored), so the files a test run changes
    or creates can be named; None when git cannot say."""
    out = git(root, "status", "--porcelain", "--untracked-files=all", "-z")
    if out is None:
        return None
    state, entries, i = {}, out.split("\0"), 0
    while i < len(entries):
        entry, i = entries[i], i + 1
        if len(entry) < 4:
            continue
        if entry[0] in "RC":
            i += 1  # with -z the old path of a rename or copy is the next field
        rel = entry[3:]
        if not junk(rel):
            state[rel] = file_digest(root / rel)
    return state


def changed_by_run(before, after):
    """The files a run changed, created or restored, from worktree_state before and after it."""
    if before is None or after is None:
        return []
    return sorted(rel for rel in set(before) | set(after) if before.get(rel) != after.get(rel))


def watched_run(root, command):
    """run_tests, and the files the run changed: (passed, output, changed files)."""
    before = worktree_state(root)
    passed, output = run_tests(root, command)
    return passed, output, changed_by_run(before, worktree_state(root))


def short_list(items, limit=5):
    items = list(items)
    return ", ".join(items[:limit]) + (" (+%d more)" % (len(items) - limit) if len(items) > limit else "")


def resolve_base(root, ref):
    commit = git(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if commit is None:
        raise Stop("No commit or branch named %r." % ref)
    merge = git(root, "merge-base", commit.strip(), "HEAD")
    return (merge or commit).strip()


def base_of(root, a):
    """(the commit to compare with, the state of the change, or None with --base)"""
    if a.base:
        return resolve_base(root, a.base), None
    state = load_state(root)
    if state is None:
        raise Stop("No change started here. Run `change.py start \"<the request>\"` first, or name what to compare "
                   "with: `--base main` (a branch or a commit).")
    # the only value of the state file that reaches git as an argument: a commit id, never an option
    if not re.fullmatch(r"[0-9a-f]{7,64}", str(state.get("base", ""))):
        raise Stop("The saved start of this change names no commit (%s): run `change.py start --new \"<the request>\"`."
                   % state_path(root))
    return state["base"], state


def note_allows(state, kind, value=""):
    for note in (state or {}).get("notes", []):
        text = note["text"]
        if kind == "removed":
            # the whole name first: a JavaScript, Ruby or Gherkin test name may hold a comma or a colon
            if re.match(r"(?i)^removed\s+%s\s*:" % re.escape(value), text):
                return True
            m = re.match(r"(?i)^removed\s+(.+?)\s*:", text)
            if m and value in [x.strip() for x in m.group(1).split(",")]:
                return True
        elif kind == "skipped":
            m = re.match(r"(?i)^skipped\s+(.+?)\s*:", text)
            if m and any(x.strip() and x.strip() in value for x in m.group(1).split(",")):
                return True
        elif kind == "secret":
            m = re.match(r"(?i)^not a secret\s+(.+?)(?::\d+)?\s*:", text)
            if m and m.group(1).strip() == value:
                return True
        elif kind == "not an id":
            m = re.match(r"(?i)^not an id\s+(.+?)(?::\d+)?\s*:", text)
            if m and m.group(1).strip() == value:
                return True
        elif re.match(r"(?i)^%s\s*:" % re.escape(kind), text):
            return True
    return False


def cmd_start(a, root):
    if not a.request:
        raise Stop("Say what the change is: change.py start \"<the request in one line>\"")
    head = git(root, "rev-parse", "HEAD")
    if head is None:
        raise Stop("The repository has no commit yet: commit the current code first, so the gate has a starting point.")
    head = head.strip()
    old, changed = load_state(root), dirty(root)
    # commits since the old start mean that change was committed: in a workshop build the user committed a fix, the
    # tests had rewritten two screenshots, and the next /fix-bug was refused as if the old fix were still open
    closed = bool(old) and old["base"] != head
    if old and changed and not a.new and not closed:
        raise Stop("A change is in progress since %s (\"%s\", started %s): run `change.py status` to carry on with it. "
                   "To drop it and start from the code as it is now, run `change.py start --new \"<the request>\"`."
                   % (old["base"][:12], old["request"], old["started"]))
    command = test_command(root)
    if not command:
        raise Stop("NO TEST COMMAND: find how this project runs its tests (README, package.json scripts, Makefile, "
                   "pyproject.toml, the CI workflow), write `Test command: <command>` in README.md, run it once, then "
                   "start again.")
    passed, output, touched = watched_run(root, command)
    names, trace = inventory_now(root), trace_check(root)
    state = {"request": a.request, "base": head, "started": datetime.datetime.now().isoformat(timespec="seconds"),
             "dirty": changed, "command": command, "passed": passed, "first_error": "" if passed else first_error(output),
             "tests": dict(names),
             "trace": trace and {k: trace[k] for k in ("exit", "missing", "kinds", "items", "dated")},
             "touched": touched, "notes": []}
    save_state(root, state)
    if old and closed:
        print("closed the change started at %s (\"%s\"): there are commits since, so it was committed"
              % (old["base"][:12], old["request"]))
    elif old:
        print("replaced the change started at %s (\"%s\")" % (old["base"][:12], old["request"]))
    print("started \"%s\" at %s" % (a.request, state["base"][:12]))
    if changed:
        print("uncommitted at the start, so counted as part of this change: " + short_list(changed))
    print("test command: " + command)
    if passed:
        print("tests at the start: pass (%d test names found)" % sum(names.values()))
    else:
        print("TESTS FAIL AT THE START, before any change of yours. Tell the user which ones before you change "
              "anything (fix them first with /fix-bug, or go on with them failing):")
        print(tail(output, 15))
    if touched:
        print("the test command changed files git does not ignore, before any change of yours (not counted; tell the "
              "user): " + short_list(touched))
    if trace and "\nOpenSpec: " in "\n" + trace["text"]:
        print("OpenSpec: trace.py check %s; write the change in a change's spec delta, put the requirement's name in "
              "its test name, and read a requirement in full with `%s show \"<name>\"`" % (
                  "passes" if trace["exit"] == 0 else
                  "already fails at the start (%d requirements without a test), so only new problems count"
                  % len(trace["missing"]), trace_command(root)))
    elif trace:
        print("PRD: trace.py check %s; give the change a requirement ID, put the ID in its test name, and read a "
              "requirement in full with `%s show <ID>`" % (
                  "passes" if trace["exit"] == 0 else
                  "already fails at the start (%d requirements without a test), so only new problems count"
                  % len(trace["missing"]), trace_command(root)))
    tried = tried_lines(root)
    if tried:
        print("tried before (%s, do not repeat):\n%s" % (TRACE_FILE, "\n".join(tried[-10:])))
    return 0


def proof_on_base(root, base, state, before, now, tests, command, problem):
    """Run the new and changed test files on the starting commit: they must fail there."""
    copied = [f[1] for f in tests if f[0] != "D" and (root / f[1]).is_file()]
    if not copied:
        return
    result = old_run(root, base, copied, command)
    if result is None:
        print("new tests on the starting commit: not run (git worktree failed)")
        return
    passed, output = result
    added = sorted((now - before).keys())
    named = [n for n in added + [pathlib.PurePosixPath(r).stem for r in copied if test_code(r)] if n and n in output]
    if passed:
        if not note_allows(state, "no failing test"):
            problem("TESTS PASS WITHOUT THE CHANGE", "NEW TESTS PASS ON THE STARTING COMMIT: %s pass there too, so "
                    "none of them checks what changed. Assert something the change makes different, or change.py "
                    "note \"no failing test: <why>\"" % short_list(copied, 3))
    elif named:
        print("new tests on the starting commit: fail, as they should (%s)" % short_list(named, 3))
    else:
        print("new tests on the starting commit: the run failed but named none of them, so it proves nothing (%s)"
              % first_error(output))


def base_env(tree):
    """The environment of the run on the starting commit: its own code first on the Python path, so a project
    installed in development mode (a .pth file pointing at the working tree) imports the old code there."""
    paths = [str(tree / "src"), str(tree)] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])
    return dict(os.environ, PYTHONPATH=os.pathsep.join(paths))


def link_dir(source, target):
    """A symlink, or on Windows without the right to make one a directory junction, which needs no rights."""
    try:
        os.symlink(str(source), str(target), target_is_directory=True)
        return True
    except OSError:
        if os.name != "nt":
            return False
    try:
        import _winapi
        _winapi.CreateJunction(str(source), str(target))
        return True
    except (ImportError, OSError):
        return False


def unlink_dir(path):
    """Remove a link made by link_dir, never what it points at."""
    try:
        os.unlink(str(path))
    except OSError:
        try:
            os.rmdir(str(path))  # a junction
        except OSError:
            pass


def linked_on_the_way(base, rel):
    """True when a folder on the way from base to rel is a symlink: a link in the starting commit can point anywhere,
    and a copy into it would write there."""
    current = pathlib.Path(base)
    for part in pathlib.PurePosixPath(rel).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def old_run(root, base, copied, command):
    """Run the test command on `base` with the files in `copied` from the working tree: (passed, output), or None when
    the worktree cannot be made."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="change-base-"))
    tree, links = tmp / "tree", []
    try:
        if git(root, "worktree", "add", "--detach", str(tree), base) is None:
            return None
        for rel in copied:
            target = tree / rel
            if linked_on_the_way(tree, pathlib.PurePosixPath(rel).parent):
                continue
            if target.is_symlink():
                target.unlink()  # the link itself, inside the temporary worktree, never what it points at
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(root / rel), str(target))
        for name in DEPENDENCY_DIRS:
            if (root / name).is_dir() and not (tree / name).exists() and link_dir(root / name, tree / name):
                links.append(tree / name)
        return run_tests(tree, command, env=base_env(tree), timeout=test_timeout(root))
    finally:
        for link in links:
            unlink_dir(link)
        git(root, "worktree", "remove", "--force", str(tree))
        shutil.rmtree(str(tmp), ignore_errors=True)
        # only this run's entry: `git worktree prune` would also drop the user's worktrees that are not reachable now
        git(root, "worktree", "remove", "--force", str(tree))


def trace_against_start(root, state, problem):
    now = trace_check(root)
    if not now:
        return
    if state is None:
        print("PRD: trace.py check %s (no start to compare with, so not counted)" % (
            "passes" if now["exit"] == 0 else "fails"))
        if now["dated"]:
            print("PRD: IDs in the code that are out of date (not counted): " + "; ".join(now["dated"].values())[:600])
        return
    start = state.get("trace") or {}
    # a start recorded before change.py read these has nothing to compare with
    new_ids = [(key.split("\t")[0], item) for key, item in now["dated"].items()
               if "dated" in start and key not in start["dated"]
               and not note_allows(state, "not an id", key.split("\t")[0])]
    if new_ids:
        problem("IDS OUT OF DATE", "IDS OUT OF DATE in the code, new since the start: %s. Point each to the requirement "
                "or ADR the code serves now, or remove it (if one is not an ID: change.py note \"not an ID %s: <why>\")"
                % ("; ".join(item for _, item in new_ids)[:600], new_ids[0][0]))
    if now["exit"] == 0:
        print("PRD: trace.py check passes")
        return
    new_missing = sorted(set(now["missing"]) - set(start.get("missing", [])))
    if new_missing:
        # an OpenSpec requirement is named by its name, only in a test's name or title (trace.py naming_lines), unless
        # TRACE_OPENSPEC_MATCH=id ("tests by ID only")
        by_name = "\nOpenSpec: " in "\n" + now["text"] and "tests by ID only" not in now["text"]
        where = ("its name in the name or title of the test that checks it" if by_name
                 else "the ID in the name of the test that checks it")
        problem("TRACE", "REQUIREMENT WITHOUT A TEST: %s (put %s)" % (", ".join(new_missing), where))
    new_items = {}
    for kind, values in now["items"].items():
        if "items" in start:
            fresh = sorted(set(values) - set(start["items"].get(kind, [])))
        else:
            fresh = [] if kind in start.get("kinds", []) else values
        if fresh:
            new_items[kind] = fresh
    for kind, fresh in sorted(new_items.items()):
        problem("TRACE", "trace.py check, new since the start: %s: %s" % (kind, "; ".join(fresh)[:600]) + (
            "\n(the user asked to change that requirement? Commit, then run %s lock --accept \"<ID>: <what they "
            "asked>\")" % trace_command(root) if "LOCK" in kind else ""))
    if not new_missing and not new_items:
        print("PRD: trace.py check fails only on what it named at the start (not counted)")


def cmd_check(a, root):
    base, state = base_of(root, a)
    command = test_command(root) or (state or {}).get("command")
    if not command:
        raise Stop("NO TEST COMMAND: write `Test command: <command>` in README.md.")
    files, lines = changed_files(root, base), added_lines(root, base)
    problems, kinds = [], []

    def problem(kind, text):
        kinds.append(kind)
        problems.append(text)

    code = [f for f in files if code_file(f[1])]
    tests = [f for f in files if test_side(f[1])]
    print("%s since %s: %d files (+%d -%d): %d code, %d test, %d other" % (
        "change \"%s\"" % state["request"] if state else "changes", base[:12], len(files), sum(f[2] for f in files),
        sum(f[3] for f in files), len(code), len(tests), len(files) - len(code) - len(tests)))
    passed, output, touched = watched_run(root, command)
    before = collections.Counter(state["tests"]) if state else inventory_at(root, base)
    now = inventory_now(root)
    if passed:
        print("tests: pass (%s; %d test names, %d at %s)" % (command, sum(now.values()), sum(before.values()),
                                                            base[:12]))
    else:
        problem("TESTS FAIL", "TESTS FAIL (%s):\n%s" % (command, tail(output)))
    known = set((state or {}).get("touched", []))
    if [rel for rel in touched if rel not in known]:
        problem("TESTS CHANGED FILES", TESTS_CHANGED % short_list([rel for rel in touched if rel not in known], LIST))
    elif touched:
        print("the test command changes files it changed at the start too (not counted): " + short_list(touched))
    removed = [n for n in sorted((before - now).keys()) if not note_allows(state, "removed", n)]
    if removed:
        problem("TEST REMOVED", "TEST REMOVED: %s (restore it; if the request removes what it checks: change.py note "
                "\"removed %s: <why>\")" % (short_list(removed, LIST), removed[0]))
    marks = [m for m in skip_marks(lines) if not note_allows(state, "skipped", "%s %s" % (m[0], m[2]))]
    if marks:
        problem("TEST SKIPPED", "TEST SKIPPED OR FOCUSED, so other tests stop counting: %s (remove it, or change.py "
                "note \"skipped %s: <why>\")" % (short_list(("%s:%d %s" % (r, n, t[:80]) for r, n, t in marks), 4),
                                               marks[0][0]))
    if code and not tests and not note_allows(state, "no test"):
        problem("NO TEST", "NO TEST CHANGED: code changed (%s) and no test did. Add a test that fails without the "
                "change, or change.py note \"no test: <why>\" (a refactor the tests already cover)"
                % short_list(f[1] for f in code))
    secrets = [(r, n) for r, n, t in lines if SECRET.search(t) and not note_allows(state, "secret", r)]
    if secrets:
        problem("SECRET", "POSSIBLE SECRET: %s (read it from an environment variable or a file outside git; for a "
                "test value, change.py note \"not a secret %s: <why>\")" % (short_list("%s:%d" % s for s in secrets),
                                                                          secrets[0][0]))
    proof_on_base(root, base, state, before, now, tests, command, problem)
    trace_against_start(root, state, problem)
    for note in (state or {}).get("notes", []):
        print("note: " + note["text"])
    for text in problems:
        print(text)
    if problems:
        print("change check: %d problem%s: %s. Fix only these and run it again, three runs at most." % (
            len(problems), "" if len(problems) == 1 else "s", ", ".join(collections.OrderedDict.fromkeys(kinds))))
        return 1
    print("change check: clean")
    return 0


def cmd_note(a, root):
    state = load_state(root)
    if state is None:
        raise Stop("No change started here: run `change.py start \"<the request>\"` first.")
    if not (a.request or "").strip():
        raise Stop("Give the note, one of: %s." % "; ".join(NOTE_FORMS))
    state["notes"].append({"text": a.request.strip(), "at": datetime.datetime.now().isoformat(timespec="seconds")})
    save_state(root, state)
    print("noted: " + a.request.strip())
    return 0


def cmd_status(a, root):
    state = load_state(root)
    if state is None:
        raise Stop("No change started here: run `change.py start \"<the request>\"`.")
    files = changed_files(root, state["base"])
    print("change \"%s\", started %s at %s" % (state["request"], state["started"], state["base"][:12]))
    print("test command: %s; at the start: %s" % (state["command"], "pass" if state["passed"] else
                                                   "FAIL (%s)" % state["first_error"]))
    print("changed since: %d files: %s" % (len(files), short_list((f[1] for f in files), LIST)))
    for note in state["notes"]:
        print("note: " + note["text"])
    tried = tried_lines(root)
    if tried:
        print("tried before (%s, do not repeat):\n%s" % (TRACE_FILE, "\n".join(tried[-10:])))
    print("next: carry on with the change, then `change.py check`")
    return 0


def cmd_facts(a, root):
    base, state = base_of(root, a)
    files, lines = changed_files(root, base), added_lines(root, base)
    by_file = collections.defaultdict(list)
    for rel, _, text in lines:
        by_file[rel].append(text)
    print("review of %s..working tree: %d files (+%d -%d)" % (base[:12], len(files), sum(f[2] for f in files),
                                                             sum(f[3] for f in files)))
    if state:
        print("request: \"%s\"" % state["request"])
        for note in state["notes"]:
            print("note: " + note["text"])
    rows = []
    for status, rel, added, deleted in files:
        kind = "test" if test_side(rel) else "code" if code_file(rel) else "other"
        blob = rel + "\n" + "\n".join(by_file.get(rel, []))
        tags = [tag for tag, rx in RISK if rx.search(blob)] if kind == "code" else []
        rows.append(((kind != "code", -len(tags), -(added + deleted), rel), "%s %s (+%d -%d) %s%s" % (
            status, rel, added, deleted, kind, ": " + ", ".join(tags) if tags else "")))
    print("files, riskiest first:")
    for _, text in sorted(rows)[:25]:
        print("  " + text)
    if len(rows) > 25:
        print("  (+%d more files)" % (len(rows) - 25))
    before = collections.Counter(state["tests"]) if state else inventory_at(root, base)
    now = inventory_now(root)
    added, removed = sorted((now - before).keys()), sorted((before - now).keys())
    print("tests: %d names added%s; %d removed%s" % (len(added), ": " + short_list(added, 6) if added else "",
                                                     len(removed), ": " + short_list(removed, 6) if removed else ""))
    shrunk = ["%s (-%d)" % (f[1], f[3]) for f in files if test_side(f[1]) and f[3] > 0]
    if shrunk:
        print("test lines removed (read what each one checked): " + short_list(shrunk, 6))
    marks = skip_marks(lines)
    if marks:
        print("skipped or focused tests added: " + short_list("%s:%d" % (r, n) for r, n, _ in marks))
    ids = sorted({"%s-%s" % (m.group(1).upper(), m.group(2)) for _, _, t in lines for m in REQUIREMENT_ID.finditer(t)})
    if ids:
        print("requirement IDs in added lines: %s (`%s show <ID>` prints each)" % (short_list(ids, 15),
                                                                                  trace_command(root)))
    leftovers = ["%s:%d" % (r, n) for r, n, t in lines if code_file(r) and LEFTOVER.search(t)]
    if leftovers:
        print("print, debug or TODO lines added (keep only what the program needs): " + short_list(leftovers, LIST))
    secrets = ["%s:%d" % (r, n) for r, n, t in lines if SECRET.search(t) or SECRETISH.search(t)]
    if secrets:
        print("lines that may hold a secret: " + short_list(secrets, LIST))
    tried = tried_lines(root)
    if tried:
        print("tried before (%s): %d lines" % (TRACE_FILE, len(tried)))
    print("next: `change.py check%s` runs the tests and the gate; read the diff one file at a time: git diff %s -- <file>"
          % (" --base " + a.base if a.base else "", base[:12]))
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:  # a request, a test name or test output in any language must not crash a cp1252 console or pipe
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["start", "check", "note", "status", "facts"])
    ap.add_argument("request", nargs="?", help="start: the request in one line; note: the note")
    ap.add_argument("--base", help="check, facts: compare with this branch or commit instead of the start")
    ap.add_argument("--new", action="store_true", help="start: drop a change in progress and start over")
    ap.add_argument("--root", default=".")
    a = ap.parse_intermixed_args(argv)  # an option before the request works on Python 3.8 to 3.11 too
    try:
        root = toplevel(pathlib.Path(a.root).resolve())
        return {"start": cmd_start, "check": cmd_check, "note": cmd_note, "status": cmd_status,
                "facts": cmd_facts}[a.command](a, root)
    except Stop as stop:
        print(stop)
        return 2


if __name__ == "__main__":
    sys.exit(main())
