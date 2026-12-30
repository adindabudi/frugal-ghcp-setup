import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import build_plugins  # noqa: E402

ROOT = TOOLS.parent
PLUGINS = ROOT / "plugins"
NAME = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")


def frontmatter(path):
    """(key -> raw value) of the first --- block; enough to see what the CLI's YAML parser would see."""
    lines = path.read_text(encoding="utf-8").split("\n")
    assert lines[0] == "---", path
    values = {}
    for line in lines[1:lines.index("---", 1)]:
        key, _, value = line.partition(": ")
        values[key] = value.strip()
    return values


def plugin_dirs():
    return sorted(p for p in PLUGINS.iterdir() if p.is_dir())


class GeneratedFilesTest(unittest.TestCase):
    def test_plugins_are_what_the_add_ons_produce(self):
        self.assertEqual(build_plugins.differences(ROOT), [], "run: python3 tools/build_plugins.py")

    def test_adapting_a_skill_names_its_folder_instead_of_a_repository_path(self):
        text = "run `python3 .github/skills/docs-lookup/docs.py x`; see .github/skills/release-docs/docs_check.py"
        self.assertEqual(build_plugins.adapt_skill(text),
                         "run `python3 <folder of the docs-lookup skill>/docs.py x`; "
                         "see <folder of the release-docs skill>/docs_check.py")


