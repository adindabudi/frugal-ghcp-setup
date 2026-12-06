#!/usr/bin/env python3
"""Tiny decision-model client for the harness tools (TypeSafe System One wire format).

A decision model returns typed answers and probabilities, never text. Two ways to run one, both configured with
environment variables (nothing is hard-coded):

  Microsoft-Decision-1.1 (or 1) on Microsoft Foundry (the default; Microsoft Entra ID, no API key)
    DECISION_ENDPOINT      https://<resource>.services.ai.azure.com
    DECISION_DEPLOYMENT    the deployment name (sent as the request "model"), for example mai-decision-1.1
    DECISION_SUBSCRIPTION  optional: subscription whose Azure CLI account issues the token
    DECISION_TOKEN         optional: a ready Entra token for https://cognitiveservices.azure.com
  The Azure CLI's token is sent only to an Azure AI endpoint (*.services.ai.azure.com, *.cognitiveservices.azure.com,
  *.openai.azure.com); any other endpoint needs DECISION_API_KEY.

  Your own decision model that speaks the same contract, for example TypeSafe's Jev (API key)
    DECISION_ENDPOINT      https://api.typesafe.ai
    DECISION_PATH          /v1/systemone
    DECISION_DEPLOYMENT    jev-latest
    DECISION_API_KEY       the key, sent as "Authorization: Bearer <key>"
    DECISION_AUTH_HEADER   optional: carry the key in another header instead, for example api-key (sent as is)

  DECISION_CACHE_DIR       optional: where answers and the token are cached (default ~/.cache/frugal-ghcp-setup)

Answers are cached by request hash, so repeated runs on the same input are reproducible and free. The key is never cached.
"""
from __future__ import annotations

import email.utils
import hashlib
import http.client
import json
import os
import pathlib
import shutil
import stat
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

SCOPE_RESOURCE = "https://cognitiveservices.azure.com"
PATH = "/providers/microsoft/v1/systemone"  # the Foundry route
# The Entra token from the Azure CLI goes to Azure AI endpoints only: sent anywhere else it would hand out your Azure
# sign-in. Another endpoint takes DECISION_API_KEY, or a DECISION_TOKEN you set on purpose.
AZURE_AI_HOSTS = (".services.ai.azure.com", ".cognitiveservices.azure.com", ".openai.azure.com",
                  ".cognitiveservices.azure.us", ".openai.azure.us", ".cognitiveservices.azure.cn", ".openai.azure.cn")


class DecisionError(RuntimeError):
    pass


def _cache_dir():
    base = pathlib.Path(os.environ.get("DECISION_CACHE_DIR") or pathlib.Path.home() / ".cache" / "frugal-ghcp-setup")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    return base


def private_folder(name):
    """A folder in the temp folder for this user's hook logs, or None. On Linux and macOS the temp folder is shared, so
    the name carries the user id, and a folder someone else made there first (or a link) is not used."""
    if os.name == "nt":
        folder = pathlib.Path(tempfile.gettempdir()) / name
        folder.mkdir(exist_ok=True)
        return folder
    folder = pathlib.Path(tempfile.gettempdir()) / ("%s-%d" % (name, os.getuid()))
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        pass
    info = os.lstat(folder)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return None
    return folder


def append_line(path, line):
    """Append one line to a log file that only this user can read, without following a link at its name."""
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def write_private(path, text):
    """Write a file only this user can read, whole or not at all: a hook killed mid-write leaves no half answer."""
    path = pathlib.Path(path)
    tmp = path.with_name("%s.%d.tmp" % (path.name, os.getpid()))
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(str(tmp), flags, 0o600), "w", encoding="utf-8") as handle:
        if hasattr(os, "fchmod"):
            os.fchmod(handle.fileno(), 0o600)
        handle.write(text)
    os.replace(str(tmp), str(path))


def retry_after(value, default):
    """Seconds to wait from a Retry-After header, a number or an HTTP date; the default when it is neither."""
    if not value:
        return default
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        return max(0.0, email.utils.parsedate_to_datetime(value).timestamp() - time.time())
    except (TypeError, ValueError, IndexError, OverflowError):
        return default


def _settings():
    endpoint = os.environ.get("DECISION_ENDPOINT", "").rstrip("/")
    deployment = os.environ.get("DECISION_DEPLOYMENT", "")
    if not endpoint or not deployment:
        raise DecisionError("set DECISION_ENDPOINT and DECISION_DEPLOYMENT (see the top of optional/hooks/scripts/decision.py)")
    path = os.environ.get("DECISION_PATH") or PATH
    return endpoint, deployment, path if path.startswith("/") else "/" + path


