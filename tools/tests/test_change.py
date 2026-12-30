import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHANGE = ROOT / "optional" / "sdd" / ".github" / "skills" / "change" / "change.py"
_spec = importlib.util.spec_from_file_location("change_py", str(CHANGE))
change = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(change)

TEST_CMD = "Test command: \"%s\" -m unittest discover -s tests" % sys.executable
CALC = "def add(a, b):\n    return a + b\n"
TESTS = ("import os\nimport sys\nimport unittest\n\n"
         "sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
         "from calc import add  # noqa: E402\n\n\nclass Add(unittest.TestCase):\n"
         "    def test_add(self):\n        self.assertEqual(add(1, 2), 3)\n\n"
         "    def test_add_negative(self):\n        self.assertEqual(add(-1, -2), -3)\n")
SUB = CALC + "\n\ndef sub(a, b):\n    return a - b\n"
SUB_TEST = ("\n\nclass Sub(unittest.TestCase):\n    def test_sub(self):\n        from calc import sub\n"
            "        self.assertEqual(sub(3, 1), 2)\n")


def env():
    e = dict(os.environ)
    for name in ("TRACE_TEST_CMD", "TRACE_EXAMPLES", "TRACE_BUILD_TEXT"):
        e.pop(name, None)
    e.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
              "GIT_COMMITTER_EMAIL": "t@example.com"})
    return e


def git(root, *args):
    subprocess.run(["git", "-C", str(root)] + list(args), check=True, capture_output=True, env=env())


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def read(root, name):
    return (root / name).read_text(encoding="utf-8")


def run(root, *args, **extra_env):
    p = subprocess.run([sys.executable, str(CHANGE)] + list(args) + ["--root", str(root)], capture_output=True,
                       text=True, env=dict(env(), **extra_env))
    return p.returncode, p.stdout + p.stderr


