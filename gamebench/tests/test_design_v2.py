"""Offline contracts for crossed trajectories and source-backed switch branches."""

from copy import deepcopy
import csv
import json
from pathlib import Path
import tempfile
import unittest

from gamebench.config import validate, plan, load
from gamebench.datasets import import_histories
from gamebench.protocol import game_seed
from gamebench.runner import Runner
from gamebench.storage import atomic_json, read_rows, load_bank
from gamebench.crossed import compare_runs


class DesignV2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.source = cls.root / "continual"
        cls.c = validate(
            {
                "design_version": "v2",
                "mode": "continual",
                "games": ["leduc"],
                "models": {
                    m: {"provider": "local", "model": m}
                    for m in ("heuristic", "random", "adaptive")
                },
                "opponents": {
                    "low_bluff": {
                        "kind": "style",
                        "bluff": 0.1,
                        "support_target": 0.85,
                    },
                    "high_bluff": {
                        "kind": "style",
                        "bluff": 0.6,
                        "support_target": 0.35,
                    },
                },
                "conditions": ["none", "history"],
                "sequences": 3,
                "games_per_sequence": 6,
                "bootstrap_samples": 30,
            }
        )
        Runner(cls.c, cls.source).run()
        cls.shared = deepcopy(cls.c)
        cls.shared.update(
            mode="shared",
            conditions=["history"],
            history_lengths=[5],
            probe_games=5,
            history_bank=str(cls.root / "bank.json"),
        )
        cls.shared = validate(cls.shared)
        cls.source_plan = {
            "schema": "history-source-plan-v2",
            "histories": [
                {"id": f"H{i + 1}", "run": str(cls.source), "model": m, "sequence": i}
                for i, m in enumerate(cls.c["models"])
            ],
        }
        cls.plan_path = cls.root / "sources.json"
        atomic_json(cls.plan_path, cls.source_plan)
        import_histories(
            cls.shared,
            cls.plan_path,
            cls.shared["history_bank"],
            allow_local_fixtures=True,
        )
        cls.shared_out = cls.root / "shared"
        Runner(cls.shared, cls.shared_out).run()
        cls.switch = deepcopy(cls.c)
        cls.switch.update(
            mode="switch",
            reuse_from={m: str(cls.source) for m in cls.c["models"]},
            schedules={
                f"{a}_to_{b}": {"before": a + "_bluff", "after": b + "_bluff", "at": 3}
                for a in ("low", "high")
                for b in ("low", "high")
            },
        )
        cls.switch = validate(cls.switch)
        cls.switch_out = cls.root / "switch"
        Runner(cls.switch, cls.switch_out).run()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_source_settings_seed_matching_and_common_probe_pool(self):
        c = self.c
        self.assertEqual(
            game_seed(c, "leduc", 0, 0, "low_bluff"),
            game_seed(c, "leduc", 0, 0, "high_bluff"),
        )
        self.assertNotEqual(
            game_seed(c, "leduc", 0, 0, "low_bluff"),
            game_seed(c, "leduc", 1, 0, "low_bluff"),
        )
        for h in range(3):
            self.assertEqual(
                game_seed(self.shared, "leduc", h, 2, "low_bluff", "probe"),
                game_seed(self.shared, "leduc", 0, 2, "high_bluff", "probe"),
            )
        self.assertNotEqual(
            game_seed(self.shared, "leduc", 0, 0, "low_bluff", "probe"),
            game_seed(c, "leduc", 0, 0, "low_bluff"),
        )

    def test_trajectory_has_no_reasons_or_early_hidden_reveals(self):
        for r in read_rows(self.source / "games.jsonl"):
            replay = r["player_replay"]
            self.assertIn("steps", replay)
            self.assertEqual(
                set(replay) - {"status", "penalized_return"},
                {"view", "steps", "net_return"},
            )
            for step in replay["steps"]:
                self.assertEqual(set(step), {"before", "after", "actor", "action"})
                self.assertNotIn("revealed_cards", step["before"])
                self.assertNotIn("private_cards", step["before"])
                if step["actor"] == r["seat"]:
                    self.assertIn(step["action"], step["before"]["legal_actions"])

    def test_sources_fixed_first_five_and_provenance(self):
        body = json.loads(Path(self.shared["history_bank"]).read_text())
        self.assertEqual(body["source_kind"], "local_fixture")
        source_rows = read_rows(self.source / "games.jsonl")
        lookup = {r["case_id"]: r for r in source_rows}
        for h in body["records"]:
            self.assertEqual(len(h["records"]), 5)
            indices = []
            for replay, ref in zip(h["records"], h["provenance"]):
                source = lookup[ref["case_id"]]
                self.assertEqual(replay, source["player_replay"])
                self.assertEqual(source["active_opponent"], h["opponent"])
                self.assertEqual(source["seat"], h["seat"])
                self.assertEqual(source["condition"], "history")
                indices.append(source["index"])
            self.assertEqual(indices, list(range(5)))
        self.assertTrue(
            all(d["distinct_trajectories"] == 3 for d in body["coverage"]["diversity"])
        )

    def test_import_rejects_local_fallback_and_duplicate_sources(self):
        with self.assertRaisesRegex(ValueError, "local-fixtures"):
            import_histories(self.shared, self.plan_path, self.root / "forbidden.json")
        source_plan = deepcopy(self.source_plan)
        source_plan["histories"][1]["model"] = source_plan["histories"][0]["model"]
        changed = self.root / "duplicate_sources.json"
        atomic_json(changed, source_plan)
        with self.assertRaisesRegex(ValueError, "distinct"):
            import_histories(
                self.shared,
                changed,
                self.root / "duplicate_bank.json",
                allow_local_fixtures=True,
            )

    def test_real_model_cannot_use_program_fixture_bank(self):
        c = deepcopy(self.shared)
        c["models"] = {"api": {"provider": "openai", "model": "example"}}
        out = self.root / "never_created"
        with self.assertRaisesRegex(ValueError, "fixture bank"):
            Runner(c, out).run()
        self.assertFalse(out.exists())

    def test_crossed_inputs_identical_and_probe_outcomes_never_appended(self):
        cells = {}
        for row in read_rows(self.shared_out / "calls.jsonl"):
            self.assertEqual(len(row["payload"]["previous_games"]), 5)
            key = (row["game"], row["opponent"], row["seat"], row["index"])
            cells.setdefault(key, row["game_seed"])
            self.assertEqual(row["game_seed"], cells[key])
        histories = {}
        for row in read_rows(self.shared_out / "games.jsonl"):
            key = (row["game"], row["opponent"], row["sequence"], row["seat"])
            histories.setdefault(key, row["history_hash"])
            self.assertEqual(histories[key], row["history_hash"])
        self.assertEqual(len(read_rows(self.shared_out / "games.jsonl")), 180)
        with (self.shared_out / "summary.csv").open() as handle:
            self.assertTrue(
                all("crossed" in r["ci_method"] for r in csv.DictReader(handle))
            )
        self.assertTrue((self.shared_out / "model_comparisons.csv").stat().st_size)

    def test_switch_reuses_prefixes_and_controls_without_cost_double_counting(self):
        rows = read_rows(self.switch_out / "games.jsonl")
        calls = read_rows(self.switch_out / "calls.jsonl")
        manifest = json.loads((self.switch_out / "manifest.json").read_text())
        self.assertEqual(len(rows), 864)
        self.assertEqual(manifest["new_games"], 216)
        self.assertEqual(manifest["reused_games"], 648)
        sources = {r["case_id"]: r for r in read_rows(self.source / "games.jsonl")}
        reused = set()
        for row in rows:
            s = self.switch["schedules"][row["schedule"]]
            expected = s["before"] == s["after"] or row["index"] < s["at"]
            self.assertEqual(row["reused"], expected)
            if expected:
                reused.add(row["case_id"])
                original = sources[row["source"]["case_id"]]
                self.assertEqual(row["player_replay"], original["player_replay"])
                self.assertEqual(row["generation_calls"], 0)
                self.assertEqual(row["total_tokens"], 0)
                self.assertGreater(row["source_resources"]["generation_calls"], 0)
        self.assertFalse(any(r["case_id"] in reused for r in calls))
        self.assertEqual({r["index"] for r in calls}, {3, 4, 5})
        before = (self.switch_out / "calls.jsonl").read_bytes()
        Runner(self.switch, self.switch_out, resume=True).run()
        self.assertEqual(before, (self.switch_out / "calls.jsonl").read_bytes())
        self.assertEqual(len(read_rows(self.switch_out / "games.jsonl")), 864)
        self.assertTrue((self.switch_out / "switch_windows.csv").stat().st_size)

    def test_wrong_switch_model_settings_fail_before_requests(self):
        c = deepcopy(self.switch)
        c["models"]["heuristic"]["max_output_tokens"] = 1234
        out = self.root / "mismatch"
        with self.assertRaisesRegex(ValueError, "settings"):
            Runner(c, out).run()
        self.assertFalse(out.exists())

    def test_missing_bank_fails_before_api_or_directory(self):
        c = deepcopy(self.shared)
        c["history_bank"] = str(self.root / "not_generated.json")
        c["models"] = {"example": {"provider": "openai", "model": "example"}}
        out = self.root / "absent"
        with self.assertRaises(FileNotFoundError):
            Runner(c, out).run()
        self.assertFalse(out.exists())

    def test_separate_run_comparison_is_paired_and_version_checked(self):
        # Split the complete shared run into two existing model labels.
        for model in ("heuristic", "random"):
            out = self.root / f"split_{model}"
            out.mkdir(exist_ok=True)
            manifest = json.loads((self.shared_out / "manifest.json").read_text())
            atomic_json(out / "manifest.json", manifest)
            rows = [
                r
                for r in read_rows(self.shared_out / "games.jsonl")
                if r["model"] == model
            ]
            (out / "games.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in rows)
            )
        result = compare_runs(
            [self.root / "split_heuristic", self.root / "split_random"],
            self.root / "compared",
        )
        self.assertEqual(len(result), 2)
        self.assertTrue(all(r["complete_history_batches"] == 3 for r in result))
        path = self.root / "split_random" / "games.jsonl"
        rows = read_rows(path)
        rows[0]["history_hash"] = "different"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        with self.assertRaisesRegex(ValueError, "share history"):
            compare_runs(
                [self.root / "split_heuristic", self.root / "split_random"],
                self.root / "bad_compare",
            )

    def test_crossed_interval_reflects_probe_variation_and_excludes_incomplete_histories(
        self,
    ):
        from gamebench.crossed import crossed_interval

        c = {"probe_games": 5, "sequences": 3, "seed": 42, "bootstrap_samples": 100}
        rows = [
            {"sequence": h, "index": p, "seat": seat, "return": p * 10}
            for h in range(3)
            for p in range(5)
            for seat in (0, 1)
        ]
        estimate, lo, hi, histories = crossed_interval(rows, c)
        self.assertEqual(estimate, 20)
        self.assertEqual(histories, 3)
        self.assertGreater(hi, lo)
        _, _, _, histories = crossed_interval(rows[:-1], c)
        self.assertEqual(histories, 2)

    def test_import_rejects_reason_text_or_hidden_information_in_source_replay(self):
        import shutil

        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source"
            source.mkdir()
            for name in ("manifest.json", "games.jsonl", "audit.jsonl"):
                shutil.copy2(self.source / name, source / name)
            rows = read_rows(source / "games.jsonl")
            victim = next(
                r
                for r in rows
                if r["model"] == "heuristic"
                and r["condition"] == "history"
                and r["sequence"] == 0
                and r["seat"] == 0
                and r["index"] == 0
                and r["opponent"] == "low_bluff"
            )
            victim["player_replay"]["reason"] = (
                "This must not be imported as experience"
            )
            (source / "games.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in rows)
            )
            plan = deepcopy(self.source_plan)
            plan["histories"][0]["run"] = str(source)
            path = Path(temporary) / "plan.json"
            atomic_json(path, plan)
            with self.assertRaisesRegex(ValueError, "legal observations"):
                import_histories(
                    self.shared,
                    path,
                    Path(temporary) / "bank.json",
                    allow_local_fixtures=True,
                )

    def test_mismatched_bank_or_reuse_source_cannot_silently_change_on_resume(self):
        # The imported bank has the full fixed trajectory checksum, not only labels.
        c = deepcopy(self.shared)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tampered.json"
            bank = json.loads(Path(c["history_bank"]).read_text())
            bank["records"][0]["records"][0]["view"]["private_card"] = "not-a-card"
            atomic_json(path, bank)
            c["history_bank"] = str(path)
            with self.assertRaisesRegex(ValueError, "do not match"):
                load_bank(path, c)

    def test_impossible_dice_bids_remain_legal_and_have_positive_mass(self):
        from gamebench.games.dice import LiarsDice
        from gamebench.opponents import distribution, dice_truth

        game = LiarsDice(0)
        game.dice[0] = [1, 3]
        view = game.observe(0)
        self.assertEqual(dice_truth(view, "bid:4:2"), 0)
        for spec in self.c["opponents"].values():
            self.assertGreater(distribution(view, spec)["bid:4:2"], 0)
        self.assertIn("bid:4:2", view["legal_actions"])

    def test_v2_plan_counts_and_validation(self):
        c = load("gamebench/run_configs/v2/claude/switch.json")
        p = plan(c)
        self.assertEqual(p["evaluation_games"], 480)
        self.assertEqual(p["logical_game_records"], 1920)
        self.assertEqual(p["reused_game_records"], 1440)
        c["diagnostics"] = True
        with self.assertRaises(ValueError):
            validate(c)
