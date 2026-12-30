#!/usr/bin/env python3
"""Release the plugins and build their prerelease and nightly channels, with no model call.

    release.py status                         the latest release, each channel, and what is not released yet
    release.py stable [--bump minor|patch|major | --version X.Y.Z] [--date YYYY-MM-DD] [--no-checks] [--dry-run]
    release.py prerelease [--version X.Y.Z-rc.N] [--no-checks] [--dry-run]
    release.py nightly [--stamp YYYYMMDDHHMM] [--no-checks]
    release.py notes TAG                      the release notes of a tag, in Markdown
    release.py verify TAG                     exit 1 unless the tagged tree carries the version the tag names
    release.py built-from REF                 the commit of main a prerelease or nightly branch was built from

Channels, like Copilot CLI's own (stable, prerelease, nightly). Users choose one with the marketplace ref; every
channel's marketplace is named frugal-ghcp-setup, so plugin names and settings stay the same:

    stable       adindabudi/frugal-ghcp-setup                X.Y.Z                   at each release
    prerelease   adindabudi/frugal-ghcp-setup#prerelease     X.Y.Z-rc.N              when a candidate is cut
    nightly      adindabudi/frugal-ghcp-setup#nightly        X.Y.Z-nightly.STAMP     each night main changed
    one version  adindabudi/frugal-ghcp-setup#vX.Y.Z         X.Y.Z                   never

stable commits "Release X.Y.Z" on main (VERSION, the Unreleased entries of CHANGELOG.md under the new version, the
plugins rebuilt with the catalog pointed at the new tag) and tags it vX.Y.Z. prerelease and nightly build main's tree
plus one commit that records the channel in .github/plugin/channel.json and serves that tree's plugins, then move the
branch of that name to it; prerelease also tags it. Nothing is pushed: each command prints the push to run.
X.Y.Z for prerelease and nightly is the next minor version after VERSION. Python 3.8 or newer, standard library only.
"""
import argparse
import datetime
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_plugins  # noqa: E402
from frugal_models import find_program  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
CHANGELOG = "CHANGELOG.md"
UNRELEASED = "## Unreleased"
MAIN = "main"
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")
STABLE_TAG = re.compile(r"^v\d+\.\d+\.\d+$")
RC_TAG = re.compile(r"^v(\d+\.\d+\.\d+)-rc\.(\d+)$")
CHECKS = (["-m", "unittest", "discover", "-s", "tools/tests"], ["tools/build_plugins.py", "--check"],
          ["tools/check_skills.py"])


class Stop(Exception):
    """A release that must not go ahead; the message says why and what to do."""


# ---------- versions ----------

def parse(version):
    m = SEMVER.match(version or "")
    if not m:
        raise Stop("%r is not a version like 1.2.3 or 1.2.3-rc.1" % version)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))), m.group(4)


def bump(version, part):
    (major, minor, patch), _ = parse(version)
    if part == "major":
        return "%d.0.0" % (major + 1)
    if part == "minor":
        return "%d.%d.0" % (major, minor + 1)
    if part == "patch":
        return "%d.%d.%d" % (major, minor, patch + 1)
    raise Stop("bump major, minor or patch, not %r" % part)


def next_rc(core, tags):
    """X.Y.Z-rc.N with N one past the highest candidate of X.Y.Z already tagged."""
    numbers = [int(m.group(2)) for m in (RC_TAG.match(t) for t in tags) if m and m.group(1) == core]
    return "%s-rc.%d" % (core, max(numbers, default=0) + 1)


def nightly_version(stable, stamp):
    if not re.match(r"^\d{12}$", stamp or ""):
        raise Stop("the nightly stamp is YYYYMMDDHHMM (UTC), not %r" % stamp)
    return "%s-nightly.%s" % (bump(stable, "minor"), stamp)


# ---------- CHANGELOG.md ----------

def unreleased(text):
    """The entries under ## Unreleased, up to the next ## heading."""
    if UNRELEASED not in text:
        raise Stop("%s has no '%s' section" % (CHANGELOG, UNRELEASED))
    body = text.split(UNRELEASED, 1)[1]
    m = re.search(r"^## ", body, re.M)
    return (body[:m.start()] if m else body).strip("\n")


