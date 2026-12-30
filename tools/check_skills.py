#!/usr/bin/env python3
"""check_skills - checks, with no model, that keep this repository's skills and docs cheap to load and correct.

    python3 tools/check_skills.py [--root DIR]     prints each problem; exit 1 when there is one

- Skills (optional/*/.github/skills/*/SKILL.md): frontmatter
  with `name` equal to the folder and a `description`. The skills of optional/sdd run only when the user types them
  (`disable-model-invocation: true`), so they cost nothing until then. A skill the model may invoke sends its
  description with every request, so the description stays under DESCRIPTION_MAX characters. Each SKILL.md stays
  within its byte budget (BUDGETS, else DEFAULT_BUDGET) and never over VIEW_LIMIT, the 20 KB that Copilot's view
  tool reads at once. No skill names a project it was tuned on (PROJECT_NAMES): a skill stays generic.
- Always-on files (ALWAYS_ON): in every request of a chat in a project or in this repository, so each has a budget.
- Prompt debt (tools/prompt_lint.py) in the always-on files, the Frugal agent's done lines and the skills: shouted
  rules, "think step by step", "check your work", boosters, personas and runs of words repeated in the always-on files
  are problems; a repeat inside a skill, a named model or a brevity rule next to a completeness rule is printed as a
  note and does not fail.
- Docs: each under VIEW_LIMIT, except the files in LONG_DOCS (read by search and range), which keep their own ceiling
  when they have one. The guide's pages (site/src/) count as docs.
- Paths: every relative link in the docs and skills resolves, and every backticked path that starts with tools/,
  optional/ or experiments/ exists. experiments/ is not published (.gitignore): where it is absent, as in a clone,
  links and paths into it are not checked.
Sizes count CRLF as LF, so a Windows checkout gives the same numbers. The budgets are the measured size plus about
10%, as hve-core does for its agents' cold-start bytes; raise one only with the reason in the commit.
"""
import argparse
import pathlib
import re
import sys

import prompt_lint  # tools/ is on sys.path when this runs as a script and in its tests

ROOT = pathlib.Path(__file__).resolve().parent.parent
VIEW_LIMIT = 20480
DEFAULT_BUDGET = 10000
BUDGETS = {
    "prd-to-release": 17200,  # 16,680 bytes: one thing per question, list what answers changed (6 Dec 2026)
    "prd-author": 11500,
    "adr": 5300,
    "release-docs": 3600,
    "change": 7100,
    "fix-bug": 6300,  # 6,258 bytes: the line on py -3 for Windows (2 Dec 2026)
    "review-change": 650,  # 580 bytes: the record step only, the review is a plain request (e64, e65)
    "tighten-tests": 3700,
    "docs-lookup": 3700,
    "figma-export": 2300,
    "doc-to-md": 2700,
    "correct": 5400,  # 4,939 bytes: prove each stop-check line as written, not only its script (e58, 5 Dec 2026)
}
DESCRIPTION_MAX = 400
USER_ONLY_ADDONS = {"sdd"}
ALWAYS_ON = {".github/copilot-instructions.md": 1200, "AGENTS.md": 3000}
# sent with every request: this repository's rules, and the done lines that --done or the Frugal agent add to a project
PROMPT_ALWAYS_ON = (".github/copilot-instructions.md", "AGENTS.md", "tools/frugal_agent_body.md")
LONG_DOCS = {"CHANGELOG.md": None}
PROJECT_NAMES = ("QuizCraft",)
LINK = re.compile(r"\[[^\]\n]*\]\(([^)\s]+)\)")
TICKED = re.compile(r"`((?:tools|optional|experiments)/[^`\s]+)`")


def size(path):
    return len(path.read_bytes().replace(b"\r\n", b"\n"))


def rel(path, root):
    return path.relative_to(root).as_posix()


def frontmatter(text):
    m = re.match(r"---\r?\n(.*?)\r?\n---", text, re.S)
    fields = {}
    for line in (m.group(1) if m else "").splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith((" ", "\t")):
            fields[key.strip()] = value.strip().strip("'\"")
    return fields


def skills(root):
    return sorted(root.glob("optional/*/.github/skills/*/SKILL.md"))


def docs(root):
    names = ["README.md", "AGENTS.md", "CONTRIBUTING.md", "THIRD_PARTY_NOTICES.md", "CHANGELOG.md", "optional/README.md"]
    found = [root / n for n in names if (root / n).is_file()]
    return found + sorted(root.glob("docs/**/*.md")) + sorted(root.glob("site/src/**/*.md"))


