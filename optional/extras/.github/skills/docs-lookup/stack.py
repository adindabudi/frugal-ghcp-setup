#!/usr/bin/env python3
"""What this project is built with, which versions it pins, how old and how safe they are. Standard library only.

    python3 stack.py detect [--project .] [--json]     languages, runtimes, package managers, direct dependencies
    python3 stack.py latest [--project .] [--json]     the latest stable version of each direct dependency
    python3 stack.py audit  [--project .] [--json]     known vulnerabilities of the pinned versions (osv.dev); exit 1 if any
    python3 stack.py note   [--project .] [--write]    the short stack note for the agent's instructions

Reads manifests and lockfiles (Python, JavaScript/TypeScript, .NET, Java/Kotlin/Android, Go, Rust, Swift/iOS); never
installs anything and never edits a dependency file. Only `latest` and `audit` use the network. `latest` asks the package
registry; where that does not answer (many networks block the public registries and give npm, pip and dotnet an internal
feed) it asks the package manager the project already uses (`npm view`, `pip index versions`, `dotnet package search`,
`go list -m`), which reads the registry settings of this machine. `audit` asks osv.dev. TOML manifests need Python 3.11.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stack_detect  # noqa: E402
from stack_detect import detect, first_version, key_libraries  # noqa: E402

UA = {"User-Agent": "frugal-ghcp-setup/stack"}
NOTE_PATH = ".github/instructions/frugal-stack.instructions.md"
START, END = "<!-- frugal-ghcp-setup:stack:start -->", "<!-- frugal-ghcp-setup:stack:end -->"
OSV = "https://api.osv.dev/v1"
OSV_ECOSYSTEMS = {"PyPI", "npm", "NuGet", "Maven", "Go", "crates.io"}
LANGUAGE = {"python": "Python", "javascript": "JavaScript", "typescript": "TypeScript", "csharp": "C#", "fsharp": "F#",
            "java": "Java", "kotlin": "Kotlin", "go": "Go", "rust": "Rust", "swift": "Swift"}


def http(url, data=None, headers=None, timeout=15):
    request = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


FETCH = http  # tests replace this


# --- versions --------------------------------------------------------------------------------------------------------

def version_tuple(text):
    match = re.match(r"\D*(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?", text or "")
    return tuple(int(x or 0) for x in match.groups()) if match else None


def is_stable(version):
    return bool(re.fullmatch(r"v?\d+(\.\d+)*(\.(Final|RELEASE))?", version or ""))


def behind(current, latest):
    a, b = version_tuple(current), version_tuple(latest)
    if not a or not b:
        return "unknown"
    if a >= b:
        return "current"
    return "major" if a[0] < b[0] else "minor" if a[1] < b[1] else "patch"


def latest_version(ecosystem, name):
    """The latest stable version of one package from its registry, or None where the ecosystem has no registry here."""
    if ecosystem == "npm":
        return json.loads(FETCH("https://registry.npmjs.org/%s/latest" % urllib.parse.quote(name, safe="@"))).get("version")
    if ecosystem == "PyPI":
        return json.loads(FETCH("https://pypi.org/pypi/%s/json" % urllib.parse.quote(name)))["info"]["version"]
    if ecosystem == "crates.io":
        crate = json.loads(FETCH("https://crates.io/api/v1/crates/%s" % urllib.parse.quote(name)))["crate"]
        return crate.get("max_stable_version") or crate.get("newest_version")
    if ecosystem == "NuGet":
        listing = json.loads(FETCH("https://api.nuget.org/v3-flatcontainer/%s/index.json" % urllib.parse.quote(name.lower())))
        return next((v for v in reversed(listing.get("versions", [])) if "-" not in v), None)
    if ecosystem == "Go":
        escaped = re.sub(r"[A-Z]", lambda m: "!" + m.group(0).lower(), name)
        return json.loads(FETCH("https://proxy.golang.org/%s/@latest" % escaped)).get("Version", "").lstrip("v") or None
    if ecosystem == "Maven" and ":" in name:
        group, artifact = name.split(":", 1)
        tree = ET.fromstring(FETCH("https://repo1.maven.org/maven2/%s/%s/maven-metadata.xml" % (group.replace(".", "/"), artifact)))
        versions = [v.text for v in tree.iter("version") if v.text and is_stable(v.text)]
        return max(versions, key=lambda v: version_tuple(v) or (0,), default=None)
    return None


# --- the package manager as a second source ----------------------------------------------------------------------------

def find_program(name):
    """The full path of a program on PATH, or None. Windows also runs a program from the current folder before PATH,
    and the current folder can be an untrusted project, so there only absolute PATH folders count."""
    if os.name != "nt" or os.path.dirname(name):
        return shutil.which(name)
    exts = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
    names = [name] if os.path.splitext(name)[1].upper() in {e.upper() for e in exts} else [name + e for e in exts]
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        folder = folder.strip().strip('"')
        if folder and os.path.isabs(folder):
            for candidate in names:
                if os.path.isfile(os.path.join(folder, candidate)):
                    return os.path.join(folder, candidate)
    return None


RUN = subprocess.run  # tests replace this
WHICH = find_program  # and this
# A name from a manifest reaches a command line only if it cannot be read as an option or as shell syntax.
SAFE_NAME = {"npm": r"(@[A-Za-z0-9._~-]+/)?[A-Za-z0-9][A-Za-z0-9._~-]*", "PyPI": r"[A-Za-z0-9][A-Za-z0-9._-]*",
             "NuGet": r"[A-Za-z0-9][A-Za-z0-9._-]*", "Go": r"[A-Za-z0-9][A-Za-z0-9._~/-]*"}
MANAGER = {"npm": "npm view", "PyPI": "pip index versions", "NuGet": "dotnet package search", "Go": "go list -m"}


def newest_stable(versions):
    return max((v for v in versions if is_stable(v)), key=lambda v: version_tuple(v) or (0,), default=None)


def manager_command(ecosystem, name):
    """The command that asks the project's package manager for one package, or None if there is none to ask."""
    if ecosystem not in SAFE_NAME or not re.fullmatch(SAFE_NAME[ecosystem], name):
        return None
    if ecosystem == "PyPI":
        pip = WHICH("pip") or WHICH("pip3")
        return ([pip] if pip else [sys.executable, "-m", "pip"]) + ["index", "versions", name]
    tool = WHICH({"npm": "npm", "NuGet": "dotnet", "Go": "go"}[ecosystem])
    if not tool:
        return None
    return {"npm": [tool, "view", name, "version"],
            "NuGet": [tool, "package", "search", name, "--exact-match", "--format", "json"],
            "Go": [tool, "list", "-m", "-json", name + "@latest"]}[ecosystem]


