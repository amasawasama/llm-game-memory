"""Small durable JSON helpers for reproducible artifacts and resumable logs."""

from collections import Counter
import hashlib
import json
from pathlib import Path
from .common import encode
from .games import GAMES


def fingerprint(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def rule_versions():
    return {name: fingerprint(cls.rules) for name, cls in GAMES.items()}


def read_rows(path, repair=False):
    path = Path(path)
    if not path.exists():
        return []
    data = path.read_bytes()
    rows, offset = [], 0
    for line in data.splitlines(keepends=True):
        try:
            rows.append(json.loads(line))
        except (ValueError, UnicodeError):
            if repair and offset + len(line) == len(data) and not line.endswith(b"\n"):
                with path.open("r+b") as handle:
                    handle.truncate(offset)
                break
            raise ValueError(f"Corrupt JSONL record in {path} at byte {offset}")
        offset += len(line)
    if (
        repair
        and rows
        and path.stat().st_size
        and not path.read_bytes().endswith(b"\n")
    ):
        with path.open("ab") as handle:
            handle.write(b"\n")
    return rows


def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    temporary.replace(path)


def engine_fingerprint():
    """Strict source compatibility check for reuse/import, independent of run assets."""
    root = Path(__file__).parent
    return fingerprint(
        [
            (p.relative_to(root).as_posix(), p.read_text())
            for p in sorted(root.rglob("*.py"))
            if "runs" not in p.relative_to(root).parts
        ]
    )


def bank_signature(config):
    keys = (
        "games",
        "opponents",
        "sequences",
        "seed",
        "collector",
        "history_lengths",
        "memory_games",
    )
    if config.get("design_version", "v1") == "v2":
        return fingerprint(
            {
                "schema": "trajectory-bank-v2",
                "rules": rule_versions(),
                "engine": engine_fingerprint(),
                "config": {k: config[k] for k in keys if k != "collector"},
                "design_version": "v2",
            }
        )
    return fingerprint(
        {
            "config": {k: config[k] for k in keys},
            "rules": rule_versions(),
            "collector_source": fingerprint(
                [
                    (Path(__file__).parent / p).read_text()
                    for p in (
                        "models/local.py",
                        "opponents.py",
                        "prompts.py",
                        "games/leduc.py",
                        "games/dice.py",
                    )
                ]
            ),
            "policy_artifacts": [
                hashlib.sha256(Path(o["path"]).read_bytes()).hexdigest()
                for o in config["opponents"].values()
                if o.get("kind") == "cfr"
            ],
        }
    )


def load_bank(path, config):
    body = json.loads(Path(path).read_text())
    digest = body.pop("sha256")
    if fingerprint(body) != digest or body["signature"] != bank_signature(config):
        raise ValueError("History bank content or experiment settings do not match")
    if config.get("design_version") == "v2":
        if body.get("schema") != "trajectory-bank-v2":
            raise ValueError(
                "V2 shared experiments require an imported trajectory bank"
            )
        if (
            any(m["provider"] != "local" for m in config["models"].values())
            and body.get("source_kind") != "llm"
        ):
            raise ValueError("Local fixture bank cannot be used to evaluate API models")
        expected = {
            (g, o, seq, seat, n)
            for g in config["games"]
            for o in config["opponents"]
            for seq in range(config["sequences"])
            for seat in (0, 1)
            for n in config["history_lengths"]
        }
        actual = [
            (r["game"], r["opponent"], r["sequence"], r["seat"], r["checkpoint"])
            for r in body["records"]
        ]
        if len(set(actual)) != len(actual) or set(actual) != expected:
            raise ValueError("Trajectory bank has duplicate/missing history cells")
        if any(len(r["records"]) != r["checkpoint"] for r in body["records"]):
            raise ValueError("Trajectory bank history length mismatch")
    return {
        (r["game"], r["opponent"], r["sequence"], r["seat"], r["checkpoint"]): r[
            "records"
        ]
        for r in body["records"]
    }


def generate_bank(config, output):
    """Unfiltered independent collector games, with no tested-model API calls."""
    from .runner import Runner

    if config.get("design_version") == "v2":
        raise ValueError(
            "Use histories-from-runs for V2; no fallback program histories"
        )
    runner = Runner(config, Path(output).parent)
    records = []
    spec = {"provider": "local", "model": config["collector"]}
    for game in config["games"]:
        for name, policy in config["opponents"].items():
            for sequence in range(config["sequences"]):
                for seat in (0, 1):
                    history = []
                    for index in range(max(config["history_lengths"]) + 1):
                        if index in config["history_lengths"]:
                            records.append(
                                {
                                    "game": game,
                                    "opponent": name,
                                    "sequence": sequence,
                                    "seat": seat,
                                    "checkpoint": index,
                                    "records": list(history),
                                }
                            )
                        if index == max(config["history_lengths"]):
                            break
                        meta = runner.meta(
                            game=game,
                            model="collector",
                            opponent=name,
                            sequence=sequence,
                            seat=seat,
                            condition="collector",
                            index=index,
                            domain="collector",
                        )
                        history.append(
                            runner.play(
                                runner.collector,
                                spec,
                                game,
                                policy,
                                [],
                                meta,
                                collector=True,
                            )
                        )
    coverage = {
        game: {"own_hands": Counter(), "actions": Counter(), "showdowns": 0, "games": 0}
        for game in config["games"]
    }
    for row in records:
        # Coverage is descriptive; every generated history is kept.
        for replay in row["records"]:
            view = replay["view"]
            item = coverage[row["game"]]
            hand = view.get("private_card", view.get("private_dice"))
            item["own_hands"][encode(hand)] += 1
            item["games"] += 1
            item["showdowns"] += int(
                "revealed_cards" in view or "revealed_dice" in view
            )
            for event in view["events"]:
                if "action" in event:
                    item["actions"][str(event["action"])] += 1
    body = {
        "schema": "history-bank-v1",
        "signature": bank_signature(config),
        "records": records,
        "coverage": {
            "histories": len(records),
            "per_game": coverage,
            "returns": dict(
                Counter(str(r["net_return"]) for row in records for r in row["records"])
            ),
            "note": "No outcome or card-based filtering; collector is frozen, stochastic and memoryless.",
        },
    }
    body["sha256"] = fingerprint(body)
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(output, body)
    return body
