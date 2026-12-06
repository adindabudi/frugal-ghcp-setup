import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import copilot_frugal  # noqa: E402

# What frugal_models.py picks from the bundled snapshot of the model list (tools/model_catalog.json).
LUNA = ["--model", "gpt-6-luna"]


def stub(env):
    return "gpt-6-luna"


class BuildArgsTest(unittest.TestCase):
    def build(self, args, servers=None, **env):
        with tempfile.TemporaryDirectory() as home:
            if servers is not None:
                config = {"mcpServers": {name: {"command": "x"} for name in servers}}
                (pathlib.Path(home) / "mcp-config.json").write_text(json.dumps(config))
            return copilot_frugal.build_args(args, dict(env, COPILOT_HOME=home), choose=stub)

    def test_adds_the_low_cost_model(self):
        self.assertEqual(self.build(["-p", "hi"]), LUNA + ["-p", "hi"])

    def test_leaves_the_mcp_servers_as_configured(self):
        self.assertEqual(self.build(["-p", "hi"], servers=["context7", "playwright"]), LUNA + ["-p", "hi"])

    def test_own_model_wins(self):
        self.assertEqual(self.build(["--model", "claude-haiku-5.5"]), ["--model", "claude-haiku-5.5"])

    def test_own_model_with_an_equals_sign_wins_too(self):
        self.assertEqual(self.build(["--model=claude-haiku-5.5"]), ["--model=claude-haiku-5.5"])

    def test_the_default_model_can_be_changed(self):
        self.assertEqual(self.build([], COPILOT_FRUGAL_MODEL="gpt-6-sol")[:2], ["--model", "gpt-6-sol"])

    def test_the_model_comes_from_the_chooser_not_from_a_constant(self):
        argv = copilot_frugal.build_args([], {"COPILOT_HOME": "/nonexistent"}, choose=lambda env: "gpt-6.1-luna")
        self.assertEqual(argv[:2], ["--model", "gpt-6.1-luna"])

    def test_no_low_cost_model_stops_with_a_message(self):
        def none(env):
            raise RuntimeError("no enabled model in price category 'low'")
        with self.assertRaises(RuntimeError):
            copilot_frugal.build_args([], {"COPILOT_HOME": "/nonexistent"}, choose=none)


class LauncherTest(unittest.TestCase):
    """The real launchers against a stand-in copilot that prints its arguments, one per line, and exits with FAKE_EXIT."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)
        script = self.tmp / "fake_copilot.py"
        script.write_text("import os, sys\nprint('\\n'.join(sys.argv[1:]))\nsys.exit(int(os.environ.get('FAKE_EXIT', '0')))\n")
        if os.name == "nt":
            self.fake = self.tmp / "copilot.cmd"
            self.fake.write_text('@echo off\r\n"%s" "%s" %%*\r\n' % (sys.executable, script))
        else:
            self.fake = self.tmp / "copilot"
            self.fake.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, script))
            self.fake.chmod(0o755)
        (self.tmp / "home").mkdir()

    def run_launcher(self, command, *args, **env):
        settings = {k: v for k, v in os.environ.items() if not k.startswith(("COPILOT_FRUGAL_", "FRUGAL_"))}
        settings.update(COPILOT_BIN=str(self.fake), COPILOT_HOME=str(self.tmp / "home"),
                        FRUGAL_CACHE_DIR=str(self.tmp / "cache"), **env)
        return subprocess.run(list(command) + list(args), capture_output=True, text=True, env=settings)

    def check(self, command):
        out = self.run_launcher(command, "-p", "two words")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.splitlines(), LUNA + ["-p", "two words"])

    def test_python_entry_point(self):
        self.check([sys.executable, str(TOOLS / "copilot_frugal.py")])

    @unittest.skipIf(os.name == "nt", "the sh shim")
    def test_sh_shim(self):
        self.check(["sh", str(TOOLS / "copilot-frugal")])

    @unittest.skipIf(os.name == "nt", "a symlink needs no privilege on POSIX only")
    def test_sh_shim_through_a_symlink(self):
        link = self.tmp / "copilot-frugal"
        link.symlink_to(TOOLS / "copilot-frugal")
        self.check(["sh", str(link)])

    @unittest.skipUnless(os.name == "nt", "the Windows shim")
    def test_cmd_shim(self):
        self.check([str(TOOLS / "copilot-frugal.cmd")])

    @unittest.skipUnless(os.name == "nt", "the Windows shim")
    def test_cmd_shim_runs_nothing_from_the_current_folder(self):
        # cmd.exe looks in the current folder before PATH unless told not to; a cloned project can plant these
        project = self.tmp / "project"
        project.mkdir()
        for name in ("where.bat", "py.bat", "python.bat", "where.cmd", "py.cmd", "python.cmd"):
            (project / name).write_text("@echo PLANTED\r\n@exit /b 7\r\n")
        settings = {k: v for k, v in os.environ.items() if k != "NoDefaultCurrentDirectoryInExePath"}
        settings.update(COPILOT_BIN=str(self.fake), COPILOT_HOME=str(self.tmp / "home"),
                        FRUGAL_CACHE_DIR=str(self.tmp / "cache"))
        out = subprocess.run([str(TOOLS / "copilot-frugal.cmd"), "-p", "x"], capture_output=True, text=True,
                             env=settings, cwd=str(project))
        self.assertNotIn("PLANTED", out.stdout + out.stderr)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_without_a_model_list_the_bundled_snapshot_is_used_and_said(self):
        out = self.run_launcher([sys.executable, str(TOOLS / "copilot_frugal.py")], "-p", "x")
        self.assertEqual(out.stdout.splitlines()[:2], LUNA[:2])
        self.assertIn("bundled snapshot", out.stderr)

    def test_frugal_model_fixes_the_model(self):
        out = self.run_launcher([sys.executable, str(TOOLS / "copilot_frugal.py")], "-p", "x", FRUGAL_MODEL="claude-haiku-5.5")
        self.assertEqual(out.stdout.splitlines()[:2], ["--model", "claude-haiku-5.5"])

    def test_the_exit_code_of_copilot_is_passed_on(self):
        out = self.run_launcher([sys.executable, str(TOOLS / "copilot_frugal.py")], FAKE_EXIT="3")
        self.assertEqual(out.returncode, 3)

    def test_a_missing_copilot_is_reported(self):
        settings = dict(os.environ, COPILOT_BIN=str(self.tmp / "no-such-copilot"))
        out = subprocess.run([sys.executable, str(TOOLS / "copilot_frugal.py")], capture_output=True, text=True, env=settings)
        self.assertEqual(out.returncode, 127)
        self.assertIn("cannot find", out.stderr)


if __name__ == "__main__":
    unittest.main()
