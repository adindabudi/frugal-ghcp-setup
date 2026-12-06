#!/usr/bin/env python3
"""prompt_lint - dated prompting habits in the text Copilot sends to the model, found with no model call.

    python3 tools/prompt_lint.py [PATH ...] [--user] [--strict]

PATH is a project folder (default: the current folder) or a file. In a folder it reads what Copilot loads: always on,
.github/copilot-instructions.md, AGENTS.md, CLAUDE.md, GEMINI.md and .github/instructions/**/*.instructions.md; on
demand, .github/agents/*.agent.md, .github/prompts/*.prompt.md and .github/skills/*/SKILL.md. --user adds your own:
copilot-instructions.md, agents/ and skills/ in ~/.copilot (or COPILOT_HOME), and ~/.agents/skills/. A file named on
the command line counts as always on when its name is one of those. Each finding is one line,
`file:line: rule: what was found and why`. The exit code is 1 while there is something to fix, and with --strict also
while there is a note.

To fix:
  emphasis  MUST, NEVER, ALWAYS, CRITICAL, IMPORTANT and the like in capitals, or "!!". Newer models follow the prompt
            closely and over-apply shouted rules: say it once, at normal volume, with the reason.
  thinking  "think step by step", a scratchpad, "think harder", "don't overthink". How much the model reasons is the
            reasoning-effort setting, and its own plan usually beats a written one.
  ritual    "double-check", "check your work", "verify everything". Here a generic self-check fixed 1 of 24 failing
            builds and a message naming the failing tests 11: name the command or the test to run.
  booster   "be thorough", "be exhaustive", "don't be lazy". Current models do this unprompted.
  persona   "a world-class engineer", "you are the best", "my job depends on this", tips. Praise and pressure add
            tokens, not skill; a plain role ("you are a Go reviewer") is fine.
  repeat    the same run of REPEAT_WORDS words twice in the files that are always on: every request pays for both.
Notes (a question to ask; they fail only with --strict):
  repeat    the same run twice in a file loaded on demand, or a run of an always-on file again in it
  clash     a brevity rule ("be concise") and a completeness rule ("be comprehensive") in files that load together
  model     a model named in the text, outside the frontmatter: the names change with each release
  examples  more than one example or code block in an always-on file, which every request carries

Left out, as in Anthropic's prompt audit: text in quotes or backticks (a mention, not an instruction), code blocks and
the frontmatter (a skill's description is routing text). Keep a rule that prevents a
failure the current model still makes, whatever it matches. Sources: Anthropic's prompting best practices and the
prompt-audit procedure of its claude-api skill (github.com/anthropics/skills), and the author's runs on failing builds.
"""
import argparse
import collections
import os
import pathlib
import re
import sys

REPEAT_WORDS = 8  # a run this long said twice is a repeated rule, not a common phrase
MIN_PROSE = 6     # words of such a run that are not code spans
ALWAYS_ON_NAMES = ("copilot-instructions.md", "AGENTS.md", "CLAUDE.md", "GEMINI.md")
PROJECT_FILES = (".github/copilot-instructions.md", "AGENTS.md", "CLAUDE.md", "GEMINI.md",
                 ".github/instructions/**/*.instructions.md", ".github/agents/*.agent.md",
                 ".github/prompts/*.prompt.md", ".github/skills/*/SKILL.md")

Finding = collections.namedtuple("Finding", "path line rule level message")
Doc = collections.namedtuple("Doc", "name lines words examples")

FENCE = re.compile(r"^\s*(?:```|~~~)")
CODE_SPAN = re.compile(r"(`+)[^`\n]*?\1")
QUOTED = re.compile(r"\"[^\"\n]*\"|\u201c[^\u201d\n]*\u201d|\u2018[^\u2019\n]*\u2019|(?<![\w'\u2019])'[^'\n]+'(?![\w'\u2019])")
EXAMPLE_TAG = re.compile(r"<example\b", re.I)
WORD = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)?")
CODE = "`...`"

CAPS = re.compile(r"(?<![\w'-])(?:MUST NOT|MUST|NEVER|ALWAYS|CRITICAL|IMPORTANT|MANDATORY|REQUIRED|ABSOLUTELY|DO NOT|"
                  r"DON'T)(?![\w'-])|!{2,}")
CAPS_TALK = re.compile(r"\b(?:in (?:all )?caps|all[- ]caps|in capitals|upper ?case|capital letters)\b",
                       re.I)  # a line about capitals mentions them
