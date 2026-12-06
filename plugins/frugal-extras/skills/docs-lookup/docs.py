#!/usr/bin/env python3
"""Current library and Microsoft docs over plain HTTPS, with no MCP tool schemas in the chat.

    python3 docs.py learn "azure container apps scale rules"            # Microsoft Learn search
    python3 docs.py learn-code "cosmos db change feed" --lang python    # Microsoft code samples
    python3 docs.py learn-fetch https://learn.microsoft.com/azure/...   # one page as markdown
    python3 docs.py lib fastapi "dependency injection with yield"       # find a Context7 library ID
    python3 docs.py c7 /websites/fastapi_tiangolo "dependency with yield" --tokens 1500
    python3 docs.py project fastapi "dependency with yield"             # the docs for the version this project pins

Output is capped (--max-chars, default 6000) so a lookup cannot flood the context window.
CONTEXT7_API_KEY is optional; set it in the environment for higher Context7 rate limits.
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stack_detect  # noqa: E402

LEARN_MCP = "https://learn.microsoft.com/api/mcp"
C7 = "https://context7.com/api/v2"
UA = {"User-Agent": "frugal-ghcp-setup/docs-lookup"}


def http(url, data=None, headers=None, timeout=60):
    headers = {**UA, **(headers or {})}
    req = urllib.request.Request(url, data=data, headers={k: v for k, v in headers.items() if k != "Authorization"})
    if "Authorization" in headers:
        req.add_unredirected_header("Authorization", headers["Authorization"])  # not sent on to a redirect target
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "replace")


def learn_tool(name, arguments):
    """Microsoft Learn's MCP endpoint, called as plain JSON-RPC: same data, no schemas in context."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": name, "arguments": arguments}}).encode()
    raw = http(LEARN_MCP, body, {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    payload = next((line[5:].strip() for line in raw.splitlines() if line.startswith("data:")), raw)
    result = json.loads(payload).get("result", {})
    text = "\n".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
    try:
        items = json.loads(text).get("results", [])
    except (ValueError, AttributeError):
        return text
    out = []
    for it in items:
        head = "## %s\n%s" % (it.get("title", ""), it.get("contentUrl") or it.get("link") or it.get("url") or "")
        out.append(head.strip() + "\n" + (it.get("content") or it.get("codeSnippet") or "").strip())
    return "\n\n".join(out)


def c7_headers():
    key = (os.environ.get("CONTEXT7_API_KEY") or "").strip()
    if any(ch in key for ch in "\r\n"):
        raise SystemExit("CONTEXT7_API_KEY holds a line break; set it again")  # an error message would show the key
    return {"Authorization": "Bearer " + key} if key else {}


def c7_search(name, query):
    url = "%s/libs/search?%s" % (C7, urllib.parse.urlencode({"libraryName": name, "query": query}))
    return json.loads(http(url, headers=c7_headers())).get("results", [])


def c7_libs(name, query):
    return "\n".join("%s  | %s | trust %s | snippets %s | updated %s" % (
        r.get("id"), r.get("title"), r.get("trustScore"), r.get("totalSnippets"), (r.get("lastUpdateDate") or "")[:10])
        for r in c7_search(name, query)[:6])


def c7_docs(library_id, query, tokens):
    url = "%s/context?%s" % (C7, urllib.parse.urlencode({"libraryId": library_id, "query": query, "tokens": tokens}))
    return http(url, headers=c7_headers())


def numbers(text):
    """The first version-like run of numbers in a tag, id or version: 'v15.1.8' -> (15, 1, 8), 'boot_3_4' -> (3, 4)."""
    match = re.search(r"(?<![\d.])(\d+)(?:[._](\d+))?(?:[._](\d+))?", text or "")
    return tuple(int(x) for x in match.groups() if x is not None) if match else ()


def closeness(candidate, version):
    """How many leading parts of the two versions agree: 0 (none) to 3 (same major.minor.patch)."""
    same = 0
    for a, b in zip(numbers(candidate), numbers(version)):
        if a != b:
            break
        same += 1
    return same


def pick_library(results, version):
    """The Context7 library, with a version tag when one fits, closest to the version the project pins.

    Candidates are the version tags of the top results (`/org/project/<tag>`) and results whose id carries a version
    (`.../spring-boot_3_4`). The best fit wins, a release before a prerelease; the unversioned top result is the fallback
    and is marked `latest-only`. `base` is the library without a tag, to fall back to when the tag has no matching docs."""
    best = None
    for rank, result in enumerate(results[:6]):
        trust = result.get("trustScore") or 0
        for tag in result.get("versions") or []:
            fit = closeness(tag, version)
            released = not re.search(r"canary|alpha|beta|rc\d*|next|nightly|preview|dev|snapshot|branch", tag, re.I)
            if fit and "branch" not in tag and (best is None or (fit, released, trust, -rank) > best[0]):
                best = ((fit, released, trust, -rank), "%s/%s" % (result["id"], tag), tag, result)
        tail = re.findall(r"(?<![\d.])\d+[._]\d+(?:[._]\d+)?(?![\d])", result["id"].rsplit("/", 1)[-1])
        fit = closeness(tail[-1], version) if tail else 0
        if fit and (best is None or (fit, True, trust, -rank) > best[0]):
            best = ((fit, True, trust, -rank), result["id"], tail[-1], result)
    if best:
        label = {3: "exact", 2: "same major.minor", 1: "same major"}[best[0][0]]
        return {"id": best[1], "match": label, "tag": best[2], "title": best[3].get("title"), "base": best[3]["id"]}
    top = results[0] if results else None
    return {"id": top["id"], "match": "latest-only", "tag": None, "title": top.get("title"), "base": top["id"]} if top else None


def project_docs(library, query, tokens, project="."):
    """Docs for `library` at the version this project pins (from its manifests and lockfiles)."""
    hit = stack_detect.find_dependency(stack_detect.detect(project), library)
    version = (hit[1]["version"] or stack_detect.first_version(hit[1]["declared"])) if hit else None
    pick = pick_library(c7_search(library, query), version)
    if not pick:
        return "no Context7 library found for %r" % library
    seen = "%s %s" % (hit[1]["name"], version) if hit and version else "not found in this project's manifests"
    head = "# Context7 %s (%s; this project: %s)" % (pick["id"], pick["match"], seen)
    try:
        body = c7_docs(pick["id"], query, tokens)
    except urllib.error.HTTPError:
        if pick["base"] == pick["id"]:
            raise
        head = "# Context7 %s (no docs for tag %s matched this question; this is the library's current docs; this project: %s)" % (
            pick["base"], pick["tag"], seen)
        body = c7_docs(pick["base"], query, tokens)
    if pick["match"] == "latest-only" and version:
        head += "\n# No docs tagged for this version: they describe the newest release; check what changed since %s." % version
    return head + "\n\n" + body


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--max-chars", type=int, default=6000)
    ap = argparse.ArgumentParser(description="Docs lookup without MCP")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("learn", parents=[common]); s.add_argument("query")
    s = sub.add_parser("learn-code", parents=[common]); s.add_argument("query"); s.add_argument("--lang", default="")
    s = sub.add_parser("learn-fetch", parents=[common]); s.add_argument("url")
    s = sub.add_parser("lib", parents=[common]); s.add_argument("name"); s.add_argument("query", nargs="?", default="")
    s = sub.add_parser("c7", parents=[common]); s.add_argument("library_id"); s.add_argument("query"); s.add_argument("--tokens", type=int, default=2000)
    s = sub.add_parser("project", parents=[common]); s.add_argument("library"); s.add_argument("query")
    s.add_argument("--tokens", type=int, default=2000); s.add_argument("--project", default=".")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "learn":
            text = learn_tool("microsoft_docs_search", {"query": a.query})
        elif a.cmd == "learn-code":
            args = {"query": a.query}
            if a.lang:
                args["language"] = a.lang
            text = learn_tool("microsoft_code_sample_search", args)
        elif a.cmd == "learn-fetch":
            text = learn_tool("microsoft_docs_fetch", {"url": a.url})
        elif a.cmd == "lib":
            text = c7_libs(a.name, a.query or a.name)
        elif a.cmd == "project":
            text = project_docs(a.library, a.query, a.tokens, a.project)
        else:
            text = c7_docs(a.library_id, a.query, a.tokens)
    except Exception as exc:  # network errors should read as one line, not a traceback
        print("docs lookup failed: %s" % exc, file=sys.stderr)
        return 1
    if len(text) > a.max_chars:
        text = text[: a.max_chars] + "\n\n[truncated at %d chars; narrow the query or raise --max-chars]" % a.max_chars
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
