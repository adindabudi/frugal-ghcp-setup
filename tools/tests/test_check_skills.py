"""check_skills.py: budgets, frontmatter and paths of the skills and docs, on the repository and on small fakes."""
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import check_skills as cs  # noqa: E402


def fake(files):
    root = pathlib.Path(tempfile.mkdtemp())
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    return root


def skill(name, description="Does one thing.", user_only=True, body="Body.\n"):
    head = "---\nname: %s\ndescription: %s\n%s---\n" % (
        name, description, "disable-model-invocation: true\n" if user_only else "")
    return head + body


SDD = "optional/sdd/.github/skills/%s/SKILL.md"
EXTRAS = "optional/extras/.github/skills/%s/SKILL.md"


class Repository(unittest.TestCase):
    def test_this_repository_passes(self):
        self.assertEqual(cs.check(), [])


class Skills(unittest.TestCase):
    def test_a_clean_fake_passes(self):
        self.assertEqual(cs.check(fake({SDD % "flow": skill("flow"), EXTRAS % "lookup": skill("lookup", user_only=False)})), [])

    def test_name_must_match_the_folder(self):
        problems = cs.check(fake({SDD % "flow": skill("other")}))
        self.assertTrue(any("not the folder name" in p for p in problems), problems)

    def test_flow_skills_run_only_when_typed(self):
        problems = cs.check(fake({SDD % "flow": skill("flow", user_only=False)}))
        self.assertTrue(any("disable-model-invocation: true" in p for p in problems), problems)

    def test_a_model_invoked_description_is_short(self):
        problems = cs.check(fake({EXTRAS % "lookup": skill("lookup", "x" * (cs.DESCRIPTION_MAX + 1), user_only=False)}))
        self.assertTrue(any("sent with every request" in p for p in problems), problems)
        self.assertEqual(cs.check(fake({SDD % "flow": skill("flow", "x" * (cs.DESCRIPTION_MAX + 1))})), [])

    def test_budget_and_crlf(self):
        body = "a\n" * (cs.DEFAULT_BUDGET // 2)
        problems = cs.check(fake({SDD % "flow": skill("flow", body=body)}))
        self.assertTrue(any("over its budget of %d" % cs.DEFAULT_BUDGET in p for p in problems), problems)
        lf = fake({SDD % "flow": skill("flow", body="a\n" * 100)})
        crlf = fake({SDD % "flow": skill("flow", body="a\n" * 100).replace("\n", "\r\n")})
        self.assertEqual(cs.size(lf / (SDD % "flow")), cs.size(crlf / (SDD % "flow")))

    def test_no_project_names(self):
        problems = cs.check(fake({SDD % "flow": skill("flow", body="As in the quizcraft build.\n")}))
        self.assertTrue(any("tuned on" in p for p in problems), problems)


class Prompts(unittest.TestCase):
    def test_dated_prompting_in_a_skill_fails(self):
        problems = cs.check(fake({SDD % "flow": skill("flow", body="You MUST think step by step.\n")}))
        self.assertTrue(any(": emphasis: " in p for p in problems), problems)
        self.assertTrue(any(": thinking: " in p for p in problems), problems)

    def test_the_done_lines_count_as_always_on(self):
        line = "- You ran the program the way its user would, on the examples of the spec.\n"
        problems = cs.check(fake({"tools/frugal_agent_body.md": line + line}))
        self.assertTrue(any(p.startswith("tools/frugal_agent_body.md:2: repeat: ") for p in problems), problems)

    def test_a_note_does_not_fail(self):
        root = fake({SDD % "flow": skill("flow", body="Hand it to Claude Sonnet 5.5.\n")})
        self.assertEqual(cs.check(root), [])
        self.assertEqual(len(cs.notes(root)), 1)


class Docs(unittest.TestCase):
    def test_a_doc_over_the_view_limit(self):
        problems = cs.check(fake({"docs/BIG.md": "x" * (cs.VIEW_LIMIT + 1)}))
        self.assertTrue(any("docs/BIG.md" in p and "20 KB" in p for p in problems), problems)
        self.assertEqual(cs.check(fake({"CHANGELOG.md": "x" * (cs.VIEW_LIMIT + 1)})), [])

    def test_the_guide_pages_are_checked(self):
        root = fake({"site/src/install.md": "[next](every-chat.md) [gone](setup.md) `tools/frugal_init.py`\n",
                     "site/src/every-chat.md": "x\n", "tools/frugal_init.py": ""})
        self.assertEqual(cs.check(root), ["site/src/install.md: link to setup.md, which does not exist"])

    def test_always_on_budget(self):
        problems = cs.check(fake({"AGENTS.md": "x" * (cs.ALWAYS_ON["AGENTS.md"] + 1)}))
        self.assertTrue(any("in every request" in p for p in problems), problems)

    def test_links_and_paths(self):
        root = fake({"README.md": "[ok](docs/A.md) [web](https://example.com) [x](#top) [bad](docs/missing.md)\n"
                                  "`tools/run.py`, `tools/gone.py`, `tools/<name>.py` and `optional/x/*`\n",
                     "docs/A.md": "[up](../README.md#licenses)\n", "tools/run.py": ""})
        problems = cs.check(root)
        self.assertEqual(sorted(problems), ["README.md: link to docs/missing.md, which does not exist",
                                            "README.md: names `tools/gone.py`, which does not exist"])


if __name__ == "__main__":
    unittest.main()
