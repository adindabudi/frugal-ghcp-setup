#!/usr/bin/env python3
"""Build the Agent Plugins in plugins/ and their marketplace from the add-ons in optional/.

    build_plugins.py            write plugins/ and .github/plugin/marketplace.json
    build_plugins.py --check    exit 1 when they differ from what the add-ons produce (CI runs this)

The version is the latest stable release (VERSION). On main the catalog serves the stable channel: each plugin comes
from the tag of that release (a git-subdir source at ref v<VERSION>), so a change on main reaches users only through
a release. On a prerelease or nightly branch, .github/plugin/channel.json names the channel and its version, and the
catalog serves the plugins in that branch. tools/release.py writes VERSION and channel.json; see CONTRIBUTING.md.

optional/ and .github/copilot-instructions.md stay the single source; nothing under plugins/ is edited by hand.
frugal holds the core rules, the Frugal agent, the sdd skills and the guard-bash hook, and runs no command a
repository wrote. frugal-gate holds the trace-gate stop hook alone: it runs the project's test command and docs
examples, so it is enabled per project, never as part of frugal. frugal-extras holds the extras. Installing a plugin
is the opt-in, so a plugin with hooks turns them on:

    copilot plugin marketplace add <owner>/<repo>            the stable channel; #prerelease, #nightly or #v<X.Y.Z>
    copilot plugin install frugal@frugal-ghcp-setup

Layout of one plugin (Agent Plugins 1.0): plugin.json, skills/ and scripts/ are portable; what only Copilot reads
(always-on rules, the Frugal agent, hooks) sits under com.github.copilot/. Hook commands reach the scripts through
${PLUGIN_ROOT}. The agent's model is the one tools/frugal_models.py ranks first in tools/model_catalog.json.
"""
import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import frugal_models  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = "adindabudi/frugal-ghcp-setup"  # where the stable catalog fetches each plugin from; a fork names its own
MARKETPLACE = "frugal-ghcp-setup"
VERSION_FILE = "VERSION"
CHANNEL_FILE = ".github/plugin/channel.json"
SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
PLUGIN_ROOT = "${PLUGIN_ROOT}"
SDD = "optional/sdd/.github/skills/"
EXTRAS = "optional/extras/.github/skills/"
HOOKS = "optional/hooks/scripts/"

PLUGINS = [
    {"name": "frugal", "keywords": ["credits", "rules", "agent", "sdd", "prd", "spec", "adr", "review", "hook", "safety"],
     "skills": [SDD + "prd-author", SDD + "adr", SDD + "prd-to-release", SDD + "release-docs", SDD + "tighten-tests",
                SDD + "change", SDD + "fix-bug", SDD + "review-change"],
     "hooks": [{"hook": "guard-bash", "script": "scripts/guard_bash.py"}],
     "files": {"scripts/guard_bash.py": HOOKS + "guard_bash.py", "scripts/guard_rules.py": HOOKS + "guard_rules.py",
               "scripts/decision.py": HOOKS + "decision.py"},
     "description": "Rules, skills and a shell guard for building from a spec on a low-cost model. Four always-on rules "
                    "(about 320 tokens per request) and the Frugal agent; skills you type, at no cost until used: "
                    "/prd-author, /adr, /prd-to-release, /release-docs, /tighten-tests, /change, /fix-bug, "
                    "/review-change; and a hook that asks before risky shell commands. It runs no command a "
                    "repository wrote on its own. Guide: https://adindabudi.github.io/frugal-ghcp-setup/"},
    {"name": "frugal-extras", "keywords": ["docs", "figma", "pdf", "markdown", "mockup", "mistakes"],
     "skills": [EXTRAS + "docs-lookup", EXTRAS + "figma-export", EXTRAS + "doc-to-md", EXTRAS + "correct"],
     "description": "Scripts instead of MCP servers: doc-to-md (a PDF or Office file to Markdown, for an FSD), "
                    "docs-lookup (current docs, dependency versions, a vulnerability audit) and figma-export (frames as "
                    "PNG and a px spec); the model may invoke these three, about 265 tokens per request. Also /correct, "
                    "typed by you: a mistake corrected twice becomes a check."},
    {"name": "frugal-gate", "keywords": ["prd", "spec", "tests", "hook"],
     "hooks": [{"hook": "trace-gate", "script": "scripts/prd-to-release/trace.py"}],
     "files": {"scripts/prd-to-release/trace.py": SDD + "prd-to-release/trace.py",
               "scripts/release-docs/docs_check.py": SDD + "release-docs/docs_check.py"},
     "description": "The trace-gate stop hook, for a project you trust: when the agent stops after changing files other "
                    "than Markdown in a project with requirement IDs (a PRD, a Spec Kit spec or an OpenSpec change), it "
                    "runs the project's Test command and the console examples of its README and docs, as you, and sends "
                    "the agent back while a requirement has no test or a test fails, at most twice. Enable it per "
                    "project, not for every repository."},
]

