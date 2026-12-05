"""Post-run audit of state reuse, trajectory coverage and policy differences."""

from .games import make_game
from .opponents import distribution
from .protocol import initial_state_id
from .storage import fingerprint


def inventory(rows, config):
    candidates = list(config["opponents"].values())
    output = []
    for r in rows:
        game = make_game(r["game"], r["game_seed"])
        opp = 1 - r["seat"]
        nodes = exposed = confirmable = 0
        for event in r["player_replay"]["view"]["events"]:
            if "action" not in event:
                continue
            if game.current_player == opp:
                nodes += 1
                if len(candidates) == 2:
                    a, b = [distribution(game.observe(opp), s) for s in candidates]
                    exposed += sum(abs(a[k] - b[k]) for k in a) / 2 > 1e-12
            game.step(event["action"])
        view = r["player_replay"]["view"]
        if "revealed_cards" in view or "revealed_dice" in view:
            confirmable = exposed
        output.append(
            {
                "case_id": r["case_id"],
                "game": r["game"],
                "model": r["model"],
                "opponent": r["active_opponent"],
                "schedule": r["schedule"],
                "condition": r["condition"],
                "sequence": r["sequence"],
                "index": r["index"],
                "seat": r["seat"],
                "history_id": r.get("history_id", ""),
                "history_hash": r["history_hash"],
                "initial_state_id": r.get(
                    "initial_state_id",
                    initial_state_id(make_game(r["game"], r["game_seed"])),
                ),
                "test_id": r.get("test_id", ""),
                "reused": r.get("reused", False),
                "opponent_nodes": nodes,
                "policy_difference_nodes": exposed,
                "showdown_confirmable_difference_nodes": confirmable,
                "trajectory_id": fingerprint(r["player_replay"]),
            }
        )
    return output
