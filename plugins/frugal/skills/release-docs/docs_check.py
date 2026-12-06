#!/usr/bin/env python3
"""Check that the docs still match the software, in any language, without a model.

    docs_check.py [--root DIR] [FILE ...]

Default files: README.md and every *.md under docs/, except the PRD/FSD, templates, docs/trace.md and the source
documents in docs/source/ (written by someone else, so their console blocks are never run).

1. Every relative link and image path points to a file that exists.
2. Every ```console block is run: a line starting with `$ ` is a command (bash, from the project root), the lines after
   it are its expected output. Lines are compared after trimming trailing spaces; a line `...` matches any number of
   lines. A command with no output lines below it only has to succeed. Put only safe, repeatable commands in console
   blocks; use ```bash for commands the reader runs but the check must not.

Exit 1 with one line per problem. DOCS_CHECK_TIMEOUT sets the seconds per command (default 60).
"""
import argparse
import os
import pathlib
import re
import shutil
import subprocess
import sys

SKIP = re.compile(r"(^|/)(prd|fsd|srs|spec|requirements?)[^/]*\.md$|(^|/)templates/|(^|/)trace\.md$|^docs/source/",
                  re.I)
LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})\s*([\w+-]*)(.*)$")


def doc_files(root, explicit):
    if explicit:
        return [pathlib.Path(p) if os.path.isabs(p) else root / p for p in explicit]
    files = [root / "README.md"] if (root / "README.md").exists() else []
    docs = root / "docs"
    if docs.is_dir():
        files += sorted(p for p in docs.rglob("*.md") if not SKIP.search(p.relative_to(root).as_posix()))
    return files


def blocks(lines):
    """(start line, info, body lines) for each fenced block."""
    out, i = [], 0
    while i < len(lines):
        m = FENCE.match(lines[i])
        if not m:
            i += 1
            continue
        fence, info, start, body = m.group(2), m.group(3).lower(), i + 1, []
        i += 1
        while i < len(lines) and not lines[i].strip().startswith(fence[0] * len(fence)):
            body.append(lines[i])
            i += 1
        out.append((start, info, body))
        i += 1
    return out


def link_problems(path, root, lines):
    problems, in_code = [], False
    for number, line in enumerate(lines, 1):
        if FENCE.match(line):
            in_code = not in_code
            continue
        if in_code:
            continue
        for target in LINK.findall(re.sub(r"`[^`]*`", "", line)):
            if re.match(r"^([a-z][a-z0-9+.-]*:|#|//)", target, re.I):
                continue
            file_part = target.split("#", 1)[0].split("?", 1)[0]
            if not file_part:
                continue
            base = root if file_part.startswith("/") else path.parent
            if not (base / file_part.lstrip("/")).exists():
                problems.append("%s:%d: link to a missing file: %s" % (path.relative_to(root), number, target))
    return problems


def matches(expected, actual):
    if not expected:
        return True
    if expected[0] == "...":
        rest = expected[1:]
        return any(matches(rest, actual[i:]) for i in range(len(actual) + 1))
    return bool(actual) and expected[0] == actual[0] and matches(expected[1:], actual[1:])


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


def console_bash():
    """The bash that runs the console examples, or None. On Windows the bash.exe in the Windows folder (and the one in
    WindowsApps) only starts WSL, which would run an example in Linux instead of on this machine; Git Bash runs it
    here."""
    if os.name != "nt":
        return find_program("bash")
    windows = os.path.normcase(os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows")
    folders = [f.strip().strip('"') for f in os.environ.get("PATH", "").split(os.pathsep)]
    candidates = [os.path.join(f, "bash.exe") for f in folders if f and os.path.isabs(f)]
    candidates.append(os.path.join(os.environ.get("ProgramFiles") or r"C:\Program Files", "Git", "bin", "bash.exe"))
    for path in candidates:
        low = os.path.normcase(path)
        if os.path.isfile(path) and not low.startswith(windows) and "windowsapps" not in low:
            return path
    return None


def run_console(path, root, start, body):
    problems, timeout = [], int(os.environ.get("DOCS_CHECK_TIMEOUT", "60"))
    steps, current = [], None
    for line in body:
        if line.startswith("$ "):
            current = [line[2:].strip(), []]
            steps.append(current)
        elif current is not None:
            current[1].append(line.rstrip())
    for command, expected in steps:
        while expected and not expected[-1]:
            expected.pop()
        try:
            bash = console_bash()
            if not bash:
                raise OSError("bash is not on PATH" if os.name != "nt" else
                              "no Git Bash here (Git for Windows); the bash.exe of the Windows folder only starts WSL")
            p = subprocess.run([bash, "-c", command], cwd=str(root), capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            problems.append("%s:%d: `%s` did not finish in %d s" % (path.relative_to(root), start, command, timeout))
            continue
        except OSError as error:
            problems.append("%s:%d: cannot run `%s`: %s" % (path.relative_to(root), start, command, error))
            continue
        actual = [l.rstrip() for l in (p.stdout + p.stderr).rstrip().splitlines()]
        if expected and not matches(expected, actual):
            shown = "\n    ".join(actual[:12]) or "(no output)"
            problems.append("%s:%d: `%s` printed something else than the doc shows:\n    %s" % (
                path.relative_to(root), start, command, shown))
        elif not expected and p.returncode != 0:
            problems.append("%s:%d: `%s` failed with exit code %d" % (path.relative_to(root), start, command,
                                                                     p.returncode))
    return problems


def check(root, files):
    problems, examples = [], 0
    for path in files:
        if not path.exists():
            problems.append("%s: missing" % path)
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        problems += link_problems(path, root, lines)
        for start, info, body in blocks(lines):
            if info in ("console", "shell-session"):
                examples += sum(1 for l in body if l.startswith("$ "))
                problems += run_console(path, root, start, body)
    return problems, examples


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*")
    ap.add_argument("--root", default=".")
    a = ap.parse_args()
    root = pathlib.Path(a.root).resolve()
    files = doc_files(root, a.files)
    problems, examples = check(root, files)
    print("%d docs, %d console commands run, %d problems" % (len(files), examples, len(problems)))
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
