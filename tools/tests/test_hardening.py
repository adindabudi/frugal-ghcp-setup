"""The safeguards added after the security audit of 26 Nov 2026, each checked where it is cheap to check."""
import importlib.util
import io
import json
import shutil
import subprocess
import os
import pathlib
import stat
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import build_plugins  # noqa: E402
import enable_hooks  # noqa: E402
import frugal_init  # noqa: E402

COPIES = ["tools/frugal_models.py",
          "optional/hooks/scripts/decision.py", "optional/hooks/scripts/stop_check.py",
          "optional/extras/.github/skills/docs-lookup/stack.py",
          "optional/extras/.github/skills/doc-to-md/to_md.py", "optional/sdd/.github/skills/prd-to-release/trace.py",
          "optional/sdd/.github/skills/change/change.py", "optional/sdd/.github/skills/review-change/review.py",
          "optional/sdd/.github/skills/release-docs/docs_check.py"]


def load(rel):
    spec = importlib.util.spec_from_file_location("hardening_" + pathlib.Path(rel).stem, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def find_program_source(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    start = text.index("def find_program(name):")
    return text[start:text.index("\n\n\n", start)]


def folder(test):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    return pathlib.Path(tmp.name)


class FindProgramTest(unittest.TestCase):
    """Each skill is copied into projects on its own, so each script carries its own copy of the lookup."""

    def test_every_copy_is_the_same(self):
        first = find_program_source(COPIES[0])
        for rel in COPIES[1:]:
            self.assertEqual(find_program_source(rel), first, rel)

    def test_every_copy_runs_in_its_own_module(self):
        for rel in COPIES:  # a missing import shows only when the function runs
            self.assertIsNone(load(rel).find_program("no-such-program-anywhere"), rel)

    def test_on_windows_a_program_in_the_current_folder_is_never_chosen(self):
        namespace = {"os": os, "shutil": __import__("shutil")}
        exec(find_program_source(COPIES[0]), namespace)
        here, on_path = folder(self), folder(self)
        (here / "tool.EXE").write_text("planted")
        env = {"PATH": os.pathsep.join([".", "relative", str(on_path)]), "PATHEXT": ".EXE"}
        cwd = os.getcwd()
        os.chdir(here)
        self.addCleanup(os.chdir, cwd)
        with mock.patch.dict(os.environ, env), mock.patch.object(os, "name", "nt"):
            self.assertIsNone(namespace["find_program"]("tool"))
            (on_path / "tool.EXE").write_text("installed")
            self.assertEqual(namespace["find_program"]("tool"), os.path.join(str(on_path), "tool.EXE"))


class NoWritesThroughLinksTest(unittest.TestCase):
    def setUp(self):
        if os.name == "nt":
            self.skipTest("symlinks need extra rights on Windows")
        self.root = folder(self)
        self.outside = folder(self) / "outside.json"
        self.outside.write_text("{}\n")

    def test_doc_to_md_and_figma_export_refuse_an_output_path_that_is_a_link(self):
        link = self.root / "out.md"
        link.symlink_to(self.outside)
        for rel in ("optional/extras/.github/skills/doc-to-md/to_md.py", "optional/extras/.github/skills/figma-export/figma.py"):
            with self.assertRaises(SystemExit) as caught:
                load(rel).safe_target(link)
            self.assertIn("is a symlink", str(caught.exception), rel)

    def test_frugal_init_refuses_to_write_through_a_link_in_the_project(self):
        settings = self.root / ".github" / "copilot" / "settings.json"
        settings.parent.mkdir(parents=True)
        settings.symlink_to(self.outside)
        with self.assertRaises(SystemExit) as caught:
            frugal_init.main(["--project", str(self.root), "--use", "core", "--marketplace", "octo/frugal"])
        self.assertIn(".github/copilot/settings.json is a symlink", str(caught.exception))
        self.assertEqual(self.outside.read_text(), "{}\n")

    def test_enable_hooks_refuses_a_linked_hooks_folder_in_the_project(self):
        elsewhere = folder(self)
        (self.root / ".github").mkdir()
        (self.root / ".github" / "hooks").symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaises(SystemExit) as caught:
            enable_hooks.main(["enable", "guard-bash", "--project", str(self.root)])
        self.assertIn("is a symlink", str(caught.exception))
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_the_stop_check_install_refuses_a_linked_hooks_folder_in_the_project(self):
        elsewhere = folder(self)
        (self.root / ".github").mkdir()
        (self.root / ".github" / "hooks").symlink_to(elsewhere, target_is_directory=True)
        with self.assertRaises(SystemExit) as caught:
            load("optional/hooks/scripts/stop_check.py").main(["install", "--project", str(self.root)])
        self.assertIn("is a symlink", str(caught.exception))
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_the_stack_note_refuses_a_linked_folder_in_the_project(self):
        stack = load("optional/extras/.github/skills/docs-lookup/stack.py")
        elsewhere = folder(self)
        (self.root / ".github").symlink_to(elsewhere, target_is_directory=True)
        with mock.patch.object(stack, "instruction_file", return_value="note\n"):
            with self.assertRaises(SystemExit):
                stack.write_note(self.root, [])
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_the_plugin_check_reports_a_link_in_plugins(self):
        (self.root / "plugins" / "frugal").mkdir(parents=True)
        (self.root / "plugins" / "frugal" / "guard.py").symlink_to(self.outside)
        self.assertEqual(build_plugins.unsafe_entries(self.root), ["symlink plugins/frugal/guard.py"])

    def test_doc_to_md_and_figma_export_refuse_a_linked_folder_on_the_way(self):
        elsewhere = folder(self)
        (self.root / "docs").symlink_to(elsewhere, target_is_directory=True)
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)
        for rel in ("optional/extras/.github/skills/doc-to-md/to_md.py", "optional/extras/.github/skills/figma-export/figma.py"):
            module = load(rel)
            with self.assertRaises(SystemExit) as caught:
                module.safe_target("docs/design/frame.json")
            self.assertIn("docs is a symlink", str(caught.exception), rel)
            # a place outside the project that the user names is theirs to choose
            self.assertEqual(module.safe_target(elsewhere / "frame.json"), elsewhere / "frame.json")

    def test_change_never_copies_through_a_link_of_the_starting_commit(self):
        change = load("optional/sdd/.github/skills/change/change.py")
        tree, elsewhere = folder(self), folder(self)
        (tree / "tests").symlink_to(elsewhere, target_is_directory=True)
        self.assertTrue(change.linked_on_the_way(tree, "tests"))
        self.assertFalse(change.linked_on_the_way(tree, "."))


class StateAndShellTest(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "the temp folder is per user on Windows")
    def test_the_gate_counts_its_blocks_in_a_folder_only_this_user_owns(self):
        trace = load("optional/sdd/.github/skills/prd-to-release/trace.py")
        tmp = folder(self)
        with mock.patch.object(tempfile, "tempdir", str(tmp)):
            counter = trace.gate_counter({"sessionId": "s"})
            self.assertEqual(counter.parent.name, "copilot-trace-gate-%d" % os.getuid())
            self.assertEqual(stat.S_IMODE(counter.parent.stat().st_mode), 0o700)
            trace.write_private(counter, "1")
            self.assertEqual(stat.S_IMODE(counter.stat().st_mode), 0o600)
        other = folder(self)
        shared = other / ("copilot-trace-gate-%d" % os.getuid())
        shared.mkdir(mode=0o777)
        shared.chmod(0o777)
        with mock.patch.object(tempfile, "tempdir", str(other)):
            self.assertIsNone(trace.gate_counter({"sessionId": "s"}))
            payload = json.dumps({"cwd": str(folder(self)), "sessionId": "s"})
            with mock.patch.object(sys, "stdin", io.StringIO(payload)), mock.patch.object(sys, "stdout", io.StringIO()) as out:
                self.assertEqual(trace.cmd_gate(types.SimpleNamespace(prd=None, ref=None), folder(self)), 0)
            self.assertEqual(out.getvalue(), "")

    def test_a_network_or_wsl_folder_is_never_handed_to_cmd(self):
        # cmd.exe cannot start in \\server\share or \\wsl.localhost\...: it would run the command in C:\Windows
        trace = load("optional/sdd/.github/skills/prd-to-release/trace.py")
        change = load("optional/sdd/.github/skills/change/change.py")
        stop_check = load("optional/hooks/scripts/stop_check.py")
        unc = "\\\\wsl.localhost\\Debian\\home\\u\\project"
        with mock.patch.object(os, "name", "nt"), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("started a shell")), \
                mock.patch.object(stop_check, "windows_shell", return_value="C:\\Windows\\System32\\cmd.exe"):
            code, out = trace.run_shell("pytest", unc, 5)
            self.assertEqual(code, 1)
            self.assertIn("network or WSL folder", out)
            passed, out = change.run_tests(unc, "pytest", timeout=5)
            self.assertFalse(passed)
            self.assertIn("network or WSL folder", out)
            code, out = stop_check.run_check("pytest", unc, 5)
            self.assertEqual(code, 9009)
            self.assertIn("network or WSL folder", out)

    def test_console_examples_never_go_to_the_wsl_launcher_on_windows(self):
        docs_check = load("optional/sdd/.github/skills/release-docs/docs_check.py")
        tmp = folder(self)
        windows, git = tmp / "Windows", tmp / "Git" / "bin"
        for where in (windows / "System32", git):
            where.mkdir(parents=True)
            (where / "bash.exe").write_text("")
        env = {"SystemRoot": str(windows), "ProgramFiles": str(tmp / "none"),
               "PATH": os.pathsep.join([str(windows / "System32"), str(git)])}
        with mock.patch.dict(os.environ, env), mock.patch.object(os, "name", "nt"):
            self.assertEqual(docs_check.console_bash(), os.path.join(str(git), "bash.exe"))
            os.environ["PATH"] = str(windows / "System32")
            self.assertIsNone(docs_check.console_bash())

    def test_change_refuses_a_saved_start_that_names_no_commit(self):
        change = load("optional/sdd/.github/skills/change/change.py")
        root = folder(self)
        with mock.patch.object(change, "load_state", return_value={"base": "--upload-pack=touch /tmp/x", "notes": []}), \
                mock.patch.object(change, "state_path", return_value=root / ".git" / "frugal-change.json"):
            with self.assertRaises(change.Stop) as caught:
                change.base_of(root, types.SimpleNamespace(base=None))
        self.assertIn("names no commit", str(caught.exception))