EMPHASIS_WHY = "newer models follow the prompt closely and over-apply shouted rules; say it once, at normal volume, " \
               "with the reason"
PHRASES = (
    ("thinking", re.compile(
        r"\b(?:think|reason)(?:ing)?(?: it)?(?: through)? step[- ]by[- ]step\b|\bstep[- ]by[- ]step (?:reasoning|thinking)\b"
        r"|\blet'?s think\b|\btake a deep breath\b|<(?:scratchpad|thinking|brainstorm)>"
        r"|\b(?:use|write in|think in|work in) a scratch ?pad\b|\bthink (?:harder|longer|less|more)\b"
        r"|\bdon'?t overthink\b|\bdo not (?:over)?think\b|\bshow (?:your|the) (?:reasoning|thinking)\b", re.I),
     "how much the model reasons is the reasoning-effort setting, and its own plan usually beats a written one"),
    ("ritual", re.compile(
        r"\b(?:double|triple)[- ]?check\w*"
        r"|(?<!reviewer )(?<!reviewers )(?<!user )(?<!users )(?<!human )(?<!someone )(?<!people )(?<!they )(?<!others )"
        r"\b(?:check|review|verify|re-?check) (?:all of )?your (?:own )?(?:work|answers?|output)\b"
        r"(?!,? (?:by|with|using|against|through|via)\b)"
        r"|\b(?:verify|re-?check|check) (?:everything|it all|all of it)(?: (?:twice|again))?\b"
        r"|\bmake sure (?:that )?everything (?:is|works)\b", re.I),
     "a generic self-check fixed 1 of 24 failing builds here and a message naming the failing tests 11; name "
     "the command or the test to run"),
    ("booster", re.compile(
        r"\bbe (?:as |maximally |extremely |very |really |super |fully )?(?:thorough|exhaustive|meticulous)\b"
        r"|\b(?:maximally|extremely) (?:thorough|careful|detailed)\b|\bleave no stone unturned\b"
        r"|\b(?:do not|don'?t) be lazy\b|\b(?:do not|don'?t) (?:stop|give up) early\b|\bgo above and beyond\b", re.I),
     "current models are thorough unprompted; say what to cover instead"),
    ("persona", re.compile(
        r"\b(?:you are|you're|act as) (?:an? |the )?(?:(?:highly|very|extremely) )?(?:world[- ]class|elite|top[- ]tier"
        r"|10x|brilliant|genius|legendary|renowned|best)\b|\bworld[- ]class (?:engineer|developer|programmer|coder"
        r"|expert|architect|reviewer|writer|assistant)\b|\bmy (?:job|career|life|grade) (?:depends|is on the line)\b"
        r"|\b(?:i'?ll|i will) tip\b|\$\d+ tip\b|\b(?:very|extremely|really) important (?:to|for) (?:me|my)\b", re.I),
     "praise and pressure add tokens, not skill; give the context the work needs (a plain one-line role is fine)"),
)
MODEL = re.compile(r"\b(?:gpt-?\d+(?:\.\d+)?(?:[- ](?:luna|sol|terra|mini|nano|codex|turbo|pro))?"
                   r"|claude[- ](?:opus|sonnet|haiku|fable|mythos|instant)(?:[- ]\d+(?:\.\d+)?)?|claude[- ]\d+(?:\.\d+)?"
                   r"|gemini[- ]\d+(?:\.\d+)?(?:[- ](?:pro|flash|ultra|argon))?|grok[- ]\d+(?:\.\d+)?"
                   r"|mai-code-[\w.-]+)\b", re.I)
MODEL_WHY = "model names change with each release; say what the step needs instead"
BRIEF = re.compile(r"\bbe (?:very |extremely |as )?(?:concise|brief|terse|succinct)\b|\bkeep (?:it|(?:the |your )?"
                   r"(?:reply|replies|answers?|responses?|output|report)) (?:short|brief|concise)\b", re.I)
FULL = re.compile(r"\bbe (?:very |extremely |as )?(?:comprehensive|exhaustive|detailed)\b"
                  r"|\bin (?:full|great|exhaustive|complete) detail\b|\b(?:cover|explain|include|list) everything\b", re.I)
REPEAT_FIX = "both copies go with every request; keep one"
REPEAT_NOTE = "fine while both copies agree; said once it costs less"
EXAMPLES = "%d examples or code blocks in an always-on file, which every request carries; keep the one that pins a " \
           "format and move the rest into the skill that needs them"


