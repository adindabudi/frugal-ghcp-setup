"""The default (.github/) holds only what the measurements support; everything else is an add-on with a stated status."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


class LayoutTest(unittest.TestCase):
    def test_the_core_holds_only_the_proven_pieces(self):
        files = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / ".github").rglob("*")
                       if p.is_file() and "__pycache__" not in p.parts)
        # plugin/marketplace.json only lists the opt-in plugins; Copilot reads nothing from it in this repository.
        # plugin/channel.json is only on the prerelease and nightly branches, where tools/release.py names the channel.
        # workflows/ run the tests (again when a job never got a runner) and publish the guide, the releases and the
        # nightly channel; Copilot reads nothing from them either.
        expected = [".github/copilot-instructions.md", ".github/plugin/marketplace.json", ".github/workflows/ci.yml",
                    ".github/workflows/nightly.yml", ".github/workflows/pages.yml", ".github/workflows/release.yml",
                    ".github/workflows/rerun.yml"]
        if (ROOT / ".github" / "plugin" / "channel.json").is_file():
            expected.append(".github/plugin/channel.json")
        self.assertEqual(files, sorted(expected))

    def test_the_core_instructions_stay_short(self):
        self.assertLess(len((ROOT / ".github" / "copilot-instructions.md").read_text(encoding="utf-8")), 1200)

    def test_every_add_on_is_listed_with_its_status(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        details = (ROOT / "optional" / "README.md").read_text(encoding="utf-8")
        for addon in sorted(p.name for p in (ROOT / "optional").iterdir() if p.is_dir()):
            self.assertIn("`%s/`" % addon, details)
            self.assertIn("enable_hooks.py" if addon == "hooks" else "optional/%s/" % addon, readme)

    def test_copy_in_add_ons_are_github_folders(self):
        for addon in ("sdd", "extras"):
            self.assertTrue((ROOT / "optional" / addon / ".github").is_dir(), addon)


if __name__ == "__main__":
    unittest.main()
