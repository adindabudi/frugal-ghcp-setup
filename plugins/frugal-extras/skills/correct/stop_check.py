#!/usr/bin/env python3
"""stop-check: a hook that runs the repository's own checks on the agent's work when it stops and, while one fails,
sends what the check says back as the agent's next prompt, at most twice in a row.

    python3 stop_check.py install [--project DIR]   the hook config, this script and a checks file into .github/hooks
    python3 stop_check.py run [--project DIR]       run the checks on the work now and print what each one says
    python3 stop_check.py start                     the sessionStart hook: notes the state the session starts from
    python3 stop_check.py                           the agentStop hook: Copilot sends the stop event on stdin

The checks are the lines of .github/hooks/stop-checks.txt (blank lines and lines starting with # are skipped), run in
order from the repository root, as you, by sh (Linux, macOS) or by the system's cmd.exe (Windows, where a program in
the current folder is never run in place of one on PATH). In a line:
  {base}    the commit the work started from: the merge base of HEAD and origin/HEAD (else origin/main or
            origin/master; STOP_CHECK_BASE names another ref), else the commit the session started from
  {head}    one commit on top of {base} whose tree is the working tree now (uncommitted and untracked files included,
            ignored ones left out), as a squash merge of the work would be; making it changes no branch, index or file
  {python}  the Python that runs this script
A local session has no pull-request number yet: where an entry cites one, a check should accept #TBD in its place
(when checks wanted the number, agents made one up).

At the session's start the hook notes its commit and its working tree. At a stop it lets the agent go when the work
is as it was then (with no note, as when the hook came in mid-session: when the transcript shows no edit tool call on
a file in the repository and the tree is clean). While a check exits non-zero it blocks with the check's output (its
last 3,000 characters); a third failing stop in a row is let go and the count starts again, as it does after a pass.
A check that cannot start (exit 126, 127 or 9009) or is still running when TIMEOUT seconds for all checks are up
does not block, nor does an error of the hook itself. Each stop adds one line, without output or commands, to
<tmp>/copilot-stop-check-<uid>/runs.jsonl (copilot-stop-check on Windows). Copilot CLI loads a repository's hooks
when it starts, and only in a folder it trusts.

Measured on 1 Dec 2026, with an earlier form that took one check in the hook's command: on 7 repositories where
Luna had missed the same changelog or docs entry twice, the check /correct had written, run by the hook, made her
make the entry in 21 of 21 new tasks, against 6 of 21 with the same check and no hook, at a median 0.79 credits a task
against 0.50 (each block is one more turn). On 2 Dec 2026 /correct installed this form with its own check in all
7; the hook blocked a missing entry and let a made one go in each, and with the check and the note /correct also wrote
the next tasks made the entry in 21 of 21, against 1 of 21 with nothing. The hook never had to block there.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

MAX_BLOCKS = 2
TIMEOUT = 240     # all checks together, below the hook's timeoutSec of 300 (stop-check.json)
TAIL = 3000
NOT_STARTED = (126, 127, 9009)   # the shell could not run the command (9009: cmd on Windows)
IDENTITY = {"GIT_AUTHOR_NAME": "stop-check", "GIT_AUTHOR_EMAIL": "stop-check@localhost",
            "GIT_COMMITTER_NAME": "stop-check", "GIT_COMMITTER_EMAIL": "stop-check@localhost"}
# how a transcript shows an edit, read as trace.py (prd-to-release) reads it; tools/tests/test_stop_check.py keeps the
# two the same
EDIT_TOOL = re.compile(r'"(?:toolName|tool_name|name)"\s*:\s*"(?:edit|create|apply_patch|create_file|replace_string_in_file|'
                       r'multi_replace_string_in_file|insert_edit_into_file|edit_notebook_file|write_file|str_replace\w*)"')
EDIT_TOOLS = {"edit", "create", "apply_patch", "create_file", "replace_string_in_file", "multi_replace_string_in_file",
              "insert_edit_into_file", "edit_notebook_file", "write_file"}
TOOL_NAME_KEYS = ("toolName", "tool_name", "name")
TOOL_ARG_KEYS = ("arguments", "args", "toolArgs", "tool_input", "input", "parameters")
EDIT_PATH_KEYS = ("path", "filePath", "file_path", "filename", "notebook_path", "target_file")
PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+?)\s*$|^\*\*\* Move to: (.+?)\s*$", re.M)
CLI_EVENTS = {"session.start", "user.message", "assistant.message", "tool.execution_start", "tool.execution_complete"}
# on Windows python3 is often only the Store's stub, and python is not on PATH when only the py launcher is
POWERSHELL = "if (Get-Command py -ErrorAction SilentlyContinue) { py -3 %s } else { python %s }"
CONFIG = {"version": 1, "hooks": {
    "sessionStart": [{"type": "command", "bash": "python3 .github/hooks/scripts/stop_check.py start",
                      "powershell": POWERSHELL % ((".github\\hooks\\scripts\\stop_check.py start",) * 2), "cwd": ".",
                      "timeoutSec": 30}],
    "agentStop": [{"type": "command", "bash": "python3 .github/hooks/scripts/stop_check.py",
                   "powershell": POWERSHELL % ((".github\\hooks\\scripts\\stop_check.py",) * 2), "cwd": ".",
                   "timeoutSec": 300}]}}
TEMPLATE = """\
# Checks that .github/hooks/scripts/stop_check.py runs when the agent stops after changing files: one command per
# line, run from the repository root by the system shell. {base} is the commit the work started from, {head} the work
# as one commit on top of it (uncommitted files included), {python} the Python that runs the hook. While a check exits
# non-zero, the agent gets its output as the next prompt, at most twice in a row. A local session has no pull-request
# number yet: where an entry cites one, accept #TBD in its place. For example:
# {python} scripts/check_changelog.py {base} {head}
"""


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


def git(root, *args, env=None):
    binary = find_program("git")
    if not binary:
        return None
    try:
        p = subprocess.run([binary, "-C", str(root)] + list(args), capture_output=True, encoding="utf-8",
                           errors="replace", timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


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


def state_folder():
    return private_folder("copilot-stop-check")


def append_line(path, line):
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(str(path), flags, 0o600), "a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def write_private(path, text):
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(str(path), flags, 0o600), "w", encoding="utf-8") as handle:
        handle.write(text)


def read_count(path):
    try:
        text = path.read_text().strip()
    except OSError:
        return 0
    return int(text) if text.isdigit() else 0


def read_checks(root):
    try:
        text = pathlib.Path(root, ".github", "hooks", "stop-checks.txt").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def read_stdin():
    """The event as Copilot writes it, UTF-8: Python on Windows reads a pipe in the system code page (cp1252 here),
    which turned a project folder with a non-ASCII letter into one that does not exist, so nothing was checked."""
    raw = getattr(sys.stdin, "buffer", None)
    return raw.read().decode("utf-8", "replace") if raw is not None else sys.stdin.read()


def read_payload():
    """The event, or None for a subagent's (not the agent the user talks to) or an unreadable one."""
    try:
        payload = json.loads(read_stdin())
    except ValueError:
        return None
    if not isinstance(payload, dict) or payload.get("agentId") or payload.get("parentAgentId"):
        return None
    return payload


