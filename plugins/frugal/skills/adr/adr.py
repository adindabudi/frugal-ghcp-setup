#!/usr/bin/env python3
"""Architecture decision records (ADRs) in docs/adr/: write, list and check them, with no model call.

    adr.py new "Store data in SQLite"   write docs/adr/NNNN-store-data-in-sqlite.md from the template (next number,
                                        also when several run at once)
    adr.py list                         one line per ADR: number, status, title, requirement IDs
    adr.py check                        exit 1 while an ADR lacks a field or a section, keeps template text, has
                                        fewer than two options or an option without its undo cost, has an unknown
                                        status, names a requirement ID the PRD does not have, or reuses a number

An ADR records a choice that is expensive to undo: the language or framework, how data is stored, authentication,
hosting, an external service, a public API. Its format:

    # 0001. Store data in SQLite
    Status: proposed | accepted | rejected | deprecated | superseded by 0003
    Date: 2026-11-09
    Requirements: FR-3, NFR-2              IDs from the PRD, or none
    ## Context
    ## Options                             at least two, each with "Undo cost:"
    ## Decision
    ## Consequences
    ## Confirmation                        how a test or a script shows the build follows it

Options: --root DIR (default .), --prd FILE (repeatable; default: the first of docs/PRD.md, PRD.md, docs/prd.md,
docs/FSD.md, FSD.md, docs/requirements.md, docs/spec.md, or the first *.md in docs/ whose name has PRD, FSD, SRS,
spec or requirement). The sections are a shortened MADR 4 (MIT or CC0 1.0). Python 3.8 or newer, standard library only.
"""
import argparse
import contextlib
import datetime
import os
import pathlib
import re
import sys
import time
import unicodedata

ADR_DIR = "docs/adr"
FILE_NAME = re.compile(r"^(\d{4})-.+\.md$")
TITLE = re.compile(r"^#\s+(\d{4})\.\s+(\S.*?)\s*$")
FIELDS = {"status": "status", "date": "date", "requirements": "requirements"}
FIELD = re.compile(r"^\s*[*_]*(%s)[*_]*\s*:\s*(.*?)\s*$" % "|".join(FIELDS), re.I)
STATUS = re.compile(r"^(proposed|accepted|rejected|deprecated|superseded by (\d{4}))$", re.I)
SECTIONS = (("context", ("context",)),
            ("options", ("options", "considered options")),
            ("decision", ("decision", "decision outcome")),
            ("consequences", ("consequences",)),
            ("confirmation", ("confirmation",)))
UNDO = re.compile(r"undo cost", re.I)
ITEM = re.compile(r"^ ?(?:\d+[.)]|[-*+])\s+\S")
NONE = re.compile(r"^(none|-|n/a)\.?$", re.I)
FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")
BLOCK_START = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|#{1,6}\s|\|)")  # a list item, a heading or a table row
# any ID-like token of the PRD; an ADR's `Requirements:` line is read strictly (capitals, no space), so that
# "IPv4" or "a limit of 2" next to the IDs is not taken for one
PRD_ID = re.compile(r"(?<![\w-])([A-Za-z]{1,8}(?:[-_][A-Za-z]{1,8})?)[-_ ]?0*(\d{1,4}(?:[._]\d{1,3})*)(?!\w)")
ID = re.compile(r"(?<![\w-])([A-Z]{1,8}(?:[-_][A-Z]{1,8})?)[-_]?0*(\d{1,4}(?:[._]\d{1,3})*)(?!\w)")
PRD_CANDIDATES = ("docs/PRD.md", "PRD.md", "docs/prd.md", "docs/FSD.md", "FSD.md", "docs/requirements.md", "docs/spec.md")
PRD_NAME = re.compile(r"(prd|fsd|srs|spec|requirement)", re.I)

TEMPLATE = """# {number}. {title}

Status: proposed
Date: {date}
Requirements: <IDs from the PRD this decision serves, such as FR-3, NFR-2, or none>

## Context

<What forces this decision, with the requirement IDs, in a few lines.>

## Options

1. <Option>. Undo cost: <what changing it later would take>.
2. <Option>. Undo cost: <what changing it later would take>.

## Decision

<The option chosen and why, in one paragraph.>

## Consequences

<What gets easier, what gets harder, what the build must now do.>

## Confirmation

<How a test or a script shows the build follows this decision.>
"""
PLACEHOLDERS = list(dict.fromkeys(re.findall(r"<[^<>\n]+>", TEMPLATE)))


def canonical_status(status):
    """The status as `list` prints it: in lower case, so a build reads `accepted` however the ADR capitalized it."""
    match = STATUS.match((status or "").strip())
    if not match:
        return (status or "no status").lower()
    return match.group(1).lower()


def canon(prefix, number):
    return "%s-%s" % (prefix.upper().replace("_", "-"), ".".join(str(int(p)) for p in re.split(r"[._]", number)))


