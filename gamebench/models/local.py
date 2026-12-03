"""Offline plumbing baselines, never presented as LLM results."""

from __future__ import annotations

import json
import random
from collections import Counter
from ..common import Reply, weighted_choice
from ..opponents import distribution, dice_truth, leduc_equity


class LocalModel:
    def __init__(self, spec: dict):
        self.kind = spec.get("model", "random")

    def generate(self, system: str, payload: dict, *, purpose: str, seed: int) -> Reply:
        view = payload["current_game"]
        if purpose == "diagnostic":
            probability = (
                1 - dice_truth(view, view["last_bid"])
                if view["game"] == "liars_dice"
                else leduc_equity(view, half_ties=False)
            )
            text = json.dumps({"event_probability": probability})
        else:
            legal = view["legal_actions"]
            rng = random.Random(seed)
            if self.kind == "random":
                action = rng.choice(legal)
            else:
                spec = {"bluff": 0.15, "support_target": 0.7, "noise": 0.05}
                if self.kind == "adaptive":
                    observed = Counter()
                    for record in payload["previous_games"]:
                        past = record["view"]
                        for event in past["events"]:
                            if event.get("seat") != past["seat"] and "action" in event:
                                observed["all"] += 1
                                observed["attacks"] += event["action"] in (
                                    "bet",
                                    "raise",
                                ) or event["action"].startswith("bid:")
                    frequency = (observed["attacks"] + 1) / (observed["all"] + 2)
                    spec["call_bias"] = (frequency - 0.5) * 0.5
                    spec["challenge_threshold"] = 0.35 + frequency * 0.3
                action = weighted_choice(distribution(view, spec), rng)
            text = json.dumps({"action_id": action})
        return Reply(text=text, provider_model=f"local:{self.kind}")
