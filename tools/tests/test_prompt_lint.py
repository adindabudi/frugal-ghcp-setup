"""prompt_lint.py: dated prompting habits in prompt files, on small fakes, with no model call."""
import contextlib
import io
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import prompt_lint as pl  # noqa: E402


def files(tree):
    root = pathlib.Path(tempfile.mkdtemp())
    for name, text in tree.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    return root


def lint(text, always=False, name="SKILL.md"):
    root = files({name: text})
    path = root / name
    return pl.audit([path] if always else [], [] if always else [path], root)


def rules(found):
    return [(f.rule, f.line) for f in found]


class Phrases(unittest.TestCase):
    def test_shouted_rules(self):
        found = lint("Use the tool.\nYou MUST run it and NEVER skip it!!\n")
        self.assertEqual(rules(found), [("emphasis", 2)])
        self.assertEqual(found[0].level, "fix")
        self.assertIn('"MUST", "NEVER", "!!"', found[0].message)
        self.assertEqual(lint("You must run it. Never skip it. HTTPS, JSON and the CLI are fine.\n"), [])

    def test_thinking_scaffolds(self):
        for text in ("Think step by step before you answer.", "Use a <scratchpad> first.", "Think harder about it.",
                     "Don't overthink the plan.", "Use a scratchpad for the plan."):
            self.assertEqual(rules(lint(text + "\n")), [("thinking", 1)], text)
        for text in ("Think thoroughly about the edge cases.", "Implementing chain-of-thought or few-shot prompts.",
                     "Keep a scratchpad.md with the open questions."):
            self.assertEqual(lint(text + "\n"), [], text)

    def test_verification_rituals(self):
        for text in ("Double-check everything before you reply.", "Check your work.", "Verify it all again.",
                     "Make sure everything works."):
            self.assertEqual(rules(lint(text + "\n")), [("ritual", 1)], text)
        self.assertIn("1 of 24", lint("Check your work.\n")[0].message)
        for text in ("Run the test command and read the first failing line.",
                     "A citation is what lets a reviewer check your work.",
                     "You check your work by rendering PNGs and comparing them."):
            self.assertEqual(lint(text + "\n"), [], text)

    def test_boosters_and_personas(self):
        self.assertEqual(rules(lint("Be maximally thorough. Don't be lazy.\n")), [("booster", 1)])
        for text in ("You are a world-class engineer.", "Act as an elite security researcher.",
                     "My job depends on this."):
            self.assertEqual(rules(lint(text + "\n")), [("persona", 1)], text)
        for text in ("You are a code reviewer for this repository.", "You are an expert Go reviewer.",
                     "It has to be exhaustively right.",
                     "The bar: world-class references for each register.", "Use the cache as the best default."):
            self.assertEqual(lint(text + "\n"), [], text)

    def test_a_mention_is_not_an_instruction(self):
        text = ('A generic "check your work" fixed 1 of 24, and a \'double-check\' turn none.\n'
                "Run `MUST_PASS=1 make test`, which prints `NEVER`.\n"
                "If you find yourself writing ALWAYS or NEVER in all caps, explain the reason instead.\n"
                "```\nYou MUST think step by step.\n```\n")
        self.assertEqual(lint(text), [])

    def test_the_frontmatter_is_routing_text(self):
        text = "---\nname: x\ndescription: ALWAYS use this for PRDs. Think step by step.\nmodel: gpt-6-luna\n---\nBody.\n"
        self.assertEqual(lint(text), [])

    def test_a_named_model_is_a_note(self):
        found = lint("Hand the review to Claude Sonnet 5.5 or gpt-6-luna.\n")
        self.assertEqual([(f.rule, f.line, f.level) for f in found], [("model", 1, "note")])
        self.assertIn('"Claude Sonnet 5.5"', found[0].message)
        self.assertEqual(lint("Claude Code reads AGENTS.md.\n"), [])