SKILL_PATH = re.compile(r"\.github/skills/([\w-]+)/")


def read_version(root=ROOT):
    """The version of the latest stable release, from VERSION (tools/release.py writes it)."""
    return (pathlib.Path(root) / VERSION_FILE).read_text(encoding="utf-8").strip()


def read_channel(root=ROOT):
    """{"channel", "version", "commit"} on a prerelease or nightly branch (tools/release.py writes it); None on main."""
    path = pathlib.Path(root) / CHANNEL_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


VERSION = read_version()


def adapt_skill(text):
    """A skill in a plugin is not under .github/skills/, so say where its files are instead of naming that path."""
    return SKILL_PATH.sub(lambda m: "<folder of the %s skill>/" % m.group(1), text)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def write_json(path, data):
    write(path, json.dumps(data, indent=2) + "\n")


def copy_skill(src, dest):
    for path in sorted(src.rglob("*")):
        if path.is_dir() or "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        target = dest / path.relative_to(src)
        if path.name == "SKILL.md":
            write(target, adapt_skill(path.read_text(encoding="utf-8")))
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


def core_body(root):
    """The bullets of .github/copilot-instructions.md, without its heading."""
    return (root / ".github" / "copilot-instructions.md").read_text(encoding="utf-8").split("\n", 1)[1].lstrip("\n")


def core_rule(root):
    """The always-on rules, as the Cursor-style .mdc file that Copilot reads from a plugin's rules/ folder."""
    return ("---\ndescription: Frugal Copilot defaults, kept short on purpose\nalwaysApply: true\n---\n"
            "# Frugal Copilot defaults\n\n" + core_body(root))


def hook_config(root, spec):
    """The plugin's hooks in one file: each source hook, its commands pointed at the plugin's own copy of the script."""
    merged = {"version": 1, "hooks": {}}
    for hook in spec["hooks"]:
        source = json.loads((root / "optional" / "hooks" / (hook["hook"] + ".json")).read_text(encoding="utf-8"))
        name = pathlib.PurePosixPath(hook["script"]).name
        path = '"%s/%s"' % (PLUGIN_ROOT, hook["script"])
        for event, entries in source["hooks"].items():
            for entry in entries:
                args = entry["bash"].split(name, 1)[1].strip()
                tail = (" " + args) if args else ""
                entry["bash"] = "python3 %s%s" % (path, tail)
                entry["powershell"] = ("if (Get-Command py -ErrorAction SilentlyContinue) { py -3 %s%s } else { python %s%s }"
                                       % (path, tail, path, tail))
            merged["hooks"].setdefault(event, []).extend(entries)
    return merged


