"""Explicit Experiment-1 provenance for shared histories and switch reuse."""

from copy import deepcopy
import json
from pathlib import Path
from .protocol import game_seed, trajectory
from .storage import (
    atomic_json,
    bank_signature,
    engine_fingerprint,
    fingerprint,
    read_rows,
    rule_versions,
)

MATCH_FIELDS = (
    "design_version",
    "games",
    "opponents",
    "seed",
    "memory_games",
    "diagnostics",
)


class RunArchive:
    def __init__(self, directory, config):
        self.directory = Path(directory)
        self.manifest = json.loads((self.directory / "manifest.json").read_text())
        self.config = self.manifest["config"]
        if self.manifest["status"] != "complete" or self.config["mode"] != "continual":
            raise ValueError("Source must be a complete Experiment-1 continual run")
        if (
            self.config.get("design_version") != "v2"
            or self.manifest.get("engine_sha256") != engine_fingerprint()
        ):
            raise ValueError(
                "Source must use the same V2 engine; legacy runs cannot be spliced"
            )
        if self.manifest.get("rules_sha256") != rule_versions():
            raise ValueError("Source rule version mismatch")
        for key in MATCH_FIELDS:
            if self.config.get(key) != config.get(key):
                raise ValueError(f"Source configuration mismatch: {key}")
        raw = read_rows(self.directory / "games.jsonl")
        if len(raw) != self.manifest["completed_games"]:
            raise ValueError("Source completion ledger mismatch")
        self.games = {}
        for row in raw:
            key = self.key(
                row["game"],
                row["model"],
                row["active_opponent"],
                row["sequence"],
                row["seat"],
                row["condition"],
                row["index"],
            )
            if key in self.games:
                raise ValueError("Duplicate source game")
            self.games[key] = row
        self.audits = {
            r["case_id"]: r for r in read_rows(self.directory / "audit.jsonl")
        }
        self.digest = fingerprint([self.manifest, raw, sorted(self.audits.items())])

    @staticmethod
    def key(game, model, opponent, sequence, seat, condition, index):
        return (game, model, opponent, sequence, seat, condition, index)

    def get(self, game, model, opponent, sequence, seat, condition, index):
        key = self.key(game, model, opponent, sequence, seat, condition, index)
        if key not in self.games:
            raise ValueError(f"Missing required source cell: {key}")
        row = self.games[key]
        expected = game_seed(self.config, game, sequence, index, opponent)
        if row["game_seed"] != expected:
            raise ValueError("Source chance seed mismatch")
        if row["case_id"] not in self.audits:
            raise ValueError("Missing source audit")
        rebuilt = trajectory(
            game, expected, seat, row["player_replay"]["view"]["events"], row["status"]
        )
        if rebuilt != row["player_replay"]:
            raise ValueError("Source player replay does not match legal observations")
        reward = rebuilt.get("net_return", rebuilt.get("penalized_return"))
        if reward != row["return"]:
            raise ValueError("Source return mismatch")
        return deepcopy(row)

    def reference(self, row):
        return {
            "run": str(self.directory),
            "case_id": row["case_id"],
            "source_model": row["model"],
            "source_sequence": row["sequence"],
            "source_run_sha256": self.digest,
        }


def switch_archives(config):
    archives = {}
    for model, directory in config["reuse_from"].items():
        archive = RunArchive(directory, config)
        if archive.config["models"].get(model) != config["models"][model]:
            raise ValueError("Switch model settings must match Experiment 1 exactly")
        if archive.config["games_per_sequence"] != config["games_per_sequence"]:
            raise ValueError("Switch reference horizon must match Experiment 1")
        # Validate all reusable cells before any new paid request.
        for game in config["games"]:
            for schedule in config["schedules"].values():
                limit = (
                    config["games_per_sequence"]
                    if schedule["before"] == schedule["after"]
                    else schedule["at"]
                )
                for sequence in range(config["sequences"]):
                    for seat in (0, 1):
                        for condition in config["conditions"]:
                            for index in range(limit):
                                archive.get(
                                    game,
                                    model,
                                    schedule["before"],
                                    sequence,
                                    seat,
                                    condition,
                                    index,
                                )
        archives[model] = archive
    return archives


