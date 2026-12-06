#!/usr/bin/env python3
"""ghcp_usage - credits and tokens per GitHub Copilot session. Python 3.8+, standard library only.

Reads, read-only:
  * VS Code Copilot Chat agent debug logs   -> credits ESTIMATED from tokens x model prices
      <workspaceStorage>/<hash>/GitHub.copilot-chat/debug-logs/<session>/main.jsonl
      (+ runSubagent-*.jsonl, models.json, system_prompt_N.json, tools_N.json in the same folder)
      Turn it on first: "github.copilot.chat.agentDebugLog.fileLogging.enabled": true
  * Copilot CLI session events              -> credits EXACT (session.shutdown.totalNanoAiu)
      ~/.copilot/session-state/<session>/events.jsonl

Credit formula. Checked by hand on a Copilot CLI session (claude-opus-5.5, 21 Oct 2026):
    44.772 cache read + 65.327 cache write + 0.0168 input + 44.14 output = 154.2558 credits,
    equal to totalNanoAiu 154,255,800,000 / 1e9.
    credits = (cache_read*cr + cache_write*cw + uncached_input*in + output*out) / 1e6
    1 credit = USD 0.01. Prices are credits per 1M tokens (models.json -> billing.token_prices).
    Above the default tier's max_prompt_tokens the long_context prices apply.
VS Code logs give only the total prompt (inputTokens), the cache read (cachedTokens) and output, so
the uncached remainder is priced at the cache-write price when the model has one (Anthropic,
GPT-5.6 and newer), else at the input price. That is how the CLI session above split: 130,654
written to cache and only 42 tokens plain input.

Examples:
    python3 tools/ghcp_usage.py sessions --since 2026-10-01 --top 15
    python3 tools/ghcp_usage.py session 21a0d011            # per-request growth of one session
    python3 tools/ghcp_usage.py cache 7e721986              # where the prompt cache broke, and why
    python3 tools/ghcp_usage.py overhead 21a0d011           # fixed tokens per request
    python3 tools/ghcp_usage.py prices                      # credits per 1M tokens, from your models.json
    python3 tools/ghcp_usage.py sessions --json --no-titles > usage.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import re
import sys
from collections import Counter, OrderedDict, defaultdict

CREDIT_USD = 0.01


# ---------------------------------------------------------------- discovery
def vscode_roots():
    home = os.path.expanduser("~")
    cands = [
        os.path.join(home, ".vscode-server", "data", "User", "workspaceStorage"),
        os.path.join(home, ".vscode-server-insiders", "data", "User", "workspaceStorage"),
        os.path.join(home, ".config", "Code", "User", "workspaceStorage"),
        os.path.join(home, ".config", "Code - Insiders", "User", "workspaceStorage"),
        os.path.join(home, "Library", "Application Support", "Code", "User", "workspaceStorage"),
    ]
    appdata = os.environ.get("APPDATA")
    if appdata:
        cands += [os.path.join(appdata, "Code", "User", "workspaceStorage"),
                  os.path.join(appdata, "Code - Insiders", "User", "workspaceStorage")]
    return [c for c in cands if os.path.isdir(c)]


def cli_root():
    return os.path.join(os.path.expanduser("~"), ".copilot", "session-state")


def workspace_name(ws_dir):
    try:
        with open(os.path.join(ws_dir, "workspace.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        uri = data.get("folder") or data.get("workspace") or ""
        return os.path.basename(uri.rstrip("/")) or uri
    except (OSError, ValueError):
        return ""


# ---------------------------------------------------------------- prices
def load_models_json(path):
    out = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for item in json.load(fh):
                tp = (item.get("billing") or {}).get("token_prices")
                if tp and tp.get("default"):
                    out[item["id"]] = tp
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return out


def fallback_prices(roots):
    """Newest models.json across all logs wins; used for sessions that lack their own."""
    files = []
    for root in roots:
        files += glob.glob(os.path.join(root, "*", "GitHub.copilot-chat", "debug-logs", "*", "models.json"))
    merged = {}
    for f in sorted(files, key=os.path.getmtime):
        merged.update(load_models_json(f))
    return merged


def price_for(prices, model, input_tokens):
    tp = prices.get(model)
    if not tp:
        return None, "unknown"
    default = tp["default"]
    lc = tp.get("long_context")
    limit = default.get("max_prompt_tokens")
    if lc and limit and input_tokens > limit:
        return lc, "long"
    return default, "default"


def request_credits(prices, model, input_tokens, cached, output):
    """Return (credits, tier). Unknown models cost 0 and are flagged with tier 'unknown'."""
    p, tier = price_for(prices, model, input_tokens)
    if p is None:
        return 0.0, tier
    cached = min(cached, input_tokens)
    remainder = input_tokens - cached
    rem_price = p.get("cache_write_price") or p.get("input_price", 0)
    credits = cached * p.get("cache_read_price", 0) + remainder * rem_price + output * p.get("output_price", 0)
    return credits / 1e6, tier


# ---------------------------------------------------------------- parsing helpers
def iter_events(path, needles):
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return
    with fh:
        for line in fh:
            if any(n in line for n in needles):
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def iso(ms):
    try:
        return dt.datetime.fromtimestamp(ms / 1000.0).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError, TypeError):
        return ""


def short(text, n=60):
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[: n - 1] + "…"


# ---------------------------------------------------------------- VS Code sessions
def parse_vscode_session(sdir, ws_dir, fb_prices, want_requests=False):
    sid = os.path.basename(sdir)
    prices = dict(fb_prices)
    prices.update(load_models_json(os.path.join(sdir, "models.json")))
    files = [os.path.join(sdir, "main.jsonl")] + sorted(glob.glob(os.path.join(sdir, "runSubagent-*.jsonl")))
    seen, reqs = set(), []
    title, turns, start_ms = "", 0, None
    for f in files:
        if not os.path.exists(f):
            continue
        is_sub = os.path.basename(f).startswith("runSubagent-")
        sub_name = os.path.basename(f).split("-")[1] if is_sub else ""
        for ev in iter_events(f, ("llm_request", "user_message", "session_start")):
            t = ev.get("type")
            a = ev.get("attrs") or {}
            if t == "user_message" and not is_sub:
                turns += 1
                if not title:
                    title = a.get("content", "")
            elif t == "session_start" and not is_sub and start_ms is None:
                start_ms = ev.get("ts")
            elif t == "llm_request":
                rid = a.get("responseId") or "%s:%s" % (ev.get("spanId"), ev.get("ts"))
                if rid in seen or "inputTokens" not in a:
                    continue
                seen.add(rid)
                inp = int(a.get("inputTokens") or 0)
                cached = int(a.get("cachedTokens") or 0)
                out = int(a.get("outputTokens") or 0)
                model = a.get("model", "?")
                cr, tier = request_credits(prices, model, inp, cached, out)
                reqs.append({"ts": ev.get("ts") or 0, "model": model, "input": inp, "cached": cached, "output": out,
                             "credits": cr, "tier": tier, "agent": a.get("debugName", ""), "sub": sub_name})
    reqs.sort(key=lambda r: r["ts"])
    sess = summarize("vscode", sid, reqs, title, workspace_name(ws_dir), start_ms or (reqs[0]["ts"] if reqs else 0), exact=False)
    sess["turns"] = turns
    sess["dir"] = sdir
    if want_requests:
        sess["requests_detail"] = reqs
    return sess


def summarize(source, sid, reqs, title, workspace, start_ms, exact):
    by_model = OrderedDict()
    for r in reqs:
        m = by_model.setdefault(r["model"], {"requests": 0, "input": 0, "cached": 0, "output": 0, "credits": 0.0})
        m["requests"] += 1
        m["input"] += r["input"]
        m["cached"] += r["cached"]
        m["output"] += r["output"]
        m["credits"] += r["credits"]
    total = sum(r["credits"] for r in reqs)
    inputs = sorted(r["input"] for r in reqs) or [0]
    first = reqs[0] if reqs else None
    rewrites = [r for i, r in enumerate(reqs) if i > 0 and r["input"] >= 10000 and r["cached"] < 0.5 * r["input"]]
    return {
        "source": source, "id": sid, "start": iso(start_ms), "title": title, "workspace": workspace, "exact": exact,
        "requests": len(reqs),
        "subagent_requests": sum(1 for r in reqs if r["sub"]),
        "input": sum(r["input"] for r in reqs), "cached": sum(r["cached"] for r in reqs),
        "output": sum(r["output"] for r in reqs),
        "credits": total, "usd": total * CREDIT_USD,
        "ctx_peak": inputs[-1], "ctx_median": inputs[len(inputs) // 2],
        "cold_credits": first["credits"] if first else 0.0,
        "rewrite_requests": len(rewrites), "rewrite_credits": sum(r["credits"] for r in rewrites),
        "long_tier_credits": sum(r["credits"] for r in reqs if r["tier"] == "long"),
        "unknown_model_requests": sum(1 for r in reqs if r["tier"] == "unknown"),
        "models": by_model,
    }


# ---------------------------------------------------------------- Copilot CLI sessions
def parse_cli_session(sdir):
    sid = os.path.basename(sdir.rstrip("/\\"))
    ev_path = os.path.join(sdir, "events.jsonl")
    shutdown, last_ckpt, title, turns = None, None, "", 0
    live = OrderedDict()  # per model from session.usage_record, for a session that has not shut down yet
    for ev in iter_events(ev_path, ("session.shutdown", "session.usage_checkpoint", "user.message",
                                    "session.usage_record")):
        t = ev.get("type")
        if t == "session.shutdown":
            shutdown = ev.get("data") or {}
        elif t == "session.usage_checkpoint":
            last_ckpt = ev.get("data") or {}
        elif t == "session.usage_record":
            u = (ev.get("data") or {}).get("usage") or {}
            m = live.setdefault(u.get("model") or "?", {"requests": 0, "input": 0, "cached": 0, "output": 0,
                                                        "credits": 0.0})
            m["requests"] += 1
            m["input"] += u.get("inputTokens", 0)
            m["cached"] += u.get("cacheReadTokens", 0)
            m["output"] += u.get("outputTokens", 0)
            m["credits"] += float((u.get("copilotUsage") or {}).get("totalNanoAiu") or 0) / 1e9
        elif t == "user.message":
            turns += 1
            if not title:
                title = (ev.get("data") or {}).get("content", "")
    data = shutdown or last_ckpt
    if not data:
        return None
    credits = float(data.get("totalNanoAiu") or 0) / 1e9
    by_model = OrderedDict()
    for m, v in (data.get("modelMetrics") or {}).items():
        u = v.get("usage") or {}
        by_model[m] = {"requests": (v.get("requests") or {}).get("count", 0), "input": u.get("inputTokens", 0),
                       "cached": u.get("cacheReadTokens", 0), "output": u.get("outputTokens", 0),
                       "credits": float(v.get("totalNanoAiu") or 0) / 1e9}
    if not by_model and live:
        # A checkpoint of a session that is still open has the total but no modelMetrics: each request's record
        # carries its own credits (copilotUsage.totalNanoAiu), which add up to that total. Records written after the
        # last checkpoint make their sum the newer figure.
        by_model = live
        credits = max(credits, sum(v["credits"] for v in live.values()))
    td = data.get("tokenDetails") or {}
    start, cwd = "", ""
    ws = os.path.join(sdir, "workspace.yaml")
    if os.path.exists(ws):
        try:
            txt = open(ws, encoding="utf-8").read()
            m = re.search(r"^cwd:\s*(.+)$", txt, re.M)
            cwd = os.path.basename(m.group(1).strip()) if m else ""
            m = re.search(r"^created_at:\s*(\S+)", txt, re.M)
            if m:
                utc = dt.datetime.strptime(m.group(1)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc)
                start = iso(utc.timestamp() * 1000)
        except (OSError, ValueError):
            pass
    return {
        "source": "cli", "id": sid, "start": start, "title": title, "workspace": cwd, "exact": True, "turns": turns,
        "requests": sum(v["requests"] for v in by_model.values()), "subagent_requests": 0,
        "input": sum(v["input"] for v in by_model.values()), "cached": sum(v["cached"] for v in by_model.values()),
        "output": sum(v["output"] for v in by_model.values()),
        "cache_write": (td.get("cache_write") or {}).get("tokenCount", 0),
        "credits": credits, "usd": credits * CREDIT_USD, "ctx_peak": 0, "ctx_median": 0, "cold_credits": 0.0,
        "rewrite_requests": 0, "rewrite_credits": 0.0, "long_tier_credits": 0.0, "unknown_model_requests": 0,
        "models": by_model, "dir": sdir,
    }


# ---------------------------------------------------------------- collection
def collect(args, want_requests=False, only_prefix=None):
    out = []
    roots = [args.logs_root] if args.logs_root else vscode_roots()
    since = dt.datetime.strptime(args.since, "%Y-%m-%d").timestamp() if args.since else 0
    if args.source in ("vscode", "all"):
        fb = fallback_prices(roots)
        for root in roots:
            for sdir in glob.glob(os.path.join(root, "*", "GitHub.copilot-chat", "debug-logs", "*")):
                if only_prefix and not os.path.basename(sdir).startswith(only_prefix):
                    continue
                main = os.path.join(sdir, "main.jsonl")
                if not os.path.exists(main) or os.path.getmtime(main) < since:
                    continue
                ws_dir = os.path.dirname(os.path.dirname(os.path.dirname(sdir)))
                s = parse_vscode_session(sdir, ws_dir, fb, want_requests)
                if s["requests"]:
                    out.append(s)
    if args.source in ("cli", "all") and not args.logs_root:
        for sdir in glob.glob(os.path.join(args.cli_root or cli_root(), "*")):
            if only_prefix and not os.path.basename(sdir).startswith(only_prefix):
                continue
            ev = os.path.join(sdir, "events.jsonl")
            if not os.path.exists(ev) or os.path.getmtime(ev) < since:
                continue
            s = parse_cli_session(sdir)
            if s and s["credits"] > 0:
                out.append(s)
    return out


# ---------------------------------------------------------------- output
def fmt_k(n):
    return "%dK" % round(n / 1000.0) if n >= 1000 else str(n)


def main_model(s):
    if not s["models"]:
        return "?"
    return max(s["models"].items(), key=lambda kv: kv[1]["credits"])[0]


def cmd_sessions(args):
    sess = collect(args)
    if args.sort == "credits":
        sess.sort(key=lambda s: s["credits"], reverse=True)
    else:
        sess.sort(key=lambda s: s["start"], reverse=True)
    if args.json:
        slim = []
        for s in sess:
            d = {k: v for k, v in s.items() if k != "dir"}
            if args.no_titles:
                d["title"], d["workspace"] = "", ""
            slim.append(d)
        json.dump(slim, sys.stdout, indent=1, default=str)
        print()
        return 0
    shown = sess[: args.top] if args.top else sess
    print("%-4s %-16s %-8s %5s %7s %9s %7s %-18s %7s %s" % (
        "src", "start", "session", "reqs", "ctxpk", "credits", "USD", "main model", "cold", "workspace | first prompt"))
    for s in shown:
        label = "" if args.no_titles else "%s | %s" % (s["workspace"], short(s["title"], 48))
        print("%-4s %-16s %-8s %5d %7s %9.1f %7.2f %-18s %7s %s" % (
            "cli*" if s["source"] == "cli" else "vsc", s["start"], s["id"][:8], s["requests"],
            fmt_k(s["ctx_peak"]) if s["ctx_peak"] else "-", s["credits"], s["usd"], main_model(s)[:18],
            ("%.1f" % s["cold_credits"]) if s["cold_credits"] else "-", label))
    tot = sum(s["credits"] for s in sess)
    print("\n%d sessions, %.1f credits = USD %.2f   (cli* = exact from totalNanoAiu; vsc = estimated from tokens)" % (
        len(sess), tot, tot * CREDIT_USD))
    by_model = defaultdict(float)
    for s in sess:
        for m, v in s["models"].items():
            by_model[m] += v["credits"]
    print("\nby model:")
    for m, c in sorted(by_model.items(), key=lambda kv: -kv[1])[:10]:
        print("  %-22s %9.1f credits  %5.1f%%" % (m, c, 100 * c / tot if tot else 0))
    vs = [s for s in sess if s["source"] == "vscode"]
    if vs:
        vt = sum(s["credits"] for s in vs) or 1
        print("\nVS Code sessions (estimated): %d | first request of session = %.1f%% | cache-miss rewrites = %.1f%% | long-context tier = %.1f%%" % (
            len(vs), 100 * sum(s["cold_credits"] for s in vs) / vt, 100 * sum(s["rewrite_credits"] for s in vs) / vt,
            100 * sum(s["long_tier_credits"] for s in vs) / vt))
    return 0


def cmd_session(args):
    sess = [s for s in collect(args, want_requests=True, only_prefix=args.id) if s["id"].startswith(args.id)]
    if not sess:
        print("no session starts with %r" % args.id, file=sys.stderr)
        return 1
    s = sess[0]
    print("%s %s  %s  %d requests  %.1f credits (USD %.2f)%s" % (
        s["source"], s["id"], s["start"], s["requests"], s["credits"], s["usd"], "" if s["exact"] else "  [estimated]"))
    if s["source"] == "cli":
        for m, v in s["models"].items():
            print("  %-20s req=%d in=%s cache_read=%s out=%s credits=%.2f" % (
                m, v["requests"], fmt_k(v["input"]), fmt_k(v["cached"]), fmt_k(v["output"]), v["credits"]))
        print("  cache_write tokens: %s" % fmt_k(s.get("cache_write", 0)))
        return 0
    cum = 0.0
    rows = s["requests_detail"]
    print("%4s %-18s %8s %8s %8s %7s %8s %8s  %s" % ("#", "model", "input", "cached", "new", "output", "credits", "cumul", "agent"))
    for i, r in enumerate(rows, 1):
        cum += r["credits"]
        if args.every > 1 and i % args.every and i not in (1, len(rows)):
            continue
        print("%4d %-18s %8s %8s %8s %7d %8.2f %8.1f  %s%s" % (
            i, r["model"][:18], fmt_k(r["input"]), fmt_k(r["cached"]), fmt_k(r["input"] - r["cached"]), r["output"],
            r["credits"], cum, (r["sub"] + ":" if r["sub"] else "") + r["agent"][:24],
            "  <long tier>" if r["tier"] == "long" else ""))
    return 0


SECTION_RE = re.compile(r"<([A-Za-z_]+)(?:\s[^>]*)?>(.*?)</\1>", re.S)


def cmd_overhead(args):
    sess = [s for s in collect(args, only_prefix=args.id) if s["id"].startswith(args.id) and s["source"] == "vscode"]
    if not sess:
        print("no VS Code session starts with %r" % args.id, file=sys.stderr)
        return 1
    sdir = sess[0]["dir"]
    sp_files = sorted(glob.glob(os.path.join(sdir, "system_prompt_*.json")))
    tl_files = sorted(glob.glob(os.path.join(sdir, "tools_*.json")))
    if not sp_files:
        print("no system_prompt_*.json in %s" % sdir, file=sys.stderr)
        return 1
    with open(sp_files[0], encoding="utf-8") as fh:
        text = json.load(fh).get("content", "")
    print("session %s - fixed tokens sent on EVERY request (chars/4 estimate)" % sess[0]["id"][:8])
    print("\nsystem prompt: %s tokens" % fmt_k(len(text) // 4))
    sec = Counter()
    for m in SECTION_RE.finditer(text):
        sec[m.group(1)] += len(m.group(2))
    for name, n in sec.most_common(8):
        print("   <%-22s %7s tokens" % (name + ">", fmt_k(n // 4)))
    tool_tokens = 0
    if tl_files:
        with open(tl_files[0], encoding="utf-8") as fh:
            tools = json.loads(json.load(fh).get("content", "[]"))
        groups, counts = Counter(), Counter()
        for t in tools:
            name = t.get("name") or (t.get("function") or {}).get("name") or "?"
            key = "mcp_" + name.split("_")[1] if name.startswith("mcp_") else "(built-in)"
            groups[key] += len(json.dumps(t))
            counts[key] += 1
        tool_tokens = sum(groups.values()) // 4
        print("\ntool schemas: %d tools, %s tokens" % (len(tools), fmt_k(tool_tokens)))
        for g, n in groups.most_common(12):
            print("   %-24s %3d tools %7s tokens" % (g, counts[g], fmt_k(n // 4)))
    total = len(text) // 4 + tool_tokens
    print("\nfixed total ~ %s tokens/request; x %d requests = %s tokens re-read (mostly at cache-read price)" % (
        fmt_k(total), sess[0]["requests"], fmt_k(total * sess[0]["requests"])))
    return 0


# ---------------------------------------------------------------- prompt cache (session events)
# A main-agent model call breaks the prompt cache when it reads back much less of the previous call's prompt than that
# prompt held: at least BREAK_MIN_LOST tokens and BREAK_MIN_SHARE of it (the thresholds AI Engineer Coach uses,
# github.com/microsoft/AI-Engineering-Coach, MIT). The causes come from the events around the call: a compaction, a
# model, effort or tool change, a pause longer than the cache lifetime, a mode change or a resume, and a system-prompt
# part whose hash differs between the usage checkpoints around the call (so it changed somewhere in that window).
BREAK_MIN_LOST, BREAK_MIN_SHARE = 10000, 0.3
CAUSES = ("compaction", "model-switch", "ttl-expired", "reasoning-effort", "tools-changed", "system-prompt",
          "mode-change", "resume", "unattributed")
CAUSE_HELP = {
    "compaction": "the context filled up and was summarized",
    "model-switch": "the model changed during the chat",
    "ttl-expired": "a pause longer than the cache lifetime",
    "reasoning-effort": "the reasoning effort changed",
    "tools-changed": "the tool set changed (MCP servers or tools turned on or off)",
    "system-prompt": "the harness changed part of the system prompt",
    "mode-change": "the chat mode changed",
    "resume": "the session was resumed",
    "unattributed": "no cause in the log",
}


def ts_ms(value):
    """Epoch milliseconds of an ISO timestamp such as 2026-11-03T15:15:21.848Z, or None."""
    if not isinstance(value, str):
        return None
    text = value.rstrip("Z").split("+")[0][:26]
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt.datetime.strptime(text, fmt).replace(tzinfo=dt.timezone.utc).timestamp() * 1000
        except ValueError:
            continue
    return None


def token_rate(usage, kind):
    """nano-AIU per token of one token type, from the call's own copilotUsage.tokenDetails."""
    for d in (usage.get("copilotUsage") or {}).get("tokenDetails") or []:
        if d.get("tokenType") == kind and d.get("batchSize"):
            return float(d.get("costPerBatch") or 0) / d["batchSize"]
    return 0.0


