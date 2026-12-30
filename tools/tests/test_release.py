"""tools/release.py: versions, CHANGELOG.md, and the stable, prerelease and nightly channels in a scratch repository."""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import build_plugins  # noqa: E402
import release  # noqa: E402

ROOT = TOOLS.parent
CHANGELOG = """# Changelog

Intro.

## Unreleased

- `frugal`: a new thing.
- `frugal`: a fix.

## 0.1.2 - 2026-12-06

- An old thing.
"""


class VersionTest(unittest.TestCase):
    def test_versions_parse_with_and_without_a_suffix(self):
        self.assertEqual(release.parse("0.1.2"), ((0, 1, 2), None))
        self.assertEqual(release.parse("0.2.0-rc.3"), ((0, 2, 0), "rc.3"))
        self.assertEqual(release.parse("0.2.0-nightly.202612311900"), ((0, 2, 0), "nightly.202612311900"))
        for bad in ("v0.1.2", "0.1", "0.1.2-", "0.1.2-rc..1", ""):
            with self.assertRaises(release.Stop, msg=bad):
                release.parse(bad)

    def test_bumps_reset_the_lower_parts(self):
        self.assertEqual([release.bump("1.4.7", p) for p in ("major", "minor", "patch")], ["2.0.0", "1.5.0", "1.4.8"])

    def test_a_candidate_counts_from_the_tags_of_its_own_version(self):
        tags = ["v0.1.2", "v0.2.0-rc.1", "v0.2.0-rc.2", "v0.3.0-rc.7", "v0.2.0-nightly.1"]
        self.assertEqual(release.next_rc("0.2.0", tags), "0.2.0-rc.3")
        self.assertEqual(release.next_rc("0.4.0", tags), "0.4.0-rc.1")

    def test_a_nightly_is_the_next_minor_version_with_its_utc_stamp(self):
        self.assertEqual(release.nightly_version("0.1.2", "202612311900"), "0.2.0-nightly.202612311900")
        with self.assertRaises(release.Stop):
            release.nightly_version("0.1.2", "2026-12-31")


