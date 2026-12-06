#!/usr/bin/env python3
"""Set up one project for the add-ons you pick. The same on Linux, macOS and Windows.

    frugal_init.py --use core,extras                       plugins: write .github/copilot/settings.json (CLI, cloud agent)
    frugal_init.py --use core --marketplace owner/repo     the same, naming the GitHub repo that hosts the marketplace
    frugal_init.py --use core,sdd --via files              no plugins: copy the files in (JetBrains, Visual Studio, Xcode, cloud agent hooks)
    frugal_init.py --use core --stack                      also detect the stack and write the short stack note (adds extras)
    frugal_init.py --use core --done                       also put the Frugal agent's done lines in copilot-instructions.md
    frugal_init.py --use core,sdd --no-gate                the skills without the trace-gate stop hook
    add --dry-run to see what would change without changing it

Add-ons: core, sdd, trace-gate, guard, extras. As plugins, core, sdd and guard are one plugin, frugal, so naming any
of them enables all three; trace-gate is the plugin frugal-gate, and extras is a plugin of its own. With --via files
each add-on is copied on its own. Nothing is on unless you name it, except trace-gate,
which sdd brings along in this project: it is what sends the agent back while a requirement has no test or the tests
fail, and makes it report NOT DONE with the next step instead of a claim of completion. It runs the project's
`Test command:` and the console examples of its docs as you, so it belongs to projects you trust; --no-gate leaves it
off.
--stack writes .github/instructions/frugal-stack.instructions.md from your manifests and lockfiles (languages, runtimes,
key libraries with the versions pinned, test and add-package commands, about 200 tokens in every request). It needs
the docs-lookup skill that the note points to, so extras is added for you.

Plugins (default). The project's settings list the marketplace and the plugins to enable. A plugin enabled this way is
installed when Copilot CLI first runs in the folder (it asks once to trust it) and is active only there. With a GitHub
repo as the marketplace the file is .github/copilot/settings.json and is committed, so the team gets the same setup
and the cloud agent the same plugins. GitHub names only .github/hooks/*.json as the cloud agent's hook files, so a
plugin's hook may not run there: for a hook in the cloud agent use --via files instead (one route per repository, or
the CLI runs the hook twice). With a local folder (the default: this checkout) the path is yours alone, so it goes to
.github/copilot/settings.local.json and is added to .gitignore. --shared and --local override that.

--done copies the Frugal agent's four done lines (tools/frugal_agent_body.md: run the program as its user would, keep
the tests and name their command in the README, name what is not done or not tested, report environment blockers) into
.github/copilot-instructions.md between their own markers. VS Code with the Copilot harness ignores a picked agent but
sends that file (about 130 tokens per request). In Copilot CLI with --agent frugal:Frugal the lines would come twice.

Files. For tools that read no plugins, and for hooks in the cloud agent: the always-on rules go between markers in
.github/copilot-instructions.md, the skills go to .github/skills/, and hooks to .github/hooks/, which Copilot CLI,
VS Code and the cloud agent run.
"""
import argparse
import json
import pathlib
import re
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
DOCS_SKILL = ROOT / "optional" / "extras" / ".github" / "skills" / "docs-lookup"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(DOCS_SKILL))
import build_plugins  # noqa: E402
import enable_hooks  # noqa: E402
import stack as stack_tool  # noqa: E402
import stack_detect  # noqa: E402

ADDONS = {"core": "frugal", "sdd": "frugal", "guard": "frugal", "trace-gate": "frugal-gate", "extras": "frugal-extras"}
CORE_PLUGIN = [a for a, plugin in ADDONS.items() if plugin == "frugal"]
PLUGIN_HOOKS = {spec["name"]: [h["hook"] for h in spec.get("hooks", [])] for spec in build_plugins.PLUGINS}
HOOK_OF = {"trace-gate": "trace-gate", "guard": "guard-bash"}
SKILLS_OF = {"sdd": "optional/sdd/.github/skills", "extras": "optional/extras/.github/skills"}
START, END = "<!-- frugal-ghcp-setup:start -->", "<!-- frugal-ghcp-setup:end -->"
DONE_START, DONE_END = "<!-- frugal-ghcp-setup:done:start -->", "<!-- frugal-ghcp-setup:done:end -->"
DONE_BODY = HERE / "frugal_agent_body.md"
INSTRUCTIONS = ".github/copilot-instructions.md"
LOCAL_SETTINGS = ".github/copilot/settings.local.json"