def read_cache_events(ev_path):
    """Main-agent model calls, the events that explain a cache break, usage checkpoints and compactions, in log order."""
    calls, marks, checkpoints, compactions, pos = [], [], [], [], 0
    needles = ("session.usage_record", "session.compaction_complete", "session.mode_changed", "session.resume",
               "session.usage_checkpoint")
    for ev in iter_events(ev_path, needles):
        pos += 1
        kind, d, when = ev.get("type"), ev.get("data") or {}, ts_ms(ev.get("timestamp"))
        if kind == "session.usage_record":
            u = d.get("usage") or {}
            if u.get("interactionType"):
                main = u["interactionType"] == "conversation-agent"
            else:
                main = u.get("initiator") in ("user", "agent")
            if not main or not u.get("inputTokens"):
                continue
            read, write = int(u.get("cacheReadTokens") or 0), int(u.get("cacheWriteTokens") or 0)
            inp = int(u["inputTokens"])
            if inp < read + write:
                inp += read + write
            start = when - float(u.get("duration") or 0) if when is not None else None
            calls.append({"pos": pos, "end": when, "start": start, "model": u.get("model", "?"), "input": inp,
                          "read": read, "write": write, "ttl": u.get("cacheTtlSeconds"),
                          "effort": u.get("reasoningEffort"),
                          "tools": (u.get("availableToolCount"), u.get("toolTokenCount")),
                          "initiator": u.get("initiator"), "w": token_rate(u, "cache_write"),
                          "r": token_rate(u, "cache_read")})
        elif kind == "session.compaction_complete":
            ok = d.get("success") is not False and d.get("outcome") != "failed"
            used = d.get("compactionTokensUsed") or {}
            compactions.append({"ok": ok, "trigger": d.get("trigger"), "before": d.get("preCompactionTokens") or 0,
                                "after": d.get("postCompactionTokens") or 0,
                                "credits": float((used.get("copilotUsage") or {}).get("totalNanoAiu") or 0) / 1e9})
            if ok:
                marks.append({"pos": pos, "at": when, "kind": "compaction"})
        elif kind in ("session.mode_changed", "session.resume"):
            marks.append({"pos": pos, "at": when, "kind": "mode-change" if kind.endswith("mode_changed") else "resume"})
        elif kind == "session.usage_checkpoint":
            segments = {}
            for state in d.get("promptCacheBreakState") or []:
                for model, m in (state.get("models") or {}).items():
                    segments[model] = {s.get("segment"): s.get("hash") for s in m.get("system_segments") or []}
            checkpoints.append({"pos": pos, "segments": segments})
    return calls, marks, checkpoints, compactions


