"""ghcp_usage.py cache: where a session's prompt cache broke and why, on synthetic session events."""
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import ghcp_usage as gu  # noqa: E402

T0 = 1793750000000  # epoch ms
RATES = [{"tokenType": "cache_read", "batchSize": 1000000, "costPerBatch": 1000000000},
         {"tokenType": "cache_write", "batchSize": 1000000, "costPerBatch": 12500000000}]


def stamp(ms):
    return gu.dt.datetime.fromtimestamp(ms / 1000.0, gu.dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:23] + "Z"


def call(at, inp, read, initiator="agent", model="gpt-6-luna", tools=(76, 10804), effort="medium"):
    usage = {"model": model, "inputTokens": inp, "cacheReadTokens": read, "cacheWriteTokens": inp - read,
             "outputTokens": 100, "duration": 1000, "initiator": initiator, "interactionType": "conversation-agent",
             "cacheTtlSeconds": 1800, "reasoningEffort": effort, "availableToolCount": tools[0],
             "toolTokenCount": tools[1], "copilotUsage": {"tokenDetails": RATES, "totalNanoAiu": 1}}
    return {"type": "session.usage_record", "timestamp": stamp(at), "data": {"usage": usage}}


def checkpoint(at, workspace):
    segments = [{"segment": "identity_preamble", "hash": "a", "tokens": 10},
                {"segment": "workspace_context", "hash": workspace, "tokens": 20}]
    return {"type": "session.usage_checkpoint", "timestamp": stamp(at),
            "data": {"promptCacheBreakState": [{"models": {"gpt-6-luna": {"system_segments": segments}}}]}}


