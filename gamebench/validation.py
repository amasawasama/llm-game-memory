"""Offline checks of frozen policies, reported separately from LLM results."""

from collections import defaultdict
import math
import random
from .common import weighted_choice
from .games import make_game
from .opponents import distribution, leduc_equity, dice_truth


def check_opponents(config, games_per_seat=500):
    output = {}
    for game_name in config["games"]:
        for name, policy in config["opponents"].items():
            counts = defaultdict(float)
            for seed in range(games_per_seat):
                for seat in (0, 1):
                    game = make_game(game_name, seed)
                    rng = random.Random(seed * 2 + seat)
                    while not game.done:
                        view = game.observe(game.current_player)
                        if game.current_player == seat:
                            probs = distribution(view, policy)
                            if probs != distribution(view, policy):
                                raise ValueError("Nonstationary opponent distribution")
                            if (
                                set(probs) != set(view["legal_actions"])
                                or any(
                                    not math.isfinite(p) or p < 0
                                    for p in probs.values()
                                )
                                or abs(sum(probs.values()) - 1) > 1e-9
                            ):
                                raise ValueError("Illegal probability distribution")
                            counts["decisions"] += 1
                            if (
                                game_name == "leduc"
                                and leduc_equity(view) < 0.5
                                and any(a in probs for a in ("bet", "raise"))
                            ):
                                counts["weak_attack_opportunities"] += 1
                                counts["expected_weak_attacks"] += probs.get(
                                    "bet", 0
                                ) + probs.get("raise", 0)
                            if game_name == "liars_dice":
                                bids = {
                                    a: p for a, p in probs.items() if a != "challenge"
                                }
                                if bids:
                                    counts["bid_opportunities"] += 1
                                    counts["expected_bid_truth"] += sum(
                                        p * dice_truth(view, a) for a, p in bids.items()
                                    ) / sum(bids.values())
                            action = weighted_choice(probs, rng)
                        else:
                            action = rng.choice(game.legal_actions())
                        game.step(action)
                    counts["return_vs_random"] += game.returns()[seat]
            row = dict(counts)
            row["mean_return_vs_random"] = counts["return_vs_random"] / (
                2 * games_per_seat
            )
            if counts["weak_attack_opportunities"]:
                row["weak_attack_probability"] = (
                    counts["expected_weak_attacks"]
                    / counts["weak_attack_opportunities"]
                )
            if counts["bid_opportunities"]:
                row["mean_uniform_prior_bid_truth"] = (
                    counts["expected_bid_truth"] / counts["bid_opportunities"]
                )
            if policy.get("kind") == "cfr":
                from .cfr import load_policy, Tree

                artifact = load_policy(policy["path"])
                row["exact_solver_quality"] = Tree().quality(artifact["policy"])
            if game_name == "leduc":
                from .cfr import Tree
                import json

                tree = Tree()
                table = {}
                for key, ids in tree.infos.items():
                    seat, card, public, events = json.loads(key)
                    view = {
                        "game": "leduc",
                        "seat": seat,
                        "private_card": card,
                        "public_card": public,
                        "events": events,
                        "legal_actions": tree.nodes[ids[0]][1],
                    }
                    table[key] = distribution(view, policy)
                row["exact_best_responses_against_policy"] = tree.quality(table)
                row["self_play_seat0_value"] = tree.profile_value(table, table)
            output[game_name + "/" + name] = row
    return {
        "checks": output,
        "note": "Legality/stationarity and behavioral separation checks; style policies are intentionally exploitable, not optimal. Dice truth uses an unconditional hidden-dice prior.",
    }
