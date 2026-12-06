#!/usr/bin/env python3
"""Pick the low-cost Copilot model to build with from the live model list, not from a fixed name.

    frugal_models.py pick [--refresh]         print the chosen model id (copilot-frugal passes it as --model)
    frugal_models.py list [--refresh] [--json] the models in the price category, how each ranks and why
    frugal_models.py agent [--user | --out PATH]  write the Frugal agent file with the chosen model
    frugal_models.py snapshot                 save the live list to tools/model_catalog.json (the plugin build reads it)
    frugal_models.py doctor [--refresh]       check that every Frugal agent file names a model you can use; exit 1 if not

How the model is chosen:
  1. FRUGAL_MODEL, when set, wins.
  2. Candidates: chat models enabled for your account, in the price category FRUGAL_PRICE_CATEGORY (default `low`),
     not in preview, not Auto, not internal.
  3. A model with measured results in model_evidence.json ranks by its measured credits per task. A newer version of
     the same line (gpt-6-luna -> gpt-6.1-luna) that costs no more per token takes the measured result of the older one
     and wins a tie, so a new release is used without editing anything; it is shown as "not evaluated yet".
     FRUGAL_SUCCESSORS=0 turns that off.
  4. Other candidates come after, by token price weighted with the token mix of real sessions.
The list comes from Copilot CLI's Agent Client Protocol mode (`copilot --acp`, session/new: no model call, no
credits), with token prices from VS Code's models.json when the agent debug log has one. It is cached for 24 hours
(FRUGAL_CATALOG_TTL_HOURS); offline, the cache and then the bundled snapshot are used.
"""
import argparse
import glob
import json
import os
import pathlib
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
EVIDENCE = HERE / "model_evidence.json"
SNAPSHOT = HERE / "model_catalog.json"
AGENT_NAME = "Frugal"
# Share of tokens in 12 GPT-6 Luna build sessions (11.2M tokens): almost everything is a cache read.
TOKEN_MIX = {"cache_read": 0.934, "cache_write": 0.045, "output": 0.021}
AGENT_TOOLS = ["read", "edit", "search", "execute", "web", "todo"]
VSCODE_ROOTS = [
    "~/.vscode-server/data/User/workspaceStorage",
    "~/.config/Code/User/workspaceStorage",
    "~/Library/Application Support/Code/User/workspaceStorage",
    "$APPDATA/Code/User/workspaceStorage",
]


def cache_file(env):
    base = env.get("FRUGAL_CACHE_DIR") or os.path.join(os.path.expanduser("~"), ".cache", "frugal-ghcp-setup")
    return pathlib.Path(base) / "catalog.json"


def line_and_version(model_id):
    """gpt-6.1-luna -> ("gpt-*-luna", (6, 1)); a model without a version number is its own line."""
    parts = model_id.split("-")
    for i, part in enumerate(parts):
        if re.fullmatch(r"\d+(\.\d+)*", part):
            return "-".join(parts[:i] + ["*"] + parts[i + 1:]), tuple(int(x) for x in part.split("."))
    return model_id, ()


def blended_price(prices):
    """Credits per 1M tokens of a typical session, or None when the prices are unknown."""
    if not prices or prices.get("cache_read") is None or prices.get("output") is None:
        return None
    write_price = prices.get("cache_write") or prices.get("input") or 0
    return (TOKEN_MIX["cache_read"] * prices["cache_read"] + TOKEN_MIX["cache_write"] * write_price
            + TOKEN_MIX["output"] * prices["output"])


# ---------------------------------------------------------------- catalog sources