class PluginShapeTest(unittest.TestCase):
    def test_there_is_a_plugin_for_every_add_on(self):
        self.assertEqual([p.name for p in plugin_dirs()], sorted(s["name"] for s in build_plugins.PLUGINS))

    def test_manifests_follow_agent_plugins_1_0(self):
        for plugin in plugin_dirs():
            manifest = json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))
            name = manifest["name"]
            self.assertEqual(name, plugin.name)
            self.assertEqual(manifest["$schema"], build_plugins.SCHEMA)
            self.assertRegex(name, NAME)
            self.assertTrue(len(name) <= 64 and "--" not in name and ".." not in name, name)
            self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$")
            self.assertTrue(manifest["description"])
            # the manifest schema is closed: anything else would be reported and ignored
            self.assertLessEqual(set(manifest), {"$schema", "name", "version", "description", "keywords"})

    def test_the_marketplace_lists_every_plugin_with_the_same_version(self):
        market = json.loads((ROOT / ".github" / "plugin" / "marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(market["name"], build_plugins.MARKETPLACE)
        listed = {p["name"]: p for p in market["plugins"]}
        self.assertEqual(sorted(listed), [p.name for p in plugin_dirs()])
        channel = build_plugins.read_channel(ROOT)
        version = channel["version"] if channel else build_plugins.read_version(ROOT)
        for plugin in plugin_dirs():
            manifest = json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))
            entry = listed[plugin.name]
            self.assertEqual((entry["version"], entry["description"]), (manifest["version"], manifest["description"]))
            self.assertEqual(entry["version"], version)
            if channel:  # a prerelease or nightly branch serves the plugins it holds
                self.assertEqual(entry["source"], "./plugins/" + plugin.name)
            else:  # main serves the stable channel: each plugin as the latest release tagged it
                self.assertEqual(entry["source"], {"source": "git-subdir", "url": build_plugins.REPO,
                                                   "ref": "v" + version, "path": "plugins/" + plugin.name})
            self.assertTrue((ROOT / "plugins" / plugin.name).is_dir())

    def test_every_hook_runs_a_script_the_plugin_ships_in_both_shells(self):
        hook_plugins = [p for p in plugin_dirs() if (p / "com.github.copilot" / "hooks" / "hooks.json").exists()]
        self.assertEqual([p.name for p in hook_plugins], ["frugal", "frugal-gate"])
        for plugin in hook_plugins:
            config = json.loads((plugin / "com.github.copilot" / "hooks" / "hooks.json").read_text(encoding="utf-8"))
            for entries in config["hooks"].values():
                for entry in entries:
                    for shell in ("bash", "powershell"):
                        match = re.search(r'\$\{PLUGIN_ROOT\}/([^"]+)"', entry[shell])
                        self.assertIsNotNone(match, (plugin.name, shell))
                        self.assertTrue((plugin / match.group(1)).is_file(), (plugin.name, match.group(1)))
                        self.assertNotIn(".github", entry[shell])
                    self.assertIn("python3", entry["bash"])
                    self.assertIn("py -3", entry["powershell"])  # python3 is only a Store stub on Windows

    def test_skills_load_and_name_their_own_folder(self):
        skills = sorted(PLUGINS.glob("*/skills/*/SKILL.md"))
        self.assertEqual(len(skills), 12)
        for skill in skills:
            values = frontmatter(skill)
            self.assertEqual(values["name"], skill.parent.name)
            self.assertTrue(values["description"])
            if not values["description"].startswith(('"', "'")):
                # an unquoted ': ' is invalid YAML and the CLI silently skips the skill
                self.assertNotIn(": ", values["description"], skill)
            self.assertNotIn(".github/skills/", skill.read_text(encoding="utf-8"), skill)

    def test_the_sdd_skills_stay_manual_so_they_cost_no_tokens(self):
        for skill in sorted(PLUGINS.glob("frugal/skills/*/SKILL.md")):
            self.assertEqual(frontmatter(skill).get("disable-model-invocation"), "true", skill)

    def test_the_frugal_plugin_holds_the_core_the_sdd_skills_and_only_the_guard_hook(self):
        frugal = PLUGINS / "frugal"
        self.assertEqual(sorted(p.name for p in (frugal / "skills").iterdir()),
                         ["adr", "change", "fix-bug", "prd-author", "prd-to-release", "release-docs", "review-change",
                          "tighten-tests"])
        hooks = json.loads((frugal / "com.github.copilot" / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        # installed machine-wide, frugal must run nothing a repository wrote: the stop hook lives in frugal-gate
        self.assertEqual(sorted(hooks), ["preToolUse"])
        self.assertIn("/scripts/guard_bash.py", hooks["preToolUse"][0]["bash"])
        self.assertEqual(sorted(p.name for p in PLUGINS.iterdir() if p.is_dir()),
                         ["frugal", "frugal-extras", "frugal-gate"])

    def test_the_gate_plugin_holds_the_stop_hook_and_its_scripts_and_no_skill(self):
        gate = PLUGINS / "frugal-gate"
        hooks = json.loads((gate / "com.github.copilot" / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(sorted(hooks), ["agentStop"])
        self.assertIn('/scripts/prd-to-release/trace.py" gate', hooks["agentStop"][0]["bash"])
        trace = gate / "scripts" / "prd-to-release" / "trace.py"
        # trace.py finds the docs check next to its own folder, as in a project's .github/skills/
        self.assertTrue((trace.parent.parent / "release-docs" / "docs_check.py").is_file())
        self.assertFalse((gate / "skills").exists(), "a skill here would show twice next to frugal's")

    def test_the_core_rule_is_an_always_on_mdc_with_the_repository_instructions(self):
        text = (PLUGINS / "frugal" / "com.github.copilot" / "rules" / "frugal.mdc").read_text(encoding="utf-8")
        head = text.split("---")[1]
        self.assertIn("alwaysApply: true", head)
        self.assertIn("description:", head)
        for line in (ROOT / ".github" / "copilot-instructions.md").read_text(encoding="utf-8").splitlines():
            if line.startswith("- "):
                self.assertIn(line, text)


class PluginCopiesRunTest(unittest.TestCase):
    """The scripts as the plugin ships them, run the way a hook runs them: JSON on stdin."""

    def run_hook(self, script, stdin, *args, **env):
        with tempfile.TemporaryDirectory() as tmp:
            settings = dict(os.environ, TMPDIR=tmp, TEMP=tmp, TMP=tmp, GUARD_MODE="regex", **env)
            # -B: do not leave bytecode inside the plugin folder
            return subprocess.run([sys.executable, "-B", str(PLUGINS / script), *args], input=stdin, capture_output=True,
                                  text=True, env=settings, cwd=tmp)

    def test_the_guard_denies_a_catastrophic_command_and_leaves_a_harmless_one(self):
        def event(command):
            return json.dumps({"toolName": "bash", "toolArgs": json.dumps({"command": command})})
        denied = self.run_hook("frugal/scripts/guard_bash.py", event("rm -rf /"))
        self.assertEqual(denied.returncode, 0)
        self.assertEqual(json.loads(denied.stdout)["permissionDecision"], "deny")
        allowed = self.run_hook("frugal/scripts/guard_bash.py", event("echo hello"))
        self.assertEqual((allowed.returncode, allowed.stdout), (0, ""))

    def test_the_trace_gate_runs_and_answers_in_the_hook_format(self):
        # no PRD and code changed: with TRACE_GENERIC=1 the gate asks for one generic self-review, as a Stop-hook block
        with tempfile.TemporaryDirectory() as project:
            out = self.run_hook("frugal-gate/scripts/prd-to-release/trace.py",
                                json.dumps({"cwd": project, "sessionId": "t1"}), "gate", TRACE_GENERIC="1")
            self.assertEqual(out.returncode, 0, out.stderr)
            answer = json.loads(out.stdout)
            self.assertEqual(answer["decision"], "block")
            self.assertTrue(answer["reason"].startswith("Before you finish"))


if __name__ == "__main__":
    unittest.main()
