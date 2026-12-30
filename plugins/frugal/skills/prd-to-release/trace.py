#!/usr/bin/env python3
"""Requirement traceability for any language: do the tests name every requirement of the PRD or FSD?

A requirement is a PRD line that starts with an ID such as FR-3, NFR-2, REQ-01, FSD-LGN-001 or FR-3.1, as a heading,
bullet, numbered item or table cell. The ID scheme is detected from the document itself (a prefix that starts at
least 3 lines with different numbers), so the PRD can be in any language. A test covers a requirement when its file
mentions the ID (FR-3, FR_3, fr3, REQ-01, req_1). Plain text matching: it works for tests in any language and costs
no tokens beyond its short output.

    trace.py init     list the requirement IDs found in the PRD (read this first)
    trace.py show ID  one requirement in full (not cut at 90 characters) with what the design and architecture documents
                      say about it: the frame sections it names (H03b) and the lines that name its ID, then the
                      items of the source document that docs/source-map.md links to it; read this instead of
                      viewing a big spec file, whose tool output is cut
    trace.py lint     spec readiness: requirements with no checkable example, vague words, no out-of-scope list, and
                      items of the source document not accounted for; --strict exits 1 while any of these is open (the
                      gate of a stage that writes the PRD)
    trace.py source [FILE]
                      every item of the source document (an FSD or brief converted to Markdown in docs/source/: each
                      list item, table row and figure caption) and what docs/source-map.md says became of it: a
                      requirement ID, or a decision to leave it out (`out of scope: <the owner's answer>`, `waiver:`,
                      an ADR) or `not a requirement: <why>`; exit 1 while an item is not accounted for
    trace.py plan     with a big PRD: requirement IDs that docs/plan.md does not name (one milestone per heading)
    trace.py lock     record the commit whose tests are the agreed acceptance tests (docs/trace.lock); run it again
                      after each milestone's tests; it refuses while a test locked before has lost lines, unless
                      --accept "<ID>: <what the user agreed>" records that change in docs/trace.md
    trace.py check    exit 1 while a requirement has no test, a text, route, key or file the spec quotes for a tested
                      requirement is in no file of the build, locked tests lost lines, or the lock moved past such a
                      test without that record (docs/trace.lock edited by hand); --run also runs the tests, and fails
                      when the run changed or created a file git does not ignore. --json prints the result as one JSON
                      object instead, with every item and the same exit code: each requirement with the file and line
                      that define it, its status, the test lines that name it and its waiver, then each finding and
                      whether it blocks (the requirement-trace report 0.1.0). It also lists, without failing, the IDs
                      in the build's code (not docs, tests or JSON) that are out of date: a requirement ID the PRD
                      does not have (not with Spec Kit or OpenSpec), and an ADR that docs/adr/ does not have or marks
                      superseded, rejected or deprecated
    trace.py accept ID "reason"
                      record that the spec text `check` found missing for ID is not meant to appear in the build (the
                      spec's own example, another name for the same thing); listed in `report` for the user to audit
    trace.py report   markdown matrix for the PR description (ID, requirement, tests, status); when it is long, a
                      summary and the requirements without a test (--all prints every row); then the `## Tried`
                      section of docs/trace.md, the fixes that did not work
    trace.py gate     hook mode (agentStop): block the stop while a requirement has no test (with docs/plan.md, only in
                      the milestones that have started: one that names a tested requirement, else the first with a
                      requirement not waived; a requirement added to the PRD after the commit in docs/trace.lock waits,
                      untested, until a started milestone names it or the lock moves past it), the test command fails
                      or changes files, locked tests lost lines, the lock moved past them without a record or spec text
                      is in no file of the build; at most TRACE_GATE_MAX times (default 2) in a row. It lets the agent
                      stop when the session changed only Markdown files (it asked about the PRD, wrote it or added
                      stories to it), and when there is no PRD with requirement IDs; TRACE_GENERIC=1 asks once for a
                      generic review in that last case instead

Options: --root DIR (default .), --prd FILE (repeatable; default: the first of docs/PRD.md, PRD.md, docs/FSD.md,
FSD.md, docs/requirements.md, docs/spec.md, or the first *.md in docs/ whose name has PRD, FSD, SRS or spec),
--ref FILE (repeatable; the design and architecture documents; default: the .md files the PRD names, such as
docs/design/FRAMES.md). `accept` takes --value TEXT (repeatable) to record only the spec text that holds TEXT.
TRACE_PREFIXES=FR|NFR|REQ fixes the ID prefixes instead of detecting them.
OpenSpec (an openspec/ folder with specs/ and changes/, used when none of the files above is there, or with --prd
openspec): the requirements are the `### Requirement:` blocks that the changes in progress add, modify or rename, read
the way `openspec archive` applies them to openspec/specs (RENAMED, REMOVED, MODIFIED, ADDED). A change is in progress
once a task in its tasks.md is checked, or when TRACE_OPENSPEC_CHANGE=<change>[,<change>] names it;
TRACE_OPENSPEC_SCOPE=all checks every requirement of openspec/specs too. A test covers an OpenSpec requirement when the
words of its name stand in a row, in any case or spelling, where a test names itself: a test's name or title
(test_session_expiry_after_15_minutes, func TestSessionExpiry, it("session expiry ..."), a method under @Test, [Fact]
or #[test], @DisplayName, a Gherkin Scenario or tag), a test file's name (session_expiry_test.go), or a line that links
it on purpose (`# Requirement: Session expiry`, @pytest.mark.verifies_requirement("Session expiry"), a Playwright
tag: "@session-expiry", an OpenFastTrace tag [utest->req~session-expiry~1]). A comment, string or helper elsewhere in
a test file does not count, and where two names overlap the longest wins (test_password_sign_in names Password
sign-in, not Sign-in too). An ID the name starts or ends with (`### Requirement: AUTH-1 Session expiry`, read once at
least 3 names use the prefix) counts anywhere in a test file, as in a PRD; TRACE_OPENSPEC_MATCH=id counts the ID only,
never the name.
Waive one with `- Session expiry: deferred, <why>`. `check` also names each requirement a change modifies whose test
files did not change since the change began (git): a test of the old behaviour can still pass.
TRACE_OPENSPEC_STALE=block makes that stop the agent.
Waive a requirement on purpose with a line in docs/trace.md: deferred, descoped, manual or waived, then the reason:
    - FR-9: deferred, the user asked to skip it
The test command is the line `Test command: <command>` in README.md or docs/trace.md, or
TRACE_TEST_CMD. It runs from the project root for at most `Test timeout: <seconds>` (a line in the same files), or
TRACE_TEST_TIMEOUT, or 240 seconds. In `gate` it gets at most the hook's timeoutSec less 30 seconds: Copilot stops
a hook at its timeoutSec (300 in trace-gate.json) and the agent then finishes with no check, so a raised timeoutSec
needs TRACE_GATE_TIMEOUT set to the same number. A run that runs out of time is ended with every process it started.
`check` also lists quoted or backticked PRD values (commands, outputs, messages) that the tests naming a requirement
never use: a test can carry the ID and still test something else. TRACE_EXAMPLES=block makes this stop the agent.
For a requirement that a test names, `check` also looks for the texts, routes, keys and files its PRD text and the
documents it points at quote ("Waiting for players", `/api/import/template`, App.slnx) in the code, resources and
scripts of the project (not in docs or tests): a text that no file contains cannot be on screen. It needs no test and
no model. TRACE_BUILD_TEXT=warn only reports it; =off skips it. Placeholders ({n}, %s, a number) match any text.
Output stays under about 6,000 characters: an agent's tool moves a longer result into a file (8 KB in Copilot), which
costs more requests to read back. Long lists end with the IDs left out; --all prints everything (check, report, init,
show), for example `trace.py report --all > docs/trace-report.md` for a PR description.
"""
import argparse
import collections
import contextlib
import datetime
import hashlib
import html
import io
import json
import os
import pathlib
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile

KNOWN = "FR|NFR|REQ|US|AC|UC|BR|SEC|PERF"
# lookalikes that are not requirements, even when they start many lines in a row (Given, When, Then, And and But
# start a user story's acceptance criteria, which belong to the story above them)
NOT_IDS = {"HTTP", "HTTPS", "UTF", "ISO", "RFC", "SHA", "MD", "TLS", "SSL", "TCP", "UDP", "IPV", "V", "STEP", "SECTION",
           "CHAPTER", "PHASE", "ITEM", "NO", "VERSION", "APPENDIX", "SPRINT", "RELEASE", "CVE", "PORT", "UTC", "GMT", "SQL",
           "API", "TOP", "H", "P", "Q", "GIVEN", "WHEN", "THEN", "AND", "BUT"}
LINE_START = r"^\s*(?:#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|\|\s*)[*_`\[]*"
NUMBER = r"0*(\d{1,4}(?:[._]\d{1,3})*)(?!\d)"
CANDIDATE = re.compile(LINE_START + r"([A-Za-z]{1,8}(?:[-_][A-Za-z]{1,8})?)[-_ ]?" + NUMBER)
WAIVER_WORDS = r"deferred|descoped|manual|waived"
PRD_CANDIDATES = ("docs/PRD.md", "PRD.md", "docs/prd.md", "docs/FSD.md", "FSD.md", "docs/requirements.md", "docs/spec.md")
PRD_NAME = re.compile(r"(prd|fsd|srs|spec|requirement)", re.I)
SKIP_DIRS = {".git", "node_modules", "target", "__pycache__", ".venv", "venv", "dist", "build", ".github", "docs", ".pytest_cache"}
TEST_DIRS = {"test", "tests", "spec", "specs", "__tests__", "e2e", "acceptance"}
# features/ holds BDD tests (Gherkin .feature files and their steps), but a feature-sliced app keeps its screens in
# src/features/<name>/: with an app's source folder in the path, features/ holds code
BDD_DIR, APP_DIRS = "features", {"src", "app", "lib"}
TEST_NAME = re.compile(r"(^test_.*|.*_test\.\w+|.*\.test\.\w+|.*\.spec\.\w+|.*Tests?\.(java|cs|kt)|.*_spec\.rb)$")
SOURCE_EXT = {".py", ".rs", ".go", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".java", ".kt", ".cs", ".rb", ".php", ".sh", ".bats",
              ".feature", ".c", ".cpp", ".swift", ".scala"}
# a requirement a test can check names a value, a quoted string, code, an arrow or a worked example
CHECKABLE = re.compile(r"\d|`|\"[^\"\n]+\"|“[^”\n]+”|(?<!\w)'[^'\n]+'(?!\w)|[→⇒]|->|=>|\b(example|e\.g\.|given|then|"
                       r"output\w*|returns?|displays?|shows?)\b", re.I)
VAGUE = re.compile(r"\b(user[- ]friendly|robust|optimal|modern|seamless|scalable|fast|easy|intuitive|simple|efficient|"
                   r"appropriate|properly|as needed|etc)\b\.?", re.I)
_SCOPE_WORDS = r"(out of scope|non-goals?|not in scope)"
# a heading, or a label that starts a line or a list item ("Not in scope: GUI ...", "- **Out of scope:** ...")
OUT_OF_SCOPE = re.compile(r"^\s*(?:#{1,6}.*\b%s\b|(?:[-*+]\s+)?[*_]*%s[*_]*\s*:)" % (_SCOPE_WORDS, _SCOPE_WORDS),
                          re.I | re.M)
TEST_CMD = re.compile(r"^\s*(?:[-*]\s+)?[*_]*test command[*_]*\s*:\s*`*(.+?)`*\s*$", re.I)
TEST_TIMEOUT = re.compile(r"^\s*(?:[-*]\s+)?[*_]*test timeout[*_]*\s*:\s*`*(\d+)\s*(?:s|sec|seconds)?`*\s*$", re.I)
DEFAULT_TEST_TIMEOUT = 240
# Copilot stops a hook at its timeoutSec and the agent then finishes with no check at all, so `gate` gives the test
# command that time less GATE_MARGIN seconds for its other work. GATE_TIMEOUT is the timeoutSec of the shipped hook
# config (optional/hooks/trace-gate.json); TRACE_GATE_TIMEOUT tells the gate a raised one.
GATE_TIMEOUT, GATE_MARGIN = 300, 30
# what a test run leaves behind when the project has no .gitignore for it (the rule of change.py): not a changed file
JUNK_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", "node_modules", ".venv", "venv",
             ".gradle", ".next", "coverage", "htmlcov"}
JUNK_FILES = re.compile(r"\.(pyc|pyo|class|o|obj)$|(^|/)(\.coverage|\.DS_Store)$")
# Run 3 of the workshop build (20 Nov 2026): the tests wrote the guide's screenshots into docs/ on every run, so each
# later chat started from two changed files nobody had made, and change.py start refused to start a new fix.
TESTS_CHANGED = ("TESTS CHANGED FILES: the test command changed or created files that git does not ignore: %s. A test "
                 "run must leave the worktree as it found it, or every later chat starts from changes nobody made: "
                 "write what the tests produce (databases, reports, screenshots) under a folder in .gitignore, and make "
                 "the files the docs need with a command of their own.")
LOCK_FILE = "docs/trace.lock"
COMMIT_ID = re.compile(r"[0-9a-fA-F]{7,64}")  # the only lock value passed to git
PLAN_FILE = "docs/plan.md"
TRACE_FILE = "docs/trace.md"
ACCEPTED = "## Changed acceptance tests"
ACCEPTED_VALUES = "## Accepted spec values"
# one line per failed fix (`- FR-9, try 3: <what changed> -> <first failing line>`); the comma keeps it from reading as
# a waiver (`- FR-9: deferred`), and `report` prints the section, so a new chat does not repeat the same fixes
TRIED = "## Tried"
# A build in VS Code (4 Nov 2026) ran `report` and `check` 22 times at 9 to 20 KB, and `init` once at 25 KB;
# Copilot saved each result to a file and the agent read the files back in 52 more calls. Default output stays under
# BUDGET characters.
BUDGET = 6000
WAIVED_BUDGET, REVIEW_BUDGET, GAPS_BUDGET = 700, 1500, 2500
# `check --json` writes this report; its JSON Schema and conformance cases are in tools/tests/fixtures/trace_profile/
# of frugal-ghcp-setup, the repository this file comes from
REPORT_FORMAT, REPORT_VERSION = "requirement-trace", "0.1.0"
LOST_LINES = re.compile(r"^(.*) \(-(\d+) lines\)$")


def joined(entries, budget, more):
    """'; '-joined texts of (id, text) entries, cut before `budget` characters; `more(ids left out)` names the rest."""
    out, used = [], 0
    for i, (_, text) in enumerate(entries):
        if out and used + len(text) > budget:
            return "; ".join(out) + "; " + more([key for key, _ in entries[i:]])
        out.append(text)
        used += len(text) + 2
    return "; ".join(out)


def budget(a, size):
    """The character budget of one list: unlimited with --all."""
    return float("inf") if getattr(a, "all", False) else size


def norm_prefix(prefix):
    return prefix.upper().replace("_", "-")


def canon(prefix, number):
    return "%s-%s" % (norm_prefix(prefix), ".".join(str(int(n)) for n in re.split(r"[._]", number)))


def with_parents(rid):
    """FR-3.1.2 also stands for FR-3.1 and FR-3 when a test names only the longer ID."""
    if not re.fullmatch(r".+-\d+(?:\.\d+)*", rid):
        return [rid]
    prefix, number = rid.rsplit("-", 1)
    parts = number.split(".")
    return [prefix + "-" + ".".join(parts[:i]) for i in range(len(parts), 0, -1)]


def spec_kit_spec(root):
    """GitHub Spec Kit layout: the active feature in .specify/feature.json, else the newest specs/<feature>/spec.md."""
    pointer = root / ".specify" / "feature.json"
    try:
        feature = json.loads(pointer.read_text(encoding="utf-8")).get("feature_directory") if pointer.exists() else None
    except ValueError:
        feature = None
    if feature and (root / feature / "spec.md").exists():
        return root / feature / "spec.md"
    specs = sorted((root / "specs").glob("*/spec.md")) if (root / "specs").is_dir() else []
    return specs[-1] if specs else None


def find_prds(root, explicit):
    if explicit:
        return [pathlib.Path(p) if os.path.isabs(p) else root / p for p in explicit]
    for name in PRD_CANDIDATES:
        if (root / name).exists():
            return [root / name]
    spec_kit = spec_kit_spec(root)
    if spec_kit:
        return [spec_kit]
    if openspec_folder(root / OPENSPEC_DIR):
        return [root / OPENSPEC_DIR]
    docs = root / "docs"
    if docs.is_dir():
        for path in sorted(docs.glob("*.md")):
            if PRD_NAME.search(path.name):
                return [path]
    return []


# OpenSpec (github.com/Fission-AI/OpenSpec, 2.2.0, read on 25 Nov 2026) is plain Markdown without IDs. openspec/specs/
# <capability>/spec.md says what the system does now: `### Requirement: <name>` blocks under `## Requirements`, each with
# `#### Scenario:` examples. openspec/changes/<change>/specs/<capability>/spec.md says what a change does to it
# (`## ADDED Requirements`, MODIFIED, REMOVED, RENAMED with `- FROM:`/`- TO:` lines); archiving the change applies these
# in the order RENAMED, REMOVED, MODIFIED, ADDED and moves it to openspec/changes/archive/. The patterns below are those
# of OpenSpec's src/core/parsers/requirement-blocks.ts.
OPENSPEC_DIR = "openspec"
OS_SECTION = re.compile(r"^##\s+(.+)$")
OS_REQUIREMENTS = re.compile(r"^##\s+Requirements(?:[ \t]+#+)?\s*$", re.I)
OS_REQUIREMENT = re.compile(r"^###\s*Requirement:\s*(.+?)\s*$", re.I)
OS_REMOVED = re.compile(r"^\s*[-*+]\s*`?###\s*Requirement:\s*(.+?)`?\s*$")
OS_RENAMED = re.compile(r"^\s*[-*+]?\s*(FROM|TO):\s*`?###\s*Requirement:\s*(.+?)`?\s*$")
OS_SCENARIO = re.compile(r"^####\s+")
OS_TASK = re.compile(r"^\s*[-*+]\s+\[([ xX])\]", re.M)
OS_OPERATIONS = {"added requirements": "ADDED", "modified requirements": "MODIFIED", "removed requirements": "REMOVED",
                 "renamed requirements": "RENAMED"}
TRAILING_ID = re.compile(r"\s*[(\[]\s*([A-Za-z]{1,8}(?:[-_][A-Za-z]{1,8})?)[-_ ]?" + NUMBER + r"\s*[)\]]\s*$")
# the words of a name as a test writes them: SessionExpiry, session_expiry, HTTPServer, OAuth2, 2FA
WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+|[^\W\d_]+")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's empty tree, the base of a change in the first commit
# An ID scheme that a name starts with (AUTH-1 Sign-in) or ends with ((AUTH-1)), for the hint that names it: like a PRD,
# OpenSpec reads a prefix as IDs once at least 3 names use it (or TRACE_PREFIXES names it).
OS_ID = re.compile(r"^([A-Z]{1,8}(?:-[A-Z]{1,8})?)-\d|\(([A-Z]{1,8}(?:-[A-Z]{1,8})?)-\d[\d.]*\)\s*$")
# Where a test names itself, in the test frameworks of most languages. Only there, and in a test file's own name, does
# an OpenSpec requirement's name count: a comment, string or helper of a test file can hold the same words by chance
# (a fixture session_expiry_clock passed to the test of another requirement).
# A declaration whose name says it is a test (def test_x, func TestX, func (s *S) TestX, class XTest, fn test_x,
# function testX, fun `x y`): its name counts.
TEST_DECL = re.compile(r"^\s*(?:(?:export|public|private|protected|internal|static|async|override|open|final|suspend)"
                       r"\s+)*(?:def|func|fn|fun|function|class|object|struct|void|Task)\s+(?:\([^()]*\)\s*)?"
                       r"(`[^`\n]+`|\w+)")
