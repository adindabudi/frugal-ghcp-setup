import hashlib
import http.client
import http.server
import io
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "optional" / "hooks" / "scripts"))
import decision  # noqa: E402


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def ok_response():
    return FakeResponse(json.dumps({"answers": {"q": {"noul": 0.1}}}).encode())


class RetryTests(unittest.TestCase):
    def setUp(self):
        env = {"DECISION_ENDPOINT": "https://example.invalid", "DECISION_DEPLOYMENT": "d", "DECISION_TOKEN": "t"}
        patches = [mock.patch.dict(os.environ, env), mock.patch.object(decision.time, "sleep")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_dropped_connection_is_retried(self):
        calls = [http.client.RemoteDisconnected("closed"), ConnectionResetError("reset"), ok_response()]
        with mock.patch.object(decision.urllib.request, "urlopen", side_effect=calls) as opened:
            answers = decision.decide({"command": "ls"}, {"q": {}}, use_cache=False)
        self.assertEqual(decision.noul(answers, "q"), 0.1)
        self.assertEqual(opened.call_count, 3)

    def test_gives_up_with_a_decision_error(self):
        with mock.patch.object(decision.urllib.request, "urlopen", side_effect=http.client.RemoteDisconnected("closed")):
            with self.assertRaises(decision.DecisionError):
                decision.decide({"command": "ls"}, {"q": {}}, use_cache=False, retries=1)

    def test_a_retry_after_date_is_waited_on_not_a_crash(self):
        # proxies and Front Door send an HTTP date; float() of it used to escape as a ValueError
        busy = decision.urllib.error.HTTPError("https://example.invalid", 429, "busy",
                                               {"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}, io.BytesIO(b""))
        with mock.patch.object(decision.urllib.request, "urlopen", side_effect=[busy, ok_response()]) as opened:
            answers = decision.decide({"command": "ls"}, {"q": {}}, use_cache=False)
        self.assertEqual(decision.noul(answers, "q"), 0.1)
        self.assertEqual(opened.call_count, 2)
        self.assertEqual(decision.retry_after("7", 1), 7.0)
        self.assertEqual(decision.retry_after("soon", 4), 4)

    def test_an_answer_that_is_not_the_models_json_is_a_decision_error(self):
        for body in (b"<html>sign in to the network</html>", b'{"no": "answers"}', b'{"answers": [1]}'):
            with mock.patch.object(decision.urllib.request, "urlopen", return_value=FakeResponse(body)):
                with self.assertRaises(decision.DecisionError):
                    decision.decide({"command": "ls"}, {"q": {}}, use_cache=False)


class BudgetTests(unittest.TestCase):
    """A hook must answer before its own time limit, so `budget` caps the token, the attempts and the waits."""

    def setUp(self):
        cache = tempfile.mkdtemp(prefix="decision-cache-")
        self.addCleanup(shutil.rmtree, cache, True)
        env = {"DECISION_ENDPOINT": "https://example.invalid", "DECISION_DEPLOYMENT": "d", "DECISION_TOKEN": "t",
               "DECISION_CACHE_DIR": cache}
        patches = [mock.patch.dict(os.environ, env), mock.patch.object(decision.time, "sleep")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for name in ("DECISION_API_KEY", "DECISION_PATH"):
            os.environ.pop(name, None)

    def test_no_attempt_and_no_wait_runs_past_the_budget(self):
        with mock.patch.object(decision.urllib.request, "urlopen", side_effect=ConnectionResetError("reset")) as opened:
            with self.assertRaises(decision.DecisionError) as caught:
                decision.decide({"command": "ls"}, {"q": {}}, use_cache=False, budget=1.5)
        # the 1 s wait after the first attempt fits in 1.5 s, the 2 s wait after the second does not
        self.assertEqual(opened.call_count, 2)
        self.assertIn("budget", str(caught.exception))
        self.assertTrue(all(call.kwargs["timeout"] <= 1.5 for call in opened.call_args_list))

    def test_without_a_budget_every_retry_runs(self):
        with mock.patch.object(decision.urllib.request, "urlopen", side_effect=ConnectionResetError("reset")) as opened:
            with self.assertRaises(decision.DecisionError):
                decision.decide({"command": "ls"}, {"q": {}}, use_cache=False, retries=3)
        self.assertEqual(opened.call_count, 4)
        self.assertEqual(opened.call_args.kwargs["timeout"], 30.0)

    def test_the_azure_cli_gets_only_the_time_that_is_left(self):
        del os.environ["DECISION_TOKEN"]
        os.environ["DECISION_ENDPOINT"] = "https://r.services.ai.azure.com"
        with mock.patch.object(decision, "find_program", return_value="az"), \
                mock.patch.object(decision.subprocess, "run", side_effect=subprocess.TimeoutExpired("az", 2)) as run:
            with self.assertRaises(decision.DecisionError) as caught:
                decision.decide({"command": "ls"}, {"q": {}}, use_cache=False, budget=2)
        self.assertLessEqual(run.call_args.kwargs["timeout"], 2)
        self.assertIn("az did not issue a token", str(caught.exception))

    def test_a_cache_file_cut_short_is_asked_again(self):
        body = {"model": "d", "state": {"command": "ls"}, "questions": {"q": {}}}
        key = hashlib.sha256(json.dumps(["https://example.invalid", body], sort_keys=True).encode()).hexdigest()
        cache = pathlib.Path(os.environ["DECISION_CACHE_DIR"]) / ("answers-" + key + ".json")
        cache.write_text('{"q": {"no')
        with mock.patch.object(decision.urllib.request, "urlopen", return_value=ok_response()) as opened:
            self.assertEqual(decision.noul(decision.decide({"command": "ls"}, {"q": {}}), "q"), 0.1)
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(json.loads(cache.read_text()), {"q": {"noul": 0.1}})

    def test_a_server_that_never_answers_is_given_up_on_within_the_budget(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(8)
        self.addCleanup(server.close)
        env = {"DECISION_ENDPOINT": "http://127.0.0.1:%d" % server.getsockname()[1], "NO_PROXY": "127.0.0.1",
               "no_proxy": "127.0.0.1"}
        started = time.monotonic()
        with mock.patch.dict(os.environ, env):
            with self.assertRaises(decision.DecisionError):
                decision.decide({"command": "ls"}, {"q": {}}, use_cache=False, budget=1)
        self.assertLess(time.monotonic() - started, 5)


class BackendTests(unittest.TestCase):
    """Foundry with Entra ID is the default; a bring-your-own endpoint (TypeSafe Jev) uses an API key."""

    def setUp(self):
        cache = tempfile.mkdtemp(prefix="decision-cache-")
        self.addCleanup(shutil.rmtree, cache, True)
        base = {"DECISION_CACHE_DIR": cache, "NO_PROXY": "127.0.0.1,example.invalid", "no_proxy": "127.0.0.1,example.invalid"}
        patcher = mock.patch.dict(os.environ, base)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("DECISION_ENDPOINT", "DECISION_DEPLOYMENT", "DECISION_TOKEN", "DECISION_API_KEY",
                     "DECISION_AUTH_HEADER", "DECISION_PATH", "DECISION_SUBSCRIPTION"):
            os.environ.pop(name, None)
        sleeper = mock.patch.object(decision.time, "sleep")
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def sent(self, env, **kwargs):
        """The request decide() builds for this environment."""
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(decision.urllib.request, "urlopen", return_value=ok_response()) as opened:
            decision.decide({"command": "ls"}, {"q": {}}, use_cache=False, **kwargs)
        return opened.call_args[0][0]

    def test_default_is_the_foundry_route_with_an_entra_token(self):
        request = self.sent({"DECISION_ENDPOINT": "https://r.services.ai.azure.com/", "DECISION_DEPLOYMENT": "mai-decision-1",
                             "DECISION_TOKEN": "entra-token"})
        self.assertEqual(request.full_url, "https://r.services.ai.azure.com/providers/microsoft/v1/systemone")
        self.assertEqual(request.get_header("Authorization"), "Bearer entra-token")
        self.assertEqual(json.loads(request.data)["model"], "mai-decision-1")

    def test_an_api_key_goes_in_a_bearer_header_on_the_configured_path(self):
        with mock.patch.object(decision, "_token", side_effect=AssertionError("Entra must not be used")):
            request = self.sent({"DECISION_ENDPOINT": "https://api.example.invalid", "DECISION_PATH": "v1/systemone",
                                 "DECISION_DEPLOYMENT": "jev-latest", "DECISION_API_KEY": "k-123"})
        self.assertEqual(request.full_url, "https://api.example.invalid/v1/systemone")
        self.assertEqual(request.get_header("Authorization"), "Bearer k-123")
        self.assertEqual(json.loads(request.data)["model"], "jev-latest")

    def test_the_azure_sign_in_is_never_sent_to_an_endpoint_outside_azure(self):
        env = {"DECISION_ENDPOINT": "https://api.example.invalid", "DECISION_DEPLOYMENT": "d"}
        with mock.patch.dict(os.environ, env), mock.patch.object(decision, "_token") as token, \
                mock.patch.object(decision.urllib.request, "urlopen") as opened:
            with self.assertRaises(decision.DecisionError) as caught:
                decision.decide({"command": "ls"}, {"q": {}}, use_cache=False)
        token.assert_not_called()
        opened.assert_not_called()
        self.assertIn("DECISION_API_KEY", str(caught.exception))
        # a host that only looks like an Azure one is not one
        with mock.patch.dict(os.environ, dict(env, DECISION_ENDPOINT="https://evil-services.ai.azure.com.example")), \
                mock.patch.object(decision, "_token") as token:
            with self.assertRaises(decision.DecisionError):
                decision._auth_headers()
        token.assert_not_called()

    def test_the_key_can_travel_in_another_header(self):
        request = self.sent({"DECISION_ENDPOINT": "https://r.services.ai.azure.com", "DECISION_DEPLOYMENT": "d",
                             "DECISION_API_KEY": "k-123", "DECISION_AUTH_HEADER": "api-key"})
        self.assertEqual(request.get_header("Api-key"), "k-123")
        self.assertIsNone(request.get_header("Authorization"))

    def test_the_foundry_cache_key_is_unchanged_and_another_route_gets_its_own(self):
        env = {"DECISION_ENDPOINT": "https://r.example.invalid", "DECISION_DEPLOYMENT": "d", "DECISION_TOKEN": "t"}
        body = {"model": "d", "state": {"command": "ls"}, "questions": {"q": {}}}
        old_key = hashlib.sha256(json.dumps(["https://r.example.invalid", body], sort_keys=True).encode()).hexdigest()
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(decision.urllib.request, "urlopen", side_effect=lambda *a, **k: ok_response()):
            decision.decide({"command": "ls"}, {"q": {}})
            cache = pathlib.Path(os.environ["DECISION_CACHE_DIR"])
            self.assertTrue((cache / ("answers-" + old_key + ".json")).exists())
            with mock.patch.dict(os.environ, {"DECISION_PATH": "/v1/systemone"}):
                decision.decide({"command": "ls"}, {"q": {}})
            self.assertEqual(len(list(cache.glob("answers-*.json"))), 2)

    def test_a_bring_your_own_server_answers_over_real_http(self):
        seen = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.update(path=self.path, auth=self.headers.get("Authorization"),
                            body=json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                reply = json.dumps({"model": "jev-latest", "answers": {
                    "tone": {"type": "choice", "choice": "calm", "confidence": 0.7,
                             "probabilities": {"angry": 0.15, "calm": 0.8, "excited": 0.05}},
                    "billing": {"type": "noul", "noul": 0.98}}, "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = {"DECISION_ENDPOINT": "http://127.0.0.1:%d" % server.server_address[1], "DECISION_PATH": "/v1/systemone",
               "DECISION_DEPLOYMENT": "jev-latest", "DECISION_API_KEY": "k-123"}
        questions = {"tone": {"type": "choice", "instructions": "Tone?", "criteria": {"angry": "a", "calm": "b", "excited": "c"}},
                     "billing": {"type": "noul", "instructions": "About billing?"}}
        with mock.patch.dict(os.environ, env):
            answers = decision.decide("I was charged twice.", questions, use_cache=False)
        self.assertEqual(seen["path"], "/v1/systemone")
        self.assertEqual(seen["auth"], "Bearer k-123")
        self.assertEqual(seen["body"]["model"], "jev-latest")
        self.assertEqual(decision.noul(answers, "billing"), 0.98)
        self.assertEqual(decision.choice(answers, "tone")[0], "calm")


if __name__ == "__main__":
    unittest.main()
