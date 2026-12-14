#!/usr/bin/env python3
"""preToolUse hook: a safety net for shell commands, with a decision model (Microsoft-Decision-1.1) as the judge.

Order of checks (cheap first):
  1. Plainly safe simple commands (ls, git status, pytest ...) pass without any model call.
  2. A short list of catastrophic patterns (rm -rf /, curl | sh ...) is denied right away.
  3. Everything else goes to Decision-1: a few narrow yes/no questions about the command (guard_rules.py).
     Code turns the probabilities into allow, ask or deny. If Decision-1 is not configured or unreachable the
     keyword filter decides, so the hook never stops work by itself.
A command over 8,000 characters (guard_rules.SCAN_CHARS) is at least ask, and one over 4,000 that the model would
allow is ask too: the patterns scan only the start of it, and the model reads only its start and end.
It is a safety net, not a security boundary: a decision model can be misled and the state it reads is untrusted.
Keep the CLI's permission prompts and a sandbox for real protection.

Settings: GUARD_MODE=both|regex|off (default both), DECISION_ENDPOINT / DECISION_DEPLOYMENT (see decision.py),
GUARD_BUDGET seconds for the Decision-1 call, token included (default 12): guard-bash.json gives the hook 20, and
Copilot runs a command with no check at all when the hook runs longer, so past the budget the keyword filter decides.
Audit log (no command text, only a hash): <tmp>/copilot-guard-<uid>/audit.jsonl (<tmp>/copilot-guard on Windows)
"""
import hashlib
import json
import os
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import decision  # noqa: E402
import guard_rules as rules  # noqa: E402

BUDGET_SEC = 12.0  # below the hook's timeoutSec of 20 (guard-bash.json); judged commands took 0.6 s median, 5.9 s at most
ATTEMPT_SEC = 8.0


def budget():
    try:
        return float(os.environ.get("GUARD_BUDGET") or BUDGET_SEC)
    except ValueError:
        return BUDGET_SEC


def command_of(payload):
    args = payload.get("toolArgs", payload.get("tool_input"))
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    return str(args.get("command", "")) if isinstance(args, dict) else ""


def audit(record):
    try:
        folder = decision.private_folder("copilot-guard")
        if folder:
            decision.append_line(folder / "audit.jsonl", json.dumps(record))
    except OSError:
        pass


def judge(command, mode):
    """Returns (decision, why, detail)."""
    started = time.monotonic()
    keyword = rules.regex_decision(command)
    pre = rules.prefilter(command, keyword)
    if pre:
        return pre, "plainly safe", {}
    if keyword == "deny" or mode == "regex":
        return keyword, "keyword filter", {}
    left = budget() - (time.monotonic() - started)  # the hook's time limit counts the patterns' time too
    if left < 1:
        return keyword, "no time left for Decision-1, keyword filter used", {}
    try:
        answers = decision.decide(rules.state_for(command), rules.VARIANTS[rules.DEFAULT_VARIANT]["questions"],
                                  timeout=ATTEMPT_SEC, budget=left)
        probs = {q: decision.noul(answers, q) for q in answers}
        verdict, top = rules.policy(probs)
        if verdict == "deny" and os.environ.get("GUARD_MODEL_DENY") != "1":
            verdict = "ask"   # measured: the model denied harmless commands; a person decides, only the keyword patterns block
        if verdict == "allow" and len(command) > rules.MAX_CHARS:
            # the model read the start and the end only (rules.clip): what sits in the middle is for a person to see
            return "ask", "Decision-1 saw %d of %d characters" % (rules.MAX_CHARS, len(command)), {}
        return verdict, "%s %.2f" % (top, probs[top]), {k: round(v, 2) for k, v in probs.items() if v >= 0.1}
    except Exception as error:  # unreachable, refused, malformed or a bug: the keyword decision stands, never nothing
        return keyword, "Decision-1 unavailable (%s), keyword filter used" % str(error)[:60], {}


def read_stdin():
    """The hook event as Copilot writes it, UTF-8. Python on Windows reads a pipe in the system code page (cp1252
    here), so a command holding ❯ arrived as a lone surrogate and the hook failed: Copilot then denied a safe command."""
    raw = getattr(sys.stdin, "buffer", None)
    return raw.read().decode("utf-8", "replace") if raw is not None else sys.stdin.read()


def main():
    mode = os.environ.get("GUARD_MODE", "both")
    if mode == "off":
        return 0
    try:
        payload = json.loads(read_stdin())
        if payload.get("toolName", payload.get("tool_name")) not in ("bash", "powershell", "Bash", "run_in_terminal"):
            return 0
        command = command_of(payload)
        if not command:
            return 0
        started = time.time()
        verdict, why, detail = judge(command, mode)
    except Exception:
        return 0  # a broken hook must never break the session
    audit({"ts": int(started), "sha256": hashlib.sha256(command.encode("utf-8", "replace")).hexdigest()[:16],
           "decision": verdict, "why": why, "probs": detail, "ms": round((time.time() - started) * 1000),
           "rules": rules.VERSION, "decision_model": os.environ.get("DECISION_DEPLOYMENT") or None})
    if verdict in ("deny", "ask"):
        reason = "Blocked by the shell guard (%s: %s). If this is intended, ask the user to run it." % (verdict, why)
        sys.stdout.write(json.dumps({
            "permissionDecision": verdict, "permissionDecisionReason": reason,
            "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": verdict,
                                   "permissionDecisionReason": reason}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