# A call that gives a test its title: it("..."), test.each(...)("..."), describe "..." do, t.Run("..."), Bats
# @test "...", RSpec describe Constant, C/C++ TEST(Suite, Name) and TEST_CASE("..."): the title counts.
TEST_CALL = re.compile(r"(?<![\w.])(?:[fx]?(?:describe|context|it|test|specify)|suite|scenario|feature|Deno\.test|"
                       r"\w+\.Run)(?:\.\w+)*(?:\([^()]*\))?\s*\(?\s*(?=[\"'`])|"
                       r"(?<![\w.])(?:RSpec\.)?describe\s+(?=[A-Z])|^\s*@test\s+(?=[\"'])|"
                       r"(?<![\w.])(?:TEST(?:_[FP]|_CASE)?|SCENARIO|SECTION|BOOST_AUTO_TEST_CASE)\s*\(")
SHELL_TEST = re.compile(r"^\s*(?:function\s+)?(test\w*)\s*\(\)")
# An annotation or attribute whose name has one of these words (@Test, @DisplayName("..."), @Tag, [Fact], [Trait],
# #[test], #[tokio::test], /** @test */): the line counts, and so does the name of the declaration under it.
TEST_ATTRIBUTE = re.compile(r"^\s*(?:@|#\[|\[<?|/?\*+\s*@)\s*([\w.:]+)")
TEST_ATTRIBUTE_WORDS = {"test", "tests", "fact", "theory", "display", "tag", "tags", "trait", "description", "suite",
                        "rstest", "requirement", "requirements", "verifies"}
# A link on purpose: `# Requirement: Session expiry`, @pytest.mark.verifies_requirement("..."), a Playwright
# { tag: "@session-expiry" }, an OpenFastTrace coverage tag [utest->req~session-expiry~1] or `# Covers:` line
# (github.com/itsallcode/openfasttrace).
TEST_LINK = re.compile(r"(?<![A-Za-z])requirements?[\"']?\s*[:=(,]|\b(?:tag[\"']?|covers)\s*:", re.I)
OFT_TAG = re.compile(r"\[\s*[\w.-]*(?:~[\w.-]*~\d+)?\s*->\s*([^\]\n]+)\]")  # [utest->req~a~1, req~b~1]
OFT_ID = re.compile(r"[\w.-]+~([\w.-]+)~\d+")
GHERKIN = re.compile(r"^\s*(?:@|(?:Feature|Rule|Scenario(?: Outline| Template)?|Example)\s*:)")
COMMENT_LINE = re.compile(r"^\s*(?:#(?!\[)|//|/\*|\*)")
DECL_NAME = re.compile(r"(`[^`\n]+`|\w+)\s*(?:<[^<>()]*>\s*)?\(")
QUOTED = re.compile(r"\"((?:[^\"\\\n]|\\.)*)\"|'((?:[^'\\\n]|\\.)*)'|`([^`\n]*)`")
TEST_WORDS = {"test", "tests", "spec", "specs"}


def openspec_folder(path):
    return path.is_dir() and ((path / "specs").is_dir() or (path / "changes").is_dir())


def word_run(text):
    """The words of a text in lower case and joined, with the offsets where a word starts or ends: Session expiry,
    session_expiry and SessionExpiry all read sessionexpiry."""
    joined, edges, size = [], {0}, 0
    for word in WORD.findall(text):
        word = word.casefold()
        joined.append(word)
        size += len(word)
        edges.add(size)
    return "".join(joined), edges


def words_of(text):
    return {word.casefold() for word in WORD.findall(text)}


def call_title(line, call):
    """The title a test call gives: its first string, else the constant or the macro arguments that follow."""
    rest = line[call.end():]
    quoted = QUOTED.match(rest)
    if quoted:
        return next(group for group in quoted.groups() if group is not None)
    return re.match(r"[^)]*", rest).group(0)


def naming_lines(lines, suffix=""):
    """{line number: [the texts where a test names itself on that line]} of a test file: a test's name or title, the
    name of a declaration under a test annotation, a test annotation, a Gherkin title or tag, a `Requirement:` link."""
    out, under = {}, False
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        attribute, comment = TEST_ATTRIBUTE.match(line), COMMENT_LINE.match(line)
        tagged = bool(attribute) and bool(TEST_ATTRIBUTE_WORDS & words_of(attribute.group(1)))
        texts = []
        link = TEST_LINK.search(line)
        if link:
            texts.append(line[link.end():])
        for tag in OFT_TAG.findall(line):
            texts += OFT_ID.findall(tag)
        if tagged or suffix == ".feature" and GHERKIN.match(line):
            texts.append(line)
        call = TEST_CALL.search(line)
        if call:
            texts.append(call_title(line, call))
        shell = SHELL_TEST.match(line)
        if shell:
            texts.append(shell.group(1))
        decl = TEST_DECL.match(line)
        if decl and (decl.group(1).startswith("`") or TEST_WORDS & words_of(decl.group(1))):
            texts.append(decl.group(1))
        elif under and not attribute and not comment:
            name = DECL_NAME.search(line)
            texts.append(name.group(1) if name else line)
        if texts:
            out[number] = texts
        if tagged:
            under = not line.rstrip().endswith("{")
        elif not attribute and not comment:
            under = False
    return out


def openspec_match():
    """TRACE_OPENSPEC_MATCH=id: a test names an OpenSpec requirement by the ID its name starts or ends with, never by
    the name, which makes OpenSpec as strict as a PRD. Default: by the name, where a test names itself (naming_lines).
    """
    return "id" if os.environ.get("TRACE_OPENSPEC_MATCH", "").strip().lower() == "id" else "name"


def os_read(path):
    """The lines of an OpenSpec file and, for each, whether it is fenced code (where Markdown structure is only text)."""
    lines = path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff").splitlines()
    if lines and lines[0].strip() == "---":  # front matter, which OpenSpec does not read either
        end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)
        lines[:end + 1] = [""] * (end + 1)
    mask, fenced = [], False
    for line in lines:
        fence = bool(re.match(r"^\s{0,3}(```|~~~)", line))
        mask.append(fenced or fence)
        fenced = fenced != fence
    return lines, mask


def os_strip(title):
    """A heading's title without its closing run of #s: `### Requirement: Foo ###` names Foo."""
    return re.sub(r"[ \t]+#+[ \t]*$", "", title).strip()


def os_blocks(lines, mask, lo, hi):
    """[name, first line number, lines] of each `### Requirement:` block between two lines, up to the next one."""
    out = []
    for i in range(lo, hi):
        m = None if mask[i] else OS_REQUIREMENT.match(lines[i])
        if m:
            out.append([os_strip(m.group(1)), i + 1, [lines[i]]])
        elif out:
            out[-1][2].append(lines[i])
    for block in out:
        while len(block[2]) > 1 and not block[2][-1].strip():
            block[2].pop()
    return out


def os_main(path):
    """(the blocks of a main spec's `## Requirements` section, the line numbers of `### Requirement:` headers outside it,
    which OpenSpec does not read and will not archive into)."""
    lines, mask = os_read(path)
    start = next((i for i, line in enumerate(lines) if not mask[i] and OS_REQUIREMENTS.match(line)), None)
    end = len(lines) if start is None else next(
        (i for i in range(start + 1, len(lines)) if not mask[i] and OS_SECTION.match(lines[i])), len(lines))
    outside = [i + 1 for i, line in enumerate(lines) if not mask[i] and OS_REQUIREMENT.match(line)
               and (start is None or not start < i < end)]
    return ([] if start is None else os_blocks(lines, mask, start + 1, end)), outside


def os_delta(path):
    """What a change does to one capability: {ADDED: blocks, MODIFIED: blocks, REMOVED: names, RENAMED: (from, to)}."""
    lines, mask = os_read(path)
    heads = [(i, os_strip(OS_SECTION.match(line).group(1)).lower()) for i, line in enumerate(lines)
             if not mask[i] and OS_SECTION.match(line)]
    out = {"ADDED": [], "MODIFIED": [], "REMOVED": [], "RENAMED": []}
    for k, (start, title) in enumerate(heads):
        end = heads[k + 1][0] if k + 1 < len(heads) else len(lines)
        op = OS_OPERATIONS.get(title)
        if op in ("ADDED", "MODIFIED"):
            out[op] += os_blocks(lines, mask, start + 1, end)
        elif op == "REMOVED":
            for i in range(start + 1, end):
                m = None if mask[i] else OS_REQUIREMENT.match(lines[i]) or OS_REMOVED.match(lines[i])
                if m:
                    out[op].append(os_strip(m.group(1)))
        elif op == "RENAMED":
            pending = None
            for i in range(start + 1, end):
                m = None if mask[i] else OS_RENAMED.match(lines[i])
                if m and m.group(1) == "FROM":
                    pending = os_strip(m.group(2))
                elif m and pending:
                    out[op].append((pending, os_strip(m.group(2))))
                    pending = None
    return out


def os_specs(folder):
    """{capability: spec.md} under a specs folder; a nested one is area/capability, as OpenSpec merges it."""
    if not folder.is_dir():
        return collections.OrderedDict()
    return collections.OrderedDict((p.parent.relative_to(folder).as_posix(), p) for p in sorted(folder.rglob("spec.md")))


def os_changes(folder):
    """The changes not archived yet, by name, with how many tasks of their tasks.md are checked."""
    out, changes = [], folder / "changes"
    for path in sorted(changes.iterdir()) if changes.is_dir() else []:
        if not path.is_dir() or path.name == "archive" or path.name.startswith("."):
            continue
        tasks = path / "tasks.md"
        marks = OS_TASK.findall(tasks.read_text(encoding="utf-8", errors="replace")) if tasks.is_file() else []
        out.append({"name": path.name, "dir": path, "done": sum(1 for m in marks if m != " "), "tasks": len(marks)})
    return out


def os_rid(name, prefixes):
    """(ID, the rest of the name) for a requirement name that starts or ends with an ID (AUTH-1 Session expiry, Session
    expiry (AUTH-1)), else (None, the name)."""
    m = CANDIDATE.match("- " + name)
    if m and norm_prefix(m.group(1)) in prefixes:
        return canon(m.group(1), m.group(2)), name[m.end() - 2:].strip(" :.-\t") or name
    m = TRAILING_ID.search(name)
    if m and norm_prefix(m.group(1)) in prefixes:
        return canon(m.group(1), m.group(2)), name[:m.start()].strip() or name
    return None, name


def os_statement(lines):
    """A requirement's own rule: the lines under its header before the first scenario, as one line."""
    out = []
    for line in lines[1:]:
        if OS_SCENARIO.match(line) or re.match(r"^#{1,3}\s", line):
            break
        if line.strip():
            out.append(line.strip())
    return re.sub(r"[*_`#|]+", "", " ".join(out)).strip()


def openspec_spec(root, folder, view):
    """The requirements of an OpenSpec folder. view "build": those the changes in progress add, modify or rename (all of
    them with TRACE_OPENSPEC_SCOPE=all); "lint": those of every change not archived; "show": every requirement."""
    changes = os_changes(folder)
    named = [n for n in re.split(r"[\s,]+", os.environ.get("TRACE_OPENSPEC_CHANGE", "")) if n]
    notes = ["TRACE_OPENSPEC_CHANGE names %s, which is not a change in %s" % (n, shown(folder / "changes", root))
             for n in named if n not in [c["name"] for c in changes]]
    if named:
        active = [c for c in changes if c["name"] in named]
    else:
        active = [c for c in changes if c["done"] or view != "build"]
    base = os_specs(folder / "specs")
    caps, files = collections.OrderedDict(), list(base.values())
    for cap, path in base.items():
        blocks, outside = os_main(path)
        caps[cap] = collections.OrderedDict((name, {"path": path, "line": line, "lines": lines, "ops": set(),
                                                    "change": None}) for name, line, lines in blocks)
        notes += ["%s:%d: a `### Requirement:` outside `## Requirements`, which OpenSpec does not read (and archive "
                  "refuses this spec until it moves)" % (shown(path, root), n) for n in outside]
    count = sum(len(reqs) for reqs in caps.values())
    touched, gone = [], []
    for change in active:
        for cap, path in os_specs(change["dir"] / "specs").items():
            files.append(path)
            delta, reqs = os_delta(path), caps.setdefault(cap, collections.OrderedDict())
            for old, new in delta["RENAMED"]:
                if old in reqs and new not in reqs:
                    req = dict(reqs[old], ops=reqs[old]["ops"] | {"RENAMED"}, change=change["name"],
                               lines=["### Requirement: " + new] + reqs[old]["lines"][1:])
                    moved = [(new, req) if key == old else (key, value) for key, value in reqs.items()]
                    reqs.clear()
                    reqs.update(moved)
                elif new not in reqs:
                    notes.append("%s RENAMED \"%s\": %s has no requirement of that name" % (shown(path, root), old, cap))
                touched = [(c, new) if (c, n) == (cap, old) else (c, n) for c, n in touched] + [(cap, new)]
                gone.append((old, "renamed to %s by %s" % (new, change["name"])))
            for name in delta["REMOVED"]:
                reqs.pop(name, None)
                touched = [t for t in touched if t != (cap, name)]
                gone.append((name, "removed by %s" % change["name"]))
            for op in ("MODIFIED", "ADDED"):
                for name, line, lines in delta[op]:
                    before = reqs.get(name)
                    if op == "MODIFIED" and before is None:
                        notes.append("%s:%d MODIFIED \"%s\": %s has no requirement of that name"
                                     % (shown(path, root), line, name, cap))
                    reqs[name] = {"path": path, "line": line, "lines": lines, "change": change["name"],
                                  "ops": (before["ops"] if before else set()) | {op}}
                    touched.append((cap, name))
    scope_all = view == "show" or os.environ.get("TRACE_OPENSPEC_SCOPE", "").lower() == "all"
    wanted, applied = set(touched), [(cap, name, req) for cap in sorted(caps) for name, req in caps[cap].items()]
    pseudo = []
    for _, name, _ in applied:
        trailing = TRAILING_ID.search(name)
        pseudo += ["- " + name] + (["- %s-%s" % trailing.groups()] if trailing else [])
    prefixes, counts = prefixes_of(pseudo), collections.Counter(name for _, name, _ in applied)
    match = openspec_match()
    reqs, blocks, sources, names, known, ops, change_of = collections.OrderedDict(), {}, {}, {}, set(), {}, {}
    for cap, name, req in applied:
        rid, plain = os_rid(name, prefixes)
        rid = rid or (name if counts[name] == 1 else "%s (%s)" % (name, cap))
        known.add(rid)
        if rid in reqs or not (scope_all or (cap, name) in wanted):
            continue
        reqs[rid] = (os_statement(req["lines"]) or plain)[:90]
        blocks[rid], sources[rid] = [plain] + req["lines"][1:], (req["path"], req["line"], req["lines"])
        names[rid], ops[rid], change_of[rid] = word_run(plain)[0], req["ops"], req["change"]
    gone_keys = collections.OrderedDict(("%s (%s)" % (name, why), word_run(os_rid(name, prefixes)[1])[0])
                                        for name, why in gone if name not in counts)
    progress = ", ".join("%s (%d/%d tasks)" % (c["name"], c["done"], c["tasks"]) for c in active)
    what = ("change%s %s" % ("s" if len(active) > 1 else "", progress)) if active else "no change in progress"
    docs = [p for c in active for p in (c["dir"] / "proposal.md", c["dir"] / "design.md") if p.is_file()]
    info = {"folder": folder, "changes": changes, "active": active, "ops": ops, "change_of": change_of, "notes": notes,
            "count": count, "applied": len(applied), "docs": docs, "match": match,
            "label": "%s/ (%s%s%s)" % (shown(folder, root), "tests by ID only, " if match == "id" else "",
                                       "every requirement, " if scope_all else "", what)}
    return Spec(root, [folder], list(dict.fromkeys(files)), reqs, prefixes, blocks, sources, names, known, info, gone_keys)


class Spec:
    """The requirements to check and how a test names one: by ID (a PRD, or an OpenSpec name that starts with one) or,
    for an OpenSpec requirement, by its name."""

    def __init__(self, root, prds, files, reqs, prefixes, blocks, sources=None, names=None, known=None, openspec=None,
                 gone=None):
        self.root, self.prds, self.files, self.reqs, self.prefixes = root, prds, files, reqs, prefixes
        self.blocks, self.sources, self.openspec = blocks, sources or {}, openspec
        self.match = (openspec or {}).get("match")  # an OpenSpec requirement counts by "name" or by "id" only
        self.names = names or {}  # requirement -> the words of its name, when a test may name it by name
        self.known = set(reqs if known is None else known)  # IDs that a test may name without being unknown
        self.gone = gone or {}  # requirements a change removes or renames -> the words of the old name
        self.gone_cov = collections.OrderedDict()
        self.mention = mention_regex(prefixes)
        self.keys = collections.defaultdict(list)
        for rid, key in list(self.names.items()) + list(self.gone.items()):
            if key:
                self.keys[key].append(rid)

    def label(self):
        return self.openspec["label"] if self.openspec else ", ".join(shown(p, self.root) for p in self.files)

    def rids_in(self, text, parents=True, ids=True, names=True):
        """The requirements a text names: IDs in any spelling (with the parents of FR-3.1 unless parents is False), and
        names whose words stand in a row in it, the longest where two overlap (Password Sign-In, not Sign-In too)."""
        out = []
        for m in self.mention.finditer(text) if ids else ():
            rid = canon(m.group(1), m.group(2))
            out += with_parents(rid) if parents else [rid]
        if self.keys and names:
            joined, edges = word_run(text)
            spans = []
            for key in self.keys:
                at = joined.find(key)
                while at >= 0:
                    if at in edges and at + len(key) in edges:
                        spans.append((at, at + len(key), key))
                    at = joined.find(key, at + 1)
            kept = {key for start, end, key in spans
                    if not any(s <= start and end <= e and e - s > end - start for s, e, _ in spans)}
            for key, rids in self.keys.items():
                if key in kept:
                    out += rids
        return out

    def find(self, token):
        """The requirement a token names (an ID in any spelling, a name in any case or spelling), or None."""
        m = self.mention.search(token)
        if m and canon(m.group(1), m.group(2)) in self.reqs:
            return canon(m.group(1), m.group(2))
        if token in self.reqs:
            return token
        key = word_run(token)[0]
        hits = {rid for rid in self.reqs if word_run(rid)[0] == key} or {r for r in self.keys.get(key, []) if r in self.reqs}
        return hits.pop() if len(hits) == 1 else None

    def resolve(self, token):
        m = self.mention.search(token)
        return self.find(token) or (canon(m.group(1), m.group(2)) if m else token)


def load_spec(root, explicit, view="build"):
    """The project's spec: the PRD, or the OpenSpec folder that find_prds or --prd gives (see openspec_spec for view)."""
    prds = find_prds(root, explicit)
    if prds and prds[0].is_dir():
        return openspec_spec(root, prds[0], view)
    files = [p for p in prds if p.exists()]
    reqs, prefixes = requirements(files)
    return Spec(root, prds, files, reqs, prefixes, requirement_blocks(list(prd_lines(files)), prefixes))


def read_lines(prds):
    for prd in prds:
        if prd.exists():
            yield from prd.read_text(encoding="utf-8", errors="replace").splitlines()


FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")
BLOCK_START = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|#{1,6}\s|\|)")  # a list item, a heading or a table row
# what ends a requirement's text: a heading, or a table row not indented into the requirement's list item (a table of
# its fields or error codes indented under it belongs to it)
BLOCK_END = re.compile(r"^\s*#{1,6}\s|^ ?\|")