def adr_files(root):
    folder = root / ADR_DIR
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and FILE_NAME.match(p.name))


def find_prds(root, explicit):
    if explicit:
        return [pathlib.Path(p) if os.path.isabs(p) else root / p for p in explicit]
    for name in PRD_CANDIDATES:
        if (root / name).is_file():
            return [root / name]
    docs = root / "docs"
    if docs.is_dir():
        for path in sorted(docs.glob("*.md")):
            if PRD_NAME.search(path.name):
                return [path]
    return []


def prd_ids(prds):
    ids = set()
    for prd in prds:
        if prd.is_file():
            ids.update(canon(p, n) for p, n in PRD_ID.findall(prd.read_text(encoding="utf-8", errors="replace")))
    return ids


def named_ids(reqs):
    """The requirement IDs an ADR's `Requirements:` value names (none while it still holds the template text)."""
    if any(p in reqs for p in PLACEHOLDERS):
        return []
    return list(dict.fromkeys(canon(p, n) for p, n in ID.findall(reqs)))


def fence_opener(line):
    """The FENCE match of a line that can open fenced code, else None (a backtick fence with a backtick after it)."""
    m = FENCE.match(line.expandtabs(4))
    return None if not m or m.group(2)[0] == "`" and "`" in m.group(3) else m


def fence_blocks(lines):
    """(mask, problem) for fence_mask, as trace.py finds them: problem is (line number, where) of a code block that was
    not closed (still open at the end, or open where a fence with a language starts), else None."""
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
    """For each line, whether it is fenced code or one of its fences, where Markdown structure is only text (a YAML
    list, `## ` in an example), as trace.py reads it: a fence in a list item ends where the item does, and in a file
    with a code block that is not closed no line is fenced, so a missing fence cannot hide a section."""
    mask, problem = fence_blocks(lines)
    return [False] * len(lines) if problem else mask


