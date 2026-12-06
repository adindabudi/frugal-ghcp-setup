#!/usr/bin/env python3
"""Turn on optional hooks from optional/hooks/.

    enable_hooks.py list
    enable_hooks.py enable guard-bash                       copy into <project>/.github/hooks (shared with the team)
    enable_hooks.py enable guard-bash --user                copy into ~/.copilot/hooks (only you, every repository)
    enable_hooks.py disable guard-bash [--user]

None of them is on until you enable it; tools/frugal_init.py enables the trace gate with the sdd add-on. The guard
is a safety net (it saves no credits), and the trace gate needs the SDD add-on (optional/sdd); whether it makes builds
better is not measured. The stop check runs the commands in the project's .github/hooks/stop-checks.txt when the agent
stops (enable writes a commented one); an earlier form of it, one check per repository, raised a twice-missed
changelog or docs entry from 6 to 21 of 21 tasks.

A project install also copies the hook scripts into <project>/.github/hooks/scripts. A user-level install points the
hook at this checkout's optional/hooks/scripts instead, so it keeps working from any repository. trace-gate and
stop-check run commands that a repository writes (its test command, its docs examples, its checks file), so they are
project hooks only: a user-level one would run them as you in every repository you open. The frugal-gate plugin,
enabled in one project, is the plugin route for trace-gate.
"""
import argparse
import importlib.util
import json
import pathlib
import re
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
OPTIONAL = ROOT / "optional" / "hooks"
SCRIPTS = OPTIONAL / "scripts"
SCRIPTS_IN_PROJECT = ".github/hooks/scripts/"
TRACE_IN_PROJECT = pathlib.Path(".github") / "skills" / "prd-to-release" / "trace.py"
STOP_CHECKS = pathlib.Path(".github") / "hooks" / "stop-checks.txt"
# hooks that run what a repository writes: as a user-level hook they would run it in every repository you open
PROJECT_ONLY = {
    "trace-gate": "trace-gate runs the project's Test command and the console examples of its docs, as you, so it is a "
                  "project hook: enable it without --user in a project you trust, or enable the frugal-gate plugin there",
    "stop-check": "stop-check runs the commands a repository lists in .github/hooks/stop-checks.txt, as you, so it is a "
                  "project hook: enable it without --user in a project you trust",
}


def available():
    return sorted(p.stem for p in OPTIONAL.glob("*.json"))


def target_dir(user, project):
    return (pathlib.Path.home() / ".copilot" / "hooks") if user else (pathlib.Path(project) / ".github" / "hooks")


def prepared(name, user):
    config = json.loads((OPTIONAL / (name + ".json")).read_text())
    if user:
        for entries in config["hooks"].values():
            for entry in entries:
                for key in ("bash", "command"):  # quoted: the checkout path may hold a space
                    if key in entry:
                        entry[key] = re.sub(r"\.github/hooks/scripts/([\w.-]+)",
                                            lambda m: '"%s/%s"' % (SCRIPTS, m.group(1)), entry[key])
                if "powershell" in entry:
                    entry["powershell"] = re.sub(r"\.github\\hooks\\scripts\\([\w.-]+)",
                                                  lambda m: '"%s\\%s"' % (SCRIPTS, m.group(1)), entry["powershell"])
                entry.pop("cwd", None)
    return config


def uses_scripts(config):
    return any(SCRIPTS_IN_PROJECT in entry.get("bash", "") for entries in config["hooks"].values() for entry in entries)


def refuse_link(project, path):
    """Never write through a symlink inside a project: a cloned project can point .github, .github/hooks or a file
    anywhere, even into your own hook folder."""
    current = pathlib.Path(project)
    for part in pathlib.Path(path).relative_to(project).parts:
        current = current / part
        if current.is_symlink():
            raise SystemExit("%s is a symlink; remove it and run again" % current)


def copy_scripts(project):
    """The hook commands run .github/hooks/scripts/<name>.py from the project root, so the scripts go there too."""
    dest = pathlib.Path(project) / SCRIPTS_IN_PROJECT
    refuse_link(project, dest)
    dest.mkdir(parents=True, exist_ok=True)
    for script in sorted(SCRIPTS.glob("*.py")):
        refuse_link(project, dest / script.name)
        shutil.copy2(script, dest / script.name)
    return dest


def write_checks_file(project):
    """A commented checks file for the stop check, unless the project has one: its text is stop_check.py's TEMPLATE."""
    path = pathlib.Path(project) / STOP_CHECKS
    refuse_link(project, path)
    if not path.exists():
        spec = importlib.util.spec_from_file_location("stop_check_template", SCRIPTS / "stop_check.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(module.TEMPLATE)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["list", "enable", "disable"])
    ap.add_argument("names", nargs="*")
    ap.add_argument("--user", action="store_true", help="install for your user instead of the project")
    ap.add_argument("--project", default=".", help="project folder (default: current folder)")
    args = ap.parse_intermixed_args(argv)  # an option before the hook names works on Python 3.8 to 3.11 too
    if args.action == "list":
        for name in available():
            print(name)
        return 0
    unknown = [n for n in args.names if n not in available()]
    if unknown or not args.names:
        print("choose from: " + ", ".join(available()), file=sys.stderr)
        return 2
    refused = [n for n in args.names if n in PROJECT_ONLY] if args.user and args.action == "enable" else []
    if refused:
        for name in refused:
            print(PROJECT_ONLY[name], file=sys.stderr)
        return 2
    folder = target_dir(args.user, args.project)
    for name in args.names:
        path = folder / (name + ".json")
        if not args.user:
            refuse_link(args.project, path)
        if args.action == "enable":
            folder.mkdir(parents=True, exist_ok=True)
            config = prepared(name, args.user)
            path.write_text(json.dumps(config, indent=2) + "\n")
            print("enabled %s -> %s" % (name, path))
            if not args.user and uses_scripts(config):
                print("  scripts -> %s" % copy_scripts(args.project))
            if name == "trace-gate" and not (pathlib.Path(args.project) / TRACE_IN_PROJECT).exists():
                print("  warning: %s is missing; copy optional/sdd/.github into the project first" % TRACE_IN_PROJECT,
                      file=sys.stderr)
            if name == "stop-check":
                print("  checks -> %s (one command per line)" % write_checks_file(args.project))
        else:
            path.unlink(missing_ok=True)
            print("disabled %s (%s)" % (name, path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