def fence_opener(line):
    """The FENCE match of a line that can open fenced code, else None (a backtick fence with a backtick after it)."""
    m = FENCE.match(line.expandtabs(4))
    return None if not m or m.group(2)[0] == "`" and "`" in m.group(3) else m


def fence_blocks(lines):
    """(mask, problem) for fence_mask. problem is (line number, where) of a code block that was not closed, else None:
    one still open at the end, or one open where a fence with a language starts (```json in a ``` block). A missing
    closing fence pairs every later fence with the wrong one, and the block it opens can then hold a requirement."""
    mask, i = [False] * len(lines), 0
    while i < len(lines):
        opener = fence_opener(lines[i])
        if not opener:
            i += 1
            continue
        indent, fence, end = len(opener.group(1)), opener.group(2), None
        closer = re.compile(r"^\s*%s{%d,}\s*$" % (re.escape(fence[0]), len(fence)))
        for j in range(i + 1, len(lines)):
            line = lines[j].expandtabs(4)
            if closer.match(line):
                end = j
                break
            if indent and len(line) - len(line.lstrip()) < indent and BLOCK_START.match(line):
                end = j - 1
                break
            other = fence_opener(line)
            if other and other.group(2).startswith(fence) and other.group(3).strip():
                return mask, (i + 1, "before the %s%s at line %d" % (other.group(2), other.group(3).split()[0], j + 1))
        if end is None:
            return mask, (i + 1, "or one above it")
        mask[i:end + 1] = [True] * (end + 1 - i)
        i = end + 1
    return mask, None


def fence_mask(lines):
    """For each line, whether it is fenced code or one of its fences, where Markdown structure is only text: `# a
    comment`, `| a pipe` or `- FR-9` in an example. A fence in a list item also ends where the item does, at a less
    indented list item, heading or table row. In a file with a code block that is not closed (fence_blocks), no line
    is fenced, so a missing fence cannot hide the requirements after it; `lint` and `plan` name the block."""
    mask, problem = fence_blocks(lines)
    return [False] * len(lines) if problem else mask


def unclosed_fences(paths, root):
    """[(file, line, where)] of the code blocks that are not closed in these files (fence_blocks)."""
    out = []
    for path in paths:
        try:
            problem = fence_blocks(path.read_text(encoding="utf-8", errors="replace").splitlines())[1]
        except OSError:
            continue
        if problem:
            out.append((shown(path, root), problem[0], problem[1]))
    return out


UNCLOSED_HELP = "Close it with its fence on a line of its own; until then, the file's code blocks are read as Markdown."


def prd_lines(prds):
    """(line, fenced) for each line of the PRDs (fence_mask)."""
    for prd in prds:
        if prd.exists():
            lines = prd.read_text(encoding="utf-8", errors="replace").splitlines()
            yield from zip(lines, fence_mask(lines))


def prefixes_of(lines):
    """The ID prefixes of this document: fixed by TRACE_PREFIXES, else the known ones plus detected schemes."""
    fixed = os.environ.get("TRACE_PREFIXES")
    if fixed:
        return {norm_prefix(p) for p in fixed.split("|") if p}
    seen = collections.defaultdict(set)
    for line in lines:
        m = CANDIDATE.match(line)
        if m:
            seen[norm_prefix(m.group(1))].add(m.group(2))
    detected = {p for p, numbers in seen.items() if len(numbers) >= 3 and p not in NOT_IDS}
    return detected | {p for p in KNOWN.split("|") if p in seen}


def requirements(prds):
    lines = [line for line, fenced in prd_lines(prds) if not fenced]
    prefixes = prefixes_of(lines)
    found = {}
    for line in lines:
        m = CANDIDATE.match(line)
        if m and norm_prefix(m.group(1)) in prefixes:
            text = re.sub(r"[*_`#|]+", "", line[m.end():]).strip(" :-\t")
            found.setdefault(canon(m.group(1), m.group(2)), text[:90])
    return found, prefixes


def requirement_blocks(marked, prefixes):
    """Each requirement with the lines that belong to it: its own line, then the lines up to the next requirement,
    heading or table row (BLOCK_END), of the (line, fenced) pairs prd_lines gives. A table-row requirement is its row."""
    blocks, current = collections.OrderedDict(), None
    for line, fenced in marked:
        m = None if fenced else CANDIDATE.match(line)
        if m and norm_prefix(m.group(1)) in prefixes:
            current = canon(m.group(1), m.group(2))
            blocks.setdefault(current, []).append(line[m.end():])
            if line.lstrip().startswith("|"):
                current = None
        elif not fenced and BLOCK_END.match(line):
            current = None
        elif current:
            blocks[current].append(line)
    return blocks


RUNNERS = {"python", "python3", "py", "node", "npx", "npm", "bun", "deno", "go", "cargo", "dotnet", "java", "mvn", "gradle",
           "ruby", "php", "bash", "sh", "pwsh", "curl", "http"}


FORMAT = re.compile(r"<[^>]*>|\{[^{}\n]*\}|%[sd]\b|\.\.\.|…|\s=\s|^=|\b(YYYY|YY|MM|DD|HH|hh|mm|ss)\b")
QUOTE_PAIRS = (('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’"))


def unquote(value):
    """A backticked value that is itself in quotes (`"Sign in"`, how PRDs often write an exact text) is that text; JSON
    (`"a": "b"`) and a value with quotes inside are left as they are. An apostrophe inside a word is not a quote."""
    for left, right in QUOTE_PAIRS:
        inner = value[len(left):-len(right)]
        if len(value) > len(left) + len(right) and value.startswith(left) and value.endswith(right) and inner.strip() == inner:
            rest = re.sub(r"(?<=\w)['’](?=\w)", "", inner)
            if left not in rest and right not in rest:
                return inner
    return value


def example_literals(block):
    """Concrete quoted or backticked values in a requirement's own text: commands, inputs, exact outputs, messages.
    Formats and templates (placeholders, YYYY-MM-DD, formulas) and fragments under 3 letters or digits are not examples."""
    lines, fenced = [], False
    for line in block:
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced:
            lines.append(line)
    text, values = " ".join(lines), []
    values += [unquote(v) for v in re.findall(r"`([^`\n]{1,160})`", text)]
    rest = re.sub(r"`[^`\n]*`", " ", text)
    values += re.findall(r"\"(\S(?:[^\"\n]{0,158}\S)?)\"|“([^”\n]{1,160})”", rest)
    out = []
    for value in values:
        value = value if isinstance(value, str) else next(g for g in value if g)
        value = re.sub(r"\s+", " ", value).strip()
        if (len(re.findall(r"\w", value)) < 3 or FORMAT.search(value)
                or re.fullmatch(r"[\w./-]+\.(md|txt|json|ya?ml|toml|lock)", value, re.I)):
            continue
        out.append(value)
    return out


def literal_used(value, text):
    """Verbatim, or for a command the program's arguments each appear as a token (tests often split argv)."""
    if value in text:
        return True
    tokens = value.split(" ")
    first = tokens[0].lower()
    command = first in RUNNERS or "/" in first or re.search(r"\.\w{1,4}$", first) or first.startswith("-")
    if len(tokens) < 2 or not command:
        return False
    args = [t for t in tokens if t.lower() not in RUNNERS and not re.search(r"\.(py|js|ts|sh|rb)$", t) and "/" not in t]
    return all(re.search(r"(?<![\w.-])%s(?![\w.])" % re.escape(t.strip("'\"")), text) for t in args)


def example_gaps(root, spec, reqs, cov):
    """Requirements whose tests do not use the values the spec gives for them: a test that only carries the ID."""
    gaps = {}
    for rid in reqs:
        literals = example_literals(spec.blocks.get(rid, []))
        files = sorted({where.rsplit(":", 1)[0] for where in cov.get(rid, [])})
        if not literals or not files:
            continue
        text = "\n".join((root / f).read_text(encoding="utf-8", errors="replace") for f in files)
        text = re.sub(r"\s+", " ", text)
        unused = [v for v in literals if not literal_used(v, text)]
        if unused:
            gaps[rid] = unused
    return gaps


# What the spec quotes and the build must contain. A test that names a requirement can still check something else
# (example_gaps), and a text the spec quotes can be missing without any test noticing. This asks something simpler, with
# no test and no model: does each text, route, key or file the spec gives for a tested requirement appear in some file
# of the build (code, resources, scripts; not docs or tests)? A message that no file contains cannot be on screen.
BUILD_EXT = SOURCE_EXT | {".json", ".html", ".htm", ".cshtml", ".razor", ".vue", ".svelte", ".css", ".scss", ".less",
                          ".resx", ".xlf", ".po", ".properties", ".strings", ".arb", ".ftl", ".yml", ".yaml", ".toml",
                          ".xml", ".csproj", ".props", ".targets", ".slnx", ".sln", ".gradle", ".tf", ".bicep",
                          ".bicepparam", ".ini", ".cfg", ".conf", ".sql", ".ps1", ".bat", ".cmd", ".hbs", ".ejs", ".j2",
                          ".env"}
BUILD_SKIP = SKIP_DIRS | {"bin", "obj", "out", "coverage", "vendor", "site-packages"}
NOT_BUILD_DIR = re.compile(r"design|figma|mock|wireframe|prototype", re.I)  # generators of the design repeat every text of it
NOT_BUILD_LINE = re.compile(r"^\s*(?:[-*]\s+)?[*_]*not the build[*_]*\s*:\s*(.+)$", re.I)
NAME_SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", "bin", "obj", "target"}
BUILD_MAX_FILE, BUILD_MAX_TOTAL = 1_500_000, 40_000_000
_VERBS = "GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS"
ROUTE = re.compile(r"^(?:(?:" + _VERBS + r")(?:,\s*(?:" + _VERBS + r"))*\s+)?(/[\w./{}%~:@-]*)(?:\?\S*)?$")
PLACEHOLDER = re.compile(r"\{[^{}\n]*\}|<[^<>\n]+>|%[sd]|\$\{[^}\n]*\}")
# JSON, formulas, code, assignments, URLs and shortened paths (…/duplicate) are not texts the build holds as written
NOT_TEXT = re.compile(r"^[\[{(<$]|\":\s|=>|->|=|[×÷−≤≥≈±]|\b(?:round|min|max|floor|ceil)\(|^\w+\(.*\)$|^[a-z][\w+.-]*://|"
                      r"…/|/…|\.\.\./")
COMMANDS = RUNNERS | {"az", "git", "docker", "kubectl", "terraform", "make", "pip", "uv", "cd", "export", "set", "chmod",
                      "cat", "ls", "rm", "mv", "cp", "echo", "grep", "rg", "sed", "helm", "gh", "pnpm", "yarn"}
FILE_VALUE = re.compile(r"(?:[\w.-]+/)*[\w.-]*[A-Za-z][\w.-]*\.(?:slnx?|[cf]sproj|json|ya?ml|toml|bicep|bicepparam|sh|ps1|"
                        r"py|js|mjs|ts|cs|go|rs|rb|java|kt|lock|xml|props|targets|gradle|tf|sql|html|css|ini|cfg|conf|env)",
                        re.I)
FILE_BARE = {"slnx", "sln", "csproj", "fsproj", "bicep", "bicepparam", "sh", "ps1", "toml", "gradle", "tf"}  # by name alone
SAMPLE_LIST = re.compile(r"[A-Z][\w']*(?:, [A-Z][\w']*)+")  # Plan, Build, Test, Deploy: sample items, not a text
TITLE_NAME = re.compile(r"[A-Z][\w']*(?: [A-Z][\w']*){1,3}")  # World Capitals, Brave Falcon: a name in a design
OS_PATH = re.compile(r"/(?:usr|etc|var|tmp|home|opt|bin|sbin|dev|proc|mnt|root|lib|srv)(?:/|$)")
KEY_VALUE = re.compile(r"[A-Za-z_]\w*(?:[.:][A-Za-z_]\w*)+")
DOMAIN_END = {"com", "org", "net", "io", "dev", "app", "ai", "co", "id", "example", "test", "local", "localhost", "internal"}
VALUE_SPAN = re.compile(r"(?<![\w`])`([^`\n]{2,160})`(?![\w`])|(?<![\w\"])\"([^\"\n]{2,160})\"(?![\w\"])|“([^”\n]{2,160})”")
NEGATION = re.compile(r"\b(?:no|not|never|without|none|nor|neither|avoid|forbid\w*|reject\w*|refus\w*)\b", re.I)
EXAMPLE_MARK = re.compile(r"(?:^|\s)Examples?\s*:")
SAMPLE_LEAD = re.compile(r"\b(?:sample|invented|dummy|fictional|example data)\b", re.I)
ID_TOKEN = re.compile(r"\b[A-Z][A-Za-z]{0,3}\d{1,3}[a-z]?\b")
DEFERRAL = re.compile(r"\b(?:not (?:yet )?(?:built|implemented|done|added)|later|todo|tbd|for now|will be)\b", re.I)
REF_FILE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.md)\b")
REF_NOT = {"readme.md", "changelog.md", "contributing.md", "license.md", "trace.md", "plan.md", "source-map.md"}
# The source document (an FSD or BRD converted to Markdown by doc-to-md) and the map of what became of each of its
# items. Run 3 of a workshop build (20 Nov 2026): the PRD written from a 21-page FSD left out 8 in-scope items that
# nobody had ruled out (an eye icon, a typing indicator, four length limits, a "new chat" choice), and its build cost
# 30% less for that reason.
SOURCE_DIR = "docs/source"
SOURCE_MAP = "docs/source-map.md"
SRC_ITEM = re.compile(r"^(?:[-*+\u2022\u25aa\u25e6\u25cf\u25a0\uf0b7]|\d{1,3}[.)])\s+(\S.*)$")  # a list item
SRC_ROW = re.compile(r"^\d{1,3}\s+(?=[^\d\s])\S.*$")  # "3 Remember me CKB - O ...": a PDF's table row as text
SRC_CAPTION = re.compile(r"^(?:Figure|Fig\.|Image|Diagram|Chart)\s+\d[\w.-]*\b", re.I)
SRC_TABLE_CAPTION = re.compile(r"^Table\s+\d", re.I)
SRC_HEADING = re.compile(r"^(?:#{1,6}\s+\S|\d+(?:\.\d+)+\.?\s+\S)")
SRC_CONTENTS = re.compile(r"^\d+(?:\.\d+)*\.?\s+\S.*\s\d{1,3}$")  # "2.1. Login 10": a line of the contents
SRC_SEPARATOR = re.compile(r"^\|?\s*:?-{3,}")
MAP_LINE = re.compile(r"^\s*[-*+]\s+[\"“]([^\"”]+)[\"”](?:\s*\.\.\s*[\"“]([^\"”]+)[\"”])?\s*(?:->|→|=>)\s*(\S.*)$")
MAP_DECISION = re.compile(r"^(out of scope|waiver|waived|deferred|not a requirement)\b\s*[:,-]?\s*(.*)$", re.I)
MAP_ADR = re.compile(r"\bADR[- ]?\d+|docs/adr/", re.I)
SOURCE_BUDGET, BROAD = 5200, 3
# The comment rule of copilot-instructions.md points code to the spec by ID (`# FR-4: skip empty rows`), so a later
# chat finds it. An ID the PRD dropped, or an ADR that was replaced, sends that chat to the wrong place. Only the PRD's
# own spelling with a requirement prefix counts (FR-4, NFR-2, FSD-LGN-1): fr_4 is often a name in the code, and a
# backlog key such as SHOP-245 names bug tickets too.
ADR_DIR = "docs/adr"
ADR_FILE = re.compile(r"^(\d{4})-.+\.md$")
ADR_STATUS = re.compile(r"^\s*[*_]*status[*_]*\s*:\s*(.*?)\s*$", re.I)
CODE_ADR = re.compile(r"(?<![\w-])ADR[- ]?0*(\d{1,4})(?!\w)|(?<![\w.-])docs/adr/(\d{4})-")
# JSON holds no comment, only data, such as FR-74, the ISO 3166-2 code of a French department
CODE_ID_EXT = BUILD_EXT - {".json"}
CODE_ID_HELP = ("Point each to the requirement or ADR the code serves now (`trace.py show <ID>` prints a requirement), "
                "or remove it.")


def squash(text):
    """Text as a user reads it, for matching: entities and escapes resolved, plain quotes and ellipsis, one space."""
    text = html.unescape(text)
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    text = text.replace('\\"', '"').replace("\\'", "'")
    for old, new in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("…", "..."), ("\u00a0", " ")):
        text = text.replace(old, new)
    return re.sub(r"\s+", " ", text)


def not_the_build(root):
    """The directories a line `Not the build: dir/, other/` in docs/trace.md leaves out of the build."""
    return [p.strip().strip("`").rstrip("/") for line in trace_text(root).splitlines()
            for p in (NOT_BUILD_LINE.match(line).group(1).split(",") if NOT_BUILD_LINE.match(line) else [])]


def build_folder(rel, left_out):
    """Whether a directory (its path parts under the root) holds the build: not docs, output, hidden or design
    folders, nor one that not_the_build leaves out."""
    here = "/".join(rel)
    return not any(p in BUILD_SKIP or p.startswith(".") or NOT_BUILD_DIR.search(p) for p in rel) and not any(
        here == d or here.startswith(d + "/") for d in left_out if d)


class Build:
    """The text of the project's own files (not docs, design generators or build output), the text of its tests, and the
    names of all its files. A line `Not the build: dir/, other/` in docs/trace.md adds directories to leave out."""

    def __init__(self, root):
        self.root, self.files, self.names, chunks, tests, total = root, 0, set(), [], [], 0
        left_out = not_the_build(root)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in NAME_SKIP]
            rel = pathlib.Path(dirpath).relative_to(root).parts
            code = build_folder(rel, left_out)
            for name in filenames:
                self.names.add(name)
                path = pathlib.Path(dirpath) / name
                if not code or total > BUILD_MAX_TOTAL or path.suffix.lower() not in BUILD_EXT:
                    continue
                try:
                    if path.stat().st_size > BUILD_MAX_FILE:
                        continue
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                total += len(text)
                if in_test_dir(rel, name) or TEST_NAME.match(name):
                    tests.append(squash(text))
                else:
                    self.files += 1
                    chunks.append(squash(text))
        self.text = "\n".join(chunks)
        self.lower = self.text.lower()
        self.with_tests = self.text + "\n" + "\n".join(tests)

    def has_file(self, value):
        return (self.root / value).exists() or pathlib.PurePosixPath(value).name in self.names


def code_id_regex(prefixes):
    """A requirement ID as the PRD writes it (FR-4, FSD-LGN-1) for its requirement prefixes: the known ones and the
    two-part ones, not a backlog key such as SHOP; None when the PRD has none of those."""
    keep = [p for p in prefixes if p.split("-")[0] in KNOWN.split("|") or "-" in p]
    if not keep:
        return None
    alternatives = "|".join(re.escape(p) for p in sorted(keep, key=len, reverse=True))
    return re.compile(r"(?<![\w-])(%s)-%s(?![\w-])" % (alternatives, NUMBER))


def adr_states(root):
    """{number: why code should not point to that ADR, or "" when it may} of docs/adr/; None without ADRs named as
    adr.py names them (NNNN-title.md)."""
    folder = root / ADR_DIR
    if not folder.is_dir():
        return None
    out = {}
    for path in sorted(folder.iterdir()):
        name = ADR_FILE.match(path.name)
        if not name or not path.is_file():
            continue
        status = ""
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for line, fenced in zip(lines, fence_mask(lines)):
            if fenced:
                continue
            if line.startswith("## "):
                break
            field = ADR_STATUS.match(line)
            if field:
                status = field.group(1).strip("*_`. ").lower()
                break
        later = re.match(r"superseded\b\D*(\d{1,4})?", status)
        out[int(name.group(1))] = ("superseded by %04d" % int(later.group(1)) if later and later.group(1)
                                   else "superseded" if later
                                   else status.split()[0] if re.match(r"(rejected|deprecated)\b", status) else "")
    return out or None


