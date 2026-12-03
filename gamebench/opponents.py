"""Stationary stochastic policies. These functions accept player views only."""

from __future__ import annotations

from itertools import product
import math


def leduc_equity(view: dict, *, half_ties: bool = True) -> float:
    ranks = ["J", "J", "Q", "Q", "K", "K"]
    own, public = view["private_card"], view["public_card"]
    ranks.remove(own)
    if public is not None:
        ranks.remove(public)

    def value(card):
        return public is not None and card == public, "JQK".index(card)

    mine = value(own)
    return sum(
        (mine > value(c)) + (0.5 if half_ties else 0) * (mine == value(c))
        for c in ranks
    ) / len(ranks)


def dice_truth(view: dict, action: str) -> float:
    _, quantity, face = action.split(":")
    q, f = int(quantity), int(face)
    own = view["private_dice"]
    count = 0
    for hidden in product(range(1, 4), repeat=2):
        count += sum(v == f or v == 3 for v in (*own, *hidden)) >= q
    return count / 9


def distribution(view: dict, spec: dict) -> dict[str, float]:
    """All policies mix epsilon random play; no access to evaluator hidden state.

    Leduc strength is current-rank equity, not an equilibrium policy. Dice support
    uses a uniform hidden-dice prior, not a learned posterior conditioned on bids.
    """
    if spec.get("kind") == "cfr":
        from .cfr import load_policy, info_key

        table = load_policy(spec["path"])["policy"]
        return dict(table[info_key(view)])
    legal = view["legal_actions"]
    if not legal:
        raise ValueError("No legal actions")
    if spec.get("kind") == "style" and view["game"] == "leduc":
        equity = leduc_equity(view)
        attack = "raise" if "raise" in legal else "bet"
        aggressive = (
            (spec.get("bluff", 0.1) if equity < 0.5 else 0.8) if attack in legal else 0
        )
        if "call" in legal:
            call = min(0.95, max(0.05, equity))
            weights = {
                a: aggressive
                if a == attack
                else (1 - aggressive) * (call if a == "call" else 1 - call)
                for a in legal
            }
        else:
            weights = {a: aggressive if a == attack else 1 - aggressive for a in legal}
        return weights
    eps = spec.get("noise", 0.05)
    if view["game"] == "leduc":
        equity = leduc_equity(view)
        if "call" in legal:
            willingness = min(0.98, max(0.02, equity + spec.get("call_bias", 0.0)))
            weights = {
                a: {
                    "fold": 1 - willingness,
                    "call": willingness,
                    "raise": spec.get("bluff", 0.15) * (1 - equity) + 0.6 * equity**3,
                }[a]
                for a in legal
            }
        else:
            attack = (
                spec.get("bluff", 0.15) * (1 - equity)
                + spec.get("value_bet", 0.9) * equity
            )
            weights = {a: attack if a == "bet" else 1 - attack for a in legal}
    else:
        target = spec.get("support_target", 0.7)
        bids = [a for a in legal if a != "challenge"]
        weights = {a: math.exp(-abs(dice_truth(view, a) - target) / 0.22) for a in bids}
        total_bids = sum(weights.values())
        if "challenge" in legal:
            truth = dice_truth(view, view["last_bid"])
            threshold = spec.get("challenge_threshold", 0.5)
            challenge = 1 / (1 + math.exp((truth - threshold) * 10))
        else:
            challenge = 0.0
        if total_bids:
            weights = {a: p / total_bids * (1 - challenge) for a, p in weights.items()}
        if "challenge" in legal:
            weights["challenge"] = challenge if bids else 1.0
    total = sum(weights.values())
    return {a: (1 - eps) * weights.get(a, 0) / total + eps / len(legal) for a in legal}