@unittest.skipUnless(shutil.which("git"), "needs git")
class ChangeGateTest(unittest.TestCase):
    def repo(self, files=None, commit=True):
        root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(root), True)
        write(root, files if files is not None else
              {"calc.py": CALC, "tests/test_calc.py": TESTS, "README.md": "# Calc\n\n%s\n" % TEST_CMD})
        git(root, "init", "-q")
        git(root, "symbolic-ref", "HEAD", "refs/heads/main")
        if commit:
            git(root, "add", "-A")
            git(root, "commit", "-qm", "init")
        return root

    def test_start_needs_git_a_commit_and_a_test_command(self):
        plain = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(plain), True)
        rc, out = run(plain, "start", "add sub")
        if rc == 2 and "needs a git repository" in out:  # a temp folder inside a repository is that repository
            self.assertIn("git init", out)
        rc, out = run(self.repo(commit=False), "start", "add sub")
        self.assertEqual((rc, "no commit yet" in out), (2, True), out)
        rc, out = run(self.repo({"calc.py": CALC, "README.md": "# Calc\n"}), "start", "add sub")
        self.assertEqual(rc, 2, out)
        self.assertIn("NO TEST COMMAND", out)
        rc, out = run(self.repo(), "check")
        self.assertEqual(rc, 2, out)
        self.assertIn("--base main", out)

    def test_code_without_a_test_fails_until_a_test_that_fails_without_the_change(self):
        root = self.repo()
        rc, out = run(root, "start", "add sub")
        self.assertEqual(rc, 0, out)
        self.assertIn("tests at the start: pass (2 test names found)", out)
        write(root, {"calc.py": SUB})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("NO TEST CHANGED: code changed (calc.py)", out)
        write(root, {"tests/test_calc.py": TESTS + SUB_TEST})
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("new tests on the starting commit: fail, as they should (test_sub", out)
        self.assertIn("change check: clean", out)
        self.assertNotIn("pycache", out)

    def test_code_in_an_app_features_folder_needs_a_test_like_any_code(self):
        # a feature-sliced app keeps its code in src/features/<name>/; read as BDD's features/ folder, a fix there
        # counted as a changed test, so the check let it through with no test (workshop test run, 30 Dec 2026)
        root = self.repo()
        run(root, "start", "add a total")
        write(root, {"src/features/quiz/total.py": "def total(a, b):\n    return a + b\n"})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("NO TEST CHANGED: code changed (src/features/quiz/total.py)", out)
        self.assertIn("1 code, 0 test", out)

    def test_a_note_lets_a_refactor_without_a_new_test_through(self):
        root = self.repo()
        run(root, "start", "rename the arguments")
        write(root, {"calc.py": "def add(x, y):\n    return x + y\n"})
        self.assertEqual(run(root, "check")[0], 1)
        rc, out = run(root, "note", "no test: the two tests already cover add")
        self.assertEqual(rc, 0, out)
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("note: no test: the two tests already cover add", out)

    def test_removed_skipped_and_vacuous_tests_are_problems_until_noted(self):
        root = self.repo()
        run(root, "start", "more tests")
        tests = TESTS.replace("    def test_add_negative(self):\n        self.assertEqual(add(-1, -2), -3)\n",
                              "    def test_add_zero(self):\n        self.assertEqual(add(0, 0), 0)\n")
        write(root, {"tests/test_calc.py": tests})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("TEST REMOVED: test_add_negative", out)
        self.assertIn("NEW TESTS PASS ON THE STARTING COMMIT: tests/test_calc.py", out)
        run(root, "note", "removed test_add_negative: the user dropped negative numbers")
        run(root, "note", "no failing test: a test of behaviour that already works")
        self.assertEqual(run(root, "check")[0], 0)
        write(root, {"tests/test_calc.py": tests.replace("    def test_add(self)",
                                                         "    @unittest.skip('later')\n    def test_add(self)")})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("TEST SKIPPED OR FOCUSED, so other tests stop counting: tests/test_calc.py:", out)

    def test_failing_tests_fail_the_gate_and_the_output_shows_why(self):
        root = self.repo()
        run(root, "start", "faster add")
        # a different length, so a .pyc written in the same second is not reused
        write(root, {"calc.py": "def add(a, b):\n    return a - b - 0\n"})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("TESTS FAIL", out)
        self.assertIn("AssertionError", out)

    def test_the_readme_sets_how_long_the_tests_may_run_and_a_timeout_says_how_to_give_more(self):
        slow = TESTS.replace("        self.assertEqual(add(1, 2), 3)\n",
                             "        import time\n        time.sleep(3)\n        self.assertEqual(add(1, 2), 3)\n")
        root = self.repo({"calc.py": CALC, "tests/test_calc.py": slow,
                          "README.md": "# Calc\n\n%s\nTest timeout: 1\n" % TEST_CMD})
        rc, out = run(root, "start", "add sub", TRACE_TEST_TIMEOUT="")
        self.assertIn("TESTS FAIL AT THE START", out)
        self.assertIn("did not finish within 1 s", out)
        self.assertIn("write `Test timeout: <seconds>`", out)
        write(root, {"README.md": "# Calc\n\n%s\nTest timeout: 30 seconds\n" % TEST_CMD})
        with unittest.mock.patch.dict(os.environ, {"TRACE_TEST_TIMEOUT": ""}):
            self.assertEqual(change.test_timeout(root), 30)
        rc, out = run(root, "start", "--new", "add sub", TRACE_TEST_TIMEOUT="")
        self.assertIn("tests at the start: pass", out)

    def test_a_token_in_an_added_line_needs_a_note(self):
        root = self.repo()
        run(root, "start", "settings")
        write(root, {"settings.txt": "token = " + "gh" + "p_" + "a1B2" * 9 + "\n"})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("POSSIBLE SECRET: settings.txt:1", out)
        run(root, "note", "not a secret settings.txt: a dummy value for the parser test")
        self.assertEqual(run(root, "check")[0], 0)

    def test_start_refuses_to_drop_work_in_progress_and_ignores_test_run_leftovers(self):
        root = self.repo()
        self.assertEqual(run(root, "start", "a")[0], 0)
        rc, out = run(root, "start", "a")  # the start's test run left __pycache__ behind
        self.assertEqual(rc, 0, out)
        self.assertIn("replaced the change started at", out)
        write(root, {"calc.py": SUB})
        rc, out = run(root, "start", "b")
        self.assertEqual(rc, 2, out)
        self.assertIn("A change is in progress", out)
        rc, out = run(root, "status")
        self.assertIn("changed since: 1 files: calc.py", out)
        rc, out = run(root, "start", "--new", "b")
        self.assertEqual(rc, 0, out)
        self.assertIn("uncommitted at the start, so counted as part of this change: calc.py", out)

    def test_a_change_with_commits_since_its_start_was_committed_so_start_closes_it(self):
        # a workshop build: the user committed the fix, the tests had rewritten a screenshot, and the next /fix-bug
        # was refused as if the old fix were still open
        root = self.repo()
        self.assertEqual(run(root, "start", "add sub")[0], 0)
        write(root, {"calc.py": SUB, "tests/test_calc.py": TESTS + SUB_TEST})
        git(root, "add", "-A")
        git(root, "commit", "-qm", "sub")
        write(root, {"notes.txt": "left over\n"})
        rc, out = run(root, "start", "add mul")
        self.assertEqual(rc, 0, out)
        self.assertIn("closed the change started at", out)
        self.assertIn("(\"add sub\"): there are commits since, so it was committed", out)
        self.assertIn("uncommitted at the start, so counted as part of this change: notes.txt", out)

    SHOT = ("\n\nclass Shot(unittest.TestCase):\n    def test_shot(self):\n        import time\n"
            "        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
            "        with open(os.path.join(here, 'docs', 'shot.txt'), 'w') as out:\n"
            "            out.write(str(time.time()))\n")

    def test_check_fails_when_the_tests_start_to_change_a_file_git_does_not_ignore(self):
        root = self.repo({"calc.py": CALC, "tests/test_calc.py": TESTS, "docs/shot.txt": "old\n",
                          "README.md": "# Calc\n\n%s\n" % TEST_CMD})
        run(root, "start", "add sub with a screenshot")
        write(root, {"calc.py": SUB, "tests/test_calc.py": TESTS + SUB_TEST + self.SHOT})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("TESTS CHANGED FILES: the test command changed or created files that git does not ignore: "
                      "docs/shot.txt.", out)

    def test_files_the_tests_changed_already_at_the_start_are_not_counted(self):
        root = self.repo({"calc.py": CALC, "tests/test_calc.py": TESTS + self.SHOT, "docs/shot.txt": "old\n",
                          "README.md": "# Calc\n\n%s\n" % TEST_CMD})
        rc, out = run(root, "start", "add sub")
        self.assertIn("the test command changed files git does not ignore, before any change of yours (not counted; "
                      "tell the user): docs/shot.txt", out)
        write(root, {"calc.py": SUB, "tests/test_calc.py": TESTS + self.SHOT + SUB_TEST})
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("the test command changes files it changed at the start too (not counted): docs/shot.txt", out)

    def test_check_and_facts_against_a_branch_need_no_start(self):
        root = self.repo()
        git(root, "checkout", "-qb", "feature")
        write(root, {"calc.py": SUB + "\n\ndef price(amount):\n    print(amount)  # TODO round\n    return amount\n",
                     "tests/test_calc.py": TESTS + SUB_TEST.replace("test_sub", "test_fr_2_sub")})
        git(root, "add", "-A")
        git(root, "commit", "-qm", "sub")
        rc, out = run(root, "check", "--base", "main")
        self.assertEqual(rc, 0, out)
        self.assertIn("new tests on the starting commit: fail, as they should", out)
        rc, out = run(root, "facts", "--base", "main")
        self.assertEqual(rc, 0, out)
        self.assertIn("M calc.py (+9 -0) code: money", out)
        self.assertIn("tests: 1 names added: test_fr_2_sub; 0 removed", out)
        self.assertIn("requirement IDs in added lines: FR-2", out)
        self.assertIn("print, debug or TODO lines added", out)

    def test_trace_check_counts_only_problems_new_since_the_start(self):
        prd = "# PRD\n\n- FR-1 Add two numbers. Example: add 1 2 -> 3\n- FR-2 Subtract. Example: sub 3 1 -> 2\n"
        root = self.repo({"calc.py": CALC, "README.md": "# Calc\n\n%s\n" % TEST_CMD, "docs/PRD.md": prd,
                          "tests/test_calc.py": TESTS.replace("def test_add(", "def test_fr_1_add(")})
        rc, out = run(root, "start", "multiply")
        self.assertIn("already fails at the start (1 requirements without a test)", out)
        self.assertIn("prd-to-release/trace.py show <ID>`", out)
        write(root, {"docs/PRD.md": prd + "- FR-3 Multiply. Example: mul 2 3 -> 6\n",
                     "calc.py": CALC + "\n\ndef mul(a, b):\n    return a * b\n",
                     "tests/test_calc.py": read(root, "tests/test_calc.py") + (
                         "\n\nclass Mul(unittest.TestCase):\n    def test_mul(self):\n        from calc import mul\n"
                         "        self.assertEqual(mul(2, 3), 6)\n")})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("REQUIREMENT WITHOUT A TEST: FR-3", out)
        self.assertNotIn("FR-2", out.split("REQUIREMENT WITHOUT A TEST")[1])
        write(root, {"tests/test_calc.py": read(root, "tests/test_calc.py").replace("test_mul", "test_fr_3_mul")})
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("trace.py check fails only on what it named at the start (not counted)", out)

    def test_status_prints_the_fixes_already_tried(self):
        root = self.repo()
        write(root, {"docs/trace.md": "# Trace\n\n## Tried\n\n- add, try 1: swapped the operands -> 3 != -1\n"})
        git(root, "add", "-A")
        git(root, "commit", "-qm", "trace")
        rc, out = run(root, "start", "fix add")
        self.assertIn("tried before (docs/trace.md, do not repeat):\n- add, try 1: swapped the operands", out)
        rc, out = run(root, "status")
        self.assertIn("- add, try 1: swapped the operands -> 3 != -1", out)

    def test_a_check_leaves_the_users_other_worktrees_alone(self):
        root = self.repo()
        away = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(away), True)
        git(root, "worktree", "add", "--detach", str(away / "other"), "HEAD")
        (away / "other").rename(away / "unmounted")  # a worktree on a drive that is not there right now
        run(root, "start", "add sub")
        write(root, {"calc.py": SUB, "tests/test_calc.py": TESTS + SUB_TEST})
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertTrue((root / ".git" / "worktrees" / "other").is_dir())
        self.assertEqual(len(list((root / ".git" / "worktrees").iterdir())), 1)

    def test_a_skip_in_a_folder_with_a_space_is_seen(self):
        root = self.repo(dict({"calc.py": CALC, "tests/test_calc.py": TESTS, "README.md": "# Calc\n\n%s\n" % TEST_CMD},
                              **{"tests/unit tests/test_more.py": "import unittest\n\n\nclass M(unittest.TestCase):\n"
                                                                 "    def test_more(self):\n        pass\n"}))
        run(root, "start", "skip one")
        write(root, {"tests/unit tests/test_more.py": read(root, "tests/unit tests/test_more.py").replace(
            "    def test_more", "    @unittest.skip('later')\n    def test_more")})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("TEST SKIPPED OR FOCUSED, so other tests stop counting: tests/unit tests/test_more.py:5", out)

    def test_a_new_item_of_a_trace_problem_the_start_already_had_counts(self):
        prd = ("# PRD\n\n- FR-1 Add prints \"Sum of both numbers\". Example: add 1 2 -> 3\n\n"
               "## Out of scope\n\n- A GUI.\n")
        root = self.repo({"calc.py": CALC, "README.md": "# Calc\n\n%s\n" % TEST_CMD, "docs/PRD.md": prd,
                          "tests/test_calc.py": TESTS.replace("def test_add(", "def test_fr_1_add(")})
        rc, out = run(root, "start", "multiply")
        self.assertEqual(rc, 0, out)
        write(root, {"docs/PRD.md": prd.replace("\n\n## Out", "\n- FR-2 Mul prints \"Product of both numbers\". "
                                                           "Example: mul 2 3 -> 6\n\n## Out"),
                     "calc.py": CALC + "\n\ndef mul(a, b):\n    return a * b\n",
                     "tests/test_calc.py": read(root, "tests/test_calc.py") + (
                         "\n\nclass Mul(unittest.TestCase):\n    def test_fr_2_mul(self):\n        from calc import mul\n"
                         "        self.assertEqual(mul(2, 3), 6)\n")})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("trace.py check, new since the start: SPEC TEXT NOT IN THE BUILD", out)
        self.assertIn("Product of both numbers", out.split("new since the start")[1])
        write(root, {"calc.py": read(root, "calc.py") + "\n\nLABEL = \"Product of both numbers\"\n"})
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)

    def id_repo(self):
        """FR-1 tested, ADR 0001 accepted, and an ID in calc.py that is out of date from the start."""
        return self.repo({"calc.py": "# FR-9: a requirement the PRD dropped\n" + CALC,
                          "README.md": "# Calc\n\n%s\n" % TEST_CMD,
                          "docs/PRD.md": "# PRD\n\n- FR-1 Add two numbers. Example: add 1 2 -> 3\n",
                          "docs/adr/0001-plain-python.md": "# 0001. Plain Python\n\nStatus: accepted\n",
                          "tests/test_calc.py": TESTS.replace("def test_add(", "def test_fr_1_add(")})

    def test_an_id_the_change_leaves_out_of_date_fails_until_the_code_points_to_the_spec(self):
        root = self.id_repo()
        rc, out = run(root, "start", "multiply")
        self.assertEqual(rc, 0, out)
        write(root, {"calc.py": read(root, "calc.py") + "\n\n# FR-2: multiply, as ADR-0001 says\ndef mul(a, b):\n"
                                                          "    return a * b\n",
                     "tests/test_calc.py": read(root, "tests/test_calc.py") + (
                         "\n\nclass Mul(unittest.TestCase):\n    def test_fr_2_mul(self):\n        from calc import mul\n"
                         "        self.assertEqual(mul(2, 3), 6)\n")})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("IDS OUT OF DATE in the code, new since the start: calc.py:6 FR-2 (not in the PRD). Point each",
                      out)
        self.assertNotIn("FR-9", out.split("IDS OUT OF DATE")[1])
        self.assertIn("change check: 1 problem: IDS OUT OF DATE.", out)
        write(root, {"docs/PRD.md": read(root, "docs/PRD.md") + "- FR-2 Multiply two numbers. Example: mul 2 3 -> 6\n"})
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        # the change replaces the decision the new code points to
        write(root, {"docs/adr/0001-plain-python.md": read(root, "docs/adr/0001-plain-python.md").replace(
            "accepted", "superseded by 0002")})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("new since the start: calc.py:6 ADR 0001 (superseded by 0002)", out)
        rc, out = run(root, "check", "--base", "main")
        self.assertIn("PRD: IDs in the code that are out of date (not counted): calc.py:1 FR-9 (not in the PRD); "
                      "calc.py:6 ADR 0001 (superseded by 0002)", out)

    def test_a_match_that_is_not_an_id_passes_with_a_note(self):
        root = self.id_repo()
        run(root, "start", "name the printer")
        write(root, {"calc.py": read(root, "calc.py") + "\nPRINTER = \"FR-450\"\n"})
        run(root, "note", "no test: a constant nothing reads yet")
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("calc.py:5 FR-450 (not in the PRD)", out)
        self.assertIn("change.py note \"not an ID calc.py: <why>\"", out)
        run(root, "note", "not an ID calc.py: FR-450 is the printer's model")
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("note: not an ID calc.py: FR-450 is the printer's model", out)

    def test_a_start_recorded_before_ids_were_read_does_not_count_them(self):
        root = self.id_repo()
        run(root, "start", "name the printer")
        path = change.state_path(root)
        state = json.loads(path.read_text(encoding="utf-8"))
        del state["trace"]["dated"]
        path.write_text(json.dumps(state), encoding="utf-8")
        write(root, {"calc.py": read(root, "calc.py") + "\nPRINTER = \"FR-450\"\n"})
        run(root, "note", "no test: a constant nothing reads yet")
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("FR-450", out)

    def test_text_the_console_cannot_encode_does_not_crash(self):
        root = self.repo()
        rc, out = run(root, "start", "limit check: use \u2265 not >", PYTHONIOENCODING="cp1252")
        self.assertEqual(rc, 0, out)
        self.assertIn("\\u2265", out)
        self.assertEqual(run(root, "status", PYTHONIOENCODING="cp1252")[0], 0)