def marketplace_source(text):
    """The `source` object of an extraKnownMarketplaces entry, from owner/repo[#ref], a git URL or a folder."""
    folder = pathlib.Path(text).expanduser()
    if folder.is_dir():
        return {"source": "directory", "path": str(folder.resolve())}
    match = re.match(r"^([\w.-]+/[\w.-]+)(?:#(.+))?$", text)
    if match:
        source = {"source": "github", "repo": match.group(1)}
        if match.group(2):
            source["ref"] = match.group(2)
        return source
    if re.match(r"^(https?://|ssh://|git@)", text):
        return {"source": "git", "url": text}
    raise SystemExit("--marketplace must be owner/repo[#ref], a git URL or an existing folder, not %r" % text)


def read_json(path):
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise SystemExit("%s is not plain JSON (comments?); add the keys by hand instead of letting this script rewrite it" % path)
    if not isinstance(data, dict):
        raise SystemExit("%s must hold a JSON object" % path)
    return data


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


class Setup:
    def __init__(self, project, dry_run):
        self.project, self.dry = pathlib.Path(project), dry_run

    def say(self, verb, path):
        print("%s %s" % (("would " + verb) if self.dry else verb, pathlib.Path(path).relative_to(self.project).as_posix()))

    def no_link(self, path):
        """Refuse a path that passes through a symlink inside the project: a cloned project can point one anywhere."""
        current = self.project
        for part in pathlib.Path(path).relative_to(self.project).parts:
            current = current / part
            if current.is_symlink():
                raise SystemExit("%s is a symlink; replace it with a real file or folder, or make this change by hand"
                                 % current.relative_to(self.project).as_posix())

    def put(self, path, text):
        """Write only when the content differs, so running twice changes nothing."""
        self.no_link(path)
        if path.exists() and path.read_text(encoding="utf-8") == text:
            return False
        self.say("write", path)
        if not self.dry:
            write_text(path, text)
        return True

    def plugins(self, addons, source, local):
        path = self.project / (LOCAL_SETTINGS if local else ".github/copilot/settings.json")
        data = read_json(path)
        data.setdefault("extraKnownMarketplaces", {})[build_plugins.MARKETPLACE] = {"source": source}
        enabled = data.setdefault("enabledPlugins", {})
        for addon in addons:
            enabled["%s@%s" % (ADDONS[addon], build_plugins.MARKETPLACE)] = True
        self.put(path, json.dumps(data, indent=2) + "\n")
        if local:
            self.ignore(LOCAL_SETTINGS)

    def ignore(self, entry):
        path = self.project / ".gitignore"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if entry not in text.splitlines():
            self.put(path, text + ("" if text.endswith("\n") or not text else "\n") + entry + "\n")

    def merge(self, start, end, body, before=None):
        """Put body between start and end in copilot-instructions.md: replace the old block, or add it (above the
        block that starts with `before` when there is one, else at the end). The user's own text stays."""
        path = self.project / INSTRUCTIONS
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        block = "%s\n%s\n%s\n" % (start, body.strip(), end)
        existing = re.compile(re.escape(start) + r".*?" + re.escape(end) + r"\n?", re.S)
        if existing.search(text):
            new = existing.sub(lambda _: block, text, count=1)
        elif before and before in text:
            at = text.index(before)
            new = text[:at] + block + "\n" + text[at:]
        else:
            new = (text.rstrip("\n") + "\n\n" if text.strip() else "") + block
        self.put(path, new)

    def instructions(self):
        self.merge(START, END, "# Frugal Copilot defaults\n\n" + build_plugins.core_body(ROOT), before=DONE_START)

    def done_lines(self):
        self.merge(DONE_START, DONE_END, DONE_BODY.read_text(encoding="utf-8"))

    def skills(self, addon):
        root = ROOT / SKILLS_OF[addon]
        for path in sorted(root.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                target = self.project / ".github" / "skills" / path.relative_to(root)
                self.no_link(target)
                if not target.exists() or target.read_bytes() != path.read_bytes():
                    self.say("write", target)
                    if not self.dry:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(path, target)

    def hook(self, addon):
        name = HOOK_OF[addon]
        if self.dry:
            print("would enable the %s hook in .github/hooks" % name)
        else:
            enable_hooks.main(["enable", name, "--project", str(self.project)])

    def stack_note(self):
        text = stack_tool.instruction_file(stack_detect.detect(self.project))
        if text:
            self.put(self.project / stack_tool.NOTE_PATH, text)
        else:
            print("no known manifest found (Python, JS/TS, .NET, Java/Kotlin, Go, Rust, Swift): no stack note written")

    def files(self, addons):
        if "core" in addons:
            self.instructions()
        for addon in addons:
            if addon in SKILLS_OF:
                self.skills(addon)
        for addon in addons:
            if addon in HOOK_OF:
                self.hook(addon)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=".", help="project folder (default: current folder)")
    ap.add_argument("--use", default="core", help="comma-separated add-ons: " + ", ".join(ADDONS) + " (default: core)")
    ap.add_argument("--via", choices=["plugin", "files"], default="plugin")
    ap.add_argument("--marketplace", default=str(ROOT), help="owner/repo[#ref], a git URL or a folder (default: this checkout)")
    where = ap.add_mutually_exclusive_group()
    where.add_argument("--shared", action="store_true", help="plugin settings go to the committed settings.json")
    where.add_argument("--local", action="store_true", help="plugin settings go to the git-ignored settings.local.json")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--stack", action="store_true", help="detect the stack and write the short stack note (adds the extras add-on)")
    ap.add_argument("--done", action="store_true",
                    help="also put the Frugal agent's done lines in .github/copilot-instructions.md (for VS Code)")
    ap.add_argument("--no-gate", action="store_true",
                    help="with sdd, leave the trace-gate stop hook off (sdd turns it on unless trace-gate is named)")
    args = ap.parse_args(argv)

    addons = [a.strip() for a in args.use.split(",") if a.strip()]
    unknown = [a for a in addons if a not in ADDONS]
    if unknown or not addons:
        print("choose from: " + ", ".join(ADDONS), file=sys.stderr)
        return 2
    if args.stack and "extras" not in addons:
        print("the stack note points to the docs-lookup skill; adding extras")
        addons.append("extras")
    if "sdd" in addons and "trace-gate" not in addons and not args.no_gate:
        print("sdd turns on the trace-gate stop hook in this project; --no-gate leaves it off")
        addons.append("trace-gate")
    project = pathlib.Path(args.project)
    if not project.is_dir():
        print("not a folder: %s" % project, file=sys.stderr)
        return 2
    setup = Setup(project.resolve(), args.dry_run)
    if args.via == "files":
        if "trace-gate" in addons and "sdd" not in addons:
            print("trace-gate needs the sdd skill files; adding sdd")
            addons.append("sdd")
        setup.files(addons)
        if args.stack:
            setup.stack_note()
        if args.done:
            setup.done_lines()
        return 0
    source = marketplace_source(args.marketplace)
    local = args.local or (source["source"] == "directory" and not args.shared)
    setup.plugins(addons, source, local)
    if any(a in CORE_PLUGIN for a in addons) and not all(a in addons for a in CORE_PLUGIN):
        print("The frugal plugin holds %s together; to copy only some of them into the project, use --via files."
              % ", ".join(CORE_PLUGIN))
    if args.stack:
        setup.stack_note()
    if args.done:
        setup.done_lines()
        print("The done lines are for VS Code, which ignores a picked agent; with `copilot --agent frugal:Frugal` "
              "they come twice (about 130 tokens per request).")
    plugins = sorted(set(ADDONS[a] for a in addons))
    hooks = [hook for plugin in plugins for hook in PLUGIN_HOOKS.get(plugin, [])]
    if hooks and not local:
        print("Cloud agent: GitHub names only .github/hooks/*.json as its hook files, so the plugins' %s hooks may not run "
              "there. For the cloud agent use --via files instead (one route per repository, or the CLI runs the hooks "
              "twice)." % " and ".join(hooks))
    print("Copilot CLI asks once to trust the folder, then installs the plugins; in a script use `copilot --trust-folder -p ...`.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
