import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import shutil
import time
import unittest
import unittest.mock
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
TRACE = ROOT / "optional" / "sdd" / ".github" / "skills" / "prd-to-release" / "trace.py"

PRD = """# PRD

### FR-1 One
- **FR-2** Two, see FR-1 for context
| FR-3 | Three | high |
Some prose that mentions FR-9 inline.
- **NFR-1** Fast enough
"""


PASS = "Test command: `%s -c pass`\n" % sys.executable
FAIL = "Test command: %s -c \"import sys; print('boom'); sys.exit(1)\"\n" % sys.executable


def project(files, prd=PRD):
    root = pathlib.Path(tempfile.mkdtemp())
    (root / "docs").mkdir()
    (root / "docs" / "PRD.md").write_text(prd)
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def trace(root, command, stdin=""):
    p = subprocess.run([sys.executable, str(TRACE), command, "--root", str(root)], input=stdin, capture_output=True, text=True)
    return p.returncode, p.stdout


class TraceTest(unittest.TestCase):
    def test_only_lines_that_start_with_an_id_define_a_requirement(self):
        rc, out = trace(project({}), "init")
        self.assertEqual(rc, 0)
        listed = [line.split()[0] for line in out.splitlines()[1:]]
        self.assertEqual(listed, ["FR-1", "FR-2", "FR-3", "NFR-1"])

    def test_check_fails_until_every_requirement_is_named_in_a_test(self):
        root = project({"tests/test_a.py": "# FR-1\n# FR-2\n"})
        rc, out = trace(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn("NO TEST names: FR-3, NFR-1", out)
        (root / "tests" / "test_b.py").write_text("def test_fr_3_x(): pass\n# NFR-1 under 10 seconds\n")
        rc, out = trace(root, "check")
        self.assertEqual(rc, 0)
        self.assertIn("covered 4/4", out)

    def test_nfr_is_not_mistaken_for_fr(self):
        rc, out = trace(project({"tests/test_a.py": "# NFR-1\n# FR-2\n# FR-3\n"}), "check")
        self.assertEqual(rc, 1)
        self.assertIn("NO TEST names: FR-1", out)

    def test_id_spellings(self):
        root = project({"tests/t.py": "def test_fr_1(): pass\n# FR2\n# FR-03\n# nfr 1\n"})
        self.assertEqual(trace(root, "check")[0], 0)

    def test_tests_in_other_languages(self):
        root = project({
            "src/lib.rs": "pub fn f() {}\n#[cfg(test)]\nmod tests { // FR-1\n #[test] fn fr_2() {} }\n",
            "pkg/calc_test.go": "func Test_FR3(t *testing.T) {}\n",
            "web/app.test.js": "it('NFR-1 loads fast', () => {})\n"})
        self.assertEqual(trace(root, "check")[0], 0)

    def test_mentions_outside_test_files_do_not_count(self):
        root = project({"src/app.py": "# FR-1 FR-2 FR-3 NFR-1\n"})
        self.assertEqual(trace(root, "check")[0], 1)

    def test_waived_requirement_is_accounted_for(self):
        root = project({"tests/t.py": "# FR-1 FR-2 NFR-1\n", "docs/trace.md": "- FR-3: deferred, the user asked to skip it\n"})
        rc, out = trace(root, "check")
        self.assertEqual(rc, 0)
        self.assertIn("waived: FR-3 (deferred, the user asked to skip it)", out)

    def test_unknown_ids_are_reported_but_not_fatal(self):
        root = project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1 FR-99\n"})
        rc, out = trace(root, "check")
        self.assertEqual(rc, 0)
        self.assertIn("not in the PRD: FR-99", out)

    def test_prd_without_ids_asks_for_ids(self):
        rc, out = trace(project({}, prd="# PRD\nThe tool shall be fast.\n"), "init")
        self.assertEqual(rc, 2)
        self.assertIn("Add stable IDs", out)

    def test_report_marks_missing_requirements(self):
        rc, out = trace(project({"tests/t.py": "# FR-1\n"}), "report")
        self.assertEqual(rc, 1)
        self.assertIn("| FR-1 | One | tests/t.py:1 | covered |", out)
        self.assertIn("| FR-2 |", out)
        self.assertIn("MISSING", out)

    def gate(self, root, session, **payload):
        payload = dict({"cwd": str(root), "sessionId": session}, **payload)
        rc, out = trace(root, "gate", json.dumps(payload))
        self.assertEqual(rc, 0)
        return json.loads(out) if out else None

    def test_gate_blocks_twice_then_lets_the_agent_report_not_done(self):
        root = project({"tests/t.py": "# FR-1\n", "README.md": PASS})
        session = uuid.uuid4().hex
        first = self.gate(root, session)
        self.assertEqual(first["decision"], "block")
        self.assertIn("FR-2, FR-3, NFR-1", first["reason"])
        self.assertEqual(first["hookSpecificOutput"]["decision"], "block")
        self.assertNotIn("NOT done", first["reason"])
        self.assertNotIn("stronger model", first["reason"])
        second = self.gate(root, session, stop_hook_active=True)
        self.assertIn("NOT done (in the user's language)", second["reason"])
        self.assertIn("next step for the user", second["reason"])
        self.assertIn("stronger model", second["reason"])
        self.assertIsNone(self.gate(root, session, stop_hook_active=True))
        self.assertEqual(self.gate(root, session)["decision"], "block")

    def test_gate_ignores_subagent_stops(self):
        root = project({"tests/t.py": "# FR-1\n", "README.md": PASS})
        self.assertIsNone(self.gate(root, uuid.uuid4().hex, agentId="sub", parentAgentId="main"))

    def test_gate_reads_the_event_as_utf8_whatever_the_code_page(self):
        # Copilot writes the event as UTF-8; Python on Windows reads a pipe in the system code page (cp1252 here),
        # which turned a project folder with a non-ASCII letter into one that does not exist, and the gate let it stop
        root = project({"tests/t.py": "# FR-1\n", "README.md": PASS})
        moved = root.with_name(root.name + "-José")
        root.rename(moved)
        event = json.dumps({"cwd": str(moved), "sessionId": uuid.uuid4().hex}, ensure_ascii=False).encode("utf-8")
        p = subprocess.run([sys.executable, str(TRACE), "gate", "--root", str(moved)], input=event, capture_output=True,
                           env=dict(os.environ, PYTHONIOENCODING="cp1252:surrogateescape"))
        self.assertTrue(p.stdout, "the gate let the agent stop: %s" % p.stderr)
        self.assertIn("FR-2, FR-3, NFR-1", json.loads(p.stdout)["reason"])

    def test_gate_is_silent_when_everything_is_covered_and_green_or_there_is_no_prd(self):
        root = project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\n", "README.md": PASS})
        self.assertIsNone(self.gate(root, uuid.uuid4().hex))
        empty = pathlib.Path(tempfile.mkdtemp())
        talk = empty / "events.jsonl"
        talk.write_text('{"toolName":"view"}\n')
        self.assertIsNone(self.gate(empty, uuid.uuid4().hex, transcriptPath=str(talk)))
        self.assertEqual(trace(empty, "gate", "not json"), (0, ""))

    def gate_generic(self, root, session, generic, **payload):
        """The gate with TRACE_GENERIC unset (None) or set to `generic`, whatever the caller's environment holds."""
        env = {k: v for k, v in os.environ.items() if k != "TRACE_GENERIC"}
        if generic is not None:
            env["TRACE_GENERIC"] = generic
        payload = dict({"cwd": str(root), "sessionId": session}, **payload)
        p = subprocess.run([sys.executable, str(TRACE), "gate", "--root", str(root)], capture_output=True, text=True,
                           env=env, input=json.dumps(payload))
        self.assertEqual(p.returncode, 0)
        return json.loads(p.stdout) if p.stdout else None

    def test_without_a_prd_the_gate_lets_the_agent_stop_unless_trace_generic_is_on(self):
        empty = pathlib.Path(tempfile.mkdtemp())
        talk = empty / "events.jsonl"
        talk.write_text('{"toolName":"edit"}\n')
        for generic in (None, "0"):
            self.assertIsNone(self.gate_generic(empty, uuid.uuid4().hex, generic, transcriptPath=str(talk)))
        session = uuid.uuid4().hex
        first = self.gate_generic(empty, session, "1", transcriptPath=str(talk))
        self.assertEqual(first["decision"], "block")
        # the review text as earlier versions registered it
        self.assertEqual(hashlib.sha256(first["reason"].encode()).hexdigest(),
                         "bb9e76d4f5285995869595447cee423e69eb59ecd977e775bbf6ca1feb66cb70")
        self.assertIsNone(self.gate_generic(empty, session, "1", transcriptPath=str(talk), stop_hook_active=True))

    def test_gate_runs_the_test_command_and_needs_one(self):
        root = project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\n"})
        self.assertIn("No test command", self.gate(root, uuid.uuid4().hex)["reason"])
        (root / "README.md").write_text(FAIL)
        reason = self.gate(root, uuid.uuid4().hex)["reason"]
        self.assertIn("The test command fails", reason)
        self.assertIn("boom", reason)

    def test_gate_names_the_failing_test_when_cleanup_output_follows_it(self):
        # a test script whose cleanup (docker compose down) printed 25 lines after the results: the gate sent only those,
        # and the agent asked the user which test had failed (6 Dec 2026)
        script = ("import sys; print('ok 1 - test_fr_1_one'); print('not ok 2 - test_fr_2_two'); "
                  "print('  error: 48 of 200 updates took 250 ms or more'); print('# fail 1'); "
                  "[print(' Container app-' + str(i) + ' Removed') for i in range(30)]; sys.exit(1)")
        root = project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\n",
                        "README.md": "Test command: %s -c \"%s\"\n" % (sys.executable, script)})
        reason = self.gate(root, uuid.uuid4().hex)["reason"]
        self.assertIn("not ok 2 - test_fr_2_two", reason)
        self.assertIn("48 of 200 updates took 250 ms or more", reason)
        self.assertIn("Container app-29 Removed", reason)
        shown = reason.split("`\n", 1)[1]  # what the command printed, after the command itself
        self.assertNotIn("Container app-5 Removed", shown)
        self.assertNotIn("ok 1 - test_fr_1_one", shown)
        excerpt = load_trace().output_excerpt
        lines = "\n".join("line %d" % i for i in range(40))
        self.assertEqual(excerpt(lines, True).splitlines()[0], "line 15")
        self.assertEqual(excerpt(lines, False).splitlines()[0], "line 15")  # no line names a failure
        self.assertEqual(excerpt("a\nb", False), "a\nb")
        # node --test ends with a summary whose error sits on the indented lines under the test's name
        node = ["\u2714 test_fr_%d (5ms)" % i for i in range(30)] + [
            "\u2716 test_fr_30_streak (43855ms)", "\u2139 fail 1", "", "\u2716 failing tests:", "",
            "\u2716 test_fr_30_streak (43855ms)", "  locator.waitFor: Timeout 10000ms exceeded.", "  Call log:",
            "    - waiting for getByText('Answer locked')"] + [" Container c-%d Removed" % i for i in range(25)]
        shown = excerpt("\n".join(node), False)
        self.assertIn("\u2716 test_fr_30_streak (43855ms)\n  locator.waitFor: Timeout 10000ms exceeded.", shown)
        self.assertIn("\u2139 fail 1", shown)
        self.assertNotIn("test_fr_29", shown)

    def test_gate_ignores_a_session_that_only_asked_about_the_prd(self):
        root = project({"tests/t.py": "# FR-1\n"})
        talk = root / "events.jsonl"
        talk.write_text('{"toolName":"view"}\n{"toolName":"bash"}\n')
        self.assertIsNone(self.gate(root, uuid.uuid4().hex, transcriptPath=str(talk)))
        talk.write_text('{"toolName":"view"}\n{"toolName":"edit"}\n')
        self.assertEqual(self.gate(root, uuid.uuid4().hex, transcriptPath=str(talk))["decision"], "block")

    def test_gate_holds_only_the_milestones_that_have_started(self):
        # one milestone per chat: when milestone 1 ends, milestone 2 has no tests yet and owes none
        plan = "Resume with /prd-to-release.\n\n## Milestone 1\n- FR-1\n- NFR-1\n\n## Milestone 2\n- FR-2\n- FR-3\n"
        root = project({"docs/plan.md": plan, "README.md": PASS})
        first = self.gate(root, uuid.uuid4().hex)
        self.assertIn("Requirements without a test that names them: FR-1, NFR-1.", first["reason"])
        (root / "tests").mkdir()
        (root / "tests" / "t.py").write_text("# FR-1\n# NFR-1\n")
        self.assertIsNone(self.gate(root, uuid.uuid4().hex))
        (root / "tests" / "t2.py").write_text("# FR-2\n")
        self.assertIn("Requirements without a test that names them: FR-3.", self.gate(root, uuid.uuid4().hex)["reason"])
        (root / "docs" / "plan.md").write_text(plan.replace("- FR-3\n", ""))
        # a requirement no milestone names is always held, and `check` still lists every requirement
        self.assertIn("FR-3", self.gate(root, uuid.uuid4().hex)["reason"])
        self.assertIn("NO TEST names: FR-3", trace(root, "check")[1])

    def test_a_waiver_does_not_start_a_milestone(self):
        # a deferred ID usually sits in a later milestone; it must not excuse the one being built
        prd = "# PRD\n- **FR-1** One\n- **FR-2** Two\n- **FR-3** Three\n- **FR-4** Four\n"
        plan = "## Milestone 1\n- FR-1\n- FR-2\n\n## Milestone 2\n- FR-3\n- FR-4\n"
        root = project({"docs/plan.md": plan, "README.md": PASS, "docs/trace.md": "- FR-4: deferred, needs the hardware\n"},
                       prd=prd)
        self.assertIn("Requirements without a test that names them: FR-1, FR-2.", self.gate(root, uuid.uuid4().hex)["reason"])
        (root / "tests").mkdir()
        (root / "tests" / "t.py").write_text("def test_fr_1_one(): pass\ndef test_fr_2_two(): pass\n")
        self.assertIsNone(self.gate(root, uuid.uuid4().hex))
        (root / "tests" / "t.py").unlink()
        (root / "docs" / "trace.md").write_text("- FR-1: deferred, x\n- FR-2: deferred, y\n")
        self.assertIn("Requirements without a test that names them: FR-3, FR-4.", self.gate(root, uuid.uuid4().hex)["reason"])

    def test_an_id_a_later_milestone_repeats_does_not_start_it(self):
        prd = "# PRD\n- **FR-1** One\n- **FR-2** Two\n- **FR-3** Three\n- **FR-4** Four\n"
        plan = "## M1\n- FR-1\n- FR-2\n\n## M2\n- FR-2\n- FR-3\n- FR-4\n"
        root = project({"docs/plan.md": plan, "README.md": PASS,
                        "tests/t.py": "def test_fr_1_one(): pass\ndef test_fr_2_two(): pass\n"}, prd=prd)
        self.assertIsNone(self.gate(root, uuid.uuid4().hex))
        self.assertIn("in more than one milestone (name each ID in one): FR-2 (M1, M2)", trace(root, "plan")[1])
        (root / "tests" / "t3.py").write_text("def test_fr_3_three(): pass\n")
        self.assertIn("Requirements without a test that names them: FR-4.", self.gate(root, uuid.uuid4().hex)["reason"])

    def test_a_test_of_one_sub_id_does_not_start_the_milestone_of_its_sibling(self):
        prd = "# PRD\n- **FR-1** Sign-in\n- **FR-1.1** Password\n- **FR-1.2** SSO\n- **FR-2** Two\n- **FR-3** Three\n"
        plan = "## Milestone 1\n- FR-1.1\n\n## Milestone 2\n- FR-1.2\n- FR-2\n- FR-3\n"
        root = project({"docs/plan.md": plan, "README.md": PASS, "tests/t.py": "def test_fr_1_1_login(): pass\n"}, prd=prd)
        self.assertIsNone(self.gate(root, uuid.uuid4().hex))
        (root / "tests" / "t.py").unlink()
        # nothing tested yet: milestone 1 is due, with FR-1, which no milestone names but FR-1.1 stands for
        reason = self.gate(root, uuid.uuid4().hex)["reason"]
        self.assertIn("Requirements without a test that names them: FR-1, FR-1.1.", reason)

    def test_check_run_reports_failing_tests(self):
        root = project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\n", "README.md": FAIL})
        p = subprocess.run([sys.executable, str(TRACE), "check", "--run", "--root", str(root)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)
        self.assertIn("tests FAIL", p.stdout)

    def test_lint_names_requirements_a_test_cannot_check_yet(self):
        prd = ("# PRD\n## Requirements\n- FR-01 The total is qty x price, e.g. 2 x 1500 -> 3000\n"
               "- FR-02 The system must be fast and easy to use\n- FR-03 Admin can export reports\n"
               "- NFR-01 Response under 200 ms\n")
        rc, out = trace(project({}, prd=prd), "lint")
        self.assertEqual(rc, 0)
        self.assertIn("no checkable example (value, quoted text, input -> output): FR-2, FR-3", out)
        self.assertIn("vague words with no number: FR-2 (easy, fast)", out)
        self.assertIn("out-of-scope section: MISSING", out)
        rc, out = trace(project({}, prd=prd + "## Out of scope\n- online payments\n"), "lint")
        self.assertIn("out-of-scope section: yes", out)
        for label in ("Not in scope: GUI, database.\n", "- **Out of scope:** payments\n", "**Non-goals**: sync\n"):
            rc, out = trace(project({}, prd=prd + "## Scope\nIn scope: reports.\n" + label), "lint")
            self.assertIn("out-of-scope section: yes", out, label)
        rc, out = trace(project({}, prd=prd + "Rows not in scope of the report are dropped.\n"), "lint")
        self.assertIn("out-of-scope section: MISSING", out)

    def test_a_test_that_carries_the_id_but_not_the_prd_example_is_reported(self):
        prd = ("# PRD\n- **FR-01** `python3 diskon.py 100000 10` mencetak `90000`.\n"
               "- **FR-02** Harga negatif ditolak: `python3 diskon.py -5 10` mencetak `error: harga tidak valid`.\n"
               "- **FR-03** Format `YYYY-MM-DD`, pesan `rejected line <n>: <reason>`.\n")
        tests = ("def test_fr_01(): assert run('100000', '10') == '90000'\n"
                 "def test_fr_02_negative_discount(): assert run('100000', '-1') == 'error: argumen tidak valid'\n"
                 "def test_fr_03(): pass\n")
        root = project({"tests/test_d.py": tests, "README.md": PASS}, prd=prd)
        rc, out = trace(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("review, PRD values not in its tests: FR-2 (python3 diskon.py -5 10, error: harga tidak valid)", out)
        self.assertNotIn("FR-1 (", out)
        self.assertNotIn("FR-3 (", out)
        env = dict(os.environ, TRACE_EXAMPLES="block")
        p = subprocess.run([sys.executable, str(TRACE), "gate", "--root", str(root)], input=json.dumps(
            {"cwd": str(root), "sessionId": uuid.uuid4().hex}), capture_output=True, text=True, env=env)
        self.assertIn("error: harga tidak valid", json.loads(p.stdout)["reason"])
        self.assertIsNone(self.gate(root, uuid.uuid4().hex))

    def test_lint_does_not_take_an_apostrophe_for_a_quoted_example(self):
        prd = "# PRD\n- FR-1 Each user's models are sorted by name\n- FR-2 Reject 'bad' rows\n- FR-3 Sum is 4\n"
        rc, out = trace(project({}, prd=prd), "lint")
        self.assertIn("input -> output): FR-1\n", out)

    def test_lint_strict_is_a_gate_with_an_exit_code(self):
        def strict(prd):
            p = subprocess.run([sys.executable, str(TRACE), "lint", "--strict", "--root", str(project({}, prd=prd))],
                               capture_output=True, text=True)
            return p.returncode, p.stdout
        clean = ("# PRD\n- FR-1 `add 2 3` prints `5`\n- FR-2 `add 2` prints `error: two numbers`\n"
                 "- FR-3 `add` prints `usage`\n## Out of scope\n- floats\n")
        rc, out = strict(clean)
        self.assertEqual(rc, 0, out)
        self.assertIn("strict: clean", out)
        self.assertNotIn("end your turn", out)
        rc, out = strict(clean.replace("## Out of scope\n- floats\n", ""))
        self.assertEqual(rc, 1)
        self.assertIn("strict: fix in the PRD: out-of-scope section.", out)
        rc, out = strict(clean + "- FR-4 The system must be fast\n- FR-5 Export reports\n")
        self.assertEqual(rc, 1)
        self.assertIn("strict: fix in the PRD: FR-4, FR-5.", out)
        rc, out = strict("# PRD\nNo IDs here.\n")
        self.assertNotEqual(rc, 0)

    def test_report_prints_the_tried_section_and_a_tried_line_is_not_a_waiver(self):
        trace_md = ("# Trace\n\n## Tried\n\n- FR-3, try 1: trimmed the input -> AssertionError: 'usage' != ''\n"
                    "- FR-3, try 2: manual parse of argv -> same line\n")
        root = project({"tests/test_a.py": "# FR-1\n# FR-2\n# NFR-1\n", "docs/trace.md": trace_md})
        rc, out = trace(root, "report")
        self.assertEqual(rc, 1)
        self.assertRegex(out, r"\| FR-3 \|[^\n]*\| MISSING \|")
        self.assertIn("do not try them again", out)
        self.assertIn("- FR-3, try 2: manual parse of argv -> same line", out)

    def test_lint_says_what_it_cannot_see_so_an_empty_result_is_not_read_as_nothing_to_ask(self):
        clean = "# PRD\n- FR-1 `add 2 3` prints `5`\n- FR-2 `add 2` prints `error: two numbers`\n- FR-3 `add` prints `usage`\n"
        rc, out = trace(project({}, prd=clean), "lint")
        self.assertEqual(rc, 0)
        self.assertIn("vague words with no number: none", out)
        self.assertIn("lint found nothing it can see", out)
        self.assertIn("still send the one list of questions", out)
        self.assertIn("end your turn either way", out)
        self.assertNotIn("only about these", out)
        prd = ("# PRD\n## Requirements\n- FR-01 The total is qty x price, e.g. 2 x 1500 -> 3000\n"
               "- FR-02 The system must be fast and easy to use\n- FR-03 Admin can export reports\n")
        rc, out = trace(project({}, prd=prd), "lint")
        self.assertIn("what your own read of the whole PRD finds missing or contradictory", out)
        self.assertIn("no test before the user replies", out)
        self.assertNotIn("only about these", out)

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_locked_tests_that_lose_lines_fail_the_check(self):
        root = project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\nassert 1 + 1 == 2\n", "README.md": PASS})
        for args in (["init", "-q"], ["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "tests"]):
            subprocess.run(["git", "-C", str(root)] + args, check=True)
        self.assertEqual(trace(root, "lock")[0], 0)
        self.assertEqual(trace(root, "check")[0], 0)
        (root / "tests" / "t.py").write_text("# FR-1 FR-2 FR-3 NFR-1\nassert 1 + 1 == 2\nassert True\n")
        self.assertEqual(trace(root, "check")[0], 0)
        (root / "tests" / "t.py").write_text("# FR-1 FR-2 FR-3 NFR-1\n")
        rc, out = trace(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn("LOCKED TESTS LOST LINES", out)
        self.assertIn("tests/t.py (-1 lines)", out)

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_lock_moves_on_for_new_tests_but_not_past_a_weakened_one(self):
        root = project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\nassert 1 + 1 == 2\n", "README.md": PASS})

        def commit(message):
            subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", message],
                           check=True)

        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
        commit("milestone 1 tests")
        self.assertEqual(trace(root, "lock")[0], 0)
        (root / "tests" / "t2.py").write_text("# milestone 2\nassert True\n")
        commit("milestone 2 tests")
        self.assertEqual(trace(root, "lock")[0], 0)
        (root / "tests" / "t.py").write_text("# FR-1 FR-2 FR-3 NFR-1\n")
        commit("weaker")
        rc, out = trace(root, "lock")
        self.assertEqual(rc, 1)
        self.assertIn("Not locked", out)
        self.assertIn("tests/t.py (-1 lines)", out)

    def git_project(self, files):
        root = project(files)
        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
        self.commit(root, "tests")
        return root

    def commit(self, root, message):
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", message],
                       check=True)

    def head(self, root):
        return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()

    def accept(self, root, reason):
        p = subprocess.run([sys.executable, str(TRACE), "lock", "--accept", reason, "--root", str(root)],
                           capture_output=True, text=True)
        return p.returncode, p.stdout

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_lock_and_check_leave_out_the_test_files_of_dependency_folders(self):
        # a workshop project committed node_modules and ignored it later: lock then reported the packages' own test
        # files as acceptance tests that lost lines, and the agent moved the lock with --accept (8 Dec 2026)
        root = self.git_project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\nassert 1 + 1 == 2\n", "README.md": PASS,
                                 "node_modules/pkg/index.test.js": "it('adds', () => {})\n",
                                 ".venv/lib/pkg/tests/test_io.py": "assert True\n"})
        self.assertEqual(trace(root, "lock")[0], 0)
        (root / "node_modules" / "pkg" / "index.test.js").write_text("")
        rc, out = trace(root, "lock")
        self.assertEqual(rc, 0, out)   # an updated package is no test file to commit first
        (root / ".gitignore").write_text("node_modules/\n.venv/\n")
        subprocess.run(["git", "-C", str(root), "rm", "-r", "-q", "--cached", "node_modules", ".venv"], check=True)
        self.commit(root, "ignore the dependencies")
        rc, out = trace(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("LOST LINES", out)
        rc, out = trace(root, "lock")
        self.assertEqual(rc, 0, out)

    def test_a_test_file_under_a_dependency_folder_is_no_acceptance_test(self):
        # paths as git prints them, from the repository's top, whatever the project's folder or its case
        looks_like_test = load_trace().looks_like_test
        for path in ("tests/t.py", "App/tests/t.py", "docs/demo-app/tests/t.py", "src/login.test.ts"):
            self.assertTrue(looks_like_test(path), path)
        for path in ("node_modules/pkg/index.test.js", "web/node_modules/@scope/pkg/tests/a.js",
                     ".venv/lib/pkg/tests/test_io.py", "venv/lib/pkg/tests/test_x.py", "src/login.ts",
                     "node_modules/index.test.js"):
            self.assertFalse(looks_like_test(path), path)

    def test_only_a_dependency_folder_inside_the_project_leaves_a_test_out(self):
        # a project can sit in a folder named like one (venv/my-app): git prints its paths from the repository's top,
        # in the case the index holds; a path outside the project is looked at whole
        looks_like_test = load_trace().looks_like_test
        for path in ("venv/my-app/tests/t.py", "Venv/My-App/tests/t.py", "tests/t.py"):
            self.assertTrue(looks_like_test(path, "venv/my-app/"), path)
        for path in ("venv/my-app/node_modules/pkg/index.test.js", "Venv/My-App/.venv/lib/tests/test_io.py",
                     "node_modules/pkg/index.test.js", "venv/my-app/node_modules/index.test.js"):
            self.assertFalse(looks_like_test(path, "venv/my-app/"), path)

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_lock_guards_a_project_in_a_folder_of_its_repository(self):
        # the locked tests of a project in a folder of its repository, even one named like a dependency folder, stay
        # guarded, and the tests of its packages or of packages at the top do not count, whatever diff.relative says.
        # Each case failed once: a monorepo project, one in venv/ (review of #1), and one that is venv/ itself with
        # diff.relative, whose own venv/ lost its name in git's paths (second review of #1)
        for folder, relative in (("docs/demo-app", "false"), ("venv/demo-app", "false"), ("venv", "true")):
            with self.subTest(folder=folder, diff_relative=relative):
                top = pathlib.Path(tempfile.mkdtemp())
                root = top / folder
                root.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\nassert 1 + 1 == 2\n", "README.md": PASS,
                                         "node_modules/pkg/index.test.js": "it('adds', () => {})\n",
                                         "venv/lib/pkg/tests/test_io.py": "assert True\n"})), str(root))
                (top / "node_modules" / "pkg").mkdir(parents=True)
                (top / "node_modules" / "pkg" / "index.test.js").write_text("it('adds', () => {})\n")
                subprocess.run(["git", "-C", str(top), "init", "-q"], check=True)
                subprocess.run(["git", "-C", str(top), "config", "diff.relative", relative], check=True)
                self.commit(root, "tests")
                self.assertEqual(trace(root, "lock")[0], 0)
                for package in (top / "node_modules" / "pkg" / "index.test.js",
                                root / "node_modules" / "pkg" / "index.test.js",
                                root / "venv" / "lib" / "pkg" / "tests" / "test_io.py"):
                    package.write_text("")
                self.commit(root, "update the packages")
                rc, out = trace(root, "check")
                self.assertEqual(rc, 0, out)
                rc, out = trace(root, "lock")
                self.assertEqual(rc, 0, out)
                (root / "tests" / "t.py").write_text("# FR-1 FR-2 FR-3 NFR-1\n")
                self.commit(root, "weaker")
                rc, out = trace(root, "check")
                self.assertEqual(rc, 1, out)
                self.assertIn("tests/t.py (-1 lines)", out)
                rc, out = trace(root, "lock")
                self.assertEqual(rc, 1, out)
                self.assertIn("Not locked", out)

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_lock_accept_records_a_change_the_user_agreed_to(self):
        root = self.git_project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\nassert 1 + 1 == 2\n", "README.md": PASS,
                                 "docs/trace.md": "# Trace\n\n## Assumptions\n\n- Local only.\n"})
        self.assertEqual(trace(root, "lock")[0], 0)
        self.commit(root, "lock")
        (root / "tests" / "t.py").write_text("# FR-1 FR-2 FR-3 NFR-1\nassert 2 == 2\n")
        self.commit(root, "the user agreed the old assertion was wrong")
        rc, out = trace(root, "lock")
        self.assertEqual(rc, 1)
        self.assertIn("lock --accept", out)
        rc, out = self.accept(root, "the user agreed")
        self.assertEqual(rc, 1)
        self.assertIn("must name the requirement", out)
        self.assertIn("The IDs in docs/PRD.md start with FR, NFR; give every spec file with --prd", out)
        rc, out = self.accept(root, "FR-1: the user agreed to compare the parsed value")
        self.assertEqual(rc, 0, out)
        record = (root / "docs" / "trace.md").read_text()
        self.assertIn("## Assumptions\n\n- Local only.\n\n## Changed acceptance tests\n\n- ", record)
        self.assertIn("-> %s (" % self.head(root)[:12], record)
        self.assertIn("tests/t.py (-1 lines). FR-1: the user agreed to compare the parsed value", record)
        self.assertEqual(trace(root, "check")[0], 0)
        self.commit(root, "lock again")
        self.assertEqual(trace(root, "check")[0], 0)
        self.assertIn("as agreed with the user", trace(root, "report")[1])
        self.assertIn("FR-1: the user agreed to compare the parsed value", trace(root, "report")[1])
        (root / "tests" / "t.py").write_text("# FR-1 FR-2 FR-3 NFR-1\n")
        self.commit(root, "a second agreed change")
        self.assertEqual(self.accept(root, "NFR-1: also agreed")[0], 0)
        record = (root / "docs" / "trace.md").read_text()
        self.assertEqual(record.count("## Changed acceptance tests"), 1)
        self.assertIn("parsed value\n- ", record)

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_a_lock_moved_by_hand_past_a_weakened_test_is_reported_until_it_is_accepted(self):
        root = self.git_project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\nassert 1 + 1 == 2\n", "README.md": PASS})
        self.assertEqual(trace(root, "lock")[0], 0)
        self.commit(root, "lock")
        (root / "tests" / "t.py").write_text("# FR-1 FR-2 FR-3 NFR-1\n")
        self.commit(root, "weaker")
        (root / "docs" / "trace.lock").write_text(self.head(root) + "\n")  # by hand, as one VS Code build did
        rc, out = trace(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn("LOCK MOVED PAST TESTS THAT LOST LINES", out)
        self.assertIn("tests/t.py (-1 lines)", out)
        self.commit(root, "refresh the lock")
        self.assertEqual(trace(root, "check")[0], 1)
        talk = root / "events.jsonl"
        talk.write_text('{"toolName":"edit"}\n')
        reason = self.gate(root, uuid.uuid4().hex, transcriptPath=str(talk))["reason"]
        self.assertIn("docs/trace.lock was moved past acceptance tests that lost lines", reason)
        rc, out = trace(root, "lock")
        self.assertEqual(rc, 1)
        self.assertIn("Do not edit docs/trace.lock by hand", out)
        self.assertEqual(self.accept(root, "FR-1: the user agreed")[0], 0)
        self.assertEqual(trace(root, "check")[0], 0)

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_accepting_an_uncommitted_hand_edit_leaves_a_history_that_checks(self):
        root = self.git_project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\nassert 1 + 1 == 2\n", "README.md": PASS})
        self.assertEqual(trace(root, "lock")[0], 0)
        self.commit(root, "lock")
        (root / "tests" / "t.py").write_text("# FR-1 FR-2 FR-3 NFR-1\n")
        self.commit(root, "weaker")
        (root / "docs" / "trace.lock").write_text(self.head(root) + "\n")
        self.commit(root, "unrelated work")  # the lock file is committed by this one, after the hand edit
        (root / "docs" / "trace.lock").write_text("0" * 40 + "\n")  # and edited again, never committed
        self.assertEqual(self.accept(root, "FR-1: the user agreed")[0], 0)
        self.assertEqual(trace(root, "check")[0], 0)
        self.commit(root, "lock")
        self.assertEqual(trace(root, "check")[0], 0)

    def transcript(self, *calls):
        """A Copilot CLI events.jsonl outside the project, one tool.execution_start per (tool, arguments), ending with
        the tool list a usage checkpoint carries, which names edit and create without calling them."""
        events = [{"type": "session.start", "data": {"sessionId": "s"}}]
        events += [{"type": "tool.execution_start", "data": {"toolCallId": str(i), "toolName": tool, "arguments": args}}
                   for i, (tool, args) in enumerate(calls)]
        events.append({"type": "session.usage_checkpoint", "data": {"promptCacheBreakState": [{"models": {"gpt-6-luna": {
            "tools": [{"name": "edit", "safe": False, "schema_hash": "1"}, {"name": "create", "safe": False,
                                                                              "schema_hash": "2"}]}}}]}})
        path = pathlib.Path(tempfile.mkdtemp()) / "events.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in events))
        return str(path)

    def test_gate_lets_a_session_that_only_wrote_markdown_stop(self):
        # /prd-author writes the PRD before any test exists; holding it would ask for tests in the chat that writes the spec
        root = project({"README.md": PASS})
        prd, code = str(root / "docs" / "PRD.md"), str(root / "src" / "app.py")
        spec_only = self.transcript(("view", {"path": str(root / "README.md")}), ("create", {"path": prd, "file_text": "x"}),
                                    ("edit", {"path": str(root / "docs" / "source-map.md"), "old_str": "a", "new_str": "b"}),
                                    ("bash", {"command": "python3 trace.py lint --strict"}),
                                    ("apply_patch", "*** Begin Patch\n*** Update File: %s\n@@\n-a\n+b\n*** End Patch\n" % prd))
        self.assertIsNone(self.gate(root, uuid.uuid4().hex, transcriptPath=spec_only))
        elsewhere = self.transcript(("create", {"path": str(pathlib.Path(tempfile.mkdtemp()) / "notes.py"), "file_text": ""}))
        self.assertIsNone(self.gate(root, uuid.uuid4().hex, transcriptPath=elsewhere))
        for call in (("edit", {"path": code, "old_str": "a", "new_str": "b"}),
                     ("edit", json.dumps({"path": code, "old_str": "a", "new_str": "b"})),
                     ("apply_patch", "*** Begin Patch\n*** Add File: %s\n+x = 1\n*** End Patch\n" % code),
                     ("create", {"path": "tests/test_app.py", "file_text": "# FR-1\n"}),
                     ("edit", {"old_str": "a", "new_str": "b"})):  # a file that cannot be told counts as code
            reason = self.gate(root, uuid.uuid4().hex, transcriptPath=self.transcript(call))["reason"]
            self.assertIn("Requirements without a test that names them: FR-1", reason)

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_gate_lets_stories_added_after_the_lock_wait_for_their_build(self):
        # a sprint adds stories to the PRD; a bug fix before their build must not be held to them
        root = self.git_project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\n", "README.md": PASS})
        self.assertEqual(trace(root, "lock")[0], 0)
        self.commit(root, "lock")
        (root / "docs" / "PRD.md").write_text(PRD + "- **FR-4** Four\n- **FR-5** Five\n")
        self.commit(root, "sprint 2 stories")
        fix = self.transcript(("edit", {"path": str(root / "src" / "app.py"), "old_str": "a", "new_str": "b"}))
        self.assertIsNone(self.gate(root, uuid.uuid4().hex, transcriptPath=fix))
        self.assertIn("NO TEST names: FR-4, FR-5", trace(root, "check")[1])  # check still lists every requirement
        (root / "tests" / "t2.py").write_text("# FR-4\n")
        self.commit(root, "sprint 2 tests, one story")
        self.assertIsNone(self.gate(root, uuid.uuid4().hex, transcriptPath=fix))
        self.assertEqual(trace(root, "lock")[0], 0)  # the build locks its tests: now it owes every story it was given
        self.assertIn("Requirements without a test that names them: FR-5.",
                      self.gate(root, uuid.uuid4().hex, transcriptPath=fix)["reason"])
        (root / "docs" / "trace.lock").write_text("0" * 40 + "\n")  # a lock git cannot read: every requirement is held
        self.assertIn("FR-5", self.gate(root, uuid.uuid4().hex, transcriptPath=fix)["reason"])

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_a_story_added_after_the_lock_is_held_once_its_milestone_starts(self):
        plan = "## Sprint 1\n- FR-1\n- FR-2\n- FR-3\n- NFR-1\n"
        root = self.git_project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\n", "README.md": PASS, "docs/plan.md": plan})
        self.assertEqual(trace(root, "lock")[0], 0)
        self.commit(root, "lock")
        (root / "docs" / "PRD.md").write_text(PRD + "- **FR-4** Four\n- **FR-5** Five\n")
        (root / "docs" / "plan.md").write_text(plan + "\n## Sprint 2\n- FR-4\n- FR-5\n")
        self.commit(root, "sprint 2")
        build = self.transcript(("create", {"path": str(root / "tests" / "t2.py"), "file_text": "# FR-4\n"}))
        self.assertIsNone(self.gate(root, uuid.uuid4().hex, transcriptPath=build))
        (root / "tests" / "t2.py").write_text("# FR-4\n")
        self.assertIn("Requirements without a test that names them: FR-5.",
                      self.gate(root, uuid.uuid4().hex, transcriptPath=build)["reason"])

    def test_plan_names_the_requirements_no_milestone_delivers(self):
        plan = "# Plan\n## M1 Core\n- FR-1, FR-2\n## M2 Rest\n- FR-3 (needs FR-1 from M1)\n"
        rc, out = trace(project({"docs/plan.md": plan}), "plan")
        self.assertEqual(rc, 1)
        self.assertIn("3/4 requirements named in docs/plan.md", out)
        self.assertIn("M1 Core: 2", out)
        self.assertIn("NOT IN THE PLAN: NFR-1", out)
        rc, out = trace(project({"docs/plan.md": "## M1\nFR-1..FR-3\n## M2\nNFR-1 FR-7\n"}), "plan")
        self.assertEqual(rc, 1)
        self.assertIn("NOT IN THE PLAN: FR-2", out)
        self.assertIn("IDs in the plan but not in the PRD: FR-7", out)
        rc, out = trace(project({"docs/plan.md": "## M1\nFR-1 FR-2 FR-3\n## M2\nNFR-1\n"}), "plan")
        self.assertEqual(rc, 0, out)

    def test_a_code_block_in_a_milestone_does_not_start_another(self):
        plan = "## M1 Core\n- FR-1, FR-2\n\n```bash\n# run the demo\n./demo.sh\n```\n\n- FR-3\n\n## M2 Rest\n- NFR-1\n"
        rc, out = trace(project({"docs/plan.md": plan}), "plan")
        self.assertEqual(rc, 0, out)
        self.assertIn("M1 Core: 3", out)
        self.assertNotIn("run the demo", out)

    def test_a_code_block_not_closed_hides_no_milestone_and_plan_names_it(self):
        plan = "## M1 Core\n- FR-1, FR-2\n```bash\n\n## M2 Rest\n- FR-3\n```bash\n# run the demo\n```\n\n## M3 Last\n- NFR-1\n"
        rc, out = trace(project({"docs/plan.md": plan}), "plan")
        self.assertEqual(rc, 1, out)
        self.assertIn("4/4 requirements named in docs/plan.md", out)
        self.assertIn("M2 Rest: 1", out)
        self.assertIn("code block not closed: docs/plan.md:3, before the ```bash at line 7. Close it", out)

    def test_plan_without_a_plan_file_says_what_to_write(self):
        rc, out = trace(project({}), "plan")
        self.assertEqual(rc, 2)
        self.assertIn("No docs/plan.md yet", out)


PRD_ID = """# Software Requirements

Dokumen ini mengikuti UTF-8 dan ISO-8601. Versi 1.0.

## Functional requirements

| ID | Kebutuhan | Prioritas |
|---|---|---|
| FR-01 | Sistem menampilkan halaman login | Tinggi |
| FR-02 | Sistem mengunci akun setelah 5 kali gagal | Tinggi |
| FR-03 | Admin dapat mengatur ulang kata sandi | Sedang |

- **NFR-01** Halaman login tampil kurang dari 2 detik
- **NFR-02** Data kata sandi disimpan dengan hash
"""


class PrdInAnotherLanguageTest(unittest.TestCase):
    def test_ids_are_found_in_a_prd_written_in_another_language_and_lookalikes_are_not(self):
        rc, out = trace(project({}, prd=PRD_ID), "init")
        self.assertEqual(rc, 0)
        self.assertEqual([line.split()[0] for line in out.splitlines()[1:]], ["FR-1", "FR-2", "FR-3", "NFR-1", "NFR-2"])
        self.assertIn("Sistem mengunci akun", out)

    def test_tests_named_in_another_language_cover_requirements(self):
        files = {"tests/test_login.py": "def test_fr_01_halaman_login(): pass\n# FR-02 kunci akun\n# FR03\n# NFR-01 waktu tampil\n# nfr_02\n"}
        rc, out = trace(project(files, prd=PRD_ID), "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("covered 5/5", out)

    def test_a_waiver_keeps_its_keyword_and_explains_in_any_language(self):
        files = {"tests/t.py": "# FR-01 FR-02 FR-03 NFR-01\n", "docs/trace.md": "- NFR-02: deferred, menunggu keputusan tim keamanan\n"}
        rc, out = trace(project(files, prd=PRD_ID), "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("NFR-2 (deferred", out)

    def test_module_style_ids_and_hierarchical_ids(self):
        prd = "# FSD\n### FSD-LGN-001 Login\n### FSD-LGN-002 Logout\n### FSD-LGN-003 Reset\n- FR-3.1 sub a\n- FR-3.2 sub b\n- FR-3.3 sub c\n"
        root = project({"tests/t.py": "def test_fsd_lgn_001(): pass\n# FSD-LGN-002 FSD-LGN-003\n# FR-3.1\ndef test_fr_3_2(): pass\n"}, prd=prd)
        rc, out = trace(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn("NO TEST names: FR-3.3", out)
        (root / "tests" / "t2.py").write_text("# FR_3_3\n")
        self.assertEqual(trace(root, "check")[0], 0)

    def test_a_test_that_names_a_child_id_covers_its_parent(self):
        prd = "# PRD\n- FR-1 a\n- FR-2 b\n- FR-3 c\n"
        root = project({"tests/t.py": "# FR-1.2 FR-2 FR-3\n"}, prd=prd)
        rc, out = trace(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("not in the PRD", out)

    def test_prefixes_can_be_fixed_with_the_environment(self):
        prd = "# PRD\n- LGN-1 a\n- LGN-2 b\n"
        env = dict(os.environ, TRACE_PREFIXES="LGN")
        p = subprocess.run([sys.executable, str(TRACE), "init", "--root", str(project({}, prd=prd))], capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0)
        self.assertIn("LGN-1", p.stdout)

    def test_spec_kit_feature_spec_is_found(self):
        root = project({"tests/t.py": "# FR-01 FR-02 FR-03 NFR-01 NFR-02\n"})
        (root / "docs" / "PRD.md").unlink()
        (root / "specs" / "001-old").mkdir(parents=True)
        (root / "specs" / "001-old" / "spec.md").write_text("# old\n- REQ-1 a\n- REQ-2 b\n- REQ-3 c\n")
        (root / "specs" / "002-login").mkdir(parents=True)
        (root / "specs" / "002-login" / "spec.md").write_text(PRD_ID)
        self.assertEqual(trace(root, "check")[0], 0)
        (root / ".specify").mkdir()
        (root / ".specify" / "feature.json").write_text('{"feature_directory":"specs/001-old"}')
        rc, out = trace(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn("NO TEST names: REQ-1, REQ-2, REQ-3", out)

    def test_prd_is_found_by_name_in_docs(self):
        root = project({"tests/t.py": "# FR-01 FR-02 FR-03 NFR-01 NFR-02\n"})
        (root / "docs" / "PRD.md").unlink()
        (root / "docs" / "FSD-login.md").write_text(PRD_ID)
        self.assertEqual(trace(root, "check")[0], 0)


def run(root, *args, env=None):
    p = subprocess.run([sys.executable, str(TRACE)] + list(args) + ["--root", str(root)], capture_output=True, text=True,
                       env=dict(os.environ, **(env or {})))
    return p.returncode, p.stdout


def load_trace():
    import importlib.util
    spec = importlib.util.spec_from_file_location("trace_under_test", TRACE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SPEC_PRD = """# PRD

Screens and strings are in `docs/design/FRAMES.md`.

- **FR-1** The sign-in page shows "Continue with Microsoft" and, after a failure, "We could not sign you in. Try again." Example: GET `/signin` -> 200 with "Sign in to QuizCraft".
- **FR-2** Home (H02) greets with "Welcome back, {first name}" and `GET /api/quizzes` lists the quizzes.
- **FR-3** No page shows "Contact sales" or an upgrade prompt.
- **FR-4** The editor (H03) has the button "Save quiz".
- **FR-5** Results (H09) show "Correct answers: {list}".
"""
FRAMES = """# Frames

Sample content used in the frames (invented):

- Quiz "World Capitals", host "Alex Morgan".

`{x}` marks a value filled in at run time. Text in quotes is exact.

### H02 Home

Title "Welcome back, {first name}".

### H03 Editor

Title "World Capitals", button "Save quiz". Empty state: "Nothing here yet, add a question."

### H09 Results

Heading "Final scores" and "Correct answers: Ottawa".
"""
APP = """TEXT = {
  "signin": "Continue with Microsoft",
  "failed": "We could not sign you in. Try again.",
  "home": "Welcome back, {0}",
  "save": "Save quiz",
  "empty": "Nothing here yet, add a question.",
  "scores": "Final scores",
  "correct": "Correct answers: {0}",
}
ROUTES = ["/signin", "/api/quizzes"]
"""
ALL_TESTS = "# FR-1 FR-2 FR-3 FR-4 FR-5\n"


def spec_project(app=APP, tests=ALL_TESTS, prd=SPEC_PRD, **more):
    files = {"src/app.py": app, "tests/test_all.py": tests, "docs/design/FRAMES.md": FRAMES}
    files.update(more)
    return project(files, prd=prd)


class SpecTextTest(unittest.TestCase):
    def test_spec_text_that_the_build_contains_passes(self):
        rc, out = run(spec_project(), "check")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("SPEC TEXT", out)

    def test_a_text_the_spec_quotes_that_no_file_contains_fails_the_check(self):
        app = APP.replace('  "failed": "We could not sign you in. Try again.",\n', "").replace(
            '  "empty": "Nothing here yet, add a question.",\n', "")
        rc, out = run(spec_project(app), "check")
        self.assertEqual(rc, 1)
        self.assertIn('SPEC TEXT NOT IN THE BUILD: FR-1 "We could not sign you in. Try again." (PRD); FR-4 "Nothing here yet, add a question." (docs/design/FRAMES.md:', out)
        self.assertIn(" H03)", out)
        self.assertIn("trace.py accept", out)
        for fine in ("World Capitals", "Contact sales", "Correct answers: Ottawa", "Sign in to QuizCraft", "Continue with"):
            self.assertNotIn(fine, out.split("SPEC TEXT")[1], fine)

    def test_only_a_text_in_the_code_counts_not_one_in_a_test_or_in_the_docs(self):
        app = APP.replace('  "failed": "We could not sign you in. Try again.",\n', "")
        root = spec_project(app, tests=ALL_TESTS + "# We could not sign you in. Try again.\n", **{"docs/notes.md": "We could not sign you in. Try again.\n"})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn("We could not sign you in.", out)

    def test_an_element_line_that_names_its_sample_keeps_the_next_elements_checked(self):
        # mockups.md asks for `date divider (...; sample "Today")`; before 20 Nov 2026 the word "sample" in a list item
        # made every element after it in the section sample content, so their texts were never looked for
        frames = FRAMES.replace(
            'Title "World Capitals", button "Save quiz". Empty state: "Nothing here yet, add a question."',
            '- title (the quiz being edited; sample "World Capitals")\n- button "Save quiz"\n'
            '- empty state "Nothing here yet, add a question."\n- hint "Drag a question to move it"')
        rc, out = run(spec_project(**{"docs/design/FRAMES.md": frames}), "check")
        self.assertEqual(rc, 1, out)
        gaps = out.split("SPEC TEXT NOT IN THE BUILD")[1]
        self.assertIn('FR-4 "Drag a question to move it"', gaps)
        self.assertNotIn("World Capitals", gaps)
        self.assertNotIn("Nothing here yet", gaps)

    def test_a_requirement_that_no_test_names_is_not_held_to_the_build(self):
        app = APP.replace('  "empty": "Nothing here yet, add a question.",\n', "")
        rc, out = run(spec_project(app, tests="# FR-1 FR-2 FR-3 FR-5\n"), "check")
        self.assertNotIn("Nothing here yet", out)
        self.assertEqual(rc, 1)
        self.assertIn("NO TEST names: FR-4", out)
        rc, out = run(spec_project(app, tests="# FR-1 FR-2 FR-3 FR-5\n", **{"docs/trace.md": "- FR-4: deferred, the user asked to skip it\n"}), "check")
        self.assertEqual(rc, 0, out)

    def test_placeholders_numbers_and_clauses_match_the_builds_own_way(self):
        prd = ("# PRD\n- **FR-1** The page shows \"Showing {n} of {N} questions\", \"Remove answer E\", \"Fix before hosting: {problem}\" "
               "and \"events counted: N; rejected: R\".\n")
        app = ('a = "Showing {0} of {1} questions"\nb = "Remove answer {0}"\nc = "Fix before hosting: " + problem\n'
               'd = "events counted: %d; rejected: %d"\n')
        self.assertEqual(run(project({"src/a.py": app, "tests/t.py": "# FR-1\n"}, prd=prd), "check")[0], 0)
        rc, out = run(project({"src/a.py": app.replace("Showing", "Zeige"), "tests/t.py": "# FR-1\n"}, prd=prd), "check")
        self.assertEqual(rc, 1)
        self.assertIn('"Showing {n} of {N} questions"', out)

    def test_commands_and_outputs_in_backticks_and_fenced_code_are_not_labels(self):
        prd = ("# PRD\n- **FR-1** Run `ledger add 5 tea with milk` and read `error: no such account here`.\n"
               "```\nledger add 7 sugar and honey\nTotals were printed for each account\n```\n"
               "- **FR-2** The footer reads `Thanks for using the ledger`.\n")
        rc, out = run(project({"src/a.py": "x = 1\n", "tests/t.py": "# FR-1 FR-2\n"}, prd=prd), "check")
        self.assertEqual(rc, 1)
        gaps = out.split("SPEC TEXT")[1]
        self.assertIn('FR-2 "Thanks for using the ledger" (PRD)', gaps)
        for left_out in ("ledger add", "error: no such", "Totals were"):
            self.assertNotIn(left_out, gaps)

    def test_a_route_must_end_where_the_spec_ends_it_and_may_sit_in_a_route_group(self):
        prd = "# PRD\n- **FR-1** The host downloads `GET /api/import/template` and reads `GET /api/settings`.\n"
        app = 'api = group("/api")\napi.MapGet("/import/template.csv")\napi.MapGet("/{pin}/settings")\n'
        rc, out = run(project({"src/app.cs": app, "tests/t.py": "# FR-1\n"}, prd=prd), "check")
        self.assertEqual(rc, 1)
        self.assertIn('"GET /api/import/template"', out)
        self.assertNotIn('"GET /api/settings"', out)

    def test_a_file_the_spec_names_must_exist_unless_it_is_made_at_run_time(self):
        prd = "# PRD\n- **FR-1** Open `Demo.slnx` and run `scripts/smoke.sh`; the key file is `keys/data.xml`.\n"
        root = project({"src/app.py": "x = 1\n", "scripts/other.sh": "echo\n", "tests/t.py": "# FR-1\n"}, prd=prd)
        rc, out = run(root, "check")
        self.assertEqual(rc, 1)
        gaps = out.split("SPEC TEXT")[1]
        self.assertIn('"Demo.slnx"', gaps)
        self.assertIn('"scripts/smoke.sh"', gaps)
        self.assertNotIn("data.xml", gaps)
        (root / "Demo.slnx").write_text("<Solution/>\n")
        (root / "scripts" / "smoke.sh").write_text("echo\n")
        self.assertEqual(run(root, "check")[0], 0)

    def test_the_example_of_a_requirement_is_for_the_tests_not_the_build(self):
        prd = "# PRD\n- **FR-1** Say hello. Example: input \"hello brave world\" prints \"Greeting for brave world\".\n"
        self.assertEqual(run(project({"src/app.py": "x = 1\n", "tests/t.py": "# FR-1\n"}, prd=prd), "check")[0], 0)

    def test_a_design_generator_or_a_directory_named_in_trace_md_is_not_the_build(self):
        app = APP.replace('  "empty": "Nothing here yet, add a question.",\n', "")
        generator = 'text("Nothing here yet, add a question.")\n'
        self.assertEqual(run(spec_project(app, **{"design-src/frames.py": generator}), "check")[0], 1)
        root = spec_project(app, **{"tools/gen.py": generator})
        self.assertEqual(run(root, "check")[0], 0)
        (root / "docs" / "trace.md").write_text("- Not the build: tools/\n")
        rc, out = run(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn("Nothing here yet", out)

    def test_a_project_without_code_files_has_nothing_to_compare(self):
        rc, out = run(project({"tests/t.py": "# FR-1\n"}, prd="# PRD\n- **FR-1** Shows \"A message with words\".\n"), "check")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("SPEC TEXT", out)

    def test_the_environment_can_turn_the_check_down_or_off(self):
        app = APP.replace('  "failed": "We could not sign you in. Try again.",\n', "")
        rc, out = run(spec_project(app), "check", env={"TRACE_BUILD_TEXT": "warn"})
        self.assertEqual(rc, 0)
        self.assertIn("review, spec text not in the build: FR-1", out)
        rc, out = run(spec_project(app), "check", env={"TRACE_BUILD_TEXT": "off"})
        self.assertEqual(rc, 0)
        self.assertNotIn("spec text", out)

    def test_accept_records_a_reason_and_the_check_stops_failing_for_that_value(self):
        app = APP.replace('  "failed": "We could not sign you in. Try again.",\n', "")
        root = spec_project(app)
        self.assertEqual(run(root, "check")[0], 1)
        rc, out = run(root, "accept", "FR-1", "ok")
        self.assertEqual(rc, 1)
        self.assertIn("Not recorded", out)
        rc, out = run(root, "accept", "FR-1", "the text is not built yet and comes later")
        self.assertEqual(rc, 1)
        self.assertIn("a text still to build", out)
        self.assertNotIn("Accepted spec values", (root / "docs" / "trace.md").read_text() if (root / "docs" / "trace.md").exists() else "")
        rc, out = run(root, "accept", "FR-4", "nothing is wrong with FR-4 here")
        self.assertEqual(rc, 1)
        self.assertIn("FR-4 has no spec text to accept", out)
        rc, out = run(root, "accept", "FR-1", "The build says it with another wording on purpose")
        self.assertEqual(rc, 0, out)
        recorded = (root / "docs" / "trace.md").read_text()
        self.assertIn("## Accepted spec values", recorded)
        self.assertIn('- FR-1 "We could not sign you in. Try again.": The build says it with another wording on purpose', recorded)
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("accepted spec values (docs/trace.md): FR-1 (1)", out)
        rc, out = run(root, "report")
        self.assertIn("accepted with a reason", out)
        self.assertIn("We could not sign you in. Try again.", out)

    def test_accept_can_take_one_value_and_a_new_gap_is_not_covered_by_an_old_reason(self):
        app = APP.replace('  "failed": "We could not sign you in. Try again.",\n', "").replace('  "signin": "Continue with Microsoft",\n', "")
        root = spec_project(app)
        rc, out = run(root, "accept", "FR-1", "the old wording stays on purpose", "--value", "Continue with")
        self.assertEqual(rc, 0, out)
        rc, out = run(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn('FR-1 "We could not sign you in. Try again." (PRD)', out)
        self.assertNotIn('"Continue with Microsoft" (PRD)', out)

    def test_the_stop_hook_holds_the_agent_to_the_spec_text_too(self):
        app = APP.replace('  "failed": "We could not sign you in. Try again.",\n', "")
        root = spec_project(app, **{"README.md": PASS})
        rc, out = trace(root, "gate", json.dumps({"cwd": str(root), "sessionId": uuid.uuid4().hex}))
        self.assertEqual(rc, 0)
        reason = json.loads(out)["reason"]
        self.assertIn("We could not sign you in. Try again.", reason)
        self.assertIn("trace.py accept", reason)
        self.assertEqual(run(root, "accept", "FR-1", "the wording differs on purpose here")[0], 0)
        rc, out = trace(root, "gate", json.dumps({"cwd": str(root), "sessionId": uuid.uuid4().hex}))
        self.assertEqual(out, "")

    def test_value_kinds_and_fragments(self):
        t = load_trace()
        self.assertEqual(t.value_kind("GET /api/quizzes"), "route")
        self.assertEqual(t.value_kind("/api/quizzes/{id}"), "route")
        self.assertEqual(t.value_kind("QuizCraft.slnx"), "file")
        self.assertEqual(t.value_kind("Room:MaxOpenRooms"), "key")
        self.assertEqual(t.value_kind("We could not sign you in."), "message")
        for text in ('{"error": "busy"}', "round(M × (0.5 + 0.5))", "dotnet test --no-build", "https://example.com/x", "Paris",
                     "POST …/duplicate", "Plan, Build, Test, Deploy", "42", "/healthz", "quizcraft.example.com", "Save quiz",
                     "/usr/bin/env"):
            self.assertIsNone(t.value_kind(text), text)
        self.assertEqual(t.fragments("Question {n} of {N}"), ["Question"])
        self.assertEqual(t.fragments("Remove answer E"), ["Remove answer"])
        self.assertEqual(t.fragments("Fix before hosting: Question 4: mark at least one correct answer."),
                         ["Fix before hosting", "Question", "mark at least one correct answer"])
        self.assertEqual(t.fragments("events counted: N; duplicates ignored: D; rejected: R"),
                         ["events counted", "duplicates ignored", "rejected"])
        self.assertEqual(t.fragments("Ledger report YYYY-MM"), ["Ledger report"])


# Each path is a test, or code, for one reason only, so that every part of the folder rule is held by a case.
TEST_PATHS = ("tests/t.py", "test/t.py", "spec/calc.rb", "specs/calc.rb", "__tests__/total.js", "e2e/flow.ts",
              "acceptance/t.py", "src/test/java/Calc.java", "features/steps/quiz_steps.py", "features/support/env.rb",
              "features/quiz.feature", "web/src/features/quiz.feature", "web/src/features/quiz/Quiz.test.tsx",
              "web/src/features/quiz/__tests__/total.ts", "app/features/quiz/tests/views.py")
CODE_PATHS = ("web/src/features/quiz/Quiz.tsx", "app/features/quiz/views.py", "lib/features/quiz/quiz.rb",
              "packages/features/src/flags.ts", "web/src/features/steps/next.ts", "src/app.py")


def load_change():
    import importlib.util
    path = ROOT / "optional" / "sdd" / ".github" / "skills" / "change" / "change.py"
    spec = importlib.util.spec_from_file_location("change_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FeatureFolderTest(unittest.TestCase):
    """features/ holds BDD tests (Gherkin .feature files and their steps), but a feature-sliced app keeps its screens
    in src/features/<name>/. Read as tests there (a workshop test run, 30 Dec 2026), check found 4 texts those screens
    show "not in the build", an ID in a comment there would count as a test, and lock guarded the app's code as
    acceptance tests, so the agent put back dead code it had removed. change.py read them the same way, so /fix-bug
    took a code fix there for a test."""

    def test_every_reader_of_a_path_says_test_or_code_alike(self):
        t, change = load_trace(), load_change()
        root = pathlib.Path(tempfile.mkdtemp())
        paths = TEST_PATHS + CODE_PATHS
        for i, rel in enumerate(paths):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text("[text %02d]\n" % i)
        build = t.Build(root)
        read_as_code = {rel for rel, _ in t.code_files(root)}   # where check looks for out-of-date IDs
        for i, rel in enumerate(paths):
            test = rel in TEST_PATHS
            with self.subTest(path=rel):
                self.assertEqual(t.is_test_file(root / rel, root), test)
                self.assertEqual(t.looks_like_test(rel), test)
                # git prints a path from the repository's top: a project in a folder named app/ is read from its own top
                self.assertEqual(t.looks_like_test("app/" + rel, "app/"), test)
                self.assertEqual("[text %02d]" % i in build.text, not test)
                self.assertIn("[text %02d]" % i, build.with_tests)
                self.assertEqual(rel in read_as_code, not test)
                self.assertEqual(change.test_side(rel), test)
                self.assertEqual(change.code_file(rel), not test)

    def test_check_reads_the_screens_of_a_feature_sliced_app_as_the_build(self):
        rc, out = run(spec_project("", **{"web/src/features/quiz/text.ts": APP}), "check")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("SPEC TEXT", out)
        app = {"web/src/features/quiz/text.ts": APP + "// FR-4\n"}
        rc, out = run(spec_project("", tests="# FR-1 FR-2 FR-3 FR-5\n", **app), "check")
        self.assertEqual(rc, 1)
        self.assertIn("NO TEST names: FR-4", out)
        app["web/src/features/quiz/Quiz.test.tsx"] = "// FR-4\n"
        rc, out = run(spec_project("", tests="# FR-1 FR-2 FR-3 FR-5\n", **app), "check")
        self.assertEqual(rc, 0, out)

    def test_check_still_reads_a_bdd_features_folder_as_tests(self):
        rc, out = run(spec_project(tests="", **{"features/steps/quiz_steps.py": ALL_TESTS}), "check")
        self.assertEqual(rc, 0, out)
        rc, out = run(spec_project(tests="", **{"web/src/features/quiz.feature": "@FR-1 @FR-2 @FR-3 @FR-4 @FR-5\n"}),
                      "check")
        self.assertEqual(rc, 0, out)
        app = APP.replace('  "failed": "We could not sign you in. Try again.",\n', "")
        steps = 'then("We could not sign you in. Try again.")\n'
        rc, out = run(spec_project(app, **{"features/steps/quiz_steps.py": steps}), "check")
        self.assertEqual(rc, 1)
        self.assertIn('SPEC TEXT NOT IN THE BUILD: FR-1 "We could not sign you in. Try again."', out)

    @staticmethod
    def commit(root, message):
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", message],
                       check=True)

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_lock_guards_bdd_steps_but_not_the_code_of_an_app_features_folder(self):
        # at the repository's top, and in a folder named like an app's source folder, which git puts in every path
        for folder in ("", "app"):
            with self.subTest(folder=folder):
                files = {"features/steps/quiz_steps.py": "# FR-1 FR-2 FR-3 NFR-1\nassert True\n",
                         "web/src/features/quiz/api.ts": "export const a = 1;\nexport const b = 2;\n", "README.md": PASS}
                if folder:
                    top = pathlib.Path(tempfile.mkdtemp())
                    root = top / folder
                    shutil.move(str(project(files)), str(root))
                else:
                    top = root = project(files)
                subprocess.run(["git", "-C", str(top), "init", "-q"], check=True)
                self.commit(root, "tests")
                self.assertEqual(trace(root, "lock")[0], 0)
                (root / "web" / "src" / "features" / "quiz" / "api.ts").write_text("export const a = 1;\n")
                self.commit(root, "remove dead code")
                rc, out = trace(root, "check")
                self.assertEqual(rc, 0, out)
                self.assertNotIn("LOST LINES", out)
                self.assertEqual(trace(root, "lock")[0], 0)
                (root / "features" / "steps" / "quiz_steps.py").write_text("# FR-1 FR-2 FR-3 NFR-1\n")
                self.commit(root, "weaker")
                rc, out = trace(root, "check")
                self.assertEqual(rc, 1, out)
                self.assertRegex(out, r"(?m)^LOCKED TESTS LOST LINES since [0-9a-f]{12}: (app/)?features/steps/"
                                      r"quiz_steps\.py \(-1 lines\)$")


class BuildScopeTest(unittest.TestCase):
    """What the text check reads as the build and the coverage reads as tests, held case by case: mutation testing
    (mutmut 2.5.1, 30 Dec 2026) found these rules with no test that fails when one changes."""

    def files(self, files):
        root = pathlib.Path(tempfile.mkdtemp())
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))   # exact sizes
        return root

    def test_the_build_leaves_out_hidden_skipped_and_named_folders(self):
        t = load_trace()
        root = self.files({"src/app.ts": "[in]\n", ".cache/app.ts": "[hidden]\n", "dist/app.js": "[dist]\n",
                           "tools/gen.py": "[named]\n", "scripts/gen/deep/x.py": "[nested]\n",
                           "scripts/run.py": "[kept]\n", "src/a_notes.txt": "[not code]\n", "src/b_app.py": "[b]\n",
                           "src/latin.py": b"x = 'caf\xe9'\n", "Xgen/a.py": "[x first]\n", "genX/a.py": "[x last]\n",
                           "docs/trace.md": "- Not the build: `tools/`, scripts/gen, Xgen/, genX\n"})
        build = t.Build(root)
        for text in ("[in]", "[kept]", "[b]", "x = 'caf"):
            self.assertIn(text, build.text)
        for text in ("[hidden]", "[dist]", "[named]", "[nested]", "[not code]", "[x first]", "[x last]"):
            self.assertNotIn(text, build.text)
        # the code whose IDs check compares with the spec is read the same way
        self.assertEqual([rel for rel, _ in t.code_files(root)],
                         ["scripts/run.py", "src/app.ts", "src/b_app.py", "src/latin.py"])

    def test_reading_stops_at_the_size_limits(self):
        t = load_trace()
        limits = (t.BUILD_MAX_FILE, t.BUILD_MAX_TOTAL)
        self.addCleanup(setattr, t, "BUILD_MAX_FILE", limits[0])
        self.addCleanup(setattr, t, "BUILD_MAX_TOTAL", limits[1])
        t.BUILD_MAX_FILE = 8
        root = self.files({"src/a_big.py": "[big 01]\n", "src/b_fits.py": "[fits1]\n"})
        build = t.Build(root)
        self.assertEqual(("[big 01]" in build.text, "[fits1]" in build.text), (False, True))
        self.assertEqual([rel for rel, _ in t.code_files(root)], ["src/b_fits.py"])
        t.BUILD_MAX_FILE = limits[0]
        three = {"src/a.py": "[tx 01]\n", "src/b.py": "[tx 02]\n", "src/c.py": "[tx 03]\n"}
        for total, read in ((16, 3), (10, 2)):   # a file is read while the text read so far is at most the limit
            t.BUILD_MAX_TOTAL = total
            root = self.files(three)
            build = t.Build(root)
            self.assertEqual(sum(text in build.text for text in ("[tx 01]", "[tx 02]", "[tx 03]")), read, total)
            self.assertEqual(len(list(t.code_files(root))), read, total)

    def test_a_key_or_a_file_the_spec_names_is_found(self):
        t = load_trace()
        for files in ({"src/a.py": "Auth:Issuer", "src/b.py": "x = 1\n"}, {"src/a.py": "Auth:Issuer"},
                      {"tests/a_test.py": "Auth:Issuer", "tests/b_test.py": "y = 2\n"}):
            self.assertTrue(t.in_build("key", "Auth:Issuer", t.Build(self.files(files))), files)
        build = t.Build(self.files({"infra/main.bicep": "param x string\n", "modules/app.bicep": "param y string\n"}))
        self.assertTrue(t.in_build("file", "infra/app.bicep", build))   # a file of that name elsewhere counts
        self.assertFalse(t.in_build("file", "infra/db.bicep", build))

    def test_coverage_leaves_out_hidden_skipped_large_and_unread_files(self):
        t = load_trace()
        filler = "# FR-1\n" + "x" * (1_000_000 - len("# FR-1\n") - 1) + "\n"   # exactly 1,000,000 bytes: read
        root = self.files({"docs/PRD.md": "".join("- **FR-%d** Item %d\n" % (i, i) for i in range(1, 10)),
                           "tests/README.md": "FR-9\n", "tests/test_a.py": "# FR-2\n",
                           ".cache/tests/test_b.py": "# FR-3\n", "node_modules/pkg/tests/test_c.py": "# FR-4\n",
                           "tests/test_latin.py": b"# FR-5 caf\xe9\n", "tests/test_size.py": filler,
                           "tests/test_over.py": filler.replace("# FR-1", "# FR-6") + "x",
                           "tests/data.json": '{"id": "FR-7"}\n', "src/lib_latin.rs": b"#[cfg(test)]\n// FR-8 caf\xe9\n"})
        self.assertEqual(sorted(t.coverage(root, t.load_spec(root, None))), ["FR-1", "FR-2", "FR-5", "FR-8"])
        self.assertFalse(t.is_test_file(root / "tests" / "data.json", root))

    def test_a_file_that_cannot_be_read_is_skipped_not_the_rest_of_its_folder(self):
        # a file another process holds open, as antivirus or an editor can on Windows: reading it raises OSError. The
        # first file read in each folder fails, whatever order the file system lists them in
        t = load_trace()
        root = self.files({"docs/PRD.md": "- **FR-1** One\n", "src/a.py": "[one]\n", "src/b.py": "[two]\n",
                           "tests/a_test.py": "# FR-1\n", "tests/b_test.py": "# FR-1\n"})
        read_text, failed = pathlib.Path.read_text, set()

        def locked(path, *args, **kwargs):
            if path.parent.name in ("src", "tests") and path.parent not in failed:
                failed.add(path.parent)
                raise PermissionError(13, "in use by another process", str(path))
            return read_text(path, *args, **kwargs)

        with unittest.mock.patch.object(pathlib.Path, "read_text", locked):
            build = t.Build(root)
            self.assertEqual(sum(text in build.text for text in ("[one]", "[two]")), 1)
            failed.clear()
            self.assertEqual(sorted(t.coverage(root, t.load_spec(root, None))), ["FR-1"])
            failed.clear()
            self.assertEqual([rel for rel, _ in t.code_files(root)], ["src/b.py"])


class QuotedTextTest(unittest.TestCase):
    """PRDs often write an exact text as a quoted string in backticks: `"Hapus pesan ini?"`. Before 20 Nov 2026 the
    quotes stayed in the value, so a test with 'Hapus pesan ini?' was reported as not using it, and the build check
    skipped every such text (in a 28-requirement workshop PRD it checked 0 screen messages; with this, 20)."""

    PRD = ('# PRD\n- **FR-01** Halaman menampilkan judul `"Pesan Kantor"`, pesan kosong `"Tidak ada percakapan baru"` dan '
           'konfirmasi `"Hapus pesan ini?"` dengan `"Batal"`. Badge `"Anggota ({n})"`. Respons `{"id": "x"}` dan '
           '`"a": "b"` bukan teks layar.\n')
    TESTS = ("test('fr_01_empty_and_confirm', async () => { see('Pesan Kantor'); see('Tidak ada percakapan baru');\n"
             "  see('Hapus pesan ini?'); see('Batal'); see('Anggota (4)'); see('x'); });\n")
    APP = "export const empty = 'Tidak ada percakapan baru';\nexport const ask = 'Hapus pesan ini?';\n"

    def test_a_quoted_text_in_backticks_is_that_text_for_the_tests_and_the_build(self):
        root = project({"tests/fr.spec.ts": self.TESTS, "src/app.ts": self.APP, "README.md": PASS}, prd=self.PRD)
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("review, PRD values", out)
        (root / "src" / "app.ts").write_text("export const ask = 'Hapus pesan ini?';\n")
        rc, out = run(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn('SPEC TEXT NOT IN THE BUILD: FR-1 "Tidak ada percakapan baru" (PRD)', out)

    def test_unquote_keeps_json_commands_and_quotes_inside(self):
        t = load_trace()
        self.assertEqual(t.unquote('"Sign in"'), "Sign in")
        self.assertEqual(t.unquote("“Masuk”"), "Masuk")
        self.assertEqual(t.unquote("'Don't save'"), "Don't save")
        for kept in ('"a": "b"', '{"id": "x"}', "npm test", '" padded "', '"say "hi" twice"'):
            self.assertEqual(t.unquote(kept), kept, kept)
        self.assertEqual(t.example_literals(['`"Anggota ({n})"` and `"Hapus pesan ini?"`']), ["Hapus pesan ini?"])


class TestTimeoutTest(unittest.TestCase):
    def test_the_readme_sets_how_long_the_test_command_may_run(self):
        slow = "Test command: %s -c \"import time; time.sleep(3)\"\n" % sys.executable
        root = project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\n", "README.md": slow + "Test timeout: 1\n"})
        rc, out = run(root, "check", "--run", env={"TRACE_TEST_TIMEOUT": ""})
        self.assertEqual(rc, 1)
        self.assertIn("did not finish within 1 s", out)
        self.assertIn("write `Test timeout: <seconds>`", out)
        (root / "README.md").write_text(slow + "Test timeout: 30 s\n")
        self.assertEqual(run(root, "check", "--run", env={"TRACE_TEST_TIMEOUT": ""})[0], 0)
        self.assertEqual(run(root, "check", "--run", env={"TRACE_TEST_TIMEOUT": "1"})[0], 1)


class GateBudgetTest(unittest.TestCase):
    """Copilot stops a hook at its timeoutSec and lets the agent finish with no check, so the gate must answer first."""

    # the test command's own process sleeps 20 s; the runner it starts writes late.txt after 3 s unless it is ended too
    SLOW = ("import subprocess, sys, time\n"
            "subprocess.Popen([sys.executable, '-c', \"import pathlib, time; time.sleep(3); "
            "pathlib.Path('late.txt').write_text('x')\"])\n"
            "time.sleep(20)\n")

    def gate(self, root, **env):
        full = dict({k: v for k, v in os.environ.items() if not k.startswith("TRACE_")}, **env)
        payload = json.dumps({"cwd": str(root), "sessionId": uuid.uuid4().hex})
        p = subprocess.run([sys.executable, str(TRACE), "gate", "--root", str(root)], input=payload, capture_output=True,
                           text=True, env=full, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout) if p.stdout else None

    def test_a_suite_longer_than_the_hook_allows_is_ended_in_time_and_named(self):
        readme = "Test command: %s slow.py\nTest timeout: 60\n" % sys.executable
        root = project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\n", "slow.py": self.SLOW, "README.md": readme})
        start = time.monotonic()
        decision = self.gate(root, TRACE_GATE_TIMEOUT="31")
        self.assertLess(time.monotonic() - start, 15)
        self.assertEqual(decision["decision"], "block")
        self.assertIn("did not finish within 1 s, all the time this check has", decision["reason"])
        self.assertIn("`Test timeout:` allows 60 s", decision["reason"])
        self.assertIn("TRACE_GATE_TIMEOUT", decision["reason"])
        time.sleep(max(0.0, start + 5 - time.monotonic()))
        self.assertFalse((root / "late.txt").exists(), "the runner the test command started was left running")

    def test_a_test_timeout_inside_the_budget_says_how_long_the_check_can_wait(self):
        readme = "Test command: %s slow.py\nTest timeout: 1\n" % sys.executable
        root = project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\n", "slow.py": self.SLOW, "README.md": readme})
        reason = self.gate(root, TRACE_GATE_TIMEOUT="60")["reason"]
        self.assertIn("did not finish within 1 s. A slow suite is not a failing test", reason)
        self.assertIn("(this check can wait 30 s at most)", reason)

    def test_the_shipped_hook_configs_give_the_gate_the_time_it_plans_for(self):
        t = load_trace()
        for path in (ROOT / "optional" / "hooks" / "trace-gate.json",
                     ROOT / "plugins" / "frugal-gate" / "com.github.copilot" / "hooks" / "hooks.json"):
            entry = json.loads(path.read_text(encoding="utf-8"))["hooks"]["agentStop"][0]
            self.assertEqual(entry["timeoutSec"], t.GATE_TIMEOUT, path)
        self.assertGreater(t.GATE_TIMEOUT - t.GATE_MARGIN, t.DEFAULT_TEST_TIMEOUT)


class TranscriptEditsTest(unittest.TestCase):
    """Which files a session's edit tool calls name, in the shapes Copilot writes them."""

    def edits(self, *events):
        return load_trace().transcript_edits("".join(json.dumps(e) + "\n" for e in events))

    def test_copilot_cli_events(self):
        calls = [{"name": "edit", "arguments": {"path": "/p/src/a.py", "old_str": "x", "new_str": "y"}},
                 {"name": "apply_patch", "arguments": "*** Begin Patch\n*** Update File: /p/docs/PRD.md\n*** Move to: "
                                                       "/p/docs/spec.md\n*** Delete File: /p/old.txt\n*** End Patch\n"}]
        found = self.edits({"type": "assistant.message", "data": {"toolRequests": calls}},
                           {"type": "hook.start", "data": {"input": {"toolName": "create", "toolArgs": json.dumps(
                               {"path": "/p/b.ts", "file_text": ""})}}},
                           {"type": "tool.execution_start", "data": {"toolName": "view", "arguments": {"path": "/p/c.py"}}})
        self.assertEqual(sorted(found), ["/p/b.ts", "/p/docs/PRD.md", "/p/docs/spec.md", "/p/old.txt", "/p/src/a.py"])

    def test_a_tool_list_is_not_an_edit(self):
        checkpoint = {"type": "session.usage_checkpoint", "data": {"tools": [{"name": "edit", "schema_hash": "1"}]}}
        self.assertEqual(self.edits({"type": "session.start", "data": {}}, checkpoint), [])
        self.assertIsNone(self.edits(checkpoint))  # no form known here: the caller falls back to EDIT_TOOL

    def test_other_shapes_and_files_that_cannot_be_told(self):
        found = self.edits({"name": "multi_replace_string_in_file", "arguments": json.dumps(
            {"replacements": [{"filePath": "/p/README.md"}, {"filePath": "/p/app.cs"}]})},
            {"tool_name": "str_replace_editor", "tool_input": {"command": "create", "path": "/p/x.go"}},
            {"name": "edit_notebook_file", "parameters": {"cellId": "3"}})
        self.assertEqual(found, ["/p/README.md", "/p/app.cs", "/p/x.go", None])


class SourceMapTest(unittest.TestCase):
    """Run 3 of a workshop build (20 Nov 2026): a PRD written from a 21-page FSD left out 8 in-scope items nobody had
    ruled out (an eye icon, a typing indicator, four length limits, a "new chat" choice). `trace.py source` lists every
    item of the converted source and what docs/source-map.md says became of it."""

    # the shape MarkItDown gives a PDF: contents with page numbers, numbered headings, tables as text, bullets
    FSD = ("Task app\nFunctional Specification Document\n\nContents\n1. Introduction 3\n2.1. Sign in 4\n\n"
           "2.1.1. Feature description\nThe sign-in page lets an employee enter with an email and a password, or with\n"
           "single sign-on, and keeps a session on the device.\n\n"
           "2.1.2. Fields\nTable 2-1 Fields of the sign-in page\nNo Name Type Data Status Notes\nType\n"
           "1 Email TSL APN (100) M The company email\n(@example.com)\n"
           "2 Password TSL APN (50) M Masked; an eye icon shows or hides\nit\n"
           "3 Sign in with SSO BTN Opens the company SSO page\n\n"
           "Figure 2-1 Sign-in flow\n\n2.1.3. Rules\n- The Sign in button is active only when both fields are filled.\n"
           "- After 5 failed attempts in a row the account is locked for 15 minutes.\n")
    PRD = ("# PRD\n\n- **FR-1** Sign in with email and password. Example: valid -> the task list.\n"
           "- **FR-2** Email at most 100 characters, password at most 50. Example: the 101st character is refused.\n"
           "- **FR-3** Lock after 5 failures for 15 minutes. Example: the 5th failure shows \"Account locked\".\n\n"
           "## Out of scope\n\n- SSO.\n")

    def root(self, source_map=None, **more):
        files = {"docs/source/fsd.md": self.FSD}
        if source_map is not None:
            files["docs/source-map.md"] = source_map
        files.update(more)
        root = project(files, prd=self.PRD)
        self.addCleanup(shutil.rmtree, str(root), True)
        return root

    def test_every_item_kind_is_listed_and_the_contents_and_column_names_are_not(self):
        items = [text for _, _, text in load_trace().source_items(self.root() / "docs/source/fsd.md")]
        self.assertEqual(items, [
            "The sign-in page lets an employee enter with an email and a password, or with single sign-on, and keeps "
            "a session on the device.",
            "1 Email TSL APN (100) M The company email (@example.com)",
            "2 Password TSL APN (50) M Masked; an eye icon shows or hides it",
            "3 Sign in with SSO BTN Opens the company SSO page",
            "Figure 2-1 Sign-in flow",
            "The Sign in button is active only when both fields are filled.",
            "After 5 failed attempts in a row the account is locked for 15 minutes."])

    def test_an_item_nobody_accounted_for_fails_until_it_maps_to_a_requirement_or_a_decision(self):
        partial = ('# Source map\n\n- "1 Email TSL" -> FR-1, FR-2\n- "2 Password TSL APN" -> FR-2\n'
                   '- "After 5 failed attempts" -> FR-3\n')
        root = self.root(partial)
        rc, out = run(root, "source")
        self.assertEqual(rc, 1, out)
        self.assertIn("7 items; 3 to requirements, 0 left out by a decision, 0 not requirements, 4 not accounted for", out)
        self.assertIn('L9 "The sign-in page lets an employee', out)
        self.assertIn('L25 "The Sign in button is active only when both fields are filled."', out)
        self.assertIn("is a question for the owner, not a line", out)
        rc, out = run(root, "lint", "--strict")
        self.assertEqual(rc, 1, out)
        self.assertIn("source items not accounted for in docs/source-map.md", out)
        full = partial + ('- "The sign-in page lets" -> FR-1\n- "3 Sign in with SSO" -> out of scope: the owner '
                          'ruled out SSO (answer 2)\n- "Figure 2-1 Sign-in flow" -> FR-1, FR-3\n'
                          '- "The Sign in button is active" -> FR-1\n')
        (root / "docs" / "source-map.md").write_text(full)
        rc, out = run(root, "source")
        self.assertEqual(rc, 0, out)
        self.assertIn("6 to requirements, 1 left out by a decision, 0 not requirements, 0 not accounted for", out)
        self.assertEqual(run(root, "lint", "--strict")[0], 0)
        rc, out = run(root, "report")
        self.assertIn('Left out by a decision (docs/source-map.md):\n- "3 Sign in with SSO" -> out of scope: the owner', out)

    def test_bad_map_lines_are_reported_not_ignored(self):
        bad = ('- "1 Email TSL" -> FR-9\n- "2 Password" -> FR-2\n- "nothing like this here" -> FR-1\n'
               '- "3 Sign in with SSO" -> out of scope\n- "After 5 failed" -> later\n'
               '- "Masked; "an eye icon"" -> FR-2\n')
        rc, out = run(self.root(bad), "source")
        self.assertEqual(rc, 1, out)
        for text in ("docs/source-map.md:1: FR-9 not in the PRD", "docs/source-map.md:2: quote at least 3 words",
                     'docs/source-map.md:3: "nothing like this here" is in no item',
                     "docs/source-map.md:4: say why after `out of scope:`",
                     "docs/source-map.md:5: no requirement ID, decision or ADR",
                     "docs/source-map.md:6: not read as a map line"):
            self.assertIn(text, out)

    def test_a_range_covers_the_items_between_and_a_broad_quote_is_refused(self):
        legend = "| Code | Meaning |\n| --- | --- |\n| TSL | Textbox |\n| BTN | Button |\n| TAB | Tab |\n| CKB | Box |\n\n"
        root = self.root('- "TSL Textbox" .. "CKB Box" -> not a requirement: the legend of field types\n'
                         '- "TSL" -> FR-1\n', **{"docs/source/fsd.md": legend + self.FSD})
        acc = load_trace().source_accounting(root)
        kinds = [(text, kind) for _, _, _, text, kind in acc["items"][:4]]
        self.assertEqual(kinds, [("TSL Textbox", "not a requirement"), ("BTN Button", "not a requirement"),
                                 ("TAB Tab", "not a requirement"), ("CKB Box", "not a requirement")])
        (root / "docs" / "source-map.md").write_text('- "Textbox TSL APN" -> FR-1\n- "M The company" -> FR-1\n'
                                                     '- "TSL APN (" -> FR-1\n')
        problems = load_trace().source_accounting(root)["problems"]
        self.assertTrue(any("is in no item" in p for p in problems), problems)

    def test_a_word_table_gives_one_item_per_row_and_no_source_means_no_check(self):
        brief = "# Brief\n\n| ID | Rule |\n|---|---|\n| R1 | Export to CSV with a header row |\n| R2 | Import XLSX |\n"
        root = self.root(**{"docs/source/fsd.md": brief})
        texts = [t for _, _, t in load_trace().source_items(root / "docs/source/fsd.md")]
        self.assertEqual(texts, ["R1 Export to CSV with a header row", "R2 Import XLSX"])
        (root / "docs" / "source" / "fsd.md").unlink()
        rc, out = run(root, "source")
        self.assertEqual(rc, 0, out)
        self.assertIn("No source document", out)
        rc, out = run(root, "lint", "--strict")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("source", out.split("test command")[1])

    def test_the_source_map_is_never_a_design_document(self):
        prd = self.PRD + "\nSee docs/source-map.md for the FSD's items.\n"
        root = project({"docs/source-map.md": '- "1 Email TSL" -> FR-1 "Shown nowhere at all ever"\n',
                        "tests/t.py": "# FR-1 FR-2 FR-3\n", "src/app.py": "x = 1\n"}, prd=prd)
        self.addCleanup(shutil.rmtree, str(root), True)
        rc, out = run(root, "check")
        self.assertNotIn("Shown nowhere", out)

    def test_show_prints_the_source_items_the_map_links_to_the_requirement(self):
        # an answer turned a source's latency target for 200 participants into 10 games of 200 at once, and no chat
        # that read the requirement afterwards saw the source's number (6 Dec 2026)
        root = self.root('- "1 Email TSL" .. "3 Sign in with SSO" -> FR-1, FR-2\n- "After 5 failed attempts" -> FR-3\n')
        rc, out = run(root, "show", "FR-3")
        self.assertEqual(rc, 0, out)
        self.assertIn("-- docs/source/fsd.md:26  source item, linked to FR-3 by docs/source-map.md:2\n"
                      "After 5 failed attempts in a row the account is locked for 15 minutes.", out)
        rc, out = run(root, "show", "FR-2")
        self.assertIn("1 Email TSL APN (100) M The company email (@example.com)", out)
        self.assertIn("3 Sign in with SSO BTN", out)
        self.assertNotIn("After 5 failed", out)
        # a range that links more items than show prints: those that share the requirement's numbers and words first
        (root / "docs" / "source-map.md").write_text('- "The sign-in page lets" .. "After 5 failed attempts" -> FR-3\n')
        rc, out = run(root, "show", "FR-3")
        self.assertIn("After 5 failed attempts in a row", out)
        self.assertNotIn("3 Sign in with SSO", out)
        self.assertIn("[3 more source items linked to FR-3 in docs/source-map.md]", out)
        self.assertNotIn("source item", run(project({"tests/t.py": "# FR-1\n"}), "show", "FR-1")[1])


@unittest.skipUnless(shutil.which("git"), "needs git")
class TestsChangeFilesTest(unittest.TestCase):
    """Run 3 of the workshop build (20 Nov 2026): the tests rewrote the guide's screenshots in docs/ on every run, so
    every later chat started from two changed files nobody had made."""

    def repo(self, command):
        root = project({"tests/t.py": "# FR-1 FR-2 FR-3 NFR-1\n", "docs/shot.txt": "old\n",
                        "README.md": "Test command: %s -c \"%s\"\n" % (sys.executable, command)})
        self.addCleanup(shutil.rmtree, str(root), True)
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@example.com")
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
            subprocess.run(["git", "-C", str(root)] + args, check=True, capture_output=True, env=env)
        return root

    def test_check_run_and_the_gate_fail_when_the_tests_change_a_file_git_does_not_ignore(self):
        root = self.repo("import time; open('docs/shot.txt', 'w').write(str(time.time()))")
        rc, out = run(root, "check", "--run")
        self.assertEqual(rc, 1, out)
        self.assertIn("tests pass", out)
        self.assertIn("TESTS CHANGED FILES: the test command changed or created files that git does not ignore: "
                      "docs/shot.txt.", out)
        problems = load_trace().gate_problems(root, None)
        self.assertTrue(any(p.startswith("TESTS CHANGED FILES") for p in problems), problems)

    def test_output_in_an_ignored_folder_and_a_change_made_before_the_run_do_not_count(self):
        root = self.repo("import os, time; os.makedirs('out', exist_ok=True); "
                         "open('out/shot.txt', 'w').write(str(time.time()))")
        (root / ".gitignore").write_text("out/\n")
        (root / "docs" / "shot.txt").write_text("edited by hand\n")
        rc, out = run(root, "check", "--run")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("TESTS CHANGED FILES", out)


class ShowTest(unittest.TestCase):
    def test_show_prints_the_whole_requirement_and_the_frames_it_names(self):
        long_tail = "and then " + "x" * 200 + " the end of a long requirement."
        prd = SPEC_PRD.replace('has the button "Save quiz".', 'has the button "Save quiz" ' + long_tail)
        root = spec_project(prd=prd)
        rc, out = run(root, "show", "FR-4", "fr5")
        self.assertEqual(rc, 0, out)
        self.assertIn("== FR-4  docs/PRD.md:", out)
        self.assertIn("tests/test_all.py:1", out)
        self.assertIn("the end of a long requirement.", out)
        self.assertIn("H03 Editor", out)
        self.assertIn("Nothing here yet, add a question.", out)
        self.assertIn("== FR-5  docs/PRD.md:", out)
        self.assertIn("Final scores", out)
        self.assertNotIn("Welcome back, {first name}\".\n\n###", out)
        rc, out = run(root, "show", "FR-4")
        self.assertNotIn("Final scores", out)

    def test_show_adds_the_lines_of_other_documents_that_name_the_id_or_the_route(self):
        prd = SPEC_PRD.replace("`docs/design/FRAMES.md`", "`docs/design/FRAMES.md` and `ARCHITECTURE.md`")
        arch = "# Architecture\n\n| Route | Who | What |\n| --- | --- | --- |\n| `GET /api/quizzes` | host | The list (FR-2) |\n| `GET /api/other` | host | Other |\n"
        root = spec_project(prd=prd, **{"docs/ARCHITECTURE.md": arch})
        rc, out = run(root, "show", "FR-2")
        self.assertEqual(rc, 0, out)
        self.assertIn("docs/ARCHITECTURE.md:5  names FR-2", out)
        self.assertIn("| `GET /api/quizzes` | host | The list (FR-2) |", out)
        self.assertNotIn("/api/other", out)

    def test_show_finds_a_document_by_its_name_alone_or_by_ref(self):
        prd = SPEC_PRD.replace("`docs/design/FRAMES.md`", "`FRAMES.md`")
        self.assertIn("Nothing here yet", run(spec_project(prd=prd), "show", "FR-4")[1])
        prd = SPEC_PRD.replace("Screens and strings are in `docs/design/FRAMES.md`.", "")
        root = spec_project(prd=prd)
        self.assertNotIn("Nothing here yet", run(root, "show", "FR-4")[1])
        self.assertIn("Nothing here yet", run(root, "show", "FR-4", "--ref", "docs/design/FRAMES.md")[1])

    def test_show_does_not_cut_a_section_silently(self):
        frames = FRAMES.replace('Title "World Capitals", button "Save quiz".',
                                "\n".join("Line %03d %s" % (i, "y" * 90) for i in range(120)))
        root = spec_project(**{"docs/design/FRAMES.md": frames})
        rc, out = run(root, "show", "FR-4")
        self.assertIn("[", out)
        self.assertRegex(out, r"\[\d+ more lines: view docs/design/FRAMES.md from line \d+\]")
        self.assertIn("Line 000", out)
        self.assertNotIn("Line 119", out)

    def test_show_names_an_unknown_id(self):
        rc, out = run(spec_project(), "show", "FR-99")
        self.assertEqual(rc, 2)
        self.assertIn("FR-99 is not a requirement ID", out)
        self.assertEqual(run(spec_project(), "show")[0], 2)


def big_project(n=120):
    """A PRD as long as QuizCraft's: n requirements, each with a quoted value its test does not use, half waived."""
    prd = "# PRD\n" + "".join('- **FR-%d** Requirement %d of a long spec says "%s value %d of this requirement" and more '
                               'words to fill the line.\n' % (i, i, "Quoted", i) for i in range(1, n + 1))
    tests = "".join("# FR-%d\n" % i for i in range(1, n // 2 + 1))
    waived = "".join("- FR-%d: deferred, the user asked to leave requirement %d for a later release\n" % (i, i)
                     for i in range(n // 2 + 1, n + 1))
    return project({"tests/test_all.py": tests, "docs/trace.md": waived, "README.md": PASS}, prd=prd)


class OutputSizeTest(unittest.TestCase):
    """Agent tools save a long result to a file (8 KB in Copilot) that the agent then reads back in more requests."""

    def test_check_stays_short_and_names_what_it_left_out(self):
        root = big_project()
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertLess(len(out), 6000)
        self.assertIn("covered 60/120", out)
        self.assertRegex(out, r"waived: FR-61 \(deferred.*; \d+ more: .*FR-120 \(reasons in docs/trace\.md\)")
        self.assertRegex(out, r"review, PRD values not in its tests: FR-1 \(Quoted value 1 of this requirement\).*; "
                              r"\d+ more requirements: .*FR-60 ")
        rc, full = run(root, "check", "--all")
        self.assertIn("FR-120 (deferred, the user asked to leave requirement 120", full)
        self.assertIn("FR-60 (Quoted value 60 of this requirement)", full)

    def test_report_lists_what_is_not_covered_and_prints_the_whole_table_on_request(self):
        root = big_project()
        (root / "docs" / "trace.md").write_text("- FR-61: deferred, later\n")
        rc, out = run(root, "report")
        self.assertEqual(rc, 1)
        self.assertLess(len(out), 6000)
        self.assertIn("120 requirements: 60 covered by tests, 1 waived, 59 with no test", out)
        self.assertIn("| FR-61 | Requirement 61 of a long spec", out)
        self.assertNotIn("| FR-1 |", out)
        self.assertRegex(out, r"and \d+ more not covered: .*FR-120")
        rc, full = run(root, "report", "--all")
        self.assertIn("| FR-1 | Requirement 1 of a long spec", full)
        self.assertIn("| FR-120 |", full)

    def test_init_cuts_the_texts_but_lists_every_id(self):
        rc, out = run(big_project(), "init")
        self.assertEqual(rc, 0)
        self.assertLess(len(out), 6800)
        ids = [line.split()[0] for line in out.splitlines()[2:]]
        self.assertEqual(ids, ["FR-%d" % i for i in range(1, 121)])
        self.assertIn("trace.py init --all", out)
        self.assertNotIn("and more words", out)
        self.assertIn("and more words", run(big_project(), "init", "--all")[1])

    def test_show_stops_before_a_long_output_and_names_the_ids_left(self):
        frames = FRAMES + "".join("\n### H%02d Screen %d\n\n%s\n" % (i, i, "Words of the frame. " * 150) for i in range(20))
        prd = SPEC_PRD + "".join("- **FR-%d** Screen H%02d shows its texts.\n" % (10 + i, i) for i in range(20))
        root = spec_project(prd=prd, **{"docs/design/FRAMES.md": frames})
        ids = ["FR-%d" % (10 + i) for i in range(20)]
        rc, out = run(root, "show", *ids)
        self.assertLess(len(out), 9000)
        self.assertIn("== FR-10", out)
        self.assertRegex(out, r"\[stopped before FR-\d+.*: run `trace.py show FR-\d+")
        self.assertIn("FR-29", out.split("stopped before")[1])
        self.assertIn("== FR-29", run(root, "show", *ids, "--all")[1])


# OpenSpec 2.2.0 layout (github.com/Fission-AI/OpenSpec, docs/concepts.md): the specs say what the system does now, a
# change folder says what it will do, and archiving applies RENAMED, REMOVED, MODIFIED and ADDED in that order.
AUTH_SPEC = """# Auth Specification

## Purpose
Authentication and sessions.

### Requirement: Not one
Outside the Requirements section, so OpenSpec does not read it.

## Requirements

### Requirement: User Authentication
The system SHALL issue a token after a successful sign-in.

#### Scenario: Valid credentials
- WHEN the user signs in with valid credentials
- THEN the response holds a token

### Requirement: Session Expiration
The system MUST expire sessions after 30 minutes of inactivity.

#### Scenario: Idle timeout
- WHEN 30 minutes pass without activity
- THEN the session is invalidated

```markdown
### Requirement: Inside a fence
```

### Requirement: Remember Me
The system SHALL keep a user signed in for 30 days when asked.

#### Scenario: Remember me ticked
- WHEN the user ticks remember me
- THEN the session lasts 30 days
"""
DELTA = """# Delta for Auth

## ADDED Requirements

### Requirement: Two-Factor Authentication
The system MUST ask for a one-time code after the password.

#### Scenario: OTP challenge
- WHEN a user with 2FA submits valid credentials
- THEN the page shows "Enter the code from your app"

## MODIFIED Requirements

### Requirement: Session Expiration
The system MUST expire sessions after 15 minutes of inactivity.

#### Scenario: Idle timeout
- WHEN 15 minutes pass without activity
- THEN the session is invalidated

## REMOVED Requirements

### Requirement: Remember Me
(Replaced by 2FA.)

## RENAMED Requirements
- FROM: `### Requirement: User Authentication`
- TO: `### Requirement: Password Sign-In`
"""
STARTED = "## 1. Auth\n- [x] 1.1 Add the code step\n- [ ] 1.2 Shorten the session\n"
NOT_STARTED = "## 1. Auth\n- [ ] 1.1 Add the code step\n"
OS_TESTS = ("def test_password_sign_in_returns_a_token(): pass\n"
            "def test_session_expiration_after_15_minutes(): pass\n"
            "class TwoFactorAuthenticationTest: pass\n")


def openspec_project(files=None, tasks=STARTED, delta=DELTA):
    root = pathlib.Path(tempfile.mkdtemp())
    layout = {"openspec/specs/auth/spec.md": AUTH_SPEC, "openspec/changes/add-2fa/proposal.md": "## Why\nPhishing.\n",
              "openspec/changes/add-2fa/tasks.md": tasks, "openspec/changes/add-2fa/specs/auth/spec.md": delta}
    layout.update(files or {})
    for name, text in layout.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def git_commit(root, message):
    for args in (["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", message]):
        subprocess.run(["git", "-C", str(root)] + args, check=True)


class OpenSpecTest(unittest.TestCase):
    def test_the_requirements_of_a_change_in_progress_are_held_to_tests(self):
        root = openspec_project()
        rc, out = run(root, "init")
        self.assertEqual(rc, 0)
        self.assertIn("3 requirements in openspec/ (change add-2fa (1/2 tasks))", out)
        self.assertIn("OpenSpec: openspec/specs/auth/spec.md:6: a `### Requirement:` outside `## Requirements`", out)
        self.assertEqual([line.split(":")[0] for line in out.splitlines()[1:] if not line.startswith("OpenSpec:")],
                         ["Password Sign-In", "Session Expiration", "Two-Factor Authentication"])
        self.assertIn("15 minutes", out)
        rc, out = run(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn("NO TEST names: Password Sign-In, Session Expiration, Two-Factor Authentication", out)
        (root / "tests").mkdir()
        (root / "tests" / "test_auth.py").write_text(OS_TESTS)
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("covered 3/3", out)
        self.assertIn("review, scenario values not in its tests: Two-Factor Authentication (Enter the code from your app)", out)

    def test_a_change_nobody_started_waits_until_a_task_is_checked_or_it_is_named(self):
        root = openspec_project(tasks=NOT_STARTED)
        rc, out = run(root, "check")
        self.assertEqual(rc, 2)
        self.assertIn("nothing to check. 3 requirements are in openspec/specs", out)
        self.assertIn("changes not started: add-2fa", out)
        rc, out = run(root, "check", env={"TRACE_OPENSPEC_CHANGE": "add-2fa"})
        self.assertEqual(rc, 1)
        self.assertIn("NO TEST names: Password Sign-In, Session Expiration, Two-Factor Authentication", out)
        rc, out = run(root, "check", env={"TRACE_OPENSPEC_SCOPE": "all"})
        self.assertIn("NO TEST names: User Authentication, Session Expiration, Remember Me", out)
        self.assertNotIn("Inside a fence", out)
        self.assertNotIn("Not one", out)
        self.assertIn("3 requirements in openspec/ (change add-2fa (0/1 tasks))", run(root, "lint")[1])

    def test_a_test_names_a_requirement_by_its_words_in_any_spelling_or_by_its_file_name(self):
        t = load_trace()
        key = t.word_run("Session Expiration")[0]
        spec = t.Spec(pathlib.Path("."), [], [], {"Session Expiration": ""}, set(), {}, names={"Session Expiration": key})
        for text in ("def test_session_expiration_15(): pass", "class SessionExpirationTest", "it('session-expiration')",
                     "Session  expiration", "func TestSessionExpiration(t *testing.T)"):
            self.assertEqual(spec.rids_in(text), ["Session Expiration"], text)
        for text in ("sessionexpirations", "the session expirationdate", "session expiry"):
            self.assertEqual(spec.rids_in(text), [], text)
        self.assertEqual(t.word_run("OAuth2 HTTPServer 2FA")[0], "oauth2httpserver2fa")
        root = openspec_project({"tests/two_factor_authentication_test.go": "func TestCodeStep(t *testing.T) {}\n",
                                 "tests/test_rest.py": "def test_password_sign_in(): pass\n# SessionExpiration\n"})
        rc, out = run(root, "report")
        self.assertIn("| Two-Factor Authentication | The system MUST ask for a one-time code after the password. | "
                      "tests/two_factor_authentication_test.go | covered |", out)
        # a file whose name names a requirement and that names it on a line too counts once, by that line
        (root / "tests" / "session_expiration_test.go").write_text("func TestSessionExpiration(t *testing.T) {}\n")
        self.assertIn("| Session Expiration | The system MUST expire sessions after 15 minutes of inactivity. | "
                      "tests/session_expiration_test.go:1 | covered |", run(root, "report")[1])

    def test_an_id_in_a_requirement_name_names_it_too(self):
        delta = DELTA.replace("### Requirement: Two-Factor Authentication", "### Requirement: FR-10 Two-Factor Authentication")
        root = openspec_project({"tests/test_a.py": "# FR-10\ndef test_password_sign_in(): pass\n# FR-99\n"}, delta=delta)
        rc, out = run(root, "check")
        self.assertIn("NO TEST names: Session Expiration", out)
        self.assertIn("IDs in tests but not in the spec: FR-99", out)
        self.assertIn("FR-10: The system MUST ask", run(root, "init")[1])
        (root / "tests" / "test_b.py").write_text("def test_two_factor_authentication(): pass\n")
        self.assertIn("tests/test_b.py:1", run(root, "show", "FR-10")[1])

    def test_a_name_counts_only_where_a_test_names_itself(self):
        root = openspec_project({"tests/test_auth.py": "# session expiration is checked elsewhere\n"
                                                       "def test_password_sign_in(session_expiration_clock):\n"
                                                       "    assert page.text == \"Two-Factor Authentication\"\n"})
        rc, out = run(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn("NO TEST names: Session Expiration, Two-Factor Authentication\n(a name counts in a test's name or "
                      "title, a test file's name or a `Requirement: <name>` line, not in a comment", out)
        (root / "tests" / "test_auth.py").write_text("# Requirement: Session Expiration\ndef test_idle_timeout(): pass\n"
                                                     "def test_password_sign_in(session_expiration_clock): pass\n")
        (root / "tests" / "auth.test.js").write_text("describe('two-factor authentication', () => {\n"
                                                     "  it('asks for the code', () => {});\n});\n")
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("covered 3/3", out)
        self.assertIn("| Session Expiration | The system MUST expire sessions after 15 minutes of inactivity. | "
                      "tests/test_auth.py:1 | covered |", run(root, "report")[1])

    def test_where_a_test_names_itself_in_many_languages(self):
        t = load_trace()
        spec = t.Spec(pathlib.Path("."), [], [], {"Session Expiration": ""}, set(), {},
                      names={"Session Expiration": t.word_run("Session Expiration")[0]})

        def named(lines, suffix):
            return [n for n, texts in sorted(t.naming_lines(lines, suffix).items())
                    if any(spec.rids_in(text, ids=False) for text in texts)]

        for suffix, line in ((".py", "def test_session_expiration_after_15_minutes():"),
                             (".py", "class SessionExpirationTest(unittest.TestCase):"),
                             (".py", "# Requirement: Session Expiration"),
                             (".py", "@pytest.mark.verifies_requirement('Session Expiration')"),
                             (".js", "test('session expiration after 15 minutes', async () => {"),
                             (".js", "describe(\"Session Expiration\", () => {"),
                             (".ts", "test('signs out', { tag: '@session-expiration' }, async () => {"),
                             (".go", "func TestSessionExpiration(t *testing.T) {"),
                             (".go", "\tt.Run(\"session expiration after 15m\", func(t *testing.T) {"),
                             (".rb", "RSpec.describe SessionExpiration do"),
                             (".php", "public function testSessionExpiration(): void"),
                             (".kt", "fun `session expiration after 15 minutes`() {"),
                             (".cpp", "TEST(SessionExpiration, After15Minutes) {"),
                             (".bats", "@test \"session expiration\" {"),
                             (".feature", "  Scenario: Session expiration after 15 minutes"),
                             (".java", "// [utest->req~session-expiration~1]"),
                             (".go", "// [itest~~2->req~sign-in~1, req~session-expiration~2]"),
                             (".feature", "# Covers: req~session-expiration~1")):
            self.assertEqual(named([line], suffix), [1], line)
        for suffix, line in ((".py", "    # session expiration after 15 minutes"),
                             (".py", "    # this covers the session expiration path"),
                             (".py", "def test_remember_me(session_expiration_clock):"),
                             (".py", "    assert page.text == 'Session expiration'"),
                             (".py", "@patch('app.session_expiration.clock')"),
                             (".js", "  it('works', () => expect(sessionExpiration()).toBe(15))"),
                             (".go", "func newSessionExpirationClock() Clock {"),
                             (".feature", "    Given the session expiration is 15 minutes")):
            self.assertEqual(named([line], suffix), [], line)
        self.assertEqual(named(["@Test", "@DisplayName(\"expires\")", "void sessionExpirationAfter15Minutes() {",
                                "  assertSessionExpiration();", "}"], ".java"), [3])
        self.assertEqual(named(["[Fact]", "public async Task SessionExpiration_After15Minutes()", "{",
                                "  var sessionExpiration = 1;", "}"], ".cs"), [2])
        self.assertEqual(named(["#[test]", "fn session_expiration_after_15_minutes() {", "    let session_expiration = 15;",
                                "}"], ".rs"), [2])
        self.assertEqual(named(["/**", " * @test", " */", "public function session_expiration()"], ".php"), [4])
        self.assertEqual(named(["@test \"signs out\" {", "  run app --session-expiration 15", "}"], ".bats"), [])

    def test_the_longest_name_wins_where_names_overlap(self):
        t = load_trace()
        names = {name: t.word_run(name)[0] for name in ("Sign-In", "Password Sign-In")}
        spec = t.Spec(pathlib.Path("."), [], [], dict.fromkeys(names, ""), set(), {}, names=names,
                      gone={"Password (removed by x)": t.word_run("Password")[0]})
        self.assertEqual(spec.rids_in("test_password_sign_in"), ["Password Sign-In"])
        self.assertEqual(spec.rids_in("test_password_sign_in_then_sign_in_again"), ["Sign-In", "Password Sign-In"])
        self.assertEqual(spec.rids_in("test_password_reset"), ["Password (removed by x)"])

    def test_with_trace_openspec_match_id_a_test_names_a_requirement_by_its_id_only(self):
        delta = DELTA.replace("### Requirement: Two-Factor Authentication", "### Requirement: AUTH-1 Two-Factor "
                                                                            "Authentication")
        root = openspec_project({"tests/test_a.py": "def test_two_factor_authentication(): pass\n", "README.md": PASS},
                                delta=delta)
        env = {"TRACE_OPENSPEC_MATCH": "id"}
        rc, out = run(root, "check", env=env)
        self.assertEqual(rc, 1)
        self.assertIn("OpenSpec: openspec/ (tests by ID only, change add-2fa (1/2 tasks))", out)
        self.assertIn("NO TEST names: Password Sign-In, Session Expiration, AUTH-1 Two-Factor Authentication\n", out)
        self.assertIn("a prefix that fewer than 3 names use needs TRACE_PREFIXES=AUTH", out)
        env["TRACE_PREFIXES"] = "AUTH"
        self.assertIn("covered 1/3", run(root, "check", env={"TRACE_PREFIXES": "AUTH"})[1])
        self.assertIn("NO TEST names: Password Sign-In, Session Expiration, AUTH-1\n(TRACE_OPENSPEC_MATCH=id: a test "
                      "names a requirement by its ID only; no test can name these until their name starts with an ID "
                      "(`### Requirement: AUTH-1 <name>`): Password Sign-In, Session Expiration)", run(root, "check", env=env)[1])
        (root / "tests" / "test_b.py").write_text("def test_auth_1_asks_for_the_code(): pass\n")
        self.assertIn("NO TEST names: Password Sign-In, Session Expiration\n", run(root, "check", env=env)[1])
        self.assertIn("Password Sign-In (no ID), Session Expiration (no ID)", run(root, "lint", "--strict", env=env)[1])
        payload = json.dumps({"cwd": str(root), "sessionId": uuid.uuid4().hex})
        p = subprocess.run([sys.executable, str(TRACE), "gate", "--root", str(root)], input=payload, capture_output=True,
                           text=True, env=dict(os.environ, **env))
        self.assertIn("put the requirement's ID in the test name (TRACE_OPENSPEC_MATCH=id", json.loads(p.stdout)["reason"])

    def test_a_requirement_is_waived_by_its_name(self):
        root = openspec_project({"tests/test_a.py": "def test_password_sign_in(): pass\ndef test_session_expiration(): pass\n",
                                 "docs/trace.md": "- **Two-Factor Authentication**: deferred, the user ships it later\n"})
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("waived: Two-Factor Authentication (deferred, the user ships it later)", out)

    def test_tests_that_still_name_a_removed_or_renamed_requirement_are_listed(self):
        root = openspec_project({"tests/test_a.py": OS_TESTS + "def test_remember_me_lasts_30_days(): pass\n"
                                                              "def test_user_authentication(): pass\n"})
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("tests still name requirements a change removes or renames", out)
        self.assertIn("Remember Me (removed by add-2fa): tests/test_a.py:4", out)
        self.assertIn("User Authentication (renamed to Password Sign-In by add-2fa): tests/test_a.py:5", out)

    @unittest.skipIf(shutil.which("git") is None, "needs git")
    def test_a_modified_requirement_needs_a_test_that_changed_since_the_change_began(self):
        delta = DELTA.split("## REMOVED")[0].split("## MODIFIED")[1]
        root = openspec_project({"tests/test_a.py": "def test_session_expiration(): assert 30 == 30\n"},
                                delta="## MODIFIED" + delta)
        outside = pathlib.Path(tempfile.mkdtemp()) / "change"
        shutil.move(str(root / "openspec" / "changes" / "add-2fa"), str(outside))
        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
        git_commit(root, "specs and tests")
        shutil.move(str(outside), str(root / "openspec" / "changes" / "shorter-sessions"))
        git_commit(root, "proposal")
        rc, out = run(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("review, tests unchanged since the change began for modified requirements: Session Expiration "
                      "(tests/test_a.py)", out)
        rc, out = run(root, "check", env={"TRACE_OPENSPEC_STALE": "block"})
        self.assertEqual(rc, 1)
        self.assertIn("TESTS UNCHANGED FOR MODIFIED REQUIREMENTS: Session Expiration", out)
        (root / "tests" / "test_a.py").write_text("def test_session_expiration(): assert 15 == 15\n")
        rc, out = run(root, "check", env={"TRACE_OPENSPEC_STALE": "block"})
        self.assertEqual(rc, 0, out)
        self.assertNotIn("unchanged", out.lower())
        git_commit(root, "tests for 15 minutes")
        self.assertEqual(run(root, "check", env={"TRACE_OPENSPEC_STALE": "block"})[0], 0)

    def test_the_stop_hook_holds_a_change_to_its_tests_and_names_them_by_name(self):
        root = openspec_project({"README.md": PASS})
        payload = json.dumps({"cwd": str(root), "sessionId": uuid.uuid4().hex})
        p = subprocess.run([sys.executable, str(TRACE), "gate", "--root", str(root)], input=payload, capture_output=True,
                           text=True)
        reason = json.loads(p.stdout)["reason"]
        self.assertIn("Requirements without a test that names them: Password Sign-In, Session Expiration, Two-Factor "
                      "Authentication", reason)
        self.assertIn("for example test_password_sign_in", reason)
        (root / "tests").mkdir()
        (root / "tests" / "test_auth.py").write_text(OS_TESTS)
        payload = json.dumps({"cwd": str(root), "sessionId": uuid.uuid4().hex})
        p = subprocess.run([sys.executable, str(TRACE), "gate", "--root", str(root)], input=payload, capture_output=True,
                           text=True)
        self.assertEqual(p.stdout, "")

    def test_show_finds_a_requirement_by_name_and_says_what_the_change_does(self):
        root = openspec_project()
        rc, out = run(root, "show", "session expiration")
        self.assertEqual(rc, 0)
        self.assertIn("== Session Expiration  openspec/changes/add-2fa/specs/auth/spec.md:14  (no test names it yet; "
                      "MODIFIED by add-2fa)", out)
        self.assertIn("15 minutes", out)
        rc, out = run(root, "show", "Remember Me")
        self.assertEqual(rc, 2)
        self.assertIn("is not a requirement name or ID", out)

    def test_lint_reads_every_change_not_archived_and_flags_one_word_names(self):
        delta = DELTA + "\n## ADDED Requirements\n\n### Requirement: Lockout\nThe system SHALL lock an account.\n"
        root = openspec_project(tasks=NOT_STARTED, delta=delta, files={
            "openspec/changes/archive/2025-01-01-old/specs/auth/spec.md": "## ADDED Requirements\n\n"
                                                                           "### Requirement: Archived Thing\nOld.\n"})
        rc, out = run(root, "lint")
        self.assertEqual(rc, 0)
        self.assertIn("4 requirements in openspec/ (change add-2fa (0/1 tasks))", out)
        self.assertIn("no checkable example (value, quoted text, input -> output): Lockout", out)
        self.assertIn("one-word names, which a test can carry by chance: Lockout", out)
        self.assertNotIn("Archived Thing", out)

    def test_a_prd_comes_first_unless_prd_names_the_openspec_folder(self):
        root = openspec_project({"docs/PRD.md": PRD, "tests/test_a.py": OS_TESTS})
        self.assertIn("NO TEST names: FR-1", run(root, "check")[1])
        rc, out = run(root, "check", "--prd", "openspec")
        self.assertEqual(rc, 0, out)
        self.assertIn("covered 3/3", out)

    def test_nested_capabilities_and_a_name_in_two_capabilities(self):
        spec = "## Requirements\n\n### Requirement: Input Validation\nThe system SHALL reject an empty field.\n"
        root = openspec_project({"openspec/specs/billing/invoices/spec.md": spec, "openspec/specs/zz/spec.md": spec,
                                 "tests/test_v.py": "def test_input_validation(): pass\n"}, tasks=NOT_STARTED)
        rc, out = run(root, "check", env={"TRACE_OPENSPEC_SCOPE": "all"})
        self.assertIn("NO TEST names: User Authentication, Session Expiration, Remember Me\n", out)
        self.assertIn("covered 2/5", out)
        rc, out = run(root, "init", env={"TRACE_OPENSPEC_SCOPE": "all"})
        self.assertIn("Input Validation (billing/invoices): The system SHALL reject an empty field.", out)
        self.assertIn("Input Validation (zz):", out)

    def test_accepted_values_are_read_for_a_name(self):
        root = openspec_project({"docs/trace.md": "## Accepted spec values\n\n- Two-Factor Authentication \"Enter the "
                                                  "code\": the app shows it as a label (2026-11-25)\n"
                                                  "- FSD-LGN-1 \"Masuk\": the button is an icon (2026-11-25)\n"})
        values = load_trace().accepted_values(root)
        self.assertEqual(values["Two-Factor Authentication"], {"Enter the code": "the app shows it as a label (2026-11-25)"})
        self.assertIn("Masuk", values["FSD-LGN-1"])


class UserStoryTest(unittest.TestCase):
    def test_stories_keep_their_ids_and_given_when_then_lines_stay_their_examples(self):
        for word in ("Given", "When", "Then", "And", "But"):
            prd = ("# PRD\n"
                   "- US-12: As a host, I want to create a room, so that players can join it.\n"
                   "  - %s 20 players in the room, a 21st player sees \"Room is full\".\n"
                   "- US-13: As a player, I want to see my score, so that I know how I did.\n"
                   "  - %s 3 correct answers of 5, the player sees \"3 of 5\".\n"
                   "- US-14: As a host, I want to see the scores, so that I can announce the leader.\n"
                   "  - %s 200 players, the scores appear within 2 seconds.\n") % (word, word, word)
            root = project({"tests/test_rooms.py": "def test_us_12(): pass\n# US-13\n# US-14\n"}, prd=prd)
            rc, out = trace(root, "init")
            self.assertEqual([line.split()[0] for line in out.splitlines()[1:]], ["US-12", "US-13", "US-14"], word)
            rc, out = trace(root, "check")
            self.assertIn("covered 3/3", out, word)


CODE_IDS = ("# FR-1: skip empty rows\n"
            "# FR-7: a requirement the PRD dropped\n"
            "# ADR-0001: store data in SQLite\n"
            "# ADR 2 keeps the API on REST\n"
            "# docs/adr/0004-graphql.md was rejected\n"
            "# ADR-0009 sets the limits\n"
            "TICKETS = \"FR7, fr_9 and SHOP-245\"\n"
            "LIMIT = 3  # FR-7 again, and FR-3.2, a case of FR-3\n")
ADRS = {"docs/adr/0001-use-sqlite.md": "# 0001. Use SQLite\n\nStatus: superseded by 0003\n\n## Context\n\nStatus: accepted\n",
        "docs/adr/0002-rest.md": "# 0002. REST\n\n**Status:** Accepted\n",
        "docs/adr/0003-postgres.md": "# 0003. Postgres\n\nStatus: accepted\n",
        "docs/adr/0004-graphql.md": "# 0004. GraphQL\n\nStatus: rejected\n"}
DATED = ("src/app.py:2,8 FR-7 (not in the PRD); src/app.py:3 ADR 0001 (superseded by 0003); src/app.py:5 ADR 0004 "
         "(rejected); src/app.py:6 ADR 0009 (not in docs/adr/)")


def code_id_project(**more):
    """Tests name every requirement; the code names IDs that are out of date, and docs, tests, a design generator, a
    folder that is not the build and JSON data name FR-8 or FR-74, which the PRD does not have either."""
    files = dict(ADRS, **{"src/app.py": CODE_IDS, "tests/test_a.py": "# FR-1 FR-2 FR-3 NFR-1\n",
                          "src/cart_test.py": "# FR-8\n", "design/gen.py": "# FR-8\n", "tools/seed.py": "# FR-8\n",
                          "docs/notes.py": "# FR-8\n", "docs/trace.md": "Not the build: tools/\n",
                          "src/regions.json": "[{\"code\": \"FR-74\", \"name\": \"Haute-Savoie\"}]\n"})
    files.update(more)
    return project(files)


class CodeIdTest(unittest.TestCase):
    def test_check_lists_ids_in_the_code_that_the_prd_or_docs_adr_no_longer_has_without_failing(self):
        rc, out = trace(code_id_project(), "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("review, IDs in the code that are out of date: %s\n" % DATED, out)
        self.assertIn("Point each to the requirement or ADR the code serves now", out)
        self.assertIn("IDs in tests but not in the PRD: FR-8\n", out)

    def test_the_json_report_lists_them_in_a_finding_that_does_not_block(self):
        rc, out = run(code_id_project(), "check", "--json")
        self.assertEqual(rc, 0, out)
        found = [f for f in json.loads(out)["findings"] if f["kind"] == "code-id-out-of-date"]
        self.assertEqual(len(found), 1, out)
        self.assertFalse(found[0]["blocking"])
        self.assertEqual(found[0]["items"], [
            {"file": "src/app.py", "lines": [2, 8], "id": "FR-7", "reason": "not in the PRD"},
            {"file": "src/app.py", "lines": [3], "id": "ADR 0001", "reason": "superseded by 0003"},
            {"file": "src/app.py", "lines": [5], "id": "ADR 0004", "reason": "rejected"},
            {"file": "src/app.py", "lines": [6], "id": "ADR 0009", "reason": "not in docs/adr/"}])

    def test_a_two_part_prefix_is_checked_and_a_backlog_key_is_not(self):
        prd = ("# PRD\n- SHOP-101: As a buyer, I want a cart.\n- SHOP-102: As a buyer, I want to pay.\n"
               "- SHOP-103: As a buyer, I want a receipt.\n- FSD-LGN-1 Sign in.\n- FSD-LGN-2 Sign out.\n"
               "- FSD-LGN-3 Reset the password.\n")
        root = project({"src/app.py": "# SHOP-245: a bug ticket\n# FSD-LGN-9: gone\n# FSD-LGN-2: sign out\n",
                        "tests/test_a.py": "# SHOP-101 SHOP-102 SHOP-103 FSD-LGN-1 FSD-LGN-2 FSD-LGN-3\n"}, prd=prd)
        rc, out = trace(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("review, IDs in the code that are out of date: src/app.py:2 FSD-LGN-9 (not in the PRD)\n", out)

    def test_dotted_ids_a_rust_test_module_and_adrs_named_otherwise(self):
        prd = "# PRD\n- FR-1 One\n- FR-3.1 Card\n- FR-3.2 Cash\n"
        root = project({"src/lib.rs": "// FR-3: payments, FR-1.2 a case of FR-1, ADR-0002, FR-3.3 and FR-4 gone\n"
                                      "#[cfg(test)]\nmod tests { // FR-9\n}\n",
                        "tests/t.py": "# FR-1 FR-3.1 FR-3.2\n", "docs/adr/decisions.md": "# Decisions\n"}, prd=prd)
        rc, out = trace(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("review, IDs in the code that are out of date: src/lib.rs:1 FR-3.3 (not in the PRD); src/lib.rs:1 "
                      "FR-4 (not in the PRD)\n", out)

    def test_a_sub_id_the_prd_dropped_is_out_of_date_when_its_parent_is_a_requirement_too(self):
        prd = "# PRD\n- **FR-1** Show the cart.\n- **FR-3** Payments:\n  - **FR-3.1** Card.\n  - **FR-3.2** Cash.\n"
        root = project({"src/app.py": "# FR-3.3: a voucher\n# FR-3.1.2: a case of FR-3.1\n# FR-1.2: a case of FR-1\n"
                                      "# FR-3: payments\n",
                        "tests/t.py": "# FR-1 FR-3 FR-3.1 FR-3.2\n"}, prd=prd)
        rc, out = trace(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("review, IDs in the code that are out of date: src/app.py:1 FR-3.3 (not in the PRD)\n", out)

    def test_with_openspec_only_the_adrs_are_checked(self):
        root = openspec_project({"src/auth.py": "# FR-7, ADR-0001 and ADR-0002: tokens\n", "tests/test_auth.py": OS_TESTS,
                                 "docs/adr/0001-tokens.md": "# 0001. Tokens\n\nStatus: accepted\n"})
        rc, out = run(root, "check")
        self.assertIn("review, IDs in the code that are out of date: src/auth.py:1 ADR 0002 (not in docs/adr/)\n", out)

    def test_with_spec_kit_only_the_adrs_are_checked(self):
        # each feature numbers its requirements from FR-001 again: FR-005 of an older feature is not out of date
        root = project({"src/app.py": "# FR-005 and ADR-0002: the old export\n", "tests/test_a.py": "# FR-001 FR-002\n",
                        "specs/002-login/spec.md": "# Login\n- FR-001 Sign in.\n- FR-002 Sign out.\n",
                        "docs/adr/0001-export.md": "# 0001. Export\n\nStatus: accepted\n"})
        (root / "docs" / "PRD.md").unlink()
        rc, out = trace(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("review, IDs in the code that are out of date: src/app.py:1 ADR 0002 (not in docs/adr/)\n", out)

    def test_the_stop_hook_names_them_only_next_to_another_problem(self):
        root = code_id_project(**{"tests/test_a.py": "# FR-1 FR-2 NFR-1\n", "README.md": PASS})
        rc, out = trace(root, "gate", json.dumps({"cwd": str(root), "sessionId": uuid.uuid4().hex}))
        reason = json.loads(out)["reason"]
        self.assertIn("Requirements without a test that names them: FR-3.", reason)
        self.assertIn("While you are at it: these IDs in the code are out of date: " + DATED, reason)
        (root / "tests" / "test_a.py").write_text("# FR-1 FR-2 FR-3 NFR-1\n")
        rc, out = trace(root, "gate", json.dumps({"cwd": str(root), "sessionId": uuid.uuid4().hex}))
        self.assertEqual(out, "")


FENCED_PRD = """# PRD

- **FR-1** `POST /api/v1/payments` creates a payment.

  ```json
  {"amount": 50000, "currency": "IDR"}
  ```

- **FR-2** An amount of 0 returns 400.

  ```bash
  # a bad amount
  curl -X POST localhost:8080/api/v1/payments -d '{"amount": 0}' \\
  | jq .code
  ```

  The body holds the code `ERR-001`.

How to write one, as an example:

```markdown
- FR-3 An example requirement.
- ERR-001 An example code.
- ERR-002 Another.
- ERR-003 And another.
```

- **FR-3** List the payments.
"""


class RequirementTextTest(unittest.TestCase):
    def test_a_table_indented_under_a_requirement_belongs_to_it_and_one_that_is_not_ends_it(self):
        prd = ("# PRD\n- **FR-1** Create a payment with these fields:\n\n  | Field | Type |\n  |---|---|\n"
               "  | `amount` | number |\n\n  It returns 201.\n\n| Term | Meaning |\n|---|---|\n| Bill | One expense |\n\n"
               "- **FR-2** List the payments.\n")
        root = project({}, prd=prd)
        rc, out = run(root, "show", "FR-1")
        self.assertIn("  | `amount` | number |\n", out)
        self.assertIn("  It returns 201.", out)
        self.assertNotIn("One expense", out)
        self.assertEqual([line.split()[0] for line in trace(root, "init")[1].splitlines()[1:]], ["FR-1", "FR-2"])

    def test_lines_in_fenced_code_are_only_text_of_the_requirement_above(self):
        root = project({}, prd=FENCED_PRD)
        rc, out = trace(root, "init")
        self.assertEqual(out.splitlines()[1:], ["FR-1       POST /api/v1/payments creates a payment.",
                                                "FR-2       An amount of 0 returns 400.",
                                                "FR-3       List the payments."])
        rc, out = run(root, "show", "FR-2")
        self.assertIn("  # a bad amount\n", out)
        self.assertIn("  | jq .code\n", out)
        self.assertIn("The body holds the code `ERR-001`.", out)
        report = json.loads(run(root, "check", "--json")[1])
        self.assertEqual([(r["key"], r["source"]["line"]) for r in report["requirements"]],
                         [("FR-1", 3), ("FR-2", 9), ("FR-3", 28)])

    def test_a_fence_in_a_list_item_ends_with_it_and_one_never_closed_hides_nothing(self):
        prd = ("# PRD\n- **FR-1** One.\n  ```json\n  {\"a\": 1}\n- **FR-2** Two.\n- **FR-3** Three.\n\n"
               "```text\n- **FR-4** Four, after a fence nobody closed.\n")
        rc, out = trace(project({}, prd=prd), "init")
        self.assertEqual([line.split()[0] for line in out.splitlines()[1:]], ["FR-1", "FR-2", "FR-3", "FR-4"])

    def test_a_fence_never_closed_before_another_code_block_hides_no_requirement(self):
        # FR-1's body lacks its closing fence; the next block opens with a language, or without one
        for opener, where in (("```json", "3, before the ```json at line 7"), ("```", "9, or one above it")):
            prd = ("# PRD\n### FR-1 Create a payment\n```json\n{\"amount\": 5}\n\n### FR-2 List payments\n"
                   "%s\n[{\"amount\": 5}]\n```\n\n### FR-3 Refund a payment\n" % opener)
            root = project({"tests/test_pay.py": "# FR-1 FR-3\n"}, prd=prd)
            rc, out = trace(root, "check")
            self.assertEqual(rc, 1, out)
            self.assertIn("NO TEST names: FR-2", out)
            self.assertNotIn("FR-2", run(root, "show", "FR-1")[1])
            rc, out = run(root, "lint", "--strict")
            self.assertIn("code block not closed: docs/PRD.md:%s. Close it" % where, out)
            self.assertIn("the code block at docs/PRD.md:%s." % where.split(",")[0], out)
            self.assertEqual(rc, 1, out)


if __name__ == "__main__":
    unittest.main()