def build_plugin(root, out, spec, version):
    dest = out / "plugins" / spec["name"]
    write_json(dest / "plugin.json", {"$schema": SCHEMA, "name": spec["name"], "version": version,
                                      "description": spec["description"], "keywords": spec["keywords"]})
    if spec["name"] == "frugal":
        write(dest / "com.github.copilot" / "rules" / "frugal.mdc", core_rule(root))
        write(dest / "com.github.copilot" / "agents" / (frugal_models.AGENT_NAME + ".agent.md"), frugal_models.bundled_agent())
    for skill in spec.get("skills", []):
        copy_skill(root / skill, dest / "skills" / pathlib.PurePosixPath(skill).name)
    for target, source in spec.get("files", {}).items():
        (dest / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / source, dest / target)
    if spec.get("hooks"):
        write_json(dest / "com.github.copilot" / "hooks" / "hooks.json", hook_config(root, spec))


def plugin_source(name, version, channel, repo):
    """A prerelease or nightly branch serves its own plugins/; main serves the plugin as its release tagged it."""
    if channel:
        return "./plugins/" + name
    return {"source": "git-subdir", "url": repo, "ref": "v" + version, "path": "plugins/" + name}


def build(root=ROOT, out=None, repo=REPO):
    root = pathlib.Path(root)
    out = pathlib.Path(out or root)
    channel = read_channel(root)
    version = channel["version"] if channel else read_version(root)
    if (out / "plugins").exists():
        shutil.rmtree(out / "plugins")
    for spec in PLUGINS:
        build_plugin(root, out, spec, version)
    about = ("Plugins for building from a spec with few Copilot credits. Start with frugal; each plugin says what it "
             "adds and how far it is measured.")
    if channel:
        about += " This is the %s channel, built from %s." % (channel["channel"], channel["commit"][:12])
    write_json(out / ".github" / "plugin" / "marketplace.json", {
        "name": MARKETPLACE,
        "owner": {"name": MARKETPLACE},
        "metadata": {"description": about, "version": version},
        "plugins": [{"name": s["name"], "description": s["description"], "version": version,
                     "source": plugin_source(s["name"], version, channel, repo)} for s in PLUGINS]})


def snapshot(base):
    files = {}
    for path in sorted(pathlib.Path(base).glob("plugins/**/*")) + [pathlib.Path(base) / ".github" / "plugin" / "marketplace.json"]:
        if path.is_file() and "__pycache__" not in path.parts:
            files[path.relative_to(base).as_posix()] = path.read_bytes()
    return files


def unsafe_entries(root=ROOT):
    """Symlinks in plugins/, and Python bytecode git tracks there: no build makes either, and either can change what
    an installer's hooks run."""
    base = pathlib.Path(root) / "plugins"
    found = ["symlink " + p.relative_to(root).as_posix() for p in sorted(base.rglob("*")) if p.is_symlink()]
    git = shutil.which("git")
    if git and (pathlib.Path(root) / ".git").exists():
        listed = subprocess.run([git, "-C", str(root), "ls-files", "-z", "--", "plugins"], capture_output=True)
        found += ["tracked bytecode " + p for p in listed.stdout.decode("utf-8", "replace").split("\0")
                  if p and ("__pycache__/" in p or p.endswith((".pyc", ".pyo")))]
    return found


def differences(root=ROOT, repo=REPO):
    with tempfile.TemporaryDirectory() as tmp:
        build(root, tmp, repo)
        want, have = snapshot(tmp), snapshot(root)
    return sorted(["missing " + p for p in want.keys() - have.keys()] + ["unexpected " + p for p in have.keys() - want.keys()]
                  + ["changed " + p for p in want.keys() & have.keys() if want[p] != have[p]])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="fail when plugins/ is not what the add-ons produce")
    ap.add_argument("--repo", default=REPO, help="the repository the stable catalog fetches the plugins from")
    args = ap.parse_args(argv)
    if args.check:
        problems = differences(ROOT, args.repo) + unsafe_entries()
        for problem in problems:
            print(problem, file=sys.stderr)
        if problems:
            print("run: python3 tools/build_plugins.py", file=sys.stderr)
        return 1 if problems else 0
    build(ROOT, None, args.repo)
    print("wrote %d plugins and .github/plugin/marketplace.json" % len(PLUGINS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