def _auth_headers(timeout=None):
    where = urllib.parse.urlsplit(os.environ.get("DECISION_ENDPOINT", ""))
    if where.scheme != "https" and where.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise DecisionError("DECISION_ENDPOINT must be an https URL: a key or token is never sent over plain http")
    key = os.environ.get("DECISION_API_KEY")
    if key:
        header = os.environ.get("DECISION_AUTH_HEADER") or "Authorization"
        return {header: "Bearer " + key if header.lower() == "authorization" else key}
    if not os.environ.get("DECISION_TOKEN") and not (where.hostname or "").lower().endswith(AZURE_AI_HOSTS):
        raise DecisionError("%s is not an Azure AI endpoint, so your Azure sign-in is not sent there: set "
                            "DECISION_API_KEY for it" % (where.hostname or "DECISION_ENDPOINT"))
    return {"Authorization": "Bearer " + _token(timeout)}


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


def _token(timeout=None):
    if os.environ.get("DECISION_TOKEN"):
        return os.environ["DECISION_TOKEN"]
    cache = _cache_dir() / "token.json"
    sub = os.environ.get("DECISION_SUBSCRIPTION", "")
    try:
        cached = json.loads(cache.read_text())
        if cached.get("sub") == sub and cached["expires_on"] - 300 > time.time():
            return cached["token"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    az = find_program("az")
    if not az:
        raise DecisionError("sign in with the Azure CLI (az login) or set DECISION_TOKEN")
    cmd = [az, "account", "get-access-token", "--resource", SCOPE_RESOURCE, "--output", "json"]
    if sub:
        cmd += ["--subscription", sub]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise DecisionError("az did not issue a token within %g s" % timeout) from None
    if out.returncode != 0:
        raise DecisionError("az could not issue a token: %s" % out.stderr.strip()[:200])
    try:
        data = json.loads(out.stdout)
        token, expires = data["accessToken"], float(data.get("expires_on") or time.time() + 1800)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise DecisionError("az printed no token") from None
    # owner-only from the start, not after the token is in it
    write_private(cache, json.dumps({"sub": sub, "token": token, "expires_on": expires}))
    return token


def decide(state, questions, *, timeout=30.0, use_cache=True, retries=3, budget=None):
    """POST one System One request; returns the `answers` dict. Questions about one state go in one request.

    `timeout` limits each attempt. `budget` limits the whole call in seconds: the token, every attempt and the waits
    between them. A hook needs it: Copilot runs the tool with no check at all when a hook outlives its timeoutSec, so
    past the budget this raises DecisionError and the hook's own fallback decides in time."""
    endpoint, deployment, path = _settings()
    body = {"model": deployment, "state": state, "questions": questions}
    # the default route keeps the original key, so answers cached by earlier runs stay valid
    material = [endpoint, body] if path == PATH else [endpoint, path, body]
    key = hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()
    cache = _cache_dir() / ("answers-" + key + ".json")
    if use_cache and cache.exists():
        try:
            return json.loads(cache.read_text())
        except (OSError, ValueError):
            pass  # a file a killed run left half written: ask again
    data = json.dumps(body).encode("utf-8")
    deadline = None if budget is None else time.monotonic() + budget

    def time_for_next_step():
        if deadline is None:
            return timeout
        left = deadline - time.monotonic()
        if left <= 0:
            raise DecisionError("no answer within the %g s budget" % budget)
        return min(timeout, left)

    def wait_before_retry(seconds, error):
        if deadline is not None and time.monotonic() + seconds >= deadline:
            raise DecisionError("%s; no time left to retry within the %g s budget" % (error, budget))
        time.sleep(seconds)

    for attempt in range(retries + 1):
        request = urllib.request.Request(endpoint + path, data=data, method="POST",
                                         headers={"Content-Type": "application/json", "Accept": "application/json"})
        for name, value in _auth_headers(time_for_next_step()).items():
            request.add_unredirected_header(name, value)  # not sent on to wherever a redirect points
        try:
            with urllib.request.urlopen(request, timeout=time_for_next_step()) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            if error.code in (408, 429, 500, 502, 503, 504) and attempt < retries:
                wait_before_retry(retry_after(error.headers.get("Retry-After"), 2 ** attempt), "HTTP %d" % error.code)
                continue
            raise DecisionError("HTTP %d: %s" % (error.code, error.read().decode("utf-8", "replace")[:300]))
        except (urllib.error.URLError, TimeoutError, http.client.HTTPException, OSError) as error:
            # a connection that drops while the answer is read surfaces as RemoteDisconnected, not as URLError
            if attempt < retries:
                wait_before_retry(2 ** attempt, "network error: %s" % error)
                continue
            raise DecisionError("network error: %s" % error)
        try:  # a proxy or a captive portal can answer 200 with a page of its own
            answers = json.loads(raw)["answers"]
            if not isinstance(answers, dict):
                raise TypeError("answers is not an object")
        except (ValueError, KeyError, TypeError) as error:
            raise DecisionError("the answer is not the decision model's JSON (%s)" % str(error)[:80]) from None
        if use_cache:
            try:
                write_private(cache, json.dumps(answers))
            except OSError:
                pass
        return answers


def noul(answers, qid):
    return float(answers[qid]["noul"])


def score(answers, qid):
    return float(answers[qid]["score"])


def choice(answers, qid):
    a = answers[qid]
    return a["choice"], float(a["confidence"]), {k: float(v) for k, v in a["probabilities"].items()}