def session_key(payload):
    session = str(payload.get("sessionId") or payload.get("session_id") or "default")
    return hashlib.sha256(session.encode()).hexdigest()[:16]


def work_tree(root):
    """The tree of the working tree as it is now, made from a copy of the index (tracked and untracked files, ignored
    ones left out), or None. The copy keeps the index's modification time: git trusts a file's cached stat when it
    is older than the index, so a copy with a newer time hid a same-size edit made in the second of the last index
    write (Windows, where git compares whole seconds)."""
    index = git(root, "rev-parse", "--git-path", "index")
    with tempfile.TemporaryDirectory(prefix="stop-check-") as tmp:
        copy = os.path.join(tmp, "index")
        src = os.path.join(str(root), index) if index else ""
        env = dict(os.environ, GIT_INDEX_FILE=copy)
        if src and os.path.exists(src):
            shutil.copy2(src, copy)
        elif git(root, "read-tree", "HEAD", env=env) is None:
            return None
        if git(root, "add", "-A", env=env) is None:
            return None
        return git(root, "write-tree", env=env)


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
    session's own plan file, changes nothing the checks see."""
    p = pathlib.Path(path)
    if not p.is_absolute():
        return True
    try:
        p.resolve().relative_to(top.resolve())
    except (ValueError, OSError, RuntimeError):
        return False
    return True


