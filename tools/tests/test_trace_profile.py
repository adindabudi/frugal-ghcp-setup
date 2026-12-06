"""The requirement-trace report: `trace.py check --json` against its conformance cases and its JSON Schema
(fixtures/trace_profile/), with the exit code the text output gives."""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
TRACE = ROOT / "optional" / "sdd" / ".github" / "skills" / "prd-to-release" / "trace.py"
PROFILE = ROOT / "tools" / "tests" / "fixtures" / "trace_profile"
CORE_KINDS = {"no-requirements", "missing-test", "unknown-id"}
# the settings of a case, as trace.py takes them: environment variable and the separator of a list
SETTINGS = {"prefixes": ("TRACE_PREFIXES", "|"), "match": ("TRACE_OPENSPEC_MATCH", None),
            "changes": ("TRACE_OPENSPEC_CHANGE", ","), "scope": ("TRACE_OPENSPEC_SCOPE", None)}
TYPES = {"object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
         "string": lambda v: isinstance(v, str), "boolean": lambda v: isinstance(v, bool), "null": lambda v: v is None,
         "integer": lambda v: isinstance(v, int) and not isinstance(v, bool)}
KEYWORDS = {"$schema", "title", "description", "type", "required", "properties", "items", "$ref", "$defs", "const",
            "enum", "pattern", "minimum", "minLength"}


def schema_errors(value, schema, top, where="$"):
    """Why value does not fit schema, for the JSON Schema keywords in KEYWORDS (no jsonschema package needed)."""
    if "$ref" in schema:
        return schema_errors(value, top["$defs"][schema["$ref"].rsplit("/", 1)[1]], top, where)
    types = schema.get("type")
    if types and not any(TYPES[t](value) for t in ([types] if isinstance(types, str) else types)):
        return ["%s: %r is not of type %s" % (where, value, types)]
    out = []
    if "const" in schema and value != schema["const"]:
        out.append("%s: %r is not %r" % (where, value, schema["const"]))
    if "enum" in schema and not any(value == e and type(value) is type(e) for e in schema["enum"]):
        out.append("%s: %r is not one of %r" % (where, value, schema["enum"]))
    if isinstance(value, str) and (len(value) < schema.get("minLength", 0) or
                                   "pattern" in schema and not re.search(schema["pattern"], value)):
        out.append("%s: %r is too short or does not match" % (where, value))
    if TYPES["integer"](value) and value < schema.get("minimum", value):
        out.append("%s: %r is below %r" % (where, value, schema["minimum"]))
    if isinstance(value, dict):
        out += ["%s: no %s" % (where, key) for key in schema.get("required", []) if key not in value]
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                out += schema_errors(value[key], sub, top, "%s.%s" % (where, key))
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            out += schema_errors(item, schema["items"], top, "%s[%d]" % (where, index))
    return out


def mismatches(expected, actual, where="$"):
    """Section 9 of the profile: each member of an expected object matches the member of that name, an array matches
    item by item with the same length, anything else is equal (of the same JSON type)."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return ["%s: expected an object, got %r" % (where, actual)]
        out = []
        for key, value in expected.items():
            out += mismatches(value, actual[key], "%s.%s" % (where, key)) if key in actual else ["%s.%s: missing" % (
                where, key)]
        return out
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return ["%s: expected %d items, got %r" % (where, len(expected), actual)]
        return [m for i, (e, a) in enumerate(zip(expected, actual)) for m in mismatches(e, a, "%s[%d]" % (where, i))]
    same = expected == actual and type(expected) is type(actual)
    return [] if same else ["%s: expected %r, got %r" % (where, expected, actual)]


def core(findings):
    """The findings section 7.2 defines, in a fixed order: other kinds belong to one checker."""
    return sorted((f for f in findings if f["kind"] in CORE_KINDS), key=lambda f: f["kind"])


def write_case(case, test):
    """The case's files in a new folder, which is removed when the test ends."""
    root = pathlib.Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, str(root), True)
    for name, lines in case["files"].items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    return root


def environment(settings=None, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("TRACE_")}
    for key, value in (settings or {}).items():
        name, separator = SETTINGS[key]
        env[name] = separator.join(value) if separator else value
    env.update(extra)
    return env


def check(root, *args, spec=(), env=None):
    command = [sys.executable, str(TRACE), "check", "--root", str(root)] + [a for p in spec for a in ("--prd", p)]
    p = subprocess.run(command + list(args), capture_output=True, text=True, env=env or environment())
    return p.returncode, p.stdout, p.stderr


def load(name):
    return json.loads((PROFILE / name).read_text(encoding="utf-8"))


