"""stop_check.py, the stop-check hook (optional/hooks/scripts), on temporary git repositories: no model, no network."""
import ast
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "optional" / "hooks" / "scripts" / "stop_check.py"
SKILL_COPY = ROOT / "optional" / "extras" / ".github" / "skills" / "correct" / "stop_check.py"
TRACE = ROOT / "optional" / "sdd" / ".github" / "skills" / "prd-to-release" / "trace.py"
READERS = ("EDIT_TOOL", "EDIT_TOOLS", "TOOL_NAME_KEYS", "TOOL_ARG_KEYS", "EDIT_PATH_KEYS", "PATCH_FILE", "CLI_EVENTS",
           "edit_paths", "transcript_edits", "in_tree", "read_stdin")
GIT = shutil.which("git")

# fails unless CHANGELOG.md changed between {base} and {head}
NEEDS_ENTRY = """import subprocess, sys
changed = subprocess.run(["git", "diff", "--name-only", sys.argv[1], sys.argv[2]], capture_output=True,
                         text=True).stdout.split()
if "CHANGELOG.md" not in changed:
    print("Add an entry to CHANGELOG.md for this change.")
    sys.exit(1)
"""
# fails unless every commit between {base} and {head} changed CHANGELOG.md
EACH_COMMIT = """import subprocess, sys
for c in subprocess.run(["git", "rev-list", sys.argv[1] + ".." + sys.argv[2]], capture_output=True,
                        text=True).stdout.split():
    files = subprocess.run(["git", "diff", "--name-only", c + "^", c], capture_output=True, text=True).stdout.split()
    if "CHANGELOG.md" not in files:
        print(c + " lacks a CHANGELOG.md entry")
        sys.exit(1)
"""
SLOW = "import time\ntime.sleep(60)\n"
NOISY = 'import json\nprint("x" * 5000)\nprint(json.dumps({"decision": "allow"}))\nraise SystemExit(3)\n'
FAILS = 'print("always fails")\nraise SystemExit(1)\n'
CHECK = "{python} checks/needs_entry.py {base} {head}"


