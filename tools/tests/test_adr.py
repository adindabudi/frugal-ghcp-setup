import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
ADR = ROOT / "optional" / "sdd" / ".github" / "skills" / "adr" / "adr.py"

PRD = "# PRD\n- **FR-1** Save a note. Example: `note add hi` -> `saved 1`\n- **NFR-2** Under 100 ms for 1,000 notes.\n"

FILLED = """# 0001. Store notes in SQLite

Status: accepted
Date: 2026-11-09
Requirements: FR-1, NFR-2

## Context

FR-1 keeps notes between runs; NFR-2 needs 1,000 notes read in under 100 ms.

## Options

1. SQLite file. Undo cost: a migration script and new storage tests.
2. One JSON file. Undo cost: small now, but a rewrite once notes need queries.

## Decision

SQLite: one file, no server, fast enough for NFR-2.

## Consequences

Tests use a temporary database file.

## Confirmation

`tests/test_storage.py` opens the file with the sqlite3 module.
"""


def project(files):
    root = pathlib.Path(tempfile.mkdtemp())
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def adr(root, *args, **env):
    p = subprocess.run([sys.executable, str(ADR)] + list(args) + ["--root", str(root)], capture_output=True, text=True,
                       env=dict(os.environ, **env) if env else None)
    return p.returncode, p.stdout


