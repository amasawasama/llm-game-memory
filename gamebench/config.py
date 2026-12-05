"""Fail before a run, instead of silently changing an experiment."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from urllib.parse import urlparse
from .models.http import DEFAULTS

PRESETS = {
    "cautious": {
        "bluff": 0.05,
        "value_bet": 0.9,
        "call_bias": -0.15,
        "support_target": 0.9,
        "challenge_threshold": 0.35,
        "noise": 0.05,
    },
    "balanced": {
        "bluff": 0.25,
        "value_bet": 0.9,
        "call_bias": 0,
        "support_target": 0.65,
        "challenge_threshold": 0.5,
        "noise": 0.05,
    },
    "aggressive": {
        "bluff": 0.6,
        "value_bet": 0.9,
        "call_bias": 0.2,
        "support_target": 0.35,
        "challenge_threshold": 0.7,
        "noise": 0.05,
    },
}


def integer(value, label, lo=1, hi=1_000_000):
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise ValueError(f"{label} must be an integer in [{lo}, {hi}]")


def validate(raw: dict) -> dict:
    c = deepcopy(raw)
    allowed = {
        "mode",
        "games",
        "models",
        "opponents",
        "conditions",
        "seed",
        "sequences",
        "games_per_sequence",
        "history_lengths",
        "probe_games",
        "collector",
        "schedules",
        "diagnostics",
        "max_api_calls",
        "memory_games",
        "bootstrap_samples",
        "curve_window",
        "recovery_tolerance",
        "history_bank",
        "max_total_tokens",
        "max_estimated_usd",
        "design_version",
        "reuse_from",
    }
    if set(c) - allowed:
        raise ValueError(f"Unknown config keys: {sorted(set(c) - allowed)}")
    c.setdefault("design_version", "v1")
    if c["design_version"] not in ("v1", "v2"):
        raise ValueError("design_version must be v1/v2")
    c.setdefault("mode", "continual")
    if c["mode"] not in ("continual", "shared", "switch"):
        raise ValueError("mode must be continual, shared, or switch")
    c.setdefault("games", ["leduc", "liars_dice"])
    if (
        not c["games"]
        or len(set(c["games"])) != len(c["games"])
        or set(c["games"]) - {"leduc", "liars_dice"}
    ):
        raise ValueError("games must be a unique nonempty list of leduc/liars_dice")
    for key, default in (
        ("seed", 42),
        ("sequences", 5),
        ("games_per_sequence", 30),
        ("probe_games", 10),
        ("max_api_calls", 1000),
        ("bootstrap_samples", 1000),
        ("curve_window", 5),
    ):
        c.setdefault(key, default)
        integer(c[key], key, lo=0 if key == "seed" else 1)
    c.setdefault("memory_games", None)
    if c["memory_games"] is not None:
        integer(c["memory_games"], "memory_games")
    c.setdefault("diagnostics", False)
    if not isinstance(c["diagnostics"], bool):
        raise ValueError("diagnostics must be true/false")
    c.setdefault("recovery_tolerance", 0.1)
    if (
        not isinstance(c["recovery_tolerance"], (float, int))
        or c["recovery_tolerance"] < 0
    ):
        raise ValueError("recovery_tolerance must be nonnegative")
    c.setdefault("conditions", ["none", "history"])
    if (
        not c["conditions"]
        or len(set(c["conditions"])) != len(c["conditions"])
        or set(c["conditions"]) - {"none", "history", "reset_at_switch"}
    ):
        raise ValueError("conditions must be unique none/history/reset_at_switch")
    if "reset_at_switch" in c["conditions"] and c["mode"] != "switch":
        raise ValueError("reset_at_switch is only meaningful in switch mode")
    models = c.get("models", {})
    if not models:
        raise ValueError("Provide at least one named model")
    for name, m in models.items():
        if not name or not isinstance(m, dict):
            raise ValueError("models must map nonempty names to objects")
        if m.get("provider") not in {*DEFAULTS, "local"}:
            raise ValueError(f"Unknown provider for {name}")
        if (
            not isinstance(m.get("model"), str)
            or not m["model"]
            or "YOUR_" in m["model"]
        ):
            raise ValueError(f"Set an actual model ID for {name}")
        if m["provider"] == "local" and m["model"] not in (
            "random",
            "heuristic",
            "adaptive",
        ):
            raise ValueError("local model must be random/heuristic/adaptive")
        if set(m) - {
            "provider",
            "model",
            "options",
            "max_output_tokens",
            "timeout_s",
            "transport_retries",
            "base_url",
            "api_key_env",
            "api_version",
            "pricing",
        }:
            raise ValueError(f"Unsupported model config keys for {name}")
        if "pricing" in m:
            prices = m["pricing"]
            if not isinstance(prices, dict) or set(prices) - {
                "input_per_million",
                "output_per_million",
                "cached_input_per_million",
                "as_of",
                "source",
            }:
                raise ValueError("Invalid pricing object")
            for field in ("input_per_million", "output_per_million"):
                if not isinstance(prices.get(field), (int, float)) or prices[field] < 0:
                    raise ValueError(
                        "Pricing requires nonnegative input/output USD per million"
                    )
        if "options" in m and not isinstance(m["options"], dict):
            raise ValueError("options must be an object")
        forbidden = {
            "model",
            "input",
            "instructions",
            "messages",
            "system",
            "systemInstruction",
            "contents",
            "tools",
            "tool_choice",
            "previous_response_id",
            "conversation",
            "store",
            "stream",
            "n",
            "max_output_tokens",
            "max_tokens",
            "max_completion_tokens",
            "maxOutputTokens",
        }
        if forbidden & set(m.get("options", {})):
            raise ValueError(
                f"options for {name} override the stateless prompt/tool/budget contract"
            )
        if "base_url" in m:
            u = urlparse(m["base_url"])
            if (
                u.scheme not in ("https", "http")
                or not u.netloc
                or u.username
                or u.password
                or u.query
                or u.fragment
            ):
                raise ValueError("base_url must have no credentials, query or fragment")
            if u.scheme == "http" and u.hostname not in (
                "localhost",
                "127.0.0.1",
                "::1",
            ):
                raise ValueError("Remote API endpoints must use HTTPS")
        for key in ("max_output_tokens", "transport_retries"):
            if key in m:
                integer(
                    m[key],
                    key,
                    lo=0 if key == "transport_retries" else 1,
                    hi=1_000_000 if key != "transport_retries" else 5,
                )
        if "timeout_s" in m and (
            not isinstance(m["timeout_s"], (float, int)) or m["timeout_s"] <= 0
        ):
            raise ValueError("timeout_s must be positive")
    c.setdefault("opponents", {"cautious": "cautious", "aggressive": "aggressive"})
    if not c["opponents"]:
        raise ValueError("Provide opponents")
    for name, o in list(c["opponents"].items()):
        if isinstance(o, str):
            if o not in PRESETS:
                raise ValueError(f"Unknown opponent preset: {o}")
            o = deepcopy(PRESETS[o])
            c["opponents"][name] = o
        if isinstance(o, dict) and o.get("kind") == "cfr":
            if c["games"] != ["leduc"] or set(o) != {"kind", "path"}:
                raise ValueError("CFR requires a Leduc-only config and kind/path")
            from .cfr import load_policy

            load_policy(o["path"])
            continue
        if isinstance(o, dict) and o.get("kind") == "style":
            if set(o) - {"kind", "bluff", "support_target"}:
                raise ValueError("Style opponents vary only bluff/support_target")
            o = {k: v for k, v in o.items() if k != "kind"}
            c["opponents"][name] = {"kind": "style", **o}
        if not isinstance(o, dict) or set(o) - set(PRESETS["balanced"]):
            raise ValueError(f"Invalid opponent config: {name}")
        for key, v in o.items():
            lo, hi = (-0.8, 0.8) if key == "call_bias" else (0, 1)
            if (
                isinstance(v, bool)
                or not isinstance(v, (int, float))
                or not lo <= v <= hi
            ):
                raise ValueError(f"Invalid opponent parameter {name}.{key}")
    if "max_estimated_usd" in c:
        if (
            not isinstance(c["max_estimated_usd"], (int, float))
            or c["max_estimated_usd"] <= 0
        ):
            raise ValueError("max_estimated_usd must be positive")
        if any(
            m["provider"] != "local" and "pricing" not in m for m in models.values()
        ):
            raise ValueError("Dollar budget requires explicit model pricing")
    if "max_total_tokens" in c:
        integer(c["max_total_tokens"], "max_total_tokens", hi=10**12)
    if "history_bank" in c and c["mode"] != "shared":
        raise ValueError("history_bank is only valid for shared mode")
    c.setdefault("history_lengths", [0, 5, 15])
    if not c["history_lengths"] or len(set(c["history_lengths"])) != len(
        c["history_lengths"]
    ):
        raise ValueError("history_lengths must be a unique nonempty list")
    for n in c["history_lengths"]:
        integer(n, "history length", lo=0)
    c["history_lengths"].sort()
    c.setdefault("collector", "random")
    if c["collector"] not in ("random", "heuristic"):
        raise ValueError("Collector must be a frozen local random or heuristic policy")
    if c["mode"] == "switch":
        if not c.get("schedules"):
            raise ValueError("Provide named schedules with before, after, at")
        for label, s in c["schedules"].items():
            if (
                set(s) != {"before", "after", "at"}
                or s["before"] not in c["opponents"]
                or s["after"] not in c["opponents"]
            ):
                raise ValueError(f"Invalid schedule {label}")
            integer(s["at"], "switch point", hi=c["games_per_sequence"] - 1)
    if "reuse_from" in c and (c["design_version"] != "v2" or c["mode"] != "switch"):
        raise ValueError("reuse_from requires V2 switch mode")
    if c["design_version"] == "v2":
        if c["memory_games"] is not None or c["diagnostics"]:
            raise ValueError("V2 uses full replay and no prediction diagnostics")
        if c["mode"] == "shared" and (
            c["conditions"] != ["history"]
            or c["history_lengths"] != [5]
            or not c.get("history_bank")
        ):
            raise ValueError(
                "V2 shared requires history-only, five-game histories and an imported bank path"
            )
        if c["mode"] == "switch":
            if not isinstance(c.get("reuse_from"), dict) or set(c["reuse_from"]) != set(
                c["models"]
            ):
                raise ValueError(
                    "V2 switch needs reuse_from mapping every model to its Experiment-1 run"
                )
            if any(
                not isinstance(path, str) or not path
                for path in c["reuse_from"].values()
            ):
                raise ValueError(
                    "reuse_from values must be nonempty source directory paths"
                )
            if set(c["conditions"]) != {"none", "history"}:
                raise ValueError(
                    "V2 switch uses none/history; reset is a separate future condition"
                )
            pairs = {(s["before"], s["after"]) for s in c["schedules"].values()}
            if (
                pairs != {(a, b) for a in c["opponents"] for b in c["opponents"]}
                or len(c["opponents"]) != 2
                or len(pairs) != len(c["schedules"])
            ):
                raise ValueError(
                    "V2 switch requires exactly two styles and four unique schedules"
                )
            if c["games_per_sequence"] % 2 or any(
                s["at"] != c["games_per_sequence"] // 2 for s in c["schedules"].values()
            ):
                raise ValueError(
                    "V2 switch splits its horizon into equal before/after halves"
                )
    return c


def load(path: str | Path) -> dict:
    return validate(json.loads(Path(path).read_text()))


def plan(c: dict) -> dict:
    base = len(c["games"]) * len(c["models"]) * c["sequences"] * 2
    if c["mode"] == "shared":
        tests = (
            base
            * len(c["opponents"])
            * len(c["conditions"])
            * len(c["history_lengths"])
            * c["probe_games"]
        )
        collectors = (
            len(c["games"])
            * len(c["opponents"])
            * c["sequences"]
            * 2
            * max(c["history_lengths"])
        )
    else:
        tests = (
            base
            * (len(c["schedules"]) if c["mode"] == "switch" else len(c["opponents"]))
            * len(c["conditions"])
            * c["games_per_sequence"]
        )
        collectors = 0
    reused = 0
    if c.get("design_version") == "v2" and c["mode"] == "shared":
        collectors = 0
    if c.get("design_version") == "v2" and c["mode"] == "switch":
        reusable_per_schedule = sum(
            c["games_per_sequence"] if s["before"] == s["after"] else s["at"]
            for s in c["schedules"].values()
        )
        reused = base * len(c["conditions"]) * reusable_per_schedule
    logical = tests
    tests -= reused
    # Both variants have at most 13 actions total; 13 is a conservative focal-call cap.
    return {
        "mode": c["mode"],
        "evaluation_games": tests,
        "collector_games": collectors,
        "logical_game_records": logical,
        "reused_game_records": reused,
        "upper_bound_generation_calls": tests * 13 * (2 if c["diagnostics"] else 1),
        "max_external_generation_calls": c["max_api_calls"],
        "seats": [0, 1],
        "note": "No network calls in dry-run. Token cost depends on model and history length.",
    }
