import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
REVIEW = ROOT / "optional" / "sdd" / ".github" / "skills" / "review-change" / "review.py"

APP = "".join("line %d\n" % i for i in range(1, 41))
FILLED = """# Review: --min-credits for the report

Base: main · Date: 2026-11-10
Verdict: request changes

## Findings

### R1. High: --min-credits accepts three decimals

Where: app.py:12
Requirement: FR-16
Repro: `ledger report --min-credits 1.005 events.csv; echo $?`
Expected: exit 2 and "invalid --min-credits" (FR-16)
Actual: exit 0, every user listed, and <div class="x"> in the HTML
Fix: count the fractional digits before Decimal()

### R2. Low: the help text lists the option twice

Where: app.py:30, app.py:31

## Checked and fine

- the JSON keys without the option: same as on main (`git stash` and diff)

## Not checked

- the text format on Windows line endings: no Windows machine
"""


def run(root, *args):
    p = subprocess.run([sys.executable, str(REVIEW)] + list(args) + ["--root", str(root)], capture_output=True,
                       text=True)
    return p.returncode, p.stdout


class ReviewCheckTest(unittest.TestCase):
    def project(self, review=None):
        root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(root), True)
        (root / "app.py").write_text(APP, encoding="utf-8")
        if review is not None:
            (root / "docs").mkdir()
            (root / "docs" / "review.md").write_text(review, encoding="utf-8")
        return root

    def test_new_writes_the_template_check_rejects_it_untouched_and_new_keeps_the_last_review(self):
        root = self.project()
        rc, out = run(root, "new", "--base", "main")
        self.assertEqual(rc, 0, out)
        self.assertIn("wrote docs/review.md. A finding is `### R<n>. <severity>: <title>`", out)
        self.assertIn("Base: main · Date: ", (root / "docs" / "review.md").read_text(encoding="utf-8"))
        rc, out = run(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("still holds template text: <what was reviewed, in one line>", out)
        self.assertNotIn("Verdict '<", out)
        rc, out = run(root, "new")
        self.assertEqual(rc, 1, out)
        self.assertIn("exists (the last review)", out)
        self.assertEqual(run(root, "new", "--force")[0], 0)
        text = (root / "docs" / "review.md").read_text(encoding="utf-8")
        self.assertNotIn("Base: main", text)
        self.assertIn("Verdict: <request changes", text)

    def test_a_filled_review_is_clean_and_listed(self):
        rc, out = run(self.project(FILLED), "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("review check: clean (verdict: request changes; 1 High, 1 Low)", out)
        self.assertIn("R1 High: --min-credits accepts three decimals (app.py:12)", out)

    def test_a_high_finding_needs_its_proof_and_the_verdict_must_follow(self):
        text = FILLED.replace("Repro: `ledger report --min-credits 1.005 events.csv; echo $?`\n", "")
        text = text.replace("Verdict: request changes", "Verdict: approve with comments")
        rc, out = run(self.project(text), "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("R1 is High, so it needs Repro", out)
        self.assertIn("Verdict is approve with comments, but the findings make it request changes", out)

    def test_where_must_name_a_real_line(self):
        text = FILLED.replace("Where: app.py:12", "Where: lib/app.py:12").replace("app.py:31", "app.py:99")
        rc, out = run(self.project(text), "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("R1: Where names lib/app.py, which is not a file in the repository", out)
        self.assertIn("R2: Where names line 99 of app.py, which has 40 lines", out)
        rc, out = run(self.project(FILLED.replace("Where: app.py:30, app.py:31", "Where: the help text")), "check")
        self.assertIn("R2: Where needs path:line", out)

    def test_no_findings_means_approve_and_not_checked_is_required(self):
        text = FILLED.split("## Findings")[0].replace("request changes", "approve") + "## Not checked\n\n- load\n"
        rc, out = run(self.project(text), "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("review check: clean (verdict: approve)", out)
        rc, out = run(self.project(text.replace("## Not checked\n\n- load\n", "")), "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("no `## Not checked` section", out)
        rc, out = run(self.project(text.replace("- load\n", "")), "check")
        self.assertIn("`## Not checked` is empty", out)

    def test_a_review_in_another_language_keeps_the_template_words(self):
        text = """# Review: opsi --min-credits

Base: main · Date: 2026-11-10
Verdict: request changes

## Findings

### R1. High: --min-credits menerima tiga desimal

Where: app.py:12
Requirement: FR-16
Repro: `ledger report --min-credits 1.005 events.csv`
Expected: exit 2
Actual: exit 0

## Not checked

- format teks di Windows
"""
        rc, out = run(self.project(text), "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("review check: clean (verdict: request changes; 1 High)", out)
        self.assertIn("R1 High: --min-credits menerima tiga desimal (app.py:12)", out)

    def test_a_malformed_heading_or_duplicate_number_is_named(self):
        text = FILLED.replace("### R2. Low:", "### R1. Low:").replace("### R1. High:", "### R1 High -")
        rc, out = run(self.project(text), "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("a finding heading is `### R1. High: <what is wrong>`", out)
        text = FILLED.replace("### R2. Low:", "### R1. Low:")
        self.assertIn("R1 is used twice", run(self.project(text), "check")[1])

    def test_a_title_the_console_cannot_encode_does_not_crash(self):
        root = self.project(FILLED.replace("accepts three decimals", "accepts N \u2265 1000"))
        p = subprocess.run([sys.executable, str(REVIEW), "check", "--root", str(root)], capture_output=True, text=True,
                           env=dict(os.environ, PYTHONIOENCODING="cp1252"))
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("R1 High: --min-credits accepts N \\u2265 1000 (app.py:12)", p.stdout)


if __name__ == "__main__":
    unittest.main()