def code_files(root):
    """(path, text) of each file of the build that is not a test or JSON, as Build reads them (`check` already lists
    the IDs in tests that the PRD does not have); a Rust file up to its #[cfg(test)] module."""
    left_out, total = not_the_build(root), 0
    for dirpath, dirnames, filenames in os.walk(root):
        rel = pathlib.Path(dirpath).relative_to(root).parts
        dirnames[:] = sorted(d for d in dirnames if d not in NAME_SKIP and d not in TEST_DIRS
                             and build_folder(rel + (d,), left_out))
        for name in sorted(filenames):
            path = pathlib.Path(dirpath) / name
            if (total > BUILD_MAX_TOTAL or path.suffix.lower() not in CODE_ID_EXT or TEST_NAME.match(name)
                    or in_test_dir(rel, name)):
                continue
            try:
                if path.stat().st_size > BUILD_MAX_FILE:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if path.suffix == ".rs":
                text = text.split("#[cfg(test)]", 1)[0]
            total += len(text)
            yield "/".join(rel + (name,)), text


def out_of_date_ids(root, spec):
    """[(file, [lines], ID, why)] of the build's code: requirement IDs the PRD does not have, and ADRs that docs/adr/
    does not have or marks superseded, rejected or deprecated. OpenSpec names requirements by name, and each Spec Kit
    feature numbers its own from FR-001 again, so with those only the ADRs are checked."""
    ids = code_id_regex(spec.prefixes) if spec_kind(spec) == "prd" else None
    adrs = adr_states(root)
    if ids is None and adrs is None:
        return []
    # FR-3 groups the FR-3.1 and FR-3.2 of the PRD, so FR-3.3 is not part of it, even when the PRD has an FR-3 line;
    # FR-1.2 is a case of an FR-1 that groups none
    groups = {p for rid in spec.known for p in with_parents(rid)[1:]}
    found = collections.OrderedDict()
    for rel, text in code_files(root):
        hits = []
        for m in ids.finditer(text) if ids else ():
            rid = canon(m.group(1), m.group(2))
            if rid not in spec.known and rid not in groups and not any(
                    p in spec.known and p not in groups for p in with_parents(rid)[1:]):
                hits.append((m.start(), rid, "not in the PRD"))
        for m in CODE_ADR.finditer(text) if adrs is not None else ():
            number = int(m.group(1) or m.group(2))
            why = adrs.get(number, "not in %s/" % ADR_DIR)
            if why:
                hits.append((m.start(), "ADR %04d" % number, why))
        for at, label, why in sorted(hits):
            found.setdefault((rel, label, why), []).append(text.count("\n", 0, at) + 1)
    return [(rel, sorted(set(lines)), label, why) for (rel, label, why), lines in found.items()]


def describe_dated(dated, size):
    """`src/cart.py:12 FR-12 (not in the PRD)` for each out_of_date_ids entry, cut at `size` characters."""
    entries = [("%s %s" % (rel, label), "%s:%s%s %s (%s)" % (rel, ",".join(map(str, lines[:3])),
                                                             ",..." if len(lines) > 3 else "", label, why))
               for rel, lines, label, why in dated]
    return joined(entries, size, lambda rest: "%d more (`trace.py check --all` lists them)" % len(rest))


def value_kind(value):
    """route, file, key or message for a quoted spec value; None when the build is not expected to hold it as written:
    commands, JSON, formulas, URLs, system paths, short phrases and single words (names and test input) and a number."""
    if NOT_TEXT.search(value) or SAMPLE_LIST.fullmatch(value):
        return None
    if ROUTE.match(value):
        path = ROUTE.match(value).group(1)
        literal = [s for s in path.split("/") if s and not s.startswith("{")]
        # a bare /word is as likely a JSON pointer or a database path as a route
        return "route" if ((value[0].isupper() or len(literal) >= 2) and not path.endswith("/") and "/?" not in value
                           and not OS_PATH.match(path) and not re.search(r"/\d{3,}(?:/|$)|/[0-9a-fA-F]{8}-", path)) else None
    if FILE_VALUE.fullmatch(value):
        return "file"
    first = value.split(" ")[0]
    if (first.lower() in COMMANDS and first[:1].islower() or "/" in first or first.startswith(("./", "-", "~"))
            or re.search(r"\.(sh|ps1|py)$", first) or " --" in value):
        return None
    if KEY_VALUE.fullmatch(value):
        return None if re.split(r"[.:]", value)[-1].lower() in DOMAIN_END else "key"
    plain = PLACEHOLDER.sub(" ", value)
    letters = len(re.findall(r"[A-Za-z]", plain))
    # three words: two-word quotes are labels and names the build holds in many places, or data a test types
    if " " in value and len(re.findall(r"[A-Za-z][A-Za-z'-]*", plain)) >= 3 and letters >= 0.6 * len(plain.replace(" ", "")):
        return "message"
    return None


def fragments(value):
    """The fixed parts of a message: a placeholder ({n}, <n>, %s), a number, a single capital letter (Remove answer E,
    rejected: R) and a date format (YYYY-MM) stand for any text, so the build may fill them in its own way; a message the
    build puts together from two (Fix before hosting: + Question 4: ...) is found by its clauses."""
    text = PLACEHOLDER.sub("\0", squash(value))
    text = re.sub(r"\b\d[\d.,]*\b|(?<![\w'])[A-Z](?![\w'])|\b(?:YYYY|YY|MM|DD|HH|hh|mm|ss|yyyy|dd)\b", "\0", text)
    parts = [q.strip(" .,:;!?\"'()-–—") for p in text.split("\0") for q in re.split(r"[:.?!]\s", p)]
    return [p for p in parts if len(re.findall(r"[A-Za-z]", p)) >= 3]


def route_regex(path, strict=True):
    """A route as the build writes it: {id} stands for any parameter, and the path ends where the text goes on
    (/api/import/template is not /api/import/template.csv). Not strict: it may follow a {parameter}."""
    segments = [s for s in path.split("/") if s]
    body = "/" + "/".join(r"(?:\{[^}/]*\}|[^/\"'\s?{}]+)" if s.startswith("{") else re.escape(s) for s in segments)
    return re.compile((r"(?<![\w.{}-])" if strict else r"(?<![\w.-])") + body + r"(?![\w.{}-])")


def in_build(kind, value, build):
    if kind == "message":
        if all(p.lower() in build.lower for p in fragments(value)):
            return True
        head = re.match(r"([A-Za-z][\w-]*): (.+)", squash(value))  # a header or setting: name and value apart
        return bool(head) and head.group(1).lower() in build.lower and head.group(2).strip(" .;").lower() in build.lower
    if kind == "route":
        match = ROUTE.match(value)
        literal = [s for s in match.group(1).split("/") if s and not s.startswith("{")] if match else []
        if not literal:
            return True
        if "/" + literal[-1] not in build.text:
            return False
        # a route group (MapGroup("/api") then MapGet("/{pin}/status")) never holds the whole path: the last literal part
        return bool(route_regex(match.group(1)).search(build.text) or route_regex("/" + literal[-1], False).search(build.text))
    if kind == "file":
        place = pathlib.PurePosixPath(value)
        if place.parent.as_posix() != "." and not (build.root / place.parent).is_dir():
            return True  # a path the program makes at run time (a blob, a key file)
        if place.parent.as_posix() == "." and place.suffix.lower().lstrip(".") not in FILE_BARE:
            return True
        return squash(value) in build.text or build.has_file(value)
    parts = [p for p in re.split(r"[.:]", value) if len(p) >= 3]
    return bool(re.search(r"(?<![\w.:])%s(?!\w)" % re.escape(value), build.with_tests)) or all(
        re.search(r"(?<!\w)%s(?!\w)" % re.escape(p), build.with_tests) for p in parts)


def spec_values(text):
    """(value, its sentence, delimiter) for each quoted or backticked value that starts with a letter, a digit or a
    slash. The end of a sentence is looked for outside the quotes: a quoted message may hold full stops."""
    marks, out = (". ", "; ", "? ", "! "), []
    outside = VALUE_SPAN.sub(lambda m: "\0" * len(m.group(0)), text)
    for m in VALUE_SPAN.finditer(text):
        value = re.sub(r"\s+", " ", next(g for g in m.groups() if g)).strip()
        delimiter = "`" if m.lastindex == 1 else '"'
        if delimiter == "`" and unquote(value) != value:
            value, delimiter = unquote(value), '"'  # `"Sign in"` is a quoted text, not code
        if not re.match(r"[A-Za-z0-9/]", value) or value[-1] in " ,;(":
            continue
        start = max(outside.rfind(mark, 0, m.start()) for mark in marks)
        ends = [i for i in (outside.find(mark, m.end()) for mark in marks) if i >= 0]
        out.append((value, text[start + 1:min(ends) if ends else len(text)], delimiter))
    return out


def candidates(text, sample=(), templates=(), ref=False):
    """[(kind, value, probe)] the build is expected to contain, from a requirement's text or a line of a reference
    document; the probe is the value with sample content taken out, which is what the build is searched for. A value in a
    sentence that forbids or rejects something ("no pricing", "never innerHTML") is left out. A backticked message that
    does not start with a capital is a command or an output the PRD gives for a test (`ledger add 5 tea`,
    `error: bad input`), not a label. For a reference document the sample content is left out too (the build holds the
    real thing, not the design's invented names), and so is an example of a template the requirement itself gives
    (Correct answers: Ottawa for Correct answers: {list})."""
    out = []
    for value, sentence, delimiter in spec_values(text):
        if NEGATION.search(VALUE_SPAN.sub(" ", sentence)):
            continue
        probe = squash(value)
        for known in sorted(sample, key=len, reverse=True):
            probe = probe.replace(known, "{}")
        kind = value_kind(probe)
        if kind == "message" and (delimiter == "`" and not value[:1].isupper()
                                  or ref and (TITLE_NAME.fullmatch(probe) or any(t.fullmatch(probe) for t in templates))):
            continue
        if kind:
            out.append((kind, value, probe))
    return out


def template_regex(value):
    """Matches the texts a message with placeholders stands for, or None when it has none."""
    parts = PLACEHOLDER.split(squash(value))
    return re.compile("^" + ".+?".join(re.escape(p) for p in parts) + "$") if len(parts) > 1 else None


def normative(block):
    """A requirement's own rule: the text before its worked example, which holds test input and expected output. Fenced
    code is left out too, and so are an OpenSpec requirement's scenarios, its examples."""
    lines, fenced = [], False
    for line in block:
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced:
            if OS_SCENARIO.match(line):
                break
            lines.append(line)
    text = " ".join(lines)
    m = EXAMPLE_MARK.search(text)
    return text[:m.start()] if m else text


def ref_doc(path):
    """A reference document split into its Markdown sections; each heading's ID tokens (H03b, P01) name a frame or part."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    heads, fenced = [], False
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        m = None if fenced else re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if m:
            heads.append((i, len(m.group(1)), m.group(2)))
    sections = []
    for k, (i, level, title) in enumerate(heads):
        end = next((j for j, lvl, _ in heads[k + 1:] if lvl <= level), len(lines))
        sections.append({"title": title, "first": i + 1, "last": end, "ids": set(ID_TOKEN.findall(title))})
    sample, i = set(), 0
    while i < len(lines):
        if SAMPLE_LEAD.search(lines[i]) and not lines[i].lstrip().startswith("#"):
            block, j = [lines[i]], i + 1
            # a lead that is a list item itself takes only the items under it: a frame's element line that names its
            # sample (`- date divider (...; sample "Today")`) must not turn the next elements into sample content
            lead = re.match(r"^(\s*)(?:[-*+]\s|\d+[.)]\s)", lines[i])
            while j < len(lines) and not lines[j].strip():
                j += 1
            while j < len(lines) and re.match(r"^\s*(?:[-*+]\s|\d+[.)]\s|\s{2,}\S)", lines[j]) and (
                    not lead or len(lines[j]) - len(lines[j].lstrip()) > len(lead.group(1))):
                block.append(lines[j])
                j += 1
            sample.update(squash(v) for v, _, _ in spec_values(" ".join(block)))
            i = max(i, j - 1)
        i += 1
    return {"path": path, "lines": lines, "sections": sections, "sample": {s for s in sample if len(s) >= 4}}


def find_refs(root, prds, explicit):
    """The design and architecture documents: --ref, else the .md files the PRD names (docs/design/FRAMES.md), found
    next to the PRD, under docs/ or by a unique file name. A document that itself holds requirements is a PRD part."""
    if explicit:
        return [p for p in (pathlib.Path(x) if os.path.isabs(x) else root / x for x in explicit) if p.exists()]
    named = []
    for line in read_lines(prds):
        named += [n for n in REF_FILE.findall(line) if n not in named]
    skip, refs, index = {p.resolve() for p in prds}, [], None
    for name in named:
        path = next((p for p in (root / name, root / "docs" / name) if p.is_file()), None)
        if path is None:
            if index is None:
                index = collections.defaultdict(list)
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = [d for d in dirnames if d not in NAME_SKIP and not d.startswith(".")]
                    for f in filenames:
                        if f.endswith(".md"):
                            index[f].append(pathlib.Path(dirpath) / f)
            hits = index.get(pathlib.PurePosixPath(name).name, [])
            path = hits[0] if len(hits) == 1 else None
        if (path and path.resolve() not in skip and path.name.lower() not in REF_NOT and path not in refs
                and len(requirements([path])[0]) < 3):
            refs.append(path)
    return refs


def ref_docs(root, prds, explicit):
    return [ref_doc(p) for p in find_refs(root, prds, explicit)]


def linked_material(doc, spec, rid, block):
    """What a reference document says about one requirement: [(first line, last line, label, lines)] of the sections
    whose heading names a frame or part the requirement mentions (H03b), and of the lines that name its ID."""
    cited = set(ID_TOKEN.findall(" ".join(block)))
    out = [(s["first"] + 1, s["last"], s["title"], doc["lines"][s["first"]:s["last"]])
           for s in doc["sections"] if s["ids"] & cited]
    for number, line in enumerate(doc["lines"], 1):
        if rid in spec.rids_in(line, parents=False) and not any(first <= number <= last for first, last, _, _ in out):
            out.append((number, number, "names " + rid, [line]))
    return out


def spec_text_gaps(root, spec, reqs, cov, waived, explicit_refs):
    """Texts, routes, keys and files the spec quotes for a requirement that a test names and that no file of the build
    contains: ({ID: [(where, kind, value)]}, number of files read). Where: PRD, or file:line and the frame of a reference
    document. A line of a design that several requirements cite is held against the one that cites the fewest frames."""
    build = Build(root)
    if not build.files:
        return {}, 0
    docs, owner = ref_docs(root, spec.files, explicit_refs), collections.OrderedDict()
    for rid in reqs:
        if rid not in cov or rid in waived:
            continue
        block = spec.blocks.get(rid, [])
        found = [("PRD",) + c for c in candidates(normative(block))]
        templates = [t for t in (template_regex(v) for v, _, _ in spec_values(normative(block))) if t]
        weight = len(set(ID_TOKEN.findall(" ".join(block))))
        for doc in docs:
            name = doc["path"].relative_to(root).as_posix() if root in doc["path"].parents else doc["path"].name
            for first, last, label, lines in linked_material(doc, spec, rid, block):
                frame = (ID_TOKEN.findall(label) or [""])[0]
                for number, line in enumerate(lines, first):
                    if not line.startswith("#"):
                        where = ("%s:%d %s" % (name, number, frame)).strip()
                        found += [(where,) + c for c in candidates(line, doc["sample"], templates, True)]
        for where, kind, value, probe in found:
            key = (rid, value) if where == "PRD" else (where.split(" ")[0], value)
            if key not in owner or weight < owner[key][0]:
                owner[key] = (weight, rid, where, kind, value, probe)
    gaps = collections.OrderedDict((rid, []) for rid in reqs)
    for weight, rid, where, kind, value, probe in owner.values():
        if not in_build(kind, probe, build):
            gaps[rid].append((where, kind, value))
    return collections.OrderedDict((rid, items) for rid, items in gaps.items() if items), build.files


def accepted_values(root):
    """{ID: {value: reason}} from the `Accepted spec values` section of docs/trace.md (`trace.py accept` writes it)."""
    out, inside = {}, False
    entry = re.compile(r"^\s*[-*]\s+(.+?)\s+(\"(?:[^\"\\]|\\.)*\")\s*:\s*(.+)$")
    for line in trace_text(root).splitlines():
        if line.startswith("#"):
            inside = line.strip() == ACCEPTED_VALUES
        elif inside and entry.match(line):
            rid, value, reason = entry.match(line).groups()
            try:
                out.setdefault(rid, {})[squash(json.loads(value))] = reason.strip()
            except ValueError:
                pass
    return out


def split_accepted(root, gaps):
    """(open, accepted) gaps: a value is accepted when docs/trace.md records it for that requirement."""
    accepted, open_, done = accepted_values(root), collections.OrderedDict(), collections.OrderedDict()
    for rid, items in gaps.items():
        for item in items:
            (done if squash(item[2]) in accepted.get(rid, {}) else open_).setdefault(rid, []).append(item)
    return open_, done


def text_gap_state(root, explicit_prd, explicit_ref, analysis=None):
    """(open gaps, accepted gaps, files read) for the project, as `check`, `accept` and the stop hook see them."""
    spec, reqs, cov, waived, *_ = analysis or analyse(root, explicit_prd)
    if not reqs or build_text_mode() == "off":
        return {}, {}, 0
    gaps, files = spec_text_gaps(root, spec, reqs, cov, waived, explicit_ref)
    return (*split_accepted(root, gaps), files)


def describe_gaps(gaps, size=float("inf")):
    entries = [(rid, "%s %s" % (rid, ", ".join('"%s" (%s)' % (v[:80], where) for where, _, v in items)))
               for rid, items in gaps.items()]
    return joined(entries, size, lambda rest: "and %d more requirements with missing texts: %s (`trace.py check --all` "
                                              "lists them)" % (len(rest), ", ".join(rest)))


def build_text_mode():
    """TRACE_BUILD_TEXT: block (default), warn (report only) or off."""
    return os.environ.get("TRACE_BUILD_TEXT", "block").lower()


TEXT_GAP_HELP = ("Make the build show each text exactly as the spec writes it (`trace.py show <ID>` prints the requirement and "
                 "its frames in full). If a value is only an example, or the build says it another way on purpose, run "
                 "`trace.py accept <ID> \"<why>\"`; `report` lists what was accepted.")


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
        p = subprocess.run([binary, "-C", str(root)] + list(args), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


# dependency folders, which check skips: a test file in one inside the project is no acceptance test. Only the part of
# a path below the project's folder counts, as a project can sit in a folder of the same name (venv/my-app)
DEPENDENCY_DIRS = {"node_modules", ".venv", "venv", ".tox"}


def git_prefix(root):
    """The project folder's place in its git repository as git prints paths ("app/"), "" at the top or outside git."""
    return (git(root, "rev-parse", "--show-prefix") or "").strip()


def diff_numstat(root, *revs):
    """git diff --numstat with every path from the repository's top, as git status prints them: diff.relative=true in
    the user's git config would print them from the project's folder, which looks_like_test cannot tell apart. (-c
    and not --no-relative, which git before 2.28 refuses: an error here would let every weakened test through.)"""
    return git(root, "-c", "diff.relative=false", "diff", "--numstat", *revs)