class ConformanceTest(unittest.TestCase):
    def test_every_case_passes_with_the_exit_code_of_the_text_output(self):
        schema, suite = load("report.schema.json"), load("conformance.json")
        self.assertEqual((suite["profile"], suite["version"]), ("requirement-trace", "0.1.0"))
        self.assertGreaterEqual(len(suite["cases"]), 15)
        for case in suite["cases"]:
            with self.subTest(case=case["name"]):
                root, env = write_case(case, self), environment(case.get("settings"))
                rc, out, err = check(root, "--json", spec=case.get("spec", ()), env=env)
                report = json.loads(out)
                self.assertEqual((rc, report["exit_code"]), (case["exit_code"], case["exit_code"]), out + err)
                self.assertEqual(schema_errors(report, schema, schema), [])
                expect = dict(case["expect"])
                if "findings" in expect:
                    expect["findings"] = core(expect["findings"])
                    report["findings"] = core(report["findings"])
                self.assertEqual(mismatches(expect, report), [], json.dumps(report, indent=1))
                text_rc, text, _ = check(root, spec=case.get("spec", ()), env=env)
                self.assertEqual(text_rc, rc, text)
                missing = [f["requirements"] for f in report["findings"] if f["kind"] == "missing-test"]
                if missing:
                    self.assertIn("NO TEST names: " + ", ".join(missing[0]), text)

    def test_the_schema_uses_only_keywords_this_test_checks(self):
        def keywords(node, parent=None):
            if isinstance(node, dict):
                for key, value in node.items():
                    if parent not in ("properties", "$defs"):
                        self.assertIn(key, KEYWORDS)
                    keywords(value, key)
            elif isinstance(node, list):
                for value in node:
                    keywords(value, parent)
        keywords(load("report.schema.json"))

    def test_the_schema_rejects_what_the_profile_forbids(self):
        schema = load("report.schema.json")
        good = {"format": "requirement-trace", "version": "0.1.0", "spec": {"kind": "prd", "files": [], "match": "id"},
                "requirements": [], "summary": {"total": 0, "covered": 0, "waived": 0, "missing": 0},
                "findings": [{"kind": "no-requirements", "blocking": True}], "exit_code": 2}
        self.assertEqual(schema_errors(good, schema, schema), [])
        for bad in (dict(good, exit_code=3), dict(good, exit_code=True), dict(good, version="1.0.0"),
                    dict(good, findings=[{"kind": "Missing Test", "blocking": True}]),
                    dict(good, requirements=[{"key": "FR-1", "status": "done"}])):
            self.assertNotEqual(schema_errors(bad, schema, schema), [], bad)


SPEC_TEXT_PRD = ("# PRD\n- **FR-1** After sign-in the page shows \"Welcome back to your account\".\n"
                 "- **FR-2** Sign out.\n- **FR-3** Delete the account.\n")


def spec_text_project(test, readme=""):
    root = write_case({"files": {"docs/PRD.md": SPEC_TEXT_PRD.splitlines(), "app.py": ["GREETING = 'Hello'"],
                                 "tests/test_app.py": ["def test_fr_1_greeting(): pass", "def test_fr_2(): pass",
                                                       "def test_fr_3(): pass"]}}, test)
    (root / "README.md").write_text(readme)
    return root


class CheckerFindingsTest(unittest.TestCase):
    """Kinds beyond the profile's core keep the blocking rule of the text output (section 7.3)."""

    def report(self, root, *args, **env):
        rc, out, err = check(root, "--json", *args, env=environment(**env))
        report = json.loads(out)
        self.assertEqual(report["exit_code"], rc, out + err)
        self.assertEqual(check(root, *args, env=environment(**env))[0], rc)
        return rc, report, {f["kind"]: f for f in report["findings"]}

    def test_spec_text_and_example_findings_block_as_their_settings_say(self):
        root = spec_text_project(self)
        rc, report, kinds = self.report(root)
        self.assertEqual(rc, 1)
        self.assertEqual(report["summary"], {"total": 3, "covered": 3, "waived": 0, "missing": 0})
        self.assertEqual(kinds["spec-text-not-in-build"]["items"], [
            {"requirement": "FR-1", "where": "PRD", "kind": "message", "value": "Welcome back to your account"}])
        self.assertTrue(kinds["spec-text-not-in-build"]["blocking"])
        self.assertEqual(kinds["example-not-used"]["items"], [
            {"requirement": "FR-1", "values": ["Welcome back to your account"]}])
        self.assertFalse(kinds["example-not-used"]["blocking"])
        rc, _, kinds = self.report(root, TRACE_BUILD_TEXT="warn")
        self.assertEqual(rc, 0)
        self.assertFalse(kinds["spec-text-not-in-build"]["blocking"])
        rc, _, kinds = self.report(root, TRACE_BUILD_TEXT="warn", TRACE_EXAMPLES="block")
        self.assertEqual(rc, 1)
        self.assertTrue(kinds["example-not-used"]["blocking"])

    def test_run_reports_the_command_and_a_failing_test_command(self):
        root = spec_text_project(self, "Test command: %s -c \"import sys; print('boom'); sys.exit(1)\"\n"
                                 % sys.executable)
        rc, report, kinds = self.report(root, "--run", TRACE_BUILD_TEXT="off")
        self.assertEqual(rc, 1)
        self.assertFalse(report["run"]["passed"])
        self.assertIn("boom", kinds["tests-failed"]["message"])
        (root / "README.md").write_text("Test command: `%s -c pass`\n" % sys.executable)
        rc, report, kinds = self.report(root, "--run", TRACE_BUILD_TEXT="off")
        self.assertEqual((rc, report["run"]["passed"]), (0, True))
        self.assertNotIn("tests-failed", kinds)
        rc, report, _ = self.report(root, TRACE_BUILD_TEXT="off")
        self.assertNotIn("run", report)

    def test_json_is_for_check_only(self):
        p = subprocess.run([sys.executable, str(TRACE), "report", "--json", "--root", str(spec_text_project(self))],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("--json works with check only", p.stderr)


if __name__ == "__main__":
    unittest.main()