def read(path):
    try:
        return pathlib.Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def body(lines):
    """The lines the rules read, with the frontmatter and code blocks blanked so line numbers stay; and how many code
    blocks and <example> tags the file has."""
    out, start, fenced, examples = list(lines), 0, False, 0
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                out[:i + 1] = [""] * (i + 1)
                start = i + 1
                break
    for i in range(start, len(lines)):
        if FENCE.match(lines[i]):
            examples += 0 if fenced else 1
            fenced = not fenced
            out[i] = ""
        elif fenced:
            out[i] = ""
        else:
            examples += len(EXAMPLE_TAG.findall(lines[i]))
    return out, examples


def prose(line):
    """A line without its code spans and quoted text: what it says, not what it mentions."""
    return QUOTED.sub(" ", CODE_SPAN.sub(" ", line))


def words(lines):
    """[(word, line number)] in lower case, a code span counted as one word."""
    out = []
    for n, line in enumerate(lines, 1):
        pos = 0
        for m in CODE_SPAN.finditer(line):
            out += [(w, n) for w in WORD.findall(line[pos:m.start()].lower())]
            out.append((CODE, n))
            pos = m.end()
        out += [(w, n) for w in WORD.findall(line[pos:].lower())]
    return out


def display(path, root=None):
    """The path relative to root, else to the home folder (as ~/...), else as given."""
    path = pathlib.Path(path)
    bases = ([(pathlib.Path(root), "")] if root else []) + [(pathlib.Path.home(), "~/")]
    for base, prefix in bases:
        try:
            return prefix + path.resolve().relative_to(base.resolve()).as_posix()
        except (ValueError, OSError):
            pass
    return path.as_posix()


def load(path, root=None):
    lines, examples = body(read(path))
    return Doc(display(path, root), lines, words(lines), examples)


def clip(text, width=70):
    return text if len(text) <= width else text[:width - 3] + "..."


def phrase_findings(doc):
    found = []
    for n, line in enumerate(doc.lines, 1):
        text = prose(line)
        shouted = []
        for m in ([] if CAPS_TALK.search(text) else CAPS.finditer(text)):
            if m.group(0) not in shouted:
                shouted.append(m.group(0))
        if shouted:
            found.append(Finding(doc.name, n, "emphasis", "fix", "%s: %s" % (
                ", ".join('"%s"' % s for s in shouted), EMPHASIS_WHY)))
        for rule, pattern, why in PHRASES:
            m = pattern.search(text)
            if m:
                found.append(Finding(doc.name, n, rule, "fix", '"%s": %s' % (m.group(0), why)))
        m = MODEL.search(text)
        if m:
            found.append(Finding(doc.name, n, "model", "note", '"%s": %s' % (m.group(0), MODEL_WHY)))
    return found


def runs(a, b, size=REPEAT_WORDS):
    """Runs of at least `size` words of `b` that `a` also holds: [(line in a, line in b, the words)]. When a is b, only
    a run after the first that does not overlap it."""
    same = a is b
    first = {}
    for i in range(len(a) - size + 1):
        first.setdefault(tuple(w for w, _ in a[i:i + size]), i)
    found, prev = [], None
    for j in range(len(b) - size + 1):
        key = tuple(w for w, _ in b[j:j + size])
        if prev is not None:
            i = prev[0] + 1
            if i + size <= len(a) and not (same and i + size > j) and tuple(w for w, _ in a[i:i + size]) == key:
                found[-1][2] += 1
                prev = (i, j)
                continue
        i = first.get(key)
        if i is None or (same and i + size > j):
            prev = None
            continue
        found.append([i, j, size])
        prev = (i, j)
    out = []
    for i, j, n in found:
        span = [w for w, _ in b[j:j + n]]
        if sum(1 for w in span if w != CODE) >= MIN_PROSE:
            out.append((a[i][1], b[j][1], " ".join(span)))
    return out


def repeat_findings(doc, other, level):
    """Where `doc` repeats a run of `other`, or of itself."""
    found = []
    for line_a, line_b, text in runs(other.words, doc.words):
        where = "line %d" % line_a if doc is other else "%s:%d" % (other.name, line_a)
        found.append(Finding(doc.name, line_b, "repeat", level, 'repeats %s ("%s"): %s' % (
            where, clip(text), REPEAT_FIX if level == "fix" else REPEAT_NOTE)))
    return found


