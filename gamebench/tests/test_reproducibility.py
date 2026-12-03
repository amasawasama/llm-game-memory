"""Tests of research-critical controls, using no network requests."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from gamebench.common import Reply
from gamebench.config import validate, plan
from gamebench.cfr import train, Tree
from gamebench.games.leduc import Leduc
from gamebench.opponents import distribution, leduc_equity
from gamebench.runner import Runner, CallLimit
from gamebench.storage import generate_bank, load_bank, read_rows
from gamebench.tests.test_experiments import config


class ReproducibilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_cfr_improves_and_best_responses_are_information_consistent(self):
        early, late = train(1), train(200)
        self.assertLess(
            late["quality"]["exploitability"], early["quality"]["exploitability"]
        )
        self.assertLess(late["quality"]["exploitability"], 0.05)
        for probs in late["policy"].values():
            self.assertAlmostEqual(sum(probs.values()), 1)
            self.assertTrue(all(p >= 0 for p in probs.values()))
        tree = Tree()
        uniform = {
            key: {a: 1 / len(tree.nodes[ids[0]][1]) for a in tree.nodes[ids[0]][1]}
            for key, ids in tree.infos.items()
        }
        quality = tree.quality(uniform)
        self.assertGreater(quality["nash_conv"], 0)
        self.assertGreaterEqual(min(quality["best_response_returns"]), 0)

    def test_style_changes_only_weak_card_aggression(self):
        low, high = {"kind": "style", "bluff": 0.1}, {"kind": "style", "bluff": 0.6}
        seen_weak = False
        for seed in range(50):
            game = Leduc(seed)
            view = game.observe(0)
            a, b = distribution(view, low), distribution(view, high)
            if leduc_equity(view) < 0.5:
                seen_weak = True
                self.assertAlmostEqual(a["bet"], 0.1)
                self.assertAlmostEqual(b["bet"], 0.6)
            else:
                self.assertEqual(a, b)
        self.assertTrue(seen_weak)

    def test_bank_reused_across_models_and_tampering_rejected(self):
        c = config("shared")
        c["history_lengths"] = [5]
        c["conditions"] = ["history"]
        bank = self.root / "bank.json"
        generate_bank(c, bank)
        other = deepcopy(c)
        other["models"] = {"changed": {"provider": "local", "model": "random"}}
        self.assertEqual(load_bank(bank, c), load_bank(bank, other))
        c["history_bank"] = str(bank)
        Runner(c, self.root / "run").run()
        for call in read_rows(self.root / "run" / "calls.jsonl"):
            self.assertEqual(len(call["payload"]["previous_games"]), 5)
        body = json.loads(bank.read_text())
        body["records"][0]["records"] = []
        bank.write_text(json.dumps(body))
        with self.assertRaises(ValueError):
            load_bank(bank, c)

    def test_resume_reconstructs_memory_without_repeating_successful_requests(self):
        c = config()
        out = self.root / "run"
        runner = Runner(c, out)
        original = runner.clients["one"].generate
        count = 0

        def interrupted(*a, **kw):
            nonlocal count
            count += 1
            if count == 4:
                raise RuntimeError("simulated interruption")
            return original(*a, **kw)

        runner.clients["one"].generate = interrupted
        with self.assertRaises(RuntimeError):
            runner.run()
        before = read_rows(out / "calls.jsonl")
        Runner(c, out, resume=True).run()
        after = read_rows(out / "calls.jsonl")
        successes = [
            (r["case_id"], r["step"], r["purpose"])
            for r in after
            if r["status"] == "ok"
        ]
        self.assertEqual(len(successes), len(set(successes)))
        self.assertGreater(len(after), len(before))
        fresh = self.root / "fresh"
        Runner(c, fresh).run()

        def projection(path):
            return [
                (r["case_id"], r["return"], r["history_hash"])
                for r in read_rows(path / "games.jsonl")
            ]

        self.assertEqual(projection(out), projection(fresh))

    def test_truncation_never_becomes_illegal_action_penalty(self):
        c = config()
        runner = Runner(c, self.root / "truncated")

        class Truncated:
            def generate(self, *a, **kw):
                return Reply("", completion_metadata={"status": "incomplete"})

        runner.clients["one"] = Truncated()
        with self.assertRaises(RuntimeError):
            runner.run()
        self.assertEqual(read_rows(self.root / "truncated" / "games.jsonl"), [])
        self.assertEqual(
            read_rows(self.root / "truncated" / "failures.jsonl")[0]["type"],
            "output_truncated",
        )

    def test_token_budget_stops_before_network(self):
        c = config()
        c["models"] = {
            "one": {"provider": "openai", "model": "mock", "api_key_env": "TEST_KEY"}
        }
        c["max_total_tokens"] = 1
        runner = Runner(c, self.root / "budget")
        with patch.dict("os.environ", {"TEST_KEY": "dummy"}):
            with patch.object(runner.clients["one"], "generate") as generate:
                with self.assertRaises(CallLimit):
                    runner.run()
                generate.assert_not_called()
        self.assertEqual(read_rows(self.root / "budget" / "games.jsonl"), [])

    def test_uncertain_api_request_is_not_resent_on_resume(self):
        c = config()
        c["models"] = {
            "one": {"provider": "openai", "model": "mock", "api_key_env": "TEST_KEY"}
        }
        out = self.root / "uncertain"
        runner = Runner(c, out)
        with patch.dict("os.environ", {"TEST_KEY": "dummy"}):
            with patch.object(
                runner.clients["one"], "generate", side_effect=OSError("lost response")
            ):
                with self.assertRaises(OSError):
                    runner.run()
            resumed = Runner(c, out, resume=True)
            with patch.object(resumed.clients["one"], "generate") as generate:
                with self.assertRaisesRegex(RuntimeError, "Uncertain API"):
                    resumed.run()
                generate.assert_not_called()

    def test_partial_jsonl_tail_is_repaired_but_middle_corruption_rejected(self):
        path = self.root / "log.jsonl"
        path.write_bytes(b'{"ok":1}\n{"broken"')
        self.assertEqual(read_rows(path, repair=True), [{"ok": 1}])
        self.assertEqual(path.read_bytes(), b'{"ok":1}\n')
        path.write_bytes(b'broken\n{"ok":1}\n')
        with self.assertRaises(ValueError):
            read_rows(path, repair=True)

    def test_money_guard_requires_prices_and_stops_before_request(self):
        c = config()
        c["models"] = {
            "one": {"provider": "openai", "model": "mock", "api_key_env": "TEST_KEY"}
        }
        c["max_estimated_usd"] = 0.000001
        with self.assertRaises(ValueError):
            validate(c)
        c["models"]["one"]["pricing"] = {
            "input_per_million": 1,
            "output_per_million": 2,
        }
        c = validate(c)
        runner = Runner(c, self.root / "money")
        with patch.dict("os.environ", {"TEST_KEY": "dummy"}):
            with patch.object(runner.clients["one"], "generate") as generate:
                with self.assertRaises(CallLimit):
                    runner.run()
                generate.assert_not_called()

    def test_successful_api_calls_are_reused_after_budget_stop(self):
        c = config()
        c["max_api_calls"] = 1
        c["models"] = {
            "one": {"provider": "openai", "model": "mock", "api_key_env": "TEST_KEY"}
        }
        out = self.root / "api_resume"

        class Legal:
            def generate(self, system, payload, **kw):
                return Reply(
                    json.dumps(
                        {"action_id": payload["current_game"]["legal_actions"][0]}
                    ),
                    usage={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                )

        first = Runner(c, out)
        first.clients["one"] = Legal()
        with patch.dict("os.environ", {"TEST_KEY": "dummy"}):
            with self.assertRaises(CallLimit):
                first.run()
            c["max_api_calls"] = 1000
            resumed = Runner(c, out, resume=True)
            resumed.clients["one"] = Legal()
            resumed.run()
        rows = read_rows(out / "calls.jsonl")
        keys = [(r["case_id"], r["step"], r["purpose"]) for r in rows]
        self.assertEqual(len(keys), len(set(keys)))
        manifest = json.loads((out / "manifest.json").read_text())
        self.assertEqual(manifest["reported_or_reserved_tokens"], 15 * len(rows))

    def test_pilot_counts(self):
        from gamebench.config import load

        a = plan(load("gamebench/configs/pilot_continual.json"))
        b = plan(load("gamebench/configs/pilot_shared.json"))
        self.assertEqual(a["evaluation_games"], 960)
        self.assertEqual(b["evaluation_games"], 120)
        self.assertEqual(b["collector_games"], 120)
