"""Small shared types. No provider, game, or experiment dependencies."""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field
from typing import Any, Protocol


def encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def seed_for(*parts: Any) -> int:
    return int(hashlib.sha256(encode(parts).encode()).hexdigest()[:16], 16)


def weighted_choice(probabilities: dict[str, float], rng: random.Random) -> str:
    if not probabilities or any(p < 0 for p in probabilities.values()):
        raise ValueError("Invalid action distribution")
    total = sum(probabilities.values())
    if total <= 0:
        raise ValueError("Empty probability mass")
    threshold = rng.random() * total
    for action, probability in probabilities.items():
        threshold -= probability
        if threshold < 0:
            return action
    return next(reversed(probabilities))


@dataclass
class Reply:
    text: str
    usage: dict[str, Any] = field(default_factory=dict)
    latency_s: float = 0.0
    provider_model: str | None = None
    attempts: int = 1
    request_id: str | None = None
    completion_metadata: dict[str, Any] = field(default_factory=dict)


class Model(Protocol):
    def generate(
        self, system: str, payload: dict, *, purpose: str, seed: int
    ) -> Reply: ...


class Game(Protocol):
    name: str
    rules: str
    invalid_penalty: float
    current_player: int
    done: bool
    events: list[dict]

    def observe(self, player: int) -> dict: ...
    def legal_actions(self) -> list[str]: ...
    def step(self, action: str) -> None: ...
    def returns(self) -> list[float]: ...
    def replay(self, player: int) -> dict: ...
    def audit(self) -> dict: ...
    def diagnostic(self, player: int) -> tuple[str, bool] | None: ...
