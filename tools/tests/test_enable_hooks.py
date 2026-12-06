import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import enable_hooks  # noqa: E402


class EnableHooksTest(unittest.TestCase):
    def test_optional_hooks_are_not_loaded_by_default(self):
        loaded = [p.name for p in (ROOT / ".github" / "hooks").glob("*.json")]
        self.assertEqual(loaded, [])
        self.assertEqual(enable_hooks.available(), ["guard-bash", "stop-check", "trace-gate"])

    def test_project_install_keeps_relative_paths_copies_the_scripts_and_can_be_removed(self):
        with tempfile.TemporaryDirectory() as project:
            self.assertEqual(enable_hooks.main(["enable", "guard-bash", "--project", project]), 0)
            written = pathlib.Path(project) / ".github" / "hooks" / "guard-bash.json"
            entry = json.loads(written.read_text())["hooks"]["preToolUse"][0]
            self.assertIn(".github/hooks/scripts/guard_bash.py", entry["bash"])
            for script in ("guard_bash.py", "guard_rules.py", "decision.py"):
                self.assertTrue((pathlib.Path(project) / ".github" / "hooks" / "scripts" / script).exists(), script)
            self.assertEqual(enable_hooks.main(["disable", "guard-bash", "--project", project]), 0)
            self.assertFalse(written.exists())

    def test_the_trace_gate_needs_no_hook_scripts(self):
        with tempfile.TemporaryDirectory() as project:
            self.assertEqual(enable_hooks.main(["enable", "trace-gate", "--project", project]), 0)
            self.assertFalse((pathlib.Path(project) / ".github" / "hooks" / "scripts").exists())

    def test_the_stop_check_gets_a_checks_file_that_a_second_enable_keeps(self):
        with tempfile.TemporaryDirectory() as project:
            self.assertEqual(enable_hooks.main(["enable", "stop-check", "--project", project]), 0)
            hooks = pathlib.Path(project) / ".github" / "hooks"
            self.assertTrue((hooks / "scripts" / "stop_check.py").exists())
            checks = hooks / "stop-checks.txt"
            self.assertTrue(checks.read_text().startswith("# Checks that .github/hooks/scripts/stop_check.py runs"))
            checks.write_text("{python} check.py {base} {head}\n")
            self.assertEqual(enable_hooks.main(["enable", "stop-check", "--project", project]), 0)
            self.assertEqual(checks.read_text(), "{python} check.py {base} {head}\n")
            self.assertEqual(enable_hooks.main(["disable", "stop-check", "--project", project]), 0)
            self.assertFalse((hooks / "stop-check.json").exists())
            self.assertTrue(checks.exists())

    def test_user_install_points_at_this_checkout(self):
        config = enable_hooks.prepared("guard-bash", user=True)
        entry = config["hooks"]["preToolUse"][0]
        self.assertTrue(entry["bash"].startswith('python3 "' + str(ROOT)))
        self.assertNotIn("cwd", entry)

    def test_the_trace_gate_is_never_a_user_hook(self):
        with mock.patch.object(enable_hooks, "target_dir") as target:
            self.assertEqual(enable_hooks.main(["enable", "trace-gate", "--user"]), 2)
        target.assert_not_called()

    def test_the_stop_check_is_never_a_user_hook(self):
        # it runs the commands each repository lists, so machine-wide it would run any repository's list as you
        with mock.patch.object(enable_hooks, "target_dir") as target:
            self.assertEqual(enable_hooks.main(["enable", "stop-check", "--user"]), 2)
            self.assertEqual(enable_hooks.main(["enable", "guard-bash", "stop-check", "--user"]), 2)
        target.assert_not_called()

    def test_unknown_name_is_refused(self):
        p = subprocess.run([sys.executable, str(ROOT / "tools" / "enable_hooks.py"), "enable", "nope"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)

    def test_every_optional_hook_script_exists(self):
        """Project paths map to this checkout: hook scripts to optional/hooks/scripts, skills to the SDD add-on."""
        for name in enable_hooks.available():
            config = json.loads((enable_hooks.OPTIONAL / (name + ".json")).read_text())
            for entries in config["hooks"].values():
                for entry in entries:
                    script = next(word for word in entry["bash"].split() if word.endswith(".py"))
                    script = script.replace(".github/hooks/scripts/", "optional/hooks/scripts/")
                    script = script.replace(".github/skills/", "optional/sdd/.github/skills/")
                    self.assertTrue((ROOT / script).exists(), script)


if __name__ == "__main__":
    unittest.main()
