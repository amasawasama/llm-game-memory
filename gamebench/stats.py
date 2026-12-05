"""Cluster-based exploratory summaries. No cross-game composite score."""

from __future__ import annotations

import csv
from collections import defaultdict
import json
from pathlib import Path
import random
import statistics
from .common import seed_for

KEYS = ["mode", "game", "model", "opponent", "schedule", "checkpoint", "phase"]


def normalized_usage(u: dict) -> dict:
    input_tokens = (
        u.get("input_tokens", u.get("prompt_tokens", u.get("promptTokenCount", 0))) or 0
    )
    output_tokens = (
        u.get(
            "output_tokens",
            u.get("completion_tokens", u.get("candidatesTokenCount", 0)),
        )
        or 0
    )
    details = u.get("output_tokens_details", u.get("completion_tokens_details", {}))
    # OpenAI reports reasoning_tokens, Anthropic thinking_tokens, Gemini thoughtsTokenCount.
    thinking = (
        details.get(
            "reasoning_tokens",
            details.get("thinking_tokens", u.get("thoughtsTokenCount", 0)),
        )
        or 0
    )
    # GenerateContent reports visible candidates and thought tokens separately.
    # OpenAI/Anthropic output counts already include their billed reasoning.
    if (
        "candidatesTokenCount" in u
        and "output_tokens" not in u
        and "completion_tokens" not in u
    ):
        output_tokens += thinking
    cached = (
        u.get("input_tokens_details", u.get("prompt_tokens_details", {})).get(
            "cached_tokens",
            u.get("cache_read_input_tokens", u.get("cachedContentTokenCount", 0)),
        )
        or 0
    )
    # Anthropic input excludes cache reads/creation; expose complete input count.
    input_tokens += (u.get("cache_read_input_tokens", 0) or 0) + (
        u.get("cache_creation_input_tokens", 0) or 0
    )
    total = (
        u.get("total_tokens", u.get("totalTokenCount", input_tokens + output_tokens))
        or 0
    )
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "reasoning_tokens": thinking,
        "cached_input_tokens": cached,
        "total_tokens": total,
    }


def interval(
    values: list[float], samples: int, seed: int
) -> tuple[float | None, float | None]:
    if len(values) < 2:
        return None, None
    rng = random.Random(seed)
    estimates = sorted(
        statistics.fmean(rng.choices(values, k=len(values))) for _ in range(samples)
    )
    return estimates[int(0.025 * (samples - 1))], estimates[int(0.975 * (samples - 1))]


def mean(values):
    return statistics.fmean(values) if values else None


def expected_cluster_size(c: dict, base: dict) -> int:
    if c["mode"] == "shared":
        return 2 * c["probe_games"]
    if c["mode"] == "switch":
        at = c["schedules"][base["schedule"]]["at"]
        return 2 * (at if base["phase"] == "pre" else c["games_per_sequence"] - at)
    return 2 * c["games_per_sequence"]


def write_csv(path: Path, rows: list[dict]):
    if not rows:
        path.write_text("")
        return
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fields)
        w.writeheader()
        w.writerows(rows)