class ChangelogTest(unittest.TestCase):
    def test_a_release_moves_the_unreleased_entries_under_its_version(self):
        text = release.cut(CHANGELOG, "0.2.0", "2026-12-31")
        self.assertIn("## Unreleased\n\n## 0.2.0 - 2026-12-31\n\n- `frugal`: a new thing.\n- `frugal`: a fix.\n\n"
                      "## 0.1.2 - 2026-12-06\n", text)
        self.assertEqual(release.unreleased(text), "")
        self.assertEqual(release.section(text, "0.2.0"), "- `frugal`: a new thing.\n- `frugal`: a fix.")
        self.assertEqual(release.section(text, "0.1.2"), "- An old thing.")

    def test_a_release_with_nothing_unreleased_stops(self):
        with self.assertRaises(release.Stop):
            release.cut(release.cut(CHANGELOG, "0.2.0", "2026-12-31"), "0.3.0", "2027-01-31")

    def test_a_version_without_a_section_stops(self):
        with self.assertRaises(release.Stop):
            release.section(CHANGELOG, "0.1.20")


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class ChannelsTest(unittest.TestCase):
    """The commands on a copy of this repository's sources in a scratch git repository (no network, no push)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name) / "repo"
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
        for name in ("tools", "optional", "plugins"):
            shutil.copytree(ROOT / name, self.repo / name, ignore=ignore)
        (self.repo / ".github" / "plugin").mkdir(parents=True)
        shutil.copyfile(ROOT / ".github" / "copilot-instructions.md", self.repo / ".github" / "copilot-instructions.md")
        (self.repo / "VERSION").write_text("0.1.2\n", encoding="utf-8")
        (self.repo / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
        self.run_tool("build_plugins.py")
        git(self.repo.parent, "init", "-q", "-b", "main", str(self.repo))
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"), ("commit.gpgsign", "false"),
                           ("tag.gpgsign", "false"), ("core.autocrlf", "false")):
            git(self.repo, "config", key, value)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        git(self.repo, "tag", "-a", "v0.1.2", "-m", "0.1.2")
        self.base = git(self.repo, "rev-parse", "HEAD")

    def run_tool(self, script, *args, cwd=None):
        return subprocess.run([sys.executable, "-B", str((cwd or self.repo) / "tools" / script), *args],
                              cwd=str(cwd or self.repo), capture_output=True, text=True, env=dict(os.environ))

    def release(self, *args):
        return self.run_tool("release.py", *args)

    def show_json(self, ref, path):
        return json.loads(git(self.repo, "show", "%s:%s" % (ref, path)))

    def test_main_serves_the_stable_channel_from_the_release_tag(self):
        market = json.loads((self.repo / ".github" / "plugin" / "marketplace.json").read_text(encoding="utf-8"))
        for entry in market["plugins"]:
            self.assertEqual(entry["version"], "0.1.2")
            self.assertEqual(entry["source"], {"source": "git-subdir", "url": build_plugins.REPO, "ref": "v0.1.2",
                                               "path": "plugins/" + entry["name"]})

    def test_a_stable_release_commits_the_version_the_changelog_and_the_tag(self):
        out = self.release("stable", "--no-checks", "--date", "2026-12-31")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("git push origin main v0.2.0", out.stdout)
        self.assertEqual((self.repo / "VERSION").read_text(encoding="utf-8"), "0.2.0\n")
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "Release 0.2.0")
        self.assertEqual(git(self.repo, "rev-parse", "v0.2.0^{commit}"), git(self.repo, "rev-parse", "HEAD"))
        self.assertIn("## 0.2.0 - 2026-12-31\n\n- `frugal`: a new thing.",
                      (self.repo / "CHANGELOG.md").read_text(encoding="utf-8"))
        market = self.show_json("v0.2.0", ".github/plugin/marketplace.json")
        self.assertEqual({e["source"]["ref"] for e in market["plugins"]}, {"v0.2.0"})
        self.assertEqual(self.show_json("v0.2.0", "plugins/frugal/plugin.json")["version"], "0.2.0")
        self.assertEqual(self.release("verify", "v0.2.0").returncode, 0)
        notes = self.release("notes", "v0.2.0").stdout
        self.assertIn("- `frugal`: a fix.", notes)
        self.assertIn("#v0.2.0", notes)
        self.assertEqual(self.run_tool("build_plugins.py", "--check").returncode, 0)

    def test_a_stable_release_stops_when_it_would_ship_something_unexpected(self):
        (self.repo / "README.md").write_text("changed\n", encoding="utf-8")
        git(self.repo, "add", "README.md")
        self.assertIn("working tree has changes", self.release("stable", "--no-checks").stderr)
        git(self.repo, "commit", "-q", "-m", "readme")
        self.assertIn("is not after", self.release("stable", "--no-checks", "--version", "0.1.2").stderr)
        self.assertIn("no suffix", self.release("stable", "--no-checks", "--version", "0.2.0-rc.1").stderr)
        self.assertEqual(self.release("stable", "--no-checks").returncode, 0)
        self.assertIn("nothing under", self.release("stable", "--no-checks").stderr)
        git(self.repo, "checkout", "-q", "-b", "topic")
        self.assertIn("cut from main", self.release("stable", "--no-checks", "--bump", "patch").stderr)

    def test_a_dry_run_changes_nothing(self):
        out = self.release("stable", "--dry-run", "--version", "1.0.0")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("would release 1.0.0", out.stdout)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_a_prerelease_is_a_tagged_branch_that_serves_its_own_plugins(self):
        out = self.release("prerelease", "--no-checks")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("git push --force origin prerelease", out.stdout)
        self.assertEqual(git(self.repo, "rev-parse", "prerelease"), git(self.repo, "rev-parse", "v0.2.0-rc.1^{commit}"))
        self.assertEqual(git(self.repo, "rev-parse", "prerelease~1"), self.base)
        self.assertEqual(self.show_json("prerelease", build_plugins.CHANNEL_FILE),
                         {"channel": "prerelease", "version": "0.2.0-rc.1", "commit": self.base})
        market = self.show_json("prerelease", ".github/plugin/marketplace.json")
        self.assertEqual({(e["version"], e["source"]) for e in market["plugins"]},
                         {("0.2.0-rc.1", "./plugins/" + e["name"]) for e in market["plugins"]})
        self.assertEqual(self.show_json("prerelease", "plugins/frugal-gate/plugin.json")["version"], "0.2.0-rc.1")
        self.assertEqual(self.release("verify", "v0.2.0-rc.1").returncode, 0)
        self.assertIn("becomes 0.2.0", self.release("notes", "v0.2.0-rc.1").stdout)
        self.assertEqual(self.release("prerelease", "--no-checks").returncode, 0)
        self.assertEqual(self.show_json("prerelease", build_plugins.CHANNEL_FILE)["version"], "0.2.0-rc.2")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.base, "main stays where it was")
        self.assertFalse((self.repo / build_plugins.CHANNEL_FILE).exists())

    def test_a_nightly_is_a_branch_built_from_main_with_a_dated_version(self):
        out = self.release("nightly", "--no-checks", "--stamp", "202612311900")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.show_json("nightly", build_plugins.CHANNEL_FILE)["version"], "0.2.0-nightly.202612311900")
        self.assertEqual(self.release("built-from", "nightly").stdout.strip(), self.base)
        self.assertEqual(self.release("built-from", "main").returncode, 1)
        self.assertEqual(git(self.repo, "tag", "--list", "*nightly*"), "", "a nightly is not tagged")
        self.assertIn("0.2.0-nightly.202612311900", self.release("status").stdout)

    def test_the_build_check_passes_on_a_channel_branch_and_fails_on_a_hand_edited_version(self):
        self.assertEqual(self.release("nightly", "--no-checks", "--stamp", "202612311900").returncode, 0)
        tree = self.repo.parent / "nightly-tree"
        git(self.repo, "worktree", "add", "-q", str(tree), "nightly")
        self.addCleanup(git, self.repo, "worktree", "remove", "--force", str(tree))
        self.assertEqual(self.run_tool("build_plugins.py", "--check", cwd=tree).returncode, 0)
        manifest = tree / "plugins" / "frugal" / "plugin.json"
        manifest.write_text(manifest.read_text(encoding="utf-8").replace("0.2.0-nightly.202612311900", "9.9.9"),
                            encoding="utf-8")
        self.assertEqual(self.run_tool("build_plugins.py", "--check", cwd=tree).returncode, 1)


if __name__ == "__main__":
    unittest.main()