def load():
    spec = importlib.util.spec_from_file_location("stop_check_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(repo, *args):
    return subprocess.run([GIT, *args], cwd=str(repo), capture_output=True, text=True, check=True).stdout.strip()


@unittest.skipIf(GIT is None, "needs git")
class StopCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo, self.state = pathlib.Path(tmp.name) / "repo", pathlib.Path(tmp.name) / "state"
        self.repo.mkdir()
        self.state.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.name", "t")
        git(self.repo, "config", "user.email", "t@t")
        git(self.repo, "config", "core.autocrlf", "false")
        (self.repo / "CHANGELOG.md").write_text("# Changelog\n\n- Old entry\n")
        (self.repo / "app.py").write_text("x = 1\n")
        (self.repo / "checks").mkdir()
        for name, text in {"needs_entry.py": NEEDS_ENTRY, "each_commit.py": EACH_COMMIT, "slow.py": SLOW,
                           "noisy.py": NOISY, "fails.py": FAILS}.items():
            (self.repo / "checks" / name).write_text(text)
        self.write_checks(CHECK)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.hook = load()
        self.hook.state_folder = lambda: self.state
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("STOP_CHECK_BASE", None)

    def write_checks(self, *lines):
        (self.repo / ".github" / "hooks").mkdir(parents=True, exist_ok=True)
        (self.repo / ".github" / "hooks" / "stop-checks.txt").write_text("# checks\n" + "\n".join(lines) + "\n")

    def commit_checks(self, *lines):
        self.write_checks(*lines)
        git(self.repo, "commit", "-qam", "checks")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    def stop(self, session="s", **payload):
        body = dict({"sessionId": session, "cwd": str(self.repo)}, **payload)
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(body))), contextlib.redirect_stdout(out):
            self.assertEqual(self.hook.main([]), 0)
        text = out.getvalue()
        if not text:
            return None
        decision = json.loads(text)          # one JSON object and nothing else
        self.assertEqual(decision["decision"], "block")
        self.assertEqual(decision["hookSpecificOutput"]["reason"], decision["reason"])
        return decision["reason"]

    def start(self, session="s", source="new"):
        body = {"sessionId": session, "cwd": str(self.repo), "source": source, "timestamp": 0}
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(body))), contextlib.redirect_stdout(out):
            self.assertEqual(self.hook.main(["start"]), 0)
        self.assertEqual(out.getvalue(), "")

    def log(self):
        path = self.state / "runs.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def change(self):
        (self.repo / "app.py").write_text("x = 2\n")
        (self.repo / "new.py").write_text("y = 1\n")

    def add_entry(self):
        (self.repo / "CHANGELOG.md").write_text("# Changelog\n\n- Old entry\n- New entry\n")

    def test_blocks_twice_then_lets_go_and_counts_again_after_a_pass(self):
        self.change()
        for _ in range(2):
            reason = self.stop()
            self.assertTrue(reason.startswith("The repository's stop check failed on your changes (everything since "
                                              "origin/main, taken as one commit, "))
            self.assertIn("Add an entry to CHANGELOG.md", reason)
        self.assertIsNone(self.stop())
        self.assertEqual(self.log()[-1]["outcome"], "failed, blocked twice already: let it stop")
        self.assertIsNotNone(self.stop())                     # the count started again
        self.add_entry()
        self.assertIsNone(self.stop())
        self.assertEqual(self.log()[-1]["outcome"], "passed")

    def test_a_project_folder_with_non_ascii_letters_is_checked_whatever_the_code_page(self):
        # Copilot writes the event as UTF-8; Python on Windows reads a pipe in the system code page (cp1252 here),
        # which turned a folder such as C:\Users\José\app into one that does not exist, so nothing was checked
        moved = self.repo.with_name("José")
        self.repo.rename(moved)
        self.repo = moved
        self.change()
        event = json.dumps({"sessionId": "s", "cwd": str(moved)}, ensure_ascii=False).encode("utf-8")
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(event), encoding="cp1252", errors="surrogateescape")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(self.hook.main([]), 0)
        self.assertTrue(out.getvalue(), "the stop check did not run")
        self.assertIn("Add an entry to CHANGELOG.md", json.loads(out.getvalue())["reason"])

    def test_each_session_has_its_own_count(self):
        self.change()
        for session in ("a", "b", "a", "b"):
            self.assertIsNotNone(self.stop(session=session))
        self.assertIsNone(self.stop(session="a"))
        self.assertIsNone(self.stop(session="b"))

    def test_the_work_is_one_commit_on_top_of_the_base(self):
        self.commit_checks("{python} checks/each_commit.py {base} {head}")
        (self.repo / "app.py").write_text("x = 2\n")
        git(self.repo, "commit", "-qam", "item without entry")
        self.assertIsNotNone(self.stop(transcriptPath=self.edited()))
        self.add_entry()                                       # the entry is not committed, and the work passes
        self.assertIsNone(self.stop(session="t"))
        entry = self.log()[-1]
        self.assertEqual(entry["outcome"], "passed")
        self.assertEqual(git(self.repo, "rev-parse", entry["head"] + "^"), entry["base"])

    def test_the_repository_is_left_as_it_was(self):
        self.change()
        git(self.repo, "add", "app.py")
        index = pathlib.Path(self.repo, git(self.repo, "rev-parse", "--git-path", "index"))
        before = (git(self.repo, "rev-parse", "HEAD"), git(self.repo, "status", "--porcelain"), index.read_bytes(),
                  (self.repo / "app.py").read_bytes())
        self.stop()
        after = (git(self.repo, "rev-parse", "HEAD"), git(self.repo, "status", "--porcelain"), index.read_bytes(),
                 (self.repo / "app.py").read_bytes())
        self.assertEqual(after, before)

    def test_an_edit_in_the_second_of_the_last_index_write_is_seen(self):
        # git trusts a file's cached stat only when the file is older than the index, so the snapshot's copy of the
        # index keeps the index's time; with a newer time a same-size edit went unseen (on Windows, whole seconds)
        git(self.repo, "config", "core.checkStat", "minimal")
        git(self.repo, "config", "core.trustctime", "false")
        app, then = self.repo / "app.py", 1700000000
        os.utime(str(app), (then, then))
        git(self.repo, "add", "app.py")                    # the index notes app.py's time
        index = pathlib.Path(self.repo, git(self.repo, "rev-parse", "--git-path", "index"))
        app.write_text("x = 2\n")                          # the same size, in the same second as the index
        os.utime(str(app), (then, then))
        os.utime(str(index), (then, then))
        self.assertIsNotNone(self.stop())
        self.assertNotIn("nothing changed", self.log()[-1]["outcome"])

    def transcript(self, *calls):
        """A Copilot CLI events.jsonl, one tool.execution_start per (tool, arguments), ending with the tool list a usage
        checkpoint carries, which names edit and create without calling them."""
        events = [{"type": "session.start", "data": {"sessionId": "s"}}]
        events += [{"type": "tool.execution_start", "data": {"toolCallId": str(i), "toolName": tool, "arguments": args}}
                   for i, (tool, args) in enumerate(calls)]
        events.append({"type": "session.usage_checkpoint", "data": {"tools": [{"name": "edit", "schema_hash": "1"},
                                                                              {"name": "create", "schema_hash": "2"}]}})
        path = self.state / "transcript.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in events))
        return str(path)

    def edited(self):
        return self.transcript(("edit", {"path": str(self.repo / "app.py"), "old_str": "x = 1", "new_str": "x = 2"}))

    def test_a_session_that_changed_nothing_is_let_go(self):
        self.assertIsNone(self.stop())
        self.assertEqual(self.log()[-1]["outcome"], "nothing changed in this session")
        (self.repo / "app.py").write_text("x = 2\n")
        git(self.repo, "commit", "-qam", "committed by the agent")
        self.assertIsNone(self.stop(transcriptPath=self.transcript(("view", {"path": str(self.repo / "app.py")}))))
        self.assertEqual(self.log()[-1]["outcome"], "nothing changed in this session")
        patch = "*** Begin Patch\n*** Update File: app.py\n@@\n-x = 1\n+x = 2\n*** End Patch\n"
        self.assertIsNotNone(self.stop(transcriptPath=self.transcript(("apply_patch", patch))))

    def test_without_a_note_only_an_edit_in_the_repository_counts(self):
        (self.repo / "app.py").write_text("x = 2\n")
        git(self.repo, "commit", "-qam", "committed by the agent")
        plan = self.transcript(("create", {"path": str(self.state / "plan.md"), "file_text": "- step\n"}))
        self.assertIsNone(self.stop(transcriptPath=plan))     # the session's own plan file, outside the repository
        self.assertEqual(self.log()[-1]["outcome"], "nothing changed in this session")
        self.assertIsNotNone(self.stop(transcriptPath=self.edited()))
        unknown = self.transcript(("edit", {"old_str": "x = 1", "new_str": "x = 2"}))
        self.assertIsNotNone(self.stop(session="u", transcriptPath=unknown))   # a file that cannot be told counts

    def test_a_transcript_in_another_form_counts_any_edit_tool_it_names(self):
        (self.repo / "app.py").write_text("x = 2\n")
        git(self.repo, "commit", "-qam", "committed by the agent")
        other = self.state / "other.log"
        other.write_text('tools: [{"name": "view"}, {"name": "edit"}]\n')
        self.assertIsNotNone(self.stop(transcriptPath=str(other)))
        other.write_text('tools: [{"name": "view"}]\n')
        self.assertIsNone(self.stop(session="u", transcriptPath=str(other)))

    def test_with_a_note_of_the_start_a_shell_commit_is_seen(self):
        self.start()
        (self.repo / "app.py").write_text("x = 2\n")
        git(self.repo, "commit", "-qam", "committed from the shell")   # no edit tool, a clean tree
        self.assertIsNotNone(self.stop(transcriptPath=self.transcript(("bash", {"command": "git commit -qam x"}))))
        self.assertTrue(self.log()[-1]["noted_start"])

    def test_with_a_note_of_the_start_work_that_was_there_before_is_not_the_sessions(self):
        (self.repo / "app.py").write_text("x = 2\n")                 # the user's own uncommitted work
        self.start()
        self.assertIsNone(self.stop())
        self.assertEqual(self.log()[-1]["outcome"], "nothing changed in this session")
        (self.repo / "new.py").write_text("y = 1\n")
        self.assertIsNotNone(self.stop())

    def test_a_resumed_session_keeps_its_first_note(self):
        self.start()
        (self.repo / "app.py").write_text("x = 2\n")
        self.start(source="resume")
        self.assertIsNotNone(self.stop())

    def test_without_a_remote_the_base_is_the_commit_the_session_started_from(self):
        git(self.repo, "update-ref", "-d", "refs/remotes/origin/main")
        self.start()
        (self.repo / "app.py").write_text("x = 2\n")
        git(self.repo, "commit", "-qam", "committed by the agent")
        self.assertIn("everything since the session's start,", self.stop())

    def test_no_checks_file_no_run(self):
        (self.repo / ".github" / "hooks" / "stop-checks.txt").unlink()
        self.change()
        self.assertIsNone(self.stop())
        self.assertEqual(self.log(), [])

    def test_a_subagent_stop_is_ignored(self):
        self.change()
        self.assertIsNone(self.stop(agentId="a", parentAgentId="p"))
        self.assertEqual(self.log(), [])

    def test_the_base_follows_origin_head_or_stop_check_base(self):
        self.change()
        git(self.repo, "update-ref", "refs/remotes/origin/develop", "HEAD")
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
        self.assertIn("everything since origin/develop,", self.stop())
        os.environ["STOP_CHECK_BASE"] = "origin/main"
        self.assertIn("everything since origin/main,", self.stop(session="u"))
        os.environ["STOP_CHECK_BASE"] = "no-such-ref"
        self.assertIsNone(self.stop(session="v"))
        self.assertEqual(self.log()[-1]["outcome"], "no base or no snapshot: not run")

    def test_without_a_remote_the_uncommitted_work_is_checked(self):
        git(self.repo, "update-ref", "-d", "refs/remotes/origin/main")
        self.change()
        self.assertIn("everything since HEAD,", self.stop())
        self.add_entry()
        self.assertIsNone(self.stop())

    def test_a_missing_program_cannot_start_and_does_not_block(self):
        self.write_checks("no-such-program-anywhere-xyz {base}")
        self.change()
        self.assertIsNone(self.stop())
        self.assertEqual(self.log()[-1]["checks"][0]["state"], "could not start")

    def test_a_check_that_runs_too_long_does_not_block(self):
        self.write_checks("{python} checks/slow.py")
        self.change()
        self.hook.TIMEOUT = 2
        started = time.monotonic()
        self.assertIsNone(self.stop())
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(self.log()[-1]["outcome"], "let go: no check failed, one did not finish")

    def test_stdout_holds_only_the_decision_whatever_the_check_prints(self):
        self.write_checks("{python} checks/noisy.py")
        self.change()
        reason = self.stop()
        self.assertIn('{"decision": "allow"}', reason)
        self.assertLessEqual(len(reason), 3200)

    def test_each_failing_check_is_named_when_several_fail(self):
        self.write_checks(CHECK, "{python} checks/fails.py", "{python} -c \"print(1)\"")
        self.change()
        reason = self.stop()
        self.assertTrue(reason.startswith("The repository's stop checks failed"))
        self.assertIn("$ %s\nAdd an entry" % CHECK, reason)
        self.assertIn("$ {python} checks/fails.py\nalways fails", reason)
        self.assertNotIn("print(1)", reason)

    def test_run_prints_each_check_and_fails_while_one_fails(self):
        self.change()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self.hook.main(["run", "--project", str(self.repo)]), 1)
        self.assertIn("$ %s\nfailed (exit 1)" % CHECK, out.getvalue())
        self.add_entry()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.hook.main(["run", "--project", str(self.repo)]), 0)

    @unittest.skipUnless(os.name == "nt", "the current folder is searched for programs only on Windows")
    def test_on_windows_a_check_never_runs_a_program_from_the_repository_folder(self):
        (self.repo / "planted.cmd").write_text("@echo PLANTED\r\n@exit /b 1\r\n")
        self.write_checks("planted")
        self.change()
        self.assertIsNone(self.stop())
        self.assertEqual(self.log()[-1]["checks"][0], {"exit": 9009, "state": "could not start"})