class GateRulesTest(unittest.TestCase):
    def test_the_first_error_is_never_a_passing_test(self):
        # a passing test named ..._errors_... was reported as the failure at the start (6 Dec 2026)
        node = ("\u2714 test_fr_22_join_pin_errors_and_wrong_pin_rate_limit (1892ms)\n\u2714 test_fr_23 (5ms)\n"
                "\u2716 test_fr_30_streak (43855ms)\n\u2139 fail 1\n Container app-1 Removed\n")
        self.assertEqual(change.first_error(node), "\u2716 test_fr_30_streak (43855ms)")
        self.assertEqual(change.first_error("ok 1 - test_errors_are_shown\nnot ok 2 - test_b\n"), "not ok 2 - test_b")
        self.assertEqual(change.first_error("PASSED test_error_page\nsomething cannot connect\n"),
                         "something cannot connect")
        self.assertEqual(change.first_error("all done\n"), "all done")

    def test_a_failing_run_shows_its_failures_not_only_the_cleanup_after_them(self):
        out = "\n".join(["\u2714 test_%d (5ms)" % i for i in range(30)] + [
            "\u2716 test_fr_30_streak (43855ms)", "  locator.waitFor: Timeout 10000ms exceeded.", "  Call log:"]
            + [" Container app-%d Removed" % i for i in range(25)])
        shown = change.tail(out)
        self.assertIn("\u2716 test_fr_30_streak (43855ms)\n  locator.waitFor: Timeout 10000ms exceeded.", shown)
        self.assertIn("Container app-24 Removed", shown)
        self.assertNotIn("test_29 (5ms)", shown)
        self.assertEqual(change.tail("a\nb"), "a\nb")

    def test_a_removed_test_name_with_a_colon_or_comma_can_be_noted(self):
        state = {"notes": [{"text": "removed GET /api: returns 200: the route is gone"},
                           {"text": "removed rejects empty, null and undefined input: the check moved"},
                           {"text": "removed test_a, test_b: merged"}]}
        for name in ("GET /api: returns 200", "rejects empty, null and undefined input", "test_a", "test_b"):
            self.assertTrue(change.note_allows(state, "removed", name), name)
        self.assertFalse(change.note_allows(state, "removed", "test_c"))

    def test_the_old_code_comes_first_on_the_python_path(self):
        tree = pathlib.Path("/tmp/x")
        paths = change.base_env(tree)["PYTHONPATH"].split(os.pathsep)
        self.assertEqual(paths[:2], [str(tree / "src"), str(tree)])


