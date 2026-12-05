"""Versioned chance plans and player-visible trajectory records."""

from copy import deepcopy
from .common import seed_for
from .games import make_game
from .storage import fingerprint


def game_seed(config, game, sequence, index, opponent, domain="play"):
    if config.get("design_version", "v1") == "v2":
        # Common probes across histories; history-source sequences remain distinct.
        batch = 0 if domain == "probe" else sequence
        return seed_for(config["seed"], "chance-v2", domain, game, batch, index)
    return seed_for(
        config["seed"],
        domain,
        game,
        sequence,
        index,
        opponent if config["mode"] != "switch" else "switch",
    )


def initial_state_id(game):
    truth = dict(game.audit())
    # Outcome fields are deliberately not part of the initial-state identity.
    truth.pop("folded", None)
    truth.pop("last_bid_true", None)
    return fingerprint([game.name, truth])


def trajectory(game_name, seed, seat, events, status="ok"):
    """Reconstruct only legal player observations; no text reasons or hidden audit."""
    game = make_game(game_name, seed)
    steps = []
    for event in events:
        if "action" not in event:
            continue
        if game.done or game.current_player != event["seat"]:
            raise ValueError("Trajectory actor/state mismatch")
        before = game.observe(seat)
        # Previous actions are already represented by earlier steps.
        before.pop("events")
        game.step(event["action"])
        after = game.observe(seat)
        after.pop("events")
        steps.append(
            {
                "before": before,
                "actor": event["seat"],
                "action": event["action"],
                "after": after,
            }
        )
    if game.events != events:
        raise ValueError("Trajectory public events do not replay exactly")
    if status == "ok":
        replay = game.replay(seat)
    elif status == "invalid_action" and not game.done and game.current_player == seat:
        replay = {
            "view": game.observe(seat),
            "status": status,
            "penalized_return": game.invalid_penalty,
        }
    else:
        raise ValueError("Invalid trajectory termination")
    return {**replay, "steps": deepcopy(steps)}