def clashes(docs):
    """The first brevity rule and the first completeness rule in files that load together."""
    brief = full = None
    for doc in docs:
        for n, line in enumerate(doc.lines, 1):
            text = prose(line)
            m = brief is None and BRIEF.search(text)
            if m:
                brief = (doc.name, n, m.group(0))
            m = full is None and FULL.search(text)
            if m:
                full = (doc.name, n, m.group(0))
    if not (brief and full):
        return []
    where = "line %d" % brief[1] if brief[0] == full[0] else "%s:%d" % (brief[0], brief[1])
    return [Finding(full[0], full[1], "clash", "note", '"%s" and "%s" (%s) load together; say where each applies' % (
        full[2], brief[2], where))]


def audit(always_on, on_demand=(), root=None):
    """Findings for files that are always on together and files loaded on demand next to them, in file and line
    order. Paths are shown relative to root."""
    always = [load(p, root) for p in always_on]
    demand = [load(p, root) for p in on_demand]
    found = []
    for k, doc in enumerate(always):
        found += phrase_findings(doc)
        if doc.examples > 1:
            found.append(Finding(doc.name, 1, "examples", "note", EXAMPLES % doc.examples))
        for other in always[:k + 1]:
            found += repeat_findings(doc, other, "fix")
    for doc in demand:
        found += phrase_findings(doc)
        found += repeat_findings(doc, doc, "note")
        for other in always:
            found += repeat_findings(doc, other, "note")
    for group in [always + [doc] for doc in demand] or [always]:
        found += clashes(group)
    order = {doc.name: i for i, doc in reversed(list(enumerate(always + demand)))}
    return sorted(set(found), key=lambda f: (order.get(f.path, 0), f.line, f.rule, f.message))


def fmt(finding):
    return "%s:%d: %s%s: %s" % (finding.path, finding.line, finding.rule,
                                "" if finding.level == "fix" else " (note)", finding.message)


def is_always_on(path):
    name = pathlib.Path(path).name
    return name in ALWAYS_ON_NAMES or name.endswith(".instructions.md")


def user_files(env=None, home=None):
    """Your own instructions, agents and skills, which Copilot loads in every project."""
    env = os.environ if env is None else env
    home = pathlib.Path(home) if home else pathlib.Path.home()
    copilot = pathlib.Path(env.get("COPILOT_HOME") or home / ".copilot")
    files = ([copilot / "copilot-instructions.md"] + sorted(copilot.glob("agents/*.agent.md"))
             + sorted(copilot.glob("skills/*/SKILL.md")) + sorted((home / ".agents" / "skills").glob("*/SKILL.md")))
    return [f for f in files if f.is_file()]


def collect(paths, user=False, env=None, home=None):
    """(always on, on demand): the prompt files of each project folder, each file named, and with user=True yours."""
    always, demand, seen = [], [], set()

    def add(path):
        key = str(path.resolve())
        if key not in seen:
            seen.add(key)
            (always if is_always_on(path) else demand).append(path)

    for path in map(pathlib.Path, paths):
        if path.is_dir():
            for pattern in PROJECT_FILES:
                for found in sorted(path.glob(pattern)):
                    if found.is_file():
                        add(found)
        elif path.is_file():
            add(path)
    if user:
        for found in user_files(env, home):
            add(found)
    return always, demand


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:  # a finding in any language must not crash a cp1252 console or pipe
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", default=["."], metavar="PATH",
                    help="a project folder or a prompt file (default: the current folder)")
    ap.add_argument("--user", action="store_true", help="also your own files in ~/.copilot and ~/.agents/skills")
    ap.add_argument("--strict", action="store_true", help="exit 1 on notes too")
    a = ap.parse_args(argv)
    always, demand = collect(a.paths, a.user)
    if not always and not demand:
        print("no prompt files in %s" % ", ".join(a.paths))
        return 0
    folders = [p for p in a.paths if pathlib.Path(p).is_dir()]
    found = audit(always, demand, folders[0] if len(folders) == 1 else None)
    for finding in found:
        print(fmt(finding))
    fixes = sum(1 for f in found if f.level == "fix")
    notes, files = len(found) - fixes, len(always) + len(demand)
    print("%d to fix, %d note%s, in %d file%s" % (fixes, notes, "" if notes == 1 else "s",
                                                files, "" if files == 1 else "s"))
    return 1 if fixes or (a.strict and found) else 0


if __name__ == "__main__":
    sys.exit(main())