def manager_version(ecosystem, out):
    if ecosystem == "npm":
        line = out.strip().splitlines()[-1].strip() if out.strip() else ""
        return line if re.fullmatch(r"[0-9][0-9A-Za-z.+-]*", line) else None
    if ecosystem == "PyPI":
        listed = re.search(r"^Available versions:\s*(.+)$", out, re.M)
        return newest_stable([v.strip() for v in listed.group(1).split(",")]) if listed else None
    data = json.loads(out[out.index("{"):])
    if ecosystem == "NuGet":
        packages = [p for source in data.get("searchResult", []) for p in source.get("packages", [])]
        return newest_stable([p.get("version") or p.get("latestVersion") or "" for p in packages])
    return (data.get("Version") or "").lstrip("v") or None


def lookup_folder():
    """An empty folder for a package-manager lookup, in this user's cache. npm and dotnet also read settings from the
    folders above it (package.json and .npmrc, global.json, NuGet.Config): the project's must not count, and in the
    shared /tmp of Linux anyone could put them there."""
    base = pathlib.Path(os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache") / "frugal-ghcp-setup"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(prefix="lookup-", dir=str(base))


def from_package_manager(ecosystem, name, folder):
    """The latest stable version according to the package manager the project uses, or None if it cannot tell."""
    command = manager_command(ecosystem, name)
    if not command:
        return None
    try:  # from an empty folder of this user's: the project's .npmrc, NuGet.config or global.json must not steer it
        with lookup_folder() as away:
            done = RUN(command, cwd=away, capture_output=True, encoding="utf-8", errors="replace", timeout=45,
                       stdin=subprocess.DEVNULL,
                       env={**os.environ, "DOTNET_NOLOGO": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"})
        return manager_version(ecosystem, done.stdout or "") if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def short_error(exc):
    return ("%s: %s" % (type(exc).__name__, " ".join(str(exc).split())))[:140]


def direct_deps(found):
    seen = {}
    for item in found:
        for d in item["deps"]:
            seen.setdefault((item["ecosystem"], d["name"]), (item, d))
    return seen


def latest(found, limit=80, workers=8, root="."):
    """One row per direct dependency: what is pinned or declared, the newest stable version, and how far behind that is."""
    def one(entry):
        (ecosystem, name), (item, d) = entry
        newest, why = None, None
        try:
            newest = latest_version(ecosystem, name)
        except Exception as exc:  # a registry being down must not stop the report
            why = short_error(exc)
            newest = from_package_manager(ecosystem, name, pathlib.Path(root) / item["path"])
        current = d["version"] or first_version(d["declared"])
        via = None if not newest else "package manager" if why else "registry"
        return {"stack": "%s:%s" % (item["language"], item["path"]), "ecosystem": ecosystem, "name": name, "pinned": d["version"],
                "declared": d["declared"], "latest": newest, "via": via, "error": why,
                "behind": behind(current, newest) if newest else ("error" if why else "unsupported")}
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        rows = list(pool.map(one, list(direct_deps(found).items())[:limit]))
    order = {"major": 0, "minor": 1, "patch": 2, "unknown": 3, "error": 4, "unsupported": 5, "current": 6}
    return sorted(rows, key=lambda r: (order[r["behind"]], r["stack"], r["name"]))


SEVERITY = {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2, "MEDIUM": 2, "LOW": 3}


def fixed_in(info, name, current):
    """The fix that applies to `current`: the `fixed` event of the range that contains it. Git commits are ignored; when no
    range contains the version, every listed fix is returned."""
    now, matching, anywhere = version_tuple(current) or (0,), [], []
    for affected in info.get("affected", []):
        if (affected.get("package") or {}).get("name") != name:
            continue
        for found_range in affected.get("ranges", []):
            if found_range.get("type", "ECOSYSTEM") not in ("ECOSYSTEM", "SEMVER"):
                continue
            start = (0,)
            for event in found_range.get("events", []):
                if "introduced" in event:
                    start = version_tuple(event["introduced"]) or (0,)
                elif "fixed" in event:
                    anywhere.append(event["fixed"])
                    end = version_tuple(event["fixed"])
                    if end and start <= now < end:
                        matching.append(event["fixed"])
    return sorted(set(matching or anywhere), key=lambda v: version_tuple(v) or (0,))


def audit(found, workers=8):
    """Known vulnerabilities (osv.dev) for every direct dependency that has an exact version."""
    entries = direct_deps(found)
    wanted = [(eco, name, d["version"]) for (eco, name), (_, d) in entries.items() if d["version"] and eco in OSV_ECOSYSTEMS]
    unchecked = [name for (eco, name), (_, d) in entries.items() if not (d["version"] and eco in OSV_ECOSYSTEMS)]
    hits = []
    for start in range(0, len(wanted), 500):
        chunk = wanted[start:start + 500]
        body = json.dumps({"queries": [{"package": {"name": name, "ecosystem": eco}, "version": version}
                                       for eco, name, version in chunk]}).encode()
        reply = json.loads(FETCH(OSV + "/querybatch", body, {"Content-Type": "application/json"}))
        for (eco, name, version), result in zip(chunk, reply.get("results", [])):
            ids = [v["id"] for v in (result or {}).get("vulns", [])]
            if ids:
                hits.append({"name": name, "version": version, "ecosystem": eco, "ids": ids})

    def detail(vuln_id):
        try:
            return json.loads(FETCH("%s/vulns/%s" % (OSV, urllib.parse.quote(vuln_id))))
        except Exception:
            return {}
    ids = sorted({i for hit in hits for i in hit["ids"]})
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        details = dict(zip(ids, pool.map(detail, ids)))
    for hit in hits:
        advisories = []
        for vuln_id in hit.pop("ids"):
            info = details.get(vuln_id) or {}
            advisories.append({"id": vuln_id, "severity": (info.get("database_specific") or {}).get("severity", "unrated"),
                               "fixed": fixed_in(info, hit["name"], hit["version"]), "summary": (info.get("summary") or "")[:100]})
        hit["advisories"] = sorted(advisories, key=lambda a: (SEVERITY.get(a["severity"].upper(), 4), a["id"]))
    hits.sort(key=lambda h: (SEVERITY.get(h["advisories"][0]["severity"].upper(), 4), h["name"]))
    return {"vulnerable": hits, "not_checked": unchecked}


# --- the note --------------------------------------------------------------------------------------------------------

def shown_version(d):
    return d["version"] or first_version(d["declared"]) or ""


def short_name(ecosystem, name):
    return name.split(":")[-1] if ecosystem == "Maven" else name.rsplit("/", 1)[-1] if ecosystem in ("Go", "SwiftURL") else name


def group_by_language(found):
    groups = {}
    for item in found:
        groups.setdefault(item["language"], []).append(item)
    return groups.values()


def tail_path(path):
    parts = path.split("/")
    return "/".join(parts[-2:]) + "/"


def note_lines(found, max_libs, max_paths):
    lines = []
    for items in group_by_language(found):
        first = items[0]
        merged = {"ecosystem": first["ecosystem"], "deps": stack_detect.merge_deps([d for i in items for d in i["deps"]])}
        libs = ", ".join(("%s %s" % (short_name(first["ecosystem"], d["name"])[:30], shown_version(d))).strip()
                         for d in key_libraries(merged, max_libs))
        paths = sorted({i["path"] for i in items} - {"."})
        head = LANGUAGE.get(first["language"], first["language"])
        if first.get("runtime_name"):
            head += " on %s%s" % (first["runtime_name"], (" " + first["runtime"]) if first["runtime"] else "")
        elif first["runtime"]:
            head += " " + first["runtime"]
        if paths and max_paths:
            head += " (%s%s)" % (", ".join(tail_path(p) for p in paths[:max_paths]), ", ..." if len(paths) > max_paths else "")
        extras = ", ".join(x for x in [first["manager"]] + first["platform"] if x)
        tail = "".join(". %s `%s`" % (label, first["commands"][key]) for label, key in (("Test", "test"), ("Add", "add"))
                       if key in first["commands"])
        lines.append("- %s%s%s%s" % (head, (" with " + extras) if extras else "", (": " + libs) if libs else "", tail))
    return lines


def note(found, budget=600):
    """One short block for the agent's instructions: what is used at which version, how to test, how to add a package.
    Every request carries it, so it is trimmed (fewer libraries, then fewer paths) to stay within `budget` characters."""
    if not found:
        return ""
    rule = ("Versions come from the package manager or `stack.py latest`, never from memory; run `stack.py audit` after changing "
            "dependencies. For a library API you are unsure of, use `docs.py project <library> \"<question>\"` (docs-lookup skill): "
            "it finds the docs for the version pinned here.")
    for max_paths, max_libs in ((2, 6), (2, 5), (1, 4), (1, 3), (0, 3), (0, 2), (0, 1)):
        text = "# Stack\n" + "\n".join(note_lines(found, max_libs, max_paths) + [rule]) + "\n"
        if len(text) <= budget:
            break
    return text


def instruction_file(found):
    body = note(found)
    return "" if not body else '---\napplyTo: "**"\n---\n%s\n%s%s\n' % (START, body, END)


def write_note(project, found):
    """True when written, False when already up to date, None when nothing was detected (an existing file is left alone)."""
    text = instruction_file(found)
    if not text:
        return None
    path = pathlib.Path(project) / NOTE_PATH
    current = pathlib.Path(project)
    for part in pathlib.PurePosixPath(NOTE_PATH).parts:  # a cloned project can point any of them anywhere
        current = current / part
        if current.is_symlink():
            raise SystemExit("%s is a symlink; remove it and run again" % current)
    if path.exists() and stack_detect.read(path).replace("\r\n", "\n") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return True


# --- command line ----------------------------------------------------------------------------------------------------

def describe(found):
    lines = []
    for item in found:
        label = " · ".join(x for x in [item.get("runtime_name"), item["runtime"], item["manager"]] + item["platform"] if x)
        lines.append(("%s  %s  %s" % (item["language"], item["path"], label)).rstrip())
        libs = ", ".join(("%s %s" % (d["name"], shown_version(d))).strip() for d in key_libraries(item, 8))
        more = len(item["deps"]) - len(key_libraries(item, 8))
        lines.append("    %s%s" % (libs or "no dependencies", (" (+%d more)" % more) if libs and more > 0 else ""))
        lines.append("    files: %s" % ", ".join(item["files"]))
    return "\n".join(lines) or "no known manifest found (looked for Python, JS/TS, .NET, Java/Kotlin, Go, Rust, Swift)"


def show_latest(rows):
    lines = ["%-11s %-52s %-14s -> %-12s %s" % (r["behind"], r["name"][:52], str(r["pinned"] or r["declared"] or "?")[:14],
                                                r["latest"] or "-", r["stack"]) for r in rows]
    for ecosystem in sorted({r["ecosystem"] for r in rows if r["via"] == "package manager"}):
        sample = next(r for r in rows if r["ecosystem"] == ecosystem and r["via"] == "package manager")
        lines.append("%s: the registry did not answer (%s), so those versions came from `%s`, which uses the registry set up on this machine."
                     % (ecosystem, sample["error"], MANAGER[ecosystem]))
    failed = [r for r in rows if r["behind"] == "error"]
    if failed:
        lines.append("%d of %d lookups failed, for example %s: %s. Neither the registry nor a package manager answered; ask the package "
                     "manager yourself (for example `npm view <name> version`) or check the proxy settings." % (len(failed), len(rows), failed[0]["name"], failed[0]["error"]))
    return "\n".join(lines) or "no dependencies found"


def show_audit(report):
    out = []
    for hit in report["vulnerable"]:
        out.append("%s %s (%s)" % (hit["name"], hit["version"], hit["ecosystem"]))
        for a in hit["advisories"][:3]:
            out.append("    %s  %-8s fixed in %s  %s" % (a["id"], a["severity"], ", ".join(a["fixed"][:2]) or "no fix listed", a["summary"]))
        if len(hit["advisories"]) > 3:
            out.append("    (+%d more)" % (len(hit["advisories"]) - 3))
    if report["not_checked"]:
        names = report["not_checked"]
        out.append("not checked (no exact version or no advisory source; commit a lockfile): %s%s" % (", ".join(names[:12]), " ..." if len(names) > 12 else ""))
    return "\n".join(out) or "no known vulnerabilities in the pinned versions"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("detect", "latest", "audit", "note"):
        s = sub.add_parser(name)
        s.add_argument("--project", default=".")
        if name != "note":
            s.add_argument("--json", action="store_true")
    sub.choices["note"].add_argument("--write", action="store_true", help="write " + NOTE_PATH)
    sub.choices["latest"].add_argument("--limit", type=int, default=80, help="look up at most this many direct dependencies (default 80)")
    args = ap.parse_args(argv)
    found = detect(args.project)
    try:
        if args.cmd == "detect":
            print(json.dumps(found, indent=1) if args.json else describe(found))
        elif args.cmd == "latest":
            rows = latest(found, limit=args.limit, root=args.project)
            print(json.dumps(rows, indent=1) if args.json else show_latest(rows))
        elif args.cmd == "audit":
            report = audit(found)
            print(json.dumps(report, indent=1) if args.json else show_audit(report))
            return 1 if report["vulnerable"] else 0
        elif args.write:
            changed = write_note(args.project, found)
            print("nothing detected, nothing written" if changed is None else
                  ("wrote " if changed else "already up to date: ") + NOTE_PATH)
        else:
            print(note(found) or "nothing detected")
    except Exception as exc:  # a network error reads as one line, not a traceback
        print("stack %s failed: %s" % (args.cmd, exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
