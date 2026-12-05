"""Exploratory paired analysis of crossed history-by-probe evaluations."""

from collections import defaultdict
from itertools import combinations
import json
from pathlib import Path
import random
from .common import seed_for
from .stats import interval, mean, write_csv
from .storage import read_rows


def crossed_interval(rows, config, *, value="return"):
    cells = {(r["sequence"], r["index"], r["seat"]): r[value] for r in rows}
    if len(cells) != len(rows):
        raise ValueError("Duplicate crossed cell")
    probes = list(range(config["probe_games"]))
    histories = [
        h
        for h in range(config["sequences"])
        if all((h, p, s) in cells for p in probes for s in (0, 1))
    ]
    if not histories:
        return None, None, None, 0
    estimate = mean([cells[h, p, s] for h in histories for p in probes for s in (0, 1)])
    if len(histories) < 2 or len(probes) < 2:
        return estimate, None, None, len(histories)
    rng = random.Random(seed_for("crossed-ci", config["seed"]))
    estimates = []
    for _ in range(config["bootstrap_samples"]):
        hs = rng.choices(histories, k=len(histories))
        ps = rng.choices(probes, k=len(probes))
        estimates.append(mean([cells[h, p, s] for h in hs for p in ps for s in (0, 1)]))
    estimates.sort()
    n = len(estimates) - 1
    return (
        estimate,
        estimates[int(0.025 * n)],
        estimates[int(0.975 * n)],
        len(histories),
    )


def model_comparisons(rows, config):
    groups = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        group = (r["game"], r["opponent"], r["condition"], r["checkpoint"])
        cell = (r["sequence"], r["index"], r["seat"])
        if cell in groups[group][r["model"]]:
            raise ValueError("Duplicate model comparison cell")
        groups[group][r["model"]][cell] = r
    output = []
    for group, models in sorted(groups.items()):
        for left, right in combinations(sorted(models), 2):
            paired = []
            for cell in sorted(models[left].keys() & models[right].keys()):
                a, b = models[left][cell], models[right][cell]
                if any(
                    a[k] != b[k]
                    for k in (
                        "game_seed",
                        "history_hash",
                        "initial_state_id",
                        "test_id",
                    )
                ):
                    raise ValueError(
                        "Cross-model pair does not share history and initial state"
                    )
                paired.append({**a, "difference": a["return"] - b["return"]})
            estimate, lo, hi, h = crossed_interval(paired, config, value="difference")
            output.append(
                dict(zip(("game", "opponent", "condition", "checkpoint"), group))
                | {
                    "contrast": f"{left} - {right}",
                    "mean_return_difference": estimate,
                    "ci95_low": lo,
                    "ci95_high": hi,
                    "complete_history_batches": h,
                    "ci_method": "exploratory crossed history/probe bootstrap; seats paired",
                }
            )
    return output


def compare_runs(directories, output):
    rows = []
    reference = None
    for directory in directories:
        path = Path(directory)
        manifest = json.loads((path / "manifest.json").read_text())
        c = manifest["config"]
        if (
            c.get("design_version") != "v2"
            or c["mode"] != "shared"
            or manifest["status"] != "complete"
        ):
            raise ValueError("Comparison requires complete V2 shared runs")
        signature = {
            k: c[k]
            for k in (
                "design_version",
                "mode",
                "games",
                "opponents",
                "seed",
                "sequences",
                "conditions",
                "history_lengths",
                "probe_games",
                "memory_games",
            )
        }
        signature["engine"] = manifest["engine_sha256"]
        signature["dataset_sha256"] = manifest["dataset_sha256"]
        if reference is not None and signature != reference:
            raise ValueError("Comparison run protocols, engine or history bank differ")
        reference = signature
        rows.extend(read_rows(path / "games.jsonl"))
    result = model_comparisons(rows, c)
    if not result:
        raise ValueError("At least two distinct model labels are required")
    out = Path(output)
    out.mkdir(parents=True, exist_ok=False)
    write_csv(out / "model_comparisons.csv", result)
    return result


def switch_windows(rows, config):
    output = []
    for label, s in config["schedules"].items():
        if s["before"] == s["after"]:
            continue
        ref = next(
            k
            for k, t in config["schedules"].items()
            if t["before"] == t["after"] == s["after"]
        )
        at = s["at"]
        end = config["games_per_sequence"]
        for game in config["games"]:
            for model in config["models"]:
                for condition in config["conditions"]:
                    for start, stop, window in (
                        (at, min(at + 5, end), "first5"),
                        (max(at, end - 5), end, "last5"),
                        (at, end, "post_all"),
                    ):
                        selected = [
                            r
                            for r in rows
                            if r["game"] == game
                            and r["model"] == model
                            and r["condition"] == condition
                            and r["schedule"] == label
                            and start <= r["index"] < stop
                        ]
                        refs = {
                            (r["sequence"], r["seat"], r["index"]): r
                            for r in rows
                            if r["game"] == game
                            and r["model"] == model
                            and r["condition"] == condition
                            and r["schedule"] == ref
                            and start <= r["index"] < stop
                        }
                        paired = defaultdict(list)
                        for r in selected:
                            b = refs.get((r["sequence"], r["seat"], r["index"]))
                            if b:
                                if r["initial_state_id"] != b["initial_state_id"]:
                                    raise ValueError("Switch/reference deals differ")
                                paired[r["sequence"]].append(r["return"] - b["return"])
                        values = [
                            mean(v)
                            for v in paired.values()
                            if len(v) == 2 * (stop - start)
                        ]
                        lo, hi = interval(
                            values,
                            config["bootstrap_samples"],
                            seed_for(game, model, label, window, condition),
                        )
                        output.append(
                            {
                                "game": game,
                                "model": model,
                                "condition": condition,
                                "schedule": label,
                                "reference": ref,
                                "window": window,
                                "mean_return": mean([r["return"] for r in selected]),
                                "mean_gain_vs_stationary_new": mean(values),
                                "ci95_low": lo,
                                "ci95_high": hi,
                                "complete_paired_sequences": len(values),
                                "note": "Reused controls/prefixes remain paired, not independent data; no detection-time claim.",
                            }
                        )
    return output
