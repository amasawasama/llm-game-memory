"""Run from repository root: python -m gamebench --help."""

import argparse
import json
import sys
from pathlib import Path

from .config import load, plan
from .games import GAMES
from .runner import Runner
from .stats import summarize


def main(argv=None):
    p = argparse.ArgumentParser(
        description="Frozen-model memory experiments in small 1v1 games"
    )
    sub = p.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Run a JSON experiment config")
    run.add_argument("--config", required=True)
    run.add_argument("--out", required=True, help="New directory, never overwritten")
    run.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and estimate size without network or files",
    )
    run.add_argument(
        "--resume",
        action="store_true",
        help="Reuse completed games and successful requests with identical source/config",
    )
    setup = sub.add_parser(
        "prepare", help="Create smoke and full experiment configs; no API calls"
    )
    setup.add_argument(
        "--provider",
        required=True,
        choices=["openai", "openai_chat", "anthropic", "gemini"],
    )
    setup.add_argument("--model", required=True)
    setup.add_argument("--name", default="candidate")
    setup.add_argument("--out", required=True, help="New configuration directory")
    setup.add_argument("--max-output-tokens", type=int, default=8192)
    setup.add_argument("--reasoning-effort", choices=["low", "medium", "high"])
    train = sub.add_parser(
        "train-cfr", help="Train the exact bundled Leduc variant offline"
    )
    train.add_argument("--iterations", type=int, default=2000)
    train.add_argument("--out", required=True)
    bank = sub.add_parser(
        "histories", help="Freeze an unfiltered local history bank; no API calls"
    )
    bank.add_argument("--config", required=True)
    bank.add_argument("--out", required=True)
    imported = sub.add_parser(
        "histories-from-runs",
        help="Freeze preregistered Experiment-1 trajectories; no API calls",
    )
    imported.add_argument("--config", required=True)
    imported.add_argument("--sources", required=True)
    imported.add_argument("--out", required=True)
    imported.add_argument("--allow-local-fixtures", action="store_true")
    compared = sub.add_parser(
        "compare", help="Paired comparison of complete V2 shared runs"
    )
    compared.add_argument("--runs", nargs="+", required=True)
    compared.add_argument("--out", required=True)
    opponents = sub.add_parser("check-opponents")
    opponents.add_argument("--config", required=True)
    opponents.add_argument("--out", required=True)
    check = sub.add_parser("validate")
    check.add_argument("config")
    stats = sub.add_parser("summarize")
    stats.add_argument("directory")
    rules = sub.add_parser("rules")
    rules.add_argument("game", choices=list(GAMES))
    args = p.parse_args(argv)
    try:
        if args.command == "prepare":
            from .setup import prepare

            print(
                json.dumps(
                    prepare(
                        args.provider,
                        args.model,
                        args.out,
                        name=args.name,
                        max_output_tokens=args.max_output_tokens,
                        reasoning_effort=args.reasoning_effort,
                    ),
                    indent=2,
                )
            )
            print(
                "Created configs only. No API request was sent. Read gamebench/QUICKSTART.md."
            )
        elif args.command == "histories-from-runs":
            from .datasets import import_histories

            result = import_histories(
                load(args.config),
                args.sources,
                args.out,
                allow_local_fixtures=args.allow_local_fixtures,
            )
            print(json.dumps(result["coverage"], indent=2))
        elif args.command == "compare":
            from .crossed import compare_runs

            print(json.dumps(compare_runs(args.runs, args.out), indent=2))
        elif args.command == "train-cfr":
            from .cfr import train as train_policy
            from .storage import atomic_json

            if args.iterations < 1 or Path(args.out).exists():
                raise ValueError(
                    "Positive iteration count and a new output path required"
                )
            artifact = train_policy(args.iterations)
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            atomic_json(args.out, artifact)
            print(json.dumps(artifact["quality"], indent=2))
        elif args.command == "histories":
            from .storage import generate_bank

            result = generate_bank(load(args.config), args.out)
            print(json.dumps(result["coverage"], indent=2))
        elif args.command == "check-opponents":
            from .storage import atomic_json
            from .validation import check_opponents

            if Path(args.out).exists():
                raise FileExistsError(args.out)
            result = check_opponents(load(args.config))
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            atomic_json(args.out, result)
            print(json.dumps(result, indent=2))
        elif args.command == "rules":
            print(GAMES[args.game].rules)
        elif args.command == "summarize":
            print(f"Wrote {len(summarize(args.directory))} summary rows")
        elif args.command == "validate":
            print(json.dumps(plan(load(args.config)), indent=2))
        else:
            config = load(args.config)
            print(json.dumps(plan(config), indent=2))
            if not args.dry_run:
                manifest = Runner(config, args.out, resume=args.resume).run()
                print(
                    f"Completed {manifest['completed_games']} game records "
                    f"(new {manifest.get('new_games', manifest['completed_games'])}, reused {manifest.get('reused_games', 0)}) "
                    f"in {Path(args.out).resolve()}"
                )
    except (ValueError, OSError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