def looks_like_test(rel, prefix=""):
    """A path, as git prints it from the repository's top, that check could read as a test file (is_test_file without
    reading it); one under a dependency folder of the project, such as node_modules, is not. Its folders are looked
    at below prefix (git_prefix), as is_test_file sees them from the project's top, so a project in a folder named
    app/ keeps its features/ tests. The prefix is compared without case: the index can hold a folder's old case after
    a rename on Windows or macOS. A path outside the project is looked at whole."""
    inside = rel[len(prefix):] if prefix and rel[:len(prefix)].lower() == prefix.lower() else rel
    parts = pathlib.PurePosixPath(inside).parts
    return pathlib.PurePosixPath(rel).suffix in SOURCE_EXT and not any(p in DEPENDENCY_DIRS for p in parts[:-1]) and (
        in_test_dir(parts[:-1], parts[-1]) or bool(TEST_NAME.match(parts[-1])))


def lost_test_lines(numstat, prefix=""):
    losses = []
    for row in (numstat or "").splitlines():
        added, deleted, path = (row.split("\t") + ["", "", ""])[:3]
        if deleted.isdigit() and int(deleted) > 0 and looks_like_test(path, prefix):
            losses.append("%s (-%s lines)" % (path, deleted))
    return losses


def locked_test_losses(root):
    """Test files that lost lines since the commit in docs/trace.lock: weakened or deleted acceptance tests."""
    lock = root / LOCK_FILE
    if not lock.exists():
        return None, []
    words = lock.read_text(encoding="utf-8", errors="replace").split()
    sha = words[0] if words else ""
    if sha and not COMMIT_ID.fullmatch(sha):
        return sha, ["docs/trace.lock names no commit, so the agreed tests cannot be compared (restore it with git, or "
                     "run `trace.py lock` to agree on the tests as they are now)"]
    return sha, (lost_test_lines(diff_numstat(root, sha), git_prefix(root)) if sha else [])


def lock_history(root):
    """The commits docs/trace.lock has named, oldest first: each committed version, then the working copy. None where
    the file was deleted, which starts the agreement over."""
    values = []
    for commit in reversed((git(root, "log", "--format=%H", "--", LOCK_FILE) or "").split()):
        words = (git(root, "show", "%s:%s" % (commit, LOCK_FILE)) or "").split()
        values.append(words[0] if words and COMMIT_ID.fullmatch(words[0]) else None)
    lock = root / LOCK_FILE
    words = lock.read_text(encoding="utf-8", errors="replace").split() if lock.exists() else []
    values.append(words[0] if words and COMMIT_ID.fullmatch(words[0]) else None)
    return values


def trace_text(root):
    path = root / TRACE_FILE
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def unrecorded_lock_moves(root, values=None):
    """Moves of the lock past tests that lost lines which docs/trace.md does not record (`lock --accept` records them):
    docs/trace.lock edited by hand. [(old sha, new sha, losses)]"""
    record, moves, prefix = trace_text(root), [], None
    values = lock_history(root) if values is None else values
    for old, new in zip(values, values[1:]):
        if not old or not new or old == new or new[:12] in record:
            continue
        prefix = git_prefix(root) if prefix is None else prefix
        losses = lost_test_lines(diff_numstat(root, old, new), prefix)
        if losses:
            moves.append((old, new, losses))
    return moves


def describe_moves(moves):
    return "; ".join("%s -> %s: %s" % (old[:12], new[:12], ", ".join(losses)) for old, new, losses in moves)