class TestNamesTest(unittest.TestCase):
    def test_names_of_common_frameworks(self):
        cases = {
            "tests/test_a.py": ("class T:\n    def test_one(self):\n    async def test_two(self):\n    def helper(self):\n",
                                ["test_one", "test_two"]),
            "src/a.test.ts": ("describe('x', () => {\n  it('adds two', () => {});\n  test.only(\"subtracts\", () => {});\n"
                              "  it(`multiplies`, () => {});\n});\nfoo.it('no', 1)\n",
                              ["adds two", "subtracts", "multiplies"]),
            "pkg/a_test.go": ("func TestAdd(t *testing.T) {\nfunc helper() {\nfunc FuzzParse(f *testing.F) {\n",
                              ["TestAdd", "FuzzParse"]),
            "tests/a.rs": "#[test]\nfn adds() {\n#[tokio::test]\nasync fn waits() {\nfn helper() {\n",
            "src/test/CalcTest.java": "@Test\n@DisplayName(\"x\")\nvoid adds() {\n@Test\npublic void subs() {\n",
            "src/test/CalcTest.kt": "@Test\nfun `adds two numbers`() {\n@Test fun subs() {\n",
            "tests/CalcTests.cs": "[Fact]\npublic void Adds()\n[Theory]\n[InlineData(1)]\npublic async Task Subs(int a)\n",
            "spec/calc_spec.rb": "describe Calc do\n  it 'adds' do\n  it(\"subs\") do\n",
            "test/cli.bats": "@test \"prints help\" {\n",
            "features/calc.feature": "Feature: x\n  Scenario: adding\n  Scenario Outline: many\n",
        }
        expected = {"tests/a.rs": ["adds", "waits"], "src/test/CalcTest.java": ["adds", "subs"],
                    "src/test/CalcTest.kt": ["adds two numbers", "subs"], "tests/CalcTests.cs": ["Adds", "Subs"],
                    "spec/calc_spec.rb": ["adds", "subs"], "test/cli.bats": ["prints help"],
                    "features/calc.feature": ["adding", "many"]}
        for rel, case in cases.items():
            text, names = case if isinstance(case, tuple) else (case, expected[rel])
            self.assertEqual(change.test_names(rel, text), names, rel)

    def test_skip_and_focus_marks_by_language(self):
        lines = [("tests/test_a.py", 3, "    @pytest.mark.skip(reason='later')"),
                 ("tests/test_a.py", 4, "    skip_list = []"),
                 ("src/a.test.js", 1, "  it.only('x', () => {})"),
                 ("src/a.test.js", 2, "  xit('y', () => {})"),
                 ("src/a.test.js", 3, "  model.fit(x)"),
                 ("pkg/a_test.go", 9, "\tt.Skip(\"flaky\")"),
                 ("src/app.py", 1, "@pytest.mark.skip"),
                 ("tests/a.rs", 2, "#[ignore]")]
        self.assertEqual([(r, n) for r, n, _ in change.skip_marks(lines)],
                         [("tests/test_a.py", 3), ("src/a.test.js", 1), ("src/a.test.js", 2), ("pkg/a_test.go", 9),
                          ("tests/a.rs", 2)])

    def test_file_kinds(self):
        self.assertTrue(change.test_side("tests/fixtures/out.csv"))
        self.assertFalse(change.test_code("tests/fixtures/out.csv"))
        self.assertTrue(change.code_file("src/app.py"))
        self.assertFalse(change.code_file("docs/guide.md"))
        self.assertFalse(change.code_file(".github/workflows/ci.yml"))
        self.assertTrue(change.junk("tests/__pycache__/test_a.cpython-313.pyc"))
        self.assertFalse(change.junk("src/app.py"))

    def test_a_features_folder_is_code_in_an_app_and_tests_in_bdd(self):
        for rel in ("src/features/quiz/total.py", "app/features/quiz/views.py", "lib/features/quiz/quiz.rb",
                    "packages/features/src/flags.ts"):
            self.assertTrue(change.code_file(rel), rel)
            self.assertFalse(change.test_side(rel), rel)
        for rel in ("features/steps/total_steps.py", "features/total.feature", "src/features/total.feature",
                    "src/features/quiz/total.test.ts", "src/features/quiz/tests/total.py", "features/fixtures/a.json"):
            self.assertTrue(change.test_side(rel), rel)

    def test_dependency_build_and_hidden_folders_hold_neither_tests_nor_code(self):
        # found by mutation testing: no test held any of these, at any depth
        for rel in ("dist/tests/t.py", "web/node_modules/pkg/tests/a.js", "node_modules/index.test.js",
                    ".cache/tests/t.py"):
            self.assertFalse(change.test_side(rel), rel)
        for rel in ("node_modules/index.js", "build/app.py", ".cache/app.py"):
            self.assertFalse(change.code_file(rel), rel)


if __name__ == "__main__":
    unittest.main()