def session_changed(root, payload):
    """With no note of the session's start: an edit tool call in its transcript on a file in the repository (or on one
    that cannot be told), or uncommitted changes. A transcript in no form known here counts when it names an edit tool
    anywhere."""
    transcript = payload.get("transcriptPath") or payload.get("transcript_path")
    if transcript and os.path.isfile(str(transcript)):
        try:
            text = pathlib.Path(transcript).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        edits = transcript_edits(text)
        if edits is None:
            if EDIT_TOOL.search(text):
                return True
        elif any(p is None or in_tree(pathlib.Path(root), p) for p in edits):
            return True
    return bool(git(root, "status", "--porcelain"))


def base_of(root, started=None):
    """(commit, name): where the work started, or (None, None)."""
    wanted = os.environ.get("STOP_CHECK_BASE")
    names = [wanted] if wanted else [git(root, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD"),
                                     "origin/main", "origin/master"]
    for name in names:
        if name and git(root, "rev-parse", "-q", "--verify", name + "^{commit}"):
            base = git(root, "merge-base", "HEAD", name)
            if base:
                return base, name
    if wanted:
        return None, None
    if started and git(root, "rev-parse", "-q", "--verify", started + "^{commit}"):
        return started, "the session's start"
    head = git(root, "rev-parse", "-q", "--verify", "HEAD^{commit}")
    return (head, "HEAD") if head else (None, None)


def commit_on(root, tree, base):
    return git(root, "commit-tree", tree, "-p", base, "-m", "stop-check: the work as one commit",
               env=dict(os.environ, **IDENTITY))


def python_word():
    exe = sys.executable or ("python" if os.name == "nt" else "python3")
    return '"%s"' % exe if os.name == "nt" else shlex.quote(exe)


def check_env():
    """The checks' environment: PATH without relative folders, and on Windows no program from the current folder."""
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(f for f in env.get("PATH", "").split(os.pathsep)
                                  if f.strip().strip('"') and os.path.isabs(f.strip().strip('"')))
    if os.name == "nt":
        env["NoDefaultCurrentDirectoryInExePath"] = "1"
    return env


def windows_shell():
    path = os.path.join(os.environ.get("SystemRoot") or os.environ.get("windir") or "C:\\Windows", "System32",
                        "cmd.exe")
    return path if os.path.isabs(path) and os.path.isfile(path) else None


def stop_tree(proc):
    try:
        if os.name == "nt":
            taskkill = find_program("taskkill")
            if taskkill:
                subprocess.run([taskkill, "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=10)
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        pass


def run_check(command, root, seconds):
    """(exit code, output) of one check; the code is None when it ran out of time. On Windows cmd.exe keeps its own
    exit code, so that a program it cannot find gives 9009 (not 1, as cmd's /c would). In a network or WSL folder
    cmd.exe cannot start and would run the check in the Windows folder, so there the check does not start."""
    opts = {"cwd": str(root), "env": check_env(), "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT}
    try:
        if os.name == "nt":
            shell = windows_shell()
            if not shell:
                return 9009, "no cmd.exe in the Windows folder"
            if str(root).startswith(("\\\\", "//")):
                return 9009, "%s is a network or WSL folder: open it through VS Code's WSL extension" % root
            line = '"' + shell + '" /d /s /c "' + command + ' & call exit /b %%errorlevel%%"'
            proc = subprocess.Popen(line, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP, **opts)
        else:
            proc = subprocess.Popen(command, shell=True, start_new_session=True, **opts)
    except OSError as error:
        return 127, str(error)
    try:
        out, _ = proc.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        stop_tree(proc)
        try:
            out, _ = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            out = b""
        return None, (out or b"").decode("utf-8", "replace").strip()
    return proc.returncode, out.decode("utf-8", "replace").strip()


def run_checks(checks, root, base, head):
    """One dict per check: its line, exit code, state (passed, failed, timed out, could not start) and output."""
    values = {"{base}": base, "{head}": head, "{python}": python_word()}
    deadline = time.monotonic() + TIMEOUT
    results = []
    for line in checks:
        command = line
        for name, value in values.items():
            command = command.replace(name, value)
        left = deadline - time.monotonic()
        code, out = run_check(command, root, left) if left > 0.5 else (None, "")
        if code is None:
            state = "timed out"
        elif code in NOT_STARTED:
            state = "could not start"
        else:
            state = "passed" if code == 0 else "failed"
        results.append({"line": line, "exit": code, "state": state, "output": out})
    return results


def block_reason(failed, label, head):
    lead = "The repository's stop check%s failed on your changes (everything since %s, taken as one commit, %s):" % (
        "s" if len(failed) > 1 else "", label, head[:12])
    if len(failed) == 1:
        return "%s\n\n%s" % (lead, failed[0]["output"][-TAIL:])
    return lead + "".join("\n\n$ %s\n%s" % (r["line"], r["output"][-TAIL:]) for r in failed)


def log(folder, entry, outcome, **extra):
    entry.update(extra, outcome=outcome, at=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    try:
        append_line(folder / "runs.jsonl", json.dumps(entry))
    except OSError:
        pass


def let_go(folder, counter, entry, outcome):
    try:
        counter.unlink()
    except OSError:
        pass
    log(folder, entry, outcome)
    return 0


def setting_up(payload):
    """(root, state folder), or (None, None) when there is nothing to check here."""
    root = git(payload.get("cwd") or os.getcwd(), "rev-parse", "--show-toplevel")
    folder = state_folder() if root and read_checks(root) else None
    return (root, folder) if folder else (None, None)


def start():
    """sessionStart: note the commit and the working tree the session starts from; a resumed session keeps its note."""
    payload = read_payload()
    root, folder = setting_up(payload) if payload else (None, None)
    if not folder:
        return 0
    path = folder / ("start-%s.json" % session_key(payload))
    if not path.exists():
        write_private(path, json.dumps({"root": root, "head": git(root, "rev-parse", "-q", "--verify", "HEAD^{commit}"),
                                        "tree": work_tree(root)}))
    return 0


def started_from(folder, key, root):
    try:
        note = json.loads((folder / ("start-%s.json" % key)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return note if isinstance(note, dict) and note.get("root") == root else {}


def hook():
    """agentStop: stdout is the hook's decision, one JSON object or nothing."""
    payload = read_payload()
    root, folder = setting_up(payload) if payload else (None, None)
    if not folder:
        return 0
    key = session_key(payload)
    entry = {"session": key}
    counter = folder / ("count-" + key)
    note = started_from(folder, key, root)
    tree = work_tree(root)
    if not tree:
        return let_go(folder, counter, entry, "no snapshot: not run")
    changed = tree != note["tree"] if note.get("tree") else session_changed(root, payload)
    if not changed:
        return let_go(folder, counter, entry, "nothing changed in this session")
    base, label = base_of(root, note.get("head"))
    head = commit_on(root, tree, base) if base else None
    if not head:
        return let_go(folder, counter, entry, "no base or no snapshot: not run")
    entry.update(base=base, base_ref=label, head=head, noted_start=bool(note))
    if tree == git(root, "rev-parse", base + "^{tree}"):
        return let_go(folder, counter, entry, "nothing changed since " + label)
    results = run_checks(read_checks(root), root, base, head)
    entry["checks"] = [{"exit": r["exit"], "state": r["state"]} for r in results]
    failed = [r for r in results if r["state"] == "failed"]
    if not failed:
        passed = all(r["state"] == "passed" for r in results)
        return let_go(folder, counter, entry, "passed" if passed else "let go: no check failed, one did not finish")
    blocks = read_count(counter)
    if blocks >= MAX_BLOCKS:
        return let_go(folder, counter, entry, "failed, blocked twice already: let it stop")
    write_private(counter, str(blocks + 1))
    log(folder, entry, "blocked", blocks=blocks + 1)
    reason = block_reason(failed, label, head)
    decision = {"decision": "block", "reason": reason}
    sys.stdout.write(json.dumps(dict(decision, hookSpecificOutput=dict(decision, hookEventName="Stop"))))
    return 0


def refuse_link(root, path):
    """Never write through a symlink inside a project: a cloned project can point .github anywhere."""
    current = pathlib.Path(root)
    for part in pathlib.Path(path).relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            raise SystemExit("%s is a symlink; remove it and run again" % current)


def write_text(path, text):
    with open(str(path), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def install(project):
    root = pathlib.Path(git(project, "rev-parse", "--show-toplevel") or project).resolve()
    hooks = root / ".github" / "hooks"
    config, script, checks = hooks / "stop-check.json", hooks / "scripts" / "stop_check.py", hooks / "stop-checks.txt"
    for path in (config, script, checks):
        refuse_link(root, path)
    script.parent.mkdir(parents=True, exist_ok=True)
    write_text(config, json.dumps(CONFIG, indent=2) + "\n")
    me = pathlib.Path(__file__).resolve()
    if me != script.resolve():
        shutil.copyfile(str(me), str(script))
    new = not checks.exists()
    if new:
        write_text(checks, TEMPLATE)
    print("hook -> %s\nscript -> %s\nchecks -> %s" % (config, script, checks))
    if new:
        print("Add one command per line to the checks file.")
    print("Copilot CLI loads the hook when it starts in this folder, if you trust the folder.")
    return 0


def run_now(project):
    root = git(project, "rev-parse", "--show-toplevel")
    if not root:
        print("%s is not in a git repository" % project, file=sys.stderr)
        return 2
    checks = read_checks(root)
    if not checks:
        print("no checks: add one command per line to %s" % pathlib.Path(root, ".github", "hooks", "stop-checks.txt"))
        return 0
    base, label = base_of(root)
    tree = work_tree(root) if base else None
    head = commit_on(root, tree, base) if tree else None
    if not head:
        print("cannot take the work as one commit (no base, or git failed)", file=sys.stderr)
        return 2
    print("base %s (%s), head %s: the work as one commit" % (base[:12], label, head[:12]))
    results = run_checks(checks, root, base, head)
    for r in results:
        print("\n$ %s\n%s%s" % (r["line"], r["state"], "" if r["exit"] is None else " (exit %d)" % r["exit"]))
        if r["output"]:
            print(r["output"][-TAIL:])
    return 1 if any(r["state"] == "failed" for r in results) else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv == ["start"]:
        try:
            return start() if argv else hook()
        except Exception:
            return 0  # a broken hook must never break the session
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["install", "run"])
    ap.add_argument("--project", default=".", help="the project folder (default: the current one)")
    args = ap.parse_args(argv)
    return install(args.project) if args.action == "install" else run_now(args.project)


if __name__ == "__main__":
    sys.exit(main())
