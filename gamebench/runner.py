"""Experiment orchestration. All hidden information stays outside model payloads."""

from __future__ import annotations

from contextlib import ExitStack
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import random

from . import __version__
from .common import Reply, encode, seed_for, weighted_choice
from .storage import atomic_json, fingerprint, read_rows, rule_versions, load_bank
from .games import make_game
from .models import make_model
from .models.http import DEFAULTS
from .opponents import distribution
from .prompts import SYSTEM, make_payload
from .replies import parse_action, single_object


class CallLimit(RuntimeError):
    pass


def history_slice(records: list, limit: int | None) -> list:
    return deepcopy(records if limit is None else records[-limit:])


class Runner:
    def __init__(self, config: dict, directory: str | Path, *, resume=False):
        self.c, self.directory = config, Path(directory)
        self.resume = resume
        self.completed = {}
        self.cached_calls = {}
        self.history_keys = set()
        self.estimated_usd = 0.0
        self.total_tokens = 0
        self.external_calls = 0
        self.count = 0
        self.clients = {name: make_model(m) for name, m in config["models"].items()}
        self.collector = make_model({"provider": "local", "model": config["collector"]})
        self.handles: dict = {}

    def write(self, stream: str, obj: dict):
        if stream == "histories":
            key = tuple(
                obj[k] for k in ("game", "opponent", "sequence", "seat", "checkpoint")
            )
            if key in self.history_keys:
                return
            self.history_keys.add(key)
        self.handles[stream].write(encode(obj) + "\n")
        self.handles[stream].flush()
        os.fsync(self.handles[stream].fileno())

    def call(
        self, client, spec: dict, payload: dict, meta: dict, purpose: str, step: int
    ):
        cache_key = (meta["case_id"], step, purpose)
        prompt_hash = fingerprint([SYSTEM, payload, spec])
        cached = self.cached_calls.get(cache_key)
        if cached:
            if cached["prompt_hash"] != prompt_hash:
                raise ValueError("Resume prompt mismatch; start a new run")
            return Reply(
                **{k: cached[k] for k in Reply.__dataclass_fields__ if k in cached}
            )
        external = spec["provider"] != "local"
        if external:
            if self.external_calls >= self.c["max_api_calls"]:
                raise CallLimit(
                    "External generation-call cap reached; partial results remain available"
                )
            cap = self.c.get("max_total_tokens")
            from .budget import reservation

            reserved = reservation(spec, SYSTEM, payload)
            if cap and self.total_tokens + reserved["reserved_tokens"] > cap:
                raise CallLimit("Token budget guard reached before request")
            dollar_cap = self.c.get("max_estimated_usd")
            if (
                dollar_cap
                and self.estimated_usd + reserved["reserved_usd"] > dollar_cap
            ):
                raise CallLimit("Estimated dollar budget guard reached before request")
            self.external_calls += 1
            self.write(
                "reservations",
                {
                    "key": list(cache_key),
                    "model": meta["model"],
                    "prompt_hash": prompt_hash,
                    **reserved,
                },
            )
        call_seed = seed_for(
            self.c["seed"],
            "model",
            meta["game_seed"],
            meta["model"],
            meta["seat"],
            step,
            purpose,
        )
        row = {
            **meta,
            "step": step,
            "purpose": purpose,
            "harness_seed": call_seed,
            "system": SYSTEM,
            "payload": deepcopy(payload),
            "prompt_hash": prompt_hash,
        }
        try:
            reply = client.generate(SYSTEM, payload, purpose=purpose, seed=call_seed)
        except Exception as error:
            if external:
                self.total_tokens += reserved["reserved_tokens"]
                self.estimated_usd += reserved["reserved_usd"]
            self.write(
                "calls", {**row, "status": "error", "error_type": type(error).__name__}
            )
            raise
        self.write("calls", {**row, "status": "ok", **asdict(reply)})
        if external:
            from .budget import settled

            tokens, usd = settled(asdict(reply), spec, reserved)
            self.total_tokens += tokens
            self.estimated_usd += usd
        return reply

    def play(
        self,
        client,
        spec: dict,
        game_name: str,
        opponent: dict,
        memory: list,
        meta: dict,
        *,
        collector=False,
    ) -> dict:
        if not collector and meta["case_id"] in self.completed:
            return deepcopy(self.completed[meta["case_id"]]["player_replay"])
        game = make_game(game_name, meta["game_seed"])
        seat = meta["seat"]
        diagnostics = []
        focal_steps = 0
        extracted = 0
        step = 0
        invalid = None
        usage = {
            "input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
            "cached_input_tokens": 0,
            "total_tokens": 0,
        }
        latency, attempts, generations = 0.0, 0, 0

        def accumulate(reply):
            nonlocal latency, attempts, generations
            from .stats import normalized_usage

            for key, val in normalized_usage(reply.usage).items():
                usage[key] += val
            latency += reply.latency_s
            attempts += reply.attempts
            generations += 1

        while not game.done:
            if step >= 20:
                raise RuntimeError("Game exceeded its declared finite action bound")
            p = game.current_player
            view = game.observe(p)
            if p != seat:
                rng = random.Random(
                    seed_for(meta["game_seed"], "opponent", p, game.events)
                )
                action = weighted_choice(distribution(view, opponent), rng)
            else:
                payload = make_payload(game.rules, view, deepcopy(memory))
                if collector:
                    reply = client.generate(
                        SYSTEM,
                        payload,
                        purpose="action",
                        seed=seed_for(meta["game_seed"], seat, step),
                    )
                else:
                    reply = self.call(client, spec, payload, meta, "action", step)
                    accumulate(reply)
                    details = reply.completion_metadata
                    truncated = (
                        details.get("status") == "incomplete"
                        or details.get("stop_reason") == "max_tokens"
                        or details.get("finish_reason") in ("length", "MAX_TOKENS")
                    )
                    if truncated:
                        self.write(
                            "failures",
                            {**meta, "step": step, "type": "output_truncated"},
                        )
                        raise RuntimeError(
                            "Output truncated; excluded from game scores. Calibrate output budget in a new run."
                        )
                focal_steps += 1
                try:
                    action, strict = parse_action(reply.text, game.legal_actions())
                except (ValueError, TypeError):
                    invalid = "invalid_action"
                    break
                # Accepted, but the reply carried text around its single JSON object.
                extracted += not strict
                target = game.diagnostic(seat)
                if self.c["diagnostics"] and target is not None and not collector:
                    question, truth = target
                    diagnostic_payload = make_payload(
                        game.rules, view, deepcopy(memory), question
                    )
                    # Independent call has the same state/history but never the selected action.
                    d_reply = self.call(
                        client, spec, diagnostic_payload, meta, "diagnostic", step
                    )
                    accumulate(d_reply)
                    diagnostic = {
                        "step": step,
                        "question": question,
                        "target": int(truth),
                    }
                    try:
                        value = single_object(d_reply.text)[0]["event_probability"]
                        if (
                            isinstance(value, bool)
                            or not isinstance(value, (int, float))
                            or not math.isfinite(value)
                            or not 0 <= value <= 1
                        ):
                            raise ValueError("Invalid probability")
                        diagnostic.update(
                            probability=value,
                            brier=(value - int(truth)) ** 2,
                            status="ok",
                        )
                    except (KeyError, ValueError, TypeError):
                        diagnostic["status"] = "invalid_probability"
                    diagnostics.append(diagnostic)
            game.step(action)
            step += 1
        if invalid:
            reward = game.invalid_penalty
            replay = {
                "view": game.observe(seat),
                "status": invalid,
                "penalized_return": reward,
            }
        else:
            reward = game.returns()[seat]
            replay = game.replay(seat)
        if collector:
            if invalid:
                raise RuntimeError("Local collector returned an illegal action")
            return replay
        row = {
            **meta,
            "status": invalid or "ok",
            "return": reward,
            "win": float(reward > 0),
            "tie": float(reward == 0),
            "decisions": focal_steps,
            "extracted_replies": extracted,
            "generation_calls": generations,
            "transport_attempts": attempts,
            "latency_s": latency,
            **usage,
            "history_games": len(memory),
            "history_hash": hashlib.sha256(encode(memory).encode()).hexdigest(),
            "diagnostics": diagnostics,
            "player_replay": replay,
        }
        self.write(
            "audit",
            {
                "case_id": meta["case_id"],
                "truth": game.audit(),
                "events": game.events,
                "status": invalid or "ok",
            },
        )
        self.write("games", row)
        self.count += 1
        return replay

    def meta(
        self,
        *,
        game,
        model,
        opponent,
        sequence,
        seat,
        condition,
        index,
        checkpoint=None,
        schedule="stationary",
        phase="stationary",
        active_opponent=None,
        domain="play",
    ) -> dict:
        pair = {
            "game": game,
            "opponent": opponent,
            "sequence": sequence,
            "seat": seat,
            "index": index,
            "checkpoint": checkpoint,
            "schedule": schedule,
            "phase": phase,
        }
        # Excludes model, memory condition and seat: identical physical deals, mirrored roles.
        # Opponent identity is excluded in switch mode to couple stationary/switch schedules.
        game_seed = seed_for(
            self.c["seed"],
            domain,
            game,
            sequence,
            index,
            opponent if self.c["mode"] != "switch" else "switch",
        )
        return {
            **pair,
            "model": model,
            "condition": condition,
            "mode": self.c["mode"],
            "active_opponent": active_opponent or opponent,
            "game_seed": game_seed,
            "case_id": hashlib.sha256(
                encode({**pair, "model": model, "condition": condition}).encode()
            ).hexdigest()[:24],
        }

    def continuous(self):
        c = self.c
        schedules = (
            c["schedules"]
            if c["mode"] == "switch"
            else {
                name: {"before": name, "after": name, "at": c["games_per_sequence"]}
                for name in c["opponents"]
            }
        )
        for game in c["games"]:
            for schedule, s in schedules.items():
                for seq in range(c["sequences"]):
                    for seat in (0, 1):
                        for model, spec in c["models"].items():
                            for condition in c["conditions"]:
                                memory = []
                                for index in range(c["games_per_sequence"]):
                                    if (
                                        condition == "reset_at_switch"
                                        and index == s["at"]
                                    ):
                                        memory = []
                                    active = (
                                        s["before"] if index < s["at"] else s["after"]
                                    )
                                    phase = (
                                        ("pre" if index < s["at"] else "post")
                                        if c["mode"] == "switch"
                                        else "stationary"
                                    )
                                    meta = self.meta(
                                        game=game,
                                        model=model,
                                        opponent=s["before"],
                                        sequence=seq,
                                        seat=seat,
                                        condition=condition,
                                        index=index,
                                        schedule=schedule,
                                        phase=phase,
                                        active_opponent=active,
                                    )
                                    allowed = (
                                        []
                                        if condition == "none"
                                        else history_slice(memory, c["memory_games"])
                                    )
                                    replay = self.play(
                                        self.clients[model],
                                        spec,
                                        game,
                                        c["opponents"][active],
                                        allowed,
                                        meta,
                                    )
                                    if condition != "none":
                                        memory.append(replay)

    def shared(self):
        c = self.c
        bank = load_bank(c["history_bank"], c) if c.get("history_bank") else None
        collector_spec = {"provider": "local", "model": c["collector"]}
        for game in c["games"]:
            for opponent, policy in c["opponents"].items():
                for seq in range(c["sequences"]):
                    for seat in (0, 1):
                        records = []
                        snapshots = {0: []}
                        for index in range(
                            0 if bank is not None else max(c["history_lengths"])
                        ):
                            meta = self.meta(
                                game=game,
                                model="collector",
                                opponent=opponent,
                                sequence=seq,
                                seat=seat,
                                condition="collector",
                                index=index,
                                domain="collector",
                            )
                            records.append(
                                self.play(
                                    self.collector,
                                    collector_spec,
                                    game,
                                    policy,
                                    [],
                                    meta,
                                    collector=True,
                                )
                            )
                            if index + 1 in c["history_lengths"]:
                                snapshots[index + 1] = deepcopy(records)
                        for n in c["history_lengths"]:
                            frozen = (
                                deepcopy(bank[(game, opponent, seq, seat, n)])
                                if bank is not None
                                else history_slice(snapshots[n], c["memory_games"])
                            )
                            self.write(
                                "histories",
                                {
                                    "game": game,
                                    "opponent": opponent,
                                    "sequence": seq,
                                    "seat": seat,
                                    "checkpoint": n,
                                    "records": frozen,
                                },
                            )
                            for model, spec in c["models"].items():
                                for condition in c["conditions"]:
                                    for probe in range(c["probe_games"]):
                                        meta = self.meta(
                                            game=game,
                                            model=model,
                                            opponent=opponent,
                                            sequence=seq,
                                            seat=seat,
                                            condition=condition,
                                            index=probe,
                                            checkpoint=n,
                                            domain="probe",
                                        )
                                        # Never append any probe outcome, including earlier probes.
                                        allowed = (
                                            []
                                            if condition == "none"
                                            else deepcopy(frozen)
                                        )
                                        self.play(
                                            self.clients[model],
                                            spec,
                                            game,
                                            policy,
                                            allowed,
                                            meta,
                                        )

    def run(self):
        import fcntl

        # Fail before creating an output directory if credentials are missing.
        for spec in self.c["models"].values():
            if spec["provider"] != "local":
                key = spec.get("api_key_env", DEFAULTS[spec["provider"]][1])
                if not os.environ.get(key):
                    raise ValueError(
                        f"Missing environment variable {key}; use a local demo first"
                    )
        if not self.resume:
            self.directory.mkdir(parents=True, exist_ok=False)
        elif not (self.directory / "manifest.json").exists():
            raise ValueError("Cannot resume without manifest")
        with (self.directory / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return self._run_locked()

    def _run_locked(self):
        from .stats import summarize

        digest = hashlib.sha256()
        for opponent in self.c["opponents"].values():
            if opponent.get("kind") == "cfr":
                digest.update(Path(opponent["path"]).read_bytes())
        if self.c.get("history_bank"):
            digest.update(Path(self.c["history_bank"]).read_bytes())
        for p in sorted(Path(__file__).parent.rglob("*.py")):
            digest.update(p.relative_to(Path(__file__).parent).as_posix().encode())
            digest.update(p.read_bytes())
        manifest = {
            "schema": "gamebench-v1",
            "version": __version__,
            "source_sha256": digest.hexdigest(),
            "started_at": datetime.now(timezone.utc).isoformat(),
            "config": self.c,
            "status": "running",
            "api_calls": 0,
            "semantics": "local models are program baselines, not LLMs; no hidden truth enters prompts",
        }
        manifest_path = self.directory / "manifest.json"
        if self.resume:
            previous = json.loads(manifest_path.read_text())
            old, new = deepcopy(previous["config"]), deepcopy(self.c)
            for key in ("max_api_calls", "max_total_tokens", "max_estimated_usd"):
                old.pop(key, None)
                new.pop(key, None)
            if old != new or previous["source_sha256"] != manifest["source_sha256"]:
                raise ValueError(
                    "Resume requires identical source and experiment config; only budget caps may change"
                )
        manifest["rules_sha256"] = rule_versions()
        atomic_json(manifest_path, manifest)
        try:
            with ExitStack() as stack:
                if self.resume:
                    calls = read_rows(self.directory / "calls.jsonl", repair=True)
                    self.completed = {
                        r["case_id"]: r
                        for r in read_rows(self.directory / "games.jsonl", repair=True)
                    }
                    self.count = len(self.completed)
                    self.history_keys = {
                        tuple(
                            row[k]
                            for k in (
                                "game",
                                "opponent",
                                "sequence",
                                "seat",
                                "checkpoint",
                            )
                        )
                        for row in read_rows(
                            self.directory / "histories.jsonl", repair=True
                        )
                    }
                    self.cached_calls = {
                        (r["case_id"], r["step"], r["purpose"]): r
                        for r in calls
                        if r["status"] == "ok"
                    }
                    reservations = read_rows(
                        self.directory / "reservations.jsonl", repair=True
                    )
                    unresolved = [
                        r
                        for r in reservations
                        if tuple(r["key"]) not in self.cached_calls
                    ]
                    self.external_calls = len(reservations)
                    from .budget import settled

                    self.total_tokens, self.estimated_usd = 0, 0.0
                    for reserved in reservations:
                        cached = self.cached_calls.get(tuple(reserved["key"]))
                        if cached:
                            tokens, usd = settled(
                                cached, self.c["models"][reserved["model"]], reserved
                            )
                        else:
                            tokens, usd = (
                                reserved["reserved_tokens"],
                                reserved["reserved_usd"],
                            )
                        self.total_tokens += tokens
                        self.estimated_usd += usd
                    if unresolved:
                        raise RuntimeError(
                            "Uncertain API request found: inspect reservations/calls before starting a new run; automatic resend disabled"
                        )
                for name in (
                    "games",
                    "calls",
                    "audit",
                    "histories",
                    "reservations",
                    "failures",
                ):
                    read_rows(self.directory / f"{name}.jsonl", repair=self.resume)
                    self.handles[name] = stack.enter_context(
                        (self.directory / f"{name}.jsonl").open(
                            "a" if self.resume else "x"
                        )
                    )
                self.shared() if self.c["mode"] == "shared" else self.continuous()
            manifest["status"] = "complete"
        except Exception as error:
            manifest.update(status="partial", error_type=type(error).__name__)
            failure_path = self.directory / "failures.jsonl"
            with failure_path.open("a") as handle:
                handle.write(
                    encode({"type": type(error).__name__, "message": str(error)}) + "\n"
                )
            raise
        finally:
            manifest.update(
                api_calls=self.external_calls,
                reported_or_reserved_tokens=self.total_tokens,
                estimated_or_reserved_usd=self.estimated_usd,
                completed_games=self.count,
                finished_at=datetime.now(timezone.utc).isoformat(),
            )
            atomic_json(manifest_path, manifest)
            if self.count:
                summarize(self.directory)
                from .report import report

                report(self.directory)
        return manifest