def parse(path):
    """{"number", "title", "status", "date", "requirements", "sections": {key: [lines]}} of one ADR file."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    adr = {"number": None, "title": None, "fields": {}, "sections": {}}
    current = None
    for line, fenced in zip(lines, fence_mask(lines)):
        heading = None if fenced else re.match(r"^##\s+(.+?)\s*$", line)
        if heading:
            name = heading.group(1).strip("*_ ").lower()
            current = next((key for key, names in SECTIONS if name in names), "other:" + name)
            adr["sections"].setdefault(current, [])
            continue
        if current is None:
            if fenced:
                continue
            title = TITLE.match(line)
            if title and adr["number"] is None:
                adr["number"], adr["title"] = title.group(1), title.group(2)
                continue
            field = FIELD.match(line)
            if field:
                adr["fields"].setdefault(FIELDS[field.group(1).lower()], field.group(2))
                continue
        else:
            adr["sections"][current].append(line)
    return adr


def options_of(lines):
    """The option blocks of an Options section: one per ### heading, else one per top-level list item, outside fenced
    code."""
    fenced = fence_mask(lines)
    starts = [i for i, line in enumerate(lines) if not fenced[i] and line.startswith("### ")]
    if not starts:
        starts = [i for i, line in enumerate(lines) if not fenced[i] and ITEM.match(line)]
    return ["\n".join(lines[s:e]) for s, e in zip(starts, starts[1:] + [len(lines)])]


def problems_of(path, adr, numbers, ids, have_prd):
    out = []
    number = FILE_NAME.match(path.name).group(1)
    if adr["number"] is None:
        out.append("first line is not `# %s. <title>`" % number)
    elif adr["number"] != number:
        out.append("title number %s differs from the file name (%s)" % (adr["number"], number))
    text = path.read_text(encoding="utf-8", errors="replace")
    unclosed = fence_blocks(text.splitlines())[1]
    if unclosed:
        out.append("code block not closed: line %d, %s. Close it with its fence on a line of its own; until then, the "
                   "file's code blocks are read as Markdown." % unclosed)
    left = [p if len(p) <= 40 else p[:37] + "...>" for p in PLACEHOLDERS if p in text]
    if left:
        out.append("template text left: %s" % ", ".join(left))
    status = adr["fields"].get("status")
    match = STATUS.match(status or "")
    if not status:
        out.append("no `Status:` line")
    elif not match:
        out.append("status %r is not proposed, accepted, rejected, deprecated or superseded by NNNN" % status)
    elif match.group(2) and (match.group(2) == number or match.group(2) not in numbers):
        out.append("superseded by %s, which is not another ADR in %s" % (match.group(2), ADR_DIR))
    date = adr["fields"].get("date")
    try:
        datetime.datetime.strptime(date or "", "%Y-%m-%d")
    except ValueError:
        out.append("no `Date: YYYY-MM-DD` line" if not date else "date %r is not YYYY-MM-DD" % date)
    reqs = adr["fields"].get("requirements")
    if reqs is None:
        out.append("no `Requirements:` line (the PRD IDs it serves, or none)")
    elif not any(p in reqs for p in PLACEHOLDERS) and not NONE.match(reqs):
        named = named_ids(reqs)
        if not named:
            out.append("`Requirements:` names no ID; write the PRD IDs it serves, or none")
        elif have_prd:
            unknown = [r for r in named if r not in ids]
            if unknown:
                out.append("requirement IDs not in the PRD: %s" % ", ".join(unknown))
    sections = adr["sections"]
    for key, names in SECTIONS:
        if key not in sections:
            out.append("no `## %s` section" % names[0].capitalize())
        elif not "".join(sections[key]).strip():
            out.append("`## %s` is empty" % names[0].capitalize())
    options = options_of(sections.get("options", []))
    if "options" in sections and len(options) < 2:
        out.append("%d option%s; list at least two, the one chosen included" % (len(options), "" if len(options) == 1 else "s"))
    no_undo = [str(i + 1) for i, block in enumerate(options) if not UNDO.search(block)]
    if no_undo:
        out.append("option %s without `Undo cost:`" % ", ".join(no_undo))
    return out


@contextlib.contextmanager
def numbering_lock(folder):
    """One `new` at a time picks the next number: an agent often runs several in one request, and then two took the
    same number (14 of 40 runs of three at once)."""
    lock = folder / ".adr-new.lock"
    deadline = time.time() + 30
    while True:
        try:
            os.close(os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            try:
                if abs(time.time() - lock.stat().st_mtime) > 10:  # left by a run that was killed
                    lock.unlink()
            except OSError:
                pass
        except PermissionError:  # Windows, while another run is deleting the lock
            if os.name != "nt" or time.time() > deadline:
                raise
        time.sleep(0.02)
    try:
        yield
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def cmd_new(a, root):
    title = " ".join(a.args).strip()
    if not title:
        print('adr.py new needs a title: adr.py new "Store data in SQLite"')
        return 2
    slug = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")[:50].strip("-") or "decision"
    folder = root / ADR_DIR
    folder.mkdir(parents=True, exist_ok=True)
    with numbering_lock(folder):
        files = adr_files(root)
        number = "%04d" % (max([int(FILE_NAME.match(p.name).group(1)) for p in files] or [0]) + 1)
        path = folder / ("%s-%s.md" % (number, slug))
        with open(path, "x", encoding="utf-8", newline="\n") as handle:
            handle.write(TEMPLATE.format(number=number, title=title, date=datetime.date.today().isoformat()))
    print("wrote %s. Replace every <...>: Status (proposed, accepted, rejected, deprecated or superseded by NNNN), "
          "Requirements (PRD IDs or none), the five sections not empty, at least two options each with `Undo cost:`. "
          "Then run adr.py check." % path.relative_to(root).as_posix())
    return 0


def cmd_list(a, root):
    files = adr_files(root)
    if not files:
        print("no ADRs in %s" % ADR_DIR)
        return 0
    print("%d ADRs in %s; build on the accepted ones:" % (len(files), ADR_DIR))
    for path in files:
        adr = parse(path)
        named = ", ".join(named_ids(adr["fields"].get("requirements") or ""))
        print("%s %-10s %s%s" % (FILE_NAME.match(path.name).group(1), canonical_status(adr["fields"].get("status")),
                                 adr["title"] or path.name, " (%s)" % named if named else ""))
    return 0


def cmd_check(a, root):
    files = adr_files(root)
    if not files:
        print("no ADRs in %s: nothing to check" % ADR_DIR)
        return 0
    prds = [p for p in find_prds(root, a.prd) if p.is_file()]
    ids = prd_ids(prds)
    numbers = [FILE_NAME.match(p.name).group(1) for p in files]
    count = 0
    for path in files:
        number = FILE_NAME.match(path.name).group(1)
        found = problems_of(path, parse(path), set(numbers), ids, bool(prds))
        if numbers.count(number) > 1:
            found.append("number %s is used by %d files" % (number, numbers.count(number)))
        for problem in found:
            print("%s: %s" % (path.relative_to(root).as_posix(), problem))
        count += len(found)
    note = "" if prds else "; no PRD found, so requirement IDs were not checked"
    print("adr check: %d ADRs, %s%s" % (len(files), "%d problems" % count if count else "clean", note))
    return 1 if count else 0


def main():
    for stream in (sys.stdout, sys.stderr):
        try:  # a title or a status in any language must not crash a cp1252 console or pipe
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["new", "list", "check"])
    ap.add_argument("args", nargs="*", help="new: the title")
    ap.add_argument("--root", default=".")
    ap.add_argument("--prd", action="append")
    a = ap.parse_intermixed_args()  # an option before the title works on Python 3.8 to 3.11 too
    root = pathlib.Path(a.root).resolve()
    return {"new": cmd_new, "list": cmd_list, "check": cmd_check}[a.command](a, root)


if __name__ == "__main__":
    sys.exit(main())
