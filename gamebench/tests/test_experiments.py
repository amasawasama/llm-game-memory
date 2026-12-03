import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from gamebench.config import validate
from gamebench.runner import Runner, CallLimit
from gamebench.common import Reply


def config(mode="continual"):
    return validate(
        {
            "mode": mode,
            "games": ["leduc", "liars_dice"],
            "models": {
                "one": {"provider": "local", "model": "adaptive"},
                "two": {"provider": "local", "model": "heuristic"},
            },
            "opponents": {"A": "cautious", "B": "aggressive"},
            "sequences": 2,
            "games_per_sequence": 4,
            "probe_games": 2,
            "history_lengths": [0, 2],
            "bootstrap_samples": 50,
            **(
                {
                    "schedules": {
                        "AA": {"before": "A", "after": "A", "at": 2},
                        "AB": {"before": "A", "after": "B", "at": 2},
                    }
                }
                if mode == "switch"
                else {}
            ),
        }
    )


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


class ExperimentsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_shared_histories_are_identical_and_probes_never_accumulate(self):
        out = self.root / "shared"
        Runner(config("shared"), out).run()
        calls = read(out / "calls.jsonl")
        by_case = {}
        for row in calls:
            memory = row["payload"]["previous_games"]
            self.assertEqual(
                len(memory), row["checkpoint"] if row["condition"] == "history" else 0
            )
            for record in memory:
                self.assertNotIn("private_cards", record["view"])
                self.assertNotIn("dealt_public_card", record["view"])
            if row["condition"] == "history":
                key = (
                    row["game"],
                    row["opponent"],
                    row["sequence"],
                    row["seat"],
                    row["checkpoint"],
                )
                by_case.setdefault(key, memory)
                self.assertEqual(by_case[key], memory)
        games = read(out / "games.jsonl")
        for r in games:
            twins = [
                x
                for x in games
                if all(
                    x[k] == r[k]
                    for k in ["game", "opponent", "sequence", "seat", "index"]
                )
            ]
            self.assertEqual(len({x["game_seed"] for x in twins}), 1)

    def test_continual_none_keeps_current_game_but_not_past_games(self):
        out = self.root / "continual"
        Runner(config(), out).run()
        for row in read(out / "calls.jsonl"):
            memories = row["payload"]["previous_games"]
            self.assertEqual(
                len(memories), row["index"] if row["condition"] == "history" else 0
            )
            self.assertIn("events", row["payload"]["current_game"])
            self.assertNotIn("active_opponent", row["payload"])
        import csv

        with (out / "paired_gains.csv").open() as f:
            pairs = list(csv.DictReader(f))
        self.assertTrue(pairs)
        self.assertTrue(all(int(r["independent_sequences"]) == 2 for r in pairs))

    def test_switch_keeps_identity_and_resets_only_requested_condition(self):
        c = config("switch")
        c["conditions"] += ["reset_at_switch"]
        out = self.root / "switch"
        Runner(c, out).run()
        for row in read(out / "calls.jsonl"):
            self.assertEqual(row["payload"]["current_game"]["opponent_label"], "B")
            if row["schedule"] == "AB":
                self.assertEqual(
                    row["active_opponent"], "A" if row["index"] < 2 else "B"
                )
            if row["condition"] == "reset_at_switch":
                self.assertEqual(
                    len(row["payload"]["previous_games"]), row["index"] % 2
                )

    def test_repeat_local_runs_reproduce_deals_actions_returns(self):
        for path in [self.root / "one", self.root / "two"]:
            Runner(config(), path).run()

        def projection(path):
            return [
                (
                    r["case_id"],
                    r["game_seed"],
                    r["return"],
                    r["history_hash"],
                    r["player_replay"],
                )
                for r in read(path / "games.jsonl")
            ]

        self.assertEqual(projection(self.root / "one"), projection(self.root / "two"))

    def test_invalid_output_is_penalized_without_strategic_fallback(self):
        c = config()
        c["games"] = ["leduc"]
        c["models"] = {"one": c["models"]["one"]}

        class Bad:
            def generate(self, *a, **kw):
                return Reply('{"action_id":"illegal"}')

        runner = Runner(c, self.root / "bad")
        runner.clients["one"] = Bad()
        runner.run()
        for row in read(self.root / "bad" / "games.jsonl"):
            self.assertEqual(row["status"], "invalid_action")
            self.assertEqual(row["return"], -13)

    def test_diagnostics_do_not_receive_selected_action_or_truth(self):
        c = config()
        c["diagnostics"] = True
        out = self.root / "diagnostics"
        Runner(c, out).run()
        calls = read(out / "calls.jsonl")
        diags = [r for r in calls if r["purpose"] == "diagnostic"]
        self.assertTrue(diags)
        for diag in diags:
            action = next(
                r
                for r in calls
                if r["case_id"] == diag["case_id"]
                and r["step"] == diag["step"]
                and r["purpose"] == "action"
            )
            self.assertEqual(
                action["payload"]["current_game"], diag["payload"]["current_game"]
            )
            self.assertNotIn("target", diag["payload"])
            self.assertNotIn("action_id", diag["payload"])

    def test_output_directory_is_never_overwritten(self):
        out = self.root / "existing"
        out.mkdir()
        (out / "keep").write_text("original")
        with self.assertRaises(FileExistsError):
            Runner(config(), out).run()
        self.assertEqual((out / "keep").read_text(), "original")

    def test_rolling_memory_limit_is_explicit(self):
        c = config()
        c["memory_games"] = 1
        out = self.root / "rolling"
        Runner(c, out).run()
        for row in read(out / "calls.jsonl"):
            expected = min(1, row["index"]) if row["condition"] == "history" else 0
            self.assertEqual(len(row["payload"]["previous_games"]), expected)

    def test_budget_stop_preserves_partial_manifest_and_excludes_incomplete_sequences(
        self,
    ):
        import csv

        c = config()
        c["games"] = ["liars_dice"]
        c["max_api_calls"] = 1
        c["models"] = {
            "one": {"provider": "openai", "model": "test", "api_key_env": "TEST_KEY"}
        }

        class AlwaysChallenge:
            def generate(self, system, payload, **kwargs):
                legal = payload["current_game"]["legal_actions"]
                return Reply(
                    json.dumps(
                        {
                            "action_id": "challenge"
                            if "challenge" in legal
                            else legal[-1]
                        }
                    )
                )

        out = self.root / "partial"
        runner = Runner(c, out)
        runner.clients["one"] = AlwaysChallenge()
        with patch.dict("os.environ", {"TEST_KEY": "test-only"}):
            with self.assertRaises(CallLimit):
                runner.run()
        manifest = json.loads((out / "manifest.json").read_text())
        self.assertEqual(manifest["status"], "partial")
        self.assertEqual(manifest["api_calls"], 1)
        with (out / "summary.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertTrue(rows)
        self.assertTrue(all(r["mean_return"] == "" for r in rows))
        self.assertTrue(all(int(r["independent_sequences"]) == 0 for r in rows))

    def test_validation_catches_prompt_overrides_and_unknown_flags(self):
        c = config()
        c["unknown"] = True
        with self.assertRaises(ValueError):
            validate(c)
        c = config()
        c["models"]["one"] = {
            "provider": "openai",
            "model": "test",
            "options": {"tools": []},
        }
        with self.assertRaises(ValueError):
            validate(c)
        c = config()
        c["conditions"] = ["reset_at_switch"]
        with self.assertRaises(ValueError):
            validate(c)


if __name__ == "__main__":
    unittest.main()