def acp_catalog(binary, timeout=60):
    """availableModels from `copilot --acp`: initialize, session/new, session/close. Raises on any failure."""
    workdir = tempfile.mkdtemp(prefix="frugal-acp-")
    proc = subprocess.Popen([binary, "--acp", "--disable-builtin-mcps"], cwd=workdir, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True,
                            encoding="utf-8", errors="replace")
    lines = queue.Queue()

    def read():
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()

    def call(msg_id, method, params):
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params}) + "\n")
        proc.stdin.flush()
        end = time.time() + timeout
        while time.time() < end:
            try:
                line = lines.get(timeout=max(0.1, end - time.time()))
            except queue.Empty:
                break
            if line is None:
                raise RuntimeError("copilot --acp exited")
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get("id") == msg_id:
                if "error" in message:
                    raise RuntimeError("copilot --acp %s: %s" % (method, message["error"].get("message")))
                return message.get("result") or {}
        raise RuntimeError("copilot --acp did not answer %s in %ds" % (method, timeout))

    try:
        call(1, "initialize", {"protocolVersion": 1, "clientCapabilities": {
            "fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}})
        session = call(2, "session/new", {"cwd": workdir, "mcpServers": []})
        try:
            call(3, "session/close", {"sessionId": session.get("sessionId")})
        except RuntimeError:
            pass
    finally:
        proc.kill()
        proc.wait()
        shutil.rmtree(workdir, ignore_errors=True)
    models = session.get("models") or {}
    out = []
    for m in models.get("availableModels") or []:
        meta = m.get("_meta") or {}
        out.append({"id": m.get("modelId"), "name": m.get("name") or m.get("modelId"),
                    "price_category": meta.get("copilotPriceCategory"),
                    "enabled": meta.get("copilotEnablement", "enabled") == "enabled"})
    if not out:
        raise RuntimeError("copilot --acp listed no models")
    return {"models": out, "default_model": models.get("currentModelId")}


def vscode_models(env):
    """id -> {prices, preview, price_category, type} from the newest models.json of VS Code's agent debug log."""
    files = []
    for root in VSCODE_ROOTS:
        if root.startswith("$APPDATA"):
            if not env.get("APPDATA"):
                continue
            root = env["APPDATA"] + root[len("$APPDATA"):]
        root = os.path.expanduser(root)
        files += glob.glob(os.path.join(root, "*", "GitHub.copilot-chat", "debug-logs", "*", "models.json"))
    if not files:
        return {}, None
    newest = max(files, key=os.path.getmtime)
    try:
        data = json.loads(pathlib.Path(newest).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, None
    out = {}
    for m in data if isinstance(data, list) else []:
        default = (((m.get("billing") or {}).get("token_prices") or {}).get("default")) or {}
        prices = {"input": default.get("input_price"), "cache_read": default.get("cache_read_price"),
                  "cache_write": default.get("cache_write_price"), "output": default.get("output_price")}
        out[m.get("id")] = {"prices": prices if prices["output"] else None, "preview": bool(m.get("preview")),
                            "price_category": m.get("model_picker_price_category"),
                            "type": (m.get("capabilities") or {}).get("type")}
    return out, time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(newest)))


def merge_prices(catalog, extra):
    for m in catalog["models"]:
        info = extra.get(m["id"]) or {}
        for key in ("prices", "preview", "type"):
            if info.get(key) is not None and m.get(key) is None:
                m[key] = info[key]
    return catalog


def load_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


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


def live_catalog(env):
    binary = find_program(env.get("COPILOT_BIN") or "copilot")
    if not binary:
        raise RuntimeError("Copilot CLI not found (set COPILOT_BIN)")
    catalog = acp_catalog(binary)
    extra, day = vscode_models(env)
    catalog = merge_prices(catalog, extra)
    snap = load_json(SNAPSHOT) or {}
    merge_prices(catalog, {m["id"]: m for m in snap.get("models", [])})
    catalog.update({"fetched": time.time(), "source": "copilot --acp", "prices_from": day})
    return catalog


def get_catalog(env=None, refresh=False, fetch=live_catalog):
    """(catalog, note). Fresh cache, else live, else any cache, else the bundled snapshot."""
    env = os.environ if env is None else env
    path = cache_file(env)
    cached = load_json(path)
    ttl = float(env.get("FRUGAL_CATALOG_TTL_HOURS") or 24) * 3600
    if cached and not refresh and time.time() - cached.get("fetched", 0) < ttl:
        return cached, None
    try:
        catalog = fetch(env)
    except Exception as error:  # noqa: BLE001 - any failure falls back to older data, and says so
        if cached:
            return cached, "model list not refreshed (%s); using the one from %s" % (
                error, time.strftime("%Y-%m-%d", time.localtime(cached.get("fetched", 0))))
        snap = load_json(SNAPSHOT)
        if snap:
            return snap, "model list not available (%s); using the bundled snapshot of %s" % (error, snap.get("taken"))
        raise
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(catalog, indent=1), encoding="utf-8")
    except OSError:
        pass
    return catalog, None


# ---------------------------------------------------------------- choice

def candidates(catalog, category):
    out = []
    for m in catalog.get("models", []):
        mid = m.get("id") or ""
        if (mid == "auto" or not m.get("enabled", True) or m.get("preview") or m.get("price_category") != category
                or m.get("type") not in (None, "chat") or "internal" in (m.get("name") or "").lower()):
            continue
        out.append(m)
    return out


def rank(catalog, evidence, env=None):
    """Candidates in order, each with expected credits per task (or None) and the reason."""
    env = os.environ if env is None else env
    category = env.get("FRUGAL_PRICE_CATEGORY") or "low"
    successors = env.get("FRUGAL_SUCCESSORS", "1") != "0"
    measured = {mid: e for mid, e in (evidence.get("models") or {}).items() if e.get("status") == "passed"}
    known_prices = {m["id"]: m.get("prices") for m in (load_json(SNAPSHOT) or {}).get("models", []) if m.get("prices")}
    known_prices.update({mid: e["prices"] for mid, e in measured.items() if e.get("prices")})
    known_prices.update({m["id"]: m["prices"] for m in catalog.get("models", []) if m.get("prices")})
    rows = []
    for m in candidates(catalog, category):
        mid = m["id"]
        line, version = line_and_version(mid)
        price = blended_price(m.get("prices"))
        row = {"id": mid, "name": m.get("name"), "price": price, "version": version, "evaluated": mid in measured,
               "expected": None, "reason": "", "tier": 2}
        if mid in measured:
            row.update(expected=measured[mid]["credits_per_task"], tier=1,
                       reason="measured: %s credits per task" % measured[mid]["credits_per_task"])
        elif successors:
            for old_id, old in sorted(measured.items(), key=lambda kv: kv[1]["credits_per_task"]):
                old_line, old_version = line_and_version(old_id)
                if old_line != line or not version or version <= old_version:
                    continue
                old_price = blended_price(known_prices.get(old_id))
                if price is None or old_price is None:
                    row["reason"] = "newer than %s, but the token prices cannot be compared: not adopted" % old_id
                    continue
                if price > old_price * 1.0001:
                    row["reason"] = "newer than %s but %.1fx its token price: not adopted" % (old_id, price / old_price)
                    continue
                row.update(expected=round(old["credits_per_task"] * price / old_price, 3), tier=1,
                           reason="newer version of %s at no higher token price; not evaluated yet" % old_id)
                break
        if row["tier"] == 2 and not row["reason"]:
            row["reason"] = "not evaluated; ranked by token price" if price is not None else "not evaluated; price unknown"
        rows.append(row)
    rows.sort(key=lambda r: (r["tier"], r["expected"] if r["expected"] is not None else float("inf"),
                             r["price"] if r["price"] is not None else float("inf"),
                             tuple(-x for x in (r["version"] + (0, 0, 0, 0))[:4])))
    return rows


def pick(env=None, refresh=False, fetch=live_catalog, evidence=None):
    """(model id, reason, notes). Raises RuntimeError when nothing qualifies."""
    env = os.environ if env is None else env
    if env.get("FRUGAL_MODEL"):
        return env["FRUGAL_MODEL"], "FRUGAL_MODEL", []
    evidence = (load_json(EVIDENCE) or {}) if evidence is None else evidence
    catalog, note = get_catalog(env, refresh, fetch)
    notes = [note] if note else []
    rows = rank(catalog, evidence, env)
    if not rows:
        raise RuntimeError("no enabled model in price category %r; set FRUGAL_MODEL or pass --model"
                           % (env.get("FRUGAL_PRICE_CATEGORY") or "low"))
    best = rows[0]
    if not best["evaluated"]:
        notes.append("%s is %s" % (best["id"], best["reason"]))
    return best["id"], best["reason"], notes


# ---------------------------------------------------------------- agent file

def agent_text(model, body, date, source="the live model list"):
    tools = ", ".join("'%s'" % t for t in AGENT_TOOLS)
    return ("---\nname: %s\ndescription: Build and fix code from a spec on a low-cost model, with the built-in tools only "
            "(no MCP servers, no subagents).\nmodel: %s\nreasoning-effort: medium\ntools: [%s]\n---\n"
            "<!-- model chosen by tools/frugal_models.py on %s from %s; rerun it to update -->\n%s"
            % (AGENT_NAME, model, tools, date, source, body))


def agent_body():
    return (HERE / "frugal_agent_body.md").read_text(encoding="utf-8")


def bundled_agent():
    """The agent file the plugin ships: the model ranked first in the bundled snapshot, so a build is reproducible."""
    snapshot = load_json(SNAPSHOT) or {}
    rows = rank(snapshot, load_json(EVIDENCE) or {}, {})
    if not rows:
        raise RuntimeError("the bundled snapshot has no low-cost model; run frugal_models.py snapshot")
    return agent_text(rows[0]["id"], agent_body(), snapshot.get("taken", "unknown"), "the bundled snapshot")


# ---------------------------------------------------------------- doctor

def frontmatter(path):
    text = pathlib.Path(path).read_text(encoding="utf-8", errors="replace")
    match = re.match(r"---\r?\n(.*?)\r?\n---", text, re.S)
    fields = {}
    for line in (match.group(1).splitlines() if match else []):
        key, sep, value = line.partition(":")
        if sep and not line.startswith((" ", "\t")):
            fields[key.strip()] = value.strip()
    return fields


def plugin_dirs(home):
    """Enabled plugins: copies under installed-plugins, and plugins of a local (directory) marketplace, which
    Copilot CLI loads from where they are."""
    settings = load_json(home / "settings.json") or {}
    enabled = settings.get("enabledPlugins") or {}
    dirs = []
    root = home / "installed-plugins"
    for market in sorted(root.iterdir()) if root.is_dir() else []:
        for plugin in sorted(market.iterdir()) if market.is_dir() else []:
            if plugin.is_dir() and enabled.get("%s@%s" % (plugin.name, market.name), True):
                dirs.append(plugin)
    for name, market in sorted((settings.get("extraKnownMarketplaces") or {}).items()):
        source = (market or {}).get("source") or {}
        if source.get("source") != "directory" or not source.get("path"):
            continue
        base = pathlib.Path(source["path"])
        manifest = next((m for m in (load_json(base / p) for p in (".github/plugin/marketplace.json",
                         ".claude-plugin/marketplace.json", "marketplace.json")) if m), {})
        for plugin in manifest.get("plugins", []):
            if enabled.get("%s@%s" % (plugin.get("name"), name)) and isinstance(plugin.get("source"), str):
                dirs.append(base / plugin["source"])
    return dirs


def agent_files(env, cwd):
    """Frugal agent files Copilot CLI can load: user level, this project, enabled plugins."""
    home = pathlib.Path(env.get("COPILOT_HOME") or pathlib.Path.home() / ".copilot")
    paths = [home / "agents" / (AGENT_NAME + ".agent.md"),
             pathlib.Path(cwd) / ".github" / "agents" / (AGENT_NAME + ".agent.md")]
    for plugin in plugin_dirs(home):
        paths += sorted(plugin.glob("**/agents/*.agent.md"))
    found = []
    for path in paths:
        if path.is_file() and path not in found and frontmatter(path).get("name", "").strip("'\"") == AGENT_NAME:
            found.append(path)
    return found


def doctor(catalog, evidence, env, cwd):
    """(lines, exit code). Copilot CLI does not stop when an agent names a model you cannot use: it warns once and
    runs on your default model, which costs 10-20x more. A list does not help: only its first entry is tried."""
    models = catalog.get("models", [])
    by_key = {}
    for m in models:
        if m.get("enabled", True):
            by_key[m["id"].lower()] = m
            if m.get("name"):
                by_key[m["name"].lower()] = m
    rows = rank(catalog, evidence, env)
    best = rows[0]["id"] if rows else None
    default = catalog.get("default_model")
    prices = {m["id"]: blended_price(m.get("prices")) for m in models}
    lines, code = [], 0
    if best:
        lines.append("best low-cost model now: %s (%s)" % (best, rows[0]["reason"]))
    files = agent_files(env, cwd)
    if not files:
        lines.append("no Frugal agent file found; write one with: frugal_models.py agent --user")
    for path in files:
        raw = frontmatter(path).get("model", "")
        entries = [e.strip().strip("'\"") for e in raw.strip("[]").split(",") if e.strip()]
        first = entries[0] if entries else ""
        model = by_key.get(first.lower())
        if raw.startswith("["):
            lines.append("WARN %s: model is a list; only its first entry (%s) is tried" % (path, first or "none"))
        if not model:
            code = 1
            cost = ""
            if prices.get(default) and best and prices.get(best):
                cost = ", about %.0fx the token price of %s" % (prices[default] / prices[best], best)
            lines.append("FAIL %s: model %r is not available to you, so Copilot CLI runs it on your default model %s%s."
                         " Fix: frugal_models.py agent --out %s" % (path, first, default or "(unknown)", cost, path))
        elif best and model["id"] != best:
            lines.append("NOTE %s: uses %s; the best pick now is %s. Update: frugal_models.py agent --out %s"
                         % (path, model["id"], best, path))
        else:
            lines.append("OK   %s: %s" % (path, model["id"]))
    return lines, code


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("pick", "list", "agent", "doctor"):
        p = sub.add_parser(name)
        p.add_argument("--refresh", action="store_true", help="ask Copilot CLI again even if the cache is fresh")
        if name == "list":
            p.add_argument("--json", action="store_true")
        if name == "agent":
            p.add_argument("--user", action="store_true", help="write ~/.copilot/agents/Frugal.agent.md")
            p.add_argument("--out", help="write here instead")
    sub.add_parser("snapshot")
    args = ap.parse_args(argv)
    env = os.environ
    try:
        if args.cmd == "snapshot":
            catalog = live_catalog(env)
            catalog["taken"] = time.strftime("%Y-%m-%d")
            SNAPSHOT.write_text(json.dumps({k: v for k, v in catalog.items() if k != "fetched"}, indent=1) + "\n",
                                encoding="utf-8")
            print("wrote %s (%d models)" % (SNAPSHOT, len(catalog["models"])))
            return 0
        if args.cmd == "list":
            catalog, note = get_catalog(env, args.refresh)
            rows = rank(catalog, load_json(EVIDENCE) or {}, env)
            if args.json:
                print(json.dumps({"default_model": catalog.get("default_model"), "ranked": rows}, indent=1))
                return 0
            if note:
                print(note, file=sys.stderr)
            print("Your default model without --model: %s" % catalog.get("default_model"))
            for i, r in enumerate(rows, 1):
                price = "%.2f" % r["price"] if r["price"] is not None else "?"
                print("%d. %-22s %6s credits/1M tokens  %s" % (i, r["id"], price, r["reason"]))
            return 0
        if args.cmd == "doctor":
            catalog, note = get_catalog(env, args.refresh)
            if note:
                print("frugal: %s; cannot check what your account allows" % note, file=sys.stderr)
                return 2
            lines, code = doctor(catalog, load_json(EVIDENCE) or {}, env, os.getcwd())
            print("\n".join(lines))
            return code
        model, reason, notes = pick(env, args.refresh)
        for note in notes:
            print("frugal: " + note, file=sys.stderr)
        if args.cmd == "pick":
            print(model)
            return 0
        text = agent_text(model, agent_body(), time.strftime("%Y-%m-%d"))
        if args.out:
            out = pathlib.Path(args.out)
        elif args.user:
            home = pathlib.Path(env.get("COPILOT_HOME") or pathlib.Path.home() / ".copilot")
            out = home / "agents" / (AGENT_NAME + ".agent.md")
        else:
            sys.stdout.write(text)
            return 0
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        print("wrote %s (model %s: %s)" % (out, model, reason))
        return 0
    except RuntimeError as error:
        print("frugal_models: %s" % error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