def changed_segments(checkpoints, call):
    """System-prompt parts whose hash differs between the checkpoints logged just before and just after the call."""
    before = [c for c in checkpoints if c["pos"] < call["pos"]]
    after = [c for c in checkpoints if c["pos"] > call["pos"]]
    if not before or not after:
        return []
    a, b = before[-1]["segments"].get(call["model"]) or {}, after[0]["segments"].get(call["model"]) or {}
    if not a or not b:
        return []
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def cache_breaks(calls, marks, checkpoints):
    """One record per main-agent call that rebuilt the cache, with its causes, most explanatory first."""
    out, pending = [], sorted(marks, key=lambda m: m["pos"])
    for i, call in enumerate(calls):
        taken = [m for m in pending if m["pos"] < call["pos"]
                 and (m["at"] is None or call["start"] is None or m["at"] <= call["start"])]
        pending = [m for m in pending if m not in taken]
        if i == 0:
            continue
        prev = calls[i - 1]
        if prev["input"] - call["read"] < max(BREAK_MIN_LOST, BREAK_MIN_SHARE * prev["input"]):
            continue
        signals = {m["kind"] for m in taken}
        idle = (call["start"] - prev["start"]) / 1000.0 if None not in (call["start"], prev["start"]) else None
        segments = changed_segments(checkpoints, call)
        found = {
            "compaction": "compaction" in signals,
            "model-switch": call["model"] != prev["model"],
            "ttl-expired": bool(prev["ttl"]) and idle is not None and idle > prev["ttl"],
            "reasoning-effort": bool(prev["effort"] and call["effort"] and prev["effort"] != call["effort"]),
            "tools-changed": None not in prev["tools"] + call["tools"] and prev["tools"] != call["tools"],
            "system-prompt": bool(segments),
            "mode-change": "mode-change" in signals,
            "resume": "resume" in signals,
        }
        causes = [c for c in CAUSES if found.get(c)] or ["unattributed"]
        rebuilt = max(0, min(prev["input"], call["input"]) - call["read"])
        out.append({"at": call["end"], "initiator": call["initiator"], "causes": causes, "segments": segments,
                    "rebuilt": rebuilt, "extra": rebuilt * max(0.0, call["w"] - call["r"]) / 1e9,
                    "idle_s": idle, "ttl": prev["ttl"]})
    return out