def append_section_entries(root, heading, entries):
    """Add lines to a section of docs/trace.md, which is created when it is not there yet."""
    lines = trace_text(root).splitlines()
    if heading in lines:
        end = lines.index(heading) + 1
        while end < len(lines) and not lines[end].startswith("#"):
            end += 1
        while end > lines.index(heading) + 1 and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = entries
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines += [heading, ""] + entries
    (root / "docs").mkdir(exist_ok=True)
    (root / TRACE_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")


def record_accepted(root, moves, reason):
    """Append the agreed changes to the `Changed acceptance tests` section of docs/trace.md."""
    today = datetime.date.today().isoformat()
    entries = ["- %s -> %s (%s): %s. %s" % (old[:12], new[:12], today, ", ".join(losses), reason)
               for old, new, losses in moves]
    append_section_entries(root, ACCEPTED, entries)


def accepted_changes(root):
    return section_lines(root, ACCEPTED)


def section_lines(root, heading):
    lines, out, inside = trace_text(root).splitlines(), [], False
    for line in lines:
        if line.startswith("#"):
            inside = line.strip() == heading
        elif inside and line.strip():
            out.append(line)
    return out


def test_command(root):
    if os.environ.get("TRACE_TEST_CMD"):
        return os.environ["TRACE_TEST_CMD"]
    for name in ("README.md", "docs/trace.md"):
        path = root / name
        if path.exists():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                m = TEST_CMD.match(line)
                if m and m.group(1).strip():
                    return m.group(1).strip()
    return None


def run_tests(root, command, budget=None):
    """(passed, last lines of output). budget: the most seconds the caller can wait (the gate's share of its hook's
    timeoutSec), when that is less than the test timeout."""
    timeout = test_timeout(root)
    wait = min(timeout, budget) if budget else timeout
    code, output = run_shell(command, root, wait)
    if code is None:
        return False, timeout_message(timeout, budget) if wait == timeout else budget_message(wait, timeout)
    return code == 0, output_excerpt(output, code == 0)


TAIL_LINES = 25
FAILED_LINE = re.compile(r"(?i)^\s*(?:not ok\b|fail(?:ed|ure|ures|ing)?\b|-{3} fail\b|\S*error\b|assert|traceback\b|"
                         r"panicked\b|# fail [1-9]|\u2139 fail [1-9]|[\u2716\u2717\u00d7\u25cf]\s)")


def indent_of(line):
    return len(line) - len(line.lstrip())


def output_excerpt(output, passed):
    """What the agent reads of a test run: a short output whole; of a long failing one, the lines that name a failure
    (with up to two more-indented lines under each, where a runner prints the error), then its last lines. The
    failures nearest the end come first, since most runners end with a summary of them. A test script that cleaned up
    after its tests (docker compose down) printed 25 lines after them, and the gate sent only those: the agent had to
    ask the user which test had failed."""
    lines = [line[:300] for line in output.strip().splitlines()]
    if passed or len(lines) <= TAIL_LINES:
        return "\n".join(lines[-TAIL_LINES:])
    tail, room, keep = len(lines) - TAIL_LINES // 2, TAIL_LINES - TAIL_LINES // 2, set()
    for i in reversed(range(tail)):
        if len(keep) >= room:
            break
        if FAILED_LINE.match(lines[i]):
            keep.add(i)
            for j in range(i + 1, min(i + 3, tail)):
                if not lines[j].strip() or indent_of(lines[j]) <= indent_of(lines[i]):
                    break
                keep.add(j)
    if not keep:
        return "\n".join(lines[-TAIL_LINES:])
    out, last = [], -1
    for i in sorted(keep)[-room:] + list(range(tail, len(lines))):
        if i > last + 1:
            out.append("[...]")
        out.append(lines[i])
        last = i
    return "\n".join(out)


def unc_folder(root):
    """True on Windows for a network or WSL folder (\\\\server\\share, \\\\wsl.localhost\\...). cmd.exe cannot start in
    one: it says so and runs the command in the Windows folder instead."""
    return os.name == "nt" and str(root).startswith(("\\\\", "//"))


UNC_MESSAGE = ("not run: %s is a network or WSL folder, and cmd.exe would run the command in the Windows folder "
               "instead. Open the project in VS Code through its WSL extension (Remote - WSL), or from a local drive")


def run_shell(command, root, timeout):
    """(exit code, stdout and stderr) of a shell command run from root, or (None, "") when it ran out of time. Then the
    whole process tree ends: a test runner the shell started kept the output pipes open, so the caller waited for it to
    finish (Windows) or left it running."""
    if unc_folder(root):
        return 1, UNC_MESSAGE % root
    group = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    p = subprocess.Popen(command, shell=True, cwd=str(root), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", **group)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(p)
        try:
            p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        return None, ""
    return p.returncode, out + err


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


def timeout_message(timeout, budget=None):
    # without the way out in the message, agents spent requests looking for a hang in a suite that was only slow
    return ("the test command did not finish within %d s. A slow suite is not a failing test: if it only needs more "
            "time (benchmarks, browser tests), write `Test timeout: <seconds>` under `Test command:` in README.md, about "
            "twice the time one run takes, and run again" % timeout) + (
        " (this check can wait %d s at most)" % budget if budget else "")


def gate_timeout():
    """The trace-gate hook's timeoutSec: TRACE_GATE_TIMEOUT, else GATE_TIMEOUT."""
    value = os.environ.get("TRACE_GATE_TIMEOUT", "").strip()
    return int(value) if value.isdigit() and int(value) > 0 else GATE_TIMEOUT


def gate_budget():
    return max(1, gate_timeout() - GATE_MARGIN)


def budget_message(wait, timeout):
    """Past its timeoutSec Copilot stops the hook and the agent finishes unchecked; this says so before that happens."""
    return ("the test command did not finish within %d s, all the time this check has: Copilot stops the trace-gate "
            "hook at its `timeoutSec` (%d s) and then lets the agent finish with no check, and the check keeps %d s for "
            "its other work. `Test timeout:` allows %d s. Make `Test command:` a faster subset and leave the whole suite "
            "to CI, or raise `timeoutSec` in the hook's config and set TRACE_GATE_TIMEOUT to the same number in its "
            "`env`" % (wait, gate_timeout(), GATE_MARGIN, timeout))


def junk(rel):
    return bool(JUNK_FILES.search(rel)) or any(p in JUNK_DIRS for p in pathlib.PurePosixPath(rel).parts[:-1])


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
    or creates can be named; None outside a git repository."""
    top = git(root, "rev-parse", "--show-toplevel")
    out = git(root, "status", "--porcelain", "--untracked-files=all", "-z")
    if top is None or out is None:
        return None
    top, state, entries, i = pathlib.Path(top.strip()), {}, out.split("\0"), 0
    while i < len(entries):
        entry, i = entries[i], i + 1
        if len(entry) < 4:
            continue
        if entry[0] in "RC":
            i += 1  # with -z the old path of a rename or copy is the next field
        rel = entry[3:]
        if not junk(rel):
            state[rel] = file_digest(top / rel)
    return state


def changed_by_run(before, after):
    """The files a run changed, created or restored, from worktree_state before and after it."""
    if before is None or after is None:
        return []
    return sorted(rel for rel in set(before) | set(after) if before.get(rel) != after.get(rel))


def short_names(items, limit=8):
    return ", ".join(items[:limit]) + (" (+%d more)" % (len(items) - limit) if len(items) > limit else "")


def mention_regex(prefixes):
    alternatives = "|".join(re.escape(p).replace(r"\-", "[-_]") for p in sorted(prefixes, key=len, reverse=True)) or "(?!)"
    return re.compile(r"(?<![A-Za-z])(%s)[-_ ]?%s" % (alternatives, NUMBER), re.I)


def in_test_dir(folders, name):
    """Whether a file named name, in these folders from the project's top, is a test by where it is: under a test
    folder, or under features/ when it is a Gherkin .feature file or no app source folder is in its path."""
    return bool(TEST_DIRS.intersection(folders)) or BDD_DIR in folders and (
        name.endswith(".feature") or not APP_DIRS.intersection(folders))


def is_test_file(path, root):
    rel = path.relative_to(root)
    if path.suffix not in SOURCE_EXT:
        return False
    if in_test_dir(rel.parts[:-1], path.name) or TEST_NAME.match(path.name):
        return True
    if path.suffix == ".rs":
        return "#[cfg(test)]" in path.read_text(encoding="utf-8", errors="replace")
    return False


def coverage(root, spec):
    """{requirement: [file:line, ...]} of the test files that name it; a file whose own name names an OpenSpec
    requirement (session_expiry_test.go) counts as the file alone. An ID counts anywhere in a test file; an OpenSpec
    name only where a test names itself (naming_lines), and not at all with TRACE_OPENSPEC_MATCH=id."""
    cov = {}
    by_name = bool(spec.openspec) and spec.match != "id"
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in filenames:
            path = pathlib.Path(dirpath) / name
            try:
                if path.stat().st_size > 1_000_000 or not is_test_file(path, root):
                    continue
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            rel = path.relative_to(root).as_posix()
            titles = naming_lines(lines, path.suffix) if by_name else {}
            for number, line in enumerate(lines, 1):
                rids = spec.rids_in(line, names=False)
                for text in titles.get(number, ()):
                    rids += [rid for rid in spec.rids_in(text, ids=False) if rid not in rids]
                for rid in rids:
                    cov.setdefault(rid, []).append("%s:%d" % (rel, number))
            if spec.openspec:
                for rid in spec.rids_in(path.stem, names=by_name):
                    if not any(where.startswith(rel + ":") for where in cov.get(rid, [])):
                        cov.setdefault(rid, []).append(rel)
    return cov


def waivers(root, spec):
    path = root / "docs" / "trace.md"
    out = {}
    if path.exists():
        pattern = re.compile(r"^\s*(?:[-*]\s+|\|\s*)[*_`]*([A-Za-z_-]{1,17}?)[-_ ]?" + NUMBER +
                             r"[*_`]*\s*[:|]\s*(%s)\b(.*)$" % WAIVER_WORDS, re.I)
        # an OpenSpec requirement by its name: `- Session expiry: deferred, <why>`
        by_name = re.compile(r"^\s*(?:[-*]\s+|\|\s*)[*_`\"]*(.+?)[*_`\"]*\s*[:|]\s*(%s)\b(.*)$" % WAIVER_WORDS, re.I)
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            m = pattern.match(line)
            if m and norm_prefix(m.group(1)) in spec.prefixes:
                out[canon(m.group(1), m.group(2))] = (m.group(3).lower() + m.group(4)).strip(" ,.-")
                continue
            m = by_name.match(line) if spec.names else None
            rid = spec.find(m.group(1)) if m else None
            if rid:
                out[rid] = (m.group(2).lower() + m.group(3)).strip(" ,.-")
    return out


def analyse(root, explicit, view="build"):
    spec = load_spec(root, explicit, view)
    reqs = spec.reqs
    cov, waived = coverage(root, spec), waivers(root, spec)
    spec.gone_cov = collections.OrderedDict((rid, cov.pop(rid)) for rid in list(cov) if rid in spec.gone)
    missing = [r for r in reqs if r not in cov and r not in waived]
    unknown = sorted(r for r in cov if r not in reqs and not any(p in spec.known for p in with_parents(r)))
    return spec, reqs, cov, waived, missing, unknown


def source_files(root, explicit=None):
    """The source documents: the files named, else the Markdown files in docs/source/ (where doc-to-md writes them)."""
    if explicit:
        return [pathlib.Path(p) if os.path.isabs(p) else root / p for p in explicit]
    folder = root / SOURCE_DIR
    return sorted(p for p in folder.glob("*.md") if p.is_file()) if folder.is_dir() else []


def source_items(path):
    """Each item of a converted source document, where a requirement may come from: [line, section, text]. A list item
    or a numbered row (a PDF's table, which converts to text) takes the lines that continue it; a Markdown table gives
    one item per body row; a figure caption is an item, since the picture is not in the Markdown; so is a paragraph of
    six words or more (a feature description says what the feature does). A line of the contents (it ends with a page
    number), a heading and the column names under a table's caption are not."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    items, section, current, header = [], "", None, False
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            current, header = None, False
            continue
        if line.startswith("|"):
            current, header = None, False
            following = lines[number].strip() if number < len(lines) else ""
            if SRC_SEPARATOR.match(line) or SRC_SEPARATOR.match(following):
                continue  # the separator, and the header row above it
            text = " ".join(c.strip() for c in line.strip("|").split("|") if c.strip())
            if text:
                items.append([number, section, text, "row"])
            continue
        if SRC_CONTENTS.match(line) and len(line.split()) <= 12:
            current = None
            continue
        if SRC_HEADING.match(line):
            section, current, header = re.sub(r"^#+\s*", "", line)[:60], None, False
            continue
        if SRC_TABLE_CAPTION.match(line):
            current, header = None, True  # the lines up to the first row name the columns
            continue
        item = SRC_ITEM.match(line)
        if item or SRC_ROW.match(line) or SRC_CAPTION.match(line):
            header = False
            current = [number, section, item.group(1) if item and not re.match(r"^\d", line) else line, "item"]
            items.append(current)
            if SRC_CAPTION.match(line):
                current = None
        elif current:
            current[2] += " " + line
        elif not header:
            current = [number, section, line, "paragraph"]
            items.append(current)
    return [i[:3] for i in items if i[3] != "paragraph" or len(i[2].split()) >= 6]


def source_norm(text):
    return re.sub(r"\s+", " ", re.sub(r"[*_`]+", "", squash(text))).strip().casefold()


def read_source_map(root, unread=None):
    """The lines of docs/source-map.md: [(line number, first quote, last quote or None, target)]. A line with an arrow
    that does not read as one goes to `unread` (its line numbers), so it is reported, not ignored."""
    path = root / SOURCE_MAP
    if not path.exists():
        return []
    out = []
    for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        m = MAP_LINE.match(line)
        if m:
            out.append((number, m.group(1), m.group(2), m.group(3).strip()))
        elif unread is not None and re.search(r"->|→|=>", line):
            unread.append(number)
    return out


def source_accounting(root, explicit=None):
    """What became of each item of the source documents, by docs/source-map.md: None without a source document, else
    {files, items: [(file, line, section, text, kind or None)], problems: [text], links: {item index: [(map line,
    IDs, the quote of a map line that is not a range)]}}. kind is "requirement", "decision" (out of scope, waiver, an
    ADR) or "not a requirement"."""
    files = [f for f in source_files(root, explicit) if f.exists()]
    if not files:
        return None
    items = [[f, n, s, t, None] for f in files for n, s, t in source_items(f)]
    norms = [source_norm(i[3]) for i in items]
    spec, problems, links = load_spec(root, None, "show"), [], {}
    where, unread = SOURCE_MAP, []
    for number, first, last, target in read_source_map(root, unread):
        at = "%s:%d" % (where, number)
        decision = MAP_DECISION.match(target)
        ids = [] if decision else sorted(set(spec.rids_in(target, parents=False)))
        unknown = [r for r in ids if r not in spec.reqs and not any(p in spec.reqs for p in with_parents(r))]
        if decision:
            kind = "not a requirement" if re.match(r"(?i)not a", decision.group(1)) else "decision"
            if len(decision.group(2).split()) < 2:
                problems.append("%s: say why after `%s:` (the owner's answer, or what the item is)" % (at, decision.group(1)))
                continue
        elif unknown:
            problems.append("%s: %s not in the PRD" % (at, ", ".join(unknown)))
            continue
        elif ids:
            kind = "requirement"
        elif MAP_ADR.search(target):
            kind = "decision"
        else:
            problems.append("%s: no requirement ID, decision or ADR after `->`" % at)
            continue
        quotes = [source_norm(q) for q in (first, last) if q]
        if any(len(q.split()) < 3 and len(q) < 12 and q not in norms for q in quotes):
            problems.append("%s: quote at least 3 words of the item" % at)
            continue
        hits = [i for i, n in enumerate(norms) if quotes[0] in n]
        if not hits:
            problems.append("%s: \"%s\" is in no item of the source" % (at, first[:60]))
            continue
        if last:
            end = next((i for i, n in enumerate(norms) if i >= hits[0] and quotes[1] in n), None)
            if end is None:
                problems.append("%s: \"%s\" is in no item after \"%s\"" % (at, last[:60], first[:40]))
                continue
            hits = list(range(hits[0], end + 1))
        elif len(hits) > BROAD:
            problems.append("%s: \"%s\" is in %d items; quote more words, or give a range \"<first>\" .. \"<last>\""
                            % (at, first[:60], len(hits)))
            continue
        for i in hits:
            # an item a requirement carries stays so, even when a range also passes over it
            if items[i][4] != "requirement":
                items[i][4] = kind
            if ids:
                links.setdefault(i, []).append((number, ids, None if last else first))
    problems += ["%s:%d: not read as a map line: write - \"<words of the item, no double quote inside>\" -> <target>"
                 % (where, n) for n in unread]
    return {"files": files, "items": items, "problems": problems, "links": links}


SOURCE_HELP = ("Write one line per item in %s: - \"<3 or more words of the item, as written>\" -> FR-7, FR-9; or -> "
               "out of scope: <the owner's decision>, waiver: <why>, not a requirement: <why> (a heading, a legend); "
               "\"<first>\" .. \"<last>\" covers the items from one to the other. An item you would leave out that the "
               "owner has not ruled out is a question for the owner, not a line." % SOURCE_MAP)


def source_summary(acc):
    counts = collections.Counter(i[4] for i in acc["items"])
    names = ", ".join(f.name for f in acc["files"])
    return ("source %s: %d items; %d to requirements, %d left out by a decision, %d not requirements, %d not "
            "accounted for" % (names, len(acc["items"]), counts["requirement"], counts["decision"],
                               counts["not a requirement"], counts[None]))


def cmd_source(a, root):
    """Every item of the source document and what became of it: exit 1 while one is not accounted for."""
    acc = source_accounting(root, a.args or None)
    if acc is None:
        print("No source document: convert the FSD or brief into %s/ with doc-to-md, or name its Markdown file."
              % SOURCE_DIR)
        return 0
    print(source_summary(acc))
    open_items = [i for i in acc["items"] if i[4] is None]
    if open_items:
        print("NOT ACCOUNTED FOR:")
        used, section = 0, None
        for index, (path, number, sect, text, _) in enumerate(open_items):
            label = "%s:%d" % (path.name, number) if len(acc["files"]) > 1 else "L%d" % number
            row = "  %s \"%s\"" % (label, text if len(text) <= 90 else text[:87] + "...")
            head = "%s\n" % sect if sect and sect != section else ""
            if used + len(row) + len(head) > budget(a, SOURCE_BUDGET):
                rest = ["L%d" % n for _, n, _, _, _ in open_items[index:]]
                print("  and %d more: %s (`trace.py source --all` prints them)" % (len(rest), ", ".join(rest)))
                break
            if head:
                print(head.rstrip())
                section = sect
            print(row)
            used += len(row) + len(head) + 1
    for problem in acc["problems"][:20]:
        print("MAP: " + problem)
    if open_items or acc["problems"]:
        print(SOURCE_HELP)
        return 1
    return 0


def no_requirements(spec):
    """Why there is nothing to check, and how to get there. Exit 2."""
    info = spec.openspec
    if not info:
        print("No requirement IDs found in %s. Add stable IDs (FR-1, FR-2, NFR-1 ...) at the start of each requirement "
              "line in the PRD, without rewriting it." % (", ".join(map(str, spec.prds))
                                                          or "any PRD (looked for %s)" % ", ".join(PRD_CANDIDATES)))
    elif not info["applied"] and not info["changes"]:
        print("No `### Requirement:` in %s yet: OpenSpec specs and changes hold none." % shown(info["folder"], spec.root))
    elif info["active"]:
        print("OpenSpec %s: the changes add, modify or rename no `### Requirement:`, so there is nothing to check."
              % info["label"])
    else:
        waiting = [c["name"] for c in info["changes"]]
        print("OpenSpec %s: nothing to check. %d requirements are in %s/specs (TRACE_OPENSPEC_SCOPE=all checks them)%s. "
              "A change is in progress once a task in its tasks.md is checked, or name it with "
              "TRACE_OPENSPEC_CHANGE=<change>." % (info["label"], info["count"], shown(info["folder"], spec.root),
                                                    "; changes not started: " + ", ".join(waiting) if waiting else ""))
    for note in (info or {}).get("notes", []):
        print("OpenSpec: " + note)
    return 2


def cmd_init(a, root):
    spec, reqs, *_ = analyse(root, a.prd)
    if not reqs:
        return no_requirements(spec)
    print("%d requirements in %s" % (len(reqs), spec.label()))
    for note in (spec.openspec or {}).get("notes", []):
        print("OpenSpec: " + note)
    width, pad = 90, 13
    if spec.openspec:
        pad = max(len(rid) for rid in reqs) + 3
    if sum(pad + len(text) for text in reqs.values()) > budget(a, BUDGET):
        width = max(30, int(BUDGET / max(1, len(reqs))) - pad)
        print("(each text cut to %d characters; `trace.py show <ID>` prints one in full, `trace.py init --all` all of "
              "them)" % width)
    for rid, text in reqs.items():
        print(("%s: %s" if spec.openspec else "%-10s %s") % (rid, text if len(text) <= width else text[:width - 3] + "..."))
    return 0


def cmd_lint(a, root):
    """Advice before any code: which requirements a test cannot check yet. Exit 0; the questions are for the user."""
    spec = load_spec(root, a.prd, "lint")
    reqs, blocks = spec.reqs, spec.blocks
    if not reqs:
        return no_requirements(spec)
    lines = list(read_lines(spec.files + (spec.openspec["docs"] if spec.openspec else [])))
    # an OpenSpec requirement shows its example in a scenario (`#### Scenario:` with WHEN and THEN)
    no_example = [r for r in reqs if not CHECKABLE.search(" ".join(blocks.get(r, []))) or spec.openspec and not any(
        OS_SCENARIO.match(line) for line in blocks.get(r, []))]
    vague = {}
    for r in reqs:
        text = " ".join(blocks.get(r, []))
        words = sorted({w.lower().rstrip(".") for w in VAGUE.findall(text)})
        if words and not re.search(r"\d", text):
            vague[r] = words
    scope = OUT_OF_SCOPE.search("\n".join(lines))
    print("%d requirements in %s" % (len(reqs), spec.label()))
    print("no checkable example (value, quoted text, input -> output): " + (", ".join(no_example) or "none"))
    print("vague words with no number: " + ("; ".join("%s (%s)" % (r, ", ".join(w)) for r, w in vague.items()) or "none"))
    unclosed = [] if spec.openspec else unclosed_fences(spec.files, root)
    for rel, number, where in unclosed:
        print("code block not closed: %s:%d, %s. %s" % (rel, number, where, UNCLOSED_HELP))
    bare = [r for r in reqs if not spec.mention.fullmatch(r)] if spec.match == "id" else []
    if bare:
        print("TRACE_OPENSPEC_MATCH=id" + without_id(spec, bare))
    elif spec.openspec and spec.match != "id":
        weak = [r for r in reqs if not spec.mention.fullmatch(r) and len(WORD.findall(blocks[r][0])) < 2]
        if weak:
            print("one-word names, which a test can carry by chance: %s (a longer name, or an ID in front: "
                  "`### Requirement: AUTH-1 %s`)" % (", ".join(weak), blocks[weak[0]][0]))
    print("out-of-scope section: " + ("yes" if scope else "MISSING"))
    print("test command: " + (test_command(root) or "not written yet (README.md `Test command: ...`)"))
    acc = source_accounting(root)
    source_open = bool(acc) and (any(i[4] is None for i in acc["items"]) or bool(acc["problems"]))
    if acc:
        print(source_summary(acc) + (" (`trace.py source` lists them; each is a requirement to write or a question "
                                     "for the owner)" if source_open else ""))
    if getattr(a, "strict", False):
        # the gate of a stage that writes the PRD (prd-author): an exit code, not advice about questions
        open_items = list(dict.fromkeys(no_example + list(vague))) + ["%s (no ID)" % r for r in bare] + (
            [] if scope else ["out-of-scope section"]) + (
            ["source items not accounted for in %s" % SOURCE_MAP] if source_open else []) + [
            "the code block at %s:%d" % (rel, number) for rel, number, _ in unclosed]
        if open_items:
            print("strict: fix in the PRD: %s. Then run `trace.py lint --strict` again. lint cannot see what the PRD "
                  "leaves out or contradicts." % ", ".join(open_items))
            return 1
        print("strict: clean. lint cannot see what the PRD leaves out or contradicts.")
        return 0
    # lint sees two kinds of defect; an empty result once read as "nothing to ask" (a 115-requirement VS Code build)
    if no_example or vague:
        print("Put these in the one list of questions for the user (prd-to-release step 2), each with a proposed "
              "answer, together with what your own read of the whole PRD finds missing or contradictory: lint cannot "
              "see those. Then end your turn: no test before the user replies. Write the answers into the PRD as "
              "examples.")
    else:
        print("lint found nothing it can see. It cannot see what the PRD leaves out or contradicts: read the whole PRD "
              "for those and still send the one list of questions (prd-to-release step 2), or say there is none, and "
              "end your turn either way: no test before the user replies.")
    return 0


def cmd_lock(a, root):
    sha = (git(root, "rev-parse", "HEAD") or "").strip()
    if not sha:
        print("trace.py lock needs a git repository with the acceptance tests committed.")
        return 2
    prefix = git_prefix(root)
    dirty = [row[3:] for row in (git(root, "status", "--porcelain") or "").splitlines()
             if looks_like_test(row[3:], prefix)]
    if dirty:
        print("Commit the test files first: " + ", ".join(dirty))
        return 1
    reason = (getattr(a, "accept", None) or "").strip()
    # the moves as the history will read once this lock replaces the working copy (a hand edit there disappears)
    moves = unrecorded_lock_moves(root, lock_history(root)[:-1] + [sha])
    before, losses = locked_test_losses(root)
    # a lock that names no commit has nothing to compare; the committed history above is still checked
    if losses and COMMIT_ID.fullmatch(before) and (before, sha) not in [(old, new) for old, new, _ in moves]:
        moves.append((before, sha, losses))
    if moves and not reason:
        # moving the lock past a weakened test would make the weakening the new agreement
        print("Not locked: acceptance tests lost lines since they were locked (%s). Restore them and change the code "
              "instead. If the user agreed to change them (a requirement changed, or no correct code can pass the "
              "test), run `trace.py lock --accept \"<ID>: <what the user agreed>\"`, which records it in %s. Do not "
              "edit %s by hand." % (describe_moves(moves), TRACE_FILE, LOCK_FILE))
        return 1
    if moves:
        spec = load_spec(root, a.prd)
        if spec.openspec and spec.names and not spec.rids_in(reason):
            print("Not locked: --accept must name the requirement the change is about, for example --accept \"%s: the "
                  "user agreed to ...\" (`trace.py init` lists the requirements of %s)." % (next(iter(spec.reqs)), spec.label()))
            return 1
        prds, prefixes = spec.files, spec.prefixes
        if not spec.openspec and prefixes and not mention_regex(prefixes).search(reason):
            print("Not locked: --accept must name the requirement the change is about, for example --accept \"FR-20: "
                  "the user agreed to compare the parsed JSON, not the raw text\". The IDs in %s start with %s; give "
                  "every spec file with --prd when the requirement is in another one."
                  % (", ".join(p.relative_to(root).as_posix() if root in p.parents else str(p) for p in prds),
                     ", ".join(sorted(prefixes))))
            return 1
        record_accepted(root, moves, reason)
    (root / "docs").mkdir(exist_ok=True)
    (root / LOCK_FILE).write_text(sha + "\n")
    print("locked the acceptance tests at %s; later runs report any test file that loses lines" % sha[:12])
    if moves:
        print("recorded the agreed change in %s (%s): %s" % (TRACE_FILE, ACCEPTED.lstrip("# "), describe_moves(moves)))
    return 0


def plan_sections(root, spec, parents=True):
    """[[heading, {IDs it names}]] of docs/plan.md in order, the text before the first heading first; [] without a
    plan or with OpenSpec, which plans each change in its tasks.md. parents=False leaves out the parents that a sub-ID
    stands for (FR-1 of FR-1.2)."""
    path = root / PLAN_FILE
    if spec.openspec or not path.exists():
        return []
    mention, sections = mention_regex(spec.prefixes), [["(before the first heading)", set()]]
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for line, fenced in zip(lines, fence_mask(lines)):
        if not fenced and re.match(r"^\s*#{1,6}\s", line):
            sections.append([line.strip().lstrip("#").strip(), set()])
        for m in mention.finditer(line):
            rid = canon(m.group(1), m.group(2))
            sections[-1][1].update(with_parents(rid) if parents else [rid])
    return sections


def not_started(root, spec, cov, waived):
    """The requirements of the milestones in docs/plan.md that have not started: no ID the milestone names has a test
    yet. A big PRD is built one milestone per chat, so when one ends the next has no tests and owes none yet; the gate
    held them anyway and cost each milestone chat two more turns. With no milestone started, the first one with a
    requirement that is not waived is due. A waiver does not start a milestone (a deferred ID usually sits in a later
    one), and a test of FR-1.1 does not start the milestone that names FR-1.2, though both stand for FR-1."""
    reqs = set(spec.reqs)
    milestones = [(own, full & reqs) for (_, own), (_, full) in
                  zip(plan_sections(root, spec, parents=False)[1:], plan_sections(root, spec)[1:])]
    milestones = [(own, full) for own, full in milestones if full]
    if not milestones:
        return set()
    # a milestone starts through the IDs it names first: real plans repeat an earlier milestone's ID, and a test of
    # it must not start the later milestone too
    seen, started = set(), []
    for own, full in milestones:
        if any(r in cov for r in own - seen):
            started.append((own, full))
        seen |= own
    if not started:
        started = [next((m for m in milestones if (m[0] & reqs or m[1]) - set(waived)), milestones[0])]
    return set().union(*(full for _, full in milestones)) - set().union(*(full for _, full in started))


def locked_requirements(root, spec):
    """The requirement IDs the PRD held at the commit docs/trace.lock names, or None when that cannot be told: no lock,
    no git, OpenSpec, or a PRD file that commit does not have."""
    lock = root / LOCK_FILE
    if spec.openspec or not spec.files or not lock.exists():
        return None
    words = lock.read_text(encoding="utf-8", errors="replace").split()
    if not words or not COMMIT_ID.fullmatch(words[0]):
        return None
    lines = []
    for prd in spec.files:
        try:
            rel = pathlib.Path(prd).resolve().relative_to(pathlib.Path(root).resolve()).as_posix()
        except (ValueError, OSError):
            return None
        text = git(root, "show", "%s:./%s" % (words[0], rel))
        if text is None:
            return None
        rows = text.splitlines()
        lines += [line for line, fenced in zip(rows, fence_mask(rows)) if not fenced]
    found = set()
    for line in lines:
        m = CANDIDATE.match(line)
        if m and norm_prefix(m.group(1)) in spec.prefixes:
            found.add(canon(m.group(1), m.group(2)))
    return found


def backlog(root, spec, cov, waived, later=frozenset()):
    """The requirements added to the PRD after the commit docs/trace.lock names that no test names yet and no started
    milestone holds: stories that wait for their build, as in a sprint. In a sprint the gate held every chat that
    changed a file while one story had no test, also a bug fix and the chat that added the stories. A build locks its
    tests once it has written them (`trace.py lock`), so from then on it is held to every requirement it was given."""
    locked = locked_requirements(root, spec)
    if locked is None:
        return set()
    started = (set().union(*(ids for _, ids in plan_sections(root, spec)[1:])) & set(spec.reqs)) - set(later)
    return {r for r in spec.reqs if r not in cov and r not in waived and r not in locked and r not in started}


def cmd_plan(a, root):
    """A big PRD is built milestone by milestone; a requirement no milestone names would only show up at the end."""
    spec = load_spec(root, a.prd)
    if spec.openspec:
        print("OpenSpec plans each change in its tasks.md; `trace.py plan` is for a big PRD built milestone by milestone.")
        return 0
    reqs = spec.reqs
    if not reqs:
        return cmd_init(a, root)
    if not (root / PLAN_FILE).exists():
        print("No %s yet. Write one heading per milestone and name under it each requirement ID it delivers." % PLAN_FILE)
        return 2
    sections = plan_sections(root, spec)
    named = set().union(*(ids for _, ids in sections))
    missing = [r for r in reqs if r not in named]
    unknown = sorted(r for r in named if r not in reqs and not any(p in reqs for p in with_parents(r)))
    where = collections.OrderedDict()
    for title, ids in plan_sections(root, spec, parents=False)[1:]:
        for rid in ids & set(reqs):
            where.setdefault(rid, []).append(title)
    twice = ["%s (%s)" % (rid, ", ".join(where[rid])) for rid in reqs if len(where.get(rid, [])) > 1]
    print("%d/%d requirements named in %s" % (len(reqs) - len(missing), len(reqs), PLAN_FILE))
    for title, ids in sections:
        if ids & set(reqs):
            print("  %s: %d" % (title, len(ids & set(reqs))))
    if unknown:
        print("IDs in the plan but not in the PRD: " + ", ".join(unknown))
    if twice:
        print("in more than one milestone (name each ID in one): " + "; ".join(twice))
    if missing:
        print("NOT IN THE PLAN: %s (name each ID; ranges such as FR-1..FR-9 are not expanded)" % ", ".join(missing))
    unclosed = unclosed_fences([root / PLAN_FILE], root)
    for rel, number, where in unclosed:
        print("code block not closed: %s:%d, %s. %s" % (rel, number, where, UNCLOSED_HELP))
    return 1 if missing or unclosed else 0


SHOW_CAP = 6000  # characters of one section that `show` prints; the rest is named by file and line, never cut silently
SHOW_SOURCE = 4  # source items `show` prints for one requirement: a range of the source map can link a whole table
SRC_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
SRC_WORD = re.compile(r"[^\W\d_]{4,}")


def linked_source(acc, rid, block):
    """([(source item, map line, quote)], how many more) for the items docs/source-map.md links to rid: the source's
    own words next to the requirement, so a requirement that moved away from its source shows when it is read. In one
    build an answer about where to run a load test turned the source's latency target for 200 participants into 10
    games of 200 at once, and no chat that read the requirement afterwards saw the source's number. When a range
    links more items than SHOW_SOURCE, those that share the requirement's numbers and, for their length, most of its
    words come first."""
    if not acc:
        return [], 0
    ids, found = set(with_parents(rid)), {}
    for index in sorted(acc["links"]):
        link = next(((n, quote) for n, targets, quote in acc["links"][index] if ids & set(targets)), None)
        if link:
            found[index] = link
    chosen = sorted(found)
    if len(chosen) > SHOW_SOURCE:
        text = " ".join(block).replace(rid, " ")
        numbers = {n for n in SRC_NUMBER.findall(text) if len(n) > 1}
        words = set(SRC_WORD.findall(text.casefold()))

        def score(i):
            item = acc["items"][i][3]
            own = set(SRC_WORD.findall(item.casefold()))
            shared = numbers & {n for n in SRC_NUMBER.findall(item) if len(n) > 1}
            return 3 * len(shared) + 10.0 * len(words & own) / max(5, len(own))
        chosen = sorted(sorted(chosen, key=lambda i: (-score(i), i))[:SHOW_SOURCE])
    return [(acc["items"][i],) + found[i] for i in chosen], len(found) - len(chosen)


def source_excerpt(text, quote, size=300):
    """A source item, or of a long one the part that starts with the words its map line quotes."""
    if len(text) <= size + 60:
        return text
    key = re.sub(r"\s+", " ", quote or "").strip().casefold()[:30]
    start = text.casefold().find(key) if key else -1
    if start < 0:
        return text[:size] + "..."
    return ("..." if start else "") + text[start:start + size] + ("..." if start + size < len(text) else "")


def requirement_source(spec, rid):
    """(file, first line number, lines) of a requirement: its own line, then the lines up to the next requirement,
    heading or table row (BLOCK_END) outside fenced code; an OpenSpec requirement is its `### Requirement:` block."""
    if rid in spec.sources:
        return spec.sources[rid]
    prefixes = spec.prefixes
    for prd in spec.files:
        lines = prd.read_text(encoding="utf-8", errors="replace").splitlines()
        fenced = fence_mask(lines)
        for i, line in enumerate(lines):
            m = None if fenced[i] else CANDIDATE.match(line)
            if not (m and norm_prefix(m.group(1)) in prefixes and canon(m.group(1), m.group(2)) == rid):
                continue
            block = [line]
            if not line.lstrip().startswith("|"):
                for j in range(i + 1, len(lines)):
                    following = lines[j]
                    n = None if fenced[j] else CANDIDATE.match(following)
                    if (n and norm_prefix(n.group(1)) in prefixes) or not fenced[j] and BLOCK_END.match(following):
                        break
                    block.append(following)
            while block and not block[-1].strip():
                block.pop()
            return prd, i + 1, block
    return None, 0, []


def shown(path, root):
    return path.relative_to(root).as_posix() if root in path.parents else str(path)


def print_lines(first, lines, path, root):
    text, used = [], 0
    for number, line in enumerate(lines, first):
        if text and used + len(line) > SHOW_CAP:
            print("[%d more lines: view %s from line %d]" % (len(lines) - len(text), shown(path, root), number))
            break
        text.append(line)
        used += len(line) + 1
    print("\n".join(text))


def cmd_show(a, root):
    """One requirement in full, with the design and architecture text that belongs to it: the viewer of an agent cuts a
    long file or a long line, and the sections of a 26 KB design document that no tool call asked for are never seen."""
    spec = load_spec(root, a.prd, "show")
    reqs = spec.reqs
    if not reqs:
        return cmd_init(a, root)
    if not a.args:
        print("usage: trace.py show <ID> [<ID> ...]   (the IDs `trace.py init` lists)")
        return 2
    cov, waived, docs = coverage(root, spec), waivers(root, spec), ref_docs(root, spec.files, a.ref)
    acc = None if spec.openspec else source_accounting(root)
    status, printed = 0, 0
    for index, token in enumerate(a.args):
        rid = spec.resolve(token)
        if rid not in reqs:
            print("%s is not a requirement %s of %s. `trace.py init` lists them." % (
                token, "name or ID" if spec.openspec else "ID", spec.label()))
            status = 2
            continue
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            show_one(root, rid, spec, cov, waived, docs, acc)
        text = buffer.getvalue()
        if printed and printed + len(text) > budget(a, BUDGET + 1500):
            rest = a.args[index:]
            print("[stopped before %s to keep this output short: run `trace.py show %s`]" % (", ".join(rest), " ".join(rest)))
            break
        sys.stdout.write(text)
        printed += len(text)
    return status


def show_one(root, rid, spec, cov, waived, docs, acc=None):
    path, first, block = requirement_source(spec, rid)
    state = ("tests: " + ", ".join(cov[rid][:3])) if rid in cov else (
        "waived: " + waived[rid] if rid in waived else "no test names it yet")
    ops = spec.openspec["ops"].get(rid) if spec.openspec else None
    if ops:
        state += "; %s by %s" % ("+".join(sorted(ops)), spec.openspec["change_of"][rid])
    print("== %s  %s:%d  (%s)" % (rid, shown(path, root), first, state))
    print_lines(first, block, path, root)
    covered = []
    for doc in docs:
        for lo, hi, label, lines in linked_material(doc, spec, rid, block):
            print("\n-- %s:%s  %s" % (shown(doc["path"], root), lo if lo == hi else "%d-%d" % (lo, hi), label))
            print_lines(lo, lines, doc["path"], root)
            covered.append((doc["path"], lo, hi))
    routes = [ROUTE.match(v).group(1) for v, _, _ in spec_values(" ".join(block)) if value_kind(v) == "route"]
    for route in dict.fromkeys(routes):
        pattern, hits = route_regex(route), 0
        for doc in docs:
            for number, line in enumerate(doc["lines"], 1):
                if pattern.search(line) and not any(p == doc["path"] and lo <= number <= hi for p, lo, hi in covered) and hits < 4:
                    print("\n-- %s:%d  has the route %s" % (shown(doc["path"], root), number, route))
                    print(line)
                    hits += 1
    sources, more = linked_source(acc, rid, block)
    for (path, number, _, text, _), line, quote in sources:
        print("\n-- %s:%d  source item, linked to %s by %s:%d" % (shown(path, root), number, rid, SOURCE_MAP, line))
        print(source_excerpt(text, quote))
    if more:
        print("[%d more source items linked to %s in %s]" % (more, rid, SOURCE_MAP))
    print()


def cmd_accept(a, root):
    """Record that spec text `check` found missing from the build is not meant to appear there, with the reason."""
    if len(a.args) != 2:
        print('usage: trace.py accept <ID> "<why the spec text is not meant to appear in the build>" [--value TEXT]')
        return 2
    token, reason = a.args[0], " ".join(a.args[1].split())
    rid = load_spec(root, a.prd).resolve(token)
    if len(reason.split()) < 3:
        print("Not recorded: say why in a sentence, for example what the build shows instead of the spec text, or that "
              "the text is only an example. The user reads it in `trace.py report`.")
        return 1
    if DEFERRAL.search(reason):
        print("Not recorded: that is a text still to build, not a reason. Build it. If the user agreed to leave the "
              "requirement out, write `- <ID>: deferred, <why>` in %s." % TRACE_FILE)
        return 1
    items = text_gap_state(root, a.prd, a.ref)[0].get(rid, [])
    if a.value:
        wanted = [squash(v) for v in a.value]
        items = [item for item in items if any(w in squash(item[2]) for w in wanted)]
    if not items:
        print("%s has no spec text to accept. `trace.py check` lists what it found." % rid)
        return 1
    today = datetime.date.today().isoformat()
    append_section_entries(root, ACCEPTED_VALUES, ["- %s %s: %s (%s)" % (rid, json.dumps(v, ensure_ascii=False), reason, today)
                                                   for _, _, v in items])
    print("recorded in %s (%s): %s %s" % (TRACE_FILE, ACCEPTED_VALUES.lstrip("# "), rid, ", ".join('"%s"' % v[:60] for _, _, v in items)))
    return 0


def naming_hint(spec, missing):
    """How a test names an OpenSpec requirement, said once under the requirements that no test names."""
    if spec.match != "id":
        return ("(a name counts in a test's name or title, a test file's name or a `Requirement: <name>` line, not in "
                "a comment or a string elsewhere in the file)")
    return "(TRACE_OPENSPEC_MATCH=id: a test names a requirement by its ID only%s)" % without_id(spec, missing)


def without_id(spec, rids):
    """'; ...' naming the requirements among rids whose name has no ID the spec reads, or ''."""
    bare = [rid for rid in rids if not spec.mention.fullmatch(rid)]
    schemes = sorted({norm_prefix(m.group(1) or m.group(2)) for m in map(OS_ID.search, bare) if m} - NOT_IDS)
    if not bare:
        return ""
    return "; no test can name these until their name starts with an ID (`### Requirement: AUTH-1 <name>`): %s%s" % (
        ", ".join(bare), "; a prefix that fewer than 3 names use needs TRACE_PREFIXES=%s" % "|".join(schemes)
        if schemes else "")


def cmd_check(a, root):
    if getattr(a, "json", False):
        return check_json(a, root)
    analysis = analyse(root, a.prd)
    spec, reqs, cov, waived, missing, unknown = analysis
    if not reqs:
        return cmd_init(a, root)
    covered = len(reqs) - len(missing) - sum(1 for r in reqs if r in waived and r not in cov)
    print("covered %d/%d requirements by tests" % (covered, len(reqs)))
    if spec.openspec:
        print("OpenSpec: " + spec.label())
        for note in spec.openspec["notes"]:
            print("OpenSpec: " + note)
    failed = bool(missing)
    if waived:
        entries = [(k, "%s (%s)" % (k, v)) for k, v in waived.items() if k in reqs]
        print("waived: " + joined(entries, budget(a, WAIVED_BUDGET), lambda rest: "%d more: %s (reasons in %s)" % (
            len(rest), ", ".join(rest), TRACE_FILE)))
    if unknown:
        print("IDs in tests but not in the %s: %s" % ("spec" if spec.openspec else "PRD", ", ".join(unknown)))
    if missing:
        print("NO TEST names: " + ", ".join(missing))
        if spec.openspec:
            print(naming_hint(spec, missing))
    if spec.gone_cov:
        print("tests still name requirements a change removes or renames (keep only those that check the removal): "
              + "; ".join("%s: %s" % (r, ", ".join(w[:2])) for r, w in spec.gone_cov.items()))
    stale = openspec_stale(spec, cov, waived)
    if stale is None:
        print("OpenSpec: without git, `check` cannot tell whether the tests of a modified requirement changed")
    elif stale:
        print("%s: %s" % ("TESTS UNCHANGED FOR MODIFIED REQUIREMENTS" if stale_block() else
                          "review, tests unchanged since the change began for modified requirements", describe_stale(stale)))
        failed = failed or stale_block()
    gaps = example_gaps(root, spec, reqs, cov)
    if gaps:
        entries = [(r, "%s (%s)" % (r, ", ".join(v))) for r, v in gaps.items()]
        source = "scenario" if spec.openspec else "PRD"
        print("%s: %s" % ("TESTS DO NOT USE THE %s EXAMPLE" % source.upper() if examples_block() else
                          "review, %s values not in its tests" % source,
                          joined(entries, budget(a, REVIEW_BUDGET), lambda rest: "%d more requirements: %s "
                                 "(`trace.py check --all` prints their values)" % (len(rest), ", ".join(rest)))))
        failed = failed or examples_block()
    open_text, accepted_text, _ = text_gap_state(root, a.prd, a.ref, analysis)
    if accepted_text:
        print("accepted spec values (%s): %s" % (TRACE_FILE, "; ".join("%s (%d)" % (r, len(v)) for r, v in accepted_text.items())))
    if open_text:
        print("%s: %s" % ("SPEC TEXT NOT IN THE BUILD" if build_text_mode() == "block" else "review, spec text not in the build",
                          describe_gaps(open_text, budget(a, GAPS_BUDGET))))
        print(TEXT_GAP_HELP)
        failed = failed or build_text_mode() == "block"
    dated = out_of_date_ids(root, spec)
    if dated:
        print("review, IDs in the code that are out of date: " + describe_dated(dated, budget(a, REVIEW_BUDGET)))
        print(CODE_ID_HELP)
    sha, losses = locked_test_losses(root)
    if losses:
        print("LOCKED TESTS LOST LINES since %s: %s" % (sha[:12], ", ".join(losses)))
        failed = True
    moves = unrecorded_lock_moves(root)
    if moves:
        print("LOCK MOVED PAST TESTS THAT LOST LINES, with no record in %s: %s" % (TRACE_FILE, describe_moves(moves)))
        failed = True
    if getattr(a, "run", False):
        command = test_command(root)
        if not command:
            print("NO TEST COMMAND: add `Test command: <command>` to README.md")
            failed = True
        else:
            before = worktree_state(root)
            passed, tail = run_tests(root, command)
            print("tests %s: %s" % ("pass" if passed else "FAIL", command))
            if not passed:
                print(tail)
                failed = True
            touched = changed_by_run(before, worktree_state(root))
            if touched:
                print(TESTS_CHANGED % short_names(touched))
                failed = True
    return 1 if failed else 0


def link_places(entries):
    """Coverage entries (file:line, or a file whose own name links) as {"file", "line"}: once each, sorted."""
    places = set()
    for entry in entries:
        path, sep, line = entry.rpartition(":")
        places.add((path, int(line)) if sep and line.isdigit() else (entry, 0))
    return [dict([("file", path)] + ([("line", line)] if line else [])) for path, line in sorted(places)]


def finding(kind, blocking, **members):
    return dict([("kind", kind), ("blocking", bool(blocking))] + [(k, v) for k, v in members.items() if v is not None])


def spec_kind(spec):
    """openspec, spec-kit (a feature's specs/<feature>/spec.md) or prd."""
    if spec.openspec:
        return "openspec"
    files = [shown(path, spec.root) for path in spec.files]
    return "spec-kit" if any(re.fullmatch(r"specs/[^/]+/spec\.md", f) for f in files) else "prd"


def report_spec(spec):
    return {"kind": spec_kind(spec), "files": [shown(path, spec.root) for path in spec.files],
            "match": "name" if spec.openspec and spec.match != "id" else "id",
            "notes": list((spec.openspec or {}).get("notes", []))}


def report_requirements(spec, reqs, cov, waived):
    """Each requirement of the report: key, ID, name, text, where it starts, status, the tests that name it, waiver."""
    starts = {rid: (path, line) for rid, (path, line, _) in spec.sources.items()}
    for path in [] if spec.openspec else spec.files:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for number, (line, fenced) in enumerate(zip(lines, fence_mask(lines)), 1):
            m = None if fenced else CANDIDATE.match(line)
            if m and norm_prefix(m.group(1)) in spec.prefixes:
                starts.setdefault(canon(m.group(1), m.group(2)), (path, number))
    out = []
    for rid, text in reqs.items():
        path, line = starts.get(rid, (None, 0))
        entry = {"key": rid, "id": rid if not spec.openspec or spec.mention.fullmatch(rid) else None,
                 "name": spec.blocks[rid][0] if spec.openspec else None, "text": text,
                 "source": {"file": shown(path, spec.root), "line": line} if path else None,
                 "status": "covered" if rid in cov else "waived" if rid in waived else "missing",
                 "tests": link_places(cov.get(rid, [])), "waiver": waived.get(rid)}
        if spec.openspec:
            entry["change"] = spec.openspec["change_of"].get(rid)
            entry["operations"] = sorted(spec.openspec["ops"].get(rid, ()))
        out.append(entry)
    return out


def text_items(gaps):
    return [{"requirement": rid, "where": where, "kind": kind, "value": value}
            for rid, items in gaps.items() for where, kind, value in items]


def check_json(a, root):
    """`check --json`: what `check` finds, every item of it, as the requirement-trace report; the same exit code."""
    analysis = analyse(root, a.prd)
    spec, reqs, cov, waived, missing, _ = analysis
    report = {"format": REPORT_FORMAT, "version": REPORT_VERSION, "tool": "trace.py", "spec": report_spec(spec)}
    if reqs:
        findings, run = check_findings(a, root, analysis)
    else:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            no_requirements(spec)
        findings, run = [finding("no-requirements", True, message=buffer.getvalue().strip())], None
    covered = sum(1 for rid in reqs if rid in cov)
    report["requirements"] = report_requirements(spec, reqs, cov, waived)
    report["summary"] = {"total": len(reqs), "covered": covered, "waived": len(reqs) - covered - len(missing),
                         "missing": len(missing)}
    report["findings"] = findings
    if run:
        report["run"] = run
    report["exit_code"] = 2 if not reqs else 1 if any(f["blocking"] for f in findings) else 0
    print(json.dumps(report, indent=2))
    return report["exit_code"]


def check_findings(a, root, analysis):
    """([finding], the test run or None): what cmd_check prints, in its order, each with whether it fails the check."""
    spec, reqs, cov, waived, missing, unknown = analysis
    findings, run = [], None
    if unknown:
        findings.append(finding("unknown-id", False, ids=unknown))
    if missing:
        findings.append(finding("missing-test", True, requirements=missing,
                                hint=naming_hint(spec, missing)[1:-1] if spec.openspec else None))
    if spec.gone_cov:
        findings.append(finding("removed-still-named", False, items=[
            {"requirement": rid, "tests": link_places(where)} for rid, where in spec.gone_cov.items()]))
    stale = openspec_stale(spec, cov, waived)
    if stale is None:
        findings.append(finding("stale-unknown", False, message="without git, `check` cannot tell whether the tests "
                                "of a modified requirement changed"))
    elif stale:
        findings.append(finding("stale-tests", stale_block(), requirements=list(stale),
                                items=[{"requirement": rid, "files": files} for rid, files in stale.items()]))
    gaps = example_gaps(root, spec, reqs, cov)
    if gaps:
        findings.append(finding("example-not-used", examples_block(), requirements=list(gaps),
                                items=[{"requirement": rid, "values": values} for rid, values in gaps.items()]))
    open_text, accepted_text, _ = text_gap_state(root, a.prd, a.ref, analysis)
    if accepted_text:
        findings.append(finding("spec-text-accepted", False, requirements=list(accepted_text),
                                items=text_items(accepted_text)))
    if open_text:
        findings.append(finding("spec-text-not-in-build", build_text_mode() == "block", requirements=list(open_text),
                                items=text_items(open_text), hint=TEXT_GAP_HELP))
    dated = out_of_date_ids(root, spec)
    if dated:
        findings.append(finding("code-id-out-of-date", False, items=[
            {"file": rel, "lines": lines, "id": label, "reason": why} for rel, lines, label, why in dated],
            hint=CODE_ID_HELP))
    sha, losses = locked_test_losses(root)
    if losses:
        findings.append(finding("locked-tests-lost-lines", True, lock=sha, items=[
            {"file": m.group(1), "lines": int(m.group(2))} for m in map(LOST_LINES.match, losses) if m]))
    moves = unrecorded_lock_moves(root)
    if moves:
        findings.append(finding("lock-moved-unrecorded", True, items=[
            {"from": old, "to": new, "files": [m.group(1) for m in map(LOST_LINES.match, lost) if m]}
            for old, new, lost in moves]))
    if getattr(a, "run", False):
        command = test_command(root)
        if not command:
            findings.append(finding("no-test-command", True, hint="add `Test command: <command>` to README.md"))
        else:
            before = worktree_state(root)
            passed, tail = run_tests(root, command)
            run = {"command": command, "passed": passed}
            if not passed:
                findings.append(finding("tests-failed", True, message=tail))
            touched = changed_by_run(before, worktree_state(root))
            if touched:
                findings.append(finding("tests-changed-files", True, items=[{"file": f} for f in touched]))
    return findings, run


def cmd_report(a, root):
    spec, reqs, cov, waived, missing, unknown = analyse(root, a.prd)
    if spec.openspec:
        if not reqs:
            return cmd_init(a, root)
        print("OpenSpec: %s\n" % spec.label())
    header = "| Requirement | Summary | Tests | Status |\n|---|---|---|---|"
    rows = collections.OrderedDict()
    for rid, text in reqs.items():
        where = ", ".join(cov.get(rid, [])[:3]) + (" +%d" % (len(cov[rid]) - 3) if len(cov.get(rid, [])) > 3 else "")
        status = "covered" if rid in cov else ("%s" % waived[rid] if rid in waived else "MISSING")
        rows[rid] = "| %s | %s | %s | %s |" % (rid, text.replace("|", "/"), where or "-", status)
    size = len(header) + sum(len(row) + 1 for row in rows.values())
    if size <= budget(a, BUDGET):
        print(header)
        print("\n".join(rows.values()))
    else:
        open_rows = [(rid, row) for rid, row in rows.items() if rid not in cov]
        print("%d requirements: %d covered by tests, %d waived, %d with no test. Below: the %d not covered by a test. "
              "`trace.py report --all` prints all %d rows (%d KB): redirect it to a file for a PR description."
              % (len(reqs), len(cov.keys() & reqs.keys()), sum(1 for r in reqs if r in waived and r not in cov),
                 len(missing), len(open_rows), len(rows), round(size / 1024)))
        if open_rows:
            print(header)
            used = 0
            for index, (rid, row) in enumerate(open_rows):
                if used + len(row) > BUDGET - 600:
                    rest = [r for r, _ in open_rows[index:]]
                    print("and %d more not covered: %s" % (len(rest), ", ".join(rest)))
                    break
                print(row)
                used += len(row) + 1
    accepted = accepted_changes(root)
    if accepted:
        print("\nAcceptance tests changed after they were locked, as agreed with the user (%s):" % TRACE_FILE)
        print("\n".join(accepted))
    values = section_lines(root, ACCEPTED_VALUES)
    if values:
        print("\nSpec texts, routes and files the build does not contain, accepted with a reason (%s):" % TRACE_FILE)
        print("\n".join(values))
    tried = section_lines(root, TRIED)
    if tried:
        print("\nFixes tried that did not work; do not try them again (%s, %s):" % (TRACE_FILE, TRIED.lstrip("# ")))
        print("\n".join(tried))
    acc = source_accounting(root)
    if acc:
        print("\n" + source_summary(acc) + ". Left out by a decision (%s):" % SOURCE_MAP)
        left = ["- \"%s\"%s -> %s" % (first, " .. \"%s\"" % last if last else "", target)
                for _, first, last, target in read_source_map(root) if MAP_DECISION.match(target)
                and not re.match(r"(?i)not a", target)]
        print(joined([(i, row) for i, row in enumerate(left)], budget(a, REVIEW_BUDGET),
                     lambda rest: "%d more in %s" % (len(rest), SOURCE_MAP)).replace("; - ", "\n- ") if left else "none")
    return 1 if missing else 0


def gate_problems(root, prd, ref=None):
    analysis = analyse(root, prd)
    spec, reqs, cov, waived, missing, unknown = analysis
    if not reqs:
        return []
    problems = []
    later = not_started(root, spec, cov, waived)
    waiting = backlog(root, spec, cov, waived, later)
    missing = [r for r in missing if r not in later and r not in waiting]
    if missing and spec.openspec and spec.match == "id":
        problems.append("Requirements without a test that names them: %s. Write a test for each through the public "
                        "entry point and put the requirement's ID in the test name %s, or, if the user agreed to leave "
                        "one out, write `- <requirement>: deferred, <why>` in docs/trace.md."
                        % (", ".join(missing), naming_hint(spec, missing)))
    elif missing and spec.openspec:
        problems.append("Requirements without a test that names them: %s. Write a test for each through the public "
                        "entry point and put the requirement's name in the test's name or title (for example %s; a "
                        "comment or a string elsewhere in the file does not count), or, if the user agreed to leave "
                        "one out, write `- <requirement>: deferred, <why>` in docs/trace.md."
                        % (", ".join(missing), "test_" + "_".join(WORD.findall(spec.blocks[missing[0]][0])).lower()))
    elif missing:
        problems.append("Requirements without a test that names them: %s. Write a test for each through the public "
                        "entry point (put the ID in the test name), or, if the user agreed to leave one out, write "
                        "`- <ID>: deferred, <why>` in docs/trace.md." % ", ".join(missing))
    stale = openspec_stale(spec, cov, waived)
    stale_note = ("These requirements are modified by a change, and no test file that names them changed since the "
                  "change began: %s. A test of the old behaviour can still pass: change the test to the new scenario "
                  "(`trace.py show \"<requirement>\"`), see it fail, then change the code." % describe_stale(stale)
                  ) if stale else None
    if stale_note and stale_block():
        problems.append(stale_note)
    gaps = example_gaps(root, spec, reqs, cov)
    example_note = ("Tests that name these requirements do not use the values the %s gives for them: %s. Re-read each "
                    "of these requirements and test exactly its example (same input, same expected output or message); "
                    "fix the code if it differs." % ("spec" if spec.openspec else "PRD", joined(
                        [(r, "%s: %s" % (r, ", ".join("`%s`" % v for v in vals))) for r, vals in gaps.items()],
                        REVIEW_BUDGET, lambda rest: "%d more: %s (`trace.py check --all` prints their values)"
                                                    % (len(rest), ", ".join(rest))))) if gaps else None
    if example_note and examples_block():
        problems.append(example_note)
    open_text = text_gap_state(root, prd, ref, analysis)[0]
    text_note = ("The build does not contain these texts, routes or files that the spec quotes for a requirement a test "
                 "names: %s. %s" % (describe_gaps(open_text, GAPS_BUDGET), TEXT_GAP_HELP)) if open_text else None
    if text_note and build_text_mode() == "block":
        problems.append(text_note)
    sha, losses = locked_test_losses(root)
    if losses:
        problems.append("These acceptance tests lost lines since they were agreed (docs/trace.lock %s): %s. Restore "
                        "them and change the code instead. If the PRD itself changed, say which requirement changed "
                        "in your reply." % (sha[:12], ", ".join(losses)))
    moves = unrecorded_lock_moves(root)
    if moves:
        problems.append("docs/trace.lock was moved past acceptance tests that lost lines, and %s does not record that "
                        "the user agreed: %s. If the user agreed, run `trace.py lock --accept \"<ID>: <what was "
                        "agreed>\"`; if not, restore the tests and the lock." % (TRACE_FILE, describe_moves(moves)))
    command = test_command(root)
    if not command:
        problems.append("No test command is written down. Add `Test command: <command>` to README.md.")
    else:
        before = worktree_state(root)
        passed, tail = run_tests(root, command, gate_budget())
        if not passed:
            problems.append("The test command fails: `%s`\n%s" % (command, tail))
        touched = changed_by_run(before, worktree_state(root))
        if touched:
            problems.append(TESTS_CHANGED % short_names(touched))
    docs = docs_problems(root)
    if docs:
        problems.append("The docs do not match the software (release-docs/docs_check.py):\n" + "\n".join(docs[:15]))
    if problems and example_note and not examples_block():
        problems.append("While you are at it: " + example_note)
    if problems and text_note and build_text_mode() != "block":
        problems.append("While you are at it: " + text_note)
    if problems and stale_note and not stale_block():
        problems.append("While you are at it: " + stale_note)
    dated = out_of_date_ids(root, spec) if problems else None
    if dated:
        problems.append("While you are at it: these IDs in the code are out of date: %s. %s" % (
            describe_dated(dated, REVIEW_BUDGET), CODE_ID_HELP))
    return problems


def docs_problems(root):
    """docs_check.py of the release-docs skill, when the project has it and has docs."""
    script = pathlib.Path(__file__).resolve().parent.parent / "release-docs" / "docs_check.py"
    if not script.exists():
        return []
    import importlib.util
    spec = importlib.util.spec_from_file_location("docs_check", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    files = module.doc_files(root, None)
    return module.check(root, files)[0] if files else []


def examples_block():
    """TRACE_EXAMPLES=block makes a PRD value missing from the tests stop the agent; the default only reports it.
    On the ledger PRD this flagged all 26 runs whose tests named the IDs, 24 of which passed the hidden suite."""
    return os.environ.get("TRACE_EXAMPLES", "warn").lower() == "block"


def stale_block():
    """TRACE_OPENSPEC_STALE=block makes a modified requirement whose tests did not change stop the agent. Not measured,
    so the default only reports it."""
    return os.environ.get("TRACE_OPENSPEC_STALE", "warn").lower() == "block"


def changed_since(root, folder):
    """The files changed or added since an OpenSpec change began: since the commit before the one that added its folder,
    or since HEAD while the folder is not committed. None outside git, or for a folder in another repository."""
    if git(root, "rev-parse", "--show-toplevel") is None:
        return None
    try:
        rel = folder.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None
    added = (git(root, "log", "--no-renames", "--diff-filter=A", "--format=%H", "--", rel) or "").split()
    if added:
        base = added[-1] + "^" if git(root, "rev-parse", "--verify", "-q", added[-1] + "^") else EMPTY_TREE
    else:
        base = "HEAD" if git(root, "rev-parse", "--verify", "-q", "HEAD") else EMPTY_TREE
    quiet = ("-c", "core.quotepath=off")
    changed = git(root, *quiet, "diff", "--name-only", "--relative", base)
    others = git(root, *quiet, "ls-files", "--others", "--exclude-standard")
    if changed is None or others is None:
        return None
    return set(changed.splitlines()) | set(others.splitlines())


def openspec_stale(spec, cov, waived):
    """{requirement: its test files} for each requirement a change in progress modifies whose test files all stayed as
    they were since the change began: a test of the old behaviour still passes. {} without OpenSpec; None without git."""
    if not spec.openspec:
        return {}
    out, since = collections.OrderedDict(), {}
    for rid, ops in spec.openspec["ops"].items():
        if "MODIFIED" not in ops or rid not in cov or rid in waived:
            continue
        change = spec.openspec["change_of"][rid]
        if change not in since:
            since[change] = changed_since(spec.root, spec.openspec["folder"] / "changes" / change)
        if since[change] is None:
            return None
        files = sorted({where.rsplit(":", 1)[0] for where in cov[rid]})
        if not any(f in since[change] for f in files):
            out[rid] = files
    return out


def describe_stale(stale):
    return "; ".join("%s (%s)" % (rid, short_names(files, 3)) for rid, files in stale.items())


EDIT_TOOL = re.compile(r'"(?:toolName|tool_name|name)"\s*:\s*"(?:edit|create|apply_patch|create_file|replace_string_in_file|'
                       r'multi_replace_string_in_file|insert_edit_into_file|edit_notebook_file|write_file|str_replace\w*)"')
EDIT_TOOLS = {"edit", "create", "apply_patch", "create_file", "replace_string_in_file", "multi_replace_string_in_file",
              "insert_edit_into_file", "edit_notebook_file", "write_file"}
TOOL_NAME_KEYS = ("toolName", "tool_name", "name")
TOOL_ARG_KEYS = ("arguments", "args", "toolArgs", "tool_input", "input", "parameters")
EDIT_PATH_KEYS = ("path", "filePath", "file_path", "filename", "notebook_path", "target_file")
PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+?)\s*$|^\*\*\* Move to: (.+?)\s*$", re.M)
CLI_EVENTS = {"session.start", "user.message", "assistant.message", "tool.execution_start", "tool.execution_complete"}


def edit_paths(args):
    """The files one edit tool call writes, from its arguments (an object, its JSON text, or an apply_patch text);
    [None] when they cannot be told."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return [a or b for a, b in PATCH_FILE.findall(args)] or [None]
    if not isinstance(args, dict):
        return [None]
    found = [args[k] for k in EDIT_PATH_KEYS if isinstance(args.get(k), str)]
    if isinstance(args.get("replacements"), list):  # multi_replace_string_in_file
        for item in args["replacements"]:
            found += edit_paths(item)
    for k in ("input", "patch"):
        if isinstance(args.get(k), str):
            found += [a or b for a, b in PATCH_FILE.findall(args[k])]
    return found or [None]


def transcript_edits(text):
    """The files that the edit tool calls of a session transcript name ([None] for a call whose files cannot be told),
    or None when the transcript is in no form known here, so that any edit tool it mentions counts (EDIT_TOOL). A call
    is an object that names a tool and carries its arguments: in Copilot CLI's events.jsonl, tool.execution_start, an
    assistant message's toolRequests and a hook's input. A list of tool names alone is not a call: the tools that a
    usage checkpoint lists made every Copilot CLI session look like an edit."""
    found, known = [], False

    def walk(node):
        nonlocal known
        if isinstance(node, dict):
            name = next((node[k] for k in TOOL_NAME_KEYS if isinstance(node.get(k), str)), None)
            key = next((k for k in TOOL_ARG_KEYS if k in node), None)
            if name and key:
                known = True
                if name in EDIT_TOOLS or name.startswith("str_replace"):
                    found.extend(edit_paths(node[key]))
            for value in node.values():
                if isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") in CLI_EVENTS:
            known = True
        walk(event)
    return found if known else None


def in_tree(top, path):
    """Whether a file an edit names lies in the repository (a relative path does). An edit elsewhere, such as the
    session's own plan file, changes nothing the gate checks."""
    p = pathlib.Path(path)
    if not p.is_absolute():
        return True
    try:
        p.resolve().relative_to(top.resolve())
    except (ValueError, OSError, RuntimeError):
        return False
    return True


def session_changed_code(root, payload):
    """Only a session that changed a file other than Markdown is held to the PRD: asking about the PRD, writing it or
    adding stories to it must not trigger a build. Signs of change: an edit tool call in the session transcript on a
    file of the repository that is not Markdown (or on a file that cannot be told), or uncommitted files that are not
    Markdown."""
    transcript = payload.get("transcriptPath") or payload.get("transcript_path")
    if transcript and os.path.exists(transcript):
        try:
            text = pathlib.Path(transcript).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        edits = transcript_edits(text)
        if edits is None:
            if EDIT_TOOL.search(text):
                return True
        elif edits:
            top = pathlib.Path((git(root, "rev-parse", "--show-toplevel") or "").strip() or root)
            if any(p is None or (in_tree(top, p) and not p.lower().endswith(".md")) for p in edits):
                return True
    status = git(root, "status", "--porcelain")
    if status is None:
        return not transcript
    return any(not row[3:].strip('"').lower().endswith(".md") for row in status.splitlines())


def private_folder(name):
    """A folder in the temp folder for this user's hook state, or None. On Linux and macOS the temp folder is shared,
    so the name carries the user id, and a folder someone else made there first (or a link) is not used."""
    if os.name == "nt":
        folder = pathlib.Path(tempfile.gettempdir()) / name
        folder.mkdir(exist_ok=True)
        return folder
    folder = pathlib.Path(tempfile.gettempdir()) / ("%s-%d" % (name, os.getuid()))
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        pass
    info = os.lstat(folder)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return None
    return folder


def write_private(path, text):
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(str(path), flags, 0o600), "w", encoding="utf-8") as handle:
        handle.write(text)


def gate_counter(payload):
    """The file that counts this session's blocks, in a folder only this user can write, or None."""
    session = str(payload.get("sessionId") or payload.get("session_id") or "default")
    folder = private_folder("copilot-trace-gate")
    return folder / ("trace-gate-%s" % hashlib.sha256(session.encode()).hexdigest()[:16]) if folder else None


GENERIC_REVIEW = (
    "Before you finish, check the work against the user's request.\n"
    "1. List each thing the request asks for, with the details it states: names, formats, limits, cases and steps.\n"
    "2. For each item, run something that shows it works (a test, a command or the program itself) and read the "
    "output. Reading the code is not enough.\n"
    "3. Fix what does not work. Do not add anything the request did not ask for.\n"
    "Then reply. Start with the status: done, or not done with what is missing and why.")


def generic_review(payload):
    """No PRD with requirement IDs: one verification pass per session that changed files, only with TRACE_GENERIC=1.
    Off by default: sent to failing builds in the author's runs it fixed 1 of 57, a turn cost about half a build, and
    naming the failing tests fixed 11 of 24. The text stays as it was when it was measured."""
    if os.environ.get("TRACE_GENERIC", "0") != "1":
        return 0
    counter = gate_counter(payload)
    if counter is None:
        return 0
    marker = counter.with_name(counter.name + "-generic")
    if marker.exists():
        return 0
    write_private(marker, "1")
    print(json.dumps({"decision": "block", "reason": GENERIC_REVIEW,
                      "hookSpecificOutput": {"hookEventName": "Stop", "decision": "block", "reason": GENERIC_REVIEW}}))
    return 0


# The second block ends with this. Each block is one fixing turn with the failing output in it; after two such turns a
# third Luna turn fixed 4 of 18 builds and a fourth 1 of 14. One turn on Claude Sonnet 5.5 in the same session
# fixed 11 of 16 such states where a third Luna turn fixed 4, at a median 42 credits against 2.7. A third check
# before that step fixed 10 of the 16 (Luna's third turn, then Sonnet's on what it left), so the default stays 2.
LAST_CHECK = (
    "\nThis is the last automatic check. Fix what you can now. If anything is still open, the first line of your reply "
    "must say it is NOT done (in the user's language) and list each open requirement ID "
    "with the reason. Do not call the work complete. End the reply with the next step for the user, one line per open "
    "ID: when it needs something only the user has (a fact, a decision, access, a password), the one question or the "
    "exact command; when its tests still fail after these checks, the message to send on a stronger model (a premium "
    "one in the model picker) for one turn, naming the ID, each failing test and the first line of its error, and "
    "that the chat goes back to its own model after that turn; otherwise what is left to do.")


def read_stdin():
    """The event as Copilot writes it, UTF-8: Python on Windows reads a pipe in the system code page (cp1252 here),
    which turned a project folder with a non-ASCII letter into one that does not exist, and the gate let it stop."""
    raw = getattr(sys.stdin, "buffer", None)
    return raw.read().decode("utf-8", "replace") if raw is not None else sys.stdin.read()


def cmd_gate(a, root):
    """agentStop hook: stdout is the hook decision. Each block makes the agent take one more turn (more credits), so
    it blocks at most TRACE_GATE_MAX times in a row, and the last block asks for an honest NOT DONE report."""
    try:
        payload = json.loads(read_stdin())
    except ValueError:
        payload = {}
    if not isinstance(payload, dict) or not payload:
        return 0
    # agentStop also fires when a subagent finishes, with the subagent's own sessionId; only the main agent's stop ends
    # the user's turn (seen on 22 Oct 2026)
    if payload.get("agentId") or payload.get("parentAgentId"):
        return 0
    if payload.get("cwd"):
        root = pathlib.Path(payload["cwd"])
    counter = gate_counter(payload)
    if counter is None:  # no folder of this user's own to count blocks in: without a count it could block forever
        return 0
    changed = session_changed_code(root, payload)
    if changed and not load_spec(root, a.prd).reqs:
        return generic_review(payload)
    problems = gate_problems(root, a.prd, a.ref) if changed else []
    if not problems:
        counter.unlink(missing_ok=True)
        return 0
    blocks = int(counter.read_text()) if counter.exists() and counter.read_text().strip().isdigit() else 0
    limit = int(os.environ.get("TRACE_GATE_MAX", "2"))
    if blocks >= limit:
        counter.unlink(missing_ok=True)
        return 0
    write_private(counter, str(blocks + 1))
    reason = "The work is not done yet.\n- " + "\n- ".join(problems)
    if blocks + 1 >= limit:
        reason += LAST_CHECK
    print(json.dumps({"decision": "block", "reason": reason,
                      "hookSpecificOutput": {"hookEventName": "Stop", "decision": "block", "reason": reason}}))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["init", "show", "lint", "plan", "lock", "check", "accept", "report", "gate",
                                        "source"])
    ap.add_argument("args", nargs="*", help="show: requirement IDs; accept: the ID and the reason; source: the source "
                    "documents (default: the Markdown files in docs/source/)")
    ap.add_argument("--root", default=".")
    ap.add_argument("--prd", action="append")
    ap.add_argument("--ref", action="append", help="a design or architecture document the PRD points at (repeatable)")
    ap.add_argument("--value", action="append", help="accept: only the spec text that holds this text (repeatable)")
    ap.add_argument("--run", action="store_true", help="check: also run the test command")
    ap.add_argument("--strict", action="store_true", help="lint: exit 1 while a requirement has no checkable example or "
                    "vague words with no number, or the out-of-scope section is missing")
    ap.add_argument("--all", action="store_true", help="check, report, init, show: print every item; by default a long "
                    "list is cut near 6,000 characters and ends with the IDs it left out")
    ap.add_argument("--accept", metavar="REASON", help="lock: move the lock past locked tests that lost lines because "
                    "the user agreed; name the requirement (\"FR-20: ...\"); recorded in docs/trace.md")
    ap.add_argument("--json", action="store_true", help="check: print the result as one JSON object (the "
                    "requirement-trace report 0.1.0) with every item; the exit code is the same")
    a = ap.parse_intermixed_args()  # an option before the IDs or reasons works on Python 3.8 to 3.11 too
    if a.json and a.command != "check":
        ap.error("--json works with check only")
    root = pathlib.Path(a.root).resolve()
    commands = {"init": cmd_init, "show": cmd_show, "lint": cmd_lint, "plan": cmd_plan, "lock": cmd_lock,
                "check": cmd_check, "accept": cmd_accept, "report": cmd_report, "gate": cmd_gate, "source": cmd_source}
    return commands[a.command](a, root)


if __name__ == "__main__":
    sys.exit(main())
