import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHECK = ROOT / "optional" / "sdd" / ".github" / "skills" / "release-docs" / "docs_check.py"
TRACE = ROOT / "optional" / "sdd" / ".github" / "skills" / "prd-to-release" / "trace.py"


def project(files):
    root = pathlib.Path(tempfile.mkdtemp())
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def run(root):
    p = subprocess.run([sys.executable, str(CHECK), "--root", str(root)], capture_output=True, text=True)
    return p.returncode, p.stdout


GOOD = """# Tool

See [the guide](docs/guide.md), [an anchor](#tool), [the web](https://example.com) and ![shot](docs/shot.png).

```console
$ echo hello
hello
$ printf 'a\\nb\\nc\\nd\\n'
a
...
d
$ true
```

```bash
rm -rf /should/never/run
```
"""


@unittest.skipIf(shutil.which("bash") is None, "needs bash")
class DocsCheckTest(unittest.TestCase):
    def test_links_and_console_examples_that_match_pass(self):
        root = project({"README.md": GOOD, "docs/guide.md": "# Guide\n", "docs/shot.png": "x"})
        rc, out = run(root)
        self.assertEqual(rc, 0, out)
        self.assertIn("3 console commands run, 0 problems", out)

    def test_missing_link_target_and_stale_output_are_problems(self):
        stale = GOOD.replace("hello\n$ printf", "halo\n$ printf")
        root = project({"README.md": stale, "docs/shot.png": "x"})
        rc, out = run(root)
        self.assertEqual(rc, 1)
        self.assertIn("link to a missing file: docs/guide.md", out)
        self.assertIn("`echo hello` printed something else than the doc shows", out)

    def test_a_failing_command_without_output_is_a_problem(self):
        root = project({"README.md": "```console\n$ exit 3\n```\n"})
        rc, out = run(root)
        self.assertEqual(rc, 1)
        self.assertIn("failed with exit code 3", out)

    def test_the_prd_and_templates_are_not_checked(self):
        root = project({"README.md": "# ok\n", "docs/PRD.md": "[x](missing.md)\n", "docs/templates/a.md": "[y](nope.md)\n"})
        self.assertEqual(run(root)[0], 0)

    def test_the_trace_gate_blocks_on_stale_docs(self):
        prd = "# PRD\n- FR-1 a\n- FR-2 b\n- FR-3 c\n"
        readme = "Test command: `%s -c pass`\n\n```console\n$ echo 2\n3\n```\n" % sys.executable
        root = project({"docs/PRD.md": prd, "tests/test_a.py": "# FR-1 FR-2 FR-3\n", "README.md": readme})
        p = subprocess.run([sys.executable, str(TRACE), "gate", "--root", str(root)], capture_output=True, text=True,
                           input=json.dumps({"cwd": str(root), "sessionId": uuid.uuid4().hex}))
        reason = json.loads(p.stdout)["reason"]
        self.assertIn("The docs do not match the software", reason)
        self.assertIn("`echo 2` printed something else", reason)


if __name__ == "__main__":
    unittest.main()