class AdrTest(unittest.TestCase):
    def test_new_numbers_the_files_and_check_rejects_the_untouched_template(self):
        root = project({"docs/PRD.md": PRD})
        rc, out = adr(root, "new", "Store notes in SQLite")
        self.assertEqual(rc, 0, out)
        self.assertIn("wrote docs/adr/0001-store-notes-in-sqlite.md. Replace every <...>", out)
        self.assertIn("each with `Undo cost:`", out)
        rc, out = adr(root, "new", "Host: Azure / Container Apps?")
        self.assertIn("docs/adr/0002-host-azure-container-apps.md", out)
        text = (root / "docs" / "adr" / "0001-store-notes-in-sqlite.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# 0001. Store notes in SQLite\n\nStatus: proposed\nDate: 20"))
        rc, out = adr(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn("docs/adr/0001-store-notes-in-sqlite.md: template text left: <IDs from the PRD", out)
        self.assertNotIn("not in the PRD", out)
        self.assertIn("adr check: 2 ADRs,", out)
        rc, out = adr(root, "new")
        self.assertEqual(rc, 2)

    def test_a_filled_adr_passes_and_list_prints_one_line_each(self):
        root = project({"docs/PRD.md": PRD, "docs/adr/0001-store-notes-in-sqlite.md": FILLED})
        rc, out = adr(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("adr check: 1 ADRs, clean", out)
        rc, out = adr(root, "list")
        self.assertEqual(rc, 0)
        self.assertIn("0001 accepted   Store notes in SQLite (FR-1, NFR-2)", out)

    def test_check_names_each_problem(self):
        broken = (FILLED.replace("Status: accepted", "Status: done").replace("FR-1, NFR-2", "FR-1, FR-7")
                  .replace("2. One JSON file. Undo cost: small now, but a rewrite once notes need queries.\n", "")
                  .replace("## Confirmation\n\n`tests/test_storage.py` opens the file with the sqlite3 module.\n", ""))
        root = project({"docs/PRD.md": PRD, "docs/adr/0001-store.md": broken,
                        "docs/adr/0001-other.md": FILLED.replace("Undo cost: a migration", "a migration"),
                        "docs/adr/0003-later.md": FILLED.replace("# 0001.", "# 0003.").replace(
                            "Status: accepted", "Status: superseded by 0009")})
        rc, out = adr(root, "check")
        self.assertEqual(rc, 1)
        self.assertIn("0001-store.md: status 'done' is not proposed", out)
        self.assertIn("0001-store.md: requirement IDs not in the PRD: FR-7", out)
        self.assertIn("0001-store.md: no `## Confirmation` section", out)
        self.assertIn("0001-store.md: 1 option; list at least two", out)
        self.assertIn("0001-other.md: option 1 without `Undo cost:`", out)
        self.assertIn("number 0001 is used by 2 files", out)
        self.assertIn("0003-later.md: superseded by 0009, which is not another ADR", out)

    def test_code_in_an_adr_is_only_text(self):
        option = "2. One JSON file. Undo cost: small now, but a rewrite once notes need queries.\n"
        fenced = FILLED.replace(option, option + "\n```yaml\n- name: notes\n  path: notes.json\n## not a section\n```\n")
        root = project({"docs/PRD.md": PRD, "docs/adr/0001-store.md": fenced})
        rc, out = adr(root, "check")
        self.assertEqual(rc, 0, out)

    def test_a_code_block_not_closed_is_a_problem_and_hides_no_section(self):
        context = "FR-1 keeps notes between runs; NFR-2 needs 1,000 notes read in under 100 ms.\n"
        option = "2. One JSON file. Undo cost: small now, but a rewrite once notes need queries.\n"
        broken = FILLED.replace(context, context + "\n```yaml\nnotes: 1000\n").replace(
            option, option + "\n```yaml\n- name: notes\n```\n")
        lines = broken.splitlines()
        first = lines.index("```yaml") + 1
        second = lines.index("```yaml", first) + 1
        root = project({"docs/PRD.md": PRD, "docs/adr/0001-store.md": broken})
        rc, out = adr(root, "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("0001-store.md: code block not closed: line %d, before the ```yaml at line %d. Close it"
                      % (first, second), out)
        self.assertNotIn("no `## Options` section", out)

    def test_requirements_none_is_accepted(self):
        for value in ("none", "None.", "-", "n/a"):
            text = FILLED.replace("Requirements: FR-1, NFR-2", "Requirements: " + value)
            root = project({"docs/PRD.md": PRD, "docs/adr/0001-store.md": text})
            rc, out = adr(root, "check")
            self.assertEqual(rc, 0, value + "\n" + out)

    def test_options_as_subheadings_and_words_next_to_the_ids(self):
        text = FILLED.replace(
            "1. SQLite file. Undo cost: a migration script and new storage tests.\n"
            "2. One JSON file. Undo cost: small now, but a rewrite once notes need queries.\n",
            "### SQLite\n\n- Undo cost: a migration script.\n- Good: queries.\n\n### JSON file\n\n- Undo cost: a rewrite.\n"
        ).replace("Requirements: FR-1, NFR-2", "Requirements: FR-1 and NFR-2 (IPv4 only, a limit of 2 GB)")
        root = project({"docs/PRD.md": PRD, "docs/adr/0001-store.md": text})
        rc, out = adr(root, "check")
        self.assertEqual(rc, 0, out)

    def test_no_adrs_is_not_a_failure_and_no_prd_skips_the_id_check(self):
        root = project({"docs/PRD.md": PRD})
        self.assertEqual(adr(root, "check"), (0, "no ADRs in docs/adr: nothing to check\n"))
        self.assertEqual(adr(root, "list"), (0, "no ADRs in docs/adr\n"))
        root = project({"docs/adr/0001-store.md": FILLED.replace("FR-1, NFR-2", "FR-9")})
        rc, out = adr(root, "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("no PRD found, so requirement IDs were not checked", out)

    def test_status_is_read_in_any_case_and_superseded_names_another_adr(self):
        text = FILLED.replace("Status: accepted", "Status: Accepted").replace("Requirements: FR-1, NFR-2", "Requirements: FR-1")
        root = project({"docs/PRD.md": PRD, "docs/adr/0001-store.md": text})
        rc, out = adr(root, "check")
        self.assertEqual(rc, 0, out)
        rc, out = adr(root, "list")
        self.assertIn("0001 accepted   Store notes in SQLite (FR-1)", out)
        (root / "docs" / "adr" / "0001-store.md").write_text(
            text.replace("Status: Accepted", "Status: Superseded by 0001"), encoding="utf-8")
        rc, out = adr(root, "check")
        self.assertIn("superseded by 0001, which is not another ADR", out)
        rc, out = adr(root, "list")
        self.assertIn("0001 superseded by 0001 Store notes in SQLite (FR-1)", out)

    def test_several_new_at_once_take_different_numbers(self):
        root = project({"docs/PRD.md": PRD})
        runs = [subprocess.Popen([sys.executable, str(ADR), "new", "Choice %d" % i, "--root", str(root)],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for i in range(6)]
        for run in runs:
            out = run.communicate()[0]
            self.assertEqual(run.returncode, 0, out)
        names = sorted(p.name for p in (root / "docs" / "adr").iterdir())
        self.assertEqual([n[:4] for n in names], ["0001", "0002", "0003", "0004", "0005", "0006"], names)

    def test_new_waits_for_the_numbering_lock_and_breaks_a_stale_one(self):
        root = project({"docs/PRD.md": PRD, "docs/adr/.adr-new.lock": ""})
        lock = root / "docs" / "adr" / ".adr-new.lock"
        run = subprocess.Popen([sys.executable, str(ADR), "new", "Choice", "--root", str(root)],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        time.sleep(1)
        self.assertIsNone(run.poll())
        self.assertFalse(list(lock.parent.glob("0001-*.md")))
        lock.unlink()
        out = run.communicate(timeout=30)[0]
        self.assertEqual(run.returncode, 0, out)
        self.assertTrue((lock.parent / "0001-choice.md").is_file())
        self.assertFalse(lock.exists())
        lock.write_text("")
        os.utime(str(lock), (time.time() - 60, time.time() - 60))
        self.assertEqual(adr(root, "new", "Other")[0], 0)
        self.assertTrue((lock.parent / "0002-other.md").is_file())
        self.assertFalse(lock.exists())
        lock.write_text("")
        os.utime(str(lock), (time.time() + 60, time.time() + 60))
        self.assertEqual(adr(root, "new", "Third")[0], 0)
        self.assertTrue((lock.parent / "0003-third.md").is_file())
        self.assertFalse(lock.exists())

    def test_a_title_outside_the_console_code_page_does_not_crash(self):
        root = project({"docs/PRD.md": PRD})
        self.assertEqual(adr(root, "new", "Simpan \u2265 1 berkas", PYTHONIOENCODING="cp1252")[0], 0)
        rc, out = adr(root, "list", PYTHONIOENCODING="cp1252")
        self.assertEqual(rc, 0, out)
        self.assertIn("0001 proposed   Simpan \\u2265 1 berkas", out)


if __name__ == "__main__":
    unittest.main()
