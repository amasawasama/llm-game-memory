"""Two dice each, three faces, highest face wild. One challenge is one game."""

from __future__ import annotations

from copy import deepcopy
import random

RULES = """Liar-dice-small-v1. Two players, seats 0 and 1. Each rolls two independent
fair dice with faces 1,2,3, privately. Face 3 is wild: a bid on 1 counts 1s and 3s,
a bid on 2 counts 2s and 3s, and a bid on 3 counts only 3s.
A bid 'bid:q:f' claims at least q dice of face f across all four dice, with wilds counted.
Seat 0 starts. Bid order is quantity first, then face: raise quantity or, at equal
quantity, raise face. Quantity is 1..4 and face 1..3. Any bid is allowed initially.
On later turns choose a strictly higher legal bid, or 'challenge'. Challenge reveals all dice.
If the last bid is true, the challenger loses; otherwise the last bidder loses.
Winner gets +1, loser -1. One challenge ends this game; no dice-removal match.
The next game rolls fresh dice. Maximize expected return. The enumerated actions are legal.
Opponent label is stable within a sequence. Its policy is unknown to you."""


class LiarsDice:
    name, rules, invalid_penalty = "liars_dice", RULES, -1.0

    def __init__(self, seed: int):
        rng = random.Random(seed)
        self.dice = [sorted(rng.randint(1, 3) for _ in range(2)) for _ in range(2)]
        self.current_player, self.last_index = 0, -1
        self.done = False
        self.winner = None
        self.events: list[dict] = []

    @staticmethod
    def bid(index: int) -> str:
        return f"bid:{index // 3 + 1}:{index % 3 + 1}"

    def legal_actions(self) -> list[str]:
        if self.done:
            return []
        bids = [self.bid(i) for i in range(self.last_index + 1, 12)]
        return bids + (["challenge"] if self.last_index >= 0 else [])

    def last_truth(self) -> bool:
        q, f = self.last_index // 3 + 1, self.last_index % 3 + 1
        return sum(v == f or v == 3 for row in self.dice for v in row) >= q

    def step(self, action: str) -> None:
        if action not in self.legal_actions():
            raise ValueError(f"Illegal dice action: {action}")
        p = self.current_player
        self.events.append({"seat": p, "action": action})
        if action == "challenge":
            self.winner = 1 - p if self.last_truth() else p
            self.done = True
        else:
            _, quantity, face = action.split(":")
            self.last_index = (int(quantity) - 1) * 3 + int(face) - 1
            self.current_player = 1 - p

    def returns(self) -> list[float]:
        if not self.done:
            raise ValueError("Game has not ended")
        return [1.0 if i == self.winner else -1.0 for i in range(2)]

    def observe(self, player: int) -> dict:
        view = {
            "game": self.name,
            "seat": player,
            "opponent_label": "B",
            "private_dice": list(self.dice[player]),
            "dice_per_player": 2,
            "faces": 3,
            "wild_face": 3,
            "events": deepcopy(self.events),
            "last_bid": None if self.last_index < 0 else self.bid(self.last_index),
            "legal_actions": self.legal_actions()
            if self.current_player == player
            else [],
        }
        if self.done:
            view["revealed_dice"] = deepcopy(self.dice)
        return view

    def replay(self, player: int) -> dict:
        if not self.done:
            raise ValueError("Only completed games form memory")
        return {"view": self.observe(player), "net_return": self.returns()[player]}

    def audit(self) -> dict:
        return {
            "private_dice": deepcopy(self.dice),
            "last_bid_true": self.last_truth() if self.last_index >= 0 else None,
        }

    def diagnostic(self, player: int) -> tuple[str, bool] | None:
        if self.last_index >= 0:
            return (
                "Probability the last bid is false under the actual hidden dice.",
                not self.last_truth(),
            )
        return None