@unittest.skipIf(GIT is None, "needs git")
class InstallTest(unittest.TestCase):
    def test_install_writes_the_config_the_script_and_a_checks_file_once(self):
        hook = load()
        with tempfile.TemporaryDirectory() as project:
            git(project, "init", "-q")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(hook.main(["install", "--project", project]), 0)
            hooks = pathlib.Path(project) / ".github" / "hooks"
            self.assertEqual(json.loads((hooks / "stop-check.json").read_text()), hook.CONFIG)
            self.assertEqual((hooks / "scripts" / "stop_check.py").read_bytes(), SCRIPT.read_bytes())
            self.assertEqual((hooks / "stop-checks.txt").read_text(), hook.TEMPLATE)
            (hooks / "stop-checks.txt").write_text("{python} check.py\n")
            with contextlib.redirect_stdout(io.StringIO()):
                hook.main(["install", "--project", project])
            self.assertEqual((hooks / "stop-checks.txt").read_text(), "{python} check.py\n")


class CopiesTest(unittest.TestCase):
    def test_the_config_and_the_correct_skills_copy_match_the_script(self):
        hook = load()
        config = (ROOT / "optional" / "hooks" / "stop-check.json").read_text(encoding="utf-8")
        self.assertEqual(config, json.dumps(hook.CONFIG, indent=2) + "\n")
        self.assertEqual(SKILL_COPY.read_bytes(), SCRIPT.read_bytes())

    def test_it_reads_a_transcript_as_trace_py_does(self):
        def parts(path):
            found = {}
            for node in ast.parse(path.read_text(encoding="utf-8")).body:
                if isinstance(node, ast.FunctionDef) and node.name in READERS:
                    body = node.body[1:] if ast.get_docstring(node) else node.body   # the docstrings may differ
                    found[node.name] = ast.dump(ast.Module(body=body, type_ignores=[]))
                elif isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) in READERS:
                    found[node.targets[0].id] = ast.dump(node.value)
            return found

        mine = parts(SCRIPT)
        self.assertEqual(sorted(mine), sorted(READERS))
        self.assertEqual(mine, parts(TRACE))


if __name__ == "__main__":
    unittest.main()