class Repeats(unittest.TestCase):
    RULE = "Read a big file in parts with rg and then view only that range of lines."

    def test_a_repeat_in_an_always_on_file_is_to_fix(self):
        found = lint("%s\nOther text.\n%s\n" % (self.RULE, self.RULE), always=True, name="AGENTS.md")
        self.assertEqual([(f.rule, f.line, f.level) for f in found], [("repeat", 3, "fix")])
        self.assertIn("repeats line 1", found[0].message)

    def test_a_repeat_in_a_skill_is_a_note(self):
        found = lint("%s\nOther text.\n%s\n" % (self.RULE, self.RULE))
        self.assertEqual([(f.rule, f.line, f.level) for f in found], [("repeat", 3, "note")])

    def test_a_skill_that_repeats_an_always_on_file(self):
        root = files({"AGENTS.md": self.RULE + "\n", ".github/skills/a/SKILL.md": "Intro.\n" + self.RULE + "\n"})
        found = pl.audit([root / "AGENTS.md"], [root / ".github/skills/a/SKILL.md"], root)
        self.assertEqual([(f.path, f.line, f.level) for f in found], [(".github/skills/a/SKILL.md", 2, "note")])
        self.assertIn("AGENTS.md:1", found[0].message)

    def test_two_always_on_files_that_say_the_same(self):
        root = files({"AGENTS.md": self.RULE + "\n", ".github/copilot-instructions.md": "Hi.\n" + self.RULE + "\n"})
        found = pl.audit([root / "AGENTS.md", root / ".github/copilot-instructions.md"], [], root)
        self.assertEqual([(f.path, f.line, f.level) for f in found], [(".github/copilot-instructions.md", 2, "fix")])

    def test_short_phrases_and_code_do_not_count(self):
        text = ("Run `trace.py check` now.\nRun `trace.py lint` now.\nKeep it small.\nKeep it small.\n"
                "Use `a` `b` `c` `d` `e` with `f` here.\nUse `a` `b` `c` `d` `e` with `f` here.\n")
        self.assertEqual(lint(text, always=True, name="AGENTS.md"), [])


class Together(unittest.TestCase):
    def test_brevity_and_completeness_in_files_that_load_together(self):
        root = files({"AGENTS.md": "Be concise.\n", ".github/skills/a/SKILL.md": "Be comprehensive in the report.\n",
                      ".github/skills/b/SKILL.md": "Keep the report short.\n"})
        found = pl.audit([root / "AGENTS.md"], [root / ".github/skills/a/SKILL.md",
                                                root / ".github/skills/b/SKILL.md"], root)
        self.assertEqual([(f.path, f.rule, f.level) for f in found], [(".github/skills/a/SKILL.md", "clash", "note")])
        self.assertIn("AGENTS.md:1", found[0].message)

    def test_examples_in_an_always_on_file(self):
        text = "Format:\n```\na\n```\nAnother:\n```\nb\n```\n<example>c</example>\n"
        found = lint(text, always=True, name="copilot-instructions.md")
        self.assertEqual([(f.rule, f.level) for f in found], [("examples", "note")])
        self.assertIn("3 examples", found[0].message)
        self.assertEqual(lint(text), [])


class Command(unittest.TestCase):
    def project(self):
        return files({".github/copilot-instructions.md": "Reply in the user's language.\n",
                      ".github/instructions/py.instructions.md": "---\napplyTo: '**/*.py'\n---\nUse pytest.\n",
                      ".github/skills/a/SKILL.md": "---\nname: a\n---\nYou MUST think step by step.\n",
                      ".github/agents/x.agent.md": "Review the diff.\n", "docs/notes.md": "Be maximally thorough.\n"})

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pl.main(list(args))
        return code, out.getvalue()

    def test_collects_what_copilot_loads(self):
        always, demand = pl.collect([self.project()])
        self.assertEqual(sorted(p.name for p in always), ["copilot-instructions.md", "py.instructions.md"])
        self.assertEqual(sorted(p.name for p in demand), ["SKILL.md", "x.agent.md"])

    def test_findings_and_exit_code(self):
        code, out = self.run_main(str(self.project()))
        self.assertEqual(code, 1)
        self.assertIn(".github/skills/a/SKILL.md:4: emphasis: ", out)
        self.assertIn(".github/skills/a/SKILL.md:4: thinking: ", out)
        self.assertTrue(out.endswith("2 to fix, 0 notes, in 4 files\n"), out)

    def test_notes_fail_only_with_strict(self):
        root = files({"AGENTS.md": "Ask Claude Opus 5.5 when you are stuck.\n"})
        code, out = self.run_main(str(root))
        self.assertEqual(code, 0)
        self.assertIn("AGENTS.md:1: model (note): ", out)
        self.assertEqual(self.run_main(str(root), "--strict")[0], 1)
        empty = files({"README.md": "Be maximally thorough.\n"})
        self.assertEqual(self.run_main(str(empty)), (0, "no prompt files in %s\n" % empty))

    def test_your_own_files(self):
        home = files({".copilot/copilot-instructions.md": "a\n", ".copilot/agents/a.agent.md": "b\n",
                      ".copilot/skills/s/SKILL.md": "c\n", ".agents/skills/t/SKILL.md": "d\n"})
        found = [p.relative_to(home).as_posix() for p in pl.user_files(env={}, home=home)]
        self.assertEqual(found, [".copilot/copilot-instructions.md", ".copilot/agents/a.agent.md",
                                 ".copilot/skills/s/SKILL.md", ".agents/skills/t/SKILL.md"])
        other = files({"copilot-instructions.md": "e\n"})
        self.assertEqual(pl.user_files(env={"COPILOT_HOME": str(other)}, home=home)[0], other / "copilot-instructions.md")
        always, demand = pl.collect([], user=True, env={}, home=home)
        self.assertEqual((len(always), len(demand)), (1, 3))


if __name__ == "__main__":
    unittest.main()