class PackageManagerLookupTest(unittest.TestCase):
    def test_the_lookup_runs_in_an_empty_folder_under_the_users_cache(self):
        stack = load("optional/extras/.github/skills/docs-lookup/stack.py")
        cache, seen = folder(self), []

        def run(command, cwd=None, **kwargs):
            seen.append((cwd, sorted(os.listdir(cwd))))
            return types.SimpleNamespace(returncode=0, stdout="4.17.21\n")

        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(cache)}), mock.patch.object(stack, "RUN", run), \
                mock.patch.object(stack, "WHICH", lambda tool: "/usr/bin/" + tool):
            self.assertEqual(stack.from_package_manager("npm", "lodash", "/project"), "4.17.21")
        (where, listed), = seen
        self.assertEqual((pathlib.Path(where).parent, listed), (cache / "frugal-ghcp-setup", []))
        self.assertFalse(pathlib.Path(where).exists())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE((cache / "frugal-ghcp-setup").stat().st_mode), 0o700)


class DecisionClientTest(unittest.TestCase):
    def setUp(self):
        self.decision = load("optional/hooks/scripts/decision.py")

    def test_a_key_or_token_is_sent_only_over_https_or_to_this_machine(self):
        with mock.patch.dict(os.environ, {"DECISION_ENDPOINT": "http://example.com", "DECISION_API_KEY": "k"}):
            with self.assertRaises(self.decision.DecisionError):
                self.decision._auth_headers()
        for endpoint in ("https://example.com", "http://127.0.0.1:8080"):
            with mock.patch.dict(os.environ, {"DECISION_ENDPOINT": endpoint, "DECISION_API_KEY": "k"}):
                self.assertEqual(self.decision._auth_headers(), {"Authorization": "Bearer k"})

    @unittest.skipIf(os.name == "nt", "POSIX permission bits")
    def test_the_token_cache_is_owner_only_from_the_moment_it_exists(self):
        cache = folder(self)
        answer = types.SimpleNamespace(returncode=0, stderr="",
                                       stdout=json.dumps({"accessToken": "t-1", "expires_on": time.time() + 3600}))
        env = {"DECISION_CACHE_DIR": str(cache / "c"), "DECISION_ENDPOINT": "https://example.com"}
        with mock.patch.dict(os.environ, env), mock.patch.object(self.decision, "find_program", return_value="/usr/bin/az"), \
                mock.patch.object(self.decision.subprocess, "run", return_value=answer):
            os.environ.pop("DECISION_TOKEN", None)
            os.environ.pop("DECISION_SUBSCRIPTION", None)
            self.assertEqual(self.decision._token(), "t-1")
        self.assertEqual(stat.S_IMODE((cache / "c" / "token.json").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((cache / "c").stat().st_mode), 0o700)

    @unittest.skipIf(os.name == "nt", "the temp folder is per user on Windows")
    def test_hook_logs_go_to_a_folder_only_this_user_owns(self):
        tmp = folder(self)
        with mock.patch.object(tempfile, "tempdir", str(tmp)):
            logs = self.decision.private_folder("copilot-guard")
            self.decision.append_line(logs / "audit.jsonl", "{}")
            self.assertEqual(logs.name, "copilot-guard-%d" % os.getuid())
            self.assertEqual(stat.S_IMODE(logs.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE((logs / "audit.jsonl").stat().st_mode), 0o600)
            shared = tmp / ("copilot-shared-%d" % os.getuid())
            shared.mkdir(mode=0o777)
            shared.chmod(0o777)
            self.assertIsNone(self.decision.private_folder("copilot-shared"))


class RepositoryValuesTest(unittest.TestCase):
    def test_docs_check_never_runs_the_source_documents(self):
        docs_check = load("optional/sdd/.github/skills/release-docs/docs_check.py")
        root = folder(self)
        (root / "docs" / "source").mkdir(parents=True)
        (root / "docs" / "source" / "vendor-guide.md").write_text("```console\n$ echo hi\nhi\n```\n")
        (root / "docs" / "usage.md").write_text("# Usage\n")
        self.assertEqual([p.relative_to(root).as_posix() for p in docs_check.doc_files(root, [])], ["docs/usage.md"])

    def test_a_trace_lock_that_names_no_commit_is_reported_and_never_reaches_git(self):
        trace = load("optional/sdd/.github/skills/prd-to-release/trace.py")
        root = folder(self)
        (root / "docs").mkdir()
        (root / "docs" / "trace.lock").write_text("--output=elsewhere\n")
        with mock.patch.object(trace, "git", return_value=None) as git:
            sha, losses = trace.locked_test_losses(root)
            self.assertEqual(trace.lock_history(root)[-1], None)
        self.assertEqual(sha, "--output=elsewhere")
        self.assertIn("names no commit", losses[0])
        self.assertFalse([call for call in git.call_args_list if "--output=elsewhere" in call.args])

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_a_lock_that_names_no_commit_can_be_locked_again(self):
        root = folder(self)
        (root / "tests").mkdir()
        (root / "tests" / "test_x.py").write_text("assert True\n")
        for args in (["init", "-q"], ["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "t"]):
            subprocess.run(["git", "-C", str(root)] + args, check=True)
        (root / "docs").mkdir()
        (root / "docs" / "trace.lock").write_text("main\n")
        script = ROOT / "optional" / "sdd" / ".github" / "skills" / "prd-to-release" / "trace.py"
        p = subprocess.run([sys.executable, str(script), "lock", "--root", str(root)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        self.assertEqual((root / "docs" / "trace.lock").read_text().strip(), head.strip())

    def test_a_context7_key_with_a_line_break_is_refused_without_showing_it(self):
        docs = load("optional/extras/.github/skills/docs-lookup/docs.py")
        with mock.patch.dict(os.environ, {"CONTEXT7_API_KEY": "secret-123\nX: y"}):
            with self.assertRaises(SystemExit) as caught:
                docs.c7_headers()
        self.assertNotIn("secret-123", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