def session(events):
    root = pathlib.Path(tempfile.mkdtemp())
    folder = root / "abcd1234-0000"
    folder.mkdir()
    (folder / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return root, folder / "events.jsonl"


EVENTS = [
    call(T0, 20000, 0, initiator="user"),
    call(T0 + 10000, 60000, 20000),
    {"type": "session.compaction_complete", "timestamp": stamp(T0 + 20000),
     "data": {"success": True, "trigger": "threshold", "preCompactionTokens": 60000, "postCompactionTokens": 9000,
              "compactionTokensUsed": {"copilotUsage": {"totalNanoAiu": 500000000}}}},
    call(T0 + 30000, 30000, 5000),
    checkpoint(T0 + 40000, "w1"),
    call(T0 + 3700000, 35000, 0, initiator="user"),
    checkpoint(T0 + 3710000, "w2"),
    call(T0 + 3720000, 36000, 1000, model="claude-haiku-5.5"),
    call(T0 + 3730000, 37000, 36000, model="claude-haiku-5.5"),
]


class CacheBreaks(unittest.TestCase):
    def setUp(self):
        self.root, path = session(EVENTS)
        self.calls, self.marks, self.checkpoints, self.compactions = gu.read_cache_events(str(path))
        self.breaks = gu.cache_breaks(self.calls, self.marks, self.checkpoints)

    def test_each_cause(self):
        self.assertEqual(len(self.calls), 6)
        self.assertEqual([b["causes"] for b in self.breaks],
                         [["compaction"], ["ttl-expired", "system-prompt"], ["model-switch"]])
        self.assertEqual(self.breaks[1]["segments"], ["workspace_context"])
        self.assertEqual([b["initiator"] for b in self.breaks], ["agent", "user", "agent"])

    def test_rebuilt_tokens_and_extra_credits(self):
        first = self.breaks[0]
        self.assertEqual(first["rebuilt"], 25000)  # min(60000, 30000) - 5000
        self.assertAlmostEqual(first["extra"], 25000 * 11.5 / 1e6)  # written at 12.5 instead of read at 1 per 1M
        self.assertAlmostEqual(self.breaks[1]["idle_s"], 3670.0)

    def test_a_small_loss_is_not_a_break(self):
        self.assertNotIn(gu.ts_ms(EVENTS[-1]["timestamp"]), [b["at"] for b in self.breaks])

    def test_compactions(self):
        self.assertEqual(len(self.compactions), 1)
        self.assertAlmostEqual(self.compactions[0]["credits"], 0.5)

    def test_report(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = gu.main(["--cli-root", str(self.root), "cache", "abcd"])
        text = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("3 cache breaks", text)
        self.assertIn("ttl-expired, system-prompt (workspace_context)", text)
        self.assertIn("After a pause longer than 30 minutes, start a new chat", text)
        self.assertIn("Pick the model before the first message", text)
        self.assertIn("compactions: 1 (1 automatic, 0 failed)", text)

    def test_unknown_session(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(gu.main(["--cli-root", str(self.root), "cache", "ffff"]), 1)
        self.assertIn("no session", err.getvalue())


class Signals(unittest.TestCase):
    def test_tools_effort_mode_and_resume(self):
        events = [call(T0, 50000, 0, initiator="user"),
                  call(T0 + 10000, 52000, 1000, tools=(80, 12000)),
                  call(T0 + 20000, 53000, 52000, tools=(80, 12000)),
                  call(T0 + 30000, 54000, 1000, tools=(80, 12000), effort="high"),
                  {"type": "session.mode_changed", "timestamp": stamp(T0 + 35000), "data": {"newMode": "plan"}},
                  call(T0 + 40000, 55000, 1000, tools=(80, 12000), effort="high"),
                  {"type": "session.resume", "timestamp": stamp(T0 + 45000), "data": {}},
                  call(T0 + 50000, 56000, 1000, tools=(80, 12000), effort="high")]
        _, path = session(events)
        breaks = gu.cache_breaks(*gu.read_cache_events(str(path))[:3])
        self.assertEqual([b["causes"] for b in breaks],
                         [["tools-changed"], ["reasoning-effort"], ["mode-change"], ["resume"]])

    def test_a_compaction_after_the_call_started_explains_the_next_break(self):
        events = [call(T0, 50000, 0, initiator="user"),
                  {"type": "session.compaction_complete", "timestamp": stamp(T0 + 9500), "data": {"success": True}},
                  call(T0 + 10000, 51000, 50000),
                  call(T0 + 20000, 9000, 1000)]
        _, path = session(events)
        breaks = gu.cache_breaks(*gu.read_cache_events(str(path))[:3])
        self.assertEqual([b["causes"] for b in breaks], [["compaction"]])

    def test_subagent_calls_are_left_out(self):
        sub = call(T0 + 5000, 90000, 0)
        sub["data"]["usage"]["interactionType"] = "subagent"
        _, path = session([call(T0, 50000, 0, initiator="user"), sub, call(T0 + 10000, 51000, 50000)])
        calls = gu.read_cache_events(str(path))[0]
        self.assertEqual(len(calls), 2)
        self.assertEqual(gu.cache_breaks(calls, [], []), [])


class OpenSession(unittest.TestCase):
    """A VS Code Copilot-harness session that is still open has checkpoints but no session.shutdown."""

    def priced(self, at, inp, read, nano, model="gpt-6-luna"):
        ev = call(at, inp, read, model=model)
        ev["data"]["usage"]["copilotUsage"]["totalNanoAiu"] = nano
        return ev

    def test_requests_and_models_come_from_the_usage_records(self):
        events = [{"type": "user.message", "data": {"content": "/prd-author Buat PRD"}},
                  self.priced(T0, 20000, 0, 300000000), self.priced(T0 + 5000, 30000, 20000, 200000000),
                  self.priced(T0 + 9000, 31000, 30000, 100000000, model="claude-haiku-5.5"),
                  {"type": "session.usage_checkpoint", "data": {"totalNanoAiu": 600000000}}]
        root, path = session(events)
        s = gu.parse_cli_session(str(path.parent))
        self.assertEqual(s["requests"], 3)
        self.assertAlmostEqual(s["credits"], 0.6)
        self.assertEqual(list(s["models"]), ["gpt-6-luna", "claude-haiku-5.5"])
        self.assertAlmostEqual(s["models"]["gpt-6-luna"]["credits"], 0.5)
        self.assertEqual(s["models"]["gpt-6-luna"]["requests"], 2)
        self.assertEqual(gu.main_model(s), "gpt-6-luna")

    def test_records_after_the_last_checkpoint_count(self):
        events = [self.priced(T0, 20000, 0, 300000000),
                  {"type": "session.usage_checkpoint", "data": {"totalNanoAiu": 300000000}},
                  self.priced(T0 + 5000, 30000, 20000, 200000000)]
        root, path = session(events)
        self.assertAlmostEqual(gu.parse_cli_session(str(path.parent))["credits"], 0.5)

    def test_a_shutdown_keeps_its_own_model_metrics(self):
        metrics = {"gpt-6-luna": {"requests": {"count": 7}, "usage": {"inputTokens": 1}, "totalNanoAiu": 900000000}}
        events = [self.priced(T0, 20000, 0, 300000000),
                  {"type": "session.shutdown", "data": {"totalNanoAiu": 900000000, "modelMetrics": metrics}}]
        root, path = session(events)
        s = gu.parse_cli_session(str(path.parent))
        self.assertEqual(s["requests"], 7)
        self.assertAlmostEqual(s["models"]["gpt-6-luna"]["credits"], 0.9)


if __name__ == "__main__":
    unittest.main()