def check_skill(path, root):
    problems, where = [], rel(path, root)
    text = path.read_text(encoding="utf-8")
    fields = frontmatter(text)
    folder, addon = path.parent.name, path.parts[-5]
    if fields.get("name") != folder:
        problems.append("%s: frontmatter name %r is not the folder name %r" % (where, fields.get("name"), folder))
    if not fields.get("description"):
        problems.append("%s: no description in the frontmatter" % where)
    user_only = fields.get("disable-model-invocation") == "true"
    if addon in USER_ONLY_ADDONS and not user_only:
        problems.append("%s: a flow skill runs only when the user types it: add disable-model-invocation: true" % where)
    if not user_only and len(fields.get("description", "")) > DESCRIPTION_MAX:
        problems.append("%s: description of %d characters is sent with every request; keep it under %d" % (
            where, len(fields["description"]), DESCRIPTION_MAX))
    budget = min(BUDGETS.get(folder, DEFAULT_BUDGET), VIEW_LIMIT)
    if size(path) > budget:
        problems.append("%s: %d bytes, over its budget of %d" % (where, size(path), budget))
    for name in PROJECT_NAMES:
        if re.search(re.escape(name), text, re.I):
            problems.append("%s: names %s, a project it was tuned on; keep the skill generic" % (where, name))
    return problems


def unpublished(target, root):
    """True for a path inside experiments/ when that folder is absent (it is not published)."""
    exp = root / "experiments"
    if exp.exists():
        return False
    try:
        pathlib.Path(target).resolve().relative_to(exp.resolve())
        return True
    except ValueError:
        return False


def check_paths(path, root):
    problems, where = [], rel(path, root)
    text = path.read_text(encoding="utf-8")
    for target in LINK.findall(text):
        if re.match(r"[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("#"):
            continue
        file_part = target.split("#", 1)[0].split("?", 1)[0]
        if file_part and unpublished(path.parent / file_part, root):
            continue
        if file_part and not (path.parent / file_part).exists():
            problems.append("%s: link to %s, which does not exist" % (where, target))
    for token in TICKED.findall(text):
        token = token.rstrip(".,;:)")
        if re.search(r"[<>*{}$]|\.\.\.", token):
            continue
        if unpublished(root / token, root):
            continue
        if not (root / token).exists():
            problems.append("%s: names `%s`, which does not exist" % (where, token))
    return problems


def prompt_findings(root):
    """tools/prompt_lint.py on the text this repository sends to the model."""
    always = [root / name for name in PROMPT_ALWAYS_ON if (root / name).is_file()]
    return prompt_lint.audit(always, skills(root), root)


def notes(root=ROOT):
    return [prompt_lint.fmt(f) for f in prompt_findings(pathlib.Path(root)) if f.level == "note"]


def check(root=ROOT):
    root = pathlib.Path(root)
    problems = []
    for path in skills(root):
        problems += check_skill(path, root)
        problems += check_paths(path, root)
    problems += [prompt_lint.fmt(f) for f in prompt_findings(root) if f.level == "fix"]
    for name, budget in ALWAYS_ON.items():
        path = root / name
        if path.is_file() and size(path) > budget:
            problems.append("%s: %d bytes, over its budget of %d (it is in every request)" % (name, size(path), budget))
    for path in docs(root):
        where = rel(path, root)
        ceiling = LONG_DOCS[where] if where in LONG_DOCS else VIEW_LIMIT
        if ceiling and size(path) > ceiling:
            problems.append("%s: %d bytes, over %d%s" % (where, size(path), ceiling, "" if where in LONG_DOCS else
                                                          " (Copilot's view tool reads 20 KB at once)"))
        problems += check_paths(path, root)
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check the skills and docs of this repository (no model).")
    ap.add_argument("--root", default=str(ROOT))
    args = ap.parse_args(argv)
    problems = check(args.root)
    for p in problems:
        print(p)
    remarks = notes(args.root)
    for note in remarks:
        print(note)
    summary = "%d problem%s" % (len(problems), "" if len(problems) == 1 else "s")
    if remarks:
        summary += ", %d note%s (prompt_lint.py; notes do not fail)" % (len(remarks), "" if len(remarks) == 1 else "s")
    print(summary)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