def cut(text, version, date):
    """The text with the Unreleased entries moved under '## VERSION - DATE', and an empty Unreleased above it."""
    body = unreleased(text)
    if not body.strip():
        raise Stop("nothing under '%s' in %s: write what changed for users first" % (UNRELEASED, CHANGELOG))
    head, rest = text.split(UNRELEASED, 1)
    m = re.search(r"^## ", rest, re.M)
    tail = rest[m.start():] if m else ""
    return "%s%s\n\n## %s - %s\n\n%s\n%s" % (head, UNRELEASED, version, date, body, ("\n" + tail) if tail else "")


def section(text, version):
    """The entries under '## VERSION - date'."""
    m = re.search(r"^## %s(?: - [^\n]*)?\n(.*?)(?=^## |\Z)" % re.escape(version), text, re.S | re.M)
    if not m:
        raise Stop("%s has no section for %s" % (CHANGELOG, version))
    return m.group(1).strip("\n")


# ---------- git ----------

def git(root, *args, check=True):
    program = find_program("git")
    if not program:
        raise Stop("git is not on PATH")
    out = subprocess.run([program, "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8",
                         errors="replace")
    if check and out.returncode:
        raise Stop("git %s failed: %s" % (" ".join(args), (out.stderr or out.stdout).strip()))
    return out.stdout.strip()


def tags(root):
    return [t for t in git(root, "tag", "--list", "v*").splitlines() if t]


def require_clean(root):
    status = git(root, "status", "--porcelain", "--untracked-files=no")
    if status:
        raise Stop("the working tree has changes; commit or stash them first:\n" + status)


def require_branch(root, name):
    current = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if current != name:
        raise Stop("releases are cut from %s; you are on %s" % (name, current))


def run_checks(root):
    for args in CHECKS:
        print("check: python3 %s" % " ".join(args), flush=True)
        if subprocess.run([sys.executable, *args], cwd=str(root)).returncode:
            raise Stop("a check failed: fix it, or release with --no-checks only if CI already passed on this commit")


def rebuild(root, repo):
    out = subprocess.run([sys.executable, "tools/build_plugins.py", "--repo", repo], cwd=str(root),
                         capture_output=True, text=True)
    if out.returncode:
        raise Stop("build_plugins.py failed: " + (out.stderr or out.stdout).strip())


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


# ---------- commands ----------

def cmd_status(a):
    root = a.root
    stable = build_plugins.read_version(root)
    all_tags = tags(root)
    tag = "v" + stable
    print("stable      %s (tag %s%s)" % (stable, tag, "" if tag in all_tags else ", NOT TAGGED here"))
    if tag in all_tags:
        ahead = git(root, "rev-list", "--count", "%s..HEAD" % tag, check=False)
        print("            HEAD is %s commit(s) after it" % (ahead or "?"))
    entries = [line for line in unreleased(read_changelog(root)).splitlines() if line.startswith("- ")]
    print("unreleased  %d entr%s in %s" % (len(entries), "y" if len(entries) == 1 else "ies", CHANGELOG))
    for name in ("prerelease", "nightly"):
        print("%-11s %s" % (name, describe_channel(root, name)))
    core = bump(stable, "minor")
    print("next        stable %s (minor) or %s (patch); prerelease %s" % (core, bump(stable, "patch"),
                                                                         next_rc(core, all_tags)))
    return 0


def read_changelog(root):
    return (pathlib.Path(root) / CHANGELOG).read_text(encoding="utf-8")


def channel_at(root, ref):
    out = git(root, "show", "%s:%s" % (ref, build_plugins.CHANNEL_FILE), check=False)
    try:
        return json.loads(out) if out else None
    except ValueError:
        return None


def describe_channel(root, name):
    for ref in ("refs/heads/" + name, "refs/remotes/origin/" + name):
        if git(root, "rev-parse", "--verify", "--quiet", ref, check=False):
            info = channel_at(root, ref)
            if info:
                return "%s (%s, built from %s)" % (info["version"], ref.replace("refs/", ""), info["commit"][:12])
    return "none yet"


def cmd_stable(a):
    root = a.root
    require_branch(root, MAIN)
    require_clean(root)
    current = build_plugins.read_version(root)
    version = a.version or bump(current, a.bump)
    core, pre = parse(version)
    if pre:
        raise Stop("a stable version has no suffix; for %s use: release.py prerelease --version %s" % (version, version))
    if core <= parse(current)[0]:
        raise Stop("%s is not after the current release %s" % (version, current))
    tag = "v" + version
    if tag in tags(root):
        raise Stop("tag %s exists already" % tag)
    date = a.date or datetime.date.today().isoformat()
    changelog = cut(read_changelog(root), version, date)
    notes = section(changelog, version)
    if a.dry_run:
        print("would release %s (%s, after %s) from %s:\n\n%s" % (version, tag, current, git(root, "rev-parse", "--short",
                                                                                               "HEAD"), notes))
        return 0
    if not a.no_checks:
        run_checks(root)
    write(pathlib.Path(root) / build_plugins.VERSION_FILE, version + "\n")
    write(pathlib.Path(root) / CHANGELOG, changelog)
    rebuild(root, a.repo)
    git(root, "add", "-A", "--", build_plugins.VERSION_FILE, CHANGELOG, "plugins", ".github/plugin")
    git(root, "commit", "-q", "-m", "Release %s" % version)
    git(root, "tag", "-a", tag, "-m", "frugal-ghcp-setup %s\n\n%s" % (version, notes))
    print("released %s as %s on %s.\nPublish it (the release workflow makes the GitHub release, and the guide is "
          "rebuilt):\n  git push origin %s %s" % (version, tag, MAIN, MAIN, tag))
    return 0


def snapshot(root, channel, version, branch, message, tag=None, tag_message=None, repo=build_plugins.REPO):
    """main's HEAD plus one commit that records the channel and serves its own plugins; the branch moves to it."""
    base = git(root, "rev-parse", "HEAD")
    if git(root, "rev-parse", "--abbrev-ref", "HEAD") == branch:
        raise Stop("check out %s first: the %s branch is rebuilt from it" % (MAIN, branch))
    tmp = tempfile.mkdtemp(prefix="frugal-%s-" % channel)
    tree = pathlib.Path(tmp) / "tree"
    git(root, "worktree", "add", "--detach", str(tree), base)
    try:
        write(tree / build_plugins.CHANNEL_FILE,
              json.dumps({"channel": channel, "version": version, "commit": base}, indent=2) + "\n")
        rebuild(tree, repo)
        git(tree, "add", "-A", "--", build_plugins.CHANNEL_FILE, "plugins", ".github/plugin")
        git(tree, "commit", "-q", "-m", message)
        sha = git(tree, "rev-parse", "HEAD")
    finally:
        git(root, "worktree", "remove", "--force", str(tree), check=False)
        shutil.rmtree(tmp, ignore_errors=True)
    if tag:
        git(root, "tag", "-a", tag, sha, "-m", tag_message or message)
    git(root, "branch", "-f", branch, sha)
    return sha


def cmd_prerelease(a):
    root = a.root
    require_clean(root)
    stable = build_plugins.read_version(root)
    all_tags = tags(root)
    version = a.version or next_rc(bump(stable, "minor"), all_tags)
    core, pre = parse(version)
    if not pre or not pre.startswith("rc."):
        raise Stop("a prerelease version ends in -rc.N, as in %s-rc.1" % ".".join(map(str, core)))
    if core <= parse(stable)[0]:
        raise Stop("%s is not after the current release %s" % (version, stable))
    tag = "v" + version
    if tag in all_tags:
        raise Stop("tag %s exists already" % tag)
    notes = unreleased(read_changelog(root))
    if a.dry_run:
        print("would cut %s (%s) from %s:\n\n%s" % (version, tag, git(root, "rev-parse", "--short", "HEAD"), notes))
        return 0
    if not a.no_checks:
        run_checks(root)
    sha = snapshot(root, "prerelease", version, "prerelease", "Prerelease %s" % version, tag,
                   "frugal-ghcp-setup %s\n\n%s" % (version, notes), a.repo)
    print("cut %s at %s (branch prerelease, tag %s).\nPublish it:\n  git push --force origin prerelease\n"
          "  git push origin %s" % (version, sha[:12], tag, tag))
    return 0


def cmd_nightly(a):
    root = a.root
    require_clean(root)
    stamp = a.stamp or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M")
    version = nightly_version(build_plugins.read_version(root), stamp)
    if not a.no_checks:
        run_checks(root)
    sha = snapshot(root, "nightly", version, "nightly", "Nightly %s" % version, repo=a.repo)
    print("built %s at %s (branch nightly).\nPublish it:\n  git push --force origin nightly" % (version, sha[:12]))
    return 0


def tag_version(tag):
    if not tag.startswith("v"):
        raise Stop("a release tag starts with v, as in v1.2.3: %r" % tag)
    parse(tag[1:])
    return tag[1:]


def cmd_notes(a):
    root, version = a.root, tag_version(a.tag)
    changelog = git(root, "show", "%s:%s" % (a.tag, CHANGELOG))
    repo, market = build_plugins.REPO, build_plugins.MARKETPLACE
    if STABLE_TAG.match(a.tag):
        body = section(changelog, version)
        how = ("Install: `copilot plugin marketplace add %s`, then `copilot plugin install frugal@%s`.\n"
               "Update: `copilot plugin marketplace update %s`, then `copilot plugin update --all`.\n"
               "Pin this version: `copilot plugin marketplace add %s#%s`." % (repo, market, market, repo, a.tag))
    else:
        body = unreleased(changelog)
        how = ("A release candidate: it becomes %s if nothing turns up. Try it in the prerelease channel: "
               "`copilot plugin marketplace add %s#prerelease` (remove the stable marketplace first: "
               "`copilot plugin marketplace remove %s --force`)." % (version.split("-")[0], repo, market))
    print("%s\n\n%s" % (body or "No changes recorded.", how))
    return 0


def cmd_verify(a):
    root, version = a.root, tag_version(a.tag)
    problems = []
    if STABLE_TAG.match(a.tag):
        recorded = git(root, "show", "%s:%s" % (a.tag, build_plugins.VERSION_FILE), check=False).strip()
        if recorded != version:
            problems.append("VERSION at %s is %r" % (a.tag, recorded))
    else:
        info = channel_at(root, a.tag) or {}
        if (info.get("channel"), info.get("version")) != ("prerelease", version):
            problems.append("%s at %s is %r" % (build_plugins.CHANNEL_FILE, a.tag, info or None))
    market = json.loads(git(root, "show", "%s:.github/plugin/marketplace.json" % a.tag))
    for entry in market["plugins"]:
        manifest = json.loads(git(root, "show", "%s:plugins/%s/plugin.json" % (a.tag, entry["name"])))
        if (entry["version"], manifest["version"]) != (version, version):
            problems.append("%s is %s in the catalog and %s in its plugin.json" % (entry["name"], entry["version"],
                                                                                 manifest["version"]))
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print("%s carries %s" % (a.tag, version))
    return 1 if problems else 0


def cmd_built_from(a):
    info = channel_at(a.root, a.ref)
    if not info:
        print("%s holds no %s" % (a.ref, build_plugins.CHANNEL_FILE), file=sys.stderr)
        return 1
    print(info["commit"])
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=pathlib.Path, default=ROOT, help=argparse.SUPPRESS)
    ap.add_argument("--repo", default=build_plugins.REPO, help="the repository the stable catalog fetches from")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    stable = sub.add_parser("stable")
    which = stable.add_mutually_exclusive_group()
    which.add_argument("--bump", choices=["major", "minor", "patch"], default="minor")
    which.add_argument("--version")
    stable.add_argument("--date", help="the release date in CHANGELOG.md (default: today)")
    prerelease = sub.add_parser("prerelease")
    prerelease.add_argument("--version", help="X.Y.Z-rc.N (default: the next candidate of the next minor version)")
    for p in (stable, prerelease):
        p.add_argument("--no-checks", action="store_true", help="skip the tests and checks (CI already ran them)")
        p.add_argument("--dry-run", action="store_true", help="say what would be released, change nothing")
    nightly = sub.add_parser("nightly")
    nightly.add_argument("--stamp", help="YYYYMMDDHHMM, UTC (default: now)")
    nightly.add_argument("--no-checks", action="store_true", help="skip the tests and checks (CI already ran them)")
    sub.add_parser("notes").add_argument("tag")
    sub.add_parser("verify").add_argument("tag")
    sub.add_parser("built-from").add_argument("ref")
    a = ap.parse_args(argv)
    a.root = pathlib.Path(a.root).resolve()
    commands = {"status": cmd_status, "stable": cmd_stable, "prerelease": cmd_prerelease, "nightly": cmd_nightly,
                "notes": cmd_notes, "verify": cmd_verify, "built-from": cmd_built_from}
    try:
        return commands[a.command](a)
    except Stop as stop:
        print(str(stop), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