def cmd_cache(args):
    root = args.cli_root or cli_root()
    dirs = sorted(d for d in glob.glob(os.path.join(root, args.id + "*")) if os.path.exists(os.path.join(d, "events.jsonl")))
    if not dirs:
        print("no session in %s starts with %r; the causes need a session's events.jsonl (Copilot CLI, or VS Code's "
              "Copilot CLI harness)" % (root, args.id), file=sys.stderr)
        return 1
    calls, marks, checkpoints, compactions = read_cache_events(os.path.join(dirs[0], "events.jsonl"))
    if not calls:
        print("no main-agent model calls in %s" % dirs[0], file=sys.stderr)
        return 1
    breaks = cache_breaks(calls, marks, checkpoints)
    prompt, read = sum(c["input"] for c in calls), sum(c["read"] for c in calls)
    print("session %s: %d main-agent model calls, %.1f%% of their prompt tokens read from the cache" % (
        os.path.basename(dirs[0])[:8], len(calls), 100.0 * read / prompt if prompt else 0))
    print("%d cache breaks rebuilt %s tokens; writing them again cost about %.2f credits more than reading them" % (
        len(breaks), fmt_k(sum(b["rebuilt"] for b in breaks)), sum(b["extra"] for b in breaks)))
    if breaks:
        print("\n%-17s %6s %6s %8s %8s  %s" % ("main cause", "breaks", "yours", "rebuilt", "credits", ""))
        for cause in CAUSES:
            mine = [b for b in breaks if b["causes"][0] == cause]
            if mine:
                print("%-17s %6d %6d %8s %8.2f  %s" % (
                    cause, len(mine), sum(1 for b in mine if b["initiator"] == "user"),
                    fmt_k(sum(b["rebuilt"] for b in mine)), sum(b["extra"] for b in mine), CAUSE_HELP[cause]))
    users = [b for b in breaks if b["initiator"] == "user"]
    if users:
        print("\nbreaks at a message you sent (yours):")
        for b in users:
            idle = "%d min after the previous call" % round(b["idle_s"] / 60) if b["idle_s"] is not None else ""
            parts = ", ".join(c + (" (%s)" % ", ".join(b["segments"]) if c == "system-prompt" else "") for c in b["causes"])
            print("  %s  rebuilt %s  %s  %s" % (iso(b["at"]) if b["at"] else "?", fmt_k(b["rebuilt"]), idle, parts))
    done = [c for c in compactions if c["ok"]]
    if compactions:
        print("\ncompactions: %d (%d automatic, %d failed), about %s -> %s tokens, summary calls %.2f credits" % (
            len(compactions), sum(1 for c in compactions if c["trigger"] != "manual"), len(compactions) - len(done),
            fmt_k(sum(c["before"] for c in done) // max(1, len(done))),
            fmt_k(sum(c["after"] for c in done) // max(1, len(done))), sum(c["credits"] for c in compactions)))
    causes = {c for b in breaks for c in b["causes"]}
    tips = []
    if any("ttl-expired" in b["causes"] for b in users):
        ttl = max((b["ttl"] or 0) for b in users)
        tips.append("After a pause longer than %d minutes, start a new chat from the files the work keeps (docs/plan.md, "
                    "docs/trace.md) instead of continuing: the first message writes the whole context to the cache "
                    "again." % (ttl // 60 if ttl else 30))
    if compactions:
        tips.append("End the stage or milestone before the context fills up: each compaction rewrites the cache and "
                    "its summary keeps little of the spec.")
    if any("system-prompt" in b["causes"] for b in users):
        tips.append("In this harness a message you send can change the system prompt (%s), which rewrites the cache: "
                    "send fewer, complete messages in a long chat." % ", ".join(
                        sorted({s for b in users for s in b["segments"]})))
    if "model-switch" in causes:
        tips.append("Pick the model before the first message; a switch rewrites the cache.")
    if "tools-changed" in causes:
        tips.append("Keep the tool set fixed during a chat (MCP servers on or off before the first message).")
    if tips:
        print("\nwhat to change:")
        for t in tips:
            print("  - " + t)
    return 0


def cmd_prices(args):
    prices = fallback_prices([args.logs_root] if args.logs_root else vscode_roots())
    if not prices:
        print("no models.json found; enable debug file logging and open a chat first", file=sys.stderr)
        return 1
    print("credits per 1M tokens (1 credit = USD 0.01), from your own models.json")
    print("%-24s %7s %7s %7s %7s  %s" % ("model", "input", "cached", "write", "output", "long-context above"))
    for m, tp in sorted(prices.items()):
        d = tp["default"]
        if not d.get("input_price"):
            continue
        lc = fmt_k(d["max_prompt_tokens"]) if tp.get("long_context") and d.get("max_prompt_tokens") else ""
        print("%-24s %7g %7g %7g %7g  %s" % (m, d.get("input_price", 0), d.get("cache_read_price", 0),
                                              d.get("cache_write_price", 0), d.get("output_price", 0), lc))
    return 0


def build_parser():
    p = argparse.ArgumentParser(description="Credits and tokens per GitHub Copilot session")
    p.add_argument("--logs-root", help="one workspaceStorage folder (default: auto-detect)")
    p.add_argument("--cli-root", help="Copilot CLI session-state folder (default: ~/.copilot/session-state)")
    p.add_argument("--source", choices=["all", "vscode", "cli"], default="all")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("sessions", help="one line per session, most expensive first")
    s.add_argument("--since", help="YYYY-MM-DD")
    s.add_argument("--top", type=int, default=0)
    s.add_argument("--sort", choices=["credits", "date"], default="credits")
    s.add_argument("--json", action="store_true")
    s.add_argument("--no-titles", action="store_true", help="hide workspace and first prompt (safe to share)")
    s.set_defaults(fn=cmd_sessions)
    one = sub.add_parser("session", help="per-request growth of one session (id prefix)")
    one.add_argument("id")
    one.add_argument("--every", type=int, default=1, help="print every Nth request")
    one.set_defaults(fn=cmd_session, since=None)
    ca = sub.add_parser("cache", help="where the prompt cache of one CLI-format session broke, and why (id prefix)")
    ca.add_argument("id")
    ca.set_defaults(fn=cmd_cache, since=None)
    ov = sub.add_parser("overhead", help="fixed prompt and tool-schema tokens per request")
    ov.add_argument("id")
    ov.set_defaults(fn=cmd_overhead, since=None)
    pr = sub.add_parser("prices", help="credits per 1M tokens per model")
    pr.set_defaults(fn=cmd_prices, since=None)
    p.set_defaults(fn=cmd_sessions, since=None, top=10, sort="credits", json=False, no_titles=False)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