def import_histories(config, sources_path, output, *, allow_local_fixtures=False):
    if config.get("design_version") != "v2" or config["mode"] != "shared":
        raise ValueError("History import requires a V2 shared config")
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    plan = json.loads(Path(sources_path).read_text())
    entries = plan.get("histories", [])
    if (
        plan.get("schema") != "history-source-plan-v2"
        or len(entries) != config["sequences"]
    ):
        raise ValueError("Source plan needs one preregistered entry per history batch")
    required = {"id", "run", "model", "sequence"}
    if any(set(e) != required for e in entries):
        raise ValueError(
            "Each source needs id/run/model/sequence only; first five games are fixed"
        )
    if len({e["id"] for e in entries}) != len(entries) or len(
        {e["model"] for e in entries}
    ) != len(entries):
        raise ValueError("History IDs and source model labels must be distinct")
    if len({e["sequence"] for e in entries}) != len(entries):
        raise ValueError(
            "Use distinct preregistered source sequences for different initial draws"
        )
    archives = {}
    model_ids = set()
    has_local = False
    for e in entries:
        if (
            not isinstance(e["sequence"], int)
            or isinstance(e["sequence"], bool)
            or e["sequence"] < 0
        ):
            raise ValueError("Source sequence must be a nonnegative integer")
        if e["run"] not in archives:
            archives[e["run"]] = RunArchive(e["run"], config)
        source = archives[e["run"]]
        spec = source.config["models"].get(e["model"])
        if spec is None:
            raise ValueError("Source model missing from run")
        has_local |= spec["provider"] == "local"
        model_ids.add((spec["provider"], spec["model"]))
    if len(model_ids) != len(entries):
        raise ValueError(
            "Different labels for the same model do not count as distinct model sources"
        )
    if has_local and not allow_local_fixtures:
        raise ValueError(
            "Program sources require --allow-local-fixtures and cannot evaluate API models"
        )
    records = []
    for game in config["games"]:
        for opponent in config["opponents"]:
            for batch, e in enumerate(entries):
                archive = archives[e["run"]]
                for seat in (0, 1):
                    source_rows = [
                        archive.get(
                            game,
                            e["model"],
                            opponent,
                            e["sequence"],
                            seat,
                            "history",
                            i,
                        )
                        for i in range(max(config["history_lengths"]))
                    ]
                    for n in config["history_lengths"]:
                        chosen = source_rows[:n]
                        replay = [r["player_replay"] for r in chosen]
                        from .coverage import inventory

                        audited = inventory(chosen, config)
                        coverage = {
                            field: sum(r[field] for r in audited)
                            for field in (
                                "opponent_nodes",
                                "policy_difference_nodes",
                                "showdown_confirmable_difference_nodes",
                            )
                        }
                        coverage["games_with_policy_difference"] = sum(
                            r["policy_difference_nodes"] > 0 for r in audited
                        )
                        records.append(
                            {
                                "game": game,
                                "opponent": opponent,
                                "sequence": batch,
                                "seat": seat,
                                "checkpoint": n,
                                "history_id": e["id"],
                                "records": replay,
                                "provenance": [archive.reference(r) for r in chosen],
                                "source_initial_state_ids": [
                                    r["initial_state_id"] for r in chosen
                                ],
                                "history_sha256": fingerprint(replay),
                                "coverage": coverage,
                            }
                        )
    diversity = []
    for game in config["games"]:
        for opponent in config["opponents"]:
            for seat in (0, 1):
                group = [
                    r
                    for r in records
                    if r["game"] == game
                    and r["opponent"] == opponent
                    and r["seat"] == seat
                ]
                diversity.append(
                    {
                        "game": game,
                        "opponent": opponent,
                        "seat": seat,
                        "histories": len(group),
                        "distinct_trajectories": len(
                            {r["history_sha256"] for r in group}
                        ),
                        "distinct_initial_draw_sequences": len(
                            {fingerprint(r["source_initial_state_ids"]) for r in group}
                        ),
                    }
                )
    body = {
        "schema": "trajectory-bank-v2",
        "signature": bank_signature(config),
        "source_kind": "local_fixture" if has_local else "llm",
        "source_plan": plan,
        "source_plan_sha256": fingerprint(plan),
        "records": records,
        "coverage": {
            "histories": len(records),
            "diversity": diversity,
            "note": "Fixed first games from preregistered model sources; no outcome filtering or reasoning text.",
        },
    }
    body["coverage"]["warnings"] = [
        d
        for d in diversity
        if d["distinct_trajectories"] < config["sequences"]
        or d["distinct_initial_draw_sequences"] < config["sequences"]
    ]
    body["sha256"] = fingerprint(body)
    output.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(output, body)
    return body