def summarize(directory: str | Path):
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text())
    c = manifest["config"]
    rows = [
        json.loads(line)
        for line in (directory / "games.jsonl").read_text().splitlines()
        if line
    ]
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row.get(k) for k in KEYS) + (row["condition"],)].append(row)
    summaries, curves = [], []
    for key, members in sorted(groups.items(), key=lambda x: str(x[0])):
        base = dict(zip(KEYS + ["condition"], key))
        clusters = defaultdict(list)
        for r in members:
            clusters[r["sequence"]].append(r["return"])
        expected = expected_cluster_size(c, base)
        values = [mean(v) for v in clusters.values() if len(v) == expected]
        lo, hi = interval(values, c["bootstrap_samples"], seed_for("ci", key))
        ci_method = "sequence bootstrap; mirrored seats paired"
        if c.get("design_version") == "v2" and c["mode"] == "shared":
            from .crossed import crossed_interval

            estimate, lo, hi, complete_histories = crossed_interval(members, c)
            values = [estimate] if estimate is not None else []
            ci_method = (
                "exploratory crossed history/probe bootstrap; mirrored seats paired"
            )
        diagnostics = [d for r in members for d in r["diagnostics"]]
        usable = [d for d in diagnostics if d["status"] == "ok"]
        summary = {
            **base,
            "run_status": manifest["status"],
            "games": len(members),
            "incomplete_sequences_excluded_from_return_ci": sum(
                len(v) != expected for v in clusters.values()
            ),
            "independent_sequences": (
                complete_histories
                if c.get("design_version") == "v2" and c["mode"] == "shared"
                else len(values)
            ),
            "ci_method": ci_method,
            "new_games": sum(not r.get("reused", False) for r in members),
            "reused_games": sum(bool(r.get("reused")) for r in members),
            "mean_return": mean(values),
            "ci95_low": lo,
            "ci95_high": hi,
            "win_rate": mean([r["win"] for r in members]),
            "tie_rate": mean([r["tie"] for r in members]),
            "invalid_action_rate": mean([r["status"] != "ok" for r in members]),
            "extracted_replies": sum(r.get("extracted_replies", 0) for r in members),
            "brier_on_visited_states": mean([d["brier"] for d in usable]),
            "diagnostic_predictions": len(usable),
            "invalid_diagnostics": len(diagnostics) - len(usable),
            "generation_calls": sum(r["generation_calls"] for r in members),
            "input_tokens": sum(r["input_tokens"] for r in members),
            "output_tokens": sum(r["output_tokens"] for r in members),
            "reasoning_tokens": sum(r["reasoning_tokens"] for r in members),
            "total_tokens": sum(r["total_tokens"] for r in members),
            "latency_s": sum(r["latency_s"] for r in members),
            "caution": "exploratory: fewer than 10 independent sequences"
            if (
                complete_histories
                if c.get("design_version") == "v2" and c["mode"] == "shared"
                else len(values)
            )
            < 10
            else ci_method,
        }
        summaries.append(summary)
        for start in range(0, max(r["index"] for r in members) + 1, c["curve_window"]):
            window = [
                r for r in members if start <= r["index"] < start + c["curve_window"]
            ]
            if window:
                curves.append(
                    {
                        **base,
                        "window_start": start,
                        "window_end": start + c["curve_window"] - 1,
                        "games": len(window),
                        "mean_return": mean([r["return"] for r in window]),
                        "mean_brier": mean(
                            [
                                d["brier"]
                                for r in window
                                for d in r["diagnostics"]
                                if d["status"] == "ok"
                            ]
                        ),
                    }
                )
    # Exact case pairing before averaging, with mirrored seats kept in one sequence cluster.
    cases = defaultdict(dict)
    for row in rows:
        key = tuple(row.get(k) for k in KEYS) + (
            row["sequence"],
            row["seat"],
            row["index"],
        )
        if row["condition"] in cases[key]:
            raise ValueError("Duplicate case/condition in game log")
        cases[key][row["condition"]] = row
    differences = defaultdict(lambda: defaultdict(list))
    for key, arms in cases.items():
        if "none" not in arms:
            continue
        for condition in ("history", "reset_at_switch"):
            if condition in arms:
                differences[key[: len(KEYS)] + (condition,)][key[len(KEYS)]].append(
                    arms[condition]["return"] - arms["none"]["return"]
                )
    paired = []
    for key, clusters in differences.items():
        base = dict(zip(KEYS, key[: len(KEYS)]))
        expected = expected_cluster_size(c, base)
        values = [mean(v) for v in clusters.values() if len(v) == expected]
        lo, hi = interval(values, c["bootstrap_samples"], seed_for("paired", key))
        paired.append(
            {
                **base,
                "run_status": manifest["status"],
                "contrast": key[-1] + " - none",
                "independent_sequences": len(values),
                "paired_games": sum(
                    len(v) for v in clusters.values() if len(v) == expected
                ),
                "incomplete_sequences_excluded": sum(
                    len(v) != expected for v in clusters.values()
                ),
                "mean_gain": mean(values),
                "ci95_low": lo,
                "ci95_high": hi,
            }
        )
    adaptation = []
    if c["mode"] == "switch":
        for key, members in groups.items():
            if dict(zip(KEYS + ["condition"], key))["phase"] != "post":
                continue
            base = dict(zip(KEYS + ["condition"], key))
            schedule = c["schedules"][base["schedule"]]
            if schedule["before"] == schedule["after"]:
                continue
            references = [
                label
                for label, s in c["schedules"].items()
                if s["before"] == s["after"] == schedule["after"]
                and s["at"] == schedule["at"]
            ]
            reference = references[0] if references else None
            recovery, consecutive, cumulative_loss = None, 0, 0.0
            for start in range(
                schedule["at"], c["games_per_sequence"], c["curve_window"]
            ):
                end = min(start + c["curve_window"], c["games_per_sequence"])
                window = [r for r in members if start <= r["index"] < end]
                ref_rows = [
                    r
                    for r in rows
                    if reference
                    and r["schedule"] == reference
                    and r["model"] == base["model"]
                    and r["game"] == base["game"]
                    and r["condition"] == base["condition"]
                    and start <= r["index"] < end
                ]
                observed, ref_return = (
                    mean([r["return"] for r in window]),
                    mean([r["return"] for r in ref_rows]),
                )
                loss = (
                    None
                    if observed is None or ref_return is None
                    else ref_return - observed
                )
                if loss is not None:
                    cumulative_loss += loss * (end - start)
                    consecutive = (
                        consecutive + 1 if loss <= c["recovery_tolerance"] else 0
                    )
                    if consecutive >= 2 and recovery is None:
                        recovery = end - schedule["at"]
                adaptation.append(
                    {
                        **base,
                        "window_start": start,
                        "window_end": end - 1,
                        "reference_schedule": reference,
                        "mean_return": observed,
                        "reference_return": ref_return,
                        "return_gap_to_reference": loss,
                        "cumulative_signed_gap_per_sequence": cumulative_loss
                        if reference
                        else None,
                        "exploratory_recovery_after_games": recovery
                        if c.get("design_version") != "v2"
                        else None,
                        "note": (
                            "V2: descriptive gaps only; use switch_windows.csv first5/last5/post_all; no recovery-time claim"
                            if c.get("design_version") == "v2"
                            else "Recovery: two consecutive pooled windows within tolerance of stationary-after reference; descriptive, not a detection claim"
                        ),
                    }
                )
    write_csv(directory / "summary.csv", summaries)
    write_csv(directory / "paired_gains.csv", paired)
    write_csv(directory / "curves.csv", curves)
    write_csv(directory / "adaptation.csv", adaptation)
    if c.get("design_version") == "v2":
        from .coverage import inventory
        from .crossed import model_comparisons, switch_windows

        write_csv(directory / "case_inventory.csv", inventory(rows, c))
        if c["mode"] == "shared":
            write_csv(directory / "model_comparisons.csv", model_comparisons(rows, c))
        if c["mode"] == "switch":
            write_csv(directory / "switch_windows.csv", switch_windows(rows, c))
    return summaries
