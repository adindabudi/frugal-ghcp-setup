import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import frugal_init  # noqa: E402

ROOT = TOOLS.parent
MARKET = "frugal-ghcp-setup"


class InitTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = pathlib.Path(tmp.name)

    def run_init(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = frugal_init.main(["--project", str(self.project), *args])
        return code, out.getvalue()

    def settings(self, name="settings.json"):
        return json.loads((self.project / ".github" / "copilot" / name).read_text(encoding="utf-8"))

    def tree(self):
        return {p.relative_to(self.project).as_posix(): p.read_bytes() for p in self.project.rglob("*") if p.is_file()}


class PluginModeTest(InitTest):
    def test_a_github_marketplace_goes_to_the_committed_settings(self):
        self.assertEqual(self.run_init("--use", "core,guard", "--marketplace", "octo/frugal")[0], 0)
        data = self.settings()
        self.assertEqual(data["extraKnownMarketplaces"], {MARKET: {"source": {"source": "github", "repo": "octo/frugal"}}})
        self.assertEqual(data["enabledPlugins"], {"frugal@" + MARKET: True})
        self.assertFalse((self.project / ".gitignore").exists())

    def test_a_ref_is_kept(self):
        self.run_init("--marketplace", "octo/frugal#v1.2")
        self.assertEqual(self.settings()["extraKnownMarketplaces"][MARKET]["source"],
                         {"source": "github", "repo": "octo/frugal", "ref": "v1.2"})

    def test_a_local_folder_is_personal_so_it_goes_to_the_ignored_local_file(self):
        self.run_init("--use", "core")
        source = self.settings("settings.local.json")["extraKnownMarketplaces"][MARKET]["source"]
        self.assertEqual(source, {"source": "directory", "path": str(ROOT.resolve())})
        self.assertFalse((self.project / ".github" / "copilot" / "settings.json").exists())
        self.run_init("--use", "core")
        ignored = (self.project / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertEqual(ignored.count(".github/copilot/settings.local.json"), 1)

    def test_shared_can_be_forced_for_a_folder_source(self):
        self.run_init("--shared")
        self.assertIn("enabledPlugins", self.settings())

    def test_other_keys_survive_and_a_second_run_changes_nothing(self):
        path = self.project / ".github" / "copilot" / "settings.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"model": "x", "enabledPlugins": {"other@elsewhere": True},
                                    "extraKnownMarketplaces": {"elsewhere": {"source": {"source": "github", "repo": "a/b"}}}}))
        self.run_init("--use", "core", "--marketplace", "octo/frugal")
        data = self.settings()
        self.assertEqual(data["model"], "x")
        self.assertEqual(sorted(data["enabledPlugins"]), ["frugal@" + MARKET, "other@elsewhere"])
        self.assertEqual(sorted(data["extraKnownMarketplaces"]), ["elsewhere", MARKET])
        before = self.tree()
        self.run_init("--use", "core", "--marketplace", "octo/frugal")
        self.assertEqual(self.tree(), before)

    def test_a_settings_file_that_is_not_plain_json_is_left_alone(self):
        path = self.project / ".github" / "copilot" / "settings.json"
        path.parent.mkdir(parents=True)
        path.write_text('{\n  // my comment\n  "model": "x"\n}\n')
        with self.assertRaises(SystemExit):
            self.run_init("--marketplace", "octo/frugal")
        self.assertIn("// my comment", path.read_text())

    def test_dry_run_writes_nothing(self):
        code, out = self.run_init("--use", "core,guard", "--marketplace", "octo/frugal", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("would write .github/copilot/settings.json", out)
        self.assertEqual(self.tree(), {})

    def test_an_unknown_add_on_is_refused(self):
        code, out = self.run_init("--use", "core,nope")
        self.assertEqual(code, 2)
        self.assertIn("choose from", out)
        self.assertEqual(self.tree(), {})

    def test_a_bad_marketplace_is_refused(self):
        with self.assertRaises(SystemExit):
            self.run_init("--marketplace", "not a source")

    def test_core_sdd_and_guard_are_one_plugin_and_sdd_brings_the_gate_plugin(self):
        code, out = self.run_init("--use", "core,sdd", "--marketplace", "octo/frugal")
        self.assertEqual(code, 0)
        self.assertIn("The frugal plugin holds core, sdd, guard together", out)
        self.assertIn("sdd turns on the trace-gate stop hook in this project", out)
        self.assertEqual(sorted(self.settings()["enabledPlugins"]), ["frugal-gate@" + MARKET, "frugal@" + MARKET])
        self.assertNotIn("holds", self.run_init("--use", "core,sdd,trace-gate,guard,extras", "--marketplace", "octo/frugal")[1])
        self.assertEqual(sorted(self.settings()["enabledPlugins"]),
                         ["frugal-extras@" + MARKET, "frugal-gate@" + MARKET, "frugal@" + MARKET])

    def test_no_gate_leaves_the_gate_plugin_off_on_the_plugin_route_too(self):
        code, out = self.run_init("--use", "core,sdd", "--marketplace", "octo/frugal", "--no-gate")
        self.assertEqual(code, 0)
        self.assertNotIn("trace-gate", out)
        self.assertEqual(sorted(self.settings()["enabledPlugins"]), ["frugal@" + MARKET])

    def test_a_committed_hook_plugin_points_the_cloud_agent_to_the_files_route(self):
        out = self.run_init("--use", "core,sdd", "--marketplace", "octo/frugal")[1]
        self.assertIn("the plugins' guard-bash and trace-gate hooks may not run there", out)
        self.assertIn("For the cloud agent use --via files instead", out)
        self.assertNotIn("Cloud agent:", self.run_init("--use", "extras", "--marketplace", "octo/frugal")[1])
        self.assertNotIn("Cloud agent:", self.run_init("--use", "core,guard")[1])


class FilesModeTest(InitTest):
    def test_the_core_rules_are_merged_between_markers_and_user_text_stays(self):
        path = self.project / ".github" / "copilot-instructions.md"
        path.parent.mkdir(parents=True)
        path.write_text("# My project\n\n- Use tabs.\n")
        self.run_init("--via", "files", "--use", "core")
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# My project\n\n- Use tabs.\n"))
        self.assertEqual(text.count(frugal_init.START), 1)
        for line in (ROOT / ".github" / "copilot-instructions.md").read_text(encoding="utf-8").splitlines():
            if line.startswith("- "):
                self.assertIn(line, text)
        before = self.tree()
        self.run_init("--via", "files", "--use", "core")
        self.assertEqual(self.tree(), before)

    def test_the_rules_are_replaced_not_duplicated_when_they_change(self):
        path = self.project / ".github" / "copilot-instructions.md"
        path.parent.mkdir(parents=True)
        path.write_text("intro\n\n%s\nold rule\n%s\n\noutro\n" % (frugal_init.START, frugal_init.END))
        self.run_init("--via", "files", "--use", "core")
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("old rule", text)
        self.assertTrue(text.startswith("intro\n\n") and text.rstrip().endswith("outro"))
        self.assertEqual(text.count(frugal_init.START), 1)

    def test_skills_keep_their_repository_paths_and_hooks_get_their_scripts(self):
        self.run_init("--via", "files", "--use", "sdd,extras,guard")
        skills = self.project / ".github" / "skills"
        self.assertIn(".github/skills/prd-to-release/trace.py", (skills / "prd-to-release" / "SKILL.md").read_text(encoding="utf-8"))
        for path in ("release-docs/docs_check.py", "docs-lookup/docs.py", "figma-export/figma.py"):
            self.assertTrue((skills / path).is_file(), path)
        self.assertTrue((self.project / ".github" / "hooks" / "guard-bash.json").is_file())
        self.assertTrue((self.project / ".github" / "hooks" / "scripts" / "guard_bash.py").is_file())

    def test_the_trace_gate_pulls_in_the_sdd_files_it_needs(self):
        code, out = self.run_init("--via", "files", "--use", "trace-gate")
        self.assertEqual(code, 0)
        self.assertIn("adding sdd", out)
        self.assertTrue((self.project / ".github" / "skills" / "prd-to-release" / "trace.py").is_file())
        self.assertTrue((self.project / ".github" / "hooks" / "trace-gate.json").is_file())

    def test_sdd_brings_the_trace_gate_and_no_gate_leaves_it_off(self):
        hook = self.project / ".github" / "hooks" / "trace-gate.json"
        self.assertEqual(self.run_init("--via", "files", "--use", "sdd", "--no-gate")[0], 0)
        self.assertTrue((self.project / ".github" / "skills" / "prd-to-release" / "trace.py").is_file())
        self.assertFalse(hook.exists())
        code, out = self.run_init("--via", "files", "--use", "sdd")
        self.assertEqual(code, 0)
        self.assertIn("sdd turns on the trace-gate stop hook", out)
        self.assertTrue(hook.is_file())

    def test_dry_run_writes_nothing(self):
        code, out = self.run_init("--via", "files", "--use", "core,sdd,guard", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("would write .github/copilot-instructions.md", out)
        self.assertIn("would enable the guard-bash hook", out)
        self.assertEqual(self.tree(), {})


class StackNoteTest(InitTest):
    NOTE = ".github/instructions/frugal-stack.instructions.md"

    def test_stack_writes_the_note_and_brings_the_skill_it_points_to(self):
        (self.project / "requirements.txt").write_text("fastapi==0.115.6\npytest==8.3.4\n", encoding="utf-8")
        code, out = self.run_init("--via", "files", "--use", "core", "--stack")
        self.assertEqual(code, 0)
        self.assertIn("adding extras", out)
        tree = self.tree()
        self.assertIn(".github/skills/docs-lookup/stack.py", tree)
        self.assertIn(".github/skills/docs-lookup/stack_detect.py", tree)
        note = tree[self.NOTE].decode("utf-8")
        self.assertIn("fastapi 0.115.6", note)
        self.assertTrue(note.startswith('---\napplyTo: "**"\n---\n'))
        self.assertEqual(self.run_init("--via", "files", "--use", "core", "--stack")[0], 0)
        self.assertEqual(self.tree(), tree)

    def test_in_plugin_mode_the_note_is_a_project_file_and_extras_is_enabled(self):
        (self.project / "go.mod").write_text("module x\n\ngo 1.23\n\nrequire github.com/gin-gonic/gin v1.10.0\n", encoding="utf-8")
        self.run_init("--use", "core", "--stack", "--marketplace", "octo/frugal")
        self.assertIn("frugal-extras@" + MARKET, self.settings()["enabledPlugins"])
        self.assertIn("gin 1.10.0", (self.project / self.NOTE).read_text(encoding="utf-8"))

    def test_nothing_is_written_when_no_manifest_is_found(self):
        code, out = self.run_init("--via", "files", "--use", "core", "--stack")
        self.assertEqual(code, 0)
        self.assertIn("no stack note written", out)
        self.assertNotIn(self.NOTE, self.tree())

    def test_dry_run_says_what_it_would_write(self):
        (self.project / "package.json").write_text('{"name": "x", "dependencies": {"react": "18.3.1"}}', encoding="utf-8")
        code, out = self.run_init("--via", "files", "--use", "core", "--stack", "--dry-run")
        self.assertIn("would write " + self.NOTE, out)
        self.assertEqual(self.tree(), {"package.json": self.tree()["package.json"]})



class DoneLinesTest(InitTest):
    PATH = ".github/copilot-instructions.md"

    def body(self):
        return (TOOLS / "frugal_agent_body.md").read_text(encoding="utf-8").strip()

    def text(self):
        return (self.project / self.PATH).read_text(encoding="utf-8")

    def test_without_done_no_instructions_are_written_in_plugin_mode(self):
        self.run_init("--use", "core", "--marketplace", "octo/frugal")
        self.assertNotIn(self.PATH, self.tree())

    def test_plugin_mode_writes_the_agent_body_verbatim_between_its_markers(self):
        code, out = self.run_init("--use", "core", "--marketplace", "octo/frugal", "--done")
        self.assertEqual(code, 0)
        self.assertIn("ignores a picked agent", out)
        self.assertEqual(self.text(), "%s\n%s\n%s\n" % (frugal_init.DONE_START, self.body(), frugal_init.DONE_END))
        self.assertNotIn(frugal_init.START, self.text())
        before = self.tree()
        self.run_init("--use", "core", "--marketplace", "octo/frugal", "--done")
        self.assertEqual(self.tree(), before)

    def test_the_body_is_the_one_the_plugin_agent_carries(self):
        agent = (ROOT / "plugins" / "frugal" / "com.github.copilot" / "agents" / "Frugal.agent.md").read_text(encoding="utf-8")
        self.assertIn(self.body(), agent)

    def test_files_mode_puts_the_core_rules_first_and_keeps_user_text(self):
        path = self.project / self.PATH
        path.parent.mkdir(parents=True)
        path.write_text("# My project\n\n- Use tabs.\n")
        self.run_init("--via", "files", "--use", "core", "--done")
        text = self.text()
        self.assertTrue(text.startswith("# My project\n\n- Use tabs.\n"))
        self.assertLess(text.index(frugal_init.END), text.index(frugal_init.DONE_START))
        self.assertEqual(text.count(frugal_init.DONE_START), 1)
        self.assertIn(self.body(), text)
        before = self.tree()
        self.run_init("--via", "files", "--use", "core", "--done")
        self.assertEqual(self.tree(), before)

    def test_core_rules_added_later_go_above_the_done_lines(self):
        self.run_init("--use", "core", "--marketplace", "octo/frugal", "--done")
        self.run_init("--via", "files", "--use", "core")
        text = self.text()
        self.assertLess(text.index(frugal_init.END), text.index(frugal_init.DONE_START))
        self.assertEqual(text.count(frugal_init.START), 1)
        self.assertEqual(text.count(frugal_init.DONE_START), 1)

    def test_old_done_lines_are_replaced_and_the_rest_stays(self):
        path = self.project / self.PATH
        path.parent.mkdir(parents=True)
        path.write_text("intro\n\n%s\nold done\n%s\n\noutro\n" % (frugal_init.DONE_START, frugal_init.DONE_END))
        self.run_init("--via", "files", "--use", "sdd", "--done")
        text = self.text()
        self.assertNotIn("old done", text)
        self.assertIn(self.body(), text)
        self.assertTrue(text.startswith("intro\n\n") and text.rstrip().endswith("outro"))
        self.assertNotIn(frugal_init.START, text)

    def test_dry_run_writes_nothing(self):
        code, out = self.run_init("--use", "core", "--marketplace", "octo/frugal", "--done", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("would write " + self.PATH, out)
        self.assertEqual(self.tree(), {})

if __name__ == "__main__":
    unittest.main()
