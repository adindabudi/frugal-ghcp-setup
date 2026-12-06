import json
import pathlib
import sys
import tempfile
import time
import unittest

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import frugal_models  # noqa: E402

LOW = {"input": 10, "cache_read": 1, "cache_write": 12.5, "output": 50}
DOUBLE = {"input": 20, "cache_read": 2, "cache_write": 25, "output": 120}
EVIDENCE = {"models": {"gpt-6-luna": {"status": "passed", "credits_per_task": 1.73, "prices": LOW},
                       "claude-haiku-5.5": {"status": "passed", "credits_per_task": 4.0, "prices": LOW},
                       "z-1-lite": {"status": "passed", "credits_per_task": 9.0}}}


def model(mid, category="low", prices=LOW, **extra):
    return dict({"id": mid, "name": mid, "price_category": category, "enabled": True, "prices": prices}, **extra)


TODAY = [model("auto", None, None), model("gpt-6-luna"), model("claude-haiku-5.5"), model("gpt-5.6-luna", prices=DOUBLE),
         model("gpt-6.1-sol", "medium", {"input": 200, "cache_read": 10, "cache_write": 250, "output": 1000}),
         model("mai-code-2-flash", None, None, preview=True)]


def without(mid, models):
    return [m for m in models if m["id"] != mid]


class PickTest(unittest.TestCase):
    def pick(self, models, **env):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = dict(env, FRUGAL_CACHE_DIR=tmp.name)
        return frugal_models.pick(env, fetch=lambda e: {"models": models, "fetched": time.time()}, evidence=EVIDENCE)

    def test_today_the_measured_cheapest_low_cost_model_wins(self):
        self.assertEqual(self.pick(TODAY)[0], "gpt-6-luna")

    def test_a_new_version_at_the_same_price_is_taken_up_and_flagged(self):
        chosen, reason, notes = self.pick(TODAY + [model("gpt-6.1-luna")])
        self.assertEqual(chosen, "gpt-6.1-luna")
        self.assertIn("not evaluated yet", reason)
        self.assertTrue(any("gpt-6.1-luna" in n for n in notes))

    def test_a_new_version_that_costs_more_per_token_is_not_taken_up(self):
        self.assertEqual(self.pick(TODAY + [model("gpt-6.1-luna", prices=DOUBLE)])[0], "gpt-6-luna")

    def test_a_pricier_new_version_does_not_replace_a_retired_model_ahead_of_a_measured_one(self):
        models = without("gpt-6-luna", TODAY) + [model("gpt-6.1-luna", prices=DOUBLE)]
        self.assertEqual(self.pick(models)[0], "claude-haiku-5.5")

    def test_a_new_version_whose_price_cannot_be_compared_is_not_taken_up(self):
        self.assertEqual(self.pick(TODAY + [model("gpt-6.1-luna", prices=None)])[0], "gpt-6-luna")
        rows = frugal_models.rank({"models": [model("z-2-lite")]}, EVIDENCE, {})
        self.assertIn("cannot be compared", rows[0]["reason"])
        self.assertEqual(rows[0]["tier"], 2)

    def test_successors_can_be_turned_off(self):
        self.assertEqual(self.pick(TODAY + [model("gpt-6.1-luna")], FRUGAL_SUCCESSORS="0")[0], "gpt-6-luna")

    def test_when_the_measured_model_is_retired_its_successor_takes_over(self):
        self.assertEqual(self.pick(without("gpt-6-luna", TODAY) + [model("gpt-6.1-luna")])[0], "gpt-6.1-luna")

    def test_when_it_is_retired_without_successor_the_next_measured_model_wins(self):
        self.assertEqual(self.pick(without("gpt-6-luna", TODAY))[0], "claude-haiku-5.5")

    def test_an_older_version_never_counts_as_a_successor(self):
        rows = frugal_models.rank({"models": TODAY + [model("gpt-5.9-luna")]}, EVIDENCE, {})
        for mid in ("gpt-5.6-luna", "gpt-5.9-luna"):
            older = [r for r in rows if r["id"] == mid][0]
            self.assertEqual((older["tier"], older["evaluated"]), (2, False), mid)
            self.assertNotIn("newer", older["reason"])

    def test_the_price_of_a_retired_model_comes_from_the_bundled_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            snap = pathlib.Path(tmp) / "model_catalog.json"
            snap.write_text(json.dumps({"models": [model("z-1-lite")]}))
            old, frugal_models.SNAPSHOT = frugal_models.SNAPSHOT, snap
            try:
                rows = frugal_models.rank({"models": [model("z-2-lite"), model("y-1-mini", prices=DOUBLE)]}, EVIDENCE, {})
            finally:
                frugal_models.SNAPSHOT = old
        self.assertEqual(rows[0]["id"], "z-2-lite")
        self.assertIn("newer version of z-1-lite", rows[0]["reason"])

    def test_disabled_preview_auto_and_other_categories_are_never_candidates(self):
        models = [model("gpt-6-luna", enabled=False), model("x-1-flash", preview=True), model("auto", "low"),
                  model("gpt-6.1-sol", "medium"), model("y-2-mini", name="Y 2 mini (Internal only)")]
        with self.assertRaises(RuntimeError):
            self.pick(models)

    def test_only_unevaluated_models_left_the_cheapest_by_token_price_wins(self):
        models = [model("a-1-flash", prices=DOUBLE), model("b-1-mini"), model("c-1-nano", prices=None)]
        chosen, reason, notes = self.pick(models)
        self.assertEqual(chosen, "b-1-mini")
        self.assertIn("not evaluated", reason)

    def test_frugal_model_wins_without_asking_for_the_list(self):
        def fail(env):
            raise AssertionError("must not fetch")
        self.assertEqual(frugal_models.pick({"FRUGAL_MODEL": "gpt-6-sol"}, fetch=fail, evidence=EVIDENCE)[0], "gpt-6-sol")

    def test_another_price_category_can_be_chosen(self):
        self.assertEqual(self.pick(TODAY, FRUGAL_PRICE_CATEGORY="medium")[0], "gpt-6.1-sol")


class CatalogTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = {"FRUGAL_CACHE_DIR": tmp.name}
        self.calls = 0

    def fetch(self, env):
        self.calls += 1
        return {"models": TODAY, "fetched": time.time()}

    def fail(self, env):
        self.calls += 1
        raise RuntimeError("offline")

    def test_a_fresh_cache_is_used_without_asking_again(self):
        frugal_models.get_catalog(self.env, fetch=self.fetch)
        frugal_models.get_catalog(self.env, fetch=self.fetch)
        self.assertEqual(self.calls, 1)

    def test_refresh_asks_again(self):
        frugal_models.get_catalog(self.env, fetch=self.fetch)
        frugal_models.get_catalog(self.env, refresh=True, fetch=self.fetch)
        self.assertEqual(self.calls, 2)

    def test_a_stale_cache_is_refreshed_and_kept_when_offline(self):
        frugal_models.get_catalog(self.env, fetch=self.fetch)
        stale = dict(self.env, FRUGAL_CATALOG_TTL_HOURS="0")
        catalog, note = frugal_models.get_catalog(stale, fetch=self.fail)
        self.assertEqual(self.calls, 2)
        self.assertEqual(len(catalog["models"]), len(TODAY))
        self.assertIn("not refreshed", note)

    def test_offline_without_a_cache_uses_the_bundled_snapshot(self):
        catalog, note = frugal_models.get_catalog(self.env, fetch=self.fail)
        self.assertIn("bundled snapshot", note)
        self.assertTrue(any(m["id"] == "gpt-6-luna" for m in catalog["models"]))


SONNET = {"input": 300, "cache_read": 30, "cache_write": 375, "output": 1500}


class DoctorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name) / "copilot"
        self.project = pathlib.Path(tmp.name) / "project"
        self.project.mkdir()
        self.env = {"COPILOT_HOME": str(self.home)}
        self.catalog = {"default_model": "claude-sonnet-5.5",
                        "models": TODAY + [model("claude-sonnet-5.5", "high", SONNET),
                                           dict(model("gpt-6-luna-off"), enabled=False)]}

    def agent(self, where, model_field, name="Frugal"):
        path = where / (name + ".agent.md")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("---\nname: %s\ndescription: x\nmodel: %s\n---\nBody\n" % (name, model_field), encoding="utf-8")
        return path

    def run_doctor(self):
        lines, code = frugal_models.doctor(self.catalog, EVIDENCE, self.env, self.project)
        return "\n".join(lines), code

    def test_an_agent_on_the_best_model_passes(self):
        self.agent(self.home / "agents", "gpt-6-luna")
        out, code = self.run_doctor()
        self.assertEqual(code, 0)
        self.assertIn("OK ", out)

    def test_an_unavailable_model_fails_and_names_the_expensive_fallback(self):
        self.agent(self.home / "installed-plugins" / "m" / "frugal" / "com.github.copilot" / "agents", "gpt-9-luna")
        out, code = self.run_doctor()
        self.assertEqual(code, 1)
        self.assertIn("claude-sonnet-5.5", out)
        self.assertIn("x the token price of gpt-6-luna", out)

    def test_a_model_turned_off_for_the_account_fails(self):
        self.agent(self.project / ".github" / "agents", "gpt-6-luna-off")
        self.assertEqual(self.run_doctor()[1], 1)

    def test_the_display_name_counts_as_the_model(self):
        self.catalog["models"][1] = dict(self.catalog["models"][1], name="GPT-6 Luna")
        self.agent(self.home / "agents", "GPT-6 Luna")
        self.assertEqual(self.run_doctor()[1], 0)

    def test_a_list_is_judged_by_its_first_entry_only(self):
        self.agent(self.home / "agents", "['gpt-9-luna', 'gpt-6-luna']")
        out, code = self.run_doctor()
        self.assertEqual(code, 1)
        self.assertIn("WARN", out)

    def test_a_usable_but_not_best_model_is_a_note_not_a_failure(self):
        self.agent(self.home / "agents", "claude-haiku-5.5")
        out, code = self.run_doctor()
        self.assertEqual(code, 0)
        self.assertIn("NOTE", out)

    def local_marketplace(self, enabled):
        base = self.project / "repo"
        (base / ".github" / "plugin").mkdir(parents=True)
        (base / ".github" / "plugin" / "marketplace.json").write_text(json.dumps(
            {"name": "mk", "plugins": [{"name": "frugal", "source": "./plugins/frugal"}]}), encoding="utf-8")
        self.agent(base / "plugins" / "frugal" / "com.github.copilot" / "agents", "gpt-9-luna")
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "settings.json").write_text(json.dumps({
            "extraKnownMarketplaces": {"mk": {"source": {"source": "directory", "path": str(base)}}},
            "enabledPlugins": {"frugal@mk": enabled}}), encoding="utf-8")

    def test_a_plugin_from_a_local_marketplace_is_checked_where_it_lives(self):
        self.local_marketplace(True)
        out, code = self.run_doctor()
        self.assertEqual(code, 1)
        self.assertIn("repo", out)

    def test_disabled_plugins_are_not_checked(self):
        self.local_marketplace(False)
        self.agent(self.home / "installed-plugins" / "gh" / "frugal" / "agents", "gpt-9-luna")
        settings = json.loads((self.home / "settings.json").read_text(encoding="utf-8"))
        settings["enabledPlugins"]["frugal@gh"] = False
        (self.home / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        self.assertEqual(self.run_doctor()[1], 0)

    def test_other_agents_are_ignored_and_a_missing_agent_is_explained(self):
        self.agent(self.home / "installed-plugins" / "m" / "p" / "agents", "gpt-9-luna", name="Other")
        out, code = self.run_doctor()
        self.assertEqual(code, 0)
        self.assertIn("agent --user", out)


class PartsTest(unittest.TestCase):
    def test_line_and_version(self):
        self.assertEqual(frugal_models.line_and_version("gpt-6.1-luna"), ("gpt-*-luna", (6, 1)))
        self.assertEqual(frugal_models.line_and_version("gpt-6-luna"), ("gpt-*-luna", (6,)))
        self.assertEqual(frugal_models.line_and_version("claude-haiku-5.5"), ("claude-haiku-*", (5, 5)))
        self.assertEqual(frugal_models.line_and_version("gpt-7.2-nova-fast"), ("gpt-*-nova-fast", (7, 2)))
        self.assertEqual(frugal_models.line_and_version("auto"), ("auto", ()))

    def test_blended_price_weights_cache_reads_most(self):
        self.assertAlmostEqual(frugal_models.blended_price(LOW), 0.934 + 0.045 * 12.5 + 0.021 * 50)
        self.assertIsNone(frugal_models.blended_price(None))
        self.assertIsNone(frugal_models.blended_price({"input": 1}))

    def test_agent_file_is_named_frugal_and_cannot_start_subagents(self):
        text = frugal_models.agent_text("gpt-6.1-luna", "Body.\n", "2026-10-26")
        self.assertIn("\nname: Frugal\n", text)
        self.assertIn("\nmodel: gpt-6.1-luna\n", text)
        self.assertIn("\nreasoning-effort: medium\n", text)
        tools = text.split("\ntools: ", 1)[1].split("\n", 1)[0]
        self.assertNotIn("agent", tools)
        self.assertTrue(text.endswith("Body.\n"))

    def test_bundled_files_parse_and_pick_a_measured_model(self):
        evidence = json.loads((TOOLS / "model_evidence.json").read_text(encoding="utf-8"))
        snapshot = json.loads((TOOLS / "model_catalog.json").read_text(encoding="utf-8"))
        rows = frugal_models.rank(snapshot, evidence, {})
        self.assertTrue(rows and rows[0]["evaluated"])


if __name__ == "__main__":
    unittest.main()
